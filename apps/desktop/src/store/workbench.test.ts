import { beforeEach, describe, expect, it } from 'vitest'

import { $terminalTakeover } from '@/app/right-sidebar/store'

import { $browserOpen } from './browser'
import { $fileBrowserOpen } from './layout'
import { $paneStates } from './panes'
import { $reviewOpen } from './review'
import { $activeSessionId, $currentCwd } from './session'
import {
  $workbenchActiveKey,
  $workbenchActiveTab,
  $workbenchBottomHeight,
  $workbenchBottomOpen,
  $workbenchBottomTabs,
  $workbenchClosed,
  $workbenchNarrow,
  $workbenchOpen,
  $workbenchPreviewKey,
  $workbenchSessions,
  $workbenchSplitActiveKey,
  $workbenchSplitRatio,
  $workbenchSplitTabs,
  $workbenchState,
  $workbenchTab,
  $workbenchTabs,
  closeWorkbench,
  closeWorkbenchTab,
  isWorkbenchTabOpen,
  moveWorkbenchTab,
  openWorkbench,
  openWorkbenchTabKey,
  reopenLastClosedWorkbenchTab,
  selectWorkbenchTab,
  setWorkbenchBottomHeight,
  setWorkbenchBottomOpen,
  setWorkbenchNarrowQuery,
  setWorkbenchNarrowView,
  setWorkbenchNarrowViewActive,
  setWorkbenchSplitRatio,
  setWorkbenchWidth,
  toggleWorkbench,
  toggleWorkbenchPin
} from './workbench'

describe('workbench panel host', () => {
  beforeEach(() => {
    $paneStates.set({})
    $activeSessionId.set('test-session')
    $currentCwd.set('/tmp/workbench')
    $workbenchSessions.set({})
    closeWorkbench()
    $workbenchTab.set('review')
  })

  it('opens on the requested tab', () => {
    openWorkbench('terminal')

    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTab.get()).toBe('terminal')
    expect($workbenchActiveTab.get()).toBe('terminal')
    expect($workbenchActiveKey.get()).toBe('terminal:main')
    expect($workbenchTabs.get()).toEqual(['terminal:main'])
  })

  it('keeps every opened tab and switches between them', () => {
    openWorkbench('review')
    selectWorkbenchTab('files')

    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchActiveTab.get()).toBe('files')
    expect($workbenchTabs.get()).toEqual(['review:main', 'files:main'])
  })

  it('toggling the active tab closes the panel; another tab switches', () => {
    openWorkbench('review')

    toggleWorkbench('browser')
    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTab.get()).toBe('browser')

    toggleWorkbench('browser')
    expect($workbenchOpen.get()).toBe(false)
    expect($workbenchActiveTab.get()).toBe(null)
  })

  it('closes only the requested tab and keeps the panel open while others remain', () => {
    openWorkbench('review')
    openWorkbench('browser')

    closeWorkbenchTab('review')

    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTabs.get()).toEqual(['browser:main'])
    expect($workbenchClosed.get()[0]?.key).toBe('review:main')

    closeWorkbenchTab('browser')
    expect($workbenchOpen.get()).toBe(false)
    expect($workbenchTabs.get()).toEqual([])
  })

  it('remembers the selected tab while closed so reopening lands there', () => {
    openWorkbench('browser')
    closeWorkbench()

    expect(isWorkbenchTabOpen('browser')).toBe(false)
    expect($browserOpen.get()).toBe(false)
    expect($workbenchState.get().active).toBe('browser:main')

    openWorkbench()
    expect($browserOpen.get()).toBe(true)
  })

  it('reopens the most recently closed tab', () => {
    openWorkbench('review')
    closeWorkbenchTab('review')

    expect($workbenchTabs.get()).toEqual([])
    expect($workbenchClosed.get()).toHaveLength(1)

    reopenLastClosedWorkbenchTab()

    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTabs.get()).toEqual(['review:main'])
    expect($workbenchClosed.get()).toHaveLength(0)
  })

  it('keeps tabs per session', () => {
    openWorkbench('review')

    $activeSessionId.set('another-session')
    $workbenchSessions.set($workbenchSessions.get())

    expect($workbenchTabs.get()).toEqual([])

    openWorkbench('browser')
    expect($workbenchTabs.get()).toEqual(['browser:main'])

    $activeSessionId.set('test-session')
    expect($workbenchTabs.get()).toEqual(['review:main'])
  })

  it('pins a tab ahead of the regular strip', () => {
    openWorkbench('review')
    openWorkbench('files')

    toggleWorkbenchPin('files:main')

    expect($workbenchTabs.get()).toEqual(['review:main', 'files:main'])
    expect(useStrip()).toEqual(['files:main', 'review:main'])
  })

  it('stores split ratio and per-panel width', () => {
    setWorkbenchSplitRatio(0.3)
    setWorkbenchWidth('review', 640)

    expect($workbenchSplitRatio.get()).toBe(0.3)
    expect($workbenchState.get().widths.review).toBe(640)
  })

  it('mirrors the gate into the pane store for docking and resizing', () => {
    openWorkbench('review')
    expect($paneStates.get().workbench?.open).toBe(true)

    closeWorkbench()
    expect($paneStates.get().workbench?.open).toBe(false)
  })

  it('derives the legacy per-pane gates from the active tab', () => {
    openWorkbench('review')
    expect([$reviewOpen.get(), $terminalTakeover.get(), $fileBrowserOpen.get(), $browserOpen.get()]).toEqual([
      true,
      false,
      false,
      false
    ])

    selectWorkbenchTab('terminal')
    expect([$reviewOpen.get(), $terminalTakeover.get(), $fileBrowserOpen.get(), $browserOpen.get()]).toEqual([
      false,
      true,
      false,
      false
    ])

    selectWorkbenchTab('files')
    expect([$reviewOpen.get(), $terminalTakeover.get(), $fileBrowserOpen.get(), $browserOpen.get()]).toEqual([
      false,
      false,
      true,
      false
    ])

    selectWorkbenchTab('browser')
    expect([$reviewOpen.get(), $terminalTakeover.get(), $fileBrowserOpen.get(), $browserOpen.get()]).toEqual([
      false,
      false,
      false,
      true
    ])
  })

  it('opens an explicit tab key (used by file/browser instances)', () => {
    openWorkbenchTabKey('file://src%2Fapp.tsx')

    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTabs.get()).toEqual(['file://src%2Fapp.tsx'])
    expect($workbenchActiveTab.get()).toBe('files')
  })

  it('replaces a preview tab instead of accumulating clicked files', () => {
    openWorkbenchTabKey('file://a', { preview: true })
    openWorkbenchTabKey('file://b', { preview: true })

    expect($workbenchTabs.get()).toEqual(['file://b'])
    expect($workbenchPreviewKey.get()).toBe('file://b')

    openWorkbenchTabKey('file://b', { preview: false })
    expect($workbenchPreviewKey.get()).toBeNull()
  })

  it('moves a tab into the split pane and back', () => {
    openWorkbench('review')
    openWorkbench('files')

    moveWorkbenchTab('files:main', 'split')

    expect($workbenchSplitTabs.get()).toEqual(['files:main'])
    expect($workbenchSplitActiveKey.get()).toBe('files:main')
    expect($workbenchTabs.get()).toEqual(['review:main'])

    moveWorkbenchTab('files:main', 'side')

    expect($workbenchSplitTabs.get()).toEqual([])
    expect($workbenchTabs.get()).toContain('files:main')
    expect($workbenchActiveKey.get()).toBe('files:main')
  })

  it('moves a tab into the bottom panel and remembers its height', () => {
    openWorkbench('review')
    moveWorkbenchTab('review:main', 'bottom')
    setWorkbenchBottomHeight(320)

    expect($workbenchBottomTabs.get()).toEqual(['review:main'])
    expect($workbenchBottomOpen.get()).toBe(true)
    expect($workbenchBottomHeight.get()).toBe(320)

    setWorkbenchBottomOpen(false)
    expect($workbenchBottomOpen.get()).toBe(false)
  })
})


describe('workbench narrow view cache', () => {
  beforeEach(() => {
    $paneStates.set({})
    $activeSessionId.set('narrow-session')
    $currentCwd.set('/tmp/workbench-narrow')
    $workbenchSessions.set({})
    $workbenchNarrow.set({
      view: 'tab',
      views: {
        tab: { activeKey: null, query: '' },
        menu: { activeKey: null, query: '' },
        drawer: { activeKey: null, query: '' }
      }
    })
    closeWorkbench()
  })

  it('remembers a tab and query per narrow view', () => {
    openWorkbench('review')
    openWorkbenchTabKey('files:main')

    // Tab view caches Review…
    setWorkbenchNarrowView('tab')
    setWorkbenchNarrowViewActive('review:main')

    // …menu view caches Files and its own filter.
    setWorkbenchNarrowView('menu')
    setWorkbenchNarrowViewActive('files:main')
    setWorkbenchNarrowQuery('menu', 'fil')

    expect($workbenchActiveKey.get()).toBe('files:main')
    expect($workbenchNarrow.get().views.menu).toEqual({ activeKey: 'files:main', query: 'fil' })

    // Returning to tab restores Review without touching the menu cache.
    setWorkbenchNarrowView('tab')
    expect($workbenchNarrow.get().view).toBe('tab')
    expect($workbenchActiveKey.get()).toBe('review:main')
    expect($workbenchNarrow.get().views.menu).toEqual({ activeKey: 'files:main', query: 'fil' })

    setWorkbenchNarrowView('menu')
    expect($workbenchActiveKey.get()).toBe('files:main')
  })

  it('ignores a cached tab that was closed', () => {
    openWorkbench('review')
    openWorkbenchTabKey('files:main')
    setWorkbenchNarrowView('menu')
    setWorkbenchNarrowViewActive('files:main')

    closeWorkbenchTab('files:main')
    setWorkbenchNarrowView('tab')
    setWorkbenchNarrowView('menu')

    expect($workbenchActiveKey.get()).toBe('review:main')
  })
})

function useStrip() {
  const tabs = $workbenchTabs.get()
  const pinned = $workbenchState.get().pinned

  return [...tabs.filter(key => pinned.includes(key)), ...tabs.filter(key => !pinned.includes(key))]
}
