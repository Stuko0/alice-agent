import { useStore } from '@nanostores/react'
import { useEffect, useMemo, useState } from 'react'

import { MarkdownFragment } from '@/app/chat/right-rail/preview-file'
import { Codicon } from '@/components/ui/codicon'
import { readDesktopFileText } from '@/lib/desktop-fs'
import { artifactTitle } from '@/lib/plan-artifacts'
import { cn } from '@/lib/utils'
import { $workspaceChangeTick } from '@/store/workspace-events'

interface WalkthroughSection {
  body: string
  title: string
}

const SECTION_ICON: Record<string, string> = {
  'how to try': 'play',
  'next steps': 'arrow-right',
  'verification': 'beaker',
  'what changed': 'diff',
  'why': 'lightbulb'
}

function sectionIcon(title: string): string {
  const key = title.trim().toLowerCase()

  for (const [needle, icon] of Object.entries(SECTION_ICON)) {
    if (key.includes(needle)) {
      return icon
    }
  }

  return 'chevron-right'
}

function parseWalkthrough(markdown: string): { sections: WalkthroughSection[]; summary: string; title: string } {
  const lines = markdown.split(/\r?\n/)
  let title = ''
  let summary = ''
  let current: WalkthroughSection | null = null
  const sections: WalkthroughSection[] = []
  const summaryParts: string[] = []

  for (const line of lines) {
    const h1 = /^#\s+(.*)$/.exec(line)
    const h2 = /^##\s+(.*)$/.exec(line)

    if (h1) {
      title = h1[1]

      continue
    }

    if (h2) {
      if (current) {
        sections.push(current)
      }

      current = { title: h2[1], body: '' }

      continue
    }

    if (current) {
      current.body += `${line}\n`
    } else {
      summaryParts.push(line)
    }
  }

  if (current) {
    sections.push(current)
  }

  summary = summaryParts.join('\n').trim()

  return { sections, summary, title }
}

export function WalkthroughPreview({ path }: { path: string }) {
  const tick = useStore($workspaceChangeTick)
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')

    void readDesktopFileText(path).then(
      result => {
        if (!cancelled) {
          setText(result.text || '')
          setLoading(false)
        }
      },
      reason => {
        if (!cancelled) {
          setError(reason instanceof Error ? reason.message : 'Could not read this walkthrough.')
          setLoading(false)
        }
      }
    )

    return () => {
      cancelled = true
    }
  }, [path, tick])

  const parsed = useMemo(() => parseWalkthrough(text), [text])
  const title = parsed.title || artifactTitle(path)

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center text-[0.72rem] text-(--ui-text-tertiary)" role="status">
        Loading walkthrough…
      </div>
    )
  }

  if (error) {
    return (
      <div className="flex h-full items-center justify-center p-6 text-center text-[0.72rem] text-destructive" role="alert">
        {error}
      </div>
    )
  }

  return (
    <div className="h-full min-h-0 overflow-y-auto bg-(--ui-editor-surface-background)" data-selectable-text="true">
      <div className="mx-auto max-w-3xl px-5 py-6">
        <header className="mb-6 border-b border-(--ui-stroke-tertiary) pb-5">
          <div className="mb-2 inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[0.62rem] font-semibold uppercase tracking-[0.12em] text-emerald-600 dark:text-emerald-400">
            <Codicon name="telescope" size="0.68rem" />
            Walkthrough
          </div>
          <h1 className="m-0 text-2xl font-semibold leading-tight tracking-tight text-foreground">{title}</h1>
          {parsed.summary && (
            <MarkdownFragment
              className="mt-2 text-sm leading-relaxed text-(--ui-text-secondary) [&_p]:mb-0"
              text={parsed.summary}
            />
          )}
        </header>

        {parsed.sections.length > 0 ? (
          <div className="relative space-y-5 before:absolute before:bottom-2 before:left-[13px] before:top-2 before:w-px before:bg-(--ui-stroke-tertiary)">
            {parsed.sections.map((section, index) => (
              <section className="relative flex gap-3" key={`${section.title}-${index}`}>
                <div
                  className={cn(
                    'relative z-10 grid size-7 shrink-0 place-items-center rounded-full border bg-(--ui-editor-surface-background)',
                    'border-(--ui-stroke-tertiary) text-(--ui-text-secondary)'
                  )}
                >
                  <Codicon name={sectionIcon(section.title)} size="0.78rem" />
                </div>
                <div className="min-w-0 flex-1 rounded-lg border border-(--ui-stroke-tertiary) bg-(--ui-bg-tertiary) px-4 py-3">
                  <div className="mb-1.5 flex items-baseline gap-2">
                    <span className="text-[0.62rem] font-semibold uppercase tracking-[0.12em] text-(--ui-text-tertiary)">
                      Step {index + 1}
                    </span>
                    <h2 className="m-0 text-base font-semibold leading-snug text-foreground">{section.title}</h2>
                  </div>
                  <MarkdownFragment
                    basePath={path}
                    className="text-sm leading-relaxed [&_p]:mb-2 [&_pre]:mb-2 last:[&_p]:mb-0"
                    text={section.body.trim()}
                  />
                </div>
              </section>
            ))}
          </div>
        ) : (
          <MarkdownFragment basePath={path} className="text-sm leading-relaxed" text={text} />
        )}
      </div>
    </div>
  )
}
