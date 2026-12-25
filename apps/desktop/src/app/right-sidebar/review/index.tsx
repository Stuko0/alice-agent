import { useStore } from '@nanostores/react'
import { memo, useEffect, useMemo, useRef, useState } from 'react'

import { requestComposerFocus, requestComposerInsert } from '@/app/chat/composer/focus'
import { LazyFileDiffPanel as FileDiffPanel } from '@/components/chat/lazy-file-diff'
import { stripDiffFileHeaders } from '@/lib/diff-headers'
import { DiffSkeleton, TreeSkeleton } from '@/components/chat/skeletons'
import { Button } from '@/components/ui/button'
import { Codicon } from '@/components/ui/codicon'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@/components/ui/dialog'
import { DiffCount } from '@/components/ui/diff-count'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { Tip } from '@/components/ui/tooltip'
import { useDelayedTrue } from '@/hooks/use-delayed-true'
import { useI18n } from '@/i18n'
import { readDesktopFileText } from '@/lib/desktop-fs'
import { cn } from '@/lib/utils'
import { $panesFlipped } from '@/store/layout'
import { notifyError } from '@/store/notifications'
import {
  $reviewDiff,
  $reviewDiffError,
  $reviewDiffLoading,
  $reviewDiffStyle,
  $reviewExpandMode,
  $reviewFiles,
  $reviewFilter,
  $reviewIsRepo,
  $reviewLoading,
  $reviewRemoteInfo,
  $reviewRevertTarget,
  $reviewScope,
  $reviewScrollByFile,
  $reviewSelectedPath,
  $reviewTreeMode,
  cancelRevert,
  clearReviewSelection,
  closeReview,
  confirmRevert,
  initReviewRepository,
  refreshReview,
  requestRevert,
  retryReviewDiff,
  reviewScrollKey,
  setReviewScroll,
  stageReviewFile,
  toggleReviewTreeMode,
  unstageReviewFile
} from '@/store/review'
import { $currentCwd } from '@/store/session'

import { WorkbenchSidebar } from '../../workbench/sidebar'
import { PaneEmptyState } from '../index'

import { ReviewFileTree } from './file-tree'
import { ReviewProviderChip } from './provider-chip'
import { ReviewShipBar } from './ship-bar'

// Compact header/diff action buttons — micro hit targets packed tight, matching
// the rest of the app's icon-action rows.
const ACTION_BTN = 'size-5'

function ReviewPaneInner() {
  const { t } = useI18n()
  const c = t.statusStack.coding
  const panesFlipped = useStore($panesFlipped)
  const files = useStore($reviewFiles)
  const loading = useStore($reviewLoading)
  const isRepo = useStore($reviewIsRepo)
  const selectedPath = useStore($reviewSelectedPath)
  const diff = useStore($reviewDiff)
  const diffLoading = useStore($reviewDiffLoading)
  const diffError = useStore($reviewDiffError)
  const revertTarget = useStore($reviewRevertTarget)
  const treeMode = useStore($reviewTreeMode)
  const remoteInfo = useStore($reviewRemoteInfo)
  const currentCwd = useStore($currentCwd)
  const scope = useStore($reviewScope)
  const filter = useStore($reviewFilter)
  const diffStyle = useStore($reviewDiffStyle)
  const expandMode = useStore($reviewExpandMode)
  const [fullText, setFullText] = useState<string | undefined>(undefined)
  const [fullTextState, setFullTextState] = useState<'error' | 'idle' | 'loading' | 'ready'>('idle')
  const [fullTextError, setFullTextError] = useState('')
  const [fullTextAttempt, setFullTextAttempt] = useState(0)
  const [commentOpen, setCommentOpen] = useState(false)
  const [commentDraft, setCommentDraft] = useState('')
  const [commentStart, setCommentStart] = useState('')
  const [commentEnd, setCommentEnd] = useState('')
  const [initBusy, setInitBusy] = useState(false)

  const selectedFile = files.find(file => file.path === selectedPath)
  const hasFiles = files.length > 0

  const scopeLabel =
    scope === 'branch'
      ? t.workbench.reviewBranch
      : scope === 'lastTurn'
        ? t.workbench.reviewLastTurn
        : t.workbench.reviewUncommitted

  const selectedFilePath = selectedFile?.path
  const diffScrollRef = useRef<HTMLDivElement | null>(null)
  const scrollSaveTimer = useRef<number | undefined>(undefined)

  useEffect(() => {
    const element = diffScrollRef.current

    if (!element || !selectedFilePath) {return}

    const top = $reviewScrollByFile.get()[reviewScrollKey(selectedFilePath)] ?? 0

    const frame = window.requestAnimationFrame(() => {
      if (top > 0) {element.scrollTop = top}
    })

    return () => window.cancelAnimationFrame(frame)
  }, [diff, diffStyle, expandMode, selectedFilePath])

  useEffect(
    () => () => {
      if (scrollSaveTimer.current) {window.clearTimeout(scrollSaveTimer.current)}
    },
    []
  )

  // Opening Review from a command/keybind lands focus on the diff, not the
  // page body. Selecting inside the tree keeps the tree's own keyboard nav.
  useEffect(() => {
    if (!selectedFilePath) {return}
    const active = document.activeElement

    if (active instanceof HTMLElement && active.closest('[data-review-tree]')) {return}

    const frame = window.requestAnimationFrame(() => diffScrollRef.current?.focus({ preventScroll: true }))

    return () => window.cancelAnimationFrame(frame)
  }, [selectedFilePath])

  const saveDiffScroll = (top: number) => {
    if (!selectedFilePath) {return}

    if (scrollSaveTimer.current) {window.clearTimeout(scrollSaveTimer.current)}
    scrollSaveTimer.current = window.setTimeout(() => setReviewScroll(selectedFilePath, top), 160)
  }

  useEffect(() => {
    if (!selectedFilePath || expandMode !== 'expand') {
      setFullText(undefined)
      setFullTextState('idle')
      setFullTextError('')

      return
    }

    let cancelled = false

    const filePath = /^([a-zA-Z]:[\\/]|\/)/.test(selectedFilePath)
      ? selectedFilePath
      : `${currentCwd.replace(/[\\/]+$/, '')}/${selectedFilePath}`

    const read = async (attempt: number): Promise<void> => {
      if (cancelled) {return}
      setFullTextState('loading')
      setFullTextError('')

      try {
        const result = await Promise.race([
          readDesktopFileText(filePath),
          new Promise<never>((_, reject) =>
            window.setTimeout(() => reject(new Error('Reading the file timed out')), 12_000)
          )
        ])

        if (!cancelled) {
          setFullText(result.text)
          setFullTextState('ready')
        }
      } catch (error) {
        if (cancelled) {return}

        if (attempt < 2) {
          await new Promise(resolve => window.setTimeout(resolve, 300 * (attempt + 1)))

          if (!cancelled) {void read(attempt + 1)}

          return
        }

        setFullText(undefined)
        setFullTextError(error instanceof Error ? error.message : String(error))
        setFullTextState('error')
      }
    }

    void read(0)

    return () => {
      cancelled = true
    }
  }, [currentCwd, expandMode, fullTextAttempt, selectedFilePath])

  const sendComment = () => {
    const body = commentDraft.trim()

    if (!selectedFile || !body) {return}

    const start = Number.parseInt(commentStart, 10)
    const end = Number.parseInt(commentEnd || commentStart, 10)

    const range =
      Number.isFinite(start) && start > 0
        ? `:${start}${Number.isFinite(end) && end > start ? `-${end}` : ''}`
        : ''

    requestComposerInsert(`Review comment on \`${selectedFile.path}${range}\`:\n\n${body}`, { mode: 'block' })
    requestComposerFocus('main')
    setCommentDraft('')
    setCommentStart('')
    setCommentEnd('')
    setCommentOpen(false)
  }

  // `{ path: null }` → revert all; `{ path: '…' }` → revert one file.
  const revertingAll = revertTarget?.path == null
  // Delay the skeletons so fast loads (most project switches) just blank → content
  // instead of flashing a jarring loading state.
  const showTreeSkeleton = useDelayedTrue(loading && !hasFiles)
  const showDiffSkeleton = useDelayedTrue(diffLoading)

  return (
    <aside
      aria-label={c.review}
      className={cn(
        'before:pointer-events-none relative flex h-full w-full min-w-0 flex-col overflow-hidden border-(--ui-stroke-secondary) bg-(--ui-sidebar-surface-background) pt-(--titlebar-height) text-(--ui-text-tertiary)',
        panesFlipped
          ? 'border-r shadow-[inset_-0.0625rem_0_0_color-mix(in_srgb,white_18%,transparent)]'
          : 'border-l shadow-[inset_0.0625rem_0_0_color-mix(in_srgb,white_18%,transparent)]'
      )}
    >
      <WorkbenchSidebar
        actions={
          <>
            <ReviewProviderChip remoteInfo={remoteInfo} />
            <Tip label={c.stageAll}>
              <Button
                aria-label={c.stageAll}
                className={ACTION_BTN}
                disabled={!hasFiles}
                onClick={() => void stageReviewFile(null).catch(err => notifyError(err, c.stageAll))}
                size="icon-xs"
                variant="ghost"
              >
                <Codicon name="add" size="0.8125rem" />
              </Button>
            </Tip>
            <Tip label={c.revertAll}>
              <Button
                aria-label={c.revertAll}
                className={ACTION_BTN}
                disabled={!hasFiles}
                onClick={() => requestRevert(null)}
                size="icon-xs"
                variant="ghost"
              >
                <Codicon name="discard" size="0.8125rem" />
              </Button>
            </Tip>
            <Tip label={t.rightSidebar.refreshTree}>
              <Button
                aria-label={t.rightSidebar.refreshTree}
                className={ACTION_BTN}
                onClick={() => void refreshReview()}
                size="icon-xs"
                variant="ghost"
              >
                <Codicon name="refresh" size="0.8125rem" spinning={loading} />
              </Button>
            </Tip>
            <Tip label={c.close}>
              <Button aria-label={c.close} className={ACTION_BTN} onClick={closeReview} size="icon-xs" variant="ghost">
                <Codicon name="close" size="0.8125rem" />
              </Button>
            </Tip>
          </>
        }
        collapseLabel={t.workbench.sidebarHide}
        expandLabel={t.workbench.sidebarShow}
        filter={{
          ariaLabel: t.workbench.reviewFilterPlaceholder,
          onChange: value => $reviewFilter.set(value),
          placeholder: t.workbench.reviewFilterPlaceholder,
          value: filter
        }}
        icon="git-compare"
        id="review"
        main={
          <>
      {/* Selected file's diff — reuses the shiki-highlighted FileDiffPanel. */}
      {selectedFile && (
        <div className="flex min-h-0 flex-1 flex-col border-t border-(--ui-stroke-secondary)">
          <div className="flex items-center gap-1 px-2.5 py-1.5" data-suppress-pane-reveal-side="">
            <span
              className="min-w-0 flex-1 truncate font-mono text-[0.66rem] text-(--ui-text-secondary)"
              title={selectedFile.path}
            >
              {selectedFile.path}
            </span>
            <DiffCount added={selectedFile.added} className="text-[0.64rem] leading-4" removed={selectedFile.removed} />
            <Tip label={selectedFile.staged ? c.unstage : c.stage}>
              <Button
                aria-label={selectedFile.staged ? c.unstage : c.stage}
                className={ACTION_BTN}
                onClick={() =>
                  void (
                    selectedFile.staged ? unstageReviewFile(selectedFile.path) : stageReviewFile(selectedFile.path)
                  ).catch(err => notifyError(err, c.stage))
                }
                size="icon-xs"
                variant="ghost"
              >
                <Codicon name={selectedFile.staged ? 'remove' : 'add'} size="0.8rem" />
              </Button>
            </Tip>
            <Tip label={t.workbench.reviewComment}>
              <Button
                aria-label={t.workbench.reviewComment}
                className={ACTION_BTN}
                onClick={() => setCommentOpen(open => !open)}
                size="icon-xs"
                variant="ghost"
              >
                <Codicon name="comment" size="0.8rem" />
              </Button>
            </Tip>
            <Tip label={c.close}>
              <Button
                aria-label={c.close}
                className={ACTION_BTN}
                onClick={clearReviewSelection}
                size="icon-xs"
                variant="ghost"
              >
                <Codicon name="close" size="0.8rem" />
              </Button>
            </Tip>
          </div>
          {commentOpen ? (
            <div className="flex shrink-0 flex-col gap-1 border-b border-(--ui-stroke-tertiary) px-2.5 py-1.5">
              <div className="flex items-center gap-1 text-[0.62rem] text-muted-foreground">
                <span>Lines</span>
                <input
                  aria-label="Start line"
                  className="h-5 w-12 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1 text-[0.66rem] text-foreground outline-none"
                  inputMode="numeric"
                  onChange={event => setCommentStart(event.target.value.replace(/\D/g, ''))}
                  placeholder="start"
                  value={commentStart}
                />
                <span>–</span>
                <input
                  aria-label="End line"
                  className="h-5 w-12 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1 text-[0.66rem] text-foreground outline-none"
                  inputMode="numeric"
                  onChange={event => setCommentEnd(event.target.value.replace(/\D/g, ''))}
                  placeholder="end"
                  value={commentEnd}
                />
              </div>
              <textarea
                aria-label={t.workbench.reviewCommentPlaceholder}
                className="min-h-14 w-full resize-y rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 py-1 text-[0.68rem] text-foreground outline-none placeholder:text-(--ui-text-tertiary) focus:border-(--ui-stroke-secondary)"
                onChange={event => setCommentDraft(event.target.value)}
                placeholder={t.workbench.reviewCommentPlaceholder}
                value={commentDraft}
              />
              <div className="flex justify-end">
                <Button
                  disabled={!commentDraft.trim()}
                  onClick={sendComment}
                  size="xs"
                  variant="default"
                >
                  {t.workbench.reviewSendComment}
                </Button>
              </div>
            </div>
          ) : null}
          <div
            className="min-h-0 flex-1 overflow-auto px-1 pb-1"
            onScroll={event => saveDiffScroll(event.currentTarget.scrollTop)}
            ref={diffScrollRef}
            tabIndex={-1}
          >
            {expandMode === 'expand' && fullTextState === 'loading' ? (
              <div className="px-2 py-1 text-[0.64rem] text-muted-foreground" role="status">
                {t.workbench.reviewFullFileLoading}
              </div>
            ) : null}
            {expandMode === 'expand' && fullTextState === 'error' ? (
              <div className="flex items-center gap-2 px-2 py-1 text-[0.64rem] text-(--ui-red)">
                <span className="min-w-0 flex-1 truncate" title={fullTextError}>
                  {t.workbench.reviewFullFileFailed}
                </span>
                <button
                  className="rounded-sm px-1.5 py-0.5 text-[0.62rem] text-foreground hover:bg-(--chrome-action-hover)"
                  onClick={() => setFullTextAttempt(attempt => attempt + 1)}
                  type="button"
                >
                  {t.common.retry}
                </button>
              </div>
            ) : null}
            {diffLoading ? (
              showDiffSkeleton ? (
                <DiffSkeleton />
              ) : null
            ) : diffError ? (
              <div className="flex flex-col items-center gap-2 px-3 py-6 text-center">
                <div className="text-[0.68rem] text-foreground">{t.workbench.reviewDiffFailed}</div>
                <div className="max-w-64 break-words text-[0.62rem] text-muted-foreground">{diffError}</div>
                <Button onClick={retryReviewDiff} size="xs" variant="outline">
                  {t.common.retry}
                </Button>
              </div>
            ) : diff ? (
              diffStyle === 'split' ? (
                <SplitDiffPanel diff={diff} path={selectedFile.path} />
              ) : (
                <FileDiffPanel
                  diff={diff}
                  fullText={expandMode === 'expand' ? fullText : undefined}
                  path={selectedFile.path}
                  showLineNumbers={expandMode === 'expand'}
                />
              )
            ) : (
              <div className="py-6 text-center text-[0.66rem] text-muted-foreground/60">{c.noDiff}</div>
            )}
          </div>
        </div>
      )}

            {!selectedFile ? (
              <div className="flex min-h-0 flex-1 items-center justify-center px-4">
                <PaneEmptyState label={t.rightSidebar.noDiffs} />
              </div>
            ) : null}
            <ReviewShipBar />
          </>
        }
        mode={{
          listLabel: c.viewAsList,
          onChange: value => {
            if (value !== treeMode) {toggleReviewTreeMode()}
          },
          treeLabel: c.viewAsTree,
          value: treeMode
        }}
        stats={
          hasFiles ? (
            <span className="flex shrink-0 items-center gap-1 text-[0.62rem] text-muted-foreground">
              {files.length}
              <DiffCount
                added={files.reduce((total, file) => total + (file.added || 0), 0)}
                removed={files.reduce((total, file) => total + (file.removed || 0), 0)}
              />
            </span>
          ) : null
        }
        switchSideLabel={t.workbench.switchSidebarSide}
        title={c.review}
        toggleLabel={t.workbench.review}
        toolbar={
          <>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button className="h-5 gap-1 px-1.5 text-[0.66rem]" size="xs" variant="ghost">
                  {scopeLabel}
                  <Codicon name="chevron-down" size="0.65rem" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-40">
                <DropdownMenuItem onSelect={() => $reviewScope.set('uncommitted')}>
                  {t.workbench.reviewUncommitted}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => $reviewScope.set('branch')}>
                  {t.workbench.reviewBranch}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => $reviewScope.set('lastTurn')}>
                  {t.workbench.reviewLastTurn}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <Tip label={diffStyle === 'split' ? t.workbench.reviewUnified : t.workbench.reviewSplit}>
              <Button
                aria-label={diffStyle === 'split' ? t.workbench.reviewUnified : t.workbench.reviewSplit}
                className={ACTION_BTN}
                onClick={() => $reviewDiffStyle.set(diffStyle === 'split' ? 'unified' : 'split')}
                size="icon-xs"
                variant="ghost"
              >
                <Codicon name={diffStyle === 'split' ? 'list-flat' : 'split-horizontal'} size="0.75rem" />
              </Button>
            </Tip>
            <Tip label={expandMode === 'expand' ? t.workbench.reviewCollapse : t.workbench.reviewExpand}>
              <Button
                aria-label={expandMode === 'expand' ? t.workbench.reviewCollapse : t.workbench.reviewExpand}
                className={ACTION_BTN}
                disabled={!selectedFile}
                onClick={() => $reviewExpandMode.set(expandMode === 'expand' ? 'collapse' : 'expand')}
                size="icon-xs"
                variant="ghost"
              >
                <Codicon name={expandMode === 'expand' ? 'collapse-all' : 'expand-all'} size="0.75rem" />
              </Button>
            </Tip>
          </>
        }
      >
      {loading || isRepo ? (
        hasFiles ? (
          <ReviewFileTree />
        ) : showTreeSkeleton ? (
          <TreeSkeleton />
        ) : loading ? (
          <div className="min-h-0 flex-1" />
        ) : (
          <PaneEmptyState label={`${scopeLabel}: ${t.rightSidebar.noDiffs}`} />
        )
      ) : (
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-2 px-4 text-center">
          <div className="text-[0.72rem] font-semibold text-foreground">{t.workbench.reviewInitTitle}</div>
          <div className="max-w-56 text-[0.68rem] leading-relaxed text-muted-foreground">
            {t.workbench.reviewInitBody}
          </div>
          <Button
            disabled={initBusy || !currentCwd}
            onClick={() => {
              setInitBusy(true)
              void initReviewRepository()
                .catch(error => notifyError(error, t.workbench.reviewInitTitle))
                .finally(() => setInitBusy(false))
            }}
            size="sm"
            variant="outline"
          >
            {initBusy ? t.common.saving : t.workbench.reviewInitAction}
          </Button>
        </div>
      )}

      </WorkbenchSidebar>

      <Dialog onOpenChange={open => !open && cancelRevert()} open={revertTarget !== undefined}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{revertingAll ? c.revertAll : c.revert}</DialogTitle>
            <DialogDescription>
              {revertingAll ? c.revertAllConfirm : c.revertConfirm}
              {!revertingAll && revertTarget?.path && (
                <span
                  className="mt-2 block truncate font-mono text-[0.7rem] text-(--ui-text-secondary)"
                  title={revertTarget.path}
                >
                  {revertTarget.path}
                </span>
              )}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button onClick={cancelRevert} variant="ghost">
              {t.common.cancel}
            </Button>
            <Button onClick={() => void confirmRevert().catch(err => notifyError(err, c.revert))} variant="destructive">
              {revertingAll ? c.revertAll : c.revert}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </aside>
  )
}

type SplitCellKind = 'add' | 'context' | 'remove'

interface SplitRow {
  hunk?: string
  left?: string
  right?: string
  leftKind?: SplitCellKind
  rightKind?: SplitCellKind
}

function buildSplitRows(diff: string): SplitRow[] {
  const rows: SplitRow[] = []
  let pending: string[] = []

  const flush = () => {
    pending.forEach(line => rows.push({ left: line, leftKind: 'remove' }))
    pending = []
  }

  for (const line of stripDiffFileHeaders(diff).split('\n')) {
    if (line.startsWith('@@')) {
      flush()
      rows.push({ hunk: line })

      continue
    }

    if (line.startsWith('\\')) {continue}

    if (line.startsWith('-') && !line.startsWith('---')) {
      pending.push(line.slice(1))

      continue
    }

    if (line.startsWith('+') && !line.startsWith('+++')) {
      const removed = pending.shift()

      rows.push({
        left: removed,
        right: line.slice(1),
        leftKind: removed === undefined ? undefined : 'remove',
        rightKind: 'add'
      })

      continue
    }

    if (line.startsWith(' ')) {
      flush()
      rows.push({ left: line.slice(1), right: line.slice(1), leftKind: 'context', rightKind: 'context' })
    }
  }

  flush()

  return rows
}

function SplitDiffPanel({ diff, path }: { diff: string; path?: string }) {
  const rows = useMemo(() => buildSplitRows(diff), [diff])

  const cellClass = (kind: SplitCellKind | undefined, present: boolean) =>
    cn(
      'min-h-5 min-w-0 whitespace-pre-wrap break-words px-2 py-0.5',
      !present && 'bg-(--ui-bg-quaternary)',
      kind === 'add' && 'bg-[color-mix(in_srgb,var(--ui-green)_14%,transparent)]',
      kind === 'remove' && 'bg-[color-mix(in_srgb,var(--ui-red)_14%,transparent)]'
    )

  return (
    <div className="overflow-auto px-1 pb-2 font-mono text-[0.66rem] leading-5" data-slot="review-split-diff">
      {path ? <div className="mb-1 truncate px-2 py-1 text-(--ui-text-tertiary)">{path}</div> : null}
      <div className="grid grid-cols-2 overflow-hidden rounded-sm border border-(--ui-stroke-tertiary)">
        {rows.map((row, index) =>
          row.hunk !== undefined ? (
            <div
              className="col-span-2 bg-(--ui-bg-tertiary) px-2 py-0.5 text-(--ui-text-tertiary)"
              key={`${index}-hunk`}
            >
              {row.hunk}
            </div>
          ) : (
            <div className="contents" key={`${index}-${row.leftKind}-${row.rightKind}`}>
              <div className={cellClass(row.leftKind, row.left !== undefined)}>{row.left ?? ''}</div>
              <div className={cellClass(row.rightKind, row.right !== undefined)}>{row.right ?? ''}</div>
            </div>
          )
        )}
      </div>
    </div>
  )
}

export const ReviewPane = memo(ReviewPaneInner)
