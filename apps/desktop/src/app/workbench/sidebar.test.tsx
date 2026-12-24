import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { $workbenchSidebars, setWorkbenchSidebar } from '@/store/workbench'

import { WorkbenchSidebar } from './sidebar'

function renderSidebar(overrides: Partial<React.ComponentProps<typeof WorkbenchSidebar>> = {}) {
  const filter = { ariaLabel: 'Filter', onChange: vi.fn(), placeholder: 'Filter', value: '' }

  const mode = {
    listLabel: 'View as list',
    onChange: vi.fn(),
    treeLabel: 'View as tree',
    value: 'tree' as const
  }

  const utils = render(
    <WorkbenchSidebar
      collapseLabel="Hide sidebar"
      expandLabel="Show sidebar"
      filter={filter}
      id="test"
      main={<div>MAIN REGION</div>}
      mode={mode}
      stats={<span>3 files</span>}
      switchSideLabel="Switch side"
      title="Changes"
      {...overrides}
    >
      <div>SIDEBAR BODY</div>
    </WorkbenchSidebar>
  )

  return { ...utils, filter, mode }
}

describe('WorkbenchSidebar', () => {
  beforeEach(() => {
    $workbenchSidebars.set({})
  })

  afterEach(() => {
    cleanup()
    $workbenchSidebars.set({})
  })

  it('renders the title, stats, filter and main region', () => {
    renderSidebar()

    expect(screen.getByText('Changes')).toBeTruthy()
    expect(screen.getByText('3 files')).toBeTruthy()
    expect(screen.getByLabelText('Filter')).toBeTruthy()
    expect(screen.getByText('MAIN REGION')).toBeTruthy()
    expect(screen.getByText('SIDEBAR BODY')).toBeTruthy()
  })

  it('forwards filter edits and tree/list toggles', () => {
    const { filter, mode } = renderSidebar()

    fireEvent.change(screen.getByLabelText('Filter'), { target: { value: 'src' } })
    expect(filter.onChange).toHaveBeenCalledWith('src')

    fireEvent.click(screen.getByRole('button', { name: 'View as list' }))
    expect(mode.onChange).toHaveBeenCalledWith('list')
  })

  it('persists collapse and side per sidebar id', () => {
    renderSidebar()

    fireEvent.click(screen.getByRole('button', { name: 'Hide sidebar' }))
    expect($workbenchSidebars.get().test).toMatchObject({ collapsed: true })
    expect(screen.queryByText('SIDEBAR BODY')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Show sidebar' }))
    expect(screen.getByText('SIDEBAR BODY')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Switch side' }))
    expect($workbenchSidebars.get().test).toMatchObject({ side: 'right' })

    act(() => setWorkbenchSidebar('test', { width: 300 }))
    expect($workbenchSidebars.get().test.width).toBe(300)
  })

  it('clamps a persisted width and ignores unknown ids', () => {
    act(() => {
      setWorkbenchSidebar('test', { width: 9999 })
      setWorkbenchSidebar('', { width: 300 })
    })

    expect($workbenchSidebars.get().test.width).toBe(420)
    expect($workbenchSidebars.get()['']).toBeUndefined()
  })

  it('uses an overlay with its own toggle when the container is narrow', async () => {
    const original = globalThis.ResizeObserver

    class NarrowObserver {
      constructor(private readonly callback: ResizeObserverCallback) {}

      disconnect() {}

      observe(target: Element) {
        this.callback(
          [{ contentRect: { width: 420 }, target } as ResizeObserverEntry],
          this as unknown as ResizeObserver
        )
      }

      unobserve() {}
    }

    ;(globalThis as { ResizeObserver?: unknown }).ResizeObserver = NarrowObserver

    try {
      renderSidebar()

      const toggle = await screen.findByRole('button', { name: 'Show sidebar' })

      // Narrow does NOT auto-open the overlay: a resize (dragging the sash)
      // must not pop the tree over the preview. The toggle is the way in.
      expect(screen.getByText('MAIN REGION')).toBeTruthy()
      expect(screen.queryByText('SIDEBAR BODY')).toBeNull()

      fireEvent.click(toggle)
      expect(screen.getByText('SIDEBAR BODY')).toBeTruthy()

      fireEvent.click(screen.getByRole('button', { name: 'Hide sidebar' }))
      expect(screen.queryByText('SIDEBAR BODY')).toBeNull()
    } finally {
      ;(globalThis as { ResizeObserver?: unknown }).ResizeObserver = original
    }
  })
})
