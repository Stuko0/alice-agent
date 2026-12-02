/**
 * The right rail is ONE surface.
 *
 * Review, Terminal, Files and Browser used to be four independent panes, each
 * with its own toggle, and they could all be open at once. They are tabs of the
 * same panel now: one toggle, one width, one scroll context per tab.
 *
 * This store is the single source of truth for "which tab is showing". The old
 * per-pane gates (`$reviewOpen`, `$terminalTakeover`, `$fileBrowserOpen`,
 * `$browserOpen`) are derived from it, so every consumer that only *reads* them
 * (spine suits, statusbar highlights, layout insets) keeps working unchanged.
 */
import { computed } from 'nanostores'

import { Codecs, persistentAtom } from '@/lib/persisted'
import { persistedKey } from '@/lib/persisted-keys'

import { bindPaneGate } from './panes'

export type WorkbenchTab = 'review' | 'terminal' | 'files' | 'browser'

export const WORKBENCH_PANE_ID = 'workbench'

export const WORKBENCH_TABS: readonly WorkbenchTab[] = ['review', 'terminal', 'files', 'browser']

const OPEN_KEY = persistedKey('workbenchOpen')
const TAB_KEY = persistedKey('workbenchTab')

export const $workbenchOpen = persistentAtom(OPEN_KEY, false, Codecs.bool)

export const $workbenchTab = persistentAtom<WorkbenchTab>(TAB_KEY, 'review', {
  decode: raw => (WORKBENCH_TABS.includes(raw as WorkbenchTab) ? (raw as WorkbenchTab) : 'review'),
  encode: value => value
})

// Mirrors the gate into `$paneStates`, so `togglePane('workbench')`, pinned
// docking and the resize handles behave like any other pane.
bindPaneGate(WORKBENCH_PANE_ID, $workbenchOpen)

/** The tab actually on screen, or null when the panel is closed. */
export const $workbenchActiveTab = computed(
  [$workbenchOpen, $workbenchTab],
  (open, tab) => (open ? tab : null)
)

export function openWorkbench(tab?: WorkbenchTab): void {
  if (tab) {
    $workbenchTab.set(tab)
  }

  $workbenchOpen.set(true)
}

export function closeWorkbench(): void {
  $workbenchOpen.set(false)
}

/** Close only if `tab` is the one showing — used by per-tab close buttons. */
export function closeWorkbenchTab(tab: WorkbenchTab): void {
  if ($workbenchOpen.get() && $workbenchTab.get() === tab) {
    $workbenchOpen.set(false)
  }
}

export function selectWorkbenchTab(tab: WorkbenchTab): void {
  $workbenchTab.set(tab)
  $workbenchOpen.set(true)
}

export function toggleWorkbench(tab: WorkbenchTab): void {
  if ($workbenchOpen.get() && $workbenchTab.get() === tab) {
    $workbenchOpen.set(false)

    return
  }

  selectWorkbenchTab(tab)
}

export function isWorkbenchTabOpen(tab: WorkbenchTab): boolean {
  return $workbenchOpen.get() && $workbenchTab.get() === tab
}
