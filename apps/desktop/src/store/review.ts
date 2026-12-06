import { atom, computed } from 'nanostores'

import type { AliceReviewFile, AliceReviewShipInfo } from '@/global'
import { desktopGit } from '@/lib/desktop-git'
import { isExcludedPath } from '@/lib/excluded-paths'
import { startInteraction } from '@/lib/interaction-telemetry'
import { SIDEBAR_COLLAPSE_MEDIA_QUERY } from '@/lib/layout-constants'
import { matchesQuery } from '@/lib/media-query'
import { requestOneShot } from '@/lib/oneshot'
import { PANE_TOGGLE_REVEAL_EVENT } from '@/lib/pane-events'
import { Codecs, persistentAtom } from '@/lib/persisted'
import { persistedKey } from '@/lib/persisted-keys'

import { refreshRepoStatus } from './coding-status'
import { $busy, $currentCwd } from './session'
import { $workbenchActiveTab, closeWorkbenchTab, openWorkbench, toggleWorkbench, WORKBENCH_PANE_ID } from './workbench'
import { $workspaceChangeTick } from './workspace-events'

// State for the review pane: the working-tree changed-file list, the selected
// file's diff, and the git mutations (stage / unstage / revert). The active
// session's cwd is the repo; the pane reads git as the source of truth, the
// same bounded "re-probe on structural edges" model as the coding rail.
//
// Scope is always "uncommitted" — Alice' flow is agent edits you review BEFORE
// committing, so branch/last-turn scopes are almost always empty here (unlike
// Codex, which commits per turn). We show the one view that's always populated.

const COMMIT_DEFAULT_KEY = persistedKey('reviewCommitDefault')
const TREE_MODE_KEY = persistedKey('reviewTreeMode')
const SELECTED_KEY = persistedKey('reviewSelectedPath')
const REVIEW_MODE_KEY = persistedKey('reviewMode')
const DIFF_STYLE_KEY = persistedKey('reviewDiffStyle')
const EXPAND_MODE_KEY = persistedKey('reviewExpandMode')
const REVIEW_SCROLL_KEY = persistedKey('reviewScroll')
const REVIEW_REFRESH_DEBOUNCE_MS = 100
const REVIEW_LIST_STALE_MS = 3_000
const SHIP_INFO_STALE_MS = 30_000

// Derived: the review tab of the workbench panel is showing. Reads stay
// unchanged for the spine suit, the statusbar and the layout; writes go
// through the workbench store.
export const $reviewOpen = computed($workbenchActiveTab, tab => tab === 'review')

// The split-button's remembered default action ('commit' | 'commitPush').
export type CommitAction = 'commit' | 'commitPush'

export const $reviewCommitDefault = persistentAtom<CommitAction>(COMMIT_DEFAULT_KEY, 'commit', {
  decode: raw => (raw === 'commitPush' ? 'commitPush' : 'commit'),
  encode: value => value
})

// Changed-file layout: a flat path list (VS Code's default) or a folder tree.
export type ReviewTreeMode = 'list' | 'tree'

export const $reviewTreeMode = persistentAtom<ReviewTreeMode>(TREE_MODE_KEY, 'tree', {
  decode: raw => (raw === 'list' ? 'list' : 'tree'),
  encode: value => value
})

export function toggleReviewTreeMode(): void {
  $reviewTreeMode.set($reviewTreeMode.get() === 'tree' ? 'list' : 'tree')
}

/** Which slice of history the review shows. `branch` and `lastTurn` are
 * supported by the Electron git layer; the UI owns the selector. */
export type ReviewScope = 'branch' | 'lastTurn' | 'uncommitted'

export const $reviewScope = persistentAtom<ReviewScope>(REVIEW_MODE_KEY, 'uncommitted', {
  decode: raw => (raw === 'branch' || raw === 'lastTurn' ? raw : 'uncommitted'),
  encode: value => value
})

export type ReviewDiffStyle = 'split' | 'unified'

export const $reviewDiffStyle = persistentAtom<ReviewDiffStyle>(DIFF_STYLE_KEY, 'unified', {
  decode: raw => (raw === 'split' ? 'split' : 'unified'),
  encode: value => value
})

export type ReviewExpandMode = 'collapse' | 'expand'

export const $reviewExpandMode = persistentAtom<ReviewExpandMode>(EXPAND_MODE_KEY, 'collapse', {
  decode: raw => (raw === 'expand' ? 'expand' : 'collapse'),
  encode: value => value
})

/** Transient filter; a persisted filter would silently hide files after reload. */
export const $reviewFilter = atom('')

/** The commit a running turn started from, per repo, so Last turn can diff it. */
export const $reviewTurnBase = atom<Record<string, string>>({})

/** Scroll offset per repo/file, so reopening a review lands where it was. */
export const $reviewScrollByFile = persistentAtom<Record<string, number>>(REVIEW_SCROLL_KEY, {}, {
  decode: raw => {
    const value = JSON.parse(raw) as unknown

    if (!value || typeof value !== 'object' || Array.isArray(value)) {return {}}

    return Object.fromEntries(
      Object.entries(value).filter(
        (entry): entry is [string, number] => typeof entry[1] === 'number' && Number.isFinite(entry[1])
      )
    )
  },
  encode: value => JSON.stringify(value)
})

export function reviewScrollKey(path: string): string {
  return `${$currentCwd.get().trim()}\n${path}`
}

export function setReviewScroll(path: string, top: number): void {
  if (!Number.isFinite(top) || top < 0) {return}

  const key = reviewScrollKey(path)
  const current = $reviewScrollByFile.get()

  if (Math.abs((current[key] ?? 0) - top) < 1) {return}

  $reviewScrollByFile.set({ ...current, [key]: Math.round(top) })
}

function reviewScopeArgs(): { scope: ReviewScope; baseRef: null | string } {
  const scope = $reviewScope.get()
  const cwd = repoCwd()

  return {
    scope,
    baseRef: scope === 'lastTurn' && cwd ? ($reviewTurnBase.get()[cwd] ?? null) : null
  }
}

export const $reviewFiles = atom<AliceReviewFile[]>([])
export const $reviewLoading = atom(false)
// False when the active session isn't in a local git repo (detached/fresh chat,
// remote backend). Lets the pane say "not a repo" instead of stranding on a
// skeleton or implying a clean repo with "no changes".
export const $reviewIsRepo = atom(true)
// Whether the active session has a workspace at all. "No workspace" and "workspace
// but not a repo" are different states and must not share a message.
export const $reviewHasWorkspace = computed($currentCwd, cwd => Boolean(cwd.trim()))
// Single source of truth for "the git pane can be shown": the statusbar button's
// `hidden` and the <Pane>'s `disabled` MUST use this, or the button becomes a
// dead end (visible with nowhere to open / missing where it could open).
export const $reviewAvailable = computed(
  [$currentCwd, $reviewHasWorkspace],
  (cwd, hasWorkspace) => hasWorkspace && Boolean(desktopGit()?.review) && Boolean(cwd.trim())
)

// Largest single-file churn (added + removed) in the current diff. Drives the
// per-row data bars: each file's bar is its churn relative to this max, so the
// biggest file fills the row and the rest scale down against it.
export const $reviewMaxChurn = computed($reviewFiles, files =>
  files.reduce((max, file) => Math.max(max, file.added + file.removed), 0)
)
// Persisted so a relaunch restores the file you were diffing (its diff is
// re-fetched in refreshReview once the file is confirmed still changed).
export const $reviewSelectedPath = persistentAtom<null | string>(SELECTED_KEY, null, Codecs.nullableText)
export const $reviewDiff = atom<null | string>(null)
export const $reviewDiffLoading = atom(false)
export const $reviewDiffError = atom<null | string>(null)

const REVIEW_DIFF_TIMEOUT_MS = 12_000
const REVIEW_DIFF_RETRIES = 2

function withTimeout<T>(promise: Promise<T>, timeoutMs: number, label: string): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`${label} timed out`)), timeoutMs)

    promise.then(
      value => {
        clearTimeout(timer)
        resolve(value)
      },
      error => {
        clearTimeout(timer)
        reject(error)
      }
    )
  })
}

const wait = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

// Provider detection for the active repo. Drives a small chip in the review
// pane header so the user knows which host their PR/MR will land on without
// running `git remote -v` themselves. The atom is null until a fetch resolves
// (or there is no repo).
export const $reviewRemoteInfo = atom<null | {
  branch: null | string
  prUrl: null | string
  provider: 'azure-devops' | 'bitbucket' | 'gitea' | 'github' | 'gitlab' | 'none' | 'other'
  remote: null | string
}>(null)

// Ship state: gh availability + this branch's PR, and a busy flag for the
// commit/push/PR action bar (disables buttons + shows progress).
export const $reviewShipInfo = atom<AliceReviewShipInfo>({ ghReady: false, pr: null })
export const $reviewShipBusy = atom(false)

// True while a commit message is being generated (drives the input's spinner).
export const $reviewCommitMsgBusy = atom(false)

const repoCwd = (): null | string => $currentCwd.get()?.trim() || null

type ReviewBridge = NonNullable<NonNullable<NonNullable<Window['aliceDesktop']>['git']>['review']>
let reviewRefreshSeq = 0
let reviewRefreshTimer: ReturnType<typeof setTimeout> | null = null
let reviewListRefreshedAt = 0
let shipInfoSeq = 0
let shipInfoLastCheckedAt = 0

// The two things every review op needs: the repo cwd + the IPC bridge. Null when
// either is missing (no session, remote backend), so callers bail in one line.
function reviewCtx(): { cwd: string; review: ReviewBridge } | null {
  const cwd = repoCwd()
  const review = desktopGit()?.review

  return cwd && review ? { cwd, review } : null
}

// ── Reads ────────────────────────────────────────────────────────────────────

export async function refreshReview(): Promise<void> {
  const ctx = reviewCtx()
  const seq = (reviewRefreshSeq += 1)

  if (!$reviewOpen.get() || !ctx) {
    $reviewFiles.set([])

    // Only a workspace can answer the repo question. Without one, leave the
    // flag alone: the pane is hidden, and "not a repo" would be a lie the user
    // sees the moment a project opens.
    if (repoCwd()) {
      $reviewIsRepo.set(false)
    }

    // Critical: clear loading on the no-cwd / not-a-repo path too. It's set
    // true (optimistically) before a refresh is scheduled, so skipping it here
    // strands the pane on a forever-skeleton for a fresh, detached chat.
    if (seq === reviewRefreshSeq) {
      $reviewLoading.set(false)
    }

    return
  }

  const { cwd, review } = ctx
  const { baseRef, scope } = reviewScopeArgs()

  $reviewIsRepo.set(true)
  $reviewLoading.set(true)

  try {
    const result = await review.list(cwd, scope, baseRef)

    // Ignore a result that resolved after the cwd moved on.
    if (seq !== reviewRefreshSeq || repoCwd() !== cwd) {
      return
    }

    // Hide dep/build/cache dirs and OS noise even when the repo tracks them —
    // .gitignored paths are already dropped upstream by `git status`.
    const files = result.files.filter(file => !isExcludedPath(file.path))

    $reviewFiles.set(files)
    reviewListRefreshedAt = Date.now()

    // Drop the selection if the file is gone (staged away, reverted) so the diff
    // pane doesn't strand on a ghost; otherwise lazily fetch its diff so a
    // restored (persisted) selection re-renders on boot.
    const selected = $reviewSelectedPath.get()
    const selectedFile = selected ? files.find(file => file.path === selected) : null

    if (selected && !selectedFile) {
      clearReviewSelection()
    } else if (selectedFile && $reviewDiff.get() === null) {
      void selectReviewFile(selectedFile)
    }

    // Keep the provider chip fresh alongside the file list.
    refreshReviewRemoteInfoIfStale()
  } catch {
    if (seq === reviewRefreshSeq) {
      $reviewFiles.set([])
    }
  } finally {
    if (seq === reviewRefreshSeq) {
      $reviewLoading.set(false)
    }
  }
}

function scheduleReviewRefresh(): void {
  if (!$reviewOpen.get()) {
    return
  }

  if (reviewRefreshTimer) {
    clearTimeout(reviewRefreshTimer)
  }

  reviewRefreshTimer = setTimeout(() => {
    reviewRefreshTimer = null

    // Skip mid-switch work; the busy→idle edge re-schedules it.
    if ($busy.get()) {
      return
    }

    void refreshReview()
  }, REVIEW_REFRESH_DEBOUNCE_MS)
}

let reviewDiffSeq = 0

export async function selectReviewFile(file: AliceReviewFile): Promise<void> {
  $reviewSelectedPath.set(file.path)

  const ctx = reviewCtx()

  if (!ctx) {
    $reviewDiff.set(null)
    $reviewDiffError.set(null)

    return
  }

  const seq = (reviewDiffSeq += 1)
  const { baseRef, scope } = reviewScopeArgs()

  $reviewDiffLoading.set(true)
  $reviewDiffError.set(null)

  const live = () => seq === reviewDiffSeq && $reviewSelectedPath.get() === file.path

  const load = async (attempt: number): Promise<void> => {
    try {
      // A large patch can take a while; a hung IPC must not strand the pane.
      const diff = await withTimeout(
        ctx.review.diff(ctx.cwd, file.path, scope, baseRef, file.staged),
        REVIEW_DIFF_TIMEOUT_MS,
        'Loading the diff'
      )

      if (!live()) {return}
      $reviewDiff.set(diff || '')
      $reviewDiffError.set(null)
      $reviewDiffLoading.set(false)
    } catch (error) {
      if (!live()) {return}

      if (attempt < REVIEW_DIFF_RETRIES) {
        await wait(300 * (attempt + 1))

        if (live()) {return load(attempt + 1)}

        return
      }

      $reviewDiff.set('')
      $reviewDiffError.set(error instanceof Error ? error.message : String(error))
      $reviewDiffLoading.set(false)
    }
  }

  await load(0)
}

export function retryReviewDiff(): void {
  const path = $reviewSelectedPath.get()
  const file = path ? $reviewFiles.get().find(item => item.path === path) : undefined

  if (file) {
    void selectReviewFile(file)
  }
}

export function clearReviewSelection(): void {
  reviewDiffSeq += 1
  $reviewSelectedPath.set(null)
  $reviewDiff.set(null)
  $reviewDiffError.set(null)
  $reviewDiffLoading.set(false)
}

// Fetch the origin remote + provider for the active repo. Cached for the
// lifetime of the cwd so repeated renders don't re-issue. Mirrors the
// `review.shipInfo` pattern (stale-after-threshold refresh) so the chip
// stays accurate after a `git remote set-url`.
let remoteInfoLastCheckedAt = 0
const REMOTE_INFO_STALE_MS = 30_000
let remoteInfoSeq = 0

export async function refreshReviewRemoteInfo(): Promise<void> {
  const ctx = reviewCtx()
  const seq = (remoteInfoSeq += 1)

  if (!ctx) {
    $reviewRemoteInfo.set(null)

    return
  }

  try {
    const info = await desktopGit()?.remoteInfo(ctx.cwd)

    if (seq === remoteInfoSeq && repoCwd() === ctx.cwd && info) {
      $reviewRemoteInfo.set(info)
      remoteInfoLastCheckedAt = Date.now()
    }
  } catch {
    if (seq === remoteInfoSeq) {
      $reviewRemoteInfo.set(null)
    }
  }
}

function refreshReviewRemoteInfoIfStale(): void {
  if (Date.now() - remoteInfoLastCheckedAt > REMOTE_INFO_STALE_MS) {
    void refreshReviewRemoteInfo()
  }
}

// ── View state ───────────────────────────────────────────────────────────────

export async function refreshShipInfo(): Promise<void> {
  const ctx = reviewCtx()
  const seq = (shipInfoSeq += 1)

  if (!ctx) {
    $reviewShipInfo.set({ ghReady: false, pr: null })

    return
  }

  try {
    const info = await ctx.review.shipInfo(ctx.cwd)

    if (seq === shipInfoSeq && repoCwd() === ctx.cwd) {
      $reviewShipInfo.set(info)
      shipInfoLastCheckedAt = Date.now()
    }
  } catch {
    if (seq === shipInfoSeq) {
      $reviewShipInfo.set({ ghReady: false, pr: null })
      shipInfoLastCheckedAt = Date.now()
    }
  }
}

function refreshShipInfoIfStale(): void {
  if (Date.now() - shipInfoLastCheckedAt > SHIP_INFO_STALE_MS) {
    void refreshShipInfo()
  }
}

/** Dispatch the forced-reveal pin so a `forceCollapsed` (narrow) pane slides in. */
export function revealReviewPane(): void {
  window.dispatchEvent(new CustomEvent(PANE_TOGGLE_REVEAL_EVENT, { detail: { id: WORKBENCH_PANE_ID } }))
}

export function openReview(): void {
  const stopTiming = startInteraction('toggle-git')

  // No workspace → nothing to review. Arming the persisted flag here made the
  // pane pop open later, in an unrelated repo session (B3).
  if (!$reviewAvailable.get()) {
    stopTiming()

    return
  }

  const wasOpen = $reviewOpen.get()

  openWorkbench('review')
  // Required in narrow windows: the pane is force-collapsed there, so setting
  // the store alone changes nothing visible (the "click does nothing" report).
  revealReviewPane()

  if (wasOpen && Date.now() - reviewListRefreshedAt < REVIEW_LIST_STALE_MS) {
    // Repeat click on an already-open, fresh pane: no git IPC, no `gh` spawn.
    stopTiming({ paint: true })

    return
  }

  void refreshReview()
  void refreshShipInfo()
  // Refresh the provider chip in the same open-cycle so the user sees a
  // GitHub/GitLab/Gitea/... badge in the header on first open.
  void refreshReviewRemoteInfo()
  stopTiming({ paint: true })
}

export function closeReview(): void {
  closeWorkbenchTab('review')
  clearReviewSelection()
}

export function toggleReview(): void {
  // Narrow width: the pane is a collapsed overlay (like the sidebar under ⌘B).
  // Make sure its data is loaded, then slide it in/out via the forced-reveal pin
  // — never the docked open state, which a 0px track would render invisibly.
  if (matchesQuery(SIDEBAR_COLLAPSE_MEDIA_QUERY)) {
    if (!$reviewOpen.get()) {
      openReview()
    }

    window.dispatchEvent(new CustomEvent(PANE_TOGGLE_REVEAL_EVENT, { detail: { id: WORKBENCH_PANE_ID } }))

    return
  }

  toggleWorkbench('review')
}

// ── Mutations ────────────────────────────────────────────────────────────────

// Run a git mutation then re-sync both the review list and the rail's +/- (the
// working tree changed). A failure is swallowed by the caller's notify wrapper.
async function afterMutation(): Promise<void> {
  await refreshReview()
  void refreshRepoStatus()

  const selected = $reviewSelectedPath.get()
  const file = selected ? $reviewFiles.get().find(f => f.path === selected) : null

  // Re-fetch the open diff (staging flips which diff — cached vs worktree).
  if (file) {
    void selectReviewFile(file)
  }
}

export async function initReviewRepository(): Promise<void> {
  const ctx = reviewCtx()

  if (!ctx?.review.init) {
    throw new Error('Git initialization is not available')
  }

  const result = await ctx.review.init(ctx.cwd)

  if (!result.ok) {
    throw new Error(result.error || 'Could not initialize git')
  }

  await refreshReview()
  void refreshRepoStatus()
}

export async function stageReviewFile(path: null | string): Promise<void> {
  await desktopGit()?.review?.stage(repoCwd() ?? '', path)
  await afterMutation()
}

export async function unstageReviewFile(path: null | string): Promise<void> {
  await desktopGit()?.review?.unstage(repoCwd() ?? '', path)
  await afterMutation()
}

export async function revertReviewFile(path: null | string): Promise<void> {
  await desktopGit()?.review?.revert(repoCwd() ?? '', path)
  await afterMutation()
}

// Revert is destructive (discards working-tree edits with no undo), so it always
// routes through a confirm dialog. The target is `{ path }` where `path === null`
// means "revert all"; `undefined` means no confirm is open. We wrap the path in
// an object so the `null` ("all") case is distinguishable from "closed".
export const $reviewRevertTarget = atom<{ path: null | string } | undefined>(undefined)

/** Open the revert confirm for a single file, or `null` for all changes. */
export function requestRevert(path: null | string): void {
  $reviewRevertTarget.set({ path })
}

export function cancelRevert(): void {
  $reviewRevertTarget.set(undefined)
}

/** Confirm the pending revert (closes the dialog, then performs it). */
export async function confirmRevert(): Promise<void> {
  const target = $reviewRevertTarget.get()

  $reviewRevertTarget.set(undefined)

  if (target) {
    await revertReviewFile(target.path)
  }
}

// ── Ship flow (commit / push / PR) ───────────────────────────────────────────

// Serialize ship actions behind one busy flag so the bar can't double-fire.
async function runShip<T>(action: () => Promise<T>): Promise<T> {
  $reviewShipBusy.set(true)

  try {
    return await action()
  } finally {
    $reviewShipBusy.set(false)
  }
}

export async function commitChanges(message: string, opts: { push?: boolean } = {}): Promise<void> {
  const ctx = reviewCtx()

  if (!ctx || !message.trim()) {
    return
  }

  await runShip(async () => {
    await ctx.review.commit(ctx.cwd, message.trim(), Boolean(opts.push))
    await refreshReview()
    void refreshRepoStatus()
    void refreshShipInfo()
  })
}

// Monotonic token: each generation captures one; Stop (or a newer press) bumps
// it, so a stale resolve is ignored. The model call can't be aborted
// server-side — we just drop its result and free the UI immediately.
let commitGenSeq = 0

/** Abandon any in-flight commit-message generation and re-enable the input. */
export function cancelCommitMessage(): void {
  commitGenSeq += 1
  $reviewCommitMsgBusy.set(false)
}

// Draft a commit message from the working-tree diff via a one-off LLM request
// (outside the conversation — no history, no cache break). `previous` is the
// current box text: handing it back as "don't repeat this" makes a re-press a
// real regen even on greedy / temperature-pinned models. Throws so the UI toasts.
export async function generateCommitMessage(previous = ''): Promise<string> {
  const ctx = reviewCtx()

  if (!ctx?.review.commitContext) {
    return ''
  }

  const gen = (commitGenSeq += 1)
  const live = () => gen === commitGenSeq

  $reviewCommitMsgBusy.set(true)

  try {
    const { diff, recent } = await ctx.review.commitContext(ctx.cwd)

    if (!live() || !diff.trim()) {
      return ''
    }

    const text = await requestOneShot({
      template: 'commit_message',
      temperature: 0.8,
      variables: { avoid: previous, diff, recent_commits: recent }
    })

    return live() ? text : ''
  } finally {
    if (live()) {
      $reviewCommitMsgBusy.set(false)
    }
  }
}

export async function pushChanges(): Promise<void> {
  const ctx = reviewCtx()

  if (!ctx) {
    return
  }

  await runShip(async () => {
    await ctx.review.push(ctx.cwd)
    void refreshShipInfo()
  })
}

// PR button: open the existing PR in the browser, or create one (pushing first)
// then open it. Caller gates this on shipInfo.ghReady.
export async function createOrOpenPr(): Promise<void> {
  const ctx = reviewCtx()

  if (!ctx) {
    return
  }

  const existing = $reviewShipInfo.get().pr

  if (existing?.url) {
    void window.aliceDesktop?.openExternal?.(existing.url)

    return
  }

  await runShip(async () => {
    const { url } = await ctx.review.createPr(ctx.cwd)

    if (url) {
      void window.aliceDesktop?.openExternal?.(url)
    }

    void refreshShipInfo()
  })
}

// ── Triggers ─────────────────────────────────────────────────────────────────
// Wired explicitly by `wireStores()` (main.tsx) instead of at module load:
// importing a store must not schedule git/gh IPC.

let wired = false

/** Idempotent: safe to call from every entry point and from tests. */
export function wireReview(): void {
  if (wired) {
    return
  }

  wired = true

  // A file-mutating tool finished (event-driven, not polled) → refresh the open
  // pane's changed-file list. gh/PR re-check is NOT here (gh is slow); it runs on
  // the settle edge below.
  $workspaceChangeTick.listen(() => {
    if ($reviewOpen.get()) {
      scheduleReviewRefresh()
    }
  })

  // Turn settled: final list refresh + the slower gh/PR re-check. The rising
  // edge also remembers the commit the turn started from, which is what Last
  // turn diffs against.
  let prevBusy = $busy.get()

  // `listen`: the initial value is already captured above; an immediate callback
  // would schedule a refresh for no reason.
  $busy.listen(busy => {
    const cwd = repoCwd()
    const review = desktopGit()?.review

    if (!prevBusy && busy && cwd && review?.revParse) {
      void review.revParse(cwd, 'HEAD').then(
        hash => {
          if (hash && repoCwd() === cwd) {
            $reviewTurnBase.set({ ...$reviewTurnBase.get(), [cwd]: hash })
          }
        },
        () => undefined
      )
    }

    if (prevBusy && !busy && $reviewOpen.get()) {
      scheduleReviewRefresh()
      refreshShipInfoIfStale()
    }

    prevBusy = busy
  })

  // A scope switch is a different diff source; reload it while the pane shows.
  $reviewScope.listen(() => {
    if ($reviewOpen.get() && !$busy.get()) {
      clearReviewSelection()
      $reviewFiles.set([])
      void refreshReview()
      void refreshShipInfo()
    }
  })

  // The active session's cwd changed → the repo changed under the pane. Clear
  // the stale file list + selection up front so the pane drops straight to its
  // loading skeleton instead of blipping the previous repo's diff into the new one.
  $currentCwd.subscribe(() => {
    // A switch flips cwd while the transcript is still resuming; the busy→idle
    // edge below issues the refresh once the user can actually see the pane.
    if (!$reviewOpen.get() || $busy.get()) {
      return
    }

    clearReviewSelection()
    $reviewFiles.set([])
    $reviewLoading.set(true)
    scheduleReviewRefresh()
    void refreshShipInfo()
  })

  // An outside terminal may have changed the tree while we were away.
  if (typeof window !== 'undefined') {
    window.addEventListener('focus', () => {
      if ($reviewOpen.get()) {
        scheduleReviewRefresh()
        refreshShipInfoIfStale()
      }
    })
  }
}
