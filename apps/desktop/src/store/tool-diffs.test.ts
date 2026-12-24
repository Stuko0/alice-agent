import { beforeEach, describe, expect, it } from 'vitest'

import { $toolInlineDiffs, getToolDiff, recordToolDiff } from './tool-diffs'

describe('tool diff store', () => {
  beforeEach(() => {
    $toolInlineDiffs.set({})
  })

  it('records and reads a diff by tool call id', () => {
    recordToolDiff('call-1', 'diff --git a/x')

    expect(getToolDiff('call-1')).toBe('diff --git a/x')
    expect(getToolDiff('missing')).toBe('')
  })

  it('stays bounded on long sessions', () => {
    for (let i = 0; i < 320; i += 1) {
      recordToolDiff(`call-${i}`, `diff ${i}`)
    }

    const keys = Object.keys($toolInlineDiffs.get())

    expect(keys).toHaveLength(300)
    expect(keys[0]).toBe('call-20')
    expect(keys.at(-1)).toBe('call-319')
  })
})
