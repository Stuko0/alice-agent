import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AliceLoader } from './alice-loader'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('AliceLoader', () => {
  it('renders an accessible status container', () => {
    render(<AliceLoader label="Falling" />)

    expect(screen.getByRole('status', { name: 'Falling' })).toBeTruthy()
  })

  it('falls back to the static motif when SVG geometry is unavailable', async () => {
    // jsdom has no SVGGeometryElement implementation, so this is the same
    // path a WebView without getTotalLength/getPointAtLength takes.
    const { container } = render(<AliceLoader label="Falling" />)

    await waitFor(() => expect(container.querySelector('[data-slot="alice-loader-static"]')).toBeTruthy())
  })

  it('freezes on the rose when reduced motion is requested', async () => {
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: vi.fn().mockReturnValue({
        addEventListener: vi.fn(),
        matches: true,
        media: '(prefers-reduced-motion: reduce)',
        onchange: null,
        removeEventListener: vi.fn()
      })
    })

    const { container } = render(<AliceLoader label="Falling" />)

    await waitFor(() => expect(container.querySelector('[data-slot="alice-loader-static"]')).toBeTruthy())
  })
})
