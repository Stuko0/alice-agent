import { useStore } from '@nanostores/react'
import { type ReactNode, useEffect, useRef, useState } from 'react'

import { Codicon } from '@/components/ui/codicon'
import { cn } from '@/lib/utils'
import {
  $workbenchSidebars,
  setWorkbenchSidebar,
  type WorkbenchSidebarState
} from '@/store/workbench'

interface SidebarFilter {
  ariaLabel: string
  placeholder: string
  value: string
  onChange: (value: string) => void
  onKeyDown?: (event: React.KeyboardEvent<HTMLInputElement>) => void
}

interface SidebarMode {
  treeLabel: string
  listLabel: string
  value: 'tree' | 'list'
  onChange: (value: 'tree' | 'list') => void
}

export interface WorkbenchSidebarProps {
  id: string
  title: string
  icon?: string
  /** Rendered next to the title (file count, diff stats, provider chip…). */
  stats?: ReactNode
  /** Header actions (stage all, revert, refresh, close…). */
  actions?: ReactNode
  /** A row between the header and the filter (scope selector, diff controls…). */
  toolbar?: ReactNode
  filter?: SidebarFilter
  mode?: SidebarMode
  /** Collapse/expand labels for the width toggle and narrow overlay. */
  expandLabel: string
  collapseLabel: string
  /** Optional control to dock the sidebar on the other edge. */
  switchSideLabel?: string
  /** Label for the narrow overlay toggle (defaults to the title). */
  toggleLabel?: string
  /** Open the overlay by default in narrow panels (Files/Review). */
  defaultNarrowOpen?: boolean
  /** The sidebar body (tree, list, search results…). */
  children: ReactNode
  /** The panel's main region (diff, hint, preview…). */
  main: ReactNode
}

const NARROW_WIDTH = 560

function clampWidth(width: number, container: number): number {
  const max = Math.min(420, Math.max(160, container - 200))

  return Math.min(max, Math.max(160, Math.round(width)))
}

/**
 * The inner sidebar shared by Review and Files.
 *
 * Wide panels dock the sidebar next to their content with a draggable width;
 * narrow panels (the workbench drawer on a small window) keep the content
 * visible and open the same sidebar as an overlay. Width, edge and mode are
 * persisted per panel id so each panel can feel different without a second
 * layout system.
 */
export function WorkbenchSidebar({
  id,
  title,
  icon,
  stats,
  actions,
  toolbar,
  filter,
  mode,
  expandLabel,
  collapseLabel,
  switchSideLabel,
  toggleLabel,
  // Off by default: narrowing the pane (e.g. while dragging its sash) used to
  // pop the tree open over the preview. The toggle in the header is still there
  // when the user wants the tree.
  defaultNarrowOpen = false,
  children,
  main
}: WorkbenchSidebarProps) {
  const sidebars = useStore($workbenchSidebars)

  const state: WorkbenchSidebarState = sidebars[id] ?? {
    width: 240,
    side: 'left',
    collapsed: false,
    mode: 'tree'
  }

  const rootRef = useRef<HTMLDivElement | null>(null)
  const [containerWidth, setContainerWidth] = useState(0)
  const [overlayOpen, setOverlayOpen] = useState(false)
  const userToggledRef = useRef(false)
  const narrow = containerWidth > 0 && containerWidth < NARROW_WIDTH

  useEffect(() => {
    const element = rootRef.current

    if (!element) {return}

    const observer = new ResizeObserver(entries => {
      const entry = entries[0]

      if (entry) {setContainerWidth(entry.contentRect.width)}
    })

    const initial = element.getBoundingClientRect().width

    if (initial > 0) {setContainerWidth(initial)}
    observer.observe(element)

    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!narrow) {
      setOverlayOpen(false)

      return
    }

    // Files and Review are navigation-first: in a narrow drawer their tree is
    // the primary content, so open it instead of showing an empty preview.
    if (!userToggledRef.current && defaultNarrowOpen && !state.collapsed) {
      setOverlayOpen(true)
    }
  }, [defaultNarrowOpen, narrow, state.collapsed])

  const sidebarVisible = narrow ? overlayOpen : !state.collapsed

  const startResize = (event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault()

    const root = rootRef.current

    if (!root) {return}

    const rect = root.getBoundingClientRect()
    const left = rect.left
    const right = rect.right

    const move = (pointer: PointerEvent) => {
      const next =
        state.side === 'left' ? pointer.clientX - left : right - pointer.clientX

      setWorkbenchSidebar(id, { width: clampWidth(next, rect.width) })
    }

    const end = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', end)
    }

    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', end, { once: true })
  }

  const sidebar = (
    <aside
      aria-label={title}
      className={cn(
        'flex min-h-0 min-w-0 flex-col overflow-hidden bg-(--ui-sidebar-surface-background) text-(--ui-text-tertiary)',
        narrow
          ? 'absolute inset-y-0 z-30 w-[min(84%,20rem)] shadow-2xl'
          : state.side === 'left'
            ? 'shrink-0 border-r'
            : 'shrink-0 border-l',
        narrow && state.side === 'left' && 'left-0',
        narrow && state.side === 'right' && 'right-0',
        !narrow && 'border-(--ui-stroke-tertiary)'
      )}
      style={narrow ? undefined : { width: state.width }}
    >
      <div className="flex h-8 shrink-0 items-center gap-1 border-b border-(--ui-stroke-tertiary) px-2">
        {icon ? <Codicon name={icon} size="0.8rem" /> : null}
        <span className="min-w-0 truncate text-[0.72rem] font-medium text-foreground">{title}</span>
        {stats}
        <div className="ml-auto flex items-center gap-0.5">
          {mode ? (
            <button
              aria-label={mode.value === 'tree' ? mode.listLabel : mode.treeLabel}
              className="grid size-5 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
              onClick={() => mode.onChange(mode.value === 'tree' ? 'list' : 'tree')}
              title={mode.value === 'tree' ? mode.listLabel : mode.treeLabel}
              type="button"
            >
              <Codicon name={mode.value === 'tree' ? 'list-flat' : 'list-tree'} size="0.8rem" />
            </button>
          ) : null}
          {actions}
          {switchSideLabel ? (
            <button
              aria-label={switchSideLabel}
              className="grid size-5 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
              onClick={() =>
                setWorkbenchSidebar(id, { side: state.side === 'left' ? 'right' : 'left' })
              }
              title={switchSideLabel}
              type="button"
            >
              <Codicon name="layout-sidebar-right" size="0.8rem" />
            </button>
          ) : null}
          <button
            aria-label={narrow ? collapseLabel : state.collapsed ? expandLabel : collapseLabel}
            className="grid size-5 place-items-center rounded-sm text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
            onClick={() => {
              if (narrow) {
                userToggledRef.current = true
                setOverlayOpen(false)
              } else {
                setWorkbenchSidebar(id, { collapsed: !state.collapsed })
              }
            }}
            title={narrow ? collapseLabel : state.collapsed ? expandLabel : collapseLabel}
            type="button"
          >
            <Codicon
              name={
                narrow
                  ? 'close'
                  : state.collapsed
                    ? state.side === 'left'
                      ? 'chevron-right'
                      : 'chevron-left'
                    : state.side === 'left'
                      ? 'chevron-left'
                      : 'chevron-right'
              }
              size="0.8rem"
            />
          </button>
        </div>
      </div>

      {filter ? (
        <div className="flex h-8 shrink-0 items-center gap-1 border-b border-(--ui-stroke-tertiary) px-2">
          <input
            aria-label={filter.ariaLabel}
            className="h-5 min-w-0 flex-1 rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.66rem] text-foreground outline-none placeholder:text-(--ui-text-tertiary) focus:border-(--ui-stroke-secondary)"
            onChange={event => filter.onChange(event.target.value)}
            onKeyDown={filter.onKeyDown}
            placeholder={filter.placeholder}
            spellCheck={false}
            value={filter.value}
          />
        </div>
      ) : null}

      {toolbar ? (
        <div className="flex h-7 shrink-0 items-center gap-1 border-b border-(--ui-stroke-tertiary) px-1.5">
          {toolbar}
        </div>
      ) : null}

      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">{children}</div>

      {!narrow ? (
        <div
          aria-label={title}
          aria-orientation="vertical"
          className={cn(
            'absolute inset-y-0 z-10 w-1 cursor-col-resize opacity-0 hover:bg-(--accent-text) hover:opacity-40',
            state.side === 'left' ? 'right-0' : 'left-0'
          )}
          onPointerDown={startResize}
          role="separator"
        />
      ) : null}
    </aside>
  )

  return (
    <div className="relative flex h-full min-h-0 min-w-0 flex-1" ref={rootRef}>
      {state.side === 'left' ? (
        <>
          {sidebarVisible ? sidebar : null}
          {!narrow && state.collapsed ? (
            <button
              aria-label={expandLabel}
              className="flex w-6 shrink-0 items-center justify-center border-r border-(--ui-stroke-tertiary) text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
              onClick={() => setWorkbenchSidebar(id, { collapsed: false })}
              title={expandLabel}
              type="button"
            >
              <Codicon name="chevron-right" size="0.8rem" />
            </button>
          ) : null}
        </>
      ) : null}

      <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
        {narrow ? (
          <div className="flex h-7 shrink-0 items-center gap-1 border-b border-(--ui-stroke-tertiary) px-1.5">
            <button
              aria-expanded={overlayOpen}
              aria-label={expandLabel}
              className="flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-[0.68rem] text-(--ui-text-secondary) hover:bg-(--chrome-action-hover) hover:text-foreground"
              onClick={() => {
                userToggledRef.current = true
                setOverlayOpen(open => !open)
              }}
              type="button"
            >
              <Codicon name="layout-sidebar-right" size="0.8rem" />
              {toggleLabel || title}
              <Codicon name="chevron-down" size="0.65rem" />
            </button>
            {stats}
          </div>
        ) : null}
        {main}
      </div>

      {state.side === 'right' ? (
        <>
          {!narrow && state.collapsed ? (
            <button
              aria-label={expandLabel}
              className="flex w-6 shrink-0 items-center justify-center border-l border-(--ui-stroke-tertiary) text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground"
              onClick={() => setWorkbenchSidebar(id, { collapsed: false })}
              title={expandLabel}
              type="button"
            >
              <Codicon name="chevron-left" size="0.8rem" />
            </button>
          ) : null}
          {sidebarVisible ? sidebar : null}
        </>
      ) : null}
    </div>
  )
}
