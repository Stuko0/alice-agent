/**
 * Automated interaction-sampling capture for the real Wails/WebKitGTK shell.
 *
 * Activated by `ALICE_PERF_CAPTURE_FILE` (injected as
 * `window.__ALICE_PERF_AUTO__` by main.go OnDomReady). Drives real contentEditable
 * keystrokes, measures commit + next paint via rAF, and writes the resulting
 * samples via the Go `PerfCapture.Write` binding.
 */

import { enableInteractionTelemetryCapture } from './interaction-telemetry'

const REPS = 20
const COMPOSER_SELECTOR = '[data-slot="composer-rich-input"]'

function waitFor(selector: string, timeoutMs = 10_000): Promise<HTMLElement | null> {
  const started = Date.now()

  return new Promise(resolve => {
    const tick = () => {
      const el = document.querySelector<HTMLElement>(selector)

      if (el) {
        resolve(el)
      } else if (Date.now() - started >= timeoutMs) {
        resolve(null)
      } else {
        window.setTimeout(tick, 100)
      }
    }

    tick()
  })
}

const nextPaint = (startedAt: number): Promise<number> =>
  new Promise(resolve => {
    requestAnimationFrame(() => resolve(Number((performance.now() - startedAt).toFixed(2))))
  })

const sleep = (ms: number) => new Promise(resolve => window.setTimeout(resolve, ms))

export async function runAutomatedPerfCapture(): Promise<void> {
  enableInteractionTelemetryCapture()
  const composer = await waitFor(COMPOSER_SELECTOR)

  const writeBinding = (window as unknown as {
    go?: { main?: { PerfCapture?: { Write?: (raw: string) => Promise<void> } } }
  }).go?.main?.PerfCapture?.Write

  if (!composer) {
    await writeBinding?.(JSON.stringify({ samples: [], longTasks: [], version: 1, debug: 'composer not found' }))

    return
  }

  const longTasks: number[] = []
  let observer: PerformanceObserver | null = null

  try {
    observer = new PerformanceObserver(list => {
      for (const entry of list.getEntries()) {
        longTasks.push(Math.round(entry.duration))
      }
    })
    observer.observe({ entryTypes: ['longtask'] })
  } catch {
    // PerformanceObserver longtask is optional on some WebKit builds.
  }

  const samples: Array<{ at: number; ms: number; name: string; paintMs: number | null }> = []

  // Warm up once so font/token caches and first-input cost do not skew p95.
  composer.focus()
  document.execCommand('insertText', false, 'a')
  await nextPaint(performance.now())
  document.execCommand('delete')

  for (let i = 0; i < REPS; i += 1) {
    composer.focus()
    const startedAt = performance.now()
    document.execCommand('insertText', false, 'a')
    const commitMs = Number((performance.now() - startedAt).toFixed(2))
    const paintMs = await nextPaint(startedAt)

    samples.push({
      at: Date.now(),
      ms: commitMs,
      name: 'composer-keystroke',
      paintMs
    })

    document.execCommand('delete')
    await sleep(30)
  }

  observer?.disconnect()

  const payload = JSON.stringify({
    samples,
    longTasks,
    version: 1,
    debug: { wails: Boolean((window as unknown as { wails?: unknown }).wails), binding: Boolean(writeBinding) }
  })

  ;(window as unknown as { __ALICE_PERF_CAPTURE_JSON__?: string }).__ALICE_PERF_CAPTURE_JSON__ = payload

  try {
    await writeBinding?.(payload)
  } catch {
    // Capture stays available on window even if the Go binding is unavailable.
  }
}
