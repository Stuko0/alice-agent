import { beforeEach, describe, expect, it, vi } from 'vitest'

import { $browserHistory, importBrowserHistory } from './browser-history'

describe('browser history import', () => {
  beforeEach(() => {
    $browserHistory.set([])
    ;(window as unknown as { aliceDesktop: unknown }).aliceDesktop = {
      browserHistory: {
        import: vi.fn(async () => ({
          entries: [
            {
              lastVisit: 2,
              profile: 'Default',
              source: 'chrome',
              sourceLabel: 'Chrome',
              title: 'Example',
              url: 'https://example.com',
              visitCount: 3
            },
            {
              lastVisit: 1,
              profile: 'Default',
              source: 'chrome',
              sourceLabel: 'Chrome',
              title: 'Duplicate',
              url: 'https://example.com',
              visitCount: 1
            }
          ],
          sources: [{ count: 1, label: 'Chrome', source: 'chrome' }]
        }))
      }
    }
  })

  it('imports and dedupes by URL', async () => {
    const result = await importBrowserHistory()

    expect(result.added).toBe(1)
    expect(result.total).toBe(1)
    expect($browserHistory.get()).toHaveLength(1)
    expect($browserHistory.get()[0].title).toBe('Example')
  })

  it('keeps existing entries when importing again', async () => {
    $browserHistory.set([
      {
        lastVisit: 5,
        profile: 'Default',
        source: 'firefox',
        sourceLabel: 'Firefox',
        title: 'Old',
        url: 'https://old.example',
        visitCount: 1
      }
    ])

    const result = await importBrowserHistory()

    expect(result.total).toBe(2)
    expect($browserHistory.get().map(entry => entry.url)).toContain('https://old.example')
  })
})
