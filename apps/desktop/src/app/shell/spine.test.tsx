import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { $browserUnread } from '@/store/browser-tabs'
import { setSidebarOpen } from '@/store/layout'

import { Spine } from './spine'

const HINT_KEY = 'alice.desktop.spine-hint.v1'

function renderSpine() {
  return render(
    <MemoryRouter>
      <Spine
        onCatalog={vi.fn()}
        onNewSession={vi.fn()}
        onProfiles={vi.fn()}
        onSettings={vi.fn()}
        onWorkbench={vi.fn()}
      />
    </MemoryRouter>
  )
}

describe('spine', () => {
  beforeEach(() => {
    window.localStorage.clear()
    $browserUnread.set(0)
  })

  afterEach(() => {
    cleanup()
    window.localStorage.clear()
  })

  it('names the suits once and remembers that it did', () => {
    vi.useFakeTimers()
    renderSpine()

    const label = screen.getByText('Sessions')

    expect(label.className).toContain('opacity-100')

    act(() => {
      vi.advanceTimersByTime(12_000)
    })

    expect(screen.getByText('Sessions').className).toContain('opacity-0')
    expect(window.localStorage.getItem(HINT_KEY)).toBe('1')
    vi.useRealTimers()
  })

  it('hides the coach mark as soon as a drawer opens', () => {
    renderSpine()

    expect(screen.getByText('Sessions').className).toContain('opacity-100')

    act(() => {
      setSidebarOpen(true)
    })

    expect(screen.getByText('Sessions').className).toContain('opacity-0')
  })

  it('does not show the coach mark again', () => {
    window.localStorage.setItem(HINT_KEY, '1')
    renderSpine()

    expect(screen.getByText('Sessions').className).toContain('opacity-0')
  })

  it('badges the workbench suit for background pages', () => {
    $browserUnread.set(3)
    renderSpine()

    expect(screen.getByLabelText('3 new page in the Browser tab')).toBeTruthy()
  })

  it('navigates with two suits only: sessions and workbench', () => {
    renderSpine()

    // The four rail panes are tabs inside the workbench now, so the rail must
    // not offer a button per tab any more.
    expect(screen.getByRole('button', { name: 'Sessions' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Workbench' })).toBeTruthy()

    for (const gone of ['Review', 'Files', 'Terminal', 'Browser']) {
      expect(screen.queryByRole('button', { name: gone })).toBeNull()
    }
  })

  it('toggles the workbench from its suit', () => {
    const onWorkbench = vi.fn()

    render(
      <MemoryRouter>
        <Spine
          onCatalog={vi.fn()}
          onNewSession={vi.fn()}
          onProfiles={vi.fn()}
          onSettings={vi.fn()}
          onWorkbench={onWorkbench}
        />
      </MemoryRouter>
    )

    fireEvent.click(screen.getByRole('button', { name: 'Workbench' }))

    expect(onWorkbench).toHaveBeenCalledTimes(1)
  })

  it('exposes the application menu on the gear', () => {
    renderSpine()

    const gear = screen.getByRole('button', { name: 'Application menu' })

    act(() => {
      fireEvent.pointerDown(gear, { button: 0, ctrlKey: false })
    })

    expect(screen.getByText('Settings')).toBeTruthy()
    expect(screen.getByText('Keyboard shortcuts')).toBeTruthy()
  })
})
