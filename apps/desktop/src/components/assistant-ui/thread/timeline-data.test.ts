import { describe, expect, it } from 'vitest'

import {
  activeIndexAtScroll,
  activeTimelineIndex,
  contentRelativeOffsets,
  deriveTimelineEntries,
  timelinePreview
} from './timeline-data'

describe('timelinePreview', () => {
  it('collapses whitespace to a single line', () => {
    expect(timelinePreview('hello\n\n  world\tagain')).toBe('hello world again')
  })

  it('truncates with an ellipsis past the limit', () => {
    const out = timelinePreview('abcdefghij', 5)
    expect(out).toBe('abcd…')
    expect(out.length).toBe(5)
  })
})

describe('deriveTimelineEntries', () => {
  it('keeps non-empty user prompts in order', () => {
    expect(
      deriveTimelineEntries([
        { id: 'u1', role: 'user', text: 'first' },
        { id: 'a1', role: 'assistant', text: 'answer' },
        { id: 'u2', role: 'user', text: '  second  ' }
      ])
    ).toEqual([
      { id: 'u1', preview: 'first' },
      { id: 'u2', preview: 'second' }
    ])
  })

  it('drops blanks and background-process notifications', () => {
    expect(
      deriveTimelineEntries([
        { id: 'u1', role: 'user', text: '   ' },
        { id: 'u2', role: 'user', text: '[IMPORTANT: Background process 123 finished]' },
        { id: 'u3', role: 'user', text: 'real prompt' }
      ]).map(e => e.id)
    ).toEqual(['u3'])
  })
})

describe('activeTimelineIndex', () => {
  it('returns the last prompt scrolled to or above the top edge', () => {
    expect(activeTimelineIndex([-400, -10, 320])).toBe(1)
  })

  it('falls back to the first rendered entry', () => {
    expect(activeTimelineIndex([null, 120, 480])).toBe(1)
    expect(activeTimelineIndex([null, null])).toBe(0)
  })
})

describe('contentRelativeOffsets / activeIndexAtScroll', () => {
  it('stores offsets independent of scroll position', () => {
    // Viewport top at 100px, scrolled 300px: a node at 120px sits 320px into
    // the content.
    expect(contentRelativeOffsets([120, 420, null], 100, 300)).toEqual([320, 620, null])
  })

  it('recomputes the active entry from cached offsets without new measurements', () => {
    const offsets = [0, 500, 1200]

    expect(activeIndexAtScroll(offsets, 0)).toBe(0)
    expect(activeIndexAtScroll(offsets, 520)).toBe(1)
    expect(activeIndexAtScroll(offsets, 1400)).toBe(2)
  })
})
