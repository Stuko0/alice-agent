import { useStore } from '@nanostores/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'

import { $terminals, renameTerminal } from '@/app/right-sidebar/terminal/terminals'
import { ErrorBoundary } from '@/components/error-boundary'
import { Codicon } from '@/components/ui/codicon'
import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger
} from '@/components/ui/context-menu'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { useMediaQuery } from '@/hooks/use-media-query'
import { useI18n } from '@/i18n'
import { cn } from '@/lib/utils'
import { $browserTabs, $browserUnread } from '@/store/browser-tabs'
import { $paneWidthOverride } from '@/store/panes'
import { $currentUsage } from '@/store/session'
import {
  $workbenchActiveKey,
  $workbenchClosed,
  $workbenchOpen,
  $workbenchPinned,
  $workbenchSplitActiveKey,
  $workbenchSplitRatio,
  $workbenchSplitTabs,
  $workbenchStrip,
  $workbenchTabs,
  $workbenchWidths,
  type ClosedTabEntry,
  closeWorkbenchTabKey,
  type CoreWorkbenchTab,
  moveWorkbenchTab,
  reopenClosedWorkbenchTab,
  reopenLastClosedWorkbenchTab,
  selectWorkbenchSplitTab,
  selectWorkbenchTab,
  selectWorkbenchTabKey,
  setWorkbenchSplitRatio,
  showWorkbenchNewTab,
  tabKindFromKey,
  toggleWorkbenchPin,
  WORKBENCH_PANE_ID,
  WORKBENCH_TABS,
  type WorkbenchTabKey
} from '@/store/workbench'

import { $activeBrowserTabId } from '@/store/browser-tabs'

import { BrowserPane } from '../browser'
import { SIDEBAR_COLLAPSE_MEDIA_QUERY } from '../layout-constants'

import { acceptsTabDrag, markDragTab, tabKeyFromDrag } from './dnd'
import { $fileActivity, $missingFiles, clearFileState, fileTabPath } from './files'
import { WorkbenchNarrowSwitcher } from './narrow-switcher'
import {
  disposeWorkbenchEntry,
  renderWorkbenchEntry,
  resolveWorkbenchEntry,
  type WorkbenchRenderContext
} from './providers'
import { WORKBENCH_TAB_META, WORKBENCH_TAB_ORDER, workbenchTabIcon, workbenchTabTitle } from './tabs'
import { usePaneWidthSync } from './use-pane-width-sync'
import { markWorkbenchUserInteraction } from './workbench-governor'

function closedMeta(key: WorkbenchTabKey, t: ReturnType<typeof useI18n>['t']): ClosedTabEntry {
  return {
    key,
    title: workbenchTabTitle(key, t),
    icon: workbenchTabIcon(key),
    detail: tabKindFromKey(key),
    data: key,
    closedAt: Date.now()
  }
}

/** The tab strip, rendered in the drawer header so it never eats content height. */
export function WorkbenchTabs() {
  const { t } = useI18n()
  const tabs = useStore($workbenchStrip)
  const active = useStore($workbenchActiveKey)
  const open = useStore($workbenchOpen)
  const pinned = useStore($workbenchPinned)
  const closed = useStore($workbenchClosed)
  const unread = useStore($browserUnread)
  const usage = useStore($currentUsage)
  const missingFiles = useStore($missingFiles)
  const fileActivity = useStore($fileActivity)
  const [renamingKey, setRenamingKey] = useState<WorkbenchTabKey | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  // Subscribe so a terminal's resolved shell / a page title re-renders its tab.
  useStore($terminals)
  useStore($browserTabs)

  const newTabActive = open && active === null
  const selectedIndex = Math.max(0, tabs.findIndex(key => key === active))

  const focusTab = (key: WorkbenchTabKey) => {
    window.requestAnimationFrame(() => {
      document.querySelector<HTMLElement>(`[data-workbench-tab="${CSS.escape(key)}"]`)?.focus()
    })
  }

  const select = (key: WorkbenchTabKey) => {
    selectWorkbenchTabKey(key)
    focusTab(key)
  }

  const close = (key: WorkbenchTabKey) => {
    const next = tabs[tabs.indexOf(key) + 1] ?? tabs[tabs.indexOf(key) - 1]
    closeWorkbenchTabKey(key, closedMeta(key, t))
    disposeWorkbenchEntry(key)
    clearFileState(key)

    if (next) {focusTab(next)}
  }

  const closeOthers = (key: WorkbenchTabKey) => {
    tabs
      .filter(item => item !== key)
      .forEach(item => {
        closeWorkbenchTabKey(item, closedMeta(item, t))
        disposeWorkbenchEntry(item)
        clearFileState(item)
      })
    select(key)
  }

  const closeSide = (key: WorkbenchTabKey, side: 'left' | 'right') => {
    const index = tabs.indexOf(key)
    const victims = side === 'left' ? tabs.slice(0, index) : tabs.slice(index + 1)
    victims.forEach(item => {
      closeWorkbenchTabKey(item, closedMeta(item, t))
      disposeWorkbenchEntry(item)
      clearFileState(item)
    })
    select(key)
  }

  const commitRename = () => {
    if (!renamingKey) {return}
    const id = renamingKey.slice('terminal:'.length)

    if (renamingKey.startsWith('terminal:') && renameDraft.trim()) {
      renameTerminal(id, renameDraft)
    }

    setRenamingKey(null)
  }

  const onKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (tabs.length === 0) {return}

    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      event.preventDefault()
      const delta = event.key === 'ArrowRight' ? 1 : -1
      const index = selectedIndex === -1 ? (delta > 0 ? 0 : tabs.length - 1) : selectedIndex + delta
      const next = tabs[Math.max(0, Math.min(tabs.length - 1, index))]

      if (next) {select(next)}

      return
    }

    if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault()
      const next = event.key === 'Home' ? tabs[0] : tabs[tabs.length - 1]

      if (next) {select(next)}

      return
    }

    if ((event.key === 'Delete' || event.key === 'Backspace') && active) {
      event.preventDefault()
      close(active)
    }
  }

  const narrow = useMediaQuery(SIDEBAR_COLLAPSE_MEDIA_QUERY)

  const addMenu = (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              aria-label={t.workbench.addTab}
              className="grid size-6 shrink-0 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
              type="button"
            >
              <Codicon name="add" size="0.85rem" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            <DropdownMenuItem onSelect={showWorkbenchNewTab}>
              <Codicon name="add" />
              {t.workbench.newTab}
            </DropdownMenuItem>
            {active ? (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuLabel>{t.workbench.tabsAria}</DropdownMenuLabel>
                <DropdownMenuItem
                  disabled={tabs.length < 2}
                  onSelect={() => moveWorkbenchTab(active, 'split')}
                >
                  <Codicon name="split-horizontal" />
                  {t.workbench.split}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => moveWorkbenchTab(active, 'bottom')}>
                  <Codicon name="layout-sidebar-right" />
                  {t.workbench.bottom}
                </DropdownMenuItem>
              </>
            ) : null}
            <DropdownMenuSeparator />
            <DropdownMenuLabel>{t.workbench.tabsAria}</DropdownMenuLabel>
            {WORKBENCH_TAB_ORDER.map(kind => (
              <DropdownMenuItem key={kind} onSelect={() => selectWorkbenchTab(kind)}>
                <Codicon name={WORKBENCH_TAB_META[kind].icon} />
                {t.workbench[kind]}
              </DropdownMenuItem>
            ))}
            {closed.length > 0 ? (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={reopenLastClosedWorkbenchTab}>
                  <Codicon name="history" />
                  {t.workbench.reopenClosed}
                </DropdownMenuItem>
              </>
            ) : null}
          </DropdownMenuContent>
        </DropdownMenu>
  )

  if (narrow) {
    return <WorkbenchNarrowSwitcher addMenu={addMenu} />
  }

  return (
    <div aria-label={t.workbench.aria} className="flex min-w-0 items-center gap-1" onKeyDown={onKeyDown} role="tablist">
      <div
        className="flex min-w-0 max-w-[min(52vw,34rem)] items-center gap-0.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        onDragOver={event => {
          if (acceptsTabDrag(event)) {event.preventDefault()}
        }}
        onDrop={event => {
          const source = tabKeyFromDrag(event)

          if (!source) {return}
          event.preventDefault()
          moveWorkbenchTab(source, 'side')
        }}
      >
        {newTabActive || (open && tabs.length === 0) ? (
          <button
            aria-selected={newTabActive}
            className="flex h-6 shrink-0 items-center gap-1 rounded-sm bg-(--ui-bg-tertiary) px-1.5 text-[0.7rem] text-foreground"
            onClick={showWorkbenchNewTab}
            role="tab"
            type="button"
          >
            <Codicon name="add" size="0.75rem" />
            <span className="hidden lg:inline">{t.workbench.newTab}</span>
          </button>
        ) : null}

        {tabs.map(key => {
          const kind = tabKindFromKey(key)
          const isActive = open && key === active
          const isPinned = pinned.includes(key)
          const title = workbenchTabTitle(key, t)
          const showUnread = kind === 'browser' && unread > 0
          const path = kind === 'file' ? fileTabPath(key) : null
          const isMissing = path ? Boolean(missingFiles[path]) : false
          const hasActivity = path ? Boolean(fileActivity[path]) : false

          return (
            <ContextMenu key={key}>
              <ContextMenuTrigger asChild>
                <div
                  className={cn(
                    'group/tab flex h-6 max-w-44 shrink-0 items-center rounded-sm border border-transparent',
                    isActive
                      ? 'border-(--ui-stroke-secondary) bg-(--ui-bg-tertiary) text-foreground'
                      : 'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground',
                    isMissing && 'line-through opacity-60'
                  )}
                  draggable={renamingKey !== key}
                  onDragOver={event => {
                    if (acceptsTabDrag(event)) {event.preventDefault()}
                  }}
                  onDragStart={event => markDragTab(event, key)}
                  onDrop={event => {
                    const source = tabKeyFromDrag(event)

                    if (!source || source === key) {return}
                    event.preventDefault()
                    event.stopPropagation()
                    moveWorkbenchTab(source, 'side', key)
                  }}
                >
                  {renamingKey === key ? (
                    <input
                      aria-label={t.workbench.terminal}
                      autoFocus
                      className="h-5 min-w-20 max-w-36 rounded-sm border border-(--ui-stroke-secondary) bg-(--ui-bg-elevated) px-1 text-[0.68rem] text-foreground outline-none"
                      onBlur={commitRename}
                      onChange={event => setRenameDraft(event.target.value)}
                      onClick={event => event.stopPropagation()}
                      onDoubleClick={event => event.stopPropagation()}
                      onKeyDown={event => {
                        event.stopPropagation()

                        if (event.key === 'Enter') {
                          event.preventDefault()
                          commitRename()
                        } else if (event.key === 'Escape') {
                          event.preventDefault()
                          setRenamingKey(null)
                        }
                      }}
                      spellCheck={false}
                      value={renameDraft}
                    />
                  ) : (
                    <button
                      aria-controls={isActive ? `workbench-panel-${key}` : undefined}
                      aria-selected={isActive}
                      className="flex min-w-0 flex-1 items-center gap-1 px-1.5 text-[0.7rem]"
                      data-workbench-tab={key}
                      onAuxClick={event => {
                        if (event.button === 1) {
                          event.preventDefault()
                          close(key)
                        }
                      }}
                      onClick={() => select(key)}
                      onDoubleClick={() => {
                        if (!kind.startsWith('terminal:') || kind === 'terminal:main') {return}
                        setRenamingKey(key)
                        setRenameDraft(title)
                      }}
                      role="tab"
                      tabIndex={isActive ? 0 : -1}
                      title={title}
                      type="button"
                    >
                      <Codicon name={workbenchTabIcon(key)} size="0.75rem" />
                      <span className="hidden truncate md:inline">{title}</span>
                      {hasActivity ? (
                        <span className="size-1.5 shrink-0 rounded-full bg-(--state-info, #3b82f6)" title="Changed on disk" />
                      ) : null}
                      {kind === 'context' && (usage.context_percent ?? 0) > 0 ? (
                        <span className="tabular-nums text-[0.58rem] text-muted-foreground">
                          {Math.round(usage.context_percent ?? 0)}%
                        </span>
                      ) : null}
                      {showUnread ? (
                        <span className="ml-0.5 min-w-3 rounded-full bg-(--theme-primary) px-1 text-center text-[0.55rem] leading-3 text-background tabular-nums">
                          {unread}
                        </span>
                      ) : null}
                    </button>
                  )}
                  {!isPinned ? (
                    <button
                      aria-label={`${t.workbench.closeTab}: ${title}`}
                      className="mr-0.5 grid size-4 shrink-0 place-items-center rounded-sm text-(--ui-text-tertiary) opacity-0 hover:bg-(--ui-control-hover-background) hover:text-foreground group-hover/tab:opacity-100 focus-visible:opacity-100"
                      onClick={event => {
                        event.stopPropagation()
                        close(key)
                      }}
                      type="button"
                    >
                      <Codicon name="close" size="0.65rem" />
                    </button>
                  ) : null}
                </div>
              </ContextMenuTrigger>
              <ContextMenuContent>
                <ContextMenuItem onSelect={() => close(key)}>{t.workbench.closeTab}</ContextMenuItem>
                <ContextMenuItem onSelect={() => closeOthers(key)}>{t.workbench.closeOthers}</ContextMenuItem>
                <ContextMenuItem disabled={tabs.indexOf(key) === 0} onSelect={() => closeSide(key, 'left')}>
                  {t.workbench.closeLeft}
                </ContextMenuItem>
                <ContextMenuItem
                  disabled={tabs.indexOf(key) === tabs.length - 1}
                  onSelect={() => closeSide(key, 'right')}
                >
                  {t.workbench.closeRight}
                </ContextMenuItem>
                <ContextMenuSeparator />
                <ContextMenuItem onSelect={() => toggleWorkbenchPin(key)}>
                  {isPinned ? t.workbench.unpin : t.workbench.pin}
                </ContextMenuItem>
                <ContextMenuItem disabled={tabs.length < 2} onSelect={() => moveWorkbenchTab(key, 'split')}>
                  {t.workbench.split}
                </ContextMenuItem>
                <ContextMenuItem onSelect={() => moveWorkbenchTab(key, 'bottom')}>
                  {t.workbench.bottom}
                </ContextMenuItem>
              </ContextMenuContent>
            </ContextMenu>
          )
        })}
      </div>

      {addMenu}
    </div>
  )
}

interface WorkbenchPaneProps {
  chatOpen: boolean
  /** A root overlay (settings, palette) is covering the shell. */
  overlayOpen: boolean
  /** Active session workspace; switching it remounts the repo-backed tabs. */
  cwd: string
  requestGateway: <T = unknown>(method: string, params?: Record<string, unknown>) => Promise<T>
  onActivateFile: (path: string) => void
  onActivateFolder: (path: string) => void
}

/**
 * The panel host: one mounted render per visited tab, all kept alive so
 * switching tabs preserves diff selection, tree expansion, terminal viewport
 * and the browser page. Covers the side strip, the split pane and the bottom
 * pane as they come online.
 */
export function WorkbenchPane({
  chatOpen,
  cwd,
  overlayOpen,
  requestGateway,
  onActivateFile,
  onActivateFolder
}: WorkbenchPaneProps) {
  const { t } = useI18n()
  const tabs = useStore($workbenchTabs)
  const active = useStore($workbenchActiveKey)
  const open = useStore($workbenchOpen)
  const splitTabs = useStore($workbenchSplitTabs)
  const splitActive = useStore($workbenchSplitActiveKey)
  const splitRatio = useStore($workbenchSplitRatio)
  const [mounted, setMounted] = useState<WorkbenchTabKey[]>(() => (active ? [active] : []))
  const [splitMounted, setSplitMounted] = useState<WorkbenchTabKey[]>(() => (splitActive ? [splitActive] : []))
  const stackRef = useRef<HTMLDivElement | null>(null)
  const widths = useStore($workbenchWidths)
  const paneWidth = useStore($paneWidthOverride(WORKBENCH_PANE_ID))
  const activeKind = active ? tabKindFromKey(active) : null

  // The shared browser host follows the active browser tab. Setting the id
  // (instead of activating through the tab panel) is what keeps the surface
  // mounted across browser-tab switches.
  const activeBrowserId = active?.startsWith('browser:') ? active.slice('browser:'.length) : null

  useEffect(() => {
    if (activeBrowserId) {
      $activeBrowserTabId.set(activeBrowserId)
    }
  }, [activeBrowserId])

  useMountTabs(setMounted, tabs, active)
  useMountTabs(setSplitMounted, splitTabs, splitActive)

  // A panel may remember its own width (Review's split diff wants more room
  // than Files). The pane stays the single resizable drawer; this swaps the
  // drag override when the active panel changes and remembers user resizes.
  usePaneWidthSync(activeKind, paneWidth, widths)

  const baseCtx: Omit<WorkbenchRenderContext, 'activeKey'> = {
    t,
    cwd,
    chatOpen,
    overlayOpen,
    open,
    requestGateway,
    onActivateFile,
    onActivateFolder,
    onOpenTab: key => selectWorkbenchTabKey(key),
    onCloseTab: (key, closed) => closeWorkbenchTabKey(key, closed ?? closedMeta(key, t)),
    onShowNewTab: showWorkbenchNewTab
  }

  const renderPane = (keys: WorkbenchTabKey[], current: WorkbenchTabKey | null, pane: 'main' | 'split') => {
    const visibleKey = open ? current : null

    if (!visibleKey) {return null}

    const ctx: WorkbenchRenderContext = { ...baseCtx, activeKey: visibleKey }
    // The main pane hosts ONE browser surface for all browser tabs; per-tab
    // entries are skipped there so switching tabs cannot remount the stream.
    const hosted = pane === 'main'
    const hasBrowser = hosted && keys.some(key => key.startsWith('browser:'))
    const browserVisible = hosted && visibleKey.startsWith('browser:')

    return (
      <>
        {keys.map(key => {
          if (hosted && key.startsWith('browser:')) {return null}

      const entry = resolveWorkbenchEntry(key, ctx)

      if (!entry) {return null}
      const visible = open && key === visibleKey

      return (
        <div
          aria-hidden={!visible || undefined}
          className={cn('min-h-0 min-w-0 flex-1 flex-col', visible ? 'flex' : 'hidden')}
          id={`workbench-panel-${key}`}
          key={key}
          role="tabpanel"
        >
          <ErrorBoundary
            fallback={({ error, reset }) => (
              <div className="flex h-full flex-col items-center justify-center gap-2 p-4 text-center">
                <div className="text-[0.72rem] font-medium text-foreground">{entry.title}</div>
                <div className="max-w-64 break-words text-[0.66rem] text-muted-foreground">{error.message}</div>
                <button
                  className="rounded-sm px-2 py-0.5 text-[0.68rem] font-medium text-foreground hover:bg-(--chrome-action-hover)"
                  onClick={reset}
                  type="button"
                >
                  {t.common.retry}
                </button>
              </div>
            )}
            label={`workbench-${entry.kind}`}
          >
            {renderWorkbenchEntry(entry, ctx)}
          </ErrorBoundary>
        </div>
      )
        })}
        {hasBrowser ? (
          <div
            className={cn('min-h-0 min-w-0 flex-1 flex-col', browserVisible ? 'flex' : 'hidden')}
            data-slot="browser-host"
            key="browser-host"
          >
            <BrowserPane showTabStrip={false} visible />
          </div>
        ) : null}
      </>
    )
  }

  const startSplitDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const stack = stackRef.current

    if (!stack) {return}

    const rect = stack.getBoundingClientRect()

    const move = (pointer: PointerEvent) => {
      setWorkbenchSplitRatio((rect.bottom - pointer.clientY) / rect.height)
    }

    const end = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', end)
    }

    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', end, { once: true })
  }

  const sideVisible = open ? active : null
  const splitVisible = open ? (splitActive ?? splitTabs[0] ?? null) : null

  return (
    <div
      className="flex h-full min-h-0 min-w-0 flex-col"
      onPointerDownCapture={() => markWorkbenchUserInteraction()}
      ref={stackRef}
    >
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {sideVisible ? (
          renderPane(mounted, sideVisible, 'main')
        ) : (
          <NewTabPage ctx={{ ...baseCtx, activeKey: null }} />
        )}
      </div>

      {splitTabs.length > 0 ? (
        <>
          <div
            aria-orientation="horizontal"
            className="group/split-sash relative h-px shrink-0 cursor-row-resize bg-(--ui-stroke-tertiary) hover:bg-(--accent-text)"
            onPointerDown={startSplitDrag}
            role="separator"
          >
            <span className="absolute inset-x-0 -top-1 h-2" />
          </div>
          <div
            className="flex min-h-0 shrink-0 flex-col border-t border-(--ui-stroke-tertiary)"
            style={{ flexBasis: `${Math.round(splitRatio * 100)}%` }}
          >
            <SplitTabStrip active={splitVisible} tabs={splitTabs} />
            <div className="flex min-h-0 min-w-0 flex-1 flex-col">
              {splitVisible ? renderPane(splitMounted, splitVisible, 'split') : null}
            </div>
          </div>
        </>
      ) : null}
    </div>
  )
}

function useMountTabs(
  setMounted: (updater: (current: WorkbenchTabKey[]) => WorkbenchTabKey[]) => void,
  tabs: readonly WorkbenchTabKey[],
  active: WorkbenchTabKey | null
) {
  useEffect(() => {
    setMounted(current => {
      const live = current.filter(key => tabs.includes(key))

      if (!active || !tabs.includes(active) || live.includes(active)) {return live}

      return [...live, active]
    })
  }, [active, setMounted, tabs])
}

function SplitTabStrip({ active, tabs }: { active: WorkbenchTabKey | null; tabs: readonly WorkbenchTabKey[] }) {
  const { t } = useI18n()

  return (
    <div
      className="flex h-7 shrink-0 items-center gap-0.5 overflow-x-auto border-b border-(--ui-stroke-tertiary) px-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      onDragOver={event => {
        if (acceptsTabDrag(event)) {event.preventDefault()}
      }}
      onDrop={event => {
        const source = tabKeyFromDrag(event)

        if (!source) {return}
        event.preventDefault()
        moveWorkbenchTab(source, 'split')
      }}
    >
      {tabs.map(key => {
        const title = workbenchTabTitle(key, t)

        return (
          <ContextMenu key={key}>
            <ContextMenuTrigger asChild>
              <div
                className={cn(
                  'group/split-tab flex h-5 max-w-40 shrink-0 items-center rounded-sm border border-transparent text-[0.66rem]',
                  key === active
                    ? 'border-(--ui-stroke-secondary) bg-(--ui-bg-tertiary) text-foreground'
                    : 'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
                )}
                draggable
                onDragStart={event => markDragTab(event, key)}
                onDrop={event => {
                  const source = tabKeyFromDrag(event)

                  if (!source || source === key) {return}
                  event.preventDefault()
                  event.stopPropagation()
                  moveWorkbenchTab(source, 'split', key)
                }}
              >
                <button
                  aria-selected={key === active}
                  className="flex min-w-0 flex-1 items-center gap-1 px-1.5"
                  onClick={() => selectWorkbenchSplitTab(key)}
                  role="tab"
                  type="button"
                >
                  <Codicon name={workbenchTabIcon(key)} size="0.7rem" />
                  <span className="truncate">{title}</span>
                </button>
                <button
                  aria-label={`${t.workbench.closeTab}: ${title}`}
                  className="mr-0.5 grid size-3.5 shrink-0 place-items-center rounded-sm opacity-0 hover:bg-(--ui-control-hover-background) group-hover/split-tab:opacity-100"
                  onClick={() => {
                    closeWorkbenchTabKey(key, closedMeta(key, t))
                    disposeWorkbenchEntry(key)
                  }}
                  type="button"
                >
                  <Codicon name="close" size="0.6rem" />
                </button>
              </div>
            </ContextMenuTrigger>
            <ContextMenuContent>
              <ContextMenuItem onSelect={() => moveWorkbenchTab(key, 'side')}>
                {t.workbench.split}
              </ContextMenuItem>
              <ContextMenuItem onSelect={() => closeWorkbenchTabKey(key, closedMeta(key, t))}>
                {t.workbench.closeTab}
              </ContextMenuItem>
            </ContextMenuContent>
          </ContextMenu>
        )
      })}
    </div>
  )
}

function NewTabPage({ ctx }: { ctx: WorkbenchRenderContext }) {
  const { t } = useI18n()
  const closed = useStore($workbenchClosed)
  const tabs = useStore($workbenchTabs)
  const opened = useMemo(() => new Set(tabs.map(kind => tabKindFromKey(kind))), [tabs])
  const [closedQuery, setClosedQuery] = useState('')
  const query = closedQuery.trim().toLowerCase()

  const recent = query
    ? closed.filter(entry => entry.title.toLowerCase().includes(query) || (entry.detail ?? '').toLowerCase().includes(query))
    : closed

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[560px] flex-col gap-4 px-6 py-10">
        <div className="flex flex-col gap-1">
          <div className="text-[0.9rem] font-medium text-foreground">{t.workbench.emptyTitle}</div>
          <div className="text-[0.72rem] leading-relaxed text-muted-foreground">{t.workbench.emptyBody}</div>
        </div>

        <div className="grid gap-1.5">
          {WORKBENCH_TAB_ORDER.map(kind => (
            <Launcher
              active={opened.has(kind)}
              icon={WORKBENCH_TAB_META[kind].icon}
              key={kind}
              label={t.workbench[kind]}
              onSelect={() => selectWorkbenchTab(kind)}
            />
          ))}
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="text-[0.66rem] font-medium uppercase tracking-[0.08em] text-muted-foreground/80">
            {t.workbench.recentlyClosed}
          </div>
          {closed.length > 0 ? (
            <input
              aria-label={t.workbench.recentlyClosed}
              className="h-6 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.68rem] text-foreground outline-none placeholder:text-(--ui-text-tertiary)"
              onChange={event => setClosedQuery(event.target.value)}
              placeholder={t.workbench.recentlyClosed}
              value={closedQuery}
            />
          ) : null}
          {closed.length === 0 ? (
            <div className="text-[0.7rem] text-muted-foreground/60">{t.workbench.noRecentlyClosed}</div>
          ) : recent.length === 0 ? (
            <div className="text-[0.7rem] text-muted-foreground/60">{t.workbench.searchEmpty}</div>
          ) : (
            recent.slice(0, 8).map(entry => (
              <button
                className="flex items-center gap-2 rounded-md border border-(--ui-stroke-tertiary) px-2.5 py-1.5 text-left text-[0.72rem] text-(--ui-text-secondary) hover:bg-(--chrome-action-hover) hover:text-foreground"
                key={entry.key}
                onClick={() => reopenClosedWorkbenchTab(entry.key)}
                type="button"
              >
                <Codicon name={entry.icon || 'history'} size="0.75rem" />
                <span className="min-w-0 flex-1 truncate">{entry.title}</span>
                {entry.detail ? (
                  <span className="max-w-28 shrink-0 truncate text-[0.62rem] text-muted-foreground">
                    {entry.detail}
                  </span>
                ) : null}
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  )
}

function Launcher({
  active,
  icon,
  label,
  onSelect
}: {
  active?: boolean
  icon: string
  label: string
  onSelect: () => void
}) {
  return (
    <button
      className="flex h-10 w-full items-center justify-between gap-3 rounded-md border border-(--ui-stroke-tertiary) px-3 text-left text-[0.78rem] text-(--ui-text-secondary) hover:bg-(--chrome-action-hover) hover:text-foreground"
      onClick={onSelect}
      type="button"
    >
      <span className="flex min-w-0 items-center gap-2">
        <Codicon name={icon} size="0.85rem" />
        <span className="truncate">{label}</span>
      </span>
      {active ? <span aria-hidden="true" className="size-1.5 rounded-full bg-(--ui-green)" title="Open" /> : null}
    </button>
  )
}

// Keep the legacy export shape for composition tests and any older caller.
export { WORKBENCH_TABS }
export type { CoreWorkbenchTab }
