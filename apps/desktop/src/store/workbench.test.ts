import { beforeEach, describe, expect, it } from 'vitest'

import { $terminalTakeover } from '@/app/right-sidebar/store'

import { $browserOpen } from './browser'
import { $fileBrowserOpen } from './layout'
import { $paneStates } from './panes'
import { $reviewOpen } from './review'
import {
  $workbenchActiveTab,
  $workbenchOpen,
  $workbenchTab,
  closeWorkbench,
  closeWorkbenchTab,
  isWorkbenchTabOpen,
  openWorkbench,
  selectWorkbenchTab,
  toggleWorkbench
} from './workbench'

describe('workbench panel', () => {
  beforeEach(() => {
    $paneStates.set({})
    closeWorkbench()
    $workbenchTab.set('review')
  })

  it('opens on the requested tab', () => {
    openWorkbench('terminal')

    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTab.get()).toBe('terminal')
    expect($workbenchActiveTab.get()).toBe('terminal')
  })

  it('switches tabs without closing the panel', () => {
    openWorkbench('review')
    selectWorkbenchTab('files')

    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTab.get()).toBe('files')
  })

  it('toggling the active tab closes the panel; any other tab switches', () => {
    openWorkbench('review')

    toggleWorkbench('browser')
    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTab.get()).toBe('browser')

    toggleWorkbench('browser')
    expect($workbenchOpen.get()).toBe(false)
  })

  it('only a tab switch closes that tab, never another one', () => {
    openWorkbench('browser')

    closeWorkbenchTab('review')
    expect($workbenchOpen.get()).toBe(true)

    closeWorkbenchTab('browser')
    expect($workbenchOpen.get()).toBe(false)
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

  it('reports every legacy gate closed while the panel is shut', () => {
    openWorkbench('browser')
    closeWorkbench()

    expect(isWorkbenchTabOpen('browser')).toBe(false)
    expect($browserOpen.get()).toBe(false)
    // The selected tab is remembered, so reopening lands where you left off.
    expect($workbenchTab.get()).toBe('browser')
  })
})
