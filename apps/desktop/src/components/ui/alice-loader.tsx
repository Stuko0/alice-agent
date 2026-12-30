import { type ComponentProps, useEffect, useRef, useState } from 'react'

import { cn } from '@/lib/utils'

import { ALICE_MOTIFS } from './alice-motifs'

const SAMPLE_COUNT = 76
const STROKE_COUNT = ALICE_MOTIFS[0].strokes.length
const PARTICLES = 18
const HOLD_MS = 600
const MORPH_MS = 760
const SEGMENT_MS = HOLD_MS + MORPH_MS
const CYCLE_MS = SEGMENT_MS * ALICE_MOTIFS.length
const ORBIT_MS = 1800
const MOTIF_BOX = 76
const VIEWBOX_CENTER = 50

interface Point {
  x: number
  y: number
}

interface AliceLoaderProps extends Omit<ComponentProps<'div'>, 'children'> {
  /** Accessible label; also used as the SVG title. */
  label?: string
}

const REDUCED_MOTION_QUERY = '(prefers-reduced-motion: reduce)'

function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(
    () => typeof window !== 'undefined' && Boolean(window.matchMedia?.(REDUCED_MOTION_QUERY).matches)
  )

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return
    }

    const query = window.matchMedia(REDUCED_MOTION_QUERY)
    const onChange = () => setReduced(query.matches)

    onChange()
    query.addEventListener?.('change', onChange)

    return () => query.removeEventListener?.('change', onChange)
  }, [])

  return reduced
}

function samplePath(path: SVGPathElement, count: number): Point[] {
  if (typeof path.getTotalLength !== 'function' || typeof path.getPointAtLength !== 'function') {
    return []
  }

  const total = path.getTotalLength()

  if (!Number.isFinite(total) || total <= 0) {
    return []
  }

  const points: Point[] = []

  for (let index = 0; index < count; index += 1) {
    const point = path.getPointAtLength((index / (count - 1)) * total)
    points.push({ x: point.x, y: point.y })
  }

  return points
}

/** Centre every stroke of one motif in the same box so morphs keep scale. */
function normalizeStrokes(strokes: Point[][]): Point[][] {
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity

  for (const stroke of strokes) {
    for (const point of stroke) {
      minX = Math.min(minX, point.x)
      minY = Math.min(minY, point.y)
      maxX = Math.max(maxX, point.x)
      maxY = Math.max(maxY, point.y)
    }
  }

  if (!Number.isFinite(minX) || !Number.isFinite(minY)) {
    return strokes
  }

  const width = Math.max(maxX - minX, 1)
  const height = Math.max(maxY - minY, 1)
  const scale = MOTIF_BOX / Math.max(width, height)
  const centerX = (minX + maxX) / 2
  const centerY = (minY + maxY) / 2

  return strokes.map(stroke =>
    stroke.map(point => ({
      x: VIEWBOX_CENTER + (point.x - centerX) * scale,
      y: VIEWBOX_CENTER + (point.y - centerY) * scale
    }))
  )
}

/** Rotate/reverse `target` to line its points up with `source`'s start. */
function align(source: Point[], target: Point[]): Point[] {
  if (source.length === 0 || target.length !== source.length) {
    return target
  }

  const step = Math.max(1, Math.floor(target.length / 24))
  let best = target
  let bestScore = Infinity

  for (const reverse of [false, true]) {
    const ordered = reverse ? [...target].reverse() : target

    for (let offset = 0; offset < ordered.length; offset += step) {
      let score = 0

      for (let index = 0; index < source.length; index += 1) {
        const candidate = ordered[(index + offset) % ordered.length]
        const dx = source[index].x - candidate.x
        const dy = source[index].y - candidate.y
        score += dx * dx + dy * dy

        if (score >= bestScore) {
          break
        }
      }

      if (score < bestScore) {
        bestScore = score
        best = ordered.slice(offset).concat(ordered.slice(0, offset))
      }
    }
  }

  return best
}

function easeInOutCubic(value: number): number {
  return value < 0.5 ? 4 * value * value * value : 1 - (-2 * value + 2) ** 3 / 2
}

function interpolate(from: Point[], to: Point[], progress: number): Point[] {
  const amount = easeInOutCubic(Math.min(1, Math.max(0, progress)))

  return from.map((point, index) => {
    const target = to[index] ?? point

    return {
      x: point.x + (target.x - point.x) * amount,
      y: point.y + (target.y - point.y) * amount
    }
  })
}

function pathData(points: Point[], closed: boolean): string {
  if (points.length === 0) {
    return ''
  }

  return `${points.map((point, index) => `${index === 0 ? 'M' : 'L'} ${point.x.toFixed(2)} ${point.y.toFixed(2)}`).join(' ')}${
    closed ? ' Z' : ''
  }`
}

interface Frame {
  motif: number
  strokes: Point[][]
}

interface Frames {
  aligned: Point[][][]
  closed: boolean[][]
  motifs: Point[][][]
}

function frameFor(frames: Frames, elapsed: number): Frame {
  const segment = Math.floor(elapsed / SEGMENT_MS) % frames.motifs.length
  const local = elapsed % SEGMENT_MS
  const current = frames.motifs[segment]

  if (local < HOLD_MS) {
    return { motif: segment, strokes: current }
  }

  const progress = (local - HOLD_MS) / MORPH_MS

  return {
    motif: segment,
    strokes: current.map((stroke, index) => interpolate(stroke, frames.aligned[segment][index], progress))
  }
}

export function AliceLoader({ className, label = 'Loading', role = 'status', ...props }: AliceLoaderProps) {
  const reducedMotion = usePrefersReducedMotion()

  const motifRefs = useRef<Array<Array<SVGPathElement | null>>>(
    ALICE_MOTIFS.map(() => Array.from({ length: STROKE_COUNT }, () => null))
  )

  const strokeRefs = useRef<Array<SVGPathElement | null>>([])
  const glowRef = useRef<SVGPathElement | null>(null)
  const particleRefs = useRef<Array<SVGCircleElement | null>>([])
  const framesRef = useRef<Frames | null>(null)
  const [fallback, setFallback] = useState(false)
  const [fallbackIndex, setFallbackIndex] = useState(0)

  useEffect(() => {
    if (typeof window === 'undefined') {
      return
    }

    try {
      const sampled: Point[][][] = motifRefs.current.map(strokes =>
        normalizeStrokes(strokes.map(node => (node ? samplePath(node, SAMPLE_COUNT) : [])))
      )

      if (
        sampled.some(strokes => strokes.length !== STROKE_COUNT) ||
        sampled.some(strokes => strokes.some(points => points.length !== SAMPLE_COUNT))
      ) {
        setFallback(true)

        return
      }

      framesRef.current = {
        aligned: sampled.map((strokes, index) =>
          strokes.map((points, strokeIndex) => align(points, sampled[(index + 1) % sampled.length][strokeIndex]))
        ),
        closed: ALICE_MOTIFS.map(motif => motif.strokes.map(stroke => stroke.trim().endsWith('Z'))),
        motifs: sampled
      }
      setFallback(false)
    } catch {
      setFallback(true)
    }
  }, [])

  useEffect(() => {
    if (reducedMotion || fallback) {
      return
    }

    const frames = framesRef.current

    if (!frames) {
      return
    }

    let animationFrame = 0
    const startedAt = performance.now()

    const paint = (now: number) => {
      const elapsed = now - startedAt
      const frame = frameFor(frames, elapsed)
      const closed = frames.closed[frame.motif]

      frame.strokes.forEach((points, index) => {
        strokeRefs.current[index]?.setAttribute('d', pathData(points, closed[index]))
      })
      glowRef.current?.setAttribute('d', pathData(frame.strokes[0] ?? [], closed[0] ?? false))
      strokeRefs.current[0]?.setAttribute('data-motif', ALICE_MOTIFS[frame.motif]?.name ?? '')

      const head = (elapsed / ORBIT_MS) % 1
      const orbit = frame.strokes[0] ?? []

      particleRefs.current.forEach((node, index) => {
        if (!node || orbit.length === 0) {
          return
        }

        const tail = (index * 2) / orbit.length
        const progress = ((head - tail) % 1 + 1) % 1
        const point = orbit[Math.floor(progress * orbit.length) % orbit.length]
        const fade = (1 - index / PARTICLES) ** 1.4

        node.setAttribute('cx', point.x.toFixed(2))
        node.setAttribute('cy', point.y.toFixed(2))
        node.setAttribute('r', (0.6 + fade * 2.0).toFixed(2))
        node.setAttribute('opacity', (0.04 + fade * 0.7).toFixed(3))
      })

      animationFrame = window.requestAnimationFrame(paint)
    }

    paint(performance.now())

    return () => window.cancelAnimationFrame(animationFrame)
  }, [fallback, reducedMotion])

  useEffect(() => {
    if (!fallback || reducedMotion) {
      return
    }

    const timer = window.setInterval(
      () => setFallbackIndex(index => (index + 1) % ALICE_MOTIFS.length),
      CYCLE_MS / ALICE_MOTIFS.length
    )

    return () => window.clearInterval(timer)
  }, [fallback, reducedMotion])

  const staticMotif = ALICE_MOTIFS[reducedMotion ? ALICE_MOTIFS.length - 1 : fallbackIndex]

  return (
    <div
      {...props}
      aria-label={props['aria-label'] ?? label}
      className={cn('inline-grid size-10 place-items-center text-primary', className)}
      data-slot="alice-loader"
      role={role}
    >
      <svg aria-hidden="true" className="size-full overflow-visible" fill="none" viewBox="0 0 100 100">
        <g style={{ visibility: 'hidden' }} suppressHydrationWarning>
          {ALICE_MOTIFS.map((motif, motifIndex) => (
            <g key={motif.name}>
              {motif.strokes.map((stroke, strokeIndex) => (
                <path
                  d={stroke}
                  key={`${motif.name}-${strokeIndex}`}
                  ref={node => {
                    motifRefs.current[motifIndex][strokeIndex] = node
                  }}
                />
              ))}
            </g>
          ))}
        </g>

        {reducedMotion || fallback ? (
          <g data-slot="alice-loader-static">
            {staticMotif.strokes.map((stroke, index) => (
              <path
                d={stroke}
                key={`${staticMotif.name}-${index}`}
                opacity={index === 0 ? 0.9 : 0.62}
                stroke="currentColor"
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={index === 0 ? 3.8 : 1.35}
              />
            ))}
          </g>
        ) : (
          <g>
            <path
              opacity="0.12"
              ref={glowRef}
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={9}
            />
            {Array.from({ length: STROKE_COUNT }, (_, index) => (
              <path
                key={`alice-stroke-${index}`}
                opacity={index === 0 ? 1 : 0.68}
                ref={node => {
                  strokeRefs.current[index] = node
                }}
                stroke="currentColor"
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={index === 0 ? 3.8 : 1.35}
              />
            ))}
            {Array.from({ length: PARTICLES }, (_, index) => (
              <circle
                fill="currentColor"
                key={`alice-particle-${index}`}
                ref={node => {
                  particleRefs.current[index] = node
                }}
              />
            ))}
          </g>
        )}
      </svg>
    </div>
  )
}
