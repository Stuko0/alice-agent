import { describe, expect, it } from 'vitest'

import { buildColorReplacements, collectThemeColors, dimHexColor } from './shiki-dim'

describe('dimHexColor', () => {
  it('pulls saturation and brightness back on a 6-digit hex', () => {
    const out = dimHexColor('#6cb6ff')

    expect(out).toMatch(/^#[0-9a-f]{6}$/)
    expect(out).not.toBe('#6cb6ff')
  })

  it('expands short hex and preserves alpha', () => {
    expect(dimHexColor('#fff')).toMatch(/^#[0-9a-f]{6}$/)
    expect(dimHexColor('#57ab5a40')).toMatch(/^#[0-9a-f]{6}40$/)
  })

  it('ignores non-hex colors', () => {
    expect(dimHexColor('transparent')).toBeNull()
    expect(dimHexColor('rgba(1,2,3,.5)')).toBeNull()
    expect(dimHexColor('#12345')).toBeNull()
  })
})

describe('theme replacements', () => {
  const theme = {
    colors: { foreground: '#adbac7', nested: ['#f47067', 'not-a-color'] },
    tokenColors: [
      { settings: { foreground: '#768390' } },
      { settings: { background: '#22272e' } }
    ]
  }

  it('collects palette, array values and token settings', () => {
    expect([...collectThemeColors(theme)].sort()).toEqual([
      '#22272e',
      '#768390',
      '#adbac7',
      '#f47067',
      'not-a-color'
    ])
  })

  it('maps every hex color to its dimmed variant', () => {
    const replacements = buildColorReplacements(theme)

    expect(Object.keys(replacements).sort()).toEqual(['#22272e', '#768390', '#adbac7', '#f47067'])
    expect(replacements['not-a-color']).toBeUndefined()
  })
})
