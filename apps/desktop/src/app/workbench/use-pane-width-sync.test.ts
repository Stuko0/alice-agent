import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { $paneStates, setPaneWidthOverride } from '@/store/panes'
import {
  $workbenchSessions,
  $workbenchWidths,
  setWorkbenchWidth,
  WORKBENCH_PANE_ID
} from '@/store/workbench'

import { usePaneWidthSync } from './use-pane-width-sync'

// Regression for React #185 ("Maximum update depth exceeded"): applying a
// panel's remembered width and persisting a user resize used to ping-pong in
// two effects, swapping the values every commit until React gave up.

const paneWidth = () => $paneStates.get()[WORKBENCH_PANE_ID]?.widthOverride

function renderSync(initial: { kind: string | null; width?: number }) {
  return renderHook(
    ({ kind, width }) => usePaneWidthSync(kind, width, $workbenchWidths.get()),
    { initialProps: { kind: initial.kind, width: initial.width } }
  )
}

describe('usePaneWidthSync', () => {
  beforeEach(() => {
    $paneStates.set({})
    $workbenchSessions.set({})
    setWorkbenchWidth('files', 300)
    setWorkbenchWidth('review', 400)
  })

  it('applies the remembered width without writing it back in a loop', () => {
    // Before the fix, mounting this sequence threw #185 after ~50 nested
    // updates.
    renderSync({ kind: 'review' })

    expect(paneWidth()).toBe(400)
    expect($workbenchWidths.get().review).toBe(400)
  })

  it('converges when the pane was dragged before the tab switch (#185 repro)', () => {
    // Exact trigger: a pre-existing drag width that differs from the panel's
    // remembered width. The old pair of effects swapped 350 and 400 forever
    // and React threw "Maximum update depth exceeded".
    setPaneWidthOverride(WORKBENCH_PANE_ID, 350)

    renderSync({ kind: 'review' })

    expect(paneWidth()).toBe(400)
    expect($workbenchWidths.get().review).toBe(400)
  })

  it('switching panels adopts each remembered width and keeps both intact', () => {
    const { rerender } = renderSync({ kind: 'review' })

    act(() => rerender({ kind: 'files', width: paneWidth() }))

    expect(paneWidth()).toBe(300)
    expect($workbenchWidths.get()).toEqual({ files: 300, review: 400 })
  })

  it('remembers a user resize for the active panel', () => {
    const { rerender } = renderSync({ kind: 'review' })

    act(() => setPaneWidthOverride(WORKBENCH_PANE_ID, 520))
    act(() => rerender({ kind: 'review', width: 520 }))

    expect($workbenchWidths.get().review).toBe(520)
    expect(paneWidth()).toBe(520)
  })

  it('does not clobber a remembered width with the previous pane width on switch', () => {
    const { rerender } = renderSync({ kind: 'review' })

    // The switch commit still carries the OLD pane width (400) in its closure,
    // while the first effect has already applied files' 300. The live-store
    // read is what keeps this from writing 400 into files.
    act(() => rerender({ kind: 'files', width: 400 }))

    expect(paneWidth()).toBe(300)
    expect($workbenchWidths.get().files).toBe(300)
  })
})
