import { useCallback, useRef } from 'react'

import { getCronJobs, listAllProfileSessions, type SessionInfo } from '@/alice'
import {
  isMessagingSource,
  LOCAL_SESSION_SOURCE_IDS,
  MESSAGING_SESSION_SOURCE_IDS,
  normalizeSessionSource
} from '@/lib/session-source'
import { setCronJobs } from '@/store/cron'
import { $pinnedSessionIds, $sessionsLimit, bumpSessionsLimit, SIDEBAR_SESSIONS_PAGE_SIZE } from '@/store/layout'
import { ALL_PROFILES, normalizeProfileKey } from '@/store/profile'
import {
  $messagingSessions,
  $selectedStoredSessionId,
  $sessions,
  $workingSessionIds,
  CRON_SECTION_LIMIT,
  getRecentlySettledSessionIds,
  mergeSessionPage,
  MESSAGING_SECTION_LIMIT,
  setCronSessions,
  setMessagingPlatformTotals,
  setMessagingSessions,
  setMessagingTruncated,
  setSessionProfileTotals,
  setSessions,
  setSessionsLoading,
  setSessionsTotal
} from '@/store/session'

import { sameCronSignature } from '../../desktop-controller-utils'

// The recents list is local-only: cron rows have their own section, and each
// messaging platform (telegram, discord, …) is fetched separately into its own
// self-managed sidebar section (refreshMessagingSessions). Excluding both here
// keeps "Load more" paging through interactive local chats instead of
// interleaving gateway threads that bury them.
const SIDEBAR_EXCLUDED_SOURCES = ['cron', 'subagent', 'tool', ...MESSAGING_SESSION_SOURCE_IDS]
// The messaging slice is the inverse: drop cron + every local source so only
// external-platform conversations remain, then split per platform in the UI.
const MESSAGING_EXCLUDED_SOURCES = ['cron', ...LOCAL_SESSION_SOURCE_IDS]

// Rows a session refresh must preserve even if the aggregator omits them:
// in-flight first turns (message_count 0), pinned rows aged off the page, the
// actively-viewed chat (its "working" flag clears a beat before the aggregator
// sees the persisted row), and sessions whose turn just settled (same race, but
// for a chat the user has already navigated away from). Pass `scope` to only
// keep the active row when it belongs to the profile being paged.
function sessionsToKeep(scope?: string): Set<string> {
  const keep = new Set<string>([
    ...$workingSessionIds.get(),
    ...$pinnedSessionIds.get(),
    ...getRecentlySettledSessionIds()
  ])

  const active = $selectedStoredSessionId.get()

  if (active) {
    const session = scope ? $sessions.get().find(s => s.id === active) : null

    if (!scope || !session || normalizeProfileKey(session.profile) === scope) {
      keep.add(active)
    }
  }

  return keep
}

interface UseSessionListActionsArgs {
  profileScope: string
}

/** Owns the sidebar's session-list fetching + paging: recents, cron runs/jobs,
 *  and the per-platform messaging slices. Returns the callbacks the controller
 *  wires into the sidebar and refresh effects. */
export function useSessionListActions({ profileScope }: UseSessionListActionsArgs) {
  const refreshSessionsRequestRef = useRef(0)
  // In-flight dedup + freshness window. refreshSessions is invoked from the
  // boot sequence, every gateway (re)connect, the /:sid route effect, message
  // completion, and cron/message actions — rapid session switches fire it
  // repeatedly. Each call is 4 backend round-trips (recents + cron sessions +
  // cron jobs + messaging) plus a full sidebar re-render; coalescing the
  // overlapping calls into one and skipping a refresh younger than 2s keeps
  // switch latency flat without staleness that a user could notice.
  const inflightPromiseRef = useRef<Promise<void> | null>(null)
  const lastCompletedAtRef = useRef(0)
  const REFRESH_FRESH_MS = 2_000

  // Cron-job sessions as their own list (latest N). Independent of the recents
  // page so the two never compete for slots. Cheap + bounded. Kept (even though
  // the sidebar now lists cron *jobs*, not run sessions) so a pinned cron run
  // still resolves into the Pinned section via sessionByAnyId.
  const refreshCronSessions = useCallback(async () => {
    try {
      const { sessions } = await listAllProfileSessions(CRON_SECTION_LIMIT, 1, 'exclude', 'recent', 'all', {
        source: 'cron'
      })

      setCronSessions(prev => (sameCronSignature(prev, sessions) ? prev : sessions))
    } catch {
      // Non-fatal: the cron section just stays empty/stale.
    }
  }, [])

  // Messaging-platform sessions as their own slice, fetched separately from
  // local recents so each platform renders a self-managed section and never
  // competes with local chats for the recents page budget. One combined fetch
  // seeds every platform; the sidebar splits the rows per source.
  const refreshMessagingSessions = useCallback(async () => {
    try {
      const result = await listAllProfileSessions(MESSAGING_SECTION_LIMIT, 1, 'exclude', 'recent', 'all', {
        excludeSources: MESSAGING_EXCLUDED_SOURCES
      })

      // Drop any non-messaging source the broad exclude didn't catch (custom
      // sources) — those stay in local recents, not a platform section.
      const rows = result.sessions.filter(s => isMessagingSource(s.source))

      setMessagingSessions(prev => (sameCronSignature(prev, rows) ? prev : rows))
      // Hit the cap → at least one platform may have more on disk than loaded,
      // so platform sections offer their own per-platform "load more".
      setMessagingTruncated(result.sessions.length >= MESSAGING_SECTION_LIMIT)
    } catch {
      // Non-fatal: the messaging sections just stay empty/stale.
    }
  }, [])

  // Page a single platform's section independently (mirrors the per-profile
  // pager): fetch that source's next window and merge it back in place, leaving
  // every other platform's rows untouched. Resolves the platform's exact total.
  const loadMoreMessagingForPlatform = useCallback(async (platform: string) => {
    const inPlatform = (s: SessionInfo) => normalizeSessionSource(s.source) === platform
    const loaded = $messagingSessions.get().filter(inPlatform).length

    const result = await listAllProfileSessions(loaded + SIDEBAR_SESSIONS_PAGE_SIZE, 1, 'exclude', 'recent', 'all', {
      source: platform
    })

    const incoming = result.sessions.filter(s => normalizeSessionSource(s.source) === platform)

    setMessagingSessions(prev => [
      ...prev.filter(s => !inPlatform(s)),
      ...mergeSessionPage(prev.filter(inPlatform), incoming, sessionsToKeep())
    ])

    const total = result.total ?? incoming.length
    setMessagingPlatformTotals(prev => ({ ...prev, [platform]: Math.max(total, incoming.length) }))
  }, [])

  // Cron *jobs* drive the sidebar "Cron jobs" section. Jobs are created
  // synchronously (agent tool call or the cron UI), so refreshing here right
  // after an agent turn surfaces a new job immediately; the interval poll keeps
  // next-run/state fresh as the scheduler advances them.
  const refreshCronJobs = useCallback(async () => {
    try {
      const jobs = await getCronJobs()

      setCronJobs(jobs)
    } catch {
      // Non-fatal: the cron section just keeps its last-known jobs.
    }
  }, [])

  const refreshSessions = useCallback(async () => {
    // Coalesce concurrent callers into the single in-flight promise, and skip
    // entirely when the last completed refresh is younger than the freshness
    // window. Both guards are re-checked at call time so a queued burst (boot
    // + reconnect + route effect within the same tick) still lands exactly one
    // real fetch. Boot's 8s timeout awaits the same shared promise.
    const run = async () => {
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

      log('[RefreshSessions] START')
      const requestId = refreshSessionsRequestRef.current + 1
      refreshSessionsRequestRef.current = requestId
      setSessionsLoading(true)

      try {
        const limit = $sessionsLimit.get()
        log('[RefreshSessions] limit: ' + limit)

        // Require at least one message so abandoned/empty "Untitled" drafts (one
        // was created per TUI/desktop launch before the lazy-create fix) don't
        // clutter the sidebar.
        // Unified cross-profile list (served read-only off each profile's
        // state.db; no per-profile backend is spawned). Single-profile users get
        // the same rows tagged profile="default". Cron sessions are excluded here
        // and fetched separately (refreshCronSessions) so the scheduler's
        // always-newest rows can't consume the recents page budget.
        // Scope the fetch to the active profile (not always 'all') so a profile
        // with few recent sessions isn't windowed out of the cross-profile
        // recency page — the empty-history-on-profile-switch bug.
        const sessionProfile = profileScope === ALL_PROFILES ? 'all' : profileScope
        log('[RefreshSessions] calling listAllProfileSessions, profile: ' + sessionProfile)

        const result = await listAllProfileSessions(limit, 1, 'exclude', 'recent', sessionProfile, {
          excludeSources: SIDEBAR_EXCLUDED_SOURCES
        })

        log('[RefreshSessions] listAllProfileSessions OK, sessions: ' + result.sessions?.length)

        if (refreshSessionsRequestRef.current === requestId) {
          log('[RefreshSessions] merging sessions...')
          setSessions(prev => mergeSessionPage(prev, result.sessions, sessionsToKeep()))
          setSessionsTotal(typeof result.total === 'number' ? result.total : result.sessions.length)
          setSessionProfileTotals(result.profile_totals ?? {})
          log('[RefreshSessions] merge OK')
        }
      } finally {
        if (refreshSessionsRequestRef.current === requestId) {
          setSessionsLoading(false)
        }
      }

      log('[RefreshSessions] refreshing cron sessions...')
      void refreshCronSessions()
      log('[RefreshSessions] refreshing cron jobs...')
      void refreshCronJobs()
      log('[RefreshSessions] refreshing messaging sessions...')
      void refreshMessagingSessions()
      log('[RefreshSessions] END')
      lastCompletedAtRef.current = Date.now()
      inflightPromiseRef.current = null
    }

    // A loadMore paging fetch must bypass the freshness window (the user
    // explicitly asked for the next page) but may still share the in-flight
    // promise when one exists. $sessionsLimit changes between the two reads.
    if (inflightPromiseRef.current) {
      return inflightPromiseRef.current
    }

    if (Date.now() - lastCompletedAtRef.current < REFRESH_FRESH_MS) {
      return
    }

    const promise = run()
    inflightPromiseRef.current = promise

    return promise
  }, [profileScope, refreshCronSessions, refreshCronJobs, refreshMessagingSessions])

  const loadMoreSessions = useCallback(async () => {
    // Paging is an explicit user action: reset the freshness window so the
    // fetch runs even if a refresh just completed (the bumped limit must
    // reach the backend this call, not be swallowed by the 2s dedup).
    bumpSessionsLimit()
    lastCompletedAtRef.current = 0
    await refreshSessions()
  }, [refreshSessions])

  // ALL-profiles view pages one profile at a time: fetch that profile's next
  // page and merge it in place, leaving every other profile's rows untouched.
  const loadMoreSessionsForProfile = useCallback(async (profile: string) => {
    const key = normalizeProfileKey(profile)
    const inKey = (s: SessionInfo) => normalizeProfileKey(s.profile) === key
    const loaded = $sessions.get().filter(inKey).length

    const result = await listAllProfileSessions(loaded + SIDEBAR_SESSIONS_PAGE_SIZE, 1, 'exclude', 'recent', key, {
      excludeSources: SIDEBAR_EXCLUDED_SOURCES
    })

    const keep = sessionsToKeep(key)

    setSessions(prev => [
      ...prev.filter(s => !inKey(s)),
      ...mergeSessionPage(prev.filter(inKey), result.sessions, keep)
    ])

    const total = result.profile_totals?.[key] ?? result.total ?? result.sessions.length
    setSessionProfileTotals(prev => ({ ...prev, [key]: Math.max(total, result.sessions.length) }))
  }, [])

  return {
    loadMoreMessagingForPlatform,
    loadMoreSessions,
    loadMoreSessionsForProfile,
    refreshCronJobs,
    refreshSessions
  }
}
