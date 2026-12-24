import { isGatewayReauthRequired, resolveGatewayWsUrl } from '@alice/shared'
import { useEffect, useRef } from 'react'

import { AliceGateway } from '@/alice'
import type { AliceConnection } from '@/global'
import { translateNow } from '@/i18n'
import { desktopDefaultCwd } from '@/lib/desktop-fs'
import {
  $desktopBoot,
  applyDesktopBootProgress,
  completeDesktopBoot,
  failDesktopBoot,
  setDesktopBootStep
} from '@/store/boot'
import {
  $gateway,
  closeSecondaryGateways,
  configureGatewayRegistry,
  ensureGatewayForProfile,
  pruneSecondaryGateways,
  reconnectSecondaryGateways,
  reportPrimaryGatewayState,
  setPrimaryGateway,
  touchSecondaryGateways
} from '@/store/gateway'
import { notify, notifyError } from '@/store/notifications'
import { $activeGatewayProfile, normalizeProfileKey, touchActiveGatewayBackend } from '@/store/profile'
import {
  $activeSessionId,
  $attentionSessionIds,
  $connection,
  $currentCwd,
  $sessions,
  $workingSessionIds,
  ensureDefaultWorkspaceCwd,
  setConnection,
  setCurrentBranch,
  setCurrentCwd,
  setSessionsLoading
} from '@/store/session'
import type { RpcEvent } from '@/types/alice'

// After this many consecutive failed reconnects (≈45s with the 1→15s backoff)
// raise a recoverable boot error. Otherwise a dropped remote gateway loops the
// backoff forever behind the fullscreen CONNECTING overlay with no way to reach
// Settings / sign in / switch to local — the "lost connection breaks the app"
// dead end. The next successful reconnect clears it.
const RECONNECT_ESCALATE_AFTER = 6

interface GatewayBootOptions {
  handleGatewayEvent: (event: RpcEvent) => void
  onConnectionReady: (
    connection: Awaited<ReturnType<NonNullable<typeof window.aliceDesktop>['getConnection']>> | null
  ) => void
  onGatewayReady: (gateway: AliceGateway | null) => void
  refreshAliceConfig: () => Promise<void>
  refreshSessions: () => Promise<void>
}

export function useGatewayBoot({
  handleGatewayEvent,
  onConnectionReady,
  onGatewayReady,
  refreshAliceConfig,
  refreshSessions
}: GatewayBootOptions) {
  const callbacksRef = useRef({
    handleGatewayEvent,
    onConnectionReady,
    onGatewayReady,
    refreshAliceConfig,
    refreshSessions
  })

  callbacksRef.current = {
    handleGatewayEvent,
    onConnectionReady,
    onGatewayReady,
    refreshAliceConfig,
    refreshSessions
  }

  useEffect(() => {
    let cancelled = false
    const desktop = window.aliceDesktop

    const publish = (next: AliceConnection | null) => {
      callbacksRef.current.onConnectionReady(next)
      setConnection(next)
    }

    if (!desktop) {
      failDesktopBoot('Desktop IPC bridge is unavailable.')
      setSessionsLoading(false)

      return () => void (cancelled = true)
    }

    // --- Reconnect-after-sleep machinery -------------------------------------
    // macOS sleep silently drops the renderer's WebSocket. The backend Python
    // process keeps running, but nothing re-opened the socket on wake, so the
    // composer stayed disabled forever on "Starting Alice...". Once the
    // initial boot succeeds we treat any non-open state as recoverable and
    // reconnect with backoff, and we nudge a reconnect on the OS/browser
    // signals that fire around wake (power resume, network online, the window
    // becoming visible).
    let bootCompleted = false
    let reconnecting = false
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null
    let reconnectAttempt = 0
    // Surface "sign in again" once per disconnect episode, not on every backoff
    // tick — a stale OAuth ticket fails every attempt and would otherwise stack
    // identical error toasts (and their haptics). Reset on the next clean open.
    let reauthNotified = false
    // Raised once the reconnect loop crosses RECONNECT_ESCALATE_AFTER so the
    // recovery overlay replaces the dead-end CONNECTING screen. Reset on a clean
    // open or a manual/wake-driven reconnect.
    let escalated = false

    // Wrap the live getter in a call so TS control-flow analysis doesn't narrow
    // `connectionState` to a constant across the early-return guards (the state
    // genuinely changes between reads).
    const gatewayOpen = () => gateway.connectionState === 'open'

    const clearReconnectTimer = () => {
      if (reconnectTimer !== null) {
        clearTimeout(reconnectTimer)
        reconnectTimer = null
      }
    }

    const attemptReconnect = async () => {
      if (cancelled || reconnecting || gatewayOpen()) {
        return
      }

      reconnecting = true

      try {
        // Drop a stale REMOTE backend cache before re-dialing. After sleep/wake a
        // remote backend can become unreachable, but it has no child process
        // whose 'exit' would clear the main process's cached descriptor — without
        // this the renderer re-dials the same dead endpoint forever and stays on
        // "Starting Alice…". The probe is a no-op for a healthy or local backend.
        await desktop.revalidateConnection?.().catch(() => undefined)

        const conn = await desktop.getConnection($activeGatewayProfile.get())

        if (cancelled) {
          return
        }

        publish(conn)
        // Re-mint the WS URL before reconnecting. OAuth tickets are single-use
        // with a short TTL, so the ticket baked into the cached conn.wsUrl is
        // dead on every reconnect after the initial boot — reusing it surfaces
        // as an opaque "Could not connect to Alice gateway". resolveGatewayWsUrl
        // mints a fresh ticket (or throws a reauth error in OAuth mode rather
        // than connecting with a stale one). For local/token gateways the URL
        // carries a long-lived token and the re-mint is a cheap no-op.
        const wsUrl = await resolveGatewayWsUrl(desktop, conn)
        await gateway.connect(wsUrl)

        if (cancelled) {
          return
        }

        reconnectAttempt = 0
        // Resync state that may have moved on the backend while we were asleep.
        await callbacksRef.current.refreshAliceConfig().catch(() => undefined)
        await callbacksRef.current.refreshSessions().catch(() => undefined)
      } catch (err) {
        // OAuth session expired mid-reconnect: surface the actionable "sign in
        // again" message once instead of silently looping the backoff against a
        // ticket that can never succeed. Transport failures fall through to the
        // backoff in the finally block below.
        if (!cancelled && isGatewayReauthRequired(err) && !reauthNotified) {
          reauthNotified = true
          notifyError(err, translateNow('boot.errors.gatewaySignInRequired'))
        }
      } finally {
        reconnecting = false

        if (!cancelled && !gatewayOpen()) {
          if (reconnectAttempt >= RECONNECT_ESCALATE_AFTER && !escalated) {
            escalated = true
            failDesktopBoot(translateNow('boot.errors.gatewayConnectionLost'))
          }

          scheduleReconnect()
        }
      }
    }

    function scheduleReconnect() {
      if (cancelled || reconnecting || reconnectTimer !== null || gatewayOpen()) {
        return
      }

      // 1s, 2s, 4s … capped at 15s.
      const delay = Math.min(15_000, 1_000 * 2 ** Math.min(reconnectAttempt, 4))
      reconnectAttempt += 1
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null
        void attemptReconnect()
      }, delay)
    }

    const reconnectNow = () => {
      if (cancelled || !bootCompleted) {
        return
      }

      clearReconnectTimer()
      reconnectAttempt = 0
      escalated = false
      reconnectSecondaryGateways()

      if (!gatewayOpen()) {
        void attemptReconnect()
      }
    }

    const offBootProgress = desktop.onBootProgress(payload => applyDesktopBootProgress(payload))
    void desktop
      .getBootProgress()
      .then(snapshot => {
        // Surface a backend that already died before this hook mounted: the
        // Go shell stores the exit reason in the boot snapshot, so a late
        // renderer (reload after crash, dev attach) shows the error instead
        // of an idle "Starting Alice" bar.
        if (snapshot?.error) {
          failDesktopBoot(snapshot.error)

          return
        }

        applyDesktopBootProgress(snapshot)
      })
      .catch(() => undefined)

    setDesktopBootStep({
      phase: 'renderer.boot',
      message: translateNow('boot.steps.startingDesktopConnection'),
      progress: 6
    })

    const gateway = new AliceGateway()
    callbacksRef.current.onGatewayReady(gateway)
    setPrimaryGateway(gateway, normalizeProfileKey($activeGatewayProfile.get()))
    // Secondary (background-profile) sockets funnel into the same handler.
    configureGatewayRegistry({ onEvent: event => callbacksRef.current.handleGatewayEvent(event) })

    // Boot watchdog: gateway.connect() to a dead endpoint (e.g. the backend
    // died before announcing a port and the renderer got ws://127.0.0.1:0)
    // can hang forever with no error and no event — the user stares at
    // "Starting Alice" at 100% indefinitely. If the WS isn't open and the
    // boot hasn't completed within the window, surface a diagnostic error
    // instead of the eternal loader. (Declared after `gateway` because
    // gatewayOpen() closes over it.)
    const BOOT_WATCHDOG_MS = 90_000

    const bootWatchdog = setTimeout(() => {
      if (cancelled || bootCompleted || gatewayOpen()) {
        return
      }

      const detail =
        'The desktop backend did not finish starting. It may be missing a usable ' +
        'Python runtime or died before opening its gateway. Check the boot log ' +
        '(%TEMP%\\wails-debug.log on Windows) and ~/.alice/logs/agent.log.'

      try {
        ;(window as { go?: { main?: { App?: { WriteFrontendLog?: (m: string) => void } } } }).go?.main?.App?.WriteFrontendLog?.(
          '[Boot] WATCHDOG: gateway never connected'
        )
      } catch {
        // Native log bridge unavailable (non-Wails shell).
      }

      failDesktopBoot(detail)
    }, BOOT_WATCHDOG_MS)

    const offState = gateway.onState(st => {
      // Mirror to the composer only while the primary is the active profile —
      // a background secondary reconnect mustn't flip the foreground state.
      reportPrimaryGatewayState(st)

      if (st === 'open') {
        reconnectAttempt = 0
        reauthNotified = false
        escalated = false
        clearReconnectTimer()

        // A revalidate-driven reconnect can rebuild the backend in place when the
        // cached remote was found dead, which re-drives the boot-progress overlay.
        // Unlike the initial boot, nothing calls completeDesktopBoot() afterwards,
        // so dismiss it here once we're open again — otherwise the overlay sticks
        // at ~94%. A no-op on a normal (non-rebuild) reconnect.
        if (bootCompleted) {
          completeDesktopBoot()
        }
      } else if (bootCompleted && (st === 'closed' || st === 'error')) {
        // The socket dropped after a healthy boot (typically sleep/wake). Try
        // to bring it back instead of leaving the composer stuck disabled.
        scheduleReconnect()
      }
    })

    const offEvent = gateway.onEvent(event => callbacksRef.current.handleGatewayEvent(event))

    // Wake signals: power resume (macOS/Windows), network coming back, and the
    // window regaining focus/visibility. Each nudges an immediate reconnect.
    const offPowerResume = desktop.onPowerResume?.(() => reconnectNow())

    const onOnline = () => reconnectNow()

    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        reconnectNow()
      }
    }

    window.addEventListener('online', onOnline)
    document.addEventListener('visibilitychange', onVisible)

    // Keep live pool backends alive while this window is open (the main process
    // can't observe the direct renderer↔backend WS). No-op for the primary.
    const keepaliveTimer = setInterval(() => {
      touchActiveGatewayBackend()
      touchSecondaryGateways()
    }, 60_000)

    // Bound concurrency cost to live work: keep a background socket only while
    // its profile has a running (working) or blocked (needs-input) session.
    // Once that profile goes idle its socket is dropped and its backend is free
    // to idle-reap. The active profile is always spared.
    const recomputeKeptGateways = () => {
      const live = new Set([...$workingSessionIds.get(), ...$attentionSessionIds.get()])
      const keep = new Set<string>()

      for (const session of $sessions.get()) {
        if (live.has(session.id)) {
          keep.add(normalizeProfileKey(session.profile))
        }
      }

      pruneSecondaryGateways(keep)
    }

    const offWorking = $workingSessionIds.subscribe(() => recomputeKeptGateways())
    const offAttention = $attentionSessionIds.subscribe(() => recomputeKeptGateways())
    const offActiveProfile = $activeGatewayProfile.subscribe(() => recomputeKeptGateways())

    const offWindowState = desktop.onWindowStateChanged?.(payload => {
      const current = $connection.get()

      if (current) {
        publish({ ...current, ...payload })
      }
    })

    const offExit = desktop.onBackendExit(() => {
      if ($desktopBoot.get().running || $desktopBoot.get().visible) {
        failDesktopBoot(translateNow('boot.errors.backgroundExitedDuringStartup'))
      }

      notify({
        kind: 'error',
        title: translateNow('boot.errors.backendStopped'),
        message: translateNow('boot.errors.backgroundExited'),
        durationMs: 0
      })
    })

    async function boot() {
      // Declared OUTSIDE the try: the catch below logs the failure, and a
      // block-scoped `const log` inside `try` is not visible there — that threw
      // "ReferenceError: log is not defined" and skipped failDesktopBoot +
      // notifyError entirely, so a failed boot produced an unhandled rejection
      // instead of the recovery UI.
      const log = (msg: string) => {
        console.log(msg)

        try {
          ;(window as { go?: { main?: { App?: { WriteFrontendLog?: (m: string) => void } } } }).go?.main?.App?.WriteFrontendLog?.(
            msg
          )
        } catch {
          // Native log bridge unavailable (non-Wails shell).
        }
      }

      try {
        log('[Boot] Step 1: getting connection...')
        const conn = await desktop.getConnection()
        log('[Boot] Step 1 OK: got connection:' + JSON.stringify(conn))

        if (cancelled) {
          log('[Boot] cancelled after step 1')

          return
        }

        setDesktopBootStep({
          phase: 'renderer.gateway.connect',
          message: translateNow('boot.steps.connectingGateway'),
          progress: 95
        })
        publish(conn)
        // Mint a fresh WS URL right before connecting. For OAuth gateways the
        // ticket is single-use with a short TTL, so the ticket baked into
        // conn.wsUrl is stale; resolveGatewayWsUrl() re-mints it and, on
        // failure, throws a reauth error rather than connecting with a dead
        // ticket (which would surface as an opaque "connection closed").
        log('[Boot] Step 2: resolving WS URL...')
        const wsUrl = await resolveGatewayWsUrl(desktop, conn)
        log('[Boot] Step 2 OK: wsUrl=' + wsUrl)

        // A "port 0" WS URL means the backend never announced its port —
        // the Go shell hands out ws://127.0.0.1:0 before/instead of a real
        // announcement (canonical case: the spawned python died instantly,
        // e.g. the MS Store python3.exe stub). Connecting to port 0 hangs
        // forever; fail fast with an actionable message instead.
        if (/:0\/api\/ws/.test(wsUrl)) {
          throw new Error(
            'The backend started but never announced its port (ws URL is ' + wsUrl +
            '). The Python backend process likely died at startup. Check ' +
            '%TEMP%\\wails-debug.log and ~/.alice/logs/agent.log.'
          )
        }

        log('[Boot] Step 3: connecting WS...')
        await gateway.connect(wsUrl)
        log('[Boot] Step 3 OK: WS connected!')

        if (cancelled) {
          log('[Boot] cancelled after step 3')

          return
        }

        // Record which profile the primary (window) backend booted as, so
        // same-profile resumes are no-op swaps and any reconnect targets the
        // right backend. Best-effort: a missing preference means "default".
        log('[Boot] Step 3.5: get profile...')

        try {
          const pref = await desktop.profile?.get?.()
          const profileKey = (pref?.profile ?? '').trim() || 'default'
          $activeGatewayProfile.set(profileKey)
          setPrimaryGateway(gateway, profileKey)
          void ensureGatewayForProfile(profileKey)
          log('[Boot] Step 3.5 OK')
        } catch (e) {
          log('[Boot] Step 3.5 error: ' + ((e as { message?: string })?.message || String(e)))
          $activeGatewayProfile.set('default')
        }

        setDesktopBootStep({
          phase: 'renderer.config',
          message: translateNow('boot.steps.loadingSettings'),
          progress: 97
        })
        log('[Boot] Step 4: ensureDefaultWorkspaceCwd...')
        await ensureDefaultWorkspaceCwd()
        log('[Boot] Step 4 OK')
        log('[Boot] Step 4.1: desktopDefaultCwd...')

        const remoteDefault = await desktopDefaultCwd().catch((e) => {
          log('[Boot] Step 4.1 error: ' + (e?.message || String(e)))

          return null
        })

        log('[Boot] Step 4.1 OK: ' + JSON.stringify(remoteDefault))

        if (remoteDefault?.cwd && !$activeSessionId.get() && !$currentCwd.get()) {
          log('[Boot] Step 4.2: setting cwd...')
          setCurrentCwd(remoteDefault.cwd)
          setCurrentBranch(remoteDefault.branch || '')
          log('[Boot] Step 4.2 OK')
        }

        log('[Boot] Step 5: refreshAliceConfig...')
        await callbacksRef.current.refreshAliceConfig()
        log('[Boot] Step 5 OK')

        if (cancelled) {
          log('[Boot] cancelled after step 5')

          return
        }

        setDesktopBootStep({
          phase: 'renderer.sessions',
          message: translateNow('boot.steps.loadingSessions'),
          progress: 99
        })
        log('[Boot] Step 6: refreshSessions...')
        // refreshSessions can hang on large profiles or WebKit fetch quirks.
        // Don't let it block the boot — the sidebar repopulates on the next
        // interaction anyway. Timeout at 8s then proceed.
        await Promise.race([
          callbacksRef.current.refreshSessions(),
          new Promise<void>((_, reject) => setTimeout(() => reject(new Error('refreshSessions timeout (8s)')), 8000))
        ]).catch((err) => {
          log('[Boot] Step 6 TIMEOUT/ERROR: ' + (err?.message || String(err)))
          // Non-fatal: continue boot without sessions loaded
        })
        log('[Boot] Step 6 DONE (or timed out)')
        clearTimeout(bootWatchdog)
        completeDesktopBoot()
        bootCompleted = true
        log('[Boot] COMPLETE!')
      } catch (err) {
        if (!cancelled) {
          const message = err instanceof Error ? err.message : String(err)
          const stack = err instanceof Error ? err.stack : ''
          log('[Boot] FAILED at step: ' + message)
          log('[Boot] FAILED stack: ' + stack)
          failDesktopBoot(message)
          notifyError(err, translateNow('boot.errors.desktopBootFailed'))
          setSessionsLoading(false)
        }
      }
    }

    void boot()

    return () => {
      cancelled = true
      clearTimeout(bootWatchdog)
      clearReconnectTimer()
      clearInterval(keepaliveTimer)
      offWorking()
      offAttention()
      offActiveProfile()
      window.removeEventListener('online', onOnline)
      document.removeEventListener('visibilitychange', onVisible)
      offPowerResume?.()
      offState()
      offEvent()
      offExit()
      offWindowState?.()
      offBootProgress()
      closeSecondaryGateways()
      gateway.close()
      publish(null)
      callbacksRef.current.onGatewayReady(null)
      setPrimaryGateway(null)
      $gateway.set(null)
    }
  }, [])
}
