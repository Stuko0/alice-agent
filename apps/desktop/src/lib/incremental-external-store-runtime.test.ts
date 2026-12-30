import { describe, expect, it } from 'vitest'

import { planRepositorySync } from './incremental-external-store-runtime'

// Stand-ins: planRepositorySync only ever compares identities.
type ThreadMessageLike = Parameters<typeof planRepositorySync>[1][number]['message']

const msg = (id: string) => ({ id }) as unknown as ThreadMessageLike

function list(ids: string[], parentOf: (id: string) => string | null = () => null) {
  return ids.map(id => ({ message: msg(id), parentId: parentOf(id) }))
}

function trackedFrom(items: ReturnType<typeof list>) {
  return new Map(items.map(item => [item.message.id, { message: item.message, parentId: item.parentId }]))
}

describe('planRepositorySync', () => {
  it('seeds every message on the first sync', () => {
    const incoming = list(['a', 'b', 'c'], id => (id === 'a' ? null : id === 'b' ? 'a' : 'b'))
    const plan = planRepositorySync(new Map(), incoming, null, 'c')

    expect(plan.updates).toHaveLength(3)
    expect(plan.deletes).toEqual([])
    expect(plan.headChanged).toBe(true)
  })

  it('does no work when nothing changed', () => {
    const incoming = list(['a', 'b', 'c'])
    const plan = planRepositorySync(trackedFrom(incoming), incoming, 'c', 'c')

    expect(plan.updates).toHaveLength(0)
    expect(plan.deletes).toEqual([])
    expect(plan.headChanged).toBe(false)
  })

  it('plans exactly one update for a one-message delta in a long thread', () => {
    const incoming = list(Array.from({ length: 500 }, (_, i) => `m${i}`))
    const tracked = trackedFrom(incoming)

    // The streaming tail is replaced by a new object each delta.
    incoming[incoming.length - 1] = { message: msg('m499'), parentId: null }

    const plan = planRepositorySync(tracked, incoming, 'm499', 'm499')

    expect(plan.updates).toHaveLength(1)
    expect(plan.updates[0].message.id).toBe('m499')
    expect(plan.deletes).toEqual([])
    expect(plan.headChanged).toBe(false)
  })

  it('plans a delete for a removed message and an update when the parent changes', () => {
    const base = [
      { message: msg('a'), parentId: null },
      { message: msg('b'), parentId: null },
      { message: msg('c'), parentId: 'b' }
    ]

    const tracked = trackedFrom(base)

    const incoming = [
      { message: base[0].message, parentId: null },
      // b re-parented onto a (same message object, new parent)
      { message: base[1].message, parentId: 'a' }
      // c removed
    ]

    const plan = planRepositorySync(tracked, incoming, 'c', 'b')

    expect(plan.deletes).toEqual(['c'])
    expect(plan.updates.map(u => u.message.id)).toEqual(['b'])
    expect(plan.headChanged).toBe(true)
  })
})
