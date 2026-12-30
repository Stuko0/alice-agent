import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useLiveCompletionAdapter } from './use-live-completion-adapter'

// One gateway round-trip at a time: a burst of keystrokes while a completion
// request is in flight must collapse to the newest query instead of queueing
// one request per character.
describe('useLiveCompletionAdapter', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('keeps only the newest query while a fetch is in flight', async () => {
    const resolvers: Array<() => void> = []

    const fetcher = vi.fn(
      (query: string) =>
        new Promise<{ items: Array<{ text: string }>; query: string }>(resolve => {
          resolvers.push(() => resolve({ items: [], query }))
        })
    )

    const toItem = (entry: { text: string }, index: number) => ({
      id: `${entry.text}-${index}`,
      label: entry.text
    }) as never

    const { result } = renderHook(() =>
      useLiveCompletionAdapter({ debounceMs: 10, enabled: true, fetcher, toItem })
    )

    act(() => { result.current.adapter.search?.('a') })
    act(() => vi.advanceTimersByTime(10))
    expect(fetcher).toHaveBeenCalledTimes(1)

    // Two more keystrokes while 'a' is still in flight: no extra requests.
    act(() => { result.current.adapter.search?.('ab') })
    act(() => { result.current.adapter.search?.('abc') })
    expect(fetcher).toHaveBeenCalledTimes(1)

    await act(async () => {
      resolvers[0]()
      await Promise.resolve()
    })
    act(() => vi.advanceTimersByTime(10))

    // Only the newest query runs once the first settles.
    expect(fetcher).toHaveBeenCalledTimes(2)
    expect(fetcher).toHaveBeenLastCalledWith('abc')
  })
})
