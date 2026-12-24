import { describe, expect, it } from 'vitest'

import { jsonLikeEqual } from './json-like-equal'

describe('jsonLikeEqual', () => {
  it('compares nested parts structurally', () => {
    const a = { args: { path: '/a.ts', lines: [1, 2] }, text: 'hello', type: 'text' }
    const b = { args: { path: '/a.ts', lines: [1, 2] }, text: 'hello', type: 'text' }
    const c = { args: { path: '/a.ts', lines: [1, 3] }, text: 'hello', type: 'text' }

    expect(jsonLikeEqual(a, b)).toBe(true)
    expect(jsonLikeEqual(a, c)).toBe(false)
  })

  it('distinguishes arrays from objects and different key sets', () => {
    expect(jsonLikeEqual([], {})).toBe(false)
    expect(jsonLikeEqual({ a: 1 }, { a: 1, b: undefined })).toBe(false)
    expect(jsonLikeEqual([1, '2'], [1, 2])).toBe(false)
  })

  it('treats identical references and primitives as equal', () => {
    const shared = { a: 1 }
    expect(jsonLikeEqual(shared, shared)).toBe(true)
    expect(jsonLikeEqual('x', 'x')).toBe(true)
    expect(jsonLikeEqual(null, undefined)).toBe(false)
  })
})
