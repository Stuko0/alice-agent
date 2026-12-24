import { beforeEach, describe, expect, it } from 'vitest'

import { $browserTabs, clearBrowserTabs } from '@/store/browser-tabs'
import { $paneStates } from '@/store/panes'
import { $busy, $currentCwd } from '@/store/session'
import {
  $workbenchActiveKey,
  $workbenchOpen,
  $workbenchTabs,
  closeWorkbench,
  openWorkbenchTabKey
} from '@/store/workbench'

import {
  agentOwnedTabs,
  agentWorkbenchClose,
  agentWorkbenchShow,
  markWorkbenchUserInteraction,
  MAX_AGENT_TABS,
  resetWorkbenchGovernor,
  workbenchStateSnapshot
} from './workbench-governor'

describe('workbench governor', () => {
  beforeEach(() => {
    $paneStates.set({})
    $currentCwd.set('/work')
    $busy.set(false)
    clearBrowserTabs()
    closeWorkbench()
    resetWorkbenchGovernor()
  })

  it('shows a file target as an owned tab and activates it on the first request', () => {
    const key = agentWorkbenchShow({ target: '/work/.alice/plans/plan.md' })

    expect(key?.startsWith('file://')).toBe(true)
    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchActiveKey.get()).toBe(key)
    expect(agentOwnedTabs()).toContain(key)
  })

  it('activates at most once per turn', () => {
    $busy.set(true) // new turn resets the budget
    const first = agentWorkbenchShow({ target: '/work/a.md' })
    const second = agentWorkbenchShow({ target: '/work/b.md' })

    expect($workbenchActiveKey.get()).toBe(first)
    expect($workbenchTabs.get()).toContain(second)
  })

  it('does not steal focus while the user just interacted with the panel', () => {
    $busy.set(true)
    markWorkbenchUserInteraction()

    const key = agentWorkbenchShow({ target: '/work/c.md' })

    expect(key).not.toBeNull()
    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchActiveKey.get()).not.toBe(key)
  })

  it('keeps one preview slot plus a bounded number of owned tabs', () => {
    $busy.set(true)

    for (let index = 0; index < MAX_AGENT_TABS + 3; index += 1) {
      agentWorkbenchShow({ target: `/work/file-${index}.md` })
    }

    expect(agentOwnedTabs().length).toBeLessThanOrEqual(MAX_AGENT_TABS)
    // The oldest ones were closed from the panel, not just forgotten.
    expect($workbenchTabs.get()).not.toContain('file://%2Fwork%2Ffile-0.md')
  })

  it('reuses the preview slot instead of accumulating tabs', () => {
    $busy.set(true)
    agentWorkbenchShow({ mode: 'preview', target: '/work/iteration-1.md' })
    agentWorkbenchShow({ mode: 'preview', target: '/work/iteration-2.md' })

    const previews = $workbenchTabs.get().filter(key => key.includes('iteration'))

    expect(previews).toHaveLength(1)
    expect(previews[0]).toContain('iteration-2')
  })

  it('closes only tabs the agent opened', () => {
    $busy.set(true)
    const owned = agentWorkbenchShow({ target: '/work/owned.md' })

    openWorkbenchTabKey('file://%2Fwork%2Fuser.md')
    expect(agentWorkbenchClose('/work/user.md').closed).toBe(false)

    expect(agentWorkbenchClose('/work/owned.md').closed).toBe(true)
    expect(owned).not.toBeNull()
    expect($workbenchTabs.get()).not.toContain(owned)
  })

  it('reports metadata (never content) in the state snapshot', () => {
    $busy.set(true)
    agentWorkbenchShow({ target: '/work/report.md' })

    const snapshot = workbenchStateSnapshot()

    expect(snapshot.open).toBe(true)
    expect(snapshot.pane).toBe('workbench')
    expect(snapshot.tabs.some(tab => tab.kind === 'file' && tab.agent)).toBe(true)
    expect(Object.keys(snapshot.tabs[0]).sort()).toEqual(['agent', 'key', 'kind', 'pinned', 'title'])
  })

  it('resolves a URL target into a browser tab', () => {
    $busy.set(true)
    const key = agentWorkbenchShow({ target: 'https://example.dev/page' })

    expect(key?.startsWith('browser:')).toBe(true)
    expect($browserTabs.get().some(tab => tab.url === 'https://example.dev/page')).toBe(true)
  })
})
