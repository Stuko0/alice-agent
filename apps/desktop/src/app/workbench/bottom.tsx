import { useStore } from '@nanostores/react'
import { useRef } from 'react'
import type { PointerEvent as ReactPointerEvent } from 'react'

import { Codicon } from '@/components/ui/codicon'
import { useI18n } from '@/i18n'
import { cn } from '@/lib/utils'
import {
  $workbenchBottomActiveKey,
  $workbenchBottomHeight,
  $workbenchBottomOpen,
  $workbenchBottomTabs,
  type ClosedTabEntry,
  closeWorkbenchTabKey,
  moveWorkbenchTab,
  selectWorkbenchBottomTab,
  setWorkbenchBottomHeight,
  setWorkbenchBottomOpen,
  tabKindFromKey,
  type WorkbenchTabKey
} from '@/store/workbench'

import { acceptsTabDrag, markDragTab, tabKeyFromDrag } from './dnd'
import { disposeWorkbenchEntry, renderWorkbenchEntry, resolveWorkbenchEntry, type WorkbenchRenderContext } from './providers'
import { workbenchTabIcon, workbenchTabTitle } from './tabs'

interface WorkbenchBottomPanelProps {
  chatOpen: boolean
  cwd: string
  overlayOpen: boolean
  requestGateway: <T = unknown>(method: string, params?: Record<string, unknown>) => Promise<T>
  onActivateFile: (path: string) => void
  onActivateFolder: (path: string) => void
}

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

/** The bottom panel: a second strip below the chat that shares the same tabs. */
export function WorkbenchBottomPanel({
  chatOpen,
  cwd,
  overlayOpen,
  requestGateway,
  onActivateFile,
  onActivateFolder
}: WorkbenchBottomPanelProps) {
  const { t } = useI18n()
  const tabs = useStore($workbenchBottomTabs)
  const active = useStore($workbenchBottomActiveKey)
  const open = useStore($workbenchBottomOpen)
  const height = useStore($workbenchBottomHeight)
  const rootRef = useRef<HTMLDivElement | null>(null)
  const visible = open && tabs.length > 0

  if (!open || tabs.length === 0) {return null}

  const ctx: WorkbenchRenderContext = {
    t,
    cwd,
    chatOpen,
    overlayOpen,
    open: visible,
    activeKey: active,
    requestGateway,
    onActivateFile,
    onActivateFolder,
    onOpenTab: key => selectWorkbenchBottomTab(key),
    onCloseTab: (key, closed) => closeWorkbenchTabKey(key, closed ?? closedMeta(key, t)),
    onShowNewTab: () => undefined
  }

  const entry = active ? resolveWorkbenchEntry(active, ctx) : undefined

  const startResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const root = rootRef.current

    if (!root) {return}
    const startY = event.clientY
    const startHeight = height
    const move = (pointer: PointerEvent) => setWorkbenchBottomHeight(startHeight + (startY - pointer.clientY))

    const end = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', end)
    }

    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', end, { once: true })
  }

  return (
    <div
      className="relative shrink-0 border-t border-(--ui-stroke-tertiary) bg-(--ui-bg-sidebar)"
      ref={rootRef}
      style={{ height: visible ? `${height}px` : undefined }}
    >
      {visible ? (
        <div
          aria-orientation="horizontal"
          className="absolute inset-x-0 -top-1 z-10 h-2 cursor-row-resize"
          onPointerDown={startResize}
          role="separator"
        />
      ) : null}
      <div
        className="flex h-7 shrink-0 items-center gap-0.5 overflow-x-auto border-b border-(--ui-stroke-tertiary) px-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        onDragOver={event => {
          if (acceptsTabDrag(event)) {event.preventDefault()}
        }}
        onDrop={event => {
          const source = tabKeyFromDrag(event)

          if (!source) {return}
          event.preventDefault()
          moveWorkbenchTab(source, 'bottom')
        }}
      >
        {tabs.map(key => (
          <div
            className={cn(
              'group/bottom-tab flex h-5 max-w-40 shrink-0 items-center rounded-sm border border-transparent text-[0.66rem]',
              key === active
                ? 'border-(--ui-stroke-secondary) bg-(--ui-bg-tertiary) text-foreground'
                : 'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
            )}
            draggable
            key={key}
            onDragStart={event => markDragTab(event, key)}
            onDrop={event => {
              const source = tabKeyFromDrag(event)

              if (!source || source === key) {return}
              event.preventDefault()
              event.stopPropagation()
              moveWorkbenchTab(source, 'bottom', key)
            }}
          >
            <button
              aria-selected={key === active}
              className="flex min-w-0 flex-1 items-center gap-1 px-1.5"
              onClick={() => selectWorkbenchBottomTab(key)}
              role="tab"
              type="button"
            >
              <Codicon name={workbenchTabIcon(key)} size="0.7rem" />
              <span className="truncate">{workbenchTabTitle(key, t)}</span>
            </button>
            <button
              aria-label={`${t.workbench.closeTab}: ${workbenchTabTitle(key, t)}`}
              className="mr-0.5 grid size-3.5 shrink-0 place-items-center rounded-sm opacity-0 hover:bg-(--ui-control-hover-background) group-hover/bottom-tab:opacity-100"
              onClick={() => {
                closeWorkbenchTabKey(key, closedMeta(key, t))
                disposeWorkbenchEntry(key)
              }}
              type="button"
            >
              <Codicon name="close" size="0.6rem" />
            </button>
          </div>
        ))}
        <span className="flex-1" />
        <button
          aria-label={t.workbench.split}
          className="grid size-5 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover)"
          onClick={() => active && moveWorkbenchTab(active, 'side')}
          type="button"
        >
          <Codicon name="arrow-up" size="0.7rem" />
        </button>
        <button
          aria-label={t.workbench.hideBottom}
          className="grid size-5 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover)"
          onClick={() => setWorkbenchBottomOpen(false)}
          type="button"
        >
          <Codicon name="chevron-down" size="0.7rem" />
        </button>
      </div>
      {visible && entry ? (
        <div className="min-h-0 flex-1 overflow-hidden" id={`workbench-bottom-panel-${entry.key}`} role="tabpanel">
          {renderWorkbenchEntry(entry, ctx)}
        </div>
      ) : null}
    </div>
  )
}
