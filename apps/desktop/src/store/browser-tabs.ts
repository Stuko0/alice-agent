import { atom } from 'nanostores'

import { startInteraction } from '@/lib/interaction-telemetry'
import { persistentAtom } from '@/lib/persisted'
import { persistedKey } from '@/lib/persisted-keys'

import { $browserOpen } from './browser'
import { $activeSessionId } from './session'
import {
  closeWorkbenchTabKey,
  dropWorkbenchTabKey,
  isWorkbenchTabOpen,
  openWorkbenchTabKey,
  registerWorkbenchOpener,
  registerWorkbenchRestorer
} from './workbench'

/**
 * Tabs of the native browser pane.
 *
 * One WebKitGTK view is shared by every `web` tab: switching tabs navigates
 * that view (per-tab back/forward history is not preserved — a deliberate
 * Fase 2 trade-off). `file` tabs render in React with the existing local-file
 * previewer instead of touching the native surface.
 */
export type BrowserTabKind = 'file' | 'web'

export interface BrowserTab {
  /** Unique id (incremental). */
  id: string
  /** `web` = URL in the native engine; `file` = path in the React viewer. */
  kind: BrowserTabKind
  /** Page URL for web tabs, absolute path for file tabs. */
  url: string
  /** Inline bytes for an image tab whose on-disk copy may be transient. */
  dataUrl?: string
  title: string
  /** ISO timestamp of when this tab was created */
  createdAt: string
  /** ISO timestamp of last activity (navigate, click, scroll) */
  lastActiveAt: string
  /** Session that created the tab. Absent legacy tabs are visible everywhere. */
  sessionId?: null | string
}

export type BrowserTabsState = BrowserTab[]

export function browserTabKey(id: string): string {
  return `browser:${id}`
}

/** Open a page tab and retire the legacy aggregate once a real page exists. */
function openBrowserTabInWorkbench(id: string, activate: boolean): void {
  openWorkbenchTabKey(browserTabKey(id), { activate, openPanel: activate })

  if (activate) {dropWorkbenchTabKey('browser:main')}
}

function sanitizeBrowserTabs(value: unknown): BrowserTabsState {
  if (!Array.isArray(value)) {return []}

  return value.flatMap(entry => {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {return []}
    const value = entry as Record<string, unknown>
    const id = typeof value.id === 'string' ? value.id : ''
    const url = typeof value.url === 'string' ? value.url : ''

    if (!id || !url || value.kind !== 'web') {return []}

    return [
      {
        createdAt: typeof value.createdAt === 'string' ? value.createdAt : now(),
        id,
        kind: 'web' as const,
        lastActiveAt: typeof value.lastActiveAt === 'string' ? value.lastActiveAt : now(),
        ...(typeof value.sessionId === 'string' && value.sessionId ? { sessionId: value.sessionId } : {}),
        title: typeof value.title === 'string' ? value.title : url,
        url
      }
    ]
  })
}

export const $browserTabs = persistentAtom<BrowserTabsState>(persistedKey('browserTabs'), [], {
  decode: raw => sanitizeBrowserTabs(JSON.parse(raw)),
  // File preview tabs can carry inline image bytes; only web tabs are restored.
  encode: tabs =>
    JSON.stringify(
      tabs
        .filter(tab => tab.kind === 'web')
        .map(tab => {
          const { dataUrl: _dataUrl, ...rest } = tab

          return rest
        })
    )
})
export const $activeBrowserTabId = atom<null | string>(null)

/** New URLs that arrived while the pane was closed. Cleared when it opens. */
export const $browserUnread = atom(0)

let _nextId = $browserTabs.get().reduce((max, tab) => {
  const suffix = Number(tab.id.split('-').pop())

  return Number.isFinite(suffix) ? Math.max(max, suffix) : max
}, 0)

function nextId(): string {
  _nextId++

  return `browser-${_nextId}`
}

function now(): string {
  return new Date().toISOString()
}

function setTabs(tabs: BrowserTabsState): void {
  $browserTabs.set(tabs)
}

function badge(): void {
  // Count anything that arrived while the Browser tab wasn't the one on screen —
  // closed panel or another tab. The agent must never steal the surface.
  if (!isWorkbenchTabOpen('browser')) {
    $browserUnread.set($browserUnread.get() + 1)
  }
}

/** Open (or focus) a web tab. */
export function openWebTab(url: string, options: { activate?: boolean; title?: string } = {}): string {
  const { activate = true, title } = options
  const existing = $browserTabs.get().find(tab => tab.kind === 'web' && tab.url === url)

  if (existing) {
    setTabs(
      $browserTabs.get().map(tab => (tab.id === existing.id ? { ...tab, lastActiveAt: now() } : tab))
    )

    if (activate) {
      $activeBrowserTabId.set(existing.id)
      openBrowserTabInWorkbench(existing.id, true)
    }

    return existing.id
  }

  const tab: BrowserTab = {
    createdAt: now(),
    id: nextId(),
    kind: 'web',
    lastActiveAt: now(),
    sessionId: $activeSessionId.get(),
    title: title || url || 'New tab',
    url
  }

  setTabs([...$browserTabs.get(), tab])
  openBrowserTabInWorkbench(tab.id, activate)

  if (activate) {
    $activeBrowserTabId.set(tab.id)
  } else {
    // Arrived in the background: count it so the tab strip's browser suit shows
    // there is something new without opening the panel.
    badge()
  }

  return tab.id
}

/** Open (or focus) a file tab rendered by the React previewer. */
export function openFileTab(
  path: string,
  options: { activate?: boolean; dataUrl?: string; title?: string } = {}
): string {
  const { activate = true, dataUrl, title } = options
  const existing = $browserTabs.get().find(tab => tab.kind === 'file' && tab.url === path)

  if (existing) {
    if (dataUrl && dataUrl !== existing.dataUrl) {
      setTabs($browserTabs.get().map(tab => (tab.id === existing.id ? { ...tab, dataUrl } : tab)))
    }

    if (activate) {
      $activeBrowserTabId.set(existing.id)
      openBrowserTabInWorkbench(existing.id, true)
    }

    return existing.id
  }

  const tab: BrowserTab = {
    createdAt: now(),
    dataUrl,
    id: nextId(),
    kind: 'file',
    lastActiveAt: now(),
    sessionId: $activeSessionId.get(),
    title: title || path.split('/').pop() || path,
    url: path
  }

  setTabs([...$browserTabs.get(), tab])
  openBrowserTabInWorkbench(tab.id, activate)

  if (activate) {
    $activeBrowserTabId.set(tab.id)
  } else {
    // Arrived in the background: count it so the tab strip's browser suit shows
    // there is something new without opening the panel.
    badge()
  }

  return tab.id
}

/**
 * Arrival from outside the pane (agent navigation, preview target).
 *
 * Activates the tab by default: when Alice is showing a page, the panel should
 * be showing that page. `activate: false` keeps it in the background (badge
 * only) for callers that must not take the surface over.
 */
export function upsertBrowserTab(
  url: string,
  title?: string,
  options: { activate?: boolean } = {}
): string {
  const { activate = true } = options
  const existing = $browserTabs.get().find(tab => tab.kind === 'web' && tab.url === url)

  if (existing) {
    setTabs(
      $browserTabs.get().map(tab =>
        tab.id === existing.id ? { ...tab, lastActiveAt: now(), title: title || tab.title } : tab
      )
    )

    if (activate) {
      $activeBrowserTabId.set(existing.id)
      openBrowserTabInWorkbench(existing.id, true)
    } else {
      badge()
    }

    return existing.id
  }

  const tab: BrowserTab = {
    createdAt: now(),
    id: nextId(),
    kind: 'web',
    lastActiveAt: now(),
    sessionId: $activeSessionId.get(),
    title: title || url,
    url
  }

  setTabs([...$browserTabs.get(), tab])
  openBrowserTabInWorkbench(tab.id, activate)

  if (activate) {
    $activeBrowserTabId.set(tab.id)
  } else {
    badge()
  }

  return tab.id
}

export function activateBrowserTab(id: string): void {
  if ($browserTabs.get().some(tab => tab.id === id)) {
    // Dev-only latency sample for the interaction harness.
    const stopTiming = startInteraction('browser-tab-switch')

    $activeBrowserTabId.set(id)
    openBrowserTabInWorkbench(id, true)
    stopTiming({ paint: true })
  }
}

export function closeBrowserTab(id: string): void {
  const tabs = $browserTabs.get()
  const index = tabs.findIndex(tab => tab.id === id)

  if (index === -1) {
    return
  }

  const tab = tabs[index]
  const next = tabs.filter(item => item.id !== id)
  setTabs(next)
  closeWorkbenchTabKey(browserTabKey(id), {
    key: browserTabKey(id),
    title: tab.title || tab.url || 'Browser',
    detail: 'browser',
    data: JSON.stringify({ id: tab.id, kind: tab.kind, title: tab.title, url: tab.url }),
    closedAt: Date.now()
  })

  if ($activeBrowserTabId.get() === id) {
    const neighbour = next[Math.min(index, next.length - 1)]
    $activeBrowserTabId.set(neighbour?.id ?? null)
  }
}

export function clearBrowserTabs(): void {
  $browserTabs.get().forEach(tab =>
    closeWorkbenchTabKey(browserTabKey(tab.id), {
      key: browserTabKey(tab.id),
      title: tab.title || tab.url || 'Browser',
      detail: 'browser',
      data: JSON.stringify({ id: tab.id, kind: tab.kind, title: tab.title, url: tab.url }),
      closedAt: Date.now()
    })
  )
  $browserTabs.set([])
  $activeBrowserTabId.set(null)
}

/** Re-add a browser tab with its original id (Recently closed restore). */
export function restoreBrowserTab(id: string, url: string, title?: string, kind: BrowserTabKind = 'web'): void {
  if (!id) {return}

  if (!$browserTabs.get().some(tab => tab.id === id)) {
    $browserTabs.set([
      ...$browserTabs.get(),
      {
        createdAt: now(),
        id,
        kind,
        lastActiveAt: now(),
        sessionId: $activeSessionId.get(),
        title: title || url || 'New tab',
        url
      }
    ])
  }

  $activeBrowserTabId.set(id)
  openBrowserTabInWorkbench(id, true)
}

// `openWorkbench('browser')` opens the active page (or a blank new tab) instead
// of an aggregate tab.
registerWorkbenchOpener('browser', () => {
  const active = $activeBrowserTabId.get()

  const current =
    (active && $browserTabs.get().find(tab => tab.id === active)) ?? $browserTabs.get()[0]

  if (current) {
    $activeBrowserTabId.set(current.id)
    openBrowserTabInWorkbench(current.id, true)

    return
  }

  // No page yet: let the browser pane's New tab page create the first tab.
  openWorkbenchTabKey('browser:main')
})

export function updateBrowserTabTitle(id: string, title: string): void {
  setTabs(
    $browserTabs.get().map(tab =>
      tab.id === id ? { ...tab, lastActiveAt: now(), title: title || tab.title } : tab
    )
  )
}

export function updateBrowserTabUrl(id: string, url: string): void {
  setTabs($browserTabs.get().map(tab => (tab.id === id ? { ...tab, lastActiveAt: now(), url } : tab)))
}

export function touchBrowserTab(id: string): void {
  setTabs($browserTabs.get().map(tab => (tab.id === id ? { ...tab, lastActiveAt: now() } : tab)))
}

$browserOpen.listen(open => {
  if (open) {
    $browserUnread.set(0)
  }
})


registerWorkbenchRestorer('browser', entry => {
  try {
    const data = entry.data ? JSON.parse(entry.data) : null

    if (data?.id && data?.url) {
      restoreBrowserTab(String(data.id), String(data.url), data.title ? String(data.title) : undefined, data.kind === 'file' ? 'file' : 'web')
    }
  } catch {
    // Ignore malformed legacy entries.
  }
})
