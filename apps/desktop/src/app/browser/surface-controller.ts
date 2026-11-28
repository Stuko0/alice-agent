/**
 * Controller for the desktop browser surface.
 *
 * The Wails shell cannot hand its WebKitGTK view to the agent, so the panel
 * shows the Chromium the agent actually drives: `browser.surface` starts (or
 * reuses) that session and returns an authenticated screencast URL, which we
 * open over WebSocket. Frames are JPEG base64; tabs/status ride the same
 * socket. Input is sent back through the gateway (`browser.input`), because
 * the screencast socket is output-only.
 *
 * Kept framework-free so the protocol handling is testable without React or a
 * real browser.
 */

export interface SurfaceTab {
  active: boolean
  title: string
  url: string
  tabId: string
}

export interface SurfaceStatus {
  active: boolean
  cdpUrl: string
  streamUrl: string
  viewport: { height: number; width: number }
}

export type SurfaceRequest = <T>(method: string, params?: Record<string, unknown>) => Promise<T>

export interface SurfaceCallbacks {
  onError?: (message: string) => void
  onFrame?: (jpegBase64: string) => void
  onStatus?: (status: SurfaceStatus) => void
  onTabs?: (tabs: SurfaceTab[]) => void
}

export interface SurfaceInputEvent {
  button?: 'left' | 'middle' | 'right'
  clicks?: number
  dx?: number
  dy?: number
  key?: string
  kind: 'click' | 'key' | 'move' | 'resize' | 'text' | 'wheel'
  modifiers?: number
  text?: string
  width?: number
  height?: number
  x?: number
  y?: number
}

type WebSocketLike = {
  close: () => void
  onclose: ((ev?: unknown) => void) | null
  onerror: ((ev?: unknown) => void) | null
  onmessage: ((ev: { data: unknown }) => void) | null
  onopen: ((ev?: unknown) => void) | null
}

export interface SurfaceControllerOptions extends SurfaceCallbacks {
  createWebSocket?: (url: string) => WebSocketLike
  request: SurfaceRequest
}

const DEFAULT_VIEWPORT = { height: 800, width: 1280 }

export function createSurfaceController(options: SurfaceControllerOptions) {
  const { request, createWebSocket } = options
  let socket: WebSocketLike | null = null
  let openedByUs = false
  let status: SurfaceStatus = {
    active: false,
    cdpUrl: '',
    streamUrl: '',
    viewport: { ...DEFAULT_VIEWPORT }
  }

  const emitError = (message: string) => options.onError?.(message)

  const handleMessage = (raw: unknown) => {
    if (typeof raw !== 'string') {
      return
    }

    let message: Record<string, unknown>

    try {
      message = JSON.parse(raw)
    } catch {
      return
    }

    const type = String(message.type || '')

    if (type === 'status') {
      status = {
        ...status,
        active: true,
        viewport: {
          width: Number(message.viewportWidth || status.viewport.width),
          height: Number(message.viewportHeight || status.viewport.height)
        }
      }
      options.onStatus?.(status)

      return
    }

    if (type === 'tabs') {
      const tabs = Array.isArray(message.tabs) ? (message.tabs as SurfaceTab[]) : []
      options.onTabs?.(tabs)

      return
    }

    if (type === 'frame' && typeof message.data === 'string') {
      options.onFrame?.(message.data)
    }
  }

  const attachSocket = (url: string) => {
    const ws = createWebSocket
      ? createWebSocket(url)
      : (new WebSocket(url) as unknown as WebSocketLike)

    ws.onmessage = event => handleMessage(event.data)
    ws.onerror = () => emitError('browser stream disconnected')
    ws.onclose = () => {
      if (socket === ws) {
        socket = null
      }
    }
    socket = ws
  }

  return {
    /** Start (or reattach to) the visible surface. Idempotent per mount. */
    async open(viewport?: { height: number; width: number }): Promise<SurfaceStatus> {
      if (openedByUs) {
        return status
      }

      const result = await request<{
        active?: boolean
        available?: boolean
        cdp_url?: string
        stream_url?: string
        viewport?: { height?: number; width?: number }
      }>('browser.surface', viewport ? { viewport } : {})

      const streamUrl = String(result?.stream_url || '')
      if (!result?.available || !streamUrl) {
        throw new Error('browser surface is unavailable in this shell')
      }

      openedByUs = true
      status = {
        active: Boolean(result.active),
        cdpUrl: String(result.cdp_url || ''),
        streamUrl,
        viewport: {
          width: Number(result.viewport?.width || DEFAULT_VIEWPORT.width),
          height: Number(result.viewport?.height || DEFAULT_VIEWPORT.height)
        }
      }
      options.onStatus?.(status)
      attachSocket(streamUrl)

      return status
    },

    getStatus(): SurfaceStatus {
      return status
    },

    async input(event: SurfaceInputEvent): Promise<void> {
      try {
        await request('browser.input', { event })
      } catch (error) {
        emitError(error instanceof Error ? error.message : String(error))
      }
    },

    async act(action: string, params: Record<string, unknown> = {}): Promise<void> {
      try {
        await request('browser.act', { action, ...params })
      } catch (error) {
        emitError(error instanceof Error ? error.message : String(error))
      }
    },

    async resize(width: number, height: number): Promise<void> {
      if (width < 200 || height < 200) {
        return
      }

      status = { ...status, viewport: { width, height } }
      await this.input({ height, kind: 'resize', width })
    },

    async close(): Promise<void> {
      if (socket) {
        try {
          socket.close()
        } catch {
          // already closed
        }
        socket = null
      }

      if (!openedByUs) {
        return
      }

      openedByUs = false
      try {
        await request('browser.surface.close', {})
      } catch (error) {
        emitError(error instanceof Error ? error.message : String(error))
      }
    }
  }
}

export type SurfaceController = ReturnType<typeof createSurfaceController>
