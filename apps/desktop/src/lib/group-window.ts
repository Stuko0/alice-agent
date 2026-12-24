/**
 * Visible window over the thread's message groups.
 *
 * The thread used to mount every group it had ever paged in ("show earlier"
 * only grew the mounted set). This computes a window around the viewport
 * instead: groups above/below collapse into spacer elements whose height is
 * the sum of their measured heights, so the scroll height (and therefore the
 * user's position) is preserved without ever writing scrollTop. That keeps
 * use-stick-to-bottom the single scroll owner.
 */

export interface GroupWindow {
  /** Exclusive end index. */
  end: number
  /** Inclusive start index. */
  start: number
  /** Height reserved for groups after `end`. */
  bottomSpacer: number
  /** Height reserved for groups before `start`. */
  topSpacer: number
}

export interface ComputeGroupWindowInput {
  /** Measured (or estimated) height per group, in order. */
  heights: readonly number[]
  /** Extra px mounted above and below the viewport. */
  overscanPx?: number
  scrollTop: number
  viewportHeight: number
}

const DEFAULT_OVERSCAN_PX = 800

export function computeGroupWindow({
  heights,
  overscanPx = DEFAULT_OVERSCAN_PX,
  scrollTop,
  viewportHeight
}: ComputeGroupWindowInput): GroupWindow {
  const count = heights.length

  if (count === 0) {
    return { bottomSpacer: 0, end: 0, start: 0, topSpacer: 0 }
  }

  const minTop = Math.max(0, scrollTop - overscanPx)
  const maxBottom = scrollTop + Math.max(viewportHeight, 0) + overscanPx

  let start = 0
  let offset = 0

  // Skip groups entirely above the window (a group ending exactly at the
  // margin is fully above it).
  while (start < count && offset + heights[start] <= minTop) {
    offset += heights[start]
    start += 1
  }

  let end = start
  let bottom = offset

  // Extend until the window covers the viewport (at least one group).
  while (end < count && (end === start || bottom <= maxBottom)) {
    bottom += heights[end]
    end += 1
  }

  if (start >= end) {
    start = Math.max(0, end - 1)
  }

  let topSpacer = 0

  for (let i = 0; i < start; i += 1) {
    topSpacer += heights[i]
  }

  let bottomSpacer = 0

  for (let i = end; i < count; i += 1) {
    bottomSpacer += heights[i]
  }

  return { bottomSpacer, end, start, topSpacer }
}
