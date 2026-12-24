import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ErrorBoundary } from './error-boundary'

function Boom(): never {
  throw new Error('boom')
}

describe('ErrorBoundary', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('hands the captured component stack to the fallback', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const onError = vi.fn()

    render(
      <ErrorBoundary
        fallback={({ componentStack, error }) => (
          <div data-testid="fallback">
            {error.message}|{componentStack}
          </div>
        )}
        onError={onError}
      >
        <Boom />
      </ErrorBoundary>
    )

    expect(onError).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('fallback').textContent).toContain('boom')
    // The stack is kept in state (a packaged build loses the console), so the
    // UI can offer it for copying.
    expect(screen.getByTestId('fallback').textContent).toContain('Boom')
  })
})
