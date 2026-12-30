import { useStore } from '@nanostores/react'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'

import { MarkdownFragment } from '@/app/chat/right-rail/preview-file'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Codicon } from '@/components/ui/codicon'
import { readDesktopFileText } from '@/lib/desktop-fs'
import { artifactTitle } from '@/lib/plan-artifacts'
import { cn } from '@/lib/utils'
import { notify, notifyError } from '@/store/notifications'
import { $activeSessionId, $selectedStoredSessionId } from '@/store/session'
import { $workspaceChangeTick } from '@/store/workspace-events'

type GatewayRequest = <T = unknown>(method: string, params?: Record<string, unknown>) => Promise<T>

type PlanStatus = 'draft' | 'accepted' | 'replanning'

interface PlanUiState {
  status: PlanStatus
  checked: Record<string, boolean>
  selected: Record<string, string>
  comments: Record<string, string>
  textHash: string
}

type PlanBlock =
  | { id: string; kind: 'heading'; level: number; text: string }
  | { id: string; kind: 'paragraph'; text: string }
  | { id: string; kind: 'checkbox'; checked: boolean; text: string }
  | { id: string; kind: 'radio'; group: string; selected: boolean; text: string }
  | { id: string; kind: 'code'; lang: string; text: string }
  | { id: string; kind: 'quote'; text: string }
  | { id: string; kind: 'list'; ordered: boolean; text: string }
  | { id: string; kind: 'rule' }

type CheckboxBlock = Extract<PlanBlock, { kind: 'checkbox' }>
type RadioBlock = Extract<PlanBlock, { kind: 'radio' }>
type TextBlock = Extract<PlanBlock, { text: string }>
type HeadingBlock = Extract<PlanBlock, { kind: 'heading' }>

const STORAGE_PREFIX = 'alice.plan.'

const STATUS_LABEL: Record<PlanStatus, string> = {
  draft: 'Draft',
  accepted: 'Accepted',
  replanning: 'Needs revision'
}

function hashText(text: string): string {
  let hash = 5381

  for (let index = 0; index < text.length; index += 1) {
    hash = ((hash << 5) + hash) ^ text.charCodeAt(index)
  }

  return (hash >>> 0).toString(36)
}

function defaultState(textHash = ''): PlanUiState {
  return { status: 'draft', checked: {}, selected: {}, comments: {}, textHash }
}

function storageKey(path: string): string {
  return `${STORAGE_PREFIX}${path}`
}

function loadState(path: string): PlanUiState {
  if (typeof window === 'undefined') {
    return defaultState()
  }

  try {
    const raw = window.localStorage.getItem(storageKey(path))

    if (!raw) {
      return defaultState()
    }

    const parsed = JSON.parse(raw) as Partial<PlanUiState>

    return {
      status: parsed.status === 'accepted' || parsed.status === 'replanning' ? parsed.status : 'draft',
      checked: parsed.checked && typeof parsed.checked === 'object' ? parsed.checked : {},
      selected: parsed.selected && typeof parsed.selected === 'object' ? parsed.selected : {},
      comments: parsed.comments && typeof parsed.comments === 'object' ? parsed.comments : {},
      textHash: typeof parsed.textHash === 'string' ? parsed.textHash : ''
    }
  } catch {
    return defaultState()
  }
}

function saveState(path: string, state: PlanUiState) {
  if (typeof window === 'undefined') {
    return
  }

  try {
    window.localStorage.setItem(storageKey(path), JSON.stringify(state))
  } catch {
    // Plan state is a local convenience; storage failures are nonfatal.
  }
}

function stripFrontmatter(text: string): string {
  if (!text.startsWith('---')) {
    return text
  }

  const end = text.indexOf('\n---', 3)

  if (end === -1) {
    return text
  }

  const after = text.indexOf('\n', end + 4)

  return after === -1 ? '' : text.slice(after + 1)
}

function isSpecialStart(line: string): boolean {
  const t = line.trim()

  return (
    !t ||
    /^#{1,6}\s/.test(t) ||
    /^```/.test(t) ||
    /^[-*]\s+\[[ xX]\]\s+/.test(t) ||
    /^[-*]\s+\([ xX]\)\s+/.test(t) ||
    /^[-*]\s+/.test(t) ||
    /^\d+\.\s+/.test(t) ||
    /^>/.test(t) ||
    /^([-*_])\1{2,}$/.test(t)
  )
}

export function parsePlanBlocks(markdown: string): PlanBlock[] {
  const lines = stripFrontmatter(markdown).split(/\r?\n/)
  const blocks: PlanBlock[] = []
  let currentHeading = ''
  let index = 0
  let seq = 0

  const nextId = () => `block-${seq++}`

  while (index < lines.length) {
    const line = lines[index]
    const trimmed = line.trim()

    if (!trimmed) {
      index += 1

      continue
    }

    const fence = /^```([^\s`]*)\s*$/.exec(trimmed)

    if (fence) {
      const lang = fence[1] || ''
      const body: string[] = []
      index += 1

      while (index < lines.length && !/^```/.test(lines[index].trim())) {
        body.push(lines[index])
        index += 1
      }

      index += 1
      blocks.push({ id: nextId(), kind: 'code', lang, text: body.join('\n') })

      continue
    }

    const heading = /^(#{1,6})\s+(.*)$/.exec(trimmed)

    if (heading) {
      currentHeading = heading[2]
      blocks.push({ id: nextId(), kind: 'heading', level: heading[1].length, text: heading[2] })
      index += 1

      continue
    }

    const checkbox = /^[-*]\s+\[([ xX])\]\s+(.*)$/.exec(trimmed)

    if (checkbox) {
      blocks.push({
        id: nextId(),
        kind: 'checkbox',
        checked: checkbox[1].toLowerCase() === 'x',
        text: checkbox[2]
      })
      index += 1

      continue
    }

    const radio = /^[-*]\s+\(([ xX])\)\s+(.*)$/.exec(trimmed)

    if (radio) {
      blocks.push({
        id: nextId(),
        kind: 'radio',
        group: currentHeading || 'choices',
        selected: radio[1].toLowerCase() === 'x',
        text: radio[2]
      })
      index += 1

      continue
    }

    if (/^([-*_])\1{2,}$/.test(trimmed)) {
      blocks.push({ id: nextId(), kind: 'rule' })
      index += 1

      continue
    }

    if (/^[-*]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
      const ordered = /^\d+\.\s+/.test(trimmed)
      const items: string[] = []

      while (index < lines.length) {
        const item = lines[index].trim()

        if (!/^[-*]\s+/.test(item) && !/^\d+\.\s+/.test(item)) {
          break
        }

        items.push(item)
        index += 1
      }

      blocks.push({ id: nextId(), kind: 'list', ordered, text: items.join('\n') })

      continue
    }

    if (trimmed.startsWith('>')) {
      const quote: string[] = []

      while (index < lines.length && lines[index].trim().startsWith('>')) {
        quote.push(lines[index].trim().replace(/^>\s?/, ''))
        index += 1
      }

      blocks.push({ id: nextId(), kind: 'quote', text: quote.join('\n') })

      continue
    }

    const paragraph: string[] = [trimmed]
    index += 1

    while (index < lines.length && !isSpecialStart(lines[index])) {
      paragraph.push(lines[index].trim())
      index += 1
    }

    blocks.push({ id: nextId(), kind: 'paragraph', text: paragraph.join(' ') })
  }

  return blocks
}

function excerpt(text: string, max = 120): string {
  const clean = text
    .replace(/[`*_>#[\]()]/g, '')
    .replace(/\s+/g, ' ')
    .trim()

  return clean.length > max ? `${clean.slice(0, max - 1)}…` : clean
}

function buildPrompt(
  kind: 'accept' | 'replan',
  path: string,
  blocks: PlanBlock[],
  state: PlanUiState
): string {
  const selected = blocks.filter(
    (block): block is RadioBlock => block.kind === 'radio' && state.selected[block.group] === block.id
  )

  const checked = blocks.filter(
    (block): block is CheckboxBlock => block.kind === 'checkbox' && state.checked[block.id]
  )

  const comments = blocks.filter(
    (block): block is TextBlock => 'text' in block && Boolean(state.comments[block.id]?.trim())
  )

  const lines =
    kind === 'accept'
      ? [
          `Plan approved: ${path}`,
          '',
          checked.length > 0
            ? 'Implement the checked steps of the plan.'
            : 'Implement the plan.'
        ]
      : [
          `Replan request: ${path}`,
          '',
          'Revise the plan using the feedback below, then write the updated plan to the same path.'
        ]

  if (selected.length > 0) {
    lines.push('', 'Selected options:', ...selected.map(block => `- ${block.text}`))
  }

  if (checked.length > 0) {
    lines.push('', 'Checked steps:', ...checked.map(block => `- ${block.text}`))
  }

  if (comments.length > 0) {
    lines.push(
      '',
      'Block comments:',
      ...comments.map(block => `- "${excerpt(block.text)}": ${state.comments[block.id]?.trim()}`)
    )
  } else if (kind === 'replan') {
    lines.push('', 'No block comments yet; ask me what to change before revising.')
  }

  return lines.join('\n')
}

function CommentButton({ active, onClick }: { active: boolean; onClick: () => void }) {
  return (
    <button
      aria-label={active ? 'Edit block comment' : 'Comment on this block'}
      className={cn(
        'mt-0.5 grid size-5 shrink-0 place-items-center rounded-sm text-(--ui-text-tertiary) opacity-0 transition-opacity',
        'group-hover/plan-block:opacity-100 focus-visible:opacity-100',
        active && 'text-primary opacity-100'
      )}
      onClick={onClick}
      type="button"
    >
      <Codicon name="comment" size="0.72rem" />
    </button>
  )
}

function BlockComment({
  blockId,
  comment,
  onChange,
  onClose
}: {
  blockId: string
  comment: string
  onChange: (value: string) => void
  onClose: () => void
}) {
  return (
    <div className="mt-1.5 rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-bg-tertiary) p-2">
      <textarea
        aria-label={`Comment on ${blockId}`}
        autoFocus
        className="min-h-16 w-full resize-y rounded-sm bg-transparent text-xs leading-5 text-foreground outline-none placeholder:text-(--ui-text-tertiary)"
        onChange={event => onChange(event.target.value)}
        onKeyDown={event => {
          if (event.key === 'Escape') {
            event.preventDefault()
            onClose()
          }
        }}
        placeholder="What should change in this block?"
        value={comment}
      />
      <div className="mt-1 flex items-center justify-end gap-1">
        <Button onClick={onClose} size="xs" variant="text">
          Done
        </Button>
      </div>
    </div>
  )
}

export function PlanPreview({
  path,
  requestGateway
}: {
  path: string
  requestGateway: GatewayRequest
}) {
  const tick = useStore($workspaceChangeTick)
  const activeSessionId = useStore($activeSessionId)
  const selectedStoredSessionId = useStore($selectedStoredSessionId)
  const [text, setText] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [state, setState] = useState<PlanUiState>(() => loadState(path))
  const [openComment, setOpenComment] = useState<string | null>(null)
  const lastPath = useRef(path)

  useEffect(() => {
    if (lastPath.current !== path) {
      lastPath.current = path
      setState(loadState(path))
      setOpenComment(null)
    }
  }, [path])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')

    void readDesktopFileText(path).then(
      result => {
        if (cancelled) {
          return
        }

        const nextText = result.text || ''
        const nextHash = hashText(nextText)

        setText(nextText)
        setState(previous => {
          if (previous.textHash && previous.textHash !== nextHash) {
            return defaultState(nextHash)
          }

          return previous.textHash ? previous : { ...previous, textHash: nextHash }
        })
        setLoading(false)
      },
      reason => {
        if (!cancelled) {
          setError(reason instanceof Error ? reason.message : 'Could not read this plan.')
          setLoading(false)
        }
      }
    )

    return () => {
      cancelled = true
    }
  }, [path, tick])

  useEffect(() => {
    saveState(path, state)
  }, [path, state])

  const blocks = useMemo(() => parsePlanBlocks(text), [text])

  const titleBlock = blocks.find(
    (block): block is HeadingBlock => block.kind === 'heading' && block.level === 1
  )

  const title = titleBlock?.text || artifactTitle(path)
  const selectedCount = Object.keys(state.selected).length
  const checkedCount = Object.values(state.checked).filter(Boolean).length
  const commentCount = Object.values(state.comments).filter(value => value.trim()).length
  const sessionId = activeSessionId || selectedStoredSessionId

  const update = (patch: Partial<PlanUiState>) => setState(previous => ({ ...previous, ...patch }))

  const setComment = (blockId: string, value: string) => {
    setState(previous => ({ ...previous, comments: { ...previous.comments, [blockId]: value } }))
  }

  const toggleCheckbox = (blockId: string, checked: boolean) => {
    setState(previous => ({ ...previous, checked: { ...previous.checked, [blockId]: checked } }))
  }

  const selectRadio = (group: string, blockId: string) => {
    setState(previous => ({ ...previous, selected: { ...previous.selected, [group]: blockId } }))
  }

  const submit = async (kind: 'accept' | 'replan') => {
    if (!sessionId) {
      notify({ kind: 'warning', message: 'Open a chat session before approving a plan.' })

      return
    }

    const prompt = buildPrompt(kind, path, blocks, state)

    try {
      await requestGateway('prompt.submit', { session_id: sessionId, text: prompt })
      update({ status: kind === 'accept' ? 'accepted' : 'replanning' })
      notify({
        kind: 'success',
        message: kind === 'accept' ? 'Plan sent for implementation' : 'Replan request sent to Alice'
      })
    } catch (reason) {
      notifyError(reason, 'Could not send the plan to Alice')
    }
  }

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center text-[0.72rem] text-(--ui-text-tertiary)" role="status">
        Loading plan…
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
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-(--ui-editor-surface-background)">
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-(--ui-stroke-tertiary) px-3 py-2">
        <span className="inline-flex items-center gap-1 rounded-full border border-primary/30 bg-primary/10 px-2 py-0.5 text-[0.62rem] font-semibold uppercase tracking-[0.12em] text-primary">
          <Codicon name="checklist" size="0.68rem" />
          Plan
        </span>
        <span className="min-w-0 flex-1 truncate text-sm font-semibold text-foreground" title={path}>
          {title}
        </span>
        <span className="rounded-full border border-(--ui-stroke-tertiary) px-2 py-0.5 text-[0.62rem] text-(--ui-text-secondary)">
          {STATUS_LABEL[state.status]}
        </span>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4" data-selectable-text="true">
        <div className="mx-auto max-w-3xl space-y-1">
          {blocks.map(block => {
            if (titleBlock && block.id === titleBlock.id) {
              return null
            }

            const comment = state.comments[block.id] || ''
            const commentOpen = openComment === block.id

            const blockShell = (children: ReactNode, extra?: string) => (
              <div className={cn('group/plan-block relative rounded-md px-1 py-0.5 hover:bg-muted/35', extra)} key={block.id}>
                <div className="flex items-start gap-2">
                  <div className="min-w-0 flex-1">{children}</div>
                  <CommentButton active={Boolean(comment.trim())} onClick={() => setOpenComment(commentOpen ? null : block.id)} />
                </div>
                {commentOpen && (
                  <BlockComment
                    blockId={block.id}
                    comment={comment}
                    onChange={value => setComment(block.id, value)}
                    onClose={() => setOpenComment(null)}
                  />
                )}
              </div>
            )

            if (block.kind === 'heading') {
              return blockShell(
                <MarkdownFragment
                  className={cn(
                    'font-semibold text-foreground',
                    block.level === 1 && 'text-2xl leading-tight',
                    block.level === 2 && 'text-xl leading-snug',
                    block.level === 3 && 'text-lg leading-snug',
                    block.level >= 4 && 'text-base leading-snug'
                  )}
                  text={`${'#'.repeat(block.level)} ${block.text}`}
                />,
                'mt-4 first:mt-0'
              )
            }

            if (block.kind === 'checkbox') {
              return blockShell(
                <div className="flex items-start gap-2.5 py-0.5">
                  <Checkbox
                    checked={Boolean(state.checked[block.id] ?? block.checked)}
                    className="mt-0.5"
                    onCheckedChange={next => toggleCheckbox(block.id, next === true)}
                  />
                  <MarkdownFragment className="min-w-0 flex-1 text-sm [&_p]:mb-0" text={block.text} />
                </div>
              )
            }

            if (block.kind === 'radio') {
              const selected = state.selected[block.group] === block.id || (!state.selected[block.group] && block.selected)

              return blockShell(
                <button
                  aria-checked={selected}
                  className="flex w-full cursor-pointer items-start gap-2.5 py-0.5 text-left"
                  onClick={() => selectRadio(block.group, block.id)}
                  role="radio"
                  type="button"
                >
                  <span
                    className={cn(
                      'mt-0.5 grid size-4 shrink-0 place-items-center rounded-full border border-input',
                      selected && 'border-primary text-primary'
                    )}
                  >
                    {selected && <span className="size-2 rounded-full bg-primary" />}
                  </span>
                  <MarkdownFragment className="min-w-0 flex-1 text-sm [&_p]:mb-0" text={block.text} />
                </button>
              )
            }

            if (block.kind === 'code') {
              return blockShell(
                <MarkdownFragment
                  className="text-sm [&_pre]:mb-0"
                  text={`\`\`\`${block.lang}\n${block.text}\n\`\`\``}
                />
              )
            }

            if (block.kind === 'quote') {
              return blockShell(
                <MarkdownFragment
                  className="border-l-2 border-border pl-3 text-sm text-muted-foreground [&_p]:mb-0"
                  text={block.text}
                />
              )
            }

            if (block.kind === 'list') {
              return blockShell(<MarkdownFragment className="text-sm [&_p]:mb-0" text={block.text} />)
            }

            if (block.kind === 'rule') {
              return <hr className="my-3 border-(--ui-stroke-tertiary)" key={block.id} />
            }

            return blockShell(<MarkdownFragment className="text-sm [&_p]:mb-0" text={block.text} />)
          })}
        </div>
      </div>

      <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-(--ui-stroke-tertiary) bg-(--ui-bg-tertiary) px-3 py-2">
        <span className="text-[0.66rem] text-(--ui-text-tertiary)">
          {selectedCount} selected · {checkedCount} checked · {commentCount} comments
        </span>
        <span className="flex-1" />
        <Button
          disabled={state.status === 'replanning'}
          onClick={() => void submit(state.status === 'accepted' ? 'replan' : 'accept')}
          size="sm"
          variant={state.status === 'accepted' ? 'outline' : 'default'}
        >
          <Codicon name={state.status === 'draft' ? 'check' : 'refresh'} size="0.75rem" />
          {state.status === 'accepted' ? 'Replan' : state.status === 'replanning' ? 'Replanning…' : 'Accept plan'}
        </Button>
      </div>
    </div>
  )
}
