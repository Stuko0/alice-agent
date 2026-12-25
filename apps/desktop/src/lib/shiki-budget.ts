/**
 * Pure syntax-highlight budgeting helpers — no Shiki import.
 *
 * Kept separate from `shiki-highlighter.tsx` so the composer/transcript can
 * chunk code without eagerly loading the Shiki bundle at startup.
 */
import { DARK_THEME_COLOR_REPLACEMENTS, DARK_THEME_NAME } from '@/lib/shiki-dim'

export const SHIKI_THEME = { dark: DARK_THEME_NAME, light: 'github-light-default' } as const

export const SHIKI_COLOR_REPLACEMENTS: Record<string, Record<string, string>> = {
  'github-light-default': { '#6e7781': '#57606a' },
  [DARK_THEME_NAME]: DARK_THEME_COLOR_REPLACEMENTS
}

const MAX_HIGHLIGHT_CHARS = 150_000
const MAX_HIGHLIGHT_LINES = 3_000

export function exceedsHighlightBudget(code: string): boolean {
  if (code.length > MAX_HIGHLIGHT_CHARS) {
    return true
  }

  let lines = 1
  let idx = code.indexOf('\n')

  while (idx !== -1) {
    if ((lines += 1) > MAX_HIGHLIGHT_LINES) {
      return true
    }

    idx = code.indexOf('\n', idx + 1)
  }

  return false
}

export interface CodeChunk {
  text: string
  lines: number
}

export function chunkByLines(code: string, perChunk: number): CodeChunk[] {
  const lines = code.split('\n')

  if (lines.length <= perChunk) {
    return [{ text: code, lines: lines.length }]
  }

  const chunks: CodeChunk[] = []

  for (let i = 0; i < lines.length; i += perChunk) {
    const slice = lines.slice(i, i + perChunk)
    chunks.push({ text: slice.join('\n'), lines: slice.length })
  }

  return chunks
}
