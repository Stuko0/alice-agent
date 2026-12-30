import { atom } from 'nanostores'

import {
  $activeBrowserTabId,
  $browserTabs,
  browserTabKey,
  closeBrowserTab,
  upsertBrowserTab
} from '@/store/browser-tabs'
import { $busy, $currentCwd } from '@/store/session'
import {
  $workbenchActiveKey,
  $workbenchBottomTabs,
  $workbenchOpen,
  $workbenchPinned,
  $workbenchSplitTabs,
  $workbenchTabs,
  dropWorkbenchTabKey,
  openWorkbenchTabKey,
  tabKindFromKey,
  type WorkbenchTabKey
} from '@/store/workbench'

import { fileTabKey, fileTabPath } from './files'

/**
 * Presentation governor for the agent's use of the Workbench.
 *
 * The agent declares intent (`workbench` tool); this module decides what
 * actually happens in the user's surface:
 *  - at most one focus-stealing activation per turn,
 *  - never steals focus while the user is interacting with the panel (<30s),
 *  - keeps agent-owned tabs bounded (1 preview slot + 8 tabs),
 *  - closes only tabs the agent opened.
 *
 * The renderer stays the single source of truth; Python never mirrors this.
 */

export const AGENT_FOCUS_GRACE_MS = 30_000
export const MAX_AGENT_TABS = 8

/** Request id of a pending `workbench.state.request` (answered by the shell). */
export const $workbenchStateRequest = atom<string | null>(null)

let lastUserInteractionAt = 0
let activationsThisTurn = 0
let ownedTabs: WorkbenchTabKey[] = []
let ownedPreviewKey: WorkbenchTabKey | null = null

// A new turn resets the activation budget. `$busy` flips true on run start and
// false at the end; resetting on the rising edge is enough.
$busy.subscribe(busy => {
  if (busy) {
    activationsThisTurn = 0
  }
})

/** Called from the shell on real user input inside the Workbench. */
export function markWorkbenchUserInteraction(): void {
  lastUserInteractionAt = Date.now()
}

export function resetWorkbenchGovernor(): void {
  lastUserInteractionAt = 0
  activationsThisTurn = 0
  ownedTabs = []
  ownedPreviewKey = null
}

export function agentOwnedTabs(): readonly WorkbenchTabKey[] {
  return ownedTabs
}

const BUILTIN_KINDS = new Set(['browser', 'context', 'files', 'review', 'terminal'])

/** Canonical tab key for a tool target, creating the browser tab if needed. */
export function resolveWorkbenchTarget(target: string, activate = false): WorkbenchTabKey | null {
  const value = target.trim()

  if (!value) {
    return null
  }

  if (BUILTIN_KINDS.has(value)) {
    return `${value}:main`
  }

  if (/^https?:\/\//i.test(value)) {
    const existing = $browserTabs.get().find(tab => tab.kind === 'web' && tab.url === value)

    if (existing) {
      if (activate) {
        $activeBrowserTabId.set(existing.id)
      }

      return browserTabKey(existing.id)
    }

    const id = upsertBrowserTab(value, undefined, { activate })

    return browserTabKey(id)
  }

  const absolute = value.startsWith('/') ? value : `${$currentCwd.get().replace(/\/$/, '')}/${value}`

  return fileTabKey(absolute)
}

function tabTitle(key: WorkbenchTabKey): string {
  const kind = tabKindFromKey(key)

  if (kind === 'file') {
    const path = fileTabPath(key)

    return path ? (path.split('/').pop() ?? path) : key
  }

  if (kind === 'browser') {
    const id = key.slice('browser:'.length)
    const tab = $browserTabs.get().find(item => item.id === id)

    return tab?.title || tab?.url || 'Browser'
  }

  return kind.charAt(0).toUpperCase() + kind.slice(1)
}

/** Metadata snapshot answered to `workbench(action='list')`. */
export function workbenchStateSnapshot(): {
  active: string | null
  open: boolean
  pane: string
  tabs: Array<{ agent: boolean; key: string; kind: string; pinned: boolean; title: string }>
} {
  const pinned = new Set($workbenchPinned.get())

  const keys = new Set([
    ...$workbenchTabs.get(),
    ...$workbenchSplitTabs.get(),
    ...$workbenchBottomTabs.get()
  ])

  return {
    active: $workbenchActiveKey.get(),
    open: $workbenchOpen.get(),
    pane: 'workbench',
    tabs: [...keys].map(key => ({
      agent: ownedTabs.includes(key),
      key,
      kind: tabKindFromKey(key),
      pinned: pinned.has(key),
      title: tabTitle(key)
    }))
  }
}

function forgetOwned(key: WorkbenchTabKey): void {
  ownedTabs = ownedTabs.filter(item => item !== key)

  if (ownedPreviewKey === key) {
    ownedPreviewKey = null
  }
}

function dropOwned(key: WorkbenchTabKey, closeTab: boolean): void {
  forgetOwned(key)

  if (!closeTab) {
    return
  }

  if (key.startsWith('browser:')) {
    // Also drops the Workbench tab; keeps $browserTabs from accumulating.
    closeBrowserTab(key.slice('browser:'.length))

    return
  }

  dropWorkbenchTabKey(key)
}

export interface AgentShowRequest {
  activate?: boolean
  mode?: 'keep' | 'preview'
  target: string
}

/** Apply a `workbench.show` request. Returns the resolved key (or null). */
export function agentWorkbenchShow({ activate = true, mode = 'keep', target }: AgentShowRequest): WorkbenchTabKey | null {
  const wantsActivation = Boolean(activate)

  const canActivate =
    wantsActivation &&
    activationsThisTurn === 0 &&
    Date.now() - lastUserInteractionAt >= AGENT_FOCUS_GRACE_MS

  if (canActivate) {
    activationsThisTurn += 1
  }

  const key = resolveWorkbenchTarget(target, canActivate)

  if (!key) {
    return null
  }

  openWorkbenchTabKey(key, {
    activate: canActivate,
    openPanel: true,
    preview: mode === 'preview'
  })

  if (!ownedTabs.includes(key)) {
    ownedTabs = [...ownedTabs, key]
  }

  if (mode === 'preview') {
    if (ownedPreviewKey && ownedPreviewKey !== key) {
      dropOwned(ownedPreviewKey, true)
    }

    ownedPreviewKey = key
  }

  while (ownedTabs.length > MAX_AGENT_TABS) {
    dropOwned(ownedTabs[0], true)
  }

  return key
}

/** Apply a `workbench.close` request. Only the agent's own tabs are closed. */
export function agentWorkbenchClose(target: string): { closed: boolean; key: WorkbenchTabKey | null } {
  const key = resolveWorkbenchTarget(target, false)

  if (!key || !ownedTabs.includes(key)) {
    return { closed: false, key }
  }

  dropOwned(key, true)

  return { closed: true, key }
}
