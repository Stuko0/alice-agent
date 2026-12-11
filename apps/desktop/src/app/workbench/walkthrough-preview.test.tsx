import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { WalkthroughPreview } from './walkthrough-preview'

vi.mock('@/lib/desktop-fs', () => ({
  readDesktopFileText: vi.fn(async () => ({
    binary: false,
    language: 'markdown',
    path: '/work/.alice/walkthroughs/add-auth.md',
    text: `# Add authentication walkthrough

The login flow now uses the new session store.

## What changed
Added the session store and the login route.

## Verification
\`npm test\` passed.

## Next steps
Add the password reset flow.
`
  }))
}))

afterEach(cleanup)

describe('WalkthroughPreview', () => {
  it('renders the walkthrough badge, summary and numbered sections', async () => {
    render(<WalkthroughPreview path="/work/.alice/walkthroughs/add-auth.md" />)

    await waitFor(() => expect(screen.getByText('Walkthrough')).toBeTruthy())
    expect(screen.getByText('Add authentication walkthrough')).toBeTruthy()
    expect(screen.getByText('The login flow now uses the new session store.')).toBeTruthy()
    expect(screen.getByText('What changed')).toBeTruthy()
    expect(screen.getByText('Verification')).toBeTruthy()
    expect(screen.getByText('Next steps')).toBeTruthy()
  })
})
