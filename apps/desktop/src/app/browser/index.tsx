import { useStore } from '@nanostores/react'
import { useEffect, useRef, useState } from 'react'

import { requestComposerFocus, requestComposerInsert } from '@/app/chat/composer/focus'
import { Codicon } from '@/components/ui/codicon'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { openExternalLink } from '@/lib/external-link'
import { IS_MAC } from '@/lib/keybinds/combo'
import { cn } from '@/lib/utils'
import {
  $browserConsole,
  $browserState,
  type BrowserState,
  recordBrowserConsoleError,
  setBrowserOpen,
  setBrowserState
} from '@/store/browser'
import {
  $browserHistory,
  $browserHistoryImporting,
  clearBrowserHistory,
  importBrowserHistory
} from '@/store/browser-history'
import { surfaceLayerPresent, watchSurfaceLayers } from '@/store/browser-surface'
import {
  $activeBrowserTabId,
  $browserTabs,
  activateBrowserTab,
  closeBrowserTab,
  openFileTab,
  openWebTab,
  updateBrowserTabTitle,
  updateBrowserTabUrl,
  upsertBrowserTab
} from '@/store/browser-tabs'
import { notify } from '@/store/notifications'
import { $gatewayState } from '@/store/session'
import { openWorkbench } from '@/store/workbench'

import { FileTabView } from './file-tab'
import { type SurfaceController } from './surface-controller'
import { SurfaceBrowserView } from './surface-view'

/** How long we wait for the native surface before falling back to an iframe. */
export const FALLBACK_AFTER_MS = 8_000

function normalizeDraft(raw: string): string {
  const trimmed = raw.trim()

  if (!trimmed) {
    return ''
  }

  return /^[a-z][a-z0-9+.-]*:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`
}

function debugBrowser(message: string): void {
  try {
    ;(window as unknown as { go?: { main?: { App?: { WriteFrontendLog?: (msg: string) => void } } } })
      .go?.main?.App?.WriteFrontendLog?.(`[browser] ${message}`)
  } catch {
    // Diagnostics only.
  }
}

export function BrowserPane({ visible, showTabStrip = true }: { visible: boolean; showTabStrip?: boolean }) {
  const tabs = useStore($browserTabs)
  const activeId = useStore($activeBrowserTabId)
  const state = useStore($browserState)
  const consoleState = useStore($browserConsole)
  const history = useStore($browserHistory)
  const importingHistory = useStore($browserHistoryImporting)

  const hostRef = useRef<HTMLDivElement | null>(null)
  const mountedRef = useRef(false)
  const wasVisibleRef = useRef(false)
  const [mounting, setMounting] = useState(false)
  const [fallback, setFallback] = useState(false)
  const [iframeSrc, setIframeSrc] = useState('')
  const [draft, setDraft] = useState('')
  const [findOpen, setFindOpen] = useState(false)
  const [findQuery, setFindQuery] = useState('')
  const [findResult, setFindResult] = useState<{ count: number; found: boolean }>({ count: 0, found: false })
  const [zoom, setZoom] = useState(100)
  const [inspectMode, setInspectMode] = useState(false)
  const [inspectResult, setInspectResult] = useState<{ selector: string; tag: string; text: string } | null>(null)
  const [pageComment, setPageComment] = useState('')

  const [dialog, setDialog] = useState<{
    type: string
    message: string
    defaultPrompt?: string
  } | null>(null)

  const [dialogPrompt, setDialogPrompt] = useState('')
  const [authOpen, setAuthOpen] = useState(false)
  const [authUser, setAuthUser] = useState('')
  const [authPass, setAuthPass] = useState('')

  const [httpAuth, setHttpAuth] = useState<{
    origin?: string
    realm?: string
    scheme?: string
    url?: string
  } | null>(null)

  const [webauthnCount, setWebauthnCount] = useState(0)
  const cookieInputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    if (!inspectMode) {return}

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') {return}
      setInspectMode(false)
      setInspectResult(null)
    }

    window.addEventListener('keydown', onKeyDown)

    return () => window.removeEventListener('keydown', onKeyDown)
  }, [inspectMode])

  const active = tabs.find(tab => tab.id === activeId) ?? null
  const isWeb = active?.kind === 'web'
  const webUrl = active?.kind === 'web' ? active.url : ''
  // The native view paints above the DOM, so any dialog/menu/palette on screen
  // forces it off until that layer closes. Read from the DOM (Radix marks its
  // open content) so a stale React counter can never leave it hidden.
  const [overlayLayer, setOverlayLayer] = useState(surfaceLayerPresent)
  useEffect(() => watchSurfaceLayers(setOverlayLayer), [])
  // The surface owns the pane. The legacy GTK view is deliberately not mounted:
  // when it failed to embed it left a blank rectangle with no way to tell what
  // happened, which is worse than an iframe with a visible reason.
  const nativeVisible = false

  const browser = typeof window === 'undefined' ? undefined : window.aliceDesktop?.browser
  const available = Boolean(browser)

  // Alice's own Chromium, streamed into the pane (see surface-controller.ts).
  // When it is up, it *is* the browser the agent drives, so the pane's chrome
  // and address bar talk to it instead of the legacy native WebKit view.
  const gatewayState = useStore($gatewayState)
  const [surfaceEnabled, setSurfaceEnabled] = useState(true)
  const [surfaceReady, setSurfaceReady] = useState(false)
  const [surfaceFailure, setSurfaceFailure] = useState('')
  const [surfaceAttempt, setSurfaceAttempt] = useState(0)
  const surfaceRef = useRef<SurfaceController | null>(null)

  useEffect(() => {
    if (!surfaceReady || !visible) {return}

    let cancelled = false

    const poll = async () => {
      const result = (await surfaceRef.current?.act('dialogs')) as
        | { data?: { dialog?: { type?: string; message?: string; defaultPrompt?: string } | null } }
        | undefined

      const authResult = (await surfaceRef.current?.act('auth')) as
        | { data?: { auth?: { origin?: string; realm?: string; scheme?: string; url?: string } | null } }
        | undefined

      const next = result?.data?.dialog

      if (cancelled) {return}

      if (next) {
        setDialog({
          defaultPrompt: next.defaultPrompt || '',
          message: next.message || '',
          type: next.type || 'alert'
        })
      } else {
        setDialog(null)
      }

      setHttpAuth(authResult?.data?.auth ?? null)
    }

    void poll()

    const timer = window.setInterval(() => {
      if (!document.hidden) {void poll()}
    }, 1_000)

    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [surfaceReady, visible])

  useEffect(() => {
    if (dialog?.type === 'prompt') {setDialogPrompt(dialog.defaultPrompt || '')}
  }, [dialog?.defaultPrompt, dialog?.message, dialog?.type])

  useEffect(() => {
    if (!surfaceReady) {return}

    let cancelled = false

    const poll = async () => {
      const result = (await surfaceRef.current?.act('webauthn_status')) as
        | { data?: { count?: number } }
        | undefined

      const count = result?.data?.count

      if (!cancelled && typeof count === 'number') {setWebauthnCount(count)}
    }

    void poll()

    const timer = window.setInterval(() => {
      if (!document.hidden) {void poll()}
    }, 5_000)

    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [surfaceReady])

  const clearPasskeys = async () => {
    await surfaceRef.current?.act('webauthn_clear')
    setWebauthnCount(0)
    notify({ durationMs: 2_000, kind: 'success', message: 'Virtual passkeys cleared' })
  }

  const retrySurface = () => {
    setSurfaceFailure('')
    setSurfaceEnabled(true)
    setSurfaceReady(false)
    setSurfaceAttempt(attempt => attempt + 1)
  }

  const usePlainPreview = () => {
    setSurfaceReady(false)
    setSurfaceEnabled(false)
  }

  const copySurfaceDiagnostics = async () => {
    const diagnostics = [
      "Alice's browser diagnostics",
      `error: ${surfaceFailure}`,
      `gateway: ${gatewayState}`,
      `url: ${active?.kind === 'web' ? active.url : ''}`,
      `user agent: ${typeof navigator === 'undefined' ? '' : navigator.userAgent}`
    ].join('\n')

    try {
      await navigator.clipboard.writeText(diagnostics)
      notify({ durationMs: 2_000, kind: 'success', message: 'Diagnostics copied' })
    } catch {
      notify({ kind: 'error', message: 'Could not copy diagnostics' })
    }
  }

  // The surface is a gateway feature: without a live socket (tests, boot,
  // remote shells) keep the legacy native/iframe pane instead of showing a
  // spinner that can never resolve.
  const useSurface = surfaceEnabled && gatewayState === 'open' && visible

  const rect = () => {
    const element = hostRef.current

    if (!element) {
      return null
    }

    const bounds = element.getBoundingClientRect()

    // GTK positions widgets in window-logical pixels. WebKit's
    // getBoundingClientRect() under CSS `zoom` (our display scale) already
    // reports those post-zoom values — `innerWidth` stays pre-zoom — so the
    // rect goes through untouched. Dividing by zoom would shrink and shift it.
    return {
      height: Math.round(bounds.height),
      width: Math.round(bounds.width),
      x: Math.round(bounds.left),
      y: Math.round(bounds.top)
    }
  }

  // Opening the drawer with no tabs gives the user a blank tab to type into.
  // Closing the last tab leaves nothing to show, so the drawer closes with it.
  // These two rules must live in ONE effect: with two effects, the second saw
  // the pre-creation `tabs.length === 0` from the same render and closed the
  // drawer immediately after the first one created the blank tab. Clicking
  // Browser from the New tab page therefore flashed the panel closed and put
  // the fresh tab into "Recently closed".
  useEffect(() => {
    if (!visible) {
      wasVisibleRef.current = false

      return
    }

    if (!wasVisibleRef.current) {
      wasVisibleRef.current = true

      if (tabs.length === 0) {
        openWebTab('')
      }

      return
    }

    if (tabs.length === 0) {
      setBrowserOpen(false)
    }
  }, [tabs.length, visible])

  // Address bar shows the engine's real URL for web tabs (the truth after
  // redirects/links); file tabs show their path.
  useEffect(() => {
    if (!isWeb || !active?.url) {
      // File tabs show their path; a blank new tab must NOT inherit the
      // previous page's URL from the shared engine.
      setDraft(active?.url ?? '')

      return
    }

    // The tab is the truth. `state` belongs to the retired native view and can
    // hold a stale URL from an earlier run, which made the bar disagree with
    // the page the surface was actually showing.
    setDraft(active?.url ?? '')
  }, [active?.url, isWeb])

  // State from the native view (url/title/loading) + one bootstrap read.
  useEffect(() => {
    if (!browser) {
      return
    }

    const off = browser.onState((next: BrowserState) => {
      if (next && typeof next === 'object') {
        setBrowserState(next)
      }
    })

    void browser.status().then((next: BrowserState | null) => {
      if (next) {
        setBrowserState(next)
      }
    })

    return off
  }, [browser])

  // Console errors surfaced by the page shim. Kept in the chrome instead of a
  // devtools console: the release build has no inspector.
  useEffect(() => {
    if (!browser) {
      return
    }

    const off = browser.onConsoleError(error => {
      if (error && typeof error === 'object') {
        recordBrowserConsoleError(error)
      }
    })

    return off
  }, [browser])

  // Shortcuts captured by the native surface (it owns the keyboard while the
  // page has focus). Re-dispatch them as real keydowns so the app's single
  // keybind listener handles them exactly like a DOM-originated press.
  useEffect(() => {
    if (!browser) {
      return
    }

    return browser.onShortcut(shortcut => {
      if (shortcut === 'palette') {
        window.dispatchEvent(
          new KeyboardEvent('keydown', {
            bubbles: true,
            cancelable: true,
            code: 'KeyK',
            ctrlKey: !IS_MAC,
            key: 'k',
            metaKey: IS_MAC
          })
        )

        return
      }

      if (shortcut === 'escape') {
        // Escape from the page means "give the keyboard back to the app": the
        // pane's own Escape handling (close the drawer) must NOT also run, or
        // dismissing something inside the page would close the browser.
        browser.blur()
      }
    })
  }, [browser])

  // Release the native surface when the pane unmounts. It never clears the
  // persistent profile (cookies/localStorage stay).
  useEffect(() => {
    return () => browser?.close()
  }, [browser])

  // Show/hide the native surface. It always paints above the WebView content,
  // so it must disappear whenever a React overlay owns the window — and while a
  // file tab is active.
  useEffect(() => {
    browser?.setVisible(nativeVisible)
  }, [browser, nativeVisible])

  // Mount on first open of a web tab, retrying while the Go side waits for the
  // GTK window.
  useEffect(() => {
    if (!browser || !nativeVisible || mountedRef.current) {
      return
    }

    let cancelled = false

    const attempt = (tries: number) => {
      if (cancelled) {
        return
      }

      const bounds = rect()

      if (!bounds) {
        window.setTimeout(() => attempt(tries), 100)

        return
      }

      setMounting(true)
      void browser.mount(bounds).then((next: BrowserState) => {
        if (cancelled) {
          return
        }

        if (next?.ready) {
          mountedRef.current = true
          setMounting(false)
          setBrowserState(next)

          return
        }

        if (tries < 40) {
          window.setTimeout(() => attempt(tries + 1), 250)
        } else {
          setMounting(false)
        }
      })
    }

    window.requestAnimationFrame(() => attempt(0))

    return () => {
      cancelled = true
    }
  }, [browser, nativeVisible])

  // The CDP surface is one Chromium shared by every tab. The controller opens
  // it once, so a tab activated later (agent navigation, a new preview, clicking
  // a tab) must load its URL explicitly — otherwise the address bar shows the
  // page while the canvas still paints the previous one.
  const lastSurfaceNavigationRef = useRef('')
  // Last URL the engine itself reported. Everything else (tab activation, an
  // agent tool call) is a URL we still have to load into it.
  const lastReportedUrlRef = useRef('')
  const navRetryRef = useRef(0)
  useEffect(() => {
    if (!useSurface || !surfaceReady || !active || active.kind !== 'web') {
      return
    }

    const target = active.url ? normalizeDraft(active.url) : ''

    debugBrowser(
      `effect url=${active.url || '-'} target=${target || '-'} last=${lastSurfaceNavigationRef.current || '-'} reported=${lastReportedUrlRef.current || '-'}`
    )

    if (!target || target === 'about:blank' || lastSurfaceNavigationRef.current === target) {
      return
    }

    lastSurfaceNavigationRef.current = target
    debugBrowser(`navigate ${target} (ready=${String(surfaceReady)})`)
    void surfaceRef.current?.act('navigate', { url: target })
  }, [active, active?.kind, active?.url, surfaceReady, useSurface])

  // Watchdog: a navigate that the engine never acknowledges (it stayed on
  // about:blank while the tab says example.com) leaves a blank canvas with no
  // error. Re-issue it a few times before giving up.
  useEffect(() => {
    if (!useSurface || !surfaceReady) {
      return
    }

    const retry = () => {
      const target = active?.kind === 'web' && active.url ? normalizeDraft(active.url) : ''

      if (!target || target === 'about:blank' || navRetryRef.current >= 3) {
        return
      }

      debugBrowser(`retry target=${target} tries=${navRetryRef.current}`)

      if (lastReportedUrlRef.current === target) {
        navRetryRef.current = 0

        return
      }

      navRetryRef.current += 1
      lastSurfaceNavigationRef.current = target
      void surfaceRef.current?.act('navigate', { url: target })
    }

    const timer = window.setInterval(() => {
      if (!document.hidden) {retry()}
    }, 2_500)

    retry()

    return () => window.clearInterval(timer)
  }, [active, active?.kind, active?.url, surfaceReady, useSurface])

  // A web tab with a URL owns the engine: navigating between tabs is a plain
  // load (history is not preserved per tab by design).
  useEffect(() => {
    if (!browser || !nativeVisible || !active || active.kind !== 'web') {
      return
    }

    // A blank tab owns the shared engine too: leaving the previous page under
    // an empty tab reads as a bug.
    const target = active.url ? normalizeDraft(active.url) : 'about:blank'

    if (!target || state.url === target) {
      return
    }

    void browser.navigate(target)
  }, [active, browser, nativeVisible, state.url])

  // Title sync only. Tab URLs are user-owned (submit/activation/agent): letting
  // the engine write them let a late "load finished" from the previous tab
  // hijack the newly activated one.
  useEffect(() => {
    if (!active || active.kind !== 'web' || !state.url || state.loading) {
      return
    }

    const strip = (value: string) => value.replace(/\/$/, '')

    if (strip(state.url) !== strip(active.url)) {
      return
    }

    if (state.title && state.title !== active.title) {
      updateBrowserTabTitle(active.id, state.title)
    }
  }, [active, state.loading, state.title, state.url])

  // If the GTK embedding never comes up (unsupported shell, missing headers,
  // a Wails hierarchy change), degrade to a plain iframe instead of a dead
  // pane. The iframe can't bypass X-Frame-Options, but a local dev server or a
  // framing-friendly page still renders.
  useEffect(() => {
    if (state.ready) {
      setFallback(false)

      return
    }

    if (!nativeVisible || !browser) {
      return
    }

    const timer = window.setTimeout(() => setFallback(true), FALLBACK_AFTER_MS)

    return () => window.clearTimeout(timer)
  }, [browser, nativeVisible, state.ready])

  const showIframe = isWeb && !useSurface

  // Keep the native surface glued to the placeholder while the drawer resizes.
  useEffect(() => {
    if (!browser || !nativeVisible) {
      return
    }

    const element = hostRef.current

    if (!element) {
      return
    }

    const sync = () => {
      const bounds = rect()

      if (bounds) {
        browser.setBounds(bounds)
      }
    }

    const frame = window.requestAnimationFrame(sync)
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(sync)

    observer?.observe(element)
    window.addEventListener('resize', sync)

    return () => {
      window.cancelAnimationFrame(frame)
      observer?.disconnect()
      window.removeEventListener('resize', sync)
    }
  }, [browser, nativeVisible])

  const go = () => {
    const raw = draft.trim()

    if (!raw) {
      return
    }

    // A local path (or file:// URL) opens a file tab in the React previewer —
    // the browser's equivalent of "open file", with no native dialog needed.
    const filePath = raw.startsWith('file://')
      ? raw.slice('file://'.length)
      : raw.startsWith('/')
        ? raw
        : ''

    if (filePath) {
      openFileTab(filePath)

      return
    }

    const target = normalizeDraft(raw)

    if (!active) {
      openWebTab(target)

      return
    }

    if (active.kind === 'file') {
      openWebTab(target)

      return
    }

    updateBrowserTabUrl(active.id, target)

    if (surfaceReady && surfaceRef.current) {
      void surfaceRef.current.act('navigate', { url: target })

      return
    }

    if (state.ready && browser) {
      void browser.navigate(target)

      return
    }

    // Fallback path: the iframe is the page, so move it directly.
    setIframeSrc(target)
  }

  const openExternal = () => {
    const target = active?.kind === 'web' ? active.url : ''

    if (target) {
      openExternalLink(target)
    }
  }

  const siteUrl = active?.kind === 'web' ? active.url : ''

  const siteInfo = (() => {
    if (!siteUrl) {return null}

    try {
      const url = new URL(siteUrl)
      const local = url.hostname === 'localhost' || url.hostname === '127.0.0.1' || url.hostname === '::1'

      return {
        host: url.host,
        local,
        origin: url.origin,
        secure: url.protocol === 'https:' || local,
        protocol: url.protocol.replace(':', '')
      }
    } catch {
      return null
    }
  })()

  const find = (backwards = false) => {
    if (!findQuery.trim() || !surfaceReady || !surfaceRef.current) {return}

    void surfaceRef.current.act('find', { backwards, query: findQuery }).then(result => {
      const payload = result as { data?: { count?: number; found?: boolean } } | undefined

      setFindResult({
        count: Number(payload?.data?.count) || 0,
        found: Boolean(payload?.data?.found)
      })
    })
  }

  const applyZoom = (level: number) => {
    setZoom(level)
    void surfaceRef.current?.act('zoom', { level: level / 100 })
  }

  const applyViewport = (width: number, height: number) => {
    void surfaceRef.current?.act('viewport', { height, width })
  }

  const fitViewport = () => {
    const host = hostRef.current

    if (!host) {return}
    const rect = host.getBoundingClientRect()

    if (rect.width > 200 && rect.height > 200) {
      void surfaceRef.current?.resize(Math.round(rect.width), Math.round(rect.height))
    }
  }

  const inspect = (point: { x: number; y: number }) => {
    if (!surfaceRef.current) {return}

    void surfaceRef.current.act('inspect', point).then(result => {
      const data = (result as { data?: { selector?: string; tag?: string; text?: string } } | undefined)?.data

      if (data) {
        setInspectResult({
          selector: data.selector || '',
          tag: data.tag || '',
          text: data.text || ''
        })
      }
    })
  }

  const importHistory = async () => {
    const result = await importBrowserHistory()

    const summary = result.sources.length
      ? result.sources.map(item => `${item.label} (${item.count})`).join(', ')
      : ''

    notify({
      durationMs: 4_000,
      kind: result.added > 0 ? 'success' : 'info',
      message: result.added > 0 ? `Imported ${result.added} history entries${summary ? `: ${summary}` : ''}` : 'No new history entries found'
    })
  }

  const openHistory = (url: string) => {
    if (!active || active.kind !== 'web') {
      openWebTab(url)

      return
    }

    updateBrowserTabUrl(active.id, url)
    setDraft(url)

    if (surfaceReady && surfaceRef.current) {
      void surfaceRef.current.act('navigate', { url })

      return
    }

    if (state.ready && browser) {
      void browser.navigate(url)

      return
    }

    setIframeSrc(url)
  }

  const respondDialog = (accept: boolean) => {
    void surfaceRef.current?.act('dialog', {
      accept,
      prompt: dialog?.type === 'prompt' ? dialogPrompt : undefined
    })
    setDialog(null)
    setDialogPrompt('')
  }

  const grantPermissions = (permissions: string[]) => {
    if (!siteInfo?.origin) {return}
    void surfaceRef.current?.act('permissions', { origin: siteInfo.origin, permissions })
  }

  const grantSiteMedia = async () => {
    const camera = await window.aliceDesktop?.media?.requestAccess?.('camera')
    const microphone = await window.aliceDesktop?.media?.requestAccess?.('microphone')

    if ((camera && !camera.granted) || (microphone && !microphone.granted)) {
      notify({
        kind: 'warning',
        message: 'The operating system blocked camera or microphone access. Enable it in System Settings > Privacy & Security.'
      })

      return
    }

    grantPermissions(['videoCapture', 'audioCapture'])
  }

  const resetPermissions = () => {
    void surfaceRef.current?.act('permissions_reset')
  }

  const respondHttpAuth = async (choice: 'cancel' | 'provide') => {
    const result = (await surfaceRef.current?.act('auth_respond', {
      choice,
      password: authPass,
      username: authUser
    })) as { success?: boolean; error?: string } | undefined

    if (result?.success === false) {
      if (choice === 'provide') {
        // A document-level challenge can outlive its CDP target. Set the
        // session credentials and reload the document instead.
        const credentials = (await surfaceRef.current?.act('credentials', {
          password: authPass,
          username: authUser
        })) as { success?: boolean; error?: string } | undefined

        if (credentials?.success !== false) {
          const target = httpAuth?.url || siteUrl

          if (target) {
            void surfaceRef.current?.act('navigate', { url: target })
            setHttpAuth(null)
            setAuthPass('')

            return
          }
        }
      }

      notify({ kind: 'error', message: result.error || 'Could not answer the HTTP authentication challenge' })

      return
    }

    setHttpAuth(null)
    setAuthPass('')
  }

  const applyCredentials = async () => {
    if (!authUser.trim()) {return}

    const result = (await surfaceRef.current?.act('credentials', {
      password: authPass,
      username: authUser.trim()
    })) as { success?: boolean; error?: string } | undefined

    if (result?.success === false) {
      notify({ kind: 'error', message: result.error || 'Could not set HTTP credentials' })

      return
    }

    setAuthOpen(false)
    setAuthPass('')
    notify({ durationMs: 2_000, kind: 'success', message: 'HTTP credentials set for this browser session' })
  }

  const clearCookies = () => {
    if (!siteUrl) {return}
    void surfaceRef.current?.act('cookies_clear', { url: siteUrl })
  }

  const importCookies = async (file: File) => {
    const text = await file.text()
    const cookies: Array<Record<string, unknown>> = []

    try {
      const parsed = JSON.parse(text) as unknown

      if (Array.isArray(parsed)) {cookies.push(...(parsed as Array<Record<string, unknown>>))}
    } catch {
      // Netscape cookies.txt: domain, includeSubdomains, path, secure, expires, name, value
      for (const line of text.split(/\r?\n/)) {
        if (!line || line.startsWith('#')) {continue}
        const parts = line.split('\t')

        if (parts.length < 7) {continue}
        cookies.push({
          domain: parts[0],
          expires: Number(parts[4]) || undefined,
          httpOnly: parts[1] === 'TRUE',
          name: parts[5],
          path: parts[2],
          secure: parts[3] === 'TRUE',
          value: parts[6]
        })
      }
    }

    if (cookies.length > 0) {
      await surfaceRef.current?.act('cookies_import', { cookies })
    }
  }

  const loadExtensions = async () => {
    const paths = await window.aliceDesktop?.selectPaths?.({
      directories: true,
      multiple: true,
      title: 'Load browser extensions'
    })

    if (!paths?.length || !surfaceRef.current) {return}

    await surfaceRef.current.act('extensions_set', { paths })
    await surfaceRef.current.restart()
  }

  const addInspectComment = () => {
    if (!inspectResult) {return}
    const note = pageComment.trim()
    const text = `Browser comment on \`${inspectResult.selector || inspectResult.tag}\`${inspectResult.text ? `\n\n> ${inspectResult.text}` : ''}${note ? `\n\n${note}` : ''}`

    requestComposerInsert(text, { mode: 'block' })
    requestComposerFocus('main')
    setPageComment('')
    setInspectResult(null)
    setInspectMode(false)
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Tabs */}
      {showTabStrip ? (
      <div className="flex h-8 shrink-0 items-stretch gap-0.5 overflow-x-auto border-b border-(--ui-stroke-tertiary) px-1 pt-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {tabs.map(tab => {
          const isActive = tab.id === activeId

          return (
            <div
              className={cn(
                'group/tab flex min-w-0 max-w-44 shrink-0 items-center gap-1 rounded-t-sm border border-b-0 px-2 text-[0.7rem]',
                isActive
                  ? 'border-(--ui-stroke-secondary) bg-(--ui-bg-editor) text-foreground'
                  : 'border-transparent text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
              )}
              data-browser-tab={tab.id}
              data-browser-tab-active={isActive ? 'true' : 'false'}
              key={tab.id}
            >
              <button
                className="min-w-0 flex-1 truncate text-left"
                onClick={() => {
                  activateBrowserTab(tab.id)
                }}
                title={tab.url}
                type="button"
              >
                {tab.title || tab.url || 'New tab'}
              </button>
              <button
                aria-label={`Close ${tab.title || tab.url || 'tab'}`}
                className="grid size-4 shrink-0 place-items-center rounded-sm opacity-0 hover:bg-(--ui-control-hover-background) group-hover/tab:opacity-100"
                onClick={() => {
                  // Also close the page in the engine: the React tab list used
                  // to be the only thing closed, so Chromium pages accumulated.
                  if (tab.kind === 'web' && tab.url) {
                    void surfaceRef.current?.act('tab_close', { target: tab.url })
                  }

                  closeBrowserTab(tab.id)
                }}
                type="button"
              >
                ×
              </button>
            </div>
          )
        })}
        <button
          aria-label="New tab"
          className="grid size-7 shrink-0 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
          onClick={() => openWebTab('')}
          type="button"
        >
          ＋
        </button>
      </div>
      ) : null}

      {/* Chrome: nav + address + status */}
      <div className="flex h-9 shrink-0 items-center gap-1.5 border-b border-(--ui-stroke-tertiary) px-2">
        <button
          aria-label="Back"
          className="grid size-6 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
          onClick={() => (surfaceReady && surfaceRef.current ? void surfaceRef.current.act('back') : browser?.back())}
          type="button"
        >
          <Codicon name="arrow-left" size="0.85rem" />
        </button>
        <button
          aria-label="Forward"
          className="grid size-6 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
          onClick={() => (surfaceReady && surfaceRef.current ? void surfaceRef.current.act('forward') : browser?.forward())}
          type="button"
        >
          <Codicon name="arrow-right" size="0.85rem" />
        </button>
        <button
          aria-label={state.loading ? 'Stop' : 'Reload'}
          className="grid size-6 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
          onClick={() =>
            surfaceReady && surfaceRef.current
              ? void surfaceRef.current.act('reload')
              : state.loading
                ? browser?.stop()
                : browser?.reload()
          }
          type="button"
        >
          <Codicon name={state.loading ? 'close' : 'refresh'} size="0.85rem" />
        </button>

        {consoleState.count > 0 ? (
          <span
            className="flex shrink-0 items-center gap-1 rounded-sm border border-(--ui-red) px-1.5 py-0.5 text-[0.66rem] text-(--ui-red)"
            title={consoleState.last?.message ?? 'Console errors'}
          >
            ⚠ {consoleState.count}
          </span>
        ) : null}

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              aria-label="Site information"
              className="grid size-6 shrink-0 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
              type="button"
            >
              <Codicon name={siteInfo?.secure ? 'lock' : siteInfo?.local ? 'home' : 'globe'} size="0.8rem" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-64">
            <DropdownMenuLabel>{siteInfo?.secure ? 'Connection is secure' : 'Site information'}</DropdownMenuLabel>
            <div className="px-2.5 pb-2 text-[0.68rem] text-muted-foreground">
              {siteInfo ? (
                <>
                  <div className="truncate text-foreground">{siteInfo.host}</div>
                  <div>
                    {siteInfo.local
                      ? 'Local address on this computer'
                      : siteInfo.secure
                        ? 'HTTPS connection'
                        : 'Not secure — do not enter passwords'}
                  </div>
                </>
              ) : (
                'No page loaded'
              )}
            </div>
            {siteUrl ? (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => void navigator.clipboard?.writeText(siteUrl)}>
                  Copy link
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={openExternal}>Open in default browser</DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuLabel>Permissions</DropdownMenuLabel>
                <DropdownMenuItem onSelect={() => void grantSiteMedia()}>
                  Allow camera & microphone
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => grantPermissions(['geolocation'])}>Allow location</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => grantPermissions(['notifications'])}>
                  Allow notifications
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => grantPermissions(['clipboardReadWrite'])}>
                  Allow clipboard
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={resetPermissions}>Reset permissions</DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={clearCookies}>Clear cookies for this site</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => cookieInputRef.current?.click()}>
                  Import cookies from file…
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => void loadExtensions()}>
                  Load browser extension…
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setAuthOpen(true)}>
                  HTTP auth credentials…
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuLabel>Passkeys</DropdownMenuLabel>
                <DropdownMenuItem disabled>{webauthnCount} virtual passkey(s) saved</DropdownMenuItem>
                <DropdownMenuItem disabled={webauthnCount === 0} onSelect={() => void clearPasskeys()}>
                  Clear virtual passkeys
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem disabled={importingHistory} onSelect={() => void importHistory()}>
                  {importingHistory ? 'Importing history…' : 'Import browser history…'}
                </DropdownMenuItem>
                <DropdownMenuItem disabled={history.length === 0} onSelect={clearBrowserHistory}>
                  Clear imported history
                </DropdownMenuItem>
              </>
            ) : null}
          </DropdownMenuContent>
        </DropdownMenu>

        <input
          accept=".json,.txt"
          className="hidden"
          onChange={event => {
            const file = event.target.files?.[0]

            if (file) {void importCookies(file)}
            event.target.value = ''
          }}
          ref={cookieInputRef}
          type="file"
        />

        <form
          className="min-w-0 flex-1"
          onSubmit={event => {
            event.preventDefault()
            go()
          }}
        >
          <input
            aria-label="Address"
            className="h-6 w-full rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-2 text-[0.72rem] text-foreground outline-none placeholder:text-(--ui-text-tertiary) focus:border-(--ui-stroke-secondary)"
            onChange={event => setDraft(event.target.value)}
            // Browser behaviour: focusing the address bar selects the URL, so
            // typing replaces it instead of appending to the current page.
            onFocus={event => event.currentTarget.select()}
            placeholder="Search or enter address"
            spellCheck={false}
            value={draft}
          />
        </form>

        <button
          aria-label="Find in page"
          className="grid size-6 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground disabled:opacity-40"
          disabled={!surfaceReady}
          onClick={() => setFindOpen(open => !open)}
          type="button"
        >
          <Codicon name="search" size="0.85rem" />
        </button>
        <button
          aria-label="Comment on part of the page"
          aria-pressed={inspectMode}
          className={`grid size-6 place-items-center rounded-sm hover:bg-(--chrome-action-hover) hover:text-foreground disabled:opacity-40 ${inspectMode ? 'bg-(--chrome-action-hover) text-foreground' : 'text-(--ui-text-tertiary)'}`}
          disabled={!surfaceReady}
          onClick={() => {
            setInspectMode(open => !open)
            setInspectResult(null)
          }}
          type="button"
        >
          <Codicon name="inspect" size="0.85rem" />
        </button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              aria-label="Browser options"
              className="grid size-6 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
              type="button"
            >
              <Codicon name="settings-gear" size="0.85rem" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-52">
            <DropdownMenuLabel>Zoom</DropdownMenuLabel>
            {[50, 75, 100, 125, 150].map(level => (
              <DropdownMenuItem key={level} onSelect={() => applyZoom(level)}>
                {level}% {zoom === level ? '✓' : ''}
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Viewport</DropdownMenuLabel>
            <DropdownMenuItem onSelect={() => applyViewport(1280, 800)}>Desktop 1280×800</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => applyViewport(1440, 900)}>Laptop 1440×900</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => applyViewport(768, 1024)}>Tablet 768×1024</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => applyViewport(390, 844)}>Phone 390×844</DropdownMenuItem>
            <DropdownMenuItem onSelect={fitViewport}>Fit to pane</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => void surfaceRef.current?.act('hard_reload')}>
              Reload without cache
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <button
          aria-label="Open in external browser"
          className="grid size-6 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground disabled:opacity-40"
          disabled={!active || active.kind !== 'web' || !active.url}
          onClick={openExternal}
          type="button"
        >
          <Codicon name="link-external" size="0.85rem" />
        </button>
      </div>

      {findOpen ? (
        <div className="flex h-8 shrink-0 items-center gap-1 border-b border-(--ui-stroke-tertiary) bg-(--ui-bg-tertiary) px-2">
          <Codicon name="search" size="0.75rem" />
          <input
            aria-label="Find in page"
            autoFocus
            className="h-5 min-w-0 flex-1 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.7rem] text-foreground outline-none"
            onChange={event => setFindQuery(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter') {
                event.preventDefault()
                find(event.shiftKey)
              } else if (event.key === 'Escape') {
                setFindOpen(false)
              }
            }}
            placeholder="Find in page"
            value={findQuery}
          />
          <span className="min-w-10 text-center text-[0.66rem] tabular-nums text-(--ui-text-tertiary)">
            {findResult.count > 0 ? `${findResult.count}` : '0'}
          </span>
          <button
            aria-label="Previous match"
            className="grid size-5 place-items-center rounded-sm hover:bg-(--chrome-action-hover)"
            onClick={() => find(true)}
            type="button"
          >
            <Codicon name="arrow-up" size="0.7rem" />
          </button>
          <button
            aria-label="Next match"
            className="grid size-5 place-items-center rounded-sm hover:bg-(--chrome-action-hover)"
            onClick={() => find(false)}
            type="button"
          >
            <Codicon name="arrow-down" size="0.7rem" />
          </button>
          <button
            aria-label="Close find bar"
            className="grid size-5 place-items-center rounded-sm hover:bg-(--chrome-action-hover)"
            onClick={() => setFindOpen(false)}
            type="button"
          >
            <Codicon name="close" size="0.7rem" />
          </button>
        </div>
      ) : null}

      <div className="relative min-h-0 flex-1 overflow-hidden bg-(--ui-bg-editor)">
        {surfaceFailure && surfaceEnabled && surfaceReady ? (
          <div className="absolute inset-x-0 top-0 z-30 flex items-center gap-2 border-b border-(--ui-stroke-secondary) bg-(--ui-bg-elevated) px-2 py-1 text-[0.66rem] text-(--ui-text-secondary) shadow-sm">
            <Codicon name="error" size="0.75rem" />
            <span className="min-w-0 flex-1 truncate" title={surfaceFailure}>
              {surfaceFailure}
            </span>
            <button
              className="shrink-0 rounded-sm bg-(--theme-primary) px-2 py-0.5 text-[0.64rem] text-background"
              onClick={retrySurface}
              type="button"
            >
              Retry
            </button>
            <button
              className="shrink-0 rounded-sm px-1.5 py-0.5 text-[0.64rem] hover:bg-(--chrome-action-hover)"
              onClick={() => setSurfaceFailure('')}
              type="button"
            >
              Dismiss
            </button>
          </div>
        ) : null}
        {surfaceFailure && surfaceEnabled && !surfaceReady ? (
          <div className="absolute inset-0 z-30 flex flex-col items-center justify-center gap-3 bg-(--ui-bg-editor) px-6 text-center">
            <Codicon name="error" size="1.4rem" />
            <div className="text-[0.82rem] font-medium text-foreground">Alice&apos;s browser didn&apos;t start</div>
            <div className="max-w-md break-words text-[0.7rem] leading-relaxed text-(--ui-text-secondary)">
              {surfaceFailure}
            </div>
            <div className="flex flex-wrap items-center justify-center gap-2">
              <button
                className="rounded-sm bg-(--theme-primary) px-2.5 py-1 text-[0.68rem] text-background"
                onClick={retrySurface}
                type="button"
              >
                Retry
              </button>
              <button
                className="rounded-sm border border-(--ui-stroke-secondary) px-2.5 py-1 text-[0.68rem] text-foreground hover:bg-(--chrome-action-hover)"
                onClick={usePlainPreview}
                type="button"
              >
                Use plain preview
              </button>
              {active?.kind === 'web' && active.url ? (
                <button
                  className="rounded-sm border border-(--ui-stroke-secondary) px-2.5 py-1 text-[0.68rem] text-foreground hover:bg-(--chrome-action-hover)"
                  onClick={openExternal}
                  type="button"
                >
                  Open in system browser
                </button>
              ) : null}
              <button
                className="rounded-sm px-2.5 py-1 text-[0.68rem] text-muted-foreground hover:bg-(--chrome-action-hover)"
                onClick={() => void copySurfaceDiagnostics()}
                type="button"
              >
                Copy diagnostics
              </button>
            </div>
            <details className="max-w-md text-left text-[0.64rem] text-(--ui-text-tertiary)">
              <summary className="cursor-pointer select-none">Details</summary>
              <pre className="mt-1 max-h-28 overflow-auto whitespace-pre-wrap break-words rounded-sm bg-(--ui-bg-tertiary) p-2 font-mono">
                {surfaceFailure}
              </pre>
            </details>
          </div>
        ) : null}
        {useSurface && !surfaceReady && !surfaceFailure ? (
          <div className="absolute inset-0 z-20 flex flex-col items-center justify-center gap-2 bg-(--ui-bg-editor) text-[0.7rem] text-(--ui-text-secondary)">
            <Codicon name="loading" size="1rem" spinning />
            Starting Alice&apos;s browser…
          </div>
        ) : null}
        {active?.kind === 'web' &&
        (!active.url || active.url === 'about:blank') &&
        surfaceEnabled &&
        !surfaceFailure &&
        !(useSurface && !surfaceReady) ? (
          <div className="absolute inset-0 z-10 overflow-y-auto bg-(--ui-bg-editor) p-6">
            <div className="mx-auto flex max-w-2xl flex-col gap-3">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-[0.8rem] font-medium text-foreground">Recent history</div>
                  <div className="text-[0.68rem] text-muted-foreground">
                    Imported from the browsers on this computer.
                  </div>
                </div>
                <button
                  className="rounded-sm border border-(--ui-stroke-secondary) px-2 py-1 text-[0.66rem] text-foreground hover:bg-(--chrome-action-hover)"
                  disabled={importingHistory}
                  onClick={() => void importHistory()}
                  type="button"
                >
                  {importingHistory ? 'Importing…' : 'Import history'}
                </button>
              </div>
              {history.length === 0 ? (
                <div className="rounded-md border border-(--ui-stroke-tertiary) px-3 py-6 text-center text-[0.7rem] text-muted-foreground">
                  No imported history yet.
                </div>
              ) : (
                <div className="grid gap-1">
                  {history.slice(0, 12).map(entry => (
                    <button
                      className="flex min-w-0 items-center gap-2 rounded-md border border-(--ui-stroke-tertiary) px-2.5 py-1.5 text-left hover:bg-(--chrome-action-hover)"
                      key={entry.url}
                      onClick={() => openHistory(entry.url)}
                      type="button"
                    >
                      <Codicon className="shrink-0 text-(--ui-text-tertiary)" name="globe" size="0.75rem" />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[0.7rem] text-foreground">
                          {entry.title || entry.url}
                        </span>
                        <span className="block truncate text-[0.62rem] text-muted-foreground">{entry.url}</span>
                      </span>
                      <span className="shrink-0 text-[0.6rem] text-muted-foreground">{entry.sourceLabel}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : null}
        {httpAuth ? (
          <div className="absolute inset-0 z-40 flex items-center justify-center bg-black/30 px-4">
            <div className="flex w-full max-w-sm flex-col gap-2 rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-elevated) p-3 shadow-xl">
              <div className="text-[0.74rem] font-medium text-foreground">
                Sign in to {httpAuth.origin || httpAuth.realm || 'this site'}
              </div>
              {httpAuth.realm ? (
                <div className="text-[0.66rem] text-muted-foreground">The site says: “{httpAuth.realm}”</div>
              ) : null}
              <input
                autoFocus
                className="h-6 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.7rem] text-foreground outline-none"
                onChange={event => setAuthUser(event.target.value)}
                placeholder="User name"
                value={authUser}
              />
              <input
                className="h-6 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.7rem] text-foreground outline-none"
                onChange={event => setAuthPass(event.target.value)}
                placeholder="Password"
                type="password"
                value={authPass}
              />
              <div className="flex justify-end gap-1.5">
                <button
                  className="rounded-sm px-2.5 py-1 text-[0.68rem] text-muted-foreground hover:bg-(--chrome-action-hover)"
                  onClick={() => void respondHttpAuth('cancel')}
                  type="button"
                >
                  Cancel
                </button>
                <button
                  className="rounded-sm bg-(--theme-primary) px-2.5 py-1 text-[0.68rem] text-background"
                  onClick={() => void respondHttpAuth('provide')}
                  type="button"
                >
                  Sign in
                </button>
              </div>
            </div>
          </div>
        ) : null}
        {authOpen ? (
          <div className="absolute inset-x-2 top-2 z-30 flex flex-col gap-1.5 rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-elevated) p-2 shadow-md">
            <div className="text-[0.7rem] font-medium text-foreground">HTTP authentication</div>
            <input
              autoFocus
              className="h-6 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.7rem] text-foreground outline-none"
              onChange={event => setAuthUser(event.target.value)}
              placeholder="User name"
              value={authUser}
            />
            <input
              className="h-6 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.7rem] text-foreground outline-none"
              onChange={event => setAuthPass(event.target.value)}
              placeholder="Password"
              type="password"
              value={authPass}
            />
            <div className="flex justify-end gap-1.5">
              <button
                className="rounded-sm px-2 py-0.5 text-[0.66rem] text-muted-foreground hover:bg-(--chrome-action-hover)"
                onClick={() => {
                  setAuthOpen(false)
                  setAuthPass('')
                }}
                type="button"
              >
                Cancel
              </button>
              <button
                className="rounded-sm bg-(--theme-primary) px-2 py-0.5 text-[0.66rem] text-background"
                onClick={() => void applyCredentials()}
                type="button"
              >
                Use credentials
              </button>
            </div>
          </div>
        ) : null}
        {dialog ? (
          <div className="absolute inset-0 z-40 flex items-center justify-center bg-black/30 px-4">
            <div className="flex w-full max-w-sm flex-col gap-2 rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-elevated) p-3 shadow-xl">
              <div className="text-[0.74rem] font-medium text-foreground">
                {dialog.type === 'beforeunload'
                  ? 'Leave site?'
                  : dialog.type === 'confirm'
                    ? 'Confirm'
                    : dialog.type === 'prompt'
                      ? 'Page prompt'
                      : 'Page message'}
              </div>
              <div className="max-h-40 overflow-y-auto whitespace-pre-wrap break-words text-[0.68rem] text-muted-foreground">
                {dialog.message || 'This page is asking for a response.'}
              </div>
              {dialog.type === 'prompt' ? (
                <input
                  autoFocus
                  className="h-6 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.7rem] text-foreground outline-none"
                  onChange={event => setDialogPrompt(event.target.value)}
                  value={dialogPrompt}
                />
              ) : null}
              <div className="flex justify-end gap-1.5 pt-1">
                {dialog.type !== 'alert' ? (
                  <button
                    className="rounded-sm px-2.5 py-1 text-[0.68rem] text-muted-foreground hover:bg-(--chrome-action-hover)"
                    onClick={() => respondDialog(false)}
                    type="button"
                  >
                    {dialog.type === 'beforeunload' ? 'Stay' : 'Cancel'}
                  </button>
                ) : null}
                <button
                  className="rounded-sm bg-(--theme-primary) px-2.5 py-1 text-[0.68rem] text-background"
                  onClick={() => respondDialog(true)}
                  type="button"
                >
                  {dialog.type === 'beforeunload' ? 'Leave' : 'OK'}
                </button>
              </div>
            </div>
          </div>
        ) : null}
        {inspectMode ? (
          <div className="pointer-events-none absolute inset-x-0 top-0 z-20 bg-(--ui-bg-tertiary) px-2 py-1 text-center text-[0.68rem] text-(--ui-text-secondary)">
            Click part of the page to comment on it. Press Escape to cancel.
          </div>
        ) : null}
        {inspectResult ? (
          <div className="absolute inset-x-2 bottom-2 z-30 flex max-h-48 flex-col gap-1 rounded-md border border-(--ui-stroke-secondary) bg-(--ui-bg-elevated) p-2 shadow-md">
            <div className="truncate text-[0.68rem] font-medium text-foreground">
              {inspectResult.selector || inspectResult.tag}
            </div>
            {inspectResult.text ? (
              <div className="max-h-12 overflow-y-auto text-[0.64rem] text-muted-foreground">{inspectResult.text}</div>
            ) : null}
            <textarea
              aria-label="Comment on part of the page"
              className="min-h-12 resize-y rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 py-1 text-[0.68rem] text-foreground outline-none"
              onChange={event => setPageComment(event.target.value)}
              placeholder="Add an optional comment..."
              value={pageComment}
            />
            <div className="flex justify-end gap-1">
              <button
                className="rounded-sm px-2 py-0.5 text-[0.66rem] hover:bg-(--chrome-action-hover)"
                onClick={() => {
                  setInspectResult(null)
                  setInspectMode(false)
                }}
                type="button"
              >
                Cancel
              </button>
              <button
                className="rounded-sm bg-(--theme-primary) px-2 py-0.5 text-[0.66rem] text-background"
                onClick={addInspectComment}
                type="button"
              >
                Add to session
              </button>
            </div>
          </div>
        ) : null}
        {active?.kind === 'file' ? (
          <FileTabView dataUrl={active.dataUrl} label={active.title} path={active.url} />
        ) : useSurface ? (
          <SurfaceBrowserView
            controllerRef={surfaceRef}
            inspectMode={inspectMode}
            key={surfaceAttempt}
            onError={message => setSurfaceFailure(message)}
            onInspect={inspect}
            onReady={ready => {
              setSurfaceReady(ready)

              if (ready) {setSurfaceFailure('')}
            }}
            onTitle={title => active && updateBrowserTabTitle(active.id, title)}
            onUnavailable={() => {
              setSurfaceEnabled(false)
              setSurfaceReady(false)
            }}
            onUrl={(url, title) => {
              const clean = url && url !== 'about:blank' ? url : ''

              if (!clean || clean === lastReportedUrlRef.current) {
                if (title && active) {
                  updateBrowserTabTitle(active.id, title)
                }

                return
              }

              lastReportedUrlRef.current = clean
              navRetryRef.current = 0

              // The engine moved on its own (agent tool call, a link inside the
              // page, a redirect). Mirror it: focus the tab that already has
              // that URL, reuse the current tab for in-page navigation, or open
              // a tab when there is nothing to reuse — then show it.
              const known = $browserTabs.get().find(tab => tab.kind === 'web' && tab.url === clean)

              if (known) {
                activateBrowserTab(known.id)

                if (title) {
                  updateBrowserTabTitle(known.id, title)
                }
              } else if (active && active.kind === 'web' && active.url) {
                updateBrowserTabUrl(active.id, clean)

                if (title) {
                  updateBrowserTabTitle(active.id, title)
                }
              } else {
                upsertBrowserTab(clean, title || undefined)
              }

              openWorkbench('browser')
            }}
            visible={visible}
          />
        ) : (
          <div className="flex size-full flex-col">
            <div className="flex shrink-0 items-center gap-2 border-b border-(--ui-stroke-tertiary) bg-(--ui-bg-tertiary) px-2 py-1 text-[0.68rem] text-(--ui-text-tertiary)">
              <span className="min-w-0 flex-1 truncate">
                {surfaceFailure
                  ? `Alice's browser didn't start: ${surfaceFailure}`
                  : "Alice's browser is unavailable in this shell."}{' '}
                Showing a plain embed instead.
              </span>
              <button
                className="shrink-0 rounded-sm px-1.5 py-0.5 hover:bg-(--chrome-action-hover) hover:text-foreground"
                onClick={retrySurface}
                type="button"
              >
                Retry
              </button>
            </div>
            <iframe
              className="size-full flex-1 border-0 bg-white"
              // Always the active tab's page: a blank frame here reads as a
              // broken panel, which is exactly the bug this replaced.
              src={iframeSrc || webUrl || 'about:blank'}
              title="Browser (embedded)"
            />
          </div>
        )}
      </div>
    </div>
  )
}
