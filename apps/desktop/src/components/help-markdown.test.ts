import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

import { splitBlocks } from './help-overlay'

// Works whether vitest runs from apps/desktop (the package script) or the
// repo root.
const DOCS_ROOT = ['./website/docs', '../../website/docs']
  .map(candidate => resolve(process.cwd(), candidate))
  .find(candidate => existsSync(candidate))

function markdownFiles(): string[] {
  if (!DOCS_ROOT) {
    throw new Error('website/docs not found from the test cwd')
  }

  return (readdirSync(DOCS_ROOT, { recursive: true }) as string[])
    .filter(name => name.endsWith('.md') || name.endsWith('.mdx'))
    .map(name => join(DOCS_ROOT, name))
}

describe('splitBlocks', () => {
  it('terminates on headings deeper than h3', () => {
    // Regression: `####` matched no heading rule and the paragraph scan refused
    // to consume a line starting with `#`, so the loop never advanced and the
    // whole desktop froze.
    const md = ['## Section', '', '#### Deep heading', '', 'body text'].join('\n')

    const blocks = splitBlocks(md)

    expect(blocks).toContainEqual({ kind: 'h3', text: 'Deep heading' })
    expect(blocks).toContainEqual({ kind: 'p', text: 'body text' })
  })

  it('terminates on a hash that is not a heading', () => {
    const blocks = splitBlocks('#not-a-heading\n\nnext paragraph')

    expect(blocks[0]).toEqual({ kind: 'p', text: '#not-a-heading' })
  })

  it('keeps code fences intact, including hash comments', () => {
    const md = ['```bash', '# not a heading', 'alice model', '```'].join('\n')

    expect(splitBlocks(md)).toEqual([{ kind: 'code', text: '# not a heading\nalice model' }])
  })

  it('parses tables into rows', () => {
    const md = ['| Name | Value |', '| --- | --- |', '| `a` | 1 |', '| b | 2 |'].join('\n')

    expect(splitBlocks(md)).toEqual([
      { kind: 'table', header: ['Name', 'Value'], rows: [['`a`', '1'], ['b', '2']] }
    ])
  })

  it('nests admonition bodies as blocks', () => {
    const md = [':::warning Heads up', '', 'Body line', '', ':::'].join('\n')

    const [block] = splitBlocks(md)

    expect(block.kind).toBe('admonition')

    if (block.kind === 'admonition') {
      expect(block.tone).toBe('warning')
      expect(block.title).toBe('Heads up')
      expect(block.blocks).toContainEqual({ kind: 'p', text: 'Body line' })
    }
  })

  it('renders every bundled doc page without stalling or losing text', () => {
    const files = markdownFiles()

    expect(files.length).toBeGreaterThan(50)

    for (const file of files) {
      const blocks = splitBlocks(readFileSync(file, 'utf8'))

      expect(blocks.length, `${file} produced no blocks`).toBeGreaterThan(0)

      for (const block of blocks) {
        if (block.kind === 'p' || block.kind === 'h2' || block.kind === 'h3') {
          expect(block.text.trim(), `${file} produced an empty ${block.kind}`).not.toBe('')
        }
      }
    }
  })
})
