import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { setActiveSessionId } from '@/store/session'

import { PlanPreview } from './plan-preview'

const PLAN = `# Add authentication

Intro paragraph.

- [ ] Add the model
- [ ] Add the migration

## Choose a store

- ( ) SQLite
- ( ) Postgres
`

vi.mock('@/lib/desktop-fs', () => ({
  readDesktopFileText: vi.fn(async () => ({
    binary: false,
    language: 'markdown',
    path: '/work/.alice/plans/2026-01-02_1200-add-auth.md',
    text: PLAN
  }))
}))

describe('PlanPreview', () => {
  beforeEach(() => {
    setActiveSessionId('session-1')
    window.localStorage.clear()
  })

  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })

  it('sends checked steps and comments, then switches the primary action to Replan', async () => {
    const requestGateway = vi.fn(async () => ({ ok: true }))

    render(
      <PlanPreview
        path="/work/.alice/plans/2026-01-02_1200-add-auth.md"
        requestGateway={requestGateway as never}
      />
    )

    await waitFor(() => expect(screen.getByRole('button', { name: /accept plan/i })).toBeTruthy())

    const checkboxes = screen.getAllByRole('checkbox')

    fireEvent.click(checkboxes[0])

    fireEvent.click(screen.getByRole('button', { name: /accept plan/i }))

    await waitFor(() => expect(requestGateway).toHaveBeenCalledTimes(1))
    const [, params] = requestGateway.mock.calls[0] as unknown as [string, { text: string }]

    expect(params.text).toContain('Plan approved:')
    expect(params.text).toContain('Checked steps:')
    expect(params.text).toContain('Add the model')

    await waitFor(() => expect(screen.getByRole('button', { name: /replan/i })).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: /replan/i }))

    await waitFor(() => expect(requestGateway).toHaveBeenCalledTimes(2))
    const [, replanParams] = requestGateway.mock.calls[1] as unknown as [string, { text: string }]

    expect(replanParams.text).toContain('Replan request:')
  })
})
