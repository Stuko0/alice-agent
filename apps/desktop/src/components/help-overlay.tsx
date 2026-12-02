import { memo, type ReactNode, useEffect, useMemo, useRef, useState } from 'react'

import { getHelpTask, type HelpTaskContent, type HelpTopic, listHelpTopics } from '@/alice'
import { OverlayMain, OverlaySidebar, OverlaySplitLayout } from '@/app/overlays/overlay-split-layout'
import { OverlayView } from '@/app/overlays/overlay-view'
import { Button } from '@/components/ui/button'
import { GlyphSpinner } from '@/components/ui/glyph-spinner'
import { useI18n } from '@/i18n'
import { openExternalLink } from '@/lib/external-link'
import { Search } from '@/lib/icons'
import { cn } from '@/lib/utils'

// Help content is static within a session. Cache it at module scope so
// switching topics is instant and never re-hits the backend (which shares a
// process with the agent and can be busy mid-turn).
const TOPIC_CACHE = new Map<string, HelpTaskContent>()
const TASK_INFLIGHT = new Map<string, Promise<HelpTaskContent>>()
const BLOCK_CACHE = new Map<string, DocBlock[]>()
const BLOCK_CACHE_MAX = 16
let topicsCache: HelpTopic[] | null = null
let topicsPromise: Promise<HelpTopic[]> | null = null

/** Test hook: module caches outlive a render, so tests reset them explicitly. */
export function resetHelpCacheForTests(): void {
  TOPIC_CACHE.clear()
  TASK_INFLIGHT.clear()
  BLOCK_CACHE.clear()
  topicsCache = null
  topicsPromise = null
}

function loadTopics(): Promise<HelpTopic[]> {
  if (topicsCache) {
    return Promise.resolve(topicsCache)
  }

  if (!topicsPromise) {
    topicsPromise = listHelpTopics()
      .then(next => {
        topicsCache = next

        // Warm the cache with a small concurrency cap so the first click on any
        // topic is instant without bursting the backend.
        void prefetchTopics(next)

        return next
      })
      .catch(err => {
        topicsPromise = null
        throw err
      })
  }

  return topicsPromise
}

function loadTask(taskId: string): Promise<HelpTaskContent> {
  const cached = TOPIC_CACHE.get(taskId)

  if (cached) {
    return Promise.resolve(cached)
  }

  const inflight = TASK_INFLIGHT.get(taskId)

  if (inflight) {
    return inflight
  }

  const promise = getHelpTask(taskId)
    .then(content => {
      TOPIC_CACHE.set(taskId, content)

      return content
    })
    .finally(() => TASK_INFLIGHT.delete(taskId))

  TASK_INFLIGHT.set(taskId, promise)

  return promise
}

async function prefetchTopics(topics: HelpTopic[]): Promise<void> {
  const queue = topics.filter(topic => !TOPIC_CACHE.has(topic.id))

  const worker = async () => {
    for (;;) {
      const next = queue.shift()

      if (!next) {
        return
      }

      try {
        await loadTask(next.id)
      } catch {
        // Best effort: the click path retries and surfaces the error.
      }
    }
  }

  await Promise.all([worker(), worker(), worker()])
}

/**
 * Task-scoped help: "How do I add a provider / back up / connect Telegram?"
 * → the exact doc page, rendered in-app, using the same full-screen overlay
 * chrome as Settings (the old 3xl dialog didn't fit the Study shell).
 */
export function HelpOverlay({
  open,
  onClose,
  onOpenMigration
}: {
  open: boolean
  onClose: () => void
  onOpenMigration?: () => void
}) {
  const { t } = useI18n()
  const copy = t.help
  const [topics, setTopics] = useState<HelpTopic[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  // Content is keyed by topic id — a late response can never overwrite the
  // page the user is looking at, and the article is always the one whose title
  // is in the header.
  const [contentById, setContentById] = useState<Record<string, HelpTaskContent>>({})
  const [failedById, setFailedById] = useState<Record<string, boolean>>({})
  const [query, setQuery] = useState('')
  const articleRef = useRef<HTMLDivElement | null>(null)

  // A new topic always starts at the top of its own page. Without this the
  // scroll offset carried over from the previous (much longer) doc, so the
  // second page opened mid-article and looked unchanged.
  useEffect(() => {
    const element = articleRef.current

    if (element) {
      element.scrollTop = 0
    }
  }, [selected])

  useEffect(() => {
    if (!open) {
      return
    }

    setQuery('')

    if (topicsCache) {
      setTopics(topicsCache)
      setSelected(current => current ?? topicsCache?.[0]?.id ?? null)

      return
    }

    void loadTopics()
      .then(next => {
        setTopics(next)
        setSelected(current => current ?? next[0]?.id ?? null)
      })
      .catch(() => setTopics([]))
  }, [open])

  useEffect(() => {
    if (!selected) {
      return
    }

    const id = selected
    const cached = TOPIC_CACHE.get(id)

    if (cached) {
      setContentById(current => (current[id] === cached ? current : { ...current, [id]: cached }))

      return
    }

    void loadTask(id)
      .then(next => {
        setContentById(current => ({ ...current, [id]: next }))
        setFailedById(current => {
          if (!current[id]) {
            return current
          }

          const nextFailed = { ...current }
          delete nextFailed[id]

          return nextFailed
        })
      })
      .catch(() => {
        setFailedById(current => (current[id] ? current : { ...current, [id]: true }))
      })
  }, [selected])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()

    if (!q) {
      return topics
    }

    return topics.filter(topic =>
      `${topic.title} ${topic.description}`.toLowerCase().includes(q)
    )
  }, [topics, query])

  const topic = topics.find(entry => entry.id === selected) ?? null
  const content = selected ? contentById[selected] ?? null : null
  const loading = !!selected && !content && !failedById[selected]

  if (!open) {
    return null
  }

  return (
    <OverlayView closeLabel={copy.title} onClose={onClose}>
      <OverlaySplitLayout>
        <OverlaySidebar>
          <div className="px-2.5 pb-3 font-[family-name:var(--font-display)] text-[0.72rem] uppercase tracking-[0.2em] text-(--ui-text-quaternary)">
            Alice · {copy.title}
          </div>

          <label className="mb-3 flex items-center gap-1.5 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-2 py-1.5">
            <Search className="size-3.5 shrink-0 text-(--ui-text-tertiary)" />
            <input
              autoFocus
              className="w-full bg-transparent text-xs text-foreground outline-none placeholder:text-(--ui-text-quaternary)"
              onChange={event => setQuery(event.target.value)}
              placeholder={copy.search}
              value={query}
            />
          </label>

          {filtered.length === 0 ? (
            <p className="px-2.5 py-2 text-xs text-(--ui-text-tertiary)">{copy.empty}</p>
          ) : (
            filtered.map(entry => (
              <button
                className={cn(
                  'flex w-full flex-col items-start rounded-sm px-2.5 py-2 text-left transition-colors',
                  selected === entry.id
                    ? 'bg-(--ui-bg-tertiary) text-foreground shadow-[inset_2px_0_0_var(--theme-primary)]'
                    : 'text-(--ui-text-secondary) hover:bg-(--chrome-action-hover) hover:text-foreground'
                )}
                key={entry.id}
                onClick={() => setSelected(entry.id)}
                type="button"
              >
                <span className="text-[length:var(--conversation-text-font-size)]">{entry.title}</span>
                <span className="mt-0.5 text-[0.7rem] leading-4 text-(--ui-text-tertiary)">{entry.description}</span>
              </button>
            ))
          )}

          {onOpenMigration ? (
            <div className="mt-auto pt-3">
              <button
                className="flex w-full items-center gap-2 rounded-sm border border-dashed border-(--ui-stroke-tertiary) px-2.5 py-2 text-left text-xs text-(--ui-text-secondary) transition-colors hover:bg-(--chrome-action-hover) hover:text-foreground"
                onClick={onOpenMigration}
                type="button"
              >
                ⇪ {t.settings.providers.migrationTitle}
              </button>
            </div>
          ) : null}
        </OverlaySidebar>

        <OverlayMain>
          <header className="mb-4 shrink-0 border-b border-(--ui-stroke-quaternary) pb-3">
            <h2 className="font-[family-name:var(--font-display)] text-[1.15rem] leading-tight tracking-[0.02em] text-foreground">
              {topic?.title ?? copy.title}
            </h2>
            <p className="mt-1 text-[length:var(--conversation-caption-font-size)] text-(--ui-text-tertiary)">
              {topic?.description ?? copy.intro}
            </p>
          </header>

          <div className="min-h-0 flex-1 overflow-y-auto pr-2 pb-9" ref={articleRef}>
            {!selected && !loading ? (
              <p className="text-sm text-(--ui-text-tertiary)">{copy.intro}</p>
            ) : loading ? (
              <div className="flex items-center gap-2 py-6 text-xs text-(--ui-text-tertiary)">
                <GlyphSpinner className="text-sm" />
                {copy.loading}
              </div>
            ) : content?.doc_available ? (
              // Keyed by topic: React remounts the article on every switch, so
              // a cached subtree can never keep showing the previous page.
              <MarkdownDoc key={selected ?? 'none'} markdown={content.markdown} />
            ) : (
              <div className="max-w-xl rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) p-4">
                <div className="text-sm font-medium text-foreground">{copy.offlineTitle}</div>
                <p className="mt-1 text-xs leading-5 text-(--ui-text-tertiary)">{copy.offlineDesc}</p>
                <Button
                  className="mt-3"
                  onClick={() => openExternalLink(content?.doc_url || topic?.doc_url || '')}
                  size="sm"
                  type="button"
                  variant="outline"
                >
                  {copy.openDocs}
                </Button>
              </div>
            )}
          </div>
        </OverlayMain>
      </OverlaySplitLayout>
    </OverlayView>
  )
}

/** Minimal markdown renderer — good enough for the doc pages. */
const MarkdownDoc = memo(function MarkdownDoc({ markdown }: { markdown: string }) {
  const blocks = useMemo(() => {
    const cached = BLOCK_CACHE.get(markdown)

    if (cached) {
      return cached
    }

    const parsed = splitBlocks(markdown)
    BLOCK_CACHE.set(markdown, parsed)

    if (BLOCK_CACHE.size > BLOCK_CACHE_MAX) {
      BLOCK_CACHE.delete(BLOCK_CACHE.keys().next().value as string)
    }

    return parsed
  }, [markdown])

  return (
    <article className="max-w-3xl space-y-3 text-[0.825rem] leading-relaxed text-(--ui-text-secondary)">
      {blocks.map((block, i) => (
        <Block block={block} key={i} />
      ))}
    </article>
  )
})

type DocBlock =
  | { kind: 'h2'; text: string }
  | { kind: 'h3'; text: string }
  | { kind: 'p'; text: string }
  | { kind: 'ul'; items: string[] }
  | { kind: 'ol'; items: string[] }
  | { kind: 'code'; text: string }

function splitBlocks(md: string): DocBlock[] {
  // Strip YAML frontmatter (the docs are Docusaurus pages).
  const body = md.startsWith('---') ? md.replace(/^---[\s\S]*?\n---\n?/, '') : md
  const lines = body.split('\n')
  const blocks: DocBlock[] = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i]

    if (line.trim() === '') {
      i += 1

      continue
    }

    if (line.startsWith('```')) {
      const buf: string[] = []
      i += 1

      while (i < lines.length && !lines[i].startsWith('```')) {
        buf.push(lines[i])
        i += 1
      }

      i += 1
      blocks.push({ kind: 'code', text: buf.join('\n') })

      continue
    }

    const h1 = /^#\s+(.*)$/.exec(line)

    if (h1) {
      // The topic title already renders as the page header.
      i += 1

      continue
    }

    const h2 = /^##\s+(.*)$/.exec(line)

    if (h2) {
      blocks.push({ kind: 'h2', text: h2[1] })
      i += 1

      continue
    }

    const h3 = /^###\s+(.*)$/.exec(line)

    if (h3) {
      blocks.push({ kind: 'h3', text: h3[1] })
      i += 1

      continue
    }

    if (/^[-*]\s+/.test(line)) {
      const items: string[] = []

      while (i < lines.length && /^[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^[-*]\s+/, ''))
        i += 1
      }

      blocks.push({ kind: 'ul', items })

      continue
    }

    if (/^\d+\.\s+/.test(line)) {
      const items: string[] = []

      while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\d+\.\s+/, ''))
        i += 1
      }

      blocks.push({ kind: 'ol', items })

      continue
    }

    // Paragraph: consume until a blank line or a new block marker.
    const buf: string[] = []

    while (
      i < lines.length &&
      lines[i].trim() !== '' &&
      !lines[i].startsWith('#') &&
      !lines[i].startsWith('```') &&
      !/^[-*]\s+/.test(lines[i]) &&
      !/^\d+\.\s+/.test(lines[i])
    ) {
      buf.push(lines[i])
      i += 1
    }

    blocks.push({ kind: 'p', text: buf.join(' ') })
  }

  return blocks
}

function Inline({ text }: { text: string }) {
  // Backtick code spans, bold, italic and [links](url) — the rest passes through.
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g).filter(Boolean)

  return (
    <>
      {parts.map((part, i) => {
        if (part.startsWith('`') && part.endsWith('`')) {
          return (
            <code
              className="rounded-[3px] bg-(--ui-bg-quaternary) px-1 py-0.5 font-mono text-[0.72rem] text-(--ui-text-primary)"
              key={i}
            >
              {part.slice(1, -1)}
            </code>
          )
        }

        if (part.startsWith('**') && part.endsWith('**')) {
          return (
            <strong className="font-semibold text-foreground" key={i}>
              {part.slice(2, -2)}
            </strong>
          )
        }

        const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part)

        if (link) {
          return (
            <a
              className="text-(--accent-text) underline decoration-current/30 underline-offset-2 hover:decoration-current"
              href={link[2]}
              key={i}
              onClick={event => {
                if (/^https?:/i.test(link[2])) {
                  event.preventDefault()
                  openExternalLink(link[2])
                }
              }}
              rel="noreferrer"
              target="_blank"
            >
              {link[1]}
            </a>
          )
        }

        return <span key={i}>{part}</span>
      })}
    </>
  )
}

function Block({ block }: { block: DocBlock }) {
  switch (block.kind) {
    case 'h2':
      return (
        <h3 className="pt-2 font-[family-name:var(--font-display)] text-[0.95rem] font-medium tracking-[0.02em] text-foreground">
          {block.text}
        </h3>
      )

    case 'h3':
      return <h4 className="pt-1 text-[0.85rem] font-semibold text-foreground">{block.text}</h4>

    case 'p':
      return (
        <p>
          <Inline text={block.text} />
        </p>
      )

    case 'ul':
      return (
        <ul className="list-disc space-y-1 pl-5 marker:text-(--ui-text-quaternary)">
          {block.items.map((item, i) => (
            <li key={i}>
              <Inline text={item} />
            </li>
          ))}
        </ul>
      )

    case 'ol':
      return (
        <ol className="list-decimal space-y-1 pl-5 marker:text-(--ui-text-quaternary)">
          {block.items.map((item, i) => (
            <li key={i}>
              <Inline text={item} />
            </li>
          ))}
        </ol>
      )

    case 'code':
      return (
        <pre className="overflow-x-auto rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-bg-quaternary) p-3 font-mono text-[0.72rem] leading-relaxed text-(--ui-text-primary)">
          {block.text}
        </pre>
      )

    default:
      return null
  }
}

export function HelpFab({ onClick }: { onClick: () => void }): ReactNode {
  const { t } = useI18n()

  return (
    <button
      aria-label={t.settings.providers.helpOpen}
      className="fixed bottom-5 right-5 z-50 grid size-9 place-items-center rounded-full border border-(--ui-stroke-secondary) bg-(--ui-chat-surface-background) font-[family-name:var(--font-display)] text-sm text-(--ui-text-secondary) shadow-md backdrop-blur transition-colors hover:text-foreground"
      onClick={onClick}
      title={t.settings.providers.helpOpen}
      type="button"
    >
      ?
    </button>
  )
}
