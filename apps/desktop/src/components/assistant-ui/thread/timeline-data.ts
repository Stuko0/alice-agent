// Pure timeline helpers — no React/DOM; tested in thread-timeline-data.test.ts.

export interface TimelineSourceMessage {
  id: string
  role: string
  text: string
}

export interface TimelineEntry {
  id: string
  preview: string
}

// Injected as user messages for alternation; not human prompts (thread.tsx).
const PROCESS_NOTIFICATION_RE = /^\[IMPORTANT: Background process [\s\S]*\]$/

const PREVIEW_MAX = 120

export function timelinePreview(text: string, max: number = PREVIEW_MAX): string {
  const collapsed = text.replace(/\s+/g, ' ').trim()

  if (collapsed.length <= max) {
    return collapsed
  }

  return `${collapsed.slice(0, max - 1).trimEnd()}…`
}

export function deriveTimelineEntries(messages: readonly TimelineSourceMessage[]): TimelineEntry[] {
  const entries: TimelineEntry[] = []

  for (const message of messages) {
    if (message.role !== 'user') {
      continue
    }

    const text = message.text.trim()

    if (!text || PROCESS_NOTIFICATION_RE.test(text)) {
      continue
    }

    entries.push({ id: message.id, preview: timelinePreview(text) })
  }

  return entries
}

/** Last user prompt at/above the viewport top (with slack); else first rendered. */
/**
 * Convert viewport-relative tops into content-relative offsets.
 *
 * Content-relative means "distance from the top of the scrollable content",
 * independent of scrollTop. Measured once (on entries change / resize), then a
 * scroll frame only needs to subtract scrollTop instead of forcing layout with
 * a getBoundingClientRect per entry.
 */
export function contentRelativeOffsets(
  viewportTops: readonly (number | null)[],
  viewportTop: number,
  scrollTop: number
): (number | null)[] {
  return viewportTops.map(top => (top == null ? null : top - viewportTop + scrollTop))
}

/** Active entry for a scroll position, from cached content-relative offsets. */
export function activeIndexAtScroll(
  contentOffsets: readonly (number | null)[],
  scrollTop: number,
  slack: number = 8
): number {
  return activeTimelineIndex(
    contentOffsets.map(offset => (offset == null ? null : offset - scrollTop)),
    slack
  )
}

export function activeTimelineIndex(offsets: readonly (number | null)[], slack: number = 8): number {
  let active = -1
  let firstRendered = -1

  for (let i = 0; i < offsets.length; i++) {
    const offset = offsets[i]

    if (offset == null) {
      continue
    }

    if (firstRendered === -1) {
      firstRendered = i
    }

    if (offset <= slack) {
      active = i
    }
  }

  if (active !== -1) {
    return active
  }

  return firstRendered === -1 ? 0 : firstRendered
}
