import { type ComponentProps, useEffect, useRef, useState } from 'react'

import { cn } from '@/lib/utils'

import { ALICE_MOTIFS } from './alice-motifs'

const SAMPLE_COUNT = 144
const PARTICLES = 18
const HOLD_MS = 550
const MORPH_MS = 750
const SEGMENT_MS = HOLD_MS + MORPH_MS
const CYCLE_MS = SEGMENT_MS * ALICE_MOTIFS.length
const ORBIT_MS = 1800
const MOTIF_BOX = 72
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
    const point = path.getPointAtLength((index / count) * total)
    points.push({ x: point.x, y: point.y })
  }

  return points
}

/** Centre each outline and fit it inside a shared box so morphs keep scale. */
function normalize(points: Point[]): Point[] {
  if (points.length === 0) {
    return points
  }

  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity

  for (const point of points) {
    minX = Math.min(minX, point.x)
    minY = Math.min(minY, point.y)
    maxX = Math.max(maxX, point.x)
    maxY = Math.max(maxY, point.y)
  }

  const width = Math.max(maxX - minX, 1)
  const height = Math.max(maxY - minY, 1)
  const scale = MOTIF_BOX / Math.max(width, height)
  const centerX = (minX + maxX) / 2
  const centerY = (minY + maxY) / 2

  return points.map(point => ({
    x: VIEWBOX_CENTER + (point.x - centerX) * scale,
    y: VIEWBOX_CENTER + (point.y - centerY) * scale
  }))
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

function pathData(points: Point[]): string {
  if (points.length === 0) {
    return ''
  }

  return `${points.map((point, index) => `${index === 0 ? 'M' : 'L'} ${point.x.toFixed(2)} ${point.y.toFixed(2)}`).join(' ')} Z`
}

function frameFor(motifs: Point[][], aligned: Point[][], elapsed: number) {
  const segment = Math.floor(elapsed / SEGMENT_MS) % motifs.length
  const local = elapsed % SEGMENT_MS
  const current = motifs[segment]

  if (local < HOLD_MS) {
    return { points: current, motif: segment }
  }

  return {
    points: interpolate(current, aligned[segment], (local - HOLD_MS) / MORPH_MS),
    motif: segment
  }
}

export function AliceLoader({ className, label = 'Loading', role = 'status', ...props }: AliceLoaderProps) {
  const reducedMotion = usePrefersReducedMotion()
  const motifRefs = useRef<Array<SVGPathElement | null>>([])
  const pathRef = useRef<SVGPathElement | null>(null)
  const glowRef = useRef<SVGPathElement | null>(null)
  const detailRef = useRef<SVGPathElement | null>(null)
  const particleRefs = useRef<Array<SVGCircleElement | null>>([])
  const framesRef = useRef<{ motifs: Point[][]; aligned: Point[][] } | null>(null)
  const [fallback, setFallback] = useState(false)
  const [fallbackIndex, setFallbackIndex] = useState(0)

  useEffect(() => {
    if (typeof window === 'undefined') {
      return
    }

    try {
      const sampled = motifRefs.current.map(node =>
        node ? normalize(samplePath(node, SAMPLE_COUNT)) : []
      )

      if (sampled.some(points => points.length !== SAMPLE_COUNT)) {
        setFallback(true)

        return
      }

      framesRef.current = {
        motifs: sampled,
        aligned: sampled.map((points, index) => align(points, sampled[(index + 1) % sampled.length]))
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
      const { points, motif } = frameFor(frames.motifs, frames.aligned, elapsed)
      const data = pathData(points)

      pathRef.current?.setAttribute('d', data)
      glowRef.current?.setAttribute('d', data)
      pathRef.current?.setAttribute('data-motif', ALICE_MOTIFS[motif]?.name ?? '')

      const local = elapsed % SEGMENT_MS
      const detailOpacity = local < HOLD_MS ? 0.55 : Math.max(0, 1 - (local - HOLD_MS) / MORPH_MS) * 0.55

      detailRef.current?.setAttribute('d', ALICE_MOTIFS[motif]?.detail ?? '')
      detailRef.current?.setAttribute('opacity', detailOpacity.toFixed(3))

      const head = (elapsed / ORBIT_MS) % 1

      particleRefs.current.forEach((node, index) => {
        if (!node || points.length === 0) {
          return
        }

        const tail = (index * 2) / points.length
        const progress = ((head - tail) % 1 + 1) % 1
        const point = points[Math.floor(progress * points.length) % points.length]
        const fade = (1 - index / PARTICLES) ** 1.4

        node.setAttribute('cx', point.x.toFixed(2))
        node.setAttribute('cy', point.y.toFixed(2))
        node.setAttribute('r', (0.7 + fade * 2.2).toFixed(2))
        node.setAttribute('opacity', (0.05 + fade * 0.85).toFixed(3))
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
  const staticPath = staticMotif.path
  const staticDetail = staticMotif.detail ?? ''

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
          {ALICE_MOTIFS.map((motif, index) => (
            <path
              d={motif.path}
              key={motif.name}
              ref={node => {
                motifRefs.current[index] = node
              }}
            />
          ))}
        </g>

        {reducedMotion || fallback ? (
          <g data-slot="alice-loader-static">
            {!reducedMotion && (
              <style>
                {`@keyframes alice-loader-fade { 0%, 100% { opacity: 0 } 10%, 20% { opacity: 1 } 30% { opacity: 0 } }`}
              </style>
            )}
            <path
              d={staticPath}
              opacity={reducedMotion ? 0.85 : 1}
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={4.5}
              style={
                reducedMotion
                  ? undefined
                  : {
                      animation: `alice-loader-fade ${CYCLE_MS}ms ${(fallbackIndex * CYCLE_MS) / ALICE_MOTIFS.length}ms infinite`
                    }
              }
            />
            {staticDetail && (
              <path
                d={staticDetail}
                opacity={0.55}
                stroke="currentColor"
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={1.35}
                style={
                  reducedMotion
                    ? undefined
                    : {
                        animation: `alice-loader-fade ${CYCLE_MS}ms ${(fallbackIndex * CYCLE_MS) / ALICE_MOTIFS.length}ms infinite`
                      }
                }
              />
            )}
          </g>
        ) : (
          <g>
            <path
              opacity="0.16"
              ref={glowRef}
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={11}
            />
            <path
              ref={pathRef}
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={4.5}
            />
            <path
              opacity="0.55"
              ref={detailRef}
              stroke="currentColor"
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={1.35}
            />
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
