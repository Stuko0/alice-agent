import { describe, expect, it } from 'vitest'

import { parsePlanBlocks } from './plan-preview'

describe('parsePlanBlocks', () => {
  it('keeps checkable tasks and mutually exclusive options distinct', () => {
    const blocks = parsePlanBlocks(
      [
        '# Plan',
        '',
        'Intro paragraph.',
        '',
        '- [ ] Add the model',
        '- [x] Add the migration',
        '',
        '## Choose a store',
        '',
        '- ( ) SQLite',
        '- (x) Postgres',
        '',
        '- another list item'
      ].join('\n')
    )

    expect(blocks.map(block => block.kind)).toEqual([
      'heading',
      'paragraph',
      'checkbox',
      'checkbox',
      'heading',
      'radio',
      'radio',
      'list'
    ])

    const radios = blocks.filter(block => block.kind === 'radio')

    expect(radios).toHaveLength(2)
    expect(radios.every(block => block.kind === 'radio' && block.group === 'Choose a store')).toBe(true)
  })

  it('keeps fenced code out of the surrounding paragraph', () => {
    const blocks = parsePlanBlocks('Before\n\n```ts\nconst x = 1\n```\n\nAfter')

    expect(blocks.map(block => block.kind)).toEqual(['paragraph', 'code', 'paragraph'])
    expect(blocks[1]).toMatchObject({ kind: 'code', lang: 'ts', text: 'const x = 1' })
  })

  it('drops frontmatter before parsing', () => {
    const blocks = parsePlanBlocks('---\ntitle: plan\n---\n# Body')

    expect(blocks).toHaveLength(1)
    expect(blocks[0]).toMatchObject({ kind: 'heading', level: 1, text: 'Body' })
  })
})
