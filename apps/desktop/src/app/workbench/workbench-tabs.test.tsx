import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { $browserUnread } from '@/store/browser-tabs'
import { $paneStates } from '@/store/panes'
import { $activeSessionId, $currentCwd } from '@/store/session'
import {
  $workbenchOpen,
  $workbenchSessions,
  closeWorkbench,
  openWorkbench,
  selectWorkbenchTab
} from '@/store/workbench'

import { WorkbenchTabs } from '.'

describe('WorkbenchTabs', () => {
  beforeEach(() => {
    $paneStates.set({})
    $activeSessionId.set('tabs-test')
    $currentCwd.set('/tmp/workbench-tabs')
    $workbenchSessions.set({})
    $browserUnread.set(0)
    closeWorkbench()
  })

  afterEach(() => {
    cleanup()
    closeWorkbench()
    $browserUnread.set(0)
  })

  it('shows an add control when the strip is empty', () => {
    render(<WorkbenchTabs />)

    expect(screen.getByRole('tablist')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Add tab' })).toBeTruthy()
  })

  it('opens the panel on the requested tab and marks it selected', () => {
    render(<WorkbenchTabs />)

    act(() => openWorkbench('review'))

    const review = screen.getByRole('tab', { name: 'Review' })

    expect($workbenchOpen.get()).toBe(true)
    expect(review.getAttribute('aria-selected')).toBe('true')
  })

  it('switches between open tabs', () => {
    render(<WorkbenchTabs />)

    act(() => {
      openWorkbench('review')
      openWorkbench('files')
    })

    const review = screen.getByRole('tab', { name: 'Review' })
    const files = screen.getByRole('tab', { name: 'Files' })

    expect(files.getAttribute('aria-selected')).toBe('true')
    expect(review.getAttribute('aria-selected')).toBe('false')

    fireEvent.click(review)

    expect(review.getAttribute('aria-selected')).toBe('true')
    expect(files.getAttribute('aria-selected')).toBe('false')
  })

  it('closes a tab without closing the others', () => {
    render(<WorkbenchTabs />)

    act(() => {
      openWorkbench('review')
      openWorkbench('files')
    })

    fireEvent.click(screen.getByRole('button', { name: 'Close tab: Review' }))

    expect(screen.queryByRole('tab', { name: 'Review' })).toBeNull()
    expect(screen.getByRole('tab', { name: 'Files' })).toBeTruthy()
    expect($workbenchOpen.get()).toBe(true)
  })

  it('shows the unread count on the browser tab', () => {
    render(<WorkbenchTabs />)

    act(() => {
      openWorkbench('browser')
      $browserUnread.set(3)
    })

    expect(screen.getByRole('tab', { name: /New tab/ }).textContent).toContain('3')
  })

  it('moves selection with the arrow keys', () => {
    render(<WorkbenchTabs />)

    act(() => {
      openWorkbench('review')
      openWorkbench('files')
      selectWorkbenchTab('review')
    })

    fireEvent.keyDown(screen.getByRole('tablist'), { key: 'ArrowRight' })

    expect(screen.getByRole('tab', { name: 'Files' }).getAttribute('aria-selected')).toBe('true')
  })
})
