import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useWindowedGroups } from './use-windowed-groups'

// jsdom has no layout and no ResizeObserver: provide a controllable one plus a
// scroll container whose scrollTop/clientHeight we can drive.
class FakeResizeObserver {
  static instances: FakeResizeObserver[] = []
  callback: ResizeObserverCallback
  observed = new Set<Element>()

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback
    FakeResizeObserver.instances.push(this)
  }

  disconnect() {
    this.observed.clear()
  }

  observe(target: Element) {
    this.observed.add(target)
  }

  unobserve(target: Element) {
    this.observed.delete(target)
  }

  fire(entries: Array<{ target: Element; height: number }>) {
    this.callback(
      entries.map(({ target, height }) => ({
        borderBoxSize: [{ blockSize: height, inlineSize: 100 }],
        target
      })) as unknown as ResizeObserverEntry[],
      this as unknown as ResizeObserver
    )
  }
}

const groups = Array.from({ length: 200 }, (_, i) => ({ id: `g${i}` }))

function fakeNode(id: string): HTMLElement {
  return { dataset: { groupId: id } } as unknown as HTMLElement
}

function makeScroller() {
  const el = document.createElement('div')

  Object.defineProperty(el, 'clientHeight', { configurable: true, value: 800 })
  el.scrollTop = 0
  document.body.appendChild(el)

  return el
}

describe('useWindowedGroups', () => {
  let rafCallbacks: FrameRequestCallback[]

  beforeEach(() => {
    rafCallbacks = []
    FakeResizeObserver.instances = []
    vi.stubGlobal('ResizeObserver', FakeResizeObserver)
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => {
      rafCallbacks.push(cb)

      return rafCallbacks.length
    })
    vi.stubGlobal('cancelAnimationFrame', () => undefined)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    document.body.innerHTML = ''
  })

  const flushFrame = () =>
    act(() => {
      const pending = rafCallbacks

      rafCallbacks = []
      pending.forEach(cb => cb(0))
    })

  const measureGroups = (result: { current: ReturnType<typeof useWindowedGroups> }, height = 100) => {
    act(() => {
      for (const group of groups) {
        result.current.groupRef(group.id)(fakeNode(group.id))
      }

      // The heights observer is the one observing group nodes (the other one
      // observes the viewport).
      const observer = FakeResizeObserver.instances.find(instance =>
        [...instance.observed].some(node => (node as HTMLElement).dataset?.groupId)
      )

      observer?.fire(groups.map(group => ({ height, target: fakeNode(group.id) })))
    })
  }

  it('schedules one rAF recompute when observed group heights change', () => {
    const el = makeScroller()
    const scrollRef = { current: el }
    const { result } = renderHook(() => useWindowedGroups(groups, scrollRef, { pinFromEnd: 1 }))

    measureGroups(result)
    el.scrollTop = 10_000
    act(() => {
      el.dispatchEvent(new Event('scroll'))
    })
    flushFrame()
    // Drain the follow-up frame scheduled by the range-updating effect.
    flushFrame()
    const before = rafCallbacks.length

    // Multiple height changes in the same ResizeObserver burst must coalesce
    // into a single rAF callback (no synchronous layout work per entry).
    act(() => {
      const observer = FakeResizeObserver.instances.find(instance =>
        [...instance.observed].some(node => (node as HTMLElement).dataset?.groupId)
      )

      observer?.fire([
        { height: 150, target: fakeNode('g0') },
        { height: 180, target: fakeNode('g1') }
      ])
    })
    expect(rafCallbacks.length - before).toBe(1)
    expect(result.current.topSpacer).toBeGreaterThan(0)
  })

  it('does not dereference undefined when groups shrink under an old range', () => {
    const el = makeScroller()
    const scrollRef = { current: el }

    const { result, rerender } = renderHook(
      ({ items }) => useWindowedGroups(items, scrollRef, { pinFromEnd: 1 }),
      { initialProps: { items: groups as Array<{ id: string }> } }
    )

    measureGroups(result)
    el.scrollTop = 10_000
    act(() => {
      el.dispatchEvent(new Event('scroll'))
    })
    flushFrame()
    // The rAF above produced a range deep into the 200-group list; shrink the
    // list before the next render (session switch / dedupe / trimmed stream).
    expect(() => rerender({ items: groups.slice(0, 2) })).not.toThrow()
    expect(result.current.groups.length + result.current.pinnedGroups.length).toBeLessThanOrEqual(2)
  })

  it('mounts everything until the first scroll, then windows around the viewport', () => {
    const el = makeScroller()
    const scrollRef = { current: el }
    const { result } = renderHook(() => useWindowedGroups(groups, scrollRef, { pinFromEnd: 1 }))

    // No window yet: all groups mounted.
    expect(result.current.groups).toHaveLength(200)
    expect(result.current.pinnedGroups).toHaveLength(0)

    measureGroups(result)

    el.scrollTop = 10_000
    act(() => {
      el.dispatchEvent(new Event('scroll'))
    })
    flushFrame()

    // 800 viewport + 2*800 overscan ≈ 24 groups, plus the pinned tail.
    expect(result.current.groups.length).toBeLessThan(30)
    expect(result.current.groups[0]?.id).toBe('g92')
    expect(result.current.topSpacer).toBe(9_200)
    expect(result.current.pinnedGroups.map(group => group.id)).toEqual(['g199'])
    expect(result.current.middleSpacer).toBeGreaterThan(0)
  })

  it('preserves total content height when collapsing', () => {
    const el = makeScroller()
    const scrollRef = { current: el }
    const { result } = renderHook(() => useWindowedGroups(groups, scrollRef, { pinFromEnd: 0 }))

    measureGroups(result)

    el.scrollTop = 10_000
    act(() => {
      el.dispatchEvent(new Event('scroll'))
    })
    flushFrame()

    const total =
      result.current.topSpacer +
      result.current.groups.length * 100 +
      result.current.middleSpacer +
      result.current.pinnedGroups.length * 100

    expect(total).toBe(200 * 100)
  })
})
