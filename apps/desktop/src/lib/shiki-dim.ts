import githubDarkDimmed from '@shikijs/themes/github-dark-dimmed'

/**
 * Programmatic replacement for the global `.dark .shiki { filter: saturate(.82)
 * brightness(.92) }` rule.
 *
 * A CSS `filter` on every code block forces WebKit to rasterize each block into
 * its own offscreen buffer; on long transcripts that is paid again on every
 * scroll/reflow. Doing the same color math once, at theme-build time, bakes the
 * dimmed palette into the emitted token colors with zero runtime cost.
 */

export const DARK_THEME_NAME = 'github-dark-dimmed'
export const LIGHT_THEME_NAME = 'github-light-default'

interface ThemeLike {
  colors?: Record<string, unknown>
  tokenColors?: Array<{ settings?: Record<string, unknown> }>
  [key: string]: unknown
}

/**
 * Apply CSS `saturate(0.82) brightness(0.92)` to a hex color.
 *
 * Uses the same saturation matrix as the CSS filter spec, then multiplies by
 * the brightness factor. Alpha (8-digit hex) is preserved. Returns null for
 * anything that isn't a plain hex color (named colors, rgba(), …).
 */
export function dimHexColor(value: string): string | null {
  const match = /^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(value.trim())

  if (!match) {
    return null
  }

  let hex = match[1]
  let alpha = ''

  if (hex.length === 3) {
    hex = [...hex].map(channel => channel + channel).join('')
  }

  if (hex.length === 8) {
    alpha = hex.slice(6)
    hex = hex.slice(0, 6)
  }

  const r = parseInt(hex.slice(0, 2), 16)
  const g = parseInt(hex.slice(2, 4), 16)
  const b = parseInt(hex.slice(4, 6), 16)
  const s = 0.82
  const brightness = 0.92

  const clamp = (channel: number) =>
    Math.max(0, Math.min(255, Math.round(channel * brightness)))
      .toString(16)
      .padStart(2, '0')

  const out = [
    clamp((0.2126 + 0.7874 * s) * r + (0.7152 - 0.7152 * s) * g + (0.0722 - 0.0722 * s) * b),
    clamp((0.2126 - 0.2126 * s) * r + (0.7152 + 0.2848 * s) * g + (0.0722 - 0.0722 * s) * b),
    clamp((0.2126 - 0.2126 * s) * r + (0.7152 - 0.7152 * s) * g + (0.0722 + 0.9278 * s) * b)
  ].join('')

  return `#${out}${alpha}`
}

/** Every color literal a Shiki theme can emit (palette + token settings). */
export function collectThemeColors(theme: ThemeLike): Set<string> {
  const colors = new Set<string>()

  const add = (value: unknown) => {
    if (typeof value === 'string') {
      colors.add(value)
    } else if (Array.isArray(value)) {
      for (const item of value) {
        if (typeof item === 'string') {
          colors.add(item)
        }
      }
    }
  }

  for (const value of Object.values(theme.colors ?? {})) {
    add(value)
  }

  for (const token of theme.tokenColors ?? []) {
    add(token.settings?.foreground)
    add(token.settings?.background)
  }

  return colors
}

/** color → dimmed color for every hex literal in the theme. */
export function buildColorReplacements(theme: ThemeLike): Record<string, string> {
  const replacements: Record<string, string> = {}

  for (const color of collectThemeColors(theme)) {
    const dimmed = dimHexColor(color)

    if (dimmed) {
      replacements[color] = dimmed
    }
  }

  return replacements
}

export const DARK_THEME_COLOR_REPLACEMENTS = buildColorReplacements(githubDarkDimmed as ThemeLike)
