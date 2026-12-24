import { describe, expect, it, vi } from 'vitest'

import { createSurfaceController } from './surface-controller'

function fakeSocket() {
  const socket = {
    close: vi.fn(),
    onclose: null as null | ((ev?: unknown) => void),
    onerror: null as null | ((ev?: unknown) => void),
    onmessage: null as null | ((ev: { data: unknown }) => void),
    onopen: null as null | ((ev?: unknown) => void)
  }

  return socket
}

function makeController(surface: Record<string, unknown> = {}) {
  const requests: Array<{ method: string; params: Record<string, unknown> }> = []
  const socket = fakeSocket()
  const frames: string[] = []
  const tabs: unknown[] = []
  const statuses: unknown[] = []
  const errors: string[] = []

  const controller = createSurfaceController({
    createWebSocket: () => socket,
    onError: message => errors.push(message),
    onFrame: data => frames.push(data),
    onStatus: status => statuses.push(status),
    onTabs: next => tabs.push(next),
    request: (async (method: string, params: Record<string, unknown> = {}) => {
      requests.push({ method, params })

      if (method === 'browser.surface') {
        return {
          active: true,
          available: true,
          cdp_url: 'ws://127.0.0.1:1/devtools/browser/x',
          stream_url: 'ws://127.0.0.1:2/api/browser/stream?token=t',
          viewport: { height: 800, width: 1280 },
          ...surface
        }
      }

      return { success: true }
    }) as never
  })

  return { controller, errors, frames, requests, socket, statuses, tabs }
}

describe('surface controller', () => {
  it('opens the surface and connects to the authenticated stream', async () => {
    const { controller, requests, socket, statuses } = makeController()

    const status = await controller.open({ height: 700, width: 900 })

    expect(requests[0]).toEqual({
      method: 'browser.surface',
      params: { viewport: { height: 700, width: 900 } }
    })
    expect(status.streamUrl).toContain('/api/browser/stream')
    expect(statuses.at(-1)).toMatchObject({ active: true })
    expect(socket.onmessage).toBeTypeOf('function')
  })

  it('routes status, tabs and JPEG frames from the socket', async () => {
    const { controller, frames, socket, statuses, tabs } = makeController()

    await controller.open()
    socket.onmessage?.({ data: JSON.stringify({ type: 'status', viewportHeight: 768, viewportWidth: 1024 }) })
    socket.onmessage?.({
      data: JSON.stringify({ tabs: [{ active: true, tabId: 't1', title: 'T', url: 'http://x/' }], type: 'tabs' })
    })
    socket.onmessage?.({ data: JSON.stringify({ data: 'JPEGDATA', type: 'frame' }) })
    // Malformed frames must not throw or reach the canvas.
    socket.onmessage?.({ data: 'not-json' })
    socket.onmessage?.({ data: JSON.stringify({ data: 42, type: 'frame' }) })

    expect(statuses.at(-1)).toMatchObject({ viewport: { height: 768, width: 1024 } })
    expect(tabs.at(-1)).toEqual([{ active: true, tabId: 't1', title: 'T', url: 'http://x/' }])
    expect(frames).toEqual(['JPEGDATA'])
  })

  it('forwards input and chrome actions through the gateway', async () => {
    const { controller, requests } = makeController()

    await controller.open()
    await controller.input({ kind: 'click', x: 10, y: 20 })
    await controller.input({ kind: 'text', text: 'hola' })
    await controller.act('back')
    await controller.act('navigate', { url: 'https://example.com' })

    expect(requests).toContainEqual({ method: 'browser.input', params: { event: { kind: 'click', x: 10, y: 20 } } })
    expect(requests).toContainEqual({ method: 'browser.input', params: { event: { kind: 'text', text: 'hola' } } })
    expect(requests).toContainEqual({ method: 'browser.act', params: { action: 'back' } })
    expect(requests).toContainEqual({
      method: 'browser.act',
      params: { action: 'navigate', url: 'https://example.com' }
    })
  })

  it('closes the socket without killing the shared surface', async () => {
    const { controller, requests, socket } = makeController()

    await controller.open()
    await controller.close()
    await controller.close()

    expect(socket.close).toHaveBeenCalledTimes(1)
    // Closing the pane must not tear down the Chromium the agent is using.
    expect(requests.filter(r => r.method === 'browser.surface.close')).toHaveLength(0)
  })

  it('reattaches the stream when the upstream port changes', async () => {
    const sockets: Array<{ close: () => void }> = []
    let port = 1111

    const controller = createSurfaceController({
      createWebSocket: () => {
        const socket = fakeSocket()
        sockets.push(socket)

        return socket
      },
      request: (async (method: string) => {
        if (method === 'browser.surface') {
          return {
            active: true,
            available: true,
            cdp_url: 'ws://cdp',
            stream_port: port,
            stream_url: 'ws://web/api/browser/stream',
            viewport: { height: 800, width: 1280 }
          }
        }

        if (method === 'browser.surface.status') {
          return { active: true, stream_port: port }
        }

        return { success: true }
      }) as never
    })

    await controller.open()
    const first = sockets[0]

    port = 2222
    await controller.healthCheck()

    expect(first.close).toHaveBeenCalledTimes(1)
    expect(sockets).toHaveLength(2)
  })

  it('reports unreachable surfaces instead of pretending to work', async () => {
    const { controller } = makeController({ available: false, stream_url: '' })

    await expect(controller.open()).rejects.toThrow(/unavailable/i)
  })

  it('surfaces gateway errors from input without throwing', async () => {
    const errors: string[] = []

    const controller = createSurfaceController({
      createWebSocket: () => fakeSocket(),
      onError: message => errors.push(message),
      request: (async (method: string) => {
        if (method === 'browser.surface') {
          return { active: true, available: true, stream_url: 'ws://x', viewport: { height: 1, width: 1 } }
        }

        throw new Error('boom')
      }) as never
    })

    await controller.open()
    await expect(controller.input({ kind: 'text', text: 'x' })).resolves.toBeUndefined()
    expect(errors).toContain('boom')
  })
})

describe('surface recovery', () => {
  it('rebuilds the surface and replays the last page when the stream dies', async () => {
    vi.useFakeTimers()

    const { controller, errors, requests, socket } = makeController()

    try {
      await controller.open()
      await controller.act('navigate', { url: 'https://example.com' })

      // The backend reaps the surface: the socket closes on its own.
      socket.onclose?.()

      await vi.advanceTimersByTimeAsync(1500)

      const surfaceCalls = requests.filter(entry => entry.method === 'browser.surface')

      expect(surfaceCalls).toHaveLength(2)
      // The recreated surface starts on about:blank, so the page is replayed.
      expect(requests.at(-1)).toEqual({ method: 'browser.act', params: { action: 'navigate', url: 'https://example.com' } })
      // The transient error is cleared once the reconnect succeeds.
      expect(errors.at(-1)).toBe('')
    } finally {
      vi.useRealTimers()
    }
  })
})
