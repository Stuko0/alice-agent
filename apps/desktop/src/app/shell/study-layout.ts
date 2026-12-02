import { persistentAtom } from '@/lib/persisted'
import { persistedKey } from '@/lib/persisted-keys'
import { setSidebarOpen } from '@/store/layout'
import { setPaneOpen } from '@/store/panes'
import { closeWorkbench, openWorkbench, WORKBENCH_PANE_ID } from '@/store/workbench'

/**
 * The Study shell replaces the old IDE layout where the sessions sidebar, file
 * browser, review pane and terminal could all be docked at once. One-time
 * migration: close every persisted drawer so the chat is the landing surface,
 * then leave the user's choices alone from then on.
 */
export function migrateStudyLayoutOnce(): void {
  if (typeof window === 'undefined') {
    return
  }

  const key = 'alice-desktop-study-layout-v1'

  try {
    if (window.localStorage.getItem(key)) {
      return
    }

    window.localStorage.setItem(key, '1')
    setPaneOpen('chat-sidebar', false)
    setPaneOpen(WORKBENCH_PANE_ID, false)
    setSidebarOpen(false)
    closeWorkbench()
  } catch {
    // localStorage unavailable — the defaults are already closed enough.
  }
}

/**
 * There are exactly two drawers now: the sessions catalogue and the workbench
 * (Review / Terminal / Files / Browser as tabs of one panel). Pinning a drawer
 * docks it beside the chat instead of floating over it, and exempts it from the
 * one-at-a-time rule.
 */
export type StudyDrawer = 'sessions' | 'workbench'

const isStudyDrawer = (value: unknown): value is StudyDrawer =>
  value === 'sessions' || value === 'workbench'

// Persisted values from the four-pane era ('review', 'files', …) no longer name
// a drawer; they are dropped instead of pinning the wrong surface.
export const $pinnedDrawers = persistentAtom<StudyDrawer[]>(persistedKey('pinnedDrawers'), [])

function pinnedDrawers(): StudyDrawer[] {
  return $pinnedDrawers.get().filter(isStudyDrawer)
}

export function isDrawerPinned(drawer: StudyDrawer): boolean {
  return pinnedDrawers().includes(drawer)
}

function openDrawer(drawer: StudyDrawer): void {
  if (drawer === 'sessions') {
    setSidebarOpen(true)

    return
  }

  openWorkbench()
}

export function toggleDrawerPin(drawer: StudyDrawer): void {
  const current = pinnedDrawers()
  const pinned = !current.includes(drawer)

  $pinnedDrawers.set(pinned ? [...current, drawer] : current.filter(id => id !== drawer))

  if (pinned) {
    openDrawer(drawer)
  }
}

/** The pane id a drawer maps to, for wiring `<Pane pinned>`. */
export function drawerPaneId(drawer: StudyDrawer): string {
  return drawer === 'sessions' ? 'chat-sidebar' : WORKBENCH_PANE_ID
}

/**
 * Boot lands on the chat, not on a restored drawer. Floating drawers are
 * transient surfaces; only pinned ones — which the user explicitly docked —
 * come back open.
 */
export function reconcileStudyDrawersOnce(): void {
  if (typeof window === 'undefined') {
    return
  }

  if (!isDrawerPinned('sessions')) {
    setSidebarOpen(false)
  }

  if (!isDrawerPinned('workbench')) {
    closeWorkbench()
  }
}

/** A pinned drawer must also be open, or it would dock into a 0px column. */
export function openPinnedDrawersOnce(): void {
  if (isDrawerPinned('sessions')) {
    setSidebarOpen(true)
  }

  if (isDrawerPinned('workbench')) {
    openWorkbench()
  }
}

/**
 * Drawers are mutually exclusive — except the pinned ones, which stay docked.
 * Workbench tabs are one drawer, so switching Review → Browser never closes it.
 */
export function closeOtherStudyDrawers(keep: StudyDrawer): void {
  if (keep !== 'sessions' && !isDrawerPinned('sessions')) {
    setSidebarOpen(false)
  }

  if (keep !== 'workbench' && !isDrawerPinned('workbench')) {
    closeWorkbench()
  }
}
