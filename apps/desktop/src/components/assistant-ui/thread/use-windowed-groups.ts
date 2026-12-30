import { type RefObject, useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { computeGroupWindow } from '@/lib/group-window'

export interface WindowedGroups<T> {
  groups: T[]
  /** Attach to each group element (stable per id across renders). */
  groupRef: (id: string) => (node: HTMLElement | null) => void
  /** Spacer between the viewport window and the pinned tail. */
  middleSpacer: number
  /** Always-mounted streaming tail, rendered after `middleSpacer`. */
  pinnedGroups: T[]
  topSpacer: number
}

interface UseWindowedGroupsOptions {
  enabled?: boolean
  /** Always keep this many groups at the end mounted (streaming tail). */
  pinFromEnd?: number
  /** Clear measured heights when this changes (session switch). */
  resetKey?: string | null
}

const DEFAULT_HEIGHT = 120

/**
 * Window the mounted thread groups around the viewport.
 *
 * Collapsed groups are replaced by spacers whose height is the sum of their
 * measured heights, so the content height (and the user's scroll position) is
 * unchanged: nothing here writes scrollTop, keeping use-stick-to-bottom the
 * single scroll owner. Heights are measured by one shared ResizeObserver
 * (border-box sizes come in the callback, so no forced layout per render).
 *
 * The first window is only computed after the user scrolls: at mount the
 * observer has not delivered sizes yet, and collapsing with estimates would
 * shift the content under the user.
 */
export function useWindowedGroups<T extends { id: string }>(
  groups: readonly T[],
  scrollRef: RefObject<HTMLElement | null>,
  { enabled = true, pinFromEnd = 1, resetKey = null }: UseWindowedGroupsOptions = {}
): WindowedGroups<T> {
  const heightsRef = useRef(new Map<string, number>())
  const nodesRef = useRef(new Map<string, HTMLElement>())
  const observerRef = useRef<ResizeObserver | null>(null)
  const frameRef = useRef<number | null>(null)
  const groupRefsRef = useRef(new Map<string, (node: HTMLElement | null) => void>())
  const groupsRef = useRef<readonly T[]>(groups)
  const scheduleRef = useRef<() => void>(() => {})
  const [range, setRange] = useState<{ end: number; start: number } | null>(null)

  const ensureObserver = useCallback(() => {
    if (observerRef.current || typeof ResizeObserver === 'undefined') {
      return observerRef.current
    }

    observerRef.current = new ResizeObserver(entries => {
      let changed = false

      for (const entry of entries) {
        const id = (entry.target as HTMLElement).dataset.groupId

        if (!id) {
          continue
        }

        const height =
          entry.borderBoxSize?.[0]?.blockSize ?? (entry.target as HTMLElement).getBoundingClientRect().height

        if (heightsRef.current.get(id) !== height) {
          heightsRef.current.set(id, height)
          changed = true
        }
      }

      // Height changes (streaming growth, image load) must refresh spacers,
      // but never synchronously inside the ResizeObserver callback: rAF
      // coalesces bursts into one recompute per frame.
      if (changed) {
        scheduleRef.current()
      }
    })

    return observerRef.current
  }, [])

  useEffect(
    () => () => {
      observerRef.current?.disconnect()
      observerRef.current = null
    },
    []
  )

  const observeGroup = useCallback(
    (id: string, node: HTMLElement | null) => {
      const observer = ensureObserver()
      const previous = nodesRef.current.get(id)

      if (previous === node) {
        return
      }

      if (previous) {
        observer?.unobserve(previous)
        nodesRef.current.delete(id)
      }

      if (node) {
        nodesRef.current.set(id, node)
        observer?.observe(node)
      }
    },
    [ensureObserver]
  )

  const groupRef = useCallback(
    (id: string) => {
      const cached = groupRefsRef.current.get(id)

      if (cached) {
        return cached
      }

      const callback = (node: HTMLElement | null) => observeGroup(id, node)

      groupRefsRef.current.set(id, callback)

      return callback
    },
    [observeGroup]
  )

  const recompute = useCallback(() => {
    frameRef.current = null

    const el = scrollRef.current

    if (!el || !enabled) {
      return
    }

    const current = groupsRef.current
    const known = [...heightsRef.current.values()]

    const fallback = known.length
      ? known.reduce((total, value) => total + value, 0) / known.length
      : DEFAULT_HEIGHT

    const heights = current.map(group => heightsRef.current.get(group.id) ?? fallback)

    const next = computeGroupWindow({
      heights,
      scrollTop: el.scrollTop,
      viewportHeight: el.clientHeight
    })

    const clamped = {
      end: Math.min(next.end, current.length),
      start: Math.min(next.start, current.length)
    }

    setRange(previous =>
      previous && previous.start === clamped.start && previous.end === clamped.end
        ? previous
        : clamped
    )
  }, [enabled, scrollRef])

  const schedule = useCallback(() => {
    if (frameRef.current !== null) {
      return
    }

    frameRef.current = requestAnimationFrame(recompute)
  }, [recompute])

  scheduleRef.current = schedule

  useEffect(() => {
    groupsRef.current = groups

    // Only re-window once a first window exists: at mount nothing is measured
    // yet, and collapsing on estimates would jump the content.
    if (range !== null) {
      schedule()
    }
  }, [groups, range, schedule])

  useEffect(() => {
    if (!enabled) {
      setRange(null)

      return
    }

    if (resetKey === null) {
      return
    }

    setRange(null)
    heightsRef.current.clear()
  }, [enabled, resetKey])

  useEffect(() => {
    const el = scrollRef.current

    if (!el || !enabled) {
      return
    }

    el.addEventListener('scroll', schedule, { passive: true })

    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule)

    observer?.observe(el)

    return () => {
      el.removeEventListener('scroll', schedule)
      observer?.disconnect()

      if (frameRef.current !== null) {
        cancelAnimationFrame(frameRef.current)
        frameRef.current = null
      }
    }
  }, [enabled, schedule, scrollRef])

  return useMemo(() => {
    if (!enabled || range === null) {
      return {
        groups: [...groups],
        groupRef,
        middleSpacer: 0,
        pinnedGroups: [] as T[],
        topSpacer: 0
      }
    }

    const known = [...heightsRef.current.values()]

    const fallback = known.length
      ? known.reduce((total, value) => total + value, 0) / known.length
      : DEFAULT_HEIGHT

    // `range` is computed in a rAF against a possibly longer `groups` list;
    // clamp it to the current render's length so a shrinking transcript
    // (session switch, dedupe, trimmed stream) never dereferences undefined.
    const size = groups.length
    const start = Math.min(Math.max(range.start, 0), size)
    const end = Math.min(Math.max(range.end, start), size)

    const heightOf = (index: number) => {
      const group = groups[index]

      return group ? heightsRef.current.get(group.id) ?? fallback : fallback
    }

    let topSpacer = 0

    for (let i = 0; i < start; i += 1) {
      topSpacer += heightOf(i)
    }

    // The streaming tail stays mounted even when scrolled away, but as its own
    // segment: extending the viewport window to the end would keep everything
    // in between mounted.
    const pinnedStart = pinFromEnd > 0 ? Math.max(end, size - pinFromEnd) : size
    let middleSpacer = 0

    for (let i = end; i < pinnedStart; i += 1) {
      middleSpacer += heightOf(i)
    }

    return {
      groups: groups.slice(start, end),
      groupRef,
      middleSpacer,
      pinnedGroups: pinnedStart < size ? groups.slice(pinnedStart) : [],
      topSpacer
    }
  }, [enabled, groupRef, groups, pinFromEnd, range])
}
