import { useStore } from '@nanostores/react'
import { Suspense, useEffect, useMemo, useRef, useState } from 'react'

import { LocalFilePreview } from '@/app/chat/right-rail/preview-file'
import { Button } from '@/components/ui/button'
import { Codicon } from '@/components/ui/codicon'
import { readDesktopFileDataUrl, readDesktopFileText, statDesktopFile } from '@/lib/desktop-fs'
import { localPreviewTarget } from '@/lib/local-preview'
import { isPlanPath, isWalkthroughPath } from '@/lib/plan-artifacts'
import { notifyError } from '@/store/notifications'
import { $workbenchActiveKey } from '@/store/workbench'
import { $workspaceChangeTick } from '@/store/workspace-events'

import { fileTabKey, fileTabPath, markFileActivity, markFileMissing } from './files'
import { officeExtension, OfficePreview } from './office-preview'
import { PlanPreview } from './plan-preview'
import { WalkthroughPreview } from './walkthrough-preview'

/**
 * A file tab's content. It reuses the same rich previewer the browser's file
 * tabs use (markdown/source/diff, images, editing), so Files and Browser never
 * drift into two different file viewers.
 */
export function FilePanel({
  tabKey,
  requestGateway
}: {
  requestGateway: <T = unknown>(method: string, params?: Record<string, unknown>) => Promise<T>
  tabKey: string
}) {
  const path = fileTabPath(tabKey)
  const tick = useStore($workspaceChangeTick)
  const activeKey = useStore($workbenchActiveKey)
  const lastTick = useRef(tick)
  const previewRef = useRef<HTMLDivElement | null>(null)
  const findIndex = useRef(0)
  const [fullscreen, setFullscreen] = useState(false)
  const [findOpen, setFindOpen] = useState(false)
  const [findQuery, setFindQuery] = useState('')
  const [findCount, setFindCount] = useState(0)
  const target = useMemo(() => (path ? localPreviewTarget(path) : null), [path])

  // Missing files are struck through in the tab; hidden tabs that changed on
  // disk get an activity dot the next time the workspace settles.
  useEffect(() => {
    if (!path) {return}
    let cancelled = false

    void statDesktopFile(path).then(
      () => {
        if (!cancelled) {markFileMissing(path, false)}
      },
      () => {
        if (!cancelled) {markFileMissing(path, true)}
      }
    )

    return () => {
      cancelled = true
    }
  }, [path, tick])

  useEffect(() => {
    if (!path) {return}
    const key = fileTabKey(path)

    if (activeKey === key) {
      markFileActivity(path, false)
    } else if (tick !== lastTick.current) {
      markFileActivity(path, true)
    }

    lastTick.current = tick
  }, [activeKey, path, tick])

  if (!path || !target) {
    return (
      <div className="flex h-full items-center justify-center p-4 text-center text-[0.72rem] text-muted-foreground">
        This file is not available.
      </div>
    )
  }

  const download = async () => {
    const name = target.label || path.split(/[\\/]/).pop() || 'download'

    try {
      if (target.previewKind === 'image') {
        const dataUrl = await readDesktopFileDataUrl(path)
        const anchor = document.createElement('a')

        anchor.href = dataUrl
        anchor.download = name
        anchor.click()

        return
      }

      const result = await readDesktopFileText(path)
      const url = URL.createObjectURL(new Blob([result.text], { type: 'text/plain;charset=utf-8' }))
      const anchor = document.createElement('a')

      anchor.href = url
      anchor.download = name
      anchor.click()
      URL.revokeObjectURL(url)
    } catch (error) {
      notifyError(error, 'Could not download this file')
    }
  }

  const find = (direction: 1 | -1 = 1) => {
    const root = previewRef.current
    const needle = findQuery.trim()

    if (!root || !needle) {
      setFindCount(0)

      return
    }

    const ranges: Range[] = []
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
    let node = walker.nextNode()

    while (node) {
      const text = node.textContent ?? ''
      const lower = text.toLowerCase()
      const query = needle.toLowerCase()
      let at = lower.indexOf(query)

      while (at !== -1) {
        const range = document.createRange()

        range.setStart(node, at)
        range.setEnd(node, at + needle.length)
        ranges.push(range)
        at = lower.indexOf(query, at + needle.length)
      }

      node = walker.nextNode()
    }

    setFindCount(ranges.length)

    if (ranges.length === 0) {return}
    findIndex.current = (findIndex.current + direction + ranges.length) % ranges.length

    const range = ranges[findIndex.current]
    const selection = window.getSelection()

    selection?.removeAllRanges()
    selection?.addRange(range)
    ;(range.startContainer.parentElement as HTMLElement | null)?.scrollIntoView({ block: 'center' })
  }

  const officeFile = officeExtension(path)
  const planFile = Boolean(path && isPlanPath(path))
  const walkthroughFile = Boolean(path && isWalkthroughPath(path))

  const shell = (
    <div className="flex h-7 shrink-0 items-center gap-1 border-b border-(--ui-stroke-tertiary) bg-(--ui-bg-tertiary) px-1.5">
      <Codicon className="shrink-0 text-(--ui-text-tertiary)" name="file" size="0.72rem" />
      <span className="min-w-0 flex-1 truncate text-[0.66rem] text-(--ui-text-secondary)" title={path}>
        {path}
      </span>
      <Button
        aria-label="Find in file"
        onClick={() => setFindOpen(open => !open)}
        size="icon-xs"
        variant="ghost"
      >
        <Codicon name="search" size="0.72rem" />
      </Button>
      <Button
        aria-label="Open in default app"
        onClick={() => void window.aliceDesktop?.openPath?.(path)}
        size="icon-xs"
        variant="ghost"
      >
        <Codicon name="link-external" size="0.72rem" />
      </Button>
      <Button aria-label="Download file" onClick={() => void download()} size="icon-xs" variant="ghost">
        <Codicon name="download" size="0.72rem" />
      </Button>
      <Button
        aria-label={fullscreen ? 'Exit full screen' : 'Full screen'}
        onClick={() => setFullscreen(value => !value)}
        size="icon-xs"
        variant="ghost"
      >
        <Codicon name={fullscreen ? 'chrome-minimize' : 'screen-full'} size="0.72rem" />
      </Button>
    </div>
  )

  return (
    <div
      className={
        fullscreen
          ? 'fixed inset-0 z-[1200] flex min-h-0 flex-col overflow-hidden bg-(--ui-editor-surface-background)'
          : 'flex h-full min-h-0 flex-col overflow-hidden bg-(--ui-editor-surface-background)'
      }
    >
      {shell}
      {findOpen ? (
        <div className="flex h-7 shrink-0 items-center gap-1 border-b border-(--ui-stroke-tertiary) px-1.5">
          <Codicon name="search" size="0.72rem" />
          <input
            aria-label="Find in file"
            autoFocus
            className="h-5 min-w-0 flex-1 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.68rem] text-foreground outline-none"
            onChange={event => {
              setFindQuery(event.target.value)
              findIndex.current = 0
              setFindCount(0)
            }}
            onKeyDown={event => {
              if (event.key === 'Enter') {
                event.preventDefault()
                find(event.shiftKey ? -1 : 1)
              } else if (event.key === 'Escape') {
                setFindOpen(false)
              }
            }}
            placeholder="Find in file"
            value={findQuery}
          />
          <span className="min-w-8 text-center text-[0.62rem] tabular-nums text-muted-foreground">
            {findCount > 0 ? `${findIndex.current + 1}/${findCount}` : '0'}
          </span>
          <Button aria-label="Previous match" onClick={() => find(-1)} size="icon-xs" variant="ghost">
            <Codicon name="arrow-up" size="0.68rem" />
          </Button>
          <Button aria-label="Next match" onClick={() => find(1)} size="icon-xs" variant="ghost">
            <Codicon name="arrow-down" size="0.68rem" />
          </Button>
        </div>
      ) : null}
      {officeFile ? (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <OfficePreview path={path} reloadKey={tick} />
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden" ref={previewRef}>
          {planFile ? (
            <PlanPreview path={path} requestGateway={requestGateway} />
          ) : walkthroughFile ? (
            <WalkthroughPreview path={path} />
          ) : (
            <Suspense
              fallback={
                <div className="p-4 text-[0.72rem] text-(--ui-text-tertiary)" role="status">
                  Loading preview…
                </div>
              }
            >
              <LocalFilePreview reloadKey={tick} target={target} />
            </Suspense>
          )}
        </div>
      )}
    </div>
  )
}
