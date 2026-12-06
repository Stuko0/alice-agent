import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { $paneStates } from '@/store/panes'
import { $activeSessionId, $currentCwd } from '@/store/session'
import {
  $workbenchActiveKey,
  $workbenchNarrow,
  $workbenchSessions,
  closeWorkbench,
  openWorkbench,
  openWorkbenchTabKey
} from '@/store/workbench'

import { WorkbenchNarrowSwitcher } from './narrow-switcher'

// Radix calls these on open; jsdom doesn't implement them.
beforeAll(() => {
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.hasPointerCapture = vi.fn(() => false)
  Element.prototype.releasePointerCapture = vi.fn()
})

function emptyNarrow() {
  return {
    view: 'tab' as const,
    views: {
      tab: { activeKey: null, query: '' },
      menu: { activeKey: null, query: '' },
      drawer: { activeKey: null, query: '' }
    }
  }
}

describe('WorkbenchNarrowSwitcher', () => {
  beforeEach(() => {
    $paneStates.set({})
    $activeSessionId.set('narrow-test')
    $currentCwd.set('/tmp/workbench-narrow')
    $workbenchSessions.set({})
    $workbenchNarrow.set(emptyNarrow())
    closeWorkbench()
  })

  afterEach(() => {
    cleanup()
    closeWorkbench()
    $workbenchNarrow.set(emptyNarrow())
  })

  it('renders the three narrow views and switches between them', () => {
    render(<WorkbenchNarrowSwitcher />)

    const tabsView = screen.getByRole('button', { name: 'Tabs' })
    const menuView = screen.getByRole('button', { name: 'Menu' })
    const drawerView = screen.getByRole('button', { name: 'Drawer' })

    expect(tabsView.getAttribute('aria-pressed')).toBe('true')

    fireEvent.click(menuView)
    expect($workbenchNarrow.get().view).toBe('menu')
    expect(menuView.getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByTestId('narrow-menu-trigger')).toBeTruthy()

    fireEvent.click(drawerView)
    expect($workbenchNarrow.get().view).toBe('drawer')
    expect(drawerView.getAttribute('aria-pressed')).toBe('true')

    fireEvent.click(tabsView)
    expect($workbenchNarrow.get().view).toBe('tab')
  })

  it('shows the open tabs as a strip in tab view', () => {
    act(() => openWorkbench('review'))

    render(<WorkbenchNarrowSwitcher />)

    expect(screen.getByRole('tab', { name: 'Review' }).getAttribute('aria-selected')).toBe('true')
  })

  it('keeps a per-view query and restores each view', async () => {
    act(() => {
      openWorkbench('review')
      openWorkbenchTabKey('files:main')
    })
    $workbenchNarrow.set({ ...emptyNarrow(), view: 'menu' })

    render(<WorkbenchNarrowSwitcher />)

    fireEvent.pointerDown(screen.getByTestId('narrow-menu-trigger'), { button: 0 })
    const input = await screen.findByLabelText('Filter tabs')

    fireEvent.change(input, { target: { value: 'rev' } })

    // Switching away and back restores this view's query from the cache.
    fireEvent.click(screen.getByRole('button', { name: 'Tabs', hidden: true }))
    fireEvent.click(screen.getByRole('button', { name: 'Menu', hidden: true }))

    await waitFor(() => expect($workbenchNarrow.get().views.menu.query).toBe('rev'))

    fireEvent.pointerDown(screen.getByTestId('narrow-menu-trigger'), { button: 0 })
    await waitFor(() =>
      expect((screen.getByLabelText('Filter tabs') as HTMLInputElement).value).toBe('rev')
    )
  })

  it('restores the tab cached by each view', async () => {
    act(() => {
      openWorkbench('review')
      openWorkbenchTabKey('files:main')
    })

    render(<WorkbenchNarrowSwitcher />)

    // Tab view remembers Review…
    fireEvent.click(screen.getByRole('tab', { name: 'Review' }))
    expect($workbenchActiveKey.get()).toBe('review:main')

    // …menu view remembers Files.
    fireEvent.click(screen.getByRole('button', { name: 'Menu', hidden: true }))
    fireEvent.pointerDown(screen.getByTestId('narrow-menu-trigger'), { button: 0 })
    fireEvent.click(await screen.findByRole('menuitem', { name: /Files/ }))
    expect($workbenchActiveKey.get()).toBe('files:main')

    // Returning to tab view restores its cached Review.
    fireEvent.click(screen.getByRole('button', { name: 'Tabs', hidden: true }))
    expect($workbenchNarrow.get().view).toBe('tab')
    expect($workbenchActiveKey.get()).toBe('review:main')
  })
})
