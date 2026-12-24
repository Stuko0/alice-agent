import { describe, expect, it } from 'vitest'

import { dedupeMessagesById } from './dedupe-messages'

const msg = (id: string, text = '') => ({ id, text })

describe('dedupeMessagesById', () => {
  it('returns the same array when there are no duplicates', () => {
    const input = [msg('a'), msg('b')]
    const result = dedupeMessagesById(input)

    expect(result.dropped).toBe(0)
    expect(result.messages).toBe(input)
  })

  it('keeps the last occurrence at the first position', () => {
    const result = dedupeMessagesById([msg('a', 'old'), msg('b'), msg('a', 'new')])

    expect(result.dropped).toBe(1)
    expect(result.messages.map(m => m.id)).toEqual(['a', 'b'])
    expect(result.messages[0].text).toBe('new')
  })

  it('drops messages without an id', () => {
    const result = dedupeMessagesById([msg(''), msg('a')])

    expect(result.messages.map(m => m.id)).toEqual(['a'])
  })

  it('handles an empty list', () => {
    expect(dedupeMessagesById([])).toEqual({ dropped: 0, messages: [] })
  })
})
