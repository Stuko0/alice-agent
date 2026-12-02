import { act, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { $browserOpen, setBrowserOpen } from '@/store/browser'
import { $activeBrowserTabId, $browserTabs, $browserUnread, clearBrowserTabs } from '@/store/browser-tabs'
import type { RpcEvent } from '@/types/alice'

import { useGatewayEventHandler } from './gateway-event'

// Contract: when the agent navigates, the workbench comes forward on its
// Browser tab, already focused on the page being visited.
function Harness({ onReady }: { onReady: (handler: (event: RpcEvent) => void) => void }) {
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
    upsertToolCall: vi.fn()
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
