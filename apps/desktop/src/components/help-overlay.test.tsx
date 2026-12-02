import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const listHelpTopics = vi.fn()
const getHelpTask = vi.fn()
const openExternalLink = vi.fn()

vi.mock('@/alice', () => ({
  getHelpTask: (id: string) => getHelpTask(id),
  listHelpTopics: () => listHelpTopics()
}))

vi.mock('@/lib/external-link', () => ({
  openExternalLink: (url: string) => openExternalLink(url)
}))

import { HelpOverlay, resetHelpCacheForTests } from './help-overlay'

const TOPICS = [
  { id: 'alpha', title: 'Alpha topic', description: 'First', doc_url: 'https://docs/alpha' },
  { id: 'beta', title: 'Beta topic', description: 'Second', doc_url: 'https://docs/beta' },
  { id: 'gamma', title: 'Gamma topic', description: 'Third', doc_url: 'https://docs/gamma' }
]

function content(id: string, available = true) {
  return {
    id,
    title: id,
    description: '',
    markdown: available ? `## ${id} heading\n\n${id} body text` : '',
    doc_available: available,
    doc_url: `https://docs/${id}`
  }
}

describe('HelpOverlay', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    resetHelpCacheForTests()
    listHelpTopics.mockResolvedValue(TOPICS)
    getHelpTask.mockImplementation(async (id: string) => content(id))
  })

  afterEach(() => {
    cleanup()
  })

  it('prefetches topics and switching back does not refetch', async () => {
    render(<HelpOverlay onClose={() => {}} open />)

    // First topic renders.
    expect(await screen.findByText('alpha heading')).toBeTruthy()

    // Prefetch warms Beta too.
    await waitFor(() => expect(getHelpTask).toHaveBeenCalledWith('beta'))
    await waitFor(() => expect(screen.getByText('Beta topic')).toBeTruthy())

    fireEvent.click(screen.getByText('Beta topic'))
    expect(await screen.findByText('beta heading')).toBeTruthy()

    const callsAfterPrefetch = getHelpTask.mock.calls.length

    fireEvent.click(screen.getByText('Alpha topic'))
    expect(await screen.findByText('alpha heading')).toBeTruthy()

    await new Promise(resolve => setTimeout(resolve, 20))
    expect(getHelpTask).toHaveBeenCalledTimes(callsAfterPrefetch)
  })

  it('offers the docs site when the markdown is not bundled', async () => {
    getHelpTask.mockImplementation(async (id: string) => content(id, false))

    render(<HelpOverlay onClose={() => {}} open />)

    expect(await screen.findByText('Read this topic on the docs site')).toBeTruthy()

    fireEvent.click(screen.getByText('Open documentation'))
    expect(openExternalLink).toHaveBeenCalledWith('https://docs/alpha')
  })

  it('renders the selected topic even when responses arrive out of order', async () => {
    // Alpha is slow; Beta/Gamma answer first. A late Alpha response must not
    // replace the page under a different title.
    getHelpTask.mockImplementation(
      (id: string) =>
        new Promise(resolve => setTimeout(() => resolve(content(id)), id === 'alpha' ? 90 : 10))
    )

    render(<HelpOverlay onClose={() => {}} open />)

    const rail = within(screen.getByRole('complementary'))

    await rail.findByText('Beta topic')

    fireEvent.click(rail.getByText('Beta topic'))
    fireEvent.click(rail.getByText('Gamma topic'))

    expect(await screen.findByText('gamma heading')).toBeTruthy()

    // Alpha's slow response lands now — the article must still be Gamma's.
    await new Promise(resolve => setTimeout(resolve, 140))

    expect(screen.getByText('gamma heading')).toBeTruthy()
    expect(screen.queryByText('alpha heading')).toBeNull()
  })

  it('filters topics with the search box', async () => {
    render(<HelpOverlay onClose={() => {}} open />)

    const rail = within(screen.getByRole('complementary'))

    await rail.findByText('Alpha topic')
    fireEvent.change(screen.getByPlaceholderText('Search help…'), { target: { value: 'beta' } })

    expect(rail.queryByText('Alpha topic')).toBeNull()
    expect(rail.getByText('Beta topic')).toBeTruthy()
  })
})
