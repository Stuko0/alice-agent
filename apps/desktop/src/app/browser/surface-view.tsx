import { useEffect, useRef, useState } from 'react'

import { useGatewayRequest } from '@/app/gateway/hooks/use-gateway-request'
import { recordSurfaceFrame } from '@/lib/interaction-telemetry'
import { cn } from '@/lib/utils'

import { createSurfaceController, type SurfaceController, type SurfaceInputEvent } from './surface-controller'

/** Keys the agent needs as real key events; everything printable goes as text. */
const SPECIAL_KEYS = new Set([
  'Backspace',
  'Delete',
  'Enter',
  'Escape',
  'Home',
  'End',
  'PageUp',
  'PageDown',
  'Tab',
  'ArrowLeft',
  'ArrowRight',
  'ArrowUp',
  'ArrowDown'
])

export interface SurfaceBrowserViewProps {
  /** Filled by this component so the pane's chrome can drive the surface. */
  controllerRef: React.MutableRefObject<SurfaceController | null>
  onReady?: (ready: boolean) => void
  onTitle?: (title: string) => void
  /** Called with the surface's URL/title as the stream reports them. */
  onUrl?: (url: string, title: string) => void
  /** Surfaced so the pane can explain a failed start instead of going blank. */
  onError?: (message: string) => void
  /** Fall back to the legacy native/iframe pane when the surface cannot start. */
  onUnavailable?: () => void
  /** Pick a page element instead of clicking it. */
  inspectMode?: boolean
  onInspect?: (point: { x: number; y: number }) => void
  visible: boolean
}

/**
 * The visible half of the desktop browser surface.
 *
 * Streams the Chromium that every `browser_*` tool drives, so the user sees the
 * agent's real page (cookies, clicks and all). Input is forwarded through CDP
 * by the controller; the screencast itself is output-only.
 */
/** Renderer-side diagnostics: appended to the shell's debug log. */
function debugLog(message: string): void {
  try {
    ;(window as unknown as { go?: { main?: { App?: { WriteFrontendLog?: (msg: string) => void } } } })
      .go?.main?.App?.WriteFrontendLog?.(`[browser] ${message}`)
  } catch {
    // Diagnostics only.
  }
}

export function SurfaceBrowserView({
  controllerRef,
  inspectMode = false,
  onError,
  onInspect,
  onReady,
  onTitle,
  onUnavailable,
  onUrl,
  visible
}: SurfaceBrowserViewProps) {
  const { requestGateway } = useGatewayRequest()
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  // The first frame is the only proof the surface is actually painting; the
  // tab metadata can arrive while the screencast is still blank. Tracked as a
  // boolean so 60fps frames never re-render the pane.
  const [painted, setPainted] = useState(false)
  const paintedRef = useRef(false)
  // Latest undrawn frame + whether one is being decoded. Frames arrive faster
  // than WebKitGTK can decode them; without this the Image decodes queue up and
  // both latency and memory grow without bound.
  const pendingFrameRef = useRef<string | null>(null)
  const frameRafRef = useRef(0)
  const decodingRef = useRef(false)
  const [engineUrl, setEngineUrl] = useState('')
  const viewportRef = useRef({ height: 800, width: 1280 })
  const lastSurfaceSizeRef = useRef<{ height: number; width: number } | null>(null)
  const callbacksRef = useRef({ onError, onTitle, onUrl, onUnavailable })

  callbacksRef.current = { onError, onTitle, onUrl, onUnavailable }

  useEffect(() => {
    let cancelled = false

    // Paint at most one frame per animation frame, and only the newest one:
    // dropping intermediate frames keeps the surface live under load instead
    // of falling behind.
    const paintFrame = async (base64: string) => {
      const canvas = canvasRef.current
      const ctx = canvas?.getContext('2d')

      try {
        if (!canvas || !ctx) {
          return
        }

        if (typeof createImageBitmap === 'function') {
          const binary = atob(base64)
          const bytes = new Uint8Array(binary.length)

          for (let index = 0; index < binary.length; index += 1) {
            bytes[index] = binary.charCodeAt(index)
          }

          const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }))

          if (canvas.width !== bitmap.width) {
            canvas.width = bitmap.width
          }

          if (canvas.height !== bitmap.height) {
            canvas.height = bitmap.height
          }

          ctx.drawImage(bitmap, 0, 0)
          bitmap.close()
          recordSurfaceFrame('painted')

          return
        }

        await new Promise<void>(resolve => {
          const image = new Image()

          image.onload = () => {
            if (canvas.width !== image.width) {
              canvas.width = image.width
            }

            if (canvas.height !== image.height) {
              canvas.height = image.height
            }

            ctx.drawImage(image, 0, 0)
            recordSurfaceFrame('painted')
            resolve()
          }

          image.onerror = () => resolve()
          image.src = `data:image/jpeg;base64,${base64}`
        })
      } finally {
        decodingRef.current = false
        scheduleFramePaint()
      }
    }

    const scheduleFramePaint = () => {
      if (frameRafRef.current || decodingRef.current || pendingFrameRef.current === null) {
        return
      }

      frameRafRef.current = window.requestAnimationFrame(() => {
        frameRafRef.current = 0
        const frame = pendingFrameRef.current

        pendingFrameRef.current = null

        if (frame === null) {
          return
        }

        decodingRef.current = true
        void paintFrame(frame)
      })
    }

    const controller = createSurfaceController({
      onError: message => {
        debugLog(`error ${message}`)
        setError(message)
        callbacksRef.current.onError?.(message)
      },
      onFrame: base64 => {
        // Log the first frame only: at 60fps a per-frame write would hammer the
        // debug log (and the disk) for no information.
        if (!paintedRef.current) {
          paintedRef.current = true
          debugLog(`first frame ${base64.length}`)
          setPainted(true)
        }

        recordSurfaceFrame('received')

        if (pendingFrameRef.current !== null) {
          // The previous frame was never painted: decoding can't keep up, so
          // it is dropped in favour of the newer one.
          recordSurfaceFrame('dropped')
        }

        pendingFrameRef.current = base64
        scheduleFramePaint()
      },
      onStatus: status => {
        viewportRef.current = status.viewport
        debugLog(`status ${status.streamUrl} ${status.viewport.width}x${status.viewport.height}`)
      },
      onStreamClosed: () => debugLog('stream closed'),
      onStreamOpen: () => debugLog('stream open'),
      onTabs: tabs => {
        const active = tabs.find(tab => tab.active)

        setEngineUrl(active?.url || '')
        debugLog(`tabs ${tabs.map(tab => `${tab.active ? '*' : ''}${tab.url || 'blank'}`).join(' ')}`)

        if (active?.url && active.url !== 'about:blank') {
          callbacksRef.current.onUrl?.(active.url, active.title || '')
        }

        if (active?.title) {
          callbacksRef.current.onTitle?.(active.title)
        }
      },
      request: requestGateway
    })

    controllerRef.current = controller
    controller
      .open({ height: 800, width: 1280 })
      .then(() => {
        if (cancelled) {
          return
        }

        setReady(true)
        setError('')
        onReady?.(true)

      })
      .catch((err: unknown) => {
        if (cancelled) {
          return
        }

        const message = err instanceof Error ? err.message : String(err)

        setError(message)
        callbacksRef.current.onError?.(message)

        // A daemon/socket start failure is recoverable: keep the surface branch
        // mounted so the pane can show its error card and Retry. Only a shell
        // with no gateway surface at all falls back to the plain embed.
        if (/unavailable in this shell/i.test(message)) {
          callbacksRef.current.onUnavailable?.()
        }
      })

    return () => {
      cancelled = true
      controllerRef.current = null
      pendingFrameRef.current = null

      if (frameRafRef.current) {
        window.cancelAnimationFrame(frameRafRef.current)
        frameRafRef.current = 0
      }

      onReady?.(false)
      void controller.close()
    }
    // Mount-only: the controller owns its own lifecycle. Re-running on prop
    // changes would tear the browser down mid-session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Keep the stream's viewport close to the pane so coordinates map 1:1.
  useEffect(() => {
    if (!ready || !visible) {
      return
    }

    const host = canvasRef.current?.parentElement

    if (!host) {
      return
    }

    let timer = 0

    const sync = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        const rect = host.getBoundingClientRect()

        if (rect.width > 200 && rect.height > 200) {
          const width = Math.round(rect.width)
          const height = Math.round(rect.height)
          // Re-applying the viewport re-encodes the whole screencast, so only
          // send a real change (drag pauses used to resend the same size).
          const last = lastSurfaceSizeRef.current

          if (last && last.width === width && last.height === height) {
            return
          }

          lastSurfaceSizeRef.current = { height, width }
          void controllerRef.current?.resize(width, height)
        }
      }, 250)
    }

    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(sync)

    observer?.observe(host)
    sync()

    return () => {
      window.clearTimeout(timer)
      observer?.disconnect()
    }
  }, [controllerRef, ready, visible])

  // A restarted screencast changes its upstream port and the old socket goes
  // silent; the panel must notice and reattach instead of staying white.
  useEffect(() => {
    if (!ready || !visible) {
      return
    }

    const check = () => void controllerRef.current?.healthCheck()

    const timer = window.setInterval(() => {
      if (!document.hidden) {check()}
    }, 10_000)

    const onVisible = () => {
      if (document.visibilityState === 'visible') {check()}
    }

    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('focus', check)

    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('focus', check)
    }
  }, [controllerRef, ready, visible])

  const toViewport = (event: { clientX: number; clientY: number }) => {
    const canvas = canvasRef.current

    if (!canvas) {
      return null
    }

    const rect = canvas.getBoundingClientRect()
    const scaleX = (viewportRef.current.width || 1280) / (rect.width || 1)
    const scaleY = (viewportRef.current.height || 800) / (rect.height || 1)

    return {
      x: Math.round((event.clientX - rect.left) * scaleX),
      y: Math.round((event.clientY - rect.top) * scaleY)
    }
  }

  const send = (event: SurfaceInputEvent) => {
    void controllerRef.current?.input(event)
  }

  return (
    <div className="relative size-full overflow-hidden bg-white">
      <canvas
        aria-label="Alice browser"
        className={cn('size-full cursor-default outline-none', !visible && 'invisible')}
        onKeyDown={event => {
          if (event.metaKey || event.ctrlKey || event.altKey) {
            return
          }

          if (SPECIAL_KEYS.has(event.key)) {
            event.preventDefault()
            send({ key: event.key, kind: 'key' })

            return
          }

          if (event.key.length === 1) {
            event.preventDefault()
            send({ kind: 'text', text: event.key })
          }
        }}
        onMouseDown={event => {
          const point = toViewport(event)

          if (!point) {return}

          if (inspectMode) {
            event.preventDefault()
            onInspect?.(point)

            return
          }

          send({ button: 'left', clicks: 1, kind: 'click', ...point })
        }}
        onPaste={event => {
          const text = event.clipboardData?.getData('text')

          if (text) {
            event.preventDefault()
            send({ kind: 'text', text })
          }
        }}
        onWheel={event => {
          event.preventDefault()
          const point = toViewport(event)
          send({
            dx: event.deltaX,
            dy: event.deltaY,
            kind: 'wheel',
            ...(point || { x: 0, y: 0 })
          })
        }}
        ref={canvasRef}
        tabIndex={0}
      />
      {!ready && !error ? (
        <p className="pointer-events-none absolute inset-0 grid place-items-center text-[0.75rem] text-(--ui-text-tertiary)">
          Starting Alice's browser…
        </p>
      ) : null}
      {error ? (
        <p className="absolute inset-x-0 bottom-2 mx-auto max-w-sm rounded-sm bg-(--ui-bg-tertiary) px-2 py-1 text-center text-[0.7rem] text-(--ui-text-tertiary)">
          {error}
        </p>
      ) : null}
      {ready && !painted && !error ? (
        // Connected but painting nothing: say which address the engine is on
        // instead of leaving a white rectangle with no explanation.
        <p className="pointer-events-none absolute inset-x-0 bottom-2 mx-auto max-w-sm rounded-sm bg-(--ui-bg-tertiary) px-2 py-1 text-center text-[0.7rem] text-(--ui-text-tertiary)">
          Connected, waiting for the first frame — engine: {engineUrl || 'about:blank'}
        </p>
      ) : null}
    </div>
  )
}
