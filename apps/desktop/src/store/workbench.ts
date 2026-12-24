/**
 * The right rail is a host of session-scoped panels.
 *
 * The old model was four fixed tabs (review / terminal / files / browser)
 * behind one global open flag. That cannot express what a real panel host
 * needs: per-session strips, several instances of the same kind, close /
 * reopen, drag between panes, or a New tab page.
 *
 * This store is the single source of truth for:
 *
 *   - which tabs a session has, in which pane (side / split / bottom);
 *   - which tab each pane selects;
 *   - which tabs are pinned;
 *   - per-panel widths;
 *   - the recently-closed list.
 *
 * Panel data still lives in its own store (`$terminals`, `$browserTabs`,
 * `review`, `preview`, ...). The workbench only stores stable tab keys and
 * asks a provider to resolve the content. That keeps the host from growing a
 * conditional for every panel.
 *
 * Keys are `${kind}:${id}`:
 *
 *   review:main
 *   files:main
 *   file://src%2Fapp.tsx
 *   terminal:main
 *   terminal:<uuid>
 *   browser:main
 *   browser:<uuid>
 *   context:main
 *
 * The old atoms (`$workbenchOpen`, `$workbenchTab`, `$workbenchActiveTab`)
 * still exist for compatibility with the statusbar, keybinds, study layout and
 * the panel-specific stores. They are now derived from (or bridged into) the
 * per-session state.
 */
import { atom, computed, type ReadableAtom } from 'nanostores'

import { startInteraction } from '@/lib/interaction-telemetry'
import { Codecs, persistentAtom } from '@/lib/persisted'
import { persistedKey } from '@/lib/persisted-keys'
import { readKey, writeKey } from '@/lib/storage'

import { bindPaneGate } from './panes'
import { $activeSessionId, $selectedStoredSessionId } from './session'

export type WorkbenchTab = 'review' | 'terminal' | 'files' | 'browser'
export type CoreWorkbenchTab = WorkbenchTab | 'context'
export type WorkbenchTabKey = string
export type WorkbenchPane = 'side' | 'split' | 'bottom'

export const WORKBENCH_PANE_ID = 'workbench'

/** Legacy fixed order, kept for callers that still want the old list. */
export const WORKBENCH_TABS: readonly WorkbenchTab[] = ['review', 'terminal', 'files', 'browser']

/** The built-in tabs shown in the + menu and the New tab page. */
export const CORE_WORKBENCH_TABS: readonly CoreWorkbenchTab[] = [
  'review',
  'files',
  'terminal',
  'browser',
  'context'
]

const MAX_CLOSED_TABS = 24
const MAX_SESSIONS = 80

export interface ClosedTabEntry {
  key: WorkbenchTabKey
  title: string
  icon?: string
  detail?: string
  data?: string
  closedAt: number
}

export interface WorkbenchSessionState {
  open: boolean
  tabs: WorkbenchTabKey[]
  active: WorkbenchTabKey | null
  /** The replaceable preview tab, if one is open. */
  preview: WorkbenchTabKey | null
  splitTabs: WorkbenchTabKey[]
  splitActive: WorkbenchTabKey | null
  splitRatio: number
  bottomTabs: WorkbenchTabKey[]
  bottomActive: WorkbenchTabKey | null
  bottomOpen: boolean
  bottomHeight: number
  pinned: WorkbenchTabKey[]
  widths: Record<string, number>
  closed: ClosedTabEntry[]
  updatedAt: number
}

/** A frozen empty state; actions copy it before mutating. */
const EMPTY_SESSION: WorkbenchSessionState = Object.freeze({
  open: false,
  tabs: [],
  active: null,
  preview: null,
  splitTabs: [],
  splitActive: null,
  splitRatio: 0.5,
  bottomTabs: [],
  bottomActive: null,
  bottomOpen: false,
  bottomHeight: 220,
  pinned: [],
  widths: {},
  closed: [],
  updatedAt: 0
}) as WorkbenchSessionState

export function createEmptyWorkbenchSession(overrides: Partial<WorkbenchSessionState> = {}): WorkbenchSessionState {
  return {
    open: false,
    tabs: [],
    active: null,
    preview: null,
    splitTabs: [],
    splitActive: null,
    splitRatio: 0.5,
    bottomTabs: [],
    bottomActive: null,
    bottomOpen: false,
    bottomHeight: 220,
    pinned: [],
    widths: {},
    closed: [],
    updatedAt: 0,
    ...overrides
  }
}

/**
 * The session whose strip is showing. Runtime sessions are keyed by their
 * runtime id; a stored session by its stored id; a fresh/detached chat by a
 * single draft key. The draft key deliberately does not include the workspace:
 * changing directories while a session resumes must not throw away the strip.
 */
export const $workbenchSessionKey = computed(
  [$activeSessionId, $selectedStoredSessionId],
  (active, selected) => {
    const id = active || selected

    return id ? `session:${id}` : 'draft'
  }
)

function sanitizeClosed(value: unknown): ClosedTabEntry[] {
  if (!Array.isArray(value)) {return []}

  return value
    .filter((entry): entry is Record<string, unknown> => Boolean(entry) && typeof entry === 'object' && !Array.isArray(entry))
    .flatMap(entry => {
      const key = typeof entry.key === 'string' ? entry.key : ''

      if (!key) {return []}

      return [
        {
          key,
          title: typeof entry.title === 'string' ? entry.title : key,
          ...(typeof entry.icon === 'string' ? { icon: entry.icon } : {}),
          ...(typeof entry.detail === 'string' ? { detail: entry.detail } : {}),
          ...(typeof entry.data === 'string' ? { data: entry.data } : {}),
          closedAt: typeof entry.closedAt === 'number' && Number.isFinite(entry.closedAt) ? entry.closedAt : Date.now()
        }
      ]
    })
    .slice(0, MAX_CLOSED_TABS)
}

function stringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string' && item.length > 0) : []
}

function sanitizeWidths(value: unknown): Record<string, number> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {return {}}

  return Object.fromEntries(
    Object.entries(value).filter(
      (entry): entry is [string, number] =>
        typeof entry[1] === 'number' && Number.isFinite(entry[1]) && entry[1] > 0
    )
  )
}

function sanitizeSession(value: unknown): WorkbenchSessionState {
  const raw = value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {}
  const tabs = stringArray(raw.tabs)
  const active = typeof raw.active === 'string' && tabs.includes(raw.active) ? raw.active : null
  const preview = typeof raw.preview === 'string' && tabs.includes(raw.preview) ? raw.preview : null
  const splitTabs = stringArray(raw.splitTabs)

  const splitActive =
    typeof raw.splitActive === 'string' && splitTabs.includes(raw.splitActive) ? raw.splitActive : null

  const bottomTabs = stringArray(raw.bottomTabs)

  const bottomActive =
    typeof raw.bottomActive === 'string' && bottomTabs.includes(raw.bottomActive) ? raw.bottomActive : null

  const ratio = typeof raw.splitRatio === 'number' && Number.isFinite(raw.splitRatio) ? raw.splitRatio : 0.5

  const bottomHeight =
    typeof raw.bottomHeight === 'number' && Number.isFinite(raw.bottomHeight) ? raw.bottomHeight : 220

  return {
    open: raw.open === true,
    tabs,
    active,
    preview,
    splitTabs,
    splitActive,
    // Keep the split handle usable even if storage was hand-edited.
    splitRatio: Math.min(0.85, Math.max(0.15, ratio)),
    bottomTabs,
    bottomActive,
    bottomOpen: raw.bottomOpen === true,
    bottomHeight: Math.min(640, Math.max(120, bottomHeight)),
    pinned: stringArray(raw.pinned).filter(key => tabs.includes(key)),
    widths: sanitizeWidths(raw.widths),
    closed: sanitizeClosed(raw.closed),
    updatedAt: typeof raw.updatedAt === 'number' && Number.isFinite(raw.updatedAt) ? raw.updatedAt : 0
  }
}

function sanitizeSessions(value: unknown): Record<string, WorkbenchSessionState> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {return {}}

  return Object.fromEntries(
    Object.entries(value).flatMap(([key, session]) =>
      key ? ([[key, sanitizeSession(session)]] as const) : []
    )
  )
}

export const $workbenchSessions = persistentAtom<Record<string, WorkbenchSessionState>>(
  persistedKey('workbenchSessions'),
  {},
  Codecs.json(sanitizeSessions)
)

export const $workbenchState = computed(
  [$workbenchSessions, $workbenchSessionKey],
  (sessions, key) => sessions[key] ?? EMPTY_SESSION
)

export const $workbenchTabs = computed($workbenchState, state => state.tabs)
export const $workbenchActiveKey = computed($workbenchState, state => state.active)
export const $workbenchPreviewKey = computed($workbenchState, state => state.preview)
export const $workbenchSplitTabs = computed($workbenchState, state => state.splitTabs)
export const $workbenchSplitActiveKey = computed($workbenchState, state => state.splitActive)
export const $workbenchSplitRatio = computed($workbenchState, state => state.splitRatio)
export const $workbenchBottomTabs = computed($workbenchState, state => state.bottomTabs)
export const $workbenchBottomActiveKey = computed($workbenchState, state => state.bottomActive)
export const $workbenchBottomOpen = computed($workbenchState, state => state.bottomOpen)
export const $workbenchBottomHeight = computed($workbenchState, state => state.bottomHeight)
export const $workbenchPinned = computed($workbenchState, state => state.pinned)
export const $workbenchWidths = computed($workbenchState, state => state.widths)
export const $workbenchClosed = computed($workbenchState, state => state.closed)

export function workbenchTabKey(tab: CoreWorkbenchTab): WorkbenchTabKey {
  return `${tab}:main`
}

export function tabKindFromKey(key: string): string {
  const index = key.indexOf(':')

  return index === -1 ? key : key.slice(0, index)
}

/** Legacy views collapse file tabs into Files and ignore Context. */
export function legacyKindFromKey(key: string | null | undefined): WorkbenchTab | null {
  if (!key) {return null}
  const kind = tabKindFromKey(key)

  if (kind === 'file') {return 'files'}

  if (kind === 'review' || kind === 'files' || kind === 'terminal' || kind === 'browser') {return kind}

  return null
}

export function isCoreWorkbenchTab(value: string): value is CoreWorkbenchTab {
  return (CORE_WORKBENCH_TABS as readonly string[]).includes(value)
}

function newestSessionState(): WorkbenchSessionState {
  return createEmptyWorkbenchSession({ updatedAt: Date.now() })
}

// The pre-host layout is read once. After the first session is created the old
// keys are removed, so clearing storage later cannot resurrect a stale tab.
let legacyConsumed = false
let legacyOpen = false
let legacyTab: WorkbenchTab | null = null

function readLegacyOnce(): void {
  if (legacyConsumed) {return}

  legacyConsumed = true
  legacyOpen = readKey(persistedKey('workbenchOpen')) === 'true'
  const rawTab = readKey(persistedKey('workbenchTab'))
  legacyTab = rawTab && (WORKBENCH_TABS as readonly string[]).includes(rawTab) ? (rawTab as WorkbenchTab) : null

  writeKey(persistedKey('workbenchOpen'), null)
  writeKey(persistedKey('workbenchTab'), null)
}

function newSessionState(): WorkbenchSessionState {
  readLegacyOnce()

  const state = newestSessionState()

  if (!legacyOpen) {return state}

  const key = workbenchTabKey(legacyTab ?? 'review')

  return {
    ...state,
    open: true,
    tabs: [key],
    active: key
  }
}

function updateSession(mutator: (state: WorkbenchSessionState) => WorkbenchSessionState): WorkbenchSessionState {
  const key = $workbenchSessionKey.get()
  const all = $workbenchSessions.get()
  const current = all[key] ?? newSessionState()
  const next = mutator(current)

  if (next === current) {return current}

  const stamped: WorkbenchSessionState = { ...next, updatedAt: Date.now() }
  const entries = Object.entries({ ...all, [key]: stamped })

  const trimmed = entries
    .sort((a, b) => a[1].updatedAt - b[1].updatedAt)
    .slice(-MAX_SESSIONS)

  $workbenchSessions.set(Object.fromEntries(trimmed))

  return stamped
}

function replaceTabList(
  state: WorkbenchSessionState,
  pane: WorkbenchPane,
  tabs: WorkbenchTabKey[],
  active: WorkbenchTabKey | null
): WorkbenchSessionState {
  if (pane === 'split') {return { ...state, splitTabs: tabs, splitActive: active }}

  if (pane === 'bottom') {return { ...state, bottomTabs: tabs, bottomActive: active }}

  return { ...state, tabs, active }
}

function activeFor(
  tabs: WorkbenchTabKey[],
  removed: WorkbenchTabKey,
  index: number,
  current: WorkbenchTabKey | null
): WorkbenchTabKey | null {
  if (tabs.length === 0) {return null}

  if (current !== removed) {return current}

  return tabs[Math.min(index, tabs.length - 1)] ?? null
}

/** Keeps the legacy `$workbenchTab` atom in step with the session's active tab. */
export const $workbenchTab = atom<WorkbenchTab>('review')

/**
 * The drawer's open flag. `bindPaneGate` needs a writable atom, while the
 * authoritative value lives in the session state. This bridge lets
 * `togglePane('workbench')`, the pin control and the session state agree.
 */
export const $workbenchOpen = atom(false)
let syncingOpen = false

$workbenchOpen.listen(open => {
  if (syncingOpen) {return}

  updateSession(state => (state.open === open ? state : { ...state, open }))
})

$workbenchState.listen(state => {
  if (syncingOpen || $workbenchOpen.get() === state.open) {return}

  syncingOpen = true
  $workbenchOpen.set(state.open)
  syncingOpen = false
})

bindPaneGate(WORKBENCH_PANE_ID, $workbenchOpen)

/** The legacy view kind of the active tab, or null while the panel is shut. */
export const $workbenchActiveTab = computed($workbenchState, state =>
  state.open ? legacyKindFromKey(state.active) : null
)

$workbenchActiveTab.listen(tab => {
  if (tab && $workbenchTab.get() !== tab) {$workbenchTab.set(tab)}
})

// Seed the legacy atom from the session state on boot.
const initialActiveTab = $workbenchActiveTab.get()

if (initialActiveTab) {$workbenchTab.set(initialActiveTab)}
$workbenchOpen.set($workbenchState.get().open)

/**
 * A kind may have several instances (terminals, browser pages). Its provider
 * registers how to open the current/next instance so `openWorkbench('terminal')`
 * and the + menu land on a real tab rather than a synthetic aggregate.
 */
const kindOpeners = new Map<CoreWorkbenchTab, () => void>()

export function registerWorkbenchOpener(kind: CoreWorkbenchTab, open: () => void): void {
  kindOpeners.set(kind, open)
}

/** Opens the panel, optionally selecting a built-in tab. */
export function openWorkbench(tab?: CoreWorkbenchTab): void {
  if (!tab) {
    updateSession(state => (state.open ? state : { ...state, open: true }))

    return
  }

  selectWorkbenchTab(tab)
}

export function closeWorkbench(): void {
  updateSession(state => (state.open ? { ...state, open: false } : state))
}

/** Shows the host-owned New tab page without clearing the strip. */
export function showWorkbenchNewTab(): void {
  updateSession(state => ({ ...state, open: true, active: null }))
}

export function openWorkbenchTabKey(
  key: WorkbenchTabKey,
  options: { activate?: boolean; openPanel?: boolean; preview?: boolean } = {}
): void {
  const { activate = true, openPanel = true, preview = false } = options
  const validKey = key.trim()

  if (!validKey) {return}

  updateSession(state => {
    let tabs = state.tabs

    // A preview replaces the previous preview tab instead of accumulating a
    // tab per file the user clicks through.
    if (preview && state.preview && state.preview !== validKey) {
      tabs = tabs.filter(item => item !== state.preview)
    }

    if (!tabs.includes(validKey)) {
      tabs = [...tabs, validKey]
    }

    return {
      ...state,
      open: openPanel ? true : state.open,
      tabs,
      active: activate ? validKey : state.active,
      preview: preview ? validKey : state.preview === validKey ? null : state.preview
    }
  })
}

export function selectWorkbenchTab(tab: CoreWorkbenchTab): void {
  const opener = kindOpeners.get(tab)

  if (opener) {
    opener()

    return
  }

  openWorkbenchTabKey(workbenchTabKey(tab))
}

export function selectWorkbenchTabKey(key: WorkbenchTabKey): void {
  openWorkbenchTabKey(key)
}

function resolveTabKey(tab: CoreWorkbenchTab | WorkbenchTabKey): WorkbenchTabKey {
  if (tab.includes(':')) {return tab}

  const state = $workbenchState.get()
  const direct = workbenchTabKey(tab as CoreWorkbenchTab)

  if (state.tabs.includes(direct)) {return direct}

  if (state.active && legacyKindFromKey(state.active) === tab) {return state.active}

  return state.tabs.find(key => legacyKindFromKey(key) === tab) ?? direct
}

/**
 * Closes a tab. A built-in kind (for legacy callers) closes the active instance
 * of that kind, or the only instance; an explicit key closes exactly that tab.
 */
export function closeWorkbenchTab(tab: CoreWorkbenchTab | WorkbenchTabKey, closed?: ClosedTabEntry): void {
  closeWorkbenchTabKey(resolveTabKey(tab), closed)
}

export function closeWorkbenchTabKey(key: WorkbenchTabKey, closed?: ClosedTabEntry): void {
  updateSession(state => {
    const index = state.tabs.indexOf(key)

    if (index === -1) {return state}

    const tabs = state.tabs.filter(item => item !== key)
    const active = activeFor(tabs, key, index, state.active)

    const entry: ClosedTabEntry = closed ?? {
      key,
      title: key,
      detail: tabKindFromKey(key),
      data: key,
      closedAt: Date.now()
    }

    const nextClosed = [entry, ...state.closed.filter(item => item.key !== key)].slice(0, MAX_CLOSED_TABS)

    return {
      ...state,
      tabs,
      active,
      preview: state.preview === key ? null : state.preview,
      pinned: state.pinned.filter(item => item !== key),
      closed: nextClosed,
      // Closing the last tab closes the region, like OpenCode's onEmptied.
      open: tabs.length > 0 ? state.open : false
    }
  })
}

/** Removes a tab without recording it in Recently closed (launcher tabs). */
export function dropWorkbenchTabKey(key: WorkbenchTabKey): void {
  updateSession(state => {
    const index = state.tabs.indexOf(key)

    if (index === -1) {return state}

    const tabs = state.tabs.filter(item => item !== key)

    return {
      ...state,
      tabs,
      active: activeFor(tabs, key, index, state.active),
      preview: state.preview === key ? null : state.preview,
      pinned: state.pinned.filter(item => item !== key),
      open: tabs.length > 0 ? state.open : false
    }
  })
}

export function toggleWorkbench(tab: CoreWorkbenchTab): void {
  // Dev-only latency sample for the interaction harness (click → paint).
  const stopTiming = startInteraction('workbench-toggle')

  if ($workbenchOpen.get() && $workbenchActiveTab.get() === tab) {
    closeWorkbench()
    stopTiming({ paint: true })

    return
  }

  selectWorkbenchTab(tab)
  stopTiming({ paint: true })
}

export function isWorkbenchTabOpen(tab: CoreWorkbenchTab): boolean {
  return $workbenchOpen.get() && $workbenchActiveTab.get() === tab
}

/** Moves a tab to another pane, optionally before another key. */
export function moveWorkbenchTab(key: WorkbenchTabKey, pane: WorkbenchPane, before?: WorkbenchTabKey): void {
  updateSession(state => {
    const fromSide = state.tabs.includes(key)
    const fromSplit = state.splitTabs.includes(key)
    const fromBottom = state.bottomTabs.includes(key)

    if (!fromSide && !fromSplit && !fromBottom) {return state}

    const tabs = state.tabs.filter(item => item !== key)
    const splitTabs = state.splitTabs.filter(item => item !== key)
    const bottomTabs = state.bottomTabs.filter(item => item !== key)

    const insert = <T,>(list: T[], value: T): T[] => {
      if (!before) {return [...list, value]}
      const index = list.indexOf(before as unknown as T)

      return index === -1 ? [...list, value] : [...list.slice(0, index), value, ...list.slice(index)]
    }

    if (pane === 'split') {
      return {
        ...state,
        tabs,
        active: activeFor(tabs, key, tabs.length, state.active),
        splitTabs: insert(splitTabs, key),
        splitActive: key,
        bottomTabs
      }
    }

    if (pane === 'bottom') {
      return {
        ...state,
        tabs,
        active: activeFor(tabs, key, tabs.length, state.active),
        splitTabs,
        splitActive: activeFor(splitTabs, key, splitTabs.length, state.splitActive),
        bottomTabs: insert(bottomTabs, key),
        bottomActive: key,
        bottomOpen: true
      }
    }

    return {
      ...state,
      tabs: insert(tabs, key),
      active: key,
      splitTabs,
      splitActive: activeFor(splitTabs, key, splitTabs.length, state.splitActive),
      bottomTabs,
      bottomActive: activeFor(bottomTabs, key, bottomTabs.length, state.bottomActive)
    }
  })
}

export function reorderWorkbenchTabs(tabs: WorkbenchTabKey[]): void {
  updateSession(state => {
    const allowed = new Set(state.tabs)
    const ordered = tabs.filter(key => allowed.has(key))
    const missing = state.tabs.filter(key => !ordered.includes(key))

    return { ...state, tabs: [...ordered, ...missing] }
  })
}

// Providers can register how to recreate their backing store entry when a
// closed tab is reopened (browser tabs need their URL/id, terminals their
// cwd). Without this the tab key reopened to an unresolvable blank pane.
const closedRestorers = new Map<string, (entry: ClosedTabEntry) => void>()

export function registerWorkbenchRestorer(kind: string, restore: (entry: ClosedTabEntry) => void): void {
  if (kind && restore) {closedRestorers.set(kind, restore)}
}

function restoreClosedEntry(entry: ClosedTabEntry | undefined): void {
  if (!entry) {return}

  try {
    closedRestorers.get(entry.detail || tabKindFromKey(entry.key))?.(entry)
  } catch {
    // Restore is best-effort; the tab still opens and the provider can show
    // its own empty/error state.
  }
}

export function reopenLastClosedWorkbenchTab(): void {
  restoreClosedEntry($workbenchState.get().closed[0])

  updateSession(state => {
    const [entry, ...rest] = state.closed

    if (!entry) {return state}

    const tabs = state.tabs.includes(entry.key) ? state.tabs : [...state.tabs, entry.key]

    return {
      ...state,
      open: true,
      tabs,
      active: entry.key,
      closed: rest
    }
  })
}

export function reopenClosedWorkbenchTab(key: WorkbenchTabKey): void {
  restoreClosedEntry($workbenchState.get().closed.find(entry => entry.key === key))

  updateSession(state => {
    if (!state.closed.some(entry => entry.key === key)) {return state}

    const tabs = state.tabs.includes(key) ? state.tabs : [...state.tabs, key]

    return {
      ...state,
      open: true,
      tabs,
      active: key,
      closed: state.closed.filter(entry => entry.key !== key)
    }
  })
}

export function clearClosedWorkbenchTabs(): void {
  updateSession(state => (state.closed.length === 0 ? state : { ...state, closed: [] }))
}

export function toggleWorkbenchPin(key: WorkbenchTabKey): void {
  updateSession(state => {
    if (!state.tabs.includes(key)) {return state}

    const pinned = state.pinned.includes(key)
      ? state.pinned.filter(item => item !== key)
      : [...state.pinned, key]

    return { ...state, pinned }
  })
}

export function setWorkbenchWidth(kind: string, width: number | null): void {
  updateSession(state => {
    if (width === null) {
      const { [kind]: _removed, ...rest } = state.widths

      return { ...state, widths: rest }
    }

    if (!Number.isFinite(width) || width <= 0) {return state}

    return { ...state, widths: { ...state.widths, [kind]: Math.round(width) } }
  })
}

export function workbenchWidthFor(kind: string): number | undefined {
  return $workbenchWidths.get()[kind]
}

export function setWorkbenchSplitRatio(ratio: number): void {
  if (!Number.isFinite(ratio)) {return}

  updateSession(state => {
    const next = Math.min(0.85, Math.max(0.15, ratio))

    return next === state.splitRatio ? state : { ...state, splitRatio: next }
  })
}

export function setWorkbenchBottomOpen(open: boolean): void {
  updateSession(state => (state.bottomOpen === open ? state : { ...state, bottomOpen: open }))
}

export function setWorkbenchBottomHeight(height: number): void {
  if (!Number.isFinite(height)) {return}

  updateSession(state => {
    const next = Math.min(640, Math.max(120, Math.round(height)))

    return next === state.bottomHeight ? state : { ...state, bottomHeight: next }
  })
}

export function selectWorkbenchSplitTab(key: WorkbenchTabKey): void {
  updateSession(state => (state.splitTabs.includes(key) ? { ...state, splitActive: key } : state))
}

export function selectWorkbenchBottomTab(key: WorkbenchTabKey): void {
  updateSession(state =>
    state.bottomTabs.includes(key) ? { ...state, bottomActive: key, bottomOpen: true } : state
  )
}

/** All side-strip keys in order, pinned first like the host's strip. */
export const $workbenchStrip = computed([$workbenchTabs, $workbenchPinned], (tabs, pinned) => {
  const pinnedSet = new Set(pinned)

  return [...tabs.filter(key => pinnedSet.has(key)), ...tabs.filter(key => !pinnedSet.has(key))]
})

/** Read the state of a pane for renderers that do not subscribe to every atom. */
export function workbenchPaneState(pane: WorkbenchPane): {
  tabs: readonly WorkbenchTabKey[]
  active: WorkbenchTabKey | null
} {
  const state = $workbenchState.get()

  if (pane === 'split') {return { tabs: state.splitTabs, active: state.splitActive }}

  if (pane === 'bottom') {return { tabs: state.bottomTabs, active: state.bottomActive }}

  return { tabs: state.tabs, active: state.active }
}

export const $workbenchHasTabs: ReadableAtom<boolean> = computed($workbenchState, state => state.tabs.length > 0)

// ── Inner panel sidebar (Review / Files) ──────────────────────────────────
// OpenCode's review and file panels share one collapsible inner sidebar: a
// title, stats, filter, tree/list switch and a draggable width that remembers
// which edge it docks to. Persisting it globally (not per session) matches how
// the host itself remembers widths.

export interface WorkbenchSidebarState {
  width: number
  side: 'left' | 'right'
  collapsed: boolean
  mode: 'tree' | 'list'
}

const DEFAULT_SIDEBAR: WorkbenchSidebarState = {
  width: 240,
  side: 'left',
  collapsed: false,
  mode: 'tree'
}

function sanitizeSidebars(value: unknown): Record<string, WorkbenchSidebarState> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {return {}}

  return Object.fromEntries(
    Object.entries(value).flatMap(([key, raw]) => {
      if (!key || !raw || typeof raw !== 'object' || Array.isArray(raw)) {return []}
      const entry = raw as Record<string, unknown>
      const width = typeof entry.width === 'number' && Number.isFinite(entry.width) ? entry.width : DEFAULT_SIDEBAR.width

      return [
        [
          key,
          {
            width: Math.min(420, Math.max(160, Math.round(width))),
            side: entry.side === 'right' ? 'right' : 'left',
            collapsed: entry.collapsed === true,
            mode: entry.mode === 'list' ? 'list' : 'tree'
          }
        ] as const
      ]
    })
  )
}

export const $workbenchSidebars = persistentAtom<Record<string, WorkbenchSidebarState>>(
  persistedKey('workbenchSidebars'),
  {},
  Codecs.json(sanitizeSidebars)
)

export function workbenchSidebarState(id: string): WorkbenchSidebarState {
  return $workbenchSidebars.get()[id] ?? DEFAULT_SIDEBAR
}

export function setWorkbenchSidebar(id: string, patch: Partial<WorkbenchSidebarState>): void {
  if (!id) {return}

  const current = workbenchSidebarState(id)

  const next: WorkbenchSidebarState = {
    ...current,
    ...patch,
    width:
      patch.width === undefined
        ? current.width
        : Math.min(420, Math.max(160, Math.round(patch.width)))
  }

  if (
    next.width === current.width &&
    next.side === current.side &&
    next.collapsed === current.collapsed &&
    next.mode === current.mode
  ) {
    return
  }

  $workbenchSidebars.set({ ...$workbenchSidebars.get(), [id]: next })
}

// ── Narrow navigation views ───────────────────────────────────────────────
// OpenCode's narrow layout offers three presentations of the same tab set:
// `tab` (a compact strip), `menu` (a searchable dropdown) and `drawer` (a
// wider list). Each one keeps its own last-selected tab and search query, so
// switching presentations restores that view instead of resetting it.

export type WorkbenchNarrowView = 'tab' | 'menu' | 'drawer'

export interface WorkbenchNarrowViewState {
  activeKey: WorkbenchTabKey | null
  query: string
}

export interface WorkbenchNarrowState {
  view: WorkbenchNarrowView
  views: Record<WorkbenchNarrowView, WorkbenchNarrowViewState>
}

export const WORKBENCH_NARROW_VIEWS: readonly WorkbenchNarrowView[] = ['tab', 'menu', 'drawer']

function emptyNarrowViews(): Record<WorkbenchNarrowView, WorkbenchNarrowViewState> {
  return {
    tab: { activeKey: null, query: '' },
    menu: { activeKey: null, query: '' },
    drawer: { activeKey: null, query: '' }
  }
}

function sanitizeNarrow(value: unknown): WorkbenchNarrowState {
  const raw = value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {}

  const view = WORKBENCH_NARROW_VIEWS.includes(raw.view as WorkbenchNarrowView)
    ? (raw.view as WorkbenchNarrowView)
    : 'tab'

  const rawViews =
    raw.views && typeof raw.views === 'object' && !Array.isArray(raw.views)
      ? (raw.views as Record<string, unknown>)
      : {}

  const views = emptyNarrowViews()

  for (const name of WORKBENCH_NARROW_VIEWS) {
    const entry =
      rawViews[name] && typeof rawViews[name] === 'object' && !Array.isArray(rawViews[name])
        ? (rawViews[name] as Record<string, unknown>)
        : {}

    views[name] = {
      activeKey: typeof entry.activeKey === 'string' && entry.activeKey ? entry.activeKey : null,
      query: typeof entry.query === 'string' ? entry.query : ''
    }
  }

  return { view, views }
}

export const $workbenchNarrow = persistentAtom<WorkbenchNarrowState>(
  persistedKey('workbenchNarrow'),
  { view: 'tab', views: emptyNarrowViews() },
  Codecs.json(sanitizeNarrow)
)

export function workbenchNarrowView(): WorkbenchNarrowView {
  return $workbenchNarrow.get().view
}

export function setWorkbenchNarrowQuery(view: WorkbenchNarrowView, query: string): void {
  const state = $workbenchNarrow.get()

  $workbenchNarrow.set({
    ...state,
    views: { ...state.views, [view]: { ...state.views[view], query } }
  })
}

/** Remember a tab in the active narrow view and make it the visible one. */
export function setWorkbenchNarrowViewActive(key: WorkbenchTabKey): void {
  const state = $workbenchNarrow.get()
  const view = state.view

  $workbenchNarrow.set({
    ...state,
    views: { ...state.views, [view]: { ...state.views[view], activeKey: key } }
  })

  if ($workbenchSplitTabs.get().includes(key)) {selectWorkbenchSplitTab(key)}
  else if ($workbenchBottomTabs.get().includes(key)) {selectWorkbenchBottomTab(key)}
  else {selectWorkbenchTabKey(key)}
}

/** Switch presentation; restore that view's cached tab when it is still open. */
export function setWorkbenchNarrowView(view: WorkbenchNarrowView): void {
  const state = $workbenchNarrow.get()

  const open = new Set<WorkbenchTabKey>([
    ...$workbenchTabs.get(),
    ...$workbenchSplitTabs.get(),
    ...$workbenchBottomTabs.get()
  ])

  const cached = state.views[view]?.activeKey

  const current =
    $workbenchActiveKey.get() ?? $workbenchSplitActiveKey.get() ?? $workbenchBottomActiveKey.get()

  const target = cached && open.has(cached) ? cached : current

  $workbenchNarrow.set({
    view,
    views: {
      ...state.views,
      [view]: { ...state.views[view], activeKey: target ?? null }
    }
  })

  if (target && target !== current) {
    if ($workbenchSplitTabs.get().includes(target)) {selectWorkbenchSplitTab(target)}
    else if ($workbenchBottomTabs.get().includes(target)) {selectWorkbenchBottomTab(target)}
    else {selectWorkbenchTabKey(target)}
  }
}
