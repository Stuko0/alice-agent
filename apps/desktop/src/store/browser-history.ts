import { atom } from 'nanostores'

import type { AliceBrowserHistoryEntry } from '@/global'
import { persistentAtom } from '@/lib/persisted'
import { persistedKey } from '@/lib/persisted-keys'

const MAX_ENTRIES = 2000

function sanitize(value: unknown): AliceBrowserHistoryEntry[] {
  if (!Array.isArray(value)) {return []}

  return value.flatMap(entry => {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {return []}
    const raw = entry as Record<string, unknown>
    const url = typeof raw.url === 'string' ? raw.url : ''

    if (!/^https?:/i.test(url)) {return []}

    return [
      {
        lastVisit: typeof raw.lastVisit === 'number' && Number.isFinite(raw.lastVisit) ? raw.lastVisit : 0,
        profile: typeof raw.profile === 'string' ? raw.profile : '',
        source: typeof raw.source === 'string' ? raw.source : 'unknown',
        sourceLabel: typeof raw.sourceLabel === 'string' ? raw.sourceLabel : 'Browser',
        title: typeof raw.title === 'string' ? raw.title : '',
        url,
        visitCount: typeof raw.visitCount === 'number' && Number.isFinite(raw.visitCount) ? raw.visitCount : 0
      }
    ]
  })
}

export const $browserHistory = persistentAtom<AliceBrowserHistoryEntry[]>(
  persistedKey('browserHistory'),
  [],
  {
    decode: raw => sanitize(JSON.parse(raw)),
    encode: value => JSON.stringify(value)
  }
)

export const $browserHistoryImporting = atom(false)
export const $browserHistoryError = atom<null | string>(null)

export interface BrowserHistoryImportResult {
  added: number
  sources: { source: string; label: string; count: number }[]
  total: number
}

export async function importBrowserHistory(): Promise<BrowserHistoryImportResult> {
  const bridge = typeof window === 'undefined' ? undefined : window.aliceDesktop?.browserHistory

  if (!bridge) {
    return { added: 0, sources: [], total: $browserHistory.get().length }
  }

  $browserHistoryImporting.set(true)
  $browserHistoryError.set(null)

  try {
    const result = await bridge.import({ max: 3000 })
    const current = $browserHistory.get()
    const byUrl = new Map(current.map(entry => [entry.url, entry]))

    for (const entry of result.entries || []) {
      const existing = byUrl.get(entry.url)
      const newer = existing && existing.lastVisit >= entry.lastVisit ? existing : entry

      byUrl.set(entry.url, newer)
    }

    const merged = Array.from(byUrl.values())
      .sort((a, b) => b.lastVisit - a.lastVisit)
      .slice(0, MAX_ENTRIES)

    $browserHistory.set(merged)

    if (result.error) {$browserHistoryError.set(result.error)}

    return {
      added: Math.max(0, merged.length - current.length),
      sources: result.sources || [],
      total: merged.length
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    $browserHistoryError.set(message)

    return { added: 0, sources: [], total: $browserHistory.get().length }
  } finally {
    $browserHistoryImporting.set(false)
  }
}

export function clearBrowserHistory(): void {
  $browserHistory.set([])
}

export function browserHistorySuggestions(query: string, limit = 8): AliceBrowserHistoryEntry[] {
  const needle = query.trim().toLowerCase()

  return $browserHistory
    .get()
    .filter(entry => !needle || entry.url.toLowerCase().includes(needle) || entry.title.toLowerCase().includes(needle))
    .slice(0, limit)
}
