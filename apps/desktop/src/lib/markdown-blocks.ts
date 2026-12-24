import { parseMarkdownIntoBlocks } from '@assistant-ui/react-streamdown'

/**
 * Block splitting for Streamdown, with two layers of caching:
 *
 * 1. **Exact-text LRU** — the same finished message re-lexed on remount
 *    (virtualizer scroll, session switch, deferred + smooth-reveal republish)
 *    hits the cache.
 * 2. **Incremental tail lex** for streaming growth. `marked` is O(document),
 *    but while a message streams only the open tail can change: everything
 *    before the last (few) blocks is already final. When the new text extends
 *    the previous one, reuse the stable prefix of blocks and re-lex only from
 *    the start of the kept-unstable window. The result is identical to a full
 *    lex (property-tested in markdown-blocks.test.ts), but the lexed input
 *    shrinks from the whole message to the live tail.
 */

const BLOCK_CACHE_MAX = 64
const BLOCK_CACHE_MIN_LENGTH = 1024

// How many trailing blocks are re-lexed. Two (not one) because a new tail can
// still reshape the previous block: a `---` closes a setext heading, a list
// item extends the list, a fence swallows following lines.
const UNSTABLE_TAIL_BLOCKS = 2

// Only extend-by-a-little counts as streaming. A big jump is a session switch /
// regenerate / edit, where the previous document's context is not a safe
// assumption.
const MAX_INCREMENTAL_GROWTH = 8192

const blockCache = new Map<string, string[]>()

interface TailLexState {
  blocks: string[]
  text: string
}

let tailLex: TailLexState | null = null

export interface BlockLexStats {
  fullLexes: number
  tailChars: number
  tailLexes: number
}

const stats: BlockLexStats = { fullLexes: 0, tailChars: 0, tailLexes: 0 }

function lexFull(markdown: string): string[] {
  stats.fullLexes += 1

  return parseMarkdownIntoBlocks(markdown)
}

function lexIncremental(markdown: string): string[] {
  const previous = tailLex

  const growth = previous ? markdown.length - previous.text.length : 0

  if (
    previous &&
    previous.blocks.length > 0 &&
    growth > 0 &&
    growth <= MAX_INCREMENTAL_GROWTH &&
    markdown.startsWith(previous.text)
  ) {
    const keep = Math.max(0, previous.blocks.length - UNSTABLE_TAIL_BLOCKS)
    const stable = previous.blocks.slice(0, keep)
    const prefixLength = stable.reduce((total, block) => total + block.length, 0)
    const tail = markdown.slice(prefixLength)
    const tailBlocks = parseMarkdownIntoBlocks(tail)

    stats.tailLexes += 1
    stats.tailChars += tail.length

    return [...stable, ...tailBlocks]
  }

  return lexFull(markdown)
}

/** Drop the incremental state (new message, edit, session switch). */
export function resetIncrementalBlocks(): void {
  tailLex = null
}

/** Test/diagnostic hook: reset caches and counters. */
export function resetBlockLexState(): void {
  blockCache.clear()
  tailLex = null
  stats.fullLexes = 0
  stats.tailChars = 0
  stats.tailLexes = 0
}

export function blockLexStats(): BlockLexStats {
  return { ...stats }
}

/** Streamdown's `parseMarkdownIntoBlocksFn` entry point. */
export function parseMarkdownIntoBlocksCached(markdown: string): string[] {
  if (markdown.length >= BLOCK_CACHE_MIN_LENGTH) {
    const hit = blockCache.get(markdown)

    if (hit) {
      // Refresh recency (Map iteration order is insertion order).
      blockCache.delete(markdown)
      blockCache.set(markdown, hit)

      return hit
    }
  }

  const blocks = lexIncremental(markdown)

  tailLex = { blocks, text: markdown }

  if (markdown.length >= BLOCK_CACHE_MIN_LENGTH) {
    blockCache.set(markdown, blocks)

    if (blockCache.size > BLOCK_CACHE_MAX) {
      blockCache.delete(blockCache.keys().next().value as string)
    }
  }

  return blocks
}
