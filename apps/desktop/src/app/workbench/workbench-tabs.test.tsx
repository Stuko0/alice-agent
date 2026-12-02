import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { $browserUnread } from '@/store/browser-tabs'
import { $paneStates } from '@/store/panes'
import { $workbenchOpen, $workbenchTab, closeWorkbench } from '@/store/workbench'

import { WorkbenchTabs } from '.'

describe('WorkbenchTabs', () => {
  beforeEach(() => {
    $paneStates.set({})
    $browserUnread.set(0)
    closeWorkbench()
    $workbenchTab.set('review')
  })

  afterEach(() => {
    cleanup()
    closeWorkbench()
    $browserUnread.set(0)
  })

  it('shows the four tabs and opens the panel on the one clicked', () => {
    render(<WorkbenchTabs />)

    const tabs = screen.getAllByRole('tab')

    expect(tabs.map(tab => tab.textContent?.trim())).toEqual(['♥Review', '♣Terminal', '♦Files', '✦Browser'])

    fireEvent.click(screen.getByRole('tab', { name: /Browser/ }))

    expect($workbenchOpen.get()).toBe(true)
    expect($workbenchTab.get()).toBe('browser')
  })

  it('marks the active tab and switches between open tabs', () => {
    render(<WorkbenchTabs />)

    fireEvent.click(screen.getByRole('tab', { name: /Review/ }))
    expect(screen.getByRole('tab', { name: /Review/ }).getAttribute('aria-selected')).toBe('true')

    fireEvent.click(screen.getByRole('tab', { name: /Terminal/ }))

    expect(screen.getByRole('tab', { name: /Terminal/ }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByRole('tab', { name: /Review/ }).getAttribute('aria-selected')).toBe('false')
  })

  it('shows the unread count that accumulated while another tab was showing', () => {
    $browserUnread.set(3)

    render(<WorkbenchTabs />)

    expect(screen.getByRole('tab', { name: /Browser/ }).textContent).toContain('3')
  })
})
