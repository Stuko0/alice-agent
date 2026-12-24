import { beforeEach, describe, expect, it } from 'vitest'

import { setSidebarOpen } from '@/store/layout'
import { $paneStates } from '@/store/panes'
import { $workbenchOpen, closeWorkbench, openWorkbench } from '@/store/workbench'

import {
  $pinnedDrawers,
  closeOtherStudyDrawers,
  migrateStudyLayoutOnce,
  reconcileStudyDrawersOnce,
  toggleDrawerPin
} from './study-layout'

// The Study shell replaces the old multi-pane IDE layout with two mutually
// exclusive drawers: the sessions catalogue and the workbench (Review /
// Terminal / Files / Browser as tabs of one panel).

const MIGRATION_KEY = 'alice-desktop-study-layout-v1'

function reset(): void {
  $pinnedDrawers.set([])
  $paneStates.set({})
  closeWorkbench()
  setSidebarOpen(false)
}

describe('study layout migration', () => {
  beforeEach(() => {
    window.localStorage.clear()
    reset()
  })

  it('closes the persisted IDE-era drawers once and records the migration', () => {
    setSidebarOpen(true)
    openWorkbench('terminal')

    migrateStudyLayoutOnce()

    expect(window.localStorage.getItem(MIGRATION_KEY)).toBe('1')
    expect($paneStates.get()['chat-sidebar']?.open).toBe(false)
    expect($paneStates.get()['workbench']?.open).toBe(false)
    expect($workbenchOpen.get()).toBe(false)
  })

  it('does not touch drawers after the migration has run', () => {
    window.localStorage.setItem(MIGRATION_KEY, '1')

    setSidebarOpen(true)
    openWorkbench('terminal')

    migrateStudyLayoutOnce()

    expect($paneStates.get()['chat-sidebar']?.open).toBe(true)
    expect($workbenchOpen.get()).toBe(true)
  })
})

describe('drawer exclusivity', () => {
  beforeEach(() => {
    reset()
  })

  it('closes the other drawer when the workbench opens', () => {
    setSidebarOpen(true)

    closeOtherStudyDrawers('workbench')

    expect($paneStates.get()['chat-sidebar']?.open).toBe(false)
  })

  it('closes the workbench when the catalogue opens', () => {
    openWorkbench('review')

    closeOtherStudyDrawers('sessions')

    expect($workbenchOpen.get()).toBe(false)
  })

  it('never closes the workbench when switching its own tabs', () => {
    openWorkbench('review')

    closeOtherStudyDrawers('workbench')

    expect($workbenchOpen.get()).toBe(true)
  })

  it('keeps pinned drawers docked when another one opens', () => {
    openWorkbench('review')
    toggleDrawerPin('sessions') // docking also opens the drawer

    closeOtherStudyDrawers('workbench')

    // The pinned catalogue survives and the kept workbench stays open.
    expect($paneStates.get()['chat-sidebar']?.open).toBe(true)
    expect($workbenchOpen.get()).toBe(true)
  })

  it('boot closes every drawer, pinned or not', () => {
    setSidebarOpen(true)
    openWorkbench('terminal')
    toggleDrawerPin('sessions')

    reconcileStudyDrawersOnce()

    expect($paneStates.get()['chat-sidebar']?.open).toBe(false)
    expect($workbenchOpen.get()).toBe(false)
  })

  it('keeps the pin after boot without forcing the drawer open', () => {
    reset()
    toggleDrawerPin('workbench')
    closeWorkbench()

    reconcileStudyDrawersOnce()

    expect($pinnedDrawers.get()).toEqual(['workbench'])
    expect($workbenchOpen.get()).toBe(false)
  })

  it('pinning opens the drawer and unpinning keeps it open', () => {
    setSidebarOpen(false)
    toggleDrawerPin('sessions')
    expect($paneStates.get()['chat-sidebar']?.open).toBe(true)
    expect($pinnedDrawers.get()).toEqual(['sessions'])

    toggleDrawerPin('sessions')
    expect($pinnedDrawers.get()).toEqual([])
    expect($paneStates.get()['chat-sidebar']?.open).toBe(true)
  })

  it('ignores pinned ids from the four-pane era', () => {
    openWorkbench('review')
    $pinnedDrawers.set(['review', 'files'] as never)

    // No drawer named 'review' any more, so nothing is considered pinned and
    // the workbench closes behind the catalogue instead of docking forever.
    closeOtherStudyDrawers('sessions')

    expect($workbenchOpen.get()).toBe(false)
  })
})
