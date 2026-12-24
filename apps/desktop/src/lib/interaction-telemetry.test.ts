import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  INTERACTION_SAMPLE_LIMIT,
  clearInteractionSamples,
  clearSurfaceFrameStats,
  exportInteractionSamplesJson,
  recordSurfaceFrame,
  surfaceFrameStats,
  disableInteractionTelemetryCapture,
  enableInteractionTelemetryCapture,
  interactionSamples,
  isInteractionTelemetryEnabled,
  recordInteraction,
  setInteractionTelemetryEnabled,
  startInteraction
} from './interaction-telemetry'

describe('interaction telemetry', () => {
  beforeEach(() => {
    setInteractionTelemetryEnabled(true)
    clearInteractionSamples()
  })

  afterEach(() => {
    disableInteractionTelemetryCapture()
    setInteractionTelemetryEnabled(true)
    clearInteractionSamples()
    vi.unstubAllEnvs()
  })

  it('records a completed interaction with a duration', () => {
    const stop = startInteraction('toggle-git')
    stop()

    const samples = interactionSamples()

    expect(samples).toHaveLength(1)
    expect(samples[0].name).toBe('toggle-git')
    expect(samples[0].ms).toBeGreaterThanOrEqual(0)
  })

  it('exposes the buffer on window for the latency harness', () => {
    recordInteraction('close-modal', 12.5)

    const stats = (window as unknown as { __aliceInteractionStats?: readonly { ms: number; name: string }[] })
      .__aliceInteractionStats

    expect(stats?.[0]).toMatchObject({ ms: 12.5, name: 'close-modal' })
  })

  it('is bounded — the buffer never grows past the limit', () => {
    for (let index = 0; index < INTERACTION_SAMPLE_LIMIT + 40; index += 1) {
      recordInteraction('switch-session', index)
    }

    const samples = interactionSamples()

    expect(samples).toHaveLength(INTERACTION_SAMPLE_LIMIT)
    // The newest sample survives, the oldest are dropped.
    expect(samples[samples.length - 1].ms).toBe(INTERACTION_SAMPLE_LIMIT + 39)
  })

  it('can be opted into from a production build (Settings → About)', () => {
    vi.stubEnv('MODE', 'production')

    expect(isInteractionTelemetryEnabled()).toBe(false)

    enableInteractionTelemetryCapture()
    expect(isInteractionTelemetryEnabled()).toBe(true)

    recordInteraction('toggle-terminal', 8)
    expect(interactionSamples()).toHaveLength(1)

    disableInteractionTelemetryCapture()
    expect(isInteractionTelemetryEnabled()).toBe(false)
  })

  it('is a no-op when telemetry is disabled (production build)', () => {
    setInteractionTelemetryEnabled(false)

    startInteraction('toggle-graph')()
    recordInteraction('toggle-graph', 99)

    expect(interactionSamples()).toHaveLength(0)
  })
})

describe('surface frame counters', () => {
  beforeEach(() => {
    setInteractionTelemetryEnabled(true)
    clearSurfaceFrameStats()
  })

  afterEach(() => {
    clearSurfaceFrameStats()
  })

  it('counts received, painted and dropped frames', () => {
    recordSurfaceFrame('received', 3)
    recordSurfaceFrame('painted', 2)
    recordSurfaceFrame('dropped')

    expect(surfaceFrameStats()).toEqual({ dropped: 1, painted: 2, received: 3 })
  })

  it('rides along in the harness capture', () => {
    recordSurfaceFrame('received', 2)

    expect(JSON.parse(exportInteractionSamplesJson()).surface).toEqual({
      dropped: 0,
      painted: 0,
      received: 2
    })
  })

  it('records nothing when telemetry is disabled', () => {
    setInteractionTelemetryEnabled(false)
    recordSurfaceFrame('received', 5)

    expect(surfaceFrameStats()).toEqual({ dropped: 0, painted: 0, received: 0 })
  })
})
