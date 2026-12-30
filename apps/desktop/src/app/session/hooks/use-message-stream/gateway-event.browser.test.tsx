import { act, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { GatewayEventPayload } from '@/lib/chat-messages'
import { $browserOpen, setBrowserOpen } from '@/store/browser'
import { $activeBrowserTabId, $browserTabs, $browserUnread, clearBrowserTabs } from '@/store/browser-tabs'
import { $sudoRequest, clearAllPrompts } from '@/store/prompts'
import { $activeSessionId } from '@/store/session'
import type { RpcEvent } from '@/types/alice'

import { useGatewayEventHandler } from './gateway-event'

// Contract: when the agent navigates, the workbench comes forward on its
// Browser tab, already focused on the page being visited.
function Harness({
  onReady,
  upsertToolCall = vi.fn()
}: {
  onReady: (handler: (event: RpcEvent) => void) => void
  upsertToolCall?: (
    sessionId: string,
    payload: GatewayEventPayload | undefined,
    phase: 'running' | 'complete',
    sourceEventType?: string
  ) => void
}) {
  const handler = useGatewayEventHandler({
    activeSessionIdRef: { current: 's1' },
    compactedTurnRef: { current: new Set<string>() },
    lastCwdInfoSessionRef: { current: null },
    nativeSubagentSessionsRef: { current: new Set<string>() },
    appendAssistantDelta: vi.fn(),
    appendReasoningDelta: vi.fn(),
    completeAssistantMessage: vi.fn(),
    failAssistantMessage: vi.fn(),
    flushQueuedDeltas: vi.fn(),
    queryClient: { invalidateQueries: vi.fn() } as never,
    refreshAliceConfig: vi.fn(async () => {}),
    sessionInterrupted: () => false,
    updateSessionState: state => state as never,
    upsertToolCall
  })

  onReady(handler)

  return null
}

describe('gateway browser_navigate event', () => {
  beforeEach(() => {
    clearBrowserTabs()
    $browserUnread.set(0)
    setBrowserOpen(false)
  })

  it('opens the panel on the Browser tab, focused on the page', () => {
    let handler: ((event: RpcEvent) => void) | null = null

    render(<Harness onReady={next => (handler = next)} />)

    act(() => {
      handler?.({
        session_id: 's1',
        type: 'tool.start',
        payload: { name: 'browser_navigate' }
      } as RpcEvent)
      handler?.({
        session_id: 's1',
        type: 'tool.complete',
        payload: { args: { url: 'https://agent.example/page' }, name: 'browser_navigate' }
      } as RpcEvent)
    })

    expect($browserTabs.get().map(tab => tab.url)).toEqual(['https://agent.example/page'])
    expect($browserOpen.get()).toBe(true)
    expect($activeBrowserTabId.get()).toBe($browserTabs.get()[0]?.id)
    expect($browserUnread.get()).toBe(0)
  })

  it('opens the panel for any browser tool, not just navigate', () => {
    let handler: ((event: RpcEvent) => void) | null = null

    setBrowserOpen(false)
    render(<Harness onReady={next => (handler = next)} />)

    act(() => {
      handler?.({
        session_id: 's1',
        type: 'tool.start',
        payload: { name: 'browser_click' }
      } as RpcEvent)
    })

    // No URL to pin, but the user should be watching the page being clicked.
    expect($browserTabs.get()).toHaveLength(0)
    expect($browserOpen.get()).toBe(true)
  })

  it('does not badge when the panel is already showing the browser', () => {
    let handler: ((event: RpcEvent) => void) | null = null

    setBrowserOpen(true)
    render(<Harness onReady={next => (handler = next)} />)

    act(() => {
      handler?.({
        session_id: 's1',
        type: 'tool.start',
        payload: { name: 'browser_navigate' }
      } as RpcEvent)
      handler?.({
        session_id: 's1',
        type: 'tool.complete',
        payload: { args: { url: 'https://agent.example/page' }, name: 'browser_navigate' }
      } as RpcEvent)
    })

    expect($browserTabs.get()).toHaveLength(1)
    expect($browserUnread.get()).toBe(0)
  })
})

describe('tool progress coalescing', () => {
  it('batches progress events and keeps the latest payload per tool', () => {
    vi.useFakeTimers()

    try {
      let handler: ((event: RpcEvent) => void) | null = null
      const upsertToolCall = vi.fn()

      render(<Harness onReady={next => (handler = next)} upsertToolCall={upsertToolCall} />)

      act(() => {
        handler?.({ session_id: 's1', type: 'tool.progress', payload: { tool_call_id: 't1', preview: 'a' } } as RpcEvent)
        handler?.({ session_id: 's1', type: 'tool.progress', payload: { tool_call_id: 't1', preview: 'b' } } as RpcEvent)
        handler?.({ session_id: 's1', type: 'tool.progress', payload: { tool_call_id: 't2', preview: 'c' } } as RpcEvent)
      })

      // Nothing applied synchronously.
      expect(upsertToolCall).not.toHaveBeenCalled()

      act(() => {
        vi.advanceTimersByTime(100)
      })

      // One apply per tool, with the newest payload for t1.
      expect(upsertToolCall).toHaveBeenCalledTimes(2)
      expect(upsertToolCall).toHaveBeenCalledWith('s1', expect.objectContaining({ preview: 'b' }), 'running', 'tool.progress')
      expect(upsertToolCall).toHaveBeenCalledWith('s1', expect.objectContaining({ preview: 'c' }), 'running', 'tool.progress')
    } finally {
      vi.useRealTimers()
    }
  })

  it('drops queued progress once the tool completes', () => {
    vi.useFakeTimers()

    try {
      let handler: ((event: RpcEvent) => void) | null = null
      const upsertToolCall = vi.fn()

      render(<Harness onReady={next => (handler = next)} upsertToolCall={upsertToolCall} />)

      act(() => {
        handler?.({ session_id: 's1', type: 'tool.progress', payload: { tool_call_id: 't1', preview: 'stale' } } as RpcEvent)
        handler?.({ session_id: 's1', type: 'tool.complete', payload: { tool_call_id: 't1', result: 'done' } } as RpcEvent)
      })

      expect(upsertToolCall).toHaveBeenCalledTimes(1)
      expect(upsertToolCall).toHaveBeenCalledWith('s1', expect.objectContaining({ result: 'done' }), 'complete', 'tool.complete')

      act(() => {
        vi.advanceTimersByTime(100)
      })

      // The stale progress never resurrects a running part after completion.
      expect(upsertToolCall).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('prompt.cancelled', () => {
  it('dismisses the sudo dialog for the matching request only', () => {
    let handler: ((event: RpcEvent) => void) | null = null

    $activeSessionId.set('s1')
    render(<Harness onReady={next => (handler = next)} />)

    try {
      act(() => {
        handler?.({ session_id: 's1', type: 'sudo.request', payload: { request_id: 'r1' } } as RpcEvent)
      })
      expect($sudoRequest.get()).toMatchObject({ requestId: 'r1' })

      act(() => {
        handler?.({ session_id: 's1', type: 'sudo.request', payload: { request_id: 'r2' } } as RpcEvent)
        handler?.({ session_id: 's1', type: 'prompt.cancelled', payload: { request_id: 'r1' } } as RpcEvent)
      })
      // A stale cancel must not wipe the newer prompt.
      expect($sudoRequest.get()).toMatchObject({ requestId: 'r2' })

      act(() => {
        handler?.({ session_id: 's1', type: 'prompt.cancelled', payload: { request_id: 'r2' } } as RpcEvent)
      })
      expect($sudoRequest.get()).toBeNull()
    } finally {
      clearAllPrompts()
      $activeSessionId.set(null)
    }
  })
})
