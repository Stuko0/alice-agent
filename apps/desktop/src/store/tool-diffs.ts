import { atom } from 'nanostores'

// Bounded: a long session with many file edits used to accumulate one diff
// string per tool call forever. Oldest entries drop first; the inline diff
// only needs the ones still on screen.
const MAX_ENTRIES = 300

const $toolDiffs = atom<Record<string, string>>({})

export function recordToolDiff(toolCallId: string, diff: string) {
  if (!toolCallId || !diff) {
    return
  }

  const current = $toolDiffs.get()

  if (current[toolCallId] === diff) {
    return
  }

  const next = { ...current, [toolCallId]: diff }
  const keys = Object.keys(next)

  if (keys.length > MAX_ENTRIES) {
    for (const key of keys.slice(0, keys.length - MAX_ENTRIES)) {
      delete next[key]
    }
  }

  $toolDiffs.set(next)
}

export function getToolDiff(toolCallId: string): string {
  return toolCallId ? $toolDiffs.get()[toolCallId] || '' : ''
}

export const $toolInlineDiffs = $toolDiffs
