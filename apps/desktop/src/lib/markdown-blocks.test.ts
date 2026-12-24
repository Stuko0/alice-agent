import { parseMarkdownIntoBlocks } from '@assistant-ui/react-streamdown'
import { beforeEach, describe, expect, it } from 'vitest'

import {
  blockLexStats,
  parseMarkdownIntoBlocksCached,
  resetBlockLexState
} from './markdown-blocks'

// Streaming corpus: every construct whose block boundary can shift while the
// tail grows (paragraphs, lists, fences, tables, setext headings, quotes).
const DOCUMENT = `# Heading

First paragraph with **bold** and a [link](https://example.dev).

- item one
- item two
  - nested
- item three

> a quote
> spanning lines

\`\`\`python
def f():
    return 1
\`\`\`

Setext heading
---

| a | b |
|---|---|
| 1 | 2 |

Last paragraph that keeps
growing for a while.
`

describe('incremental block lexing', () => {
  beforeEach(() => {
    resetBlockLexState()
  })

  it('matches a full lex at every streaming prefix', () => {
    // Line-by-line growth mirrors how tokens arrive during streaming.
    for (let end = 1; end <= DOCUMENT.length; end += 7) {
      const prefix = DOCUMENT.slice(0, end)

      expect(parseMarkdownIntoBlocksCached(prefix)).toEqual(parseMarkdownIntoBlocks(prefix))
    }
  })

  it('re-lexes only the tail instead of the whole message', () => {
    for (let end = 1; end <= DOCUMENT.length; end += 7) {
      parseMarkdownIntoBlocksCached(DOCUMENT.slice(0, end))
    }

    const stats = blockLexStats()

    // One full lex at the start, then tail lexes.
    expect(stats.fullLexes).toBe(1)
    expect(stats.tailLexes).toBeGreaterThan(20)
    // Total tail work is a fraction of lexing the document every time.
    expect(stats.tailChars).toBeLessThan((DOCUMENT.length * stats.tailLexes) / 4)
  })

  it('falls back to a full lex when the text is not an extension', () => {
    parseMarkdownIntoBlocksCached(DOCUMENT)
    resetBlockLexState()

    parseMarkdownIntoBlocksCached('Completely different text')

    expect(blockLexStats().fullLexes).toBe(1)
    expect(blockLexStats().tailLexes).toBe(0)
  })
})
