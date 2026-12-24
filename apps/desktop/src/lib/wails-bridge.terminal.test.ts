// @vitest-environment jsdom
//
// The PTY no longer polls the Go bridge at 60 Hz: Go emits an activity event
// when bytes land and the renderer drains once per frame. This pins that
// contract (event -> single drain, other terminal ids ignored, cleanup).
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('./wailsjs/go/main/App', () => ({
  GetConnectionInfo: vi.fn(async () => null)
}))

vi.mock('./wailsjs/go/main/PTYService', () => ({
  HasTerminal: vi.fn(async () => true),
  ReadTerminal: vi.fn(async () => 'hello')
}))

import { initWailsBridge } from './wails-bridge'
import * as PTYService from './wailsjs/go/main/PTYService'

type Listener = (payload: unknown) => void

let listeners: Record<string, Listener[]>
let offCalls: string[]

function installRuntime() {
  listeners = {}
  offCalls = []
  ;(window as any).runtime = {
    EventsOff: (name: string) => {
      offCalls.push(name)
      delete listeners[name]
    },
    EventsOn: (name: string, cb: Listener) => {
      ;(listeners[name] ??= []).push(cb)

      return () => {
        offCalls.push(name)
        listeners[name] = (listeners[name] ?? []).filter(listener => listener !== cb)
      }
    }
  }
}

function emit(name: string, payload: unknown) {
  for (const listener of listeners[name] ?? []) {
    listener(payload)
  }
}

const nextFrame = () => new Promise(resolve => requestAnimationFrame(() => resolve(null)))

describe('wails bridge terminal data', () => {
  beforeEach(() => {
    Reflect.deleteProperty(window, 'aliceDesktop')
    Reflect.deleteProperty(window, 'runtime')
    vi.mocked(PTYService.ReadTerminal).mockClear()
    installRuntime()
  })

  it('drains once per activity event instead of polling', async () => {
    initWailsBridge()
    const received: string[] = []
    const stop = window.aliceDesktop!.terminal.onData('term-1', data => received.push(data))

    // Subscription-time drain.
    await nextFrame()
    expect(PTYService.ReadTerminal).toHaveBeenCalledTimes(1)

    emit('alice:pty:activity', 'term-1')
    emit('alice:pty:activity', 'term-1')
    await nextFrame()

    // Two events in the same frame collapse to one drain.
    expect(PTYService.ReadTerminal).toHaveBeenCalledTimes(2)
    expect(received).toEqual(['hello', 'hello'])

    stop()
  })

  it('ignores activity for another terminal and unsubscribes on stop', async () => {
    initWailsBridge()
    const stop = window.aliceDesktop!.terminal.onData('term-1', () => undefined)

    await nextFrame()
    emit('alice:pty:activity', 'term-2')
    await nextFrame()

    expect(PTYService.ReadTerminal).toHaveBeenCalledTimes(1)

    stop()

    expect(offCalls).toContain('alice:pty:activity')
    expect(listeners['alice:pty:activity'] ?? []).toHaveLength(0)
  })
})
