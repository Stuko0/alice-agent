import { describe, expect, it } from 'vitest'

import { computeGroupWindow } from './group-window'

const heights = (count: number, each = 100) => Array.from({ length: count }, () => each)

describe('computeGroupWindow', () => {
  it('handles an empty list', () => {
    expect(computeGroupWindow({ heights: [], scrollTop: 0, viewportHeight: 800 })).toEqual({
      bottomSpacer: 0,
      end: 0,
      start: 0,
      topSpacer: 0
    })
  })

  it('mounts only the viewport plus overscan in a long thread', () => {
    const win = computeGroupWindow({
      heights: heights(1000),
      overscanPx: 200,
      
      scrollTop: 50_000,
      viewportHeight: 800
    })

    // 800 viewport + 2*200 overscan = 1200px ≈ 12 groups around scrollTop.
    expect(win.start).toBe(498)
    expect(win.end).toBe(511)
    expect(win.topSpacer).toBe(498 * 100)
    expect(win.bottomSpacer).toBe((1000 - 511) * 100)
  })

  it('accounts for uneven group heights', () => {
    const mixed = [50, 400, 50, 400, 50, 400]

    const win = computeGroupWindow({
      heights: mixed,
      overscanPx: 0,
      
      scrollTop: 500,
      viewportHeight: 200
    })

    // Groups 0-2 cover 0..500; the viewport starts inside group 3.
    expect(win.start).toBe(3)
    expect(win.topSpacer).toBe(500)
  })

  it('never returns an empty window for a non-empty list', () => {
    const win = computeGroupWindow({
      heights: [10],
      overscanPx: 0,
      
      scrollTop: 10_000,
      viewportHeight: 800
    })

    expect(win.start).toBeLessThan(win.end)
  })
})
