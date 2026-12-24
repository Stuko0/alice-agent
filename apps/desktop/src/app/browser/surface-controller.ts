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
  streamPort?: number
  streamUrl: string
  viewport: { height: number; width: number }
}

export type SurfaceRequest = <T>(
  method: string,
  params?: Record<string, unknown>,
  timeoutMs?: number
) => Promise<T>

export interface SurfaceCallbacks {
  onError?: (message: string) => void
  /** Stream socket opened / closed (diagnostics; the panel logs these). */
  onStreamOpen?: () => void
  onStreamClosed?: () => void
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
  let closedByUs = false
  let recovering = false
  // Last page the panel asked the engine to load, replayed after a reconnect
  // (a recreated surface starts on about:blank).
  let lastUrl = ''

  let recover: () => Promise<void> = async () => {}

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
    ws.onerror = () => emitError('browser stream disconnected — reconnecting…')

    ws.onclose = () => {
      if (socket === ws) {
        socket = null
      }

      void recover()
    }

    socket = ws
  }

  const reconnect = () => {
    if (!status.streamUrl) {
      return
    }

    try {
      socket?.close()
    } catch {
      // already closed
    }

    socket = null
    attachSocket(status.streamUrl)
  }

  const start = async (viewport?: { height: number; width: number }): Promise<SurfaceStatus> => {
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
      streamPort: Number((result as { stream_port?: number }).stream_port || 0),
      streamUrl,
      viewport: {
        width: Number(result.viewport?.width || DEFAULT_VIEWPORT.width),
        height: Number(result.viewport?.height || DEFAULT_VIEWPORT.height)
      }
    }
    options.onStatus?.(status)
    attachSocket(streamUrl)

    return status
  }

  // The stream can die on its own (the backend reaped the surface, the browser
  // crashed). Rebuild it instead of leaving a canvas that never paints again.
  recover = async () => {
    if (closedByUs || recovering) {
      return
    }

    recovering = true

    try {
      await new Promise(resolve => setTimeout(resolve, 1200))
      openedByUs = false
      await start(status.viewport)

      if (lastUrl) {
        await request('browser.act', { action: 'navigate', url: lastUrl })
      }

      emitError('')
    } catch (error) {
      emitError(error instanceof Error ? error.message : String(error))
    } finally {
      recovering = false
    }
  }

  return {
    /** Start (or reattach to) the visible surface. Idempotent per mount. */
    async open(viewport?: { height: number; width: number }): Promise<SurfaceStatus> {
      closedByUs = false

      if (openedByUs) {
        return status
      }

      return start(viewport)
    },

    getStatus(): SurfaceStatus {
      return status
    },

    /** Rebuild the surface after extensions/profile changes. */
    async restart(): Promise<SurfaceStatus> {
      closedByUs = true

      try {
        socket?.close()
      } catch {
        // already closed
      }

      socket = null
      await request('browser.act', { action: 'extensions_restart' })
      openedByUs = false
      closedByUs = false

      return start(status.viewport)
    },

    /**
     * Re-subscribe to the screencast.
     *
     * agent-browser's stream emits a frame when a subscriber attaches (and on
     * visual changes afterwards). A navigation done through `browser.act` goes
     * to the browser but not through the subscription, so the pane kept the
     * previous page until the socket happened to reconnect. Re-attaching right
     * after a navigate is what paints the new page.
     */
    reconnectStream(): void {
      if (!status.streamUrl) {
        return
      }

      try {
        socket?.close()
      } catch {
        // already closed
      }

      socket = null
      attachSocket(status.streamUrl)
    },

    async input(event: SurfaceInputEvent): Promise<void> {
      try {
        await request('browser.input', { event })
      } catch (error) {
        emitError(error instanceof Error ? error.message : String(error))
      }
    },

    async act(action: string, params: Record<string, unknown> = {}): Promise<unknown> {
      try {
        if (action === 'navigate' && typeof params.url === 'string') {
          lastUrl = params.url
        }

        // Navigation can legitimately take longer than the gateway's 30s
        // default (cold agent-browser, slow site). Give it the same budget as
        // the backend's open retry instead of turning a slow load into a
        // "request timed out: browser.act" toast with a blank pane.
        const result = await request(
          'browser.act',
          { action, ...params },
          action === 'navigate' ? 120_000 : undefined
        )

        if (action === 'navigate') {
          // The browser moved; the screencast needs a fresh subscriber to emit
          // the new page.
          reconnect()
        }

        return result
      } catch (error) {
        emitError(error instanceof Error ? error.message : String(error))

        return undefined
      }
    },

    /**
     * Periodic liveness check.
     *
     * agent-browser can restart its screencast on a new port; the panel's
     * existing upstream then stays silent forever (blank white canvas). Ask the
     * gateway for the current surface, which refreshes the cached upstream, and
     * reattach the stream when the port changed.
     */
    async healthCheck(): Promise<void> {
      try {
        // Status only: no subprocesses, no viewport re-apply. `browser.surface`
        // used to be called here every 10s and shelled out to agent-browser.
        const result = await request<{ active?: boolean; stream_port?: number }>(
          'browser.surface.status',
          {}
        )

        const streamPort = Number(result?.stream_port || 0)

        if (result?.active && streamPort && streamPort !== status.streamPort) {
          // The proxy stream URL is stable; only the upstream port moves.
          status = { ...status, streamPort }
          reconnect()
        }
      } catch {
        // A transient status probe must not replace the page error state.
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
      closedByUs = true

      if (socket) {
        try {
          socket.close()
        } catch {
          // already closed
        }

        socket = null
      }

      // Deliberately do NOT call browser.surface.close here. Unmounting the
      // Browser tab (or switching sessions) used to kill the shared Chromium
      // mid-task via `close --all`. The backend keeps the surface alive and
      // the inactivity reaper / app shutdown owns its lifetime.
      openedByUs = false
    }
  }
}

export type SurfaceController = ReturnType<typeof createSurfaceController>
