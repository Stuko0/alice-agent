import { useStore } from '@nanostores/react'
import type { ReactNode } from 'react'

import { Codicon } from '@/components/ui/codicon'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { useI18n } from '@/i18n'
import { cn } from '@/lib/utils'
import {
  $workbenchActiveKey,
  $workbenchBottomTabs,
  $workbenchClosed,
  $workbenchNarrow,
  $workbenchSplitTabs,
  $workbenchStrip,
  reopenLastClosedWorkbenchTab,
  setWorkbenchNarrowQuery,
  setWorkbenchNarrowView,
  setWorkbenchNarrowViewActive,
  showWorkbenchNewTab,
  WORKBENCH_NARROW_VIEWS,
  type WorkbenchNarrowView,
  type WorkbenchTabKey
} from '@/store/workbench'

import { workbenchTabIcon, workbenchTabTitle } from './tabs'

const VIEW_ICON: Record<WorkbenchNarrowView, string> = {
  tab: 'layout-sidebar-left',
  menu: 'menu',
  drawer: 'layout-sidebar-right'
}

function viewLabel(view: WorkbenchNarrowView, t: ReturnType<typeof useI18n>['t']): string {
  if (view === 'menu') {return t.workbench.narrowViewMenu}

  if (view === 'drawer') {return t.workbench.narrowViewDrawer}

  return t.workbench.narrowViewTab
}

/**
 * Narrow-window navigation: three presentations of the same tab set.
 *
 * `tab` keeps a compact horizontal strip, `menu` and `drawer` open a searchable
 * list (the drawer is the wide variant). Each view stores its own selected tab
 * and query, so switching back restores that view instead of resetting it.
 */
export function WorkbenchNarrowSwitcher({ addMenu }: { addMenu?: ReactNode }) {
  const { t } = useI18n()
  const state = useStore($workbenchNarrow)
  const tabs = useStore($workbenchStrip)
  const splitTabs = useStore($workbenchSplitTabs)
  const bottomTabs = useStore($workbenchBottomTabs)
  const active = useStore($workbenchActiveKey)
  const closed = useStore($workbenchClosed)

  const view = state.view
  const cache = state.views[view]
  const query = cache.query.trim().toLowerCase()

  const panes: { key: WorkbenchTabKey; pane: 'side' | 'split' | 'bottom' }[] = [
    ...tabs.map(key => ({ key, pane: 'side' as const })),
    ...splitTabs.map(key => ({ key, pane: 'split' as const })),
    ...bottomTabs.map(key => ({ key, pane: 'bottom' as const }))
  ]

  const visible = query
    ? panes.filter(
        item =>
          workbenchTabTitle(item.key, t).toLowerCase().includes(query) ||
          item.key.toLowerCase().includes(query)
      )
    : panes

  return (
    <div aria-label={t.workbench.narrowViewsAria} className="flex min-w-0 items-center gap-1" role="group">
      <div className="flex shrink-0 items-center gap-0.5 rounded-sm border border-(--ui-stroke-tertiary) p-0.5">
        {WORKBENCH_NARROW_VIEWS.map(item => (
          <button
            aria-label={viewLabel(item, t)}
            aria-pressed={view === item}
            className={cn(
              'grid size-5 place-items-center rounded-[3px] text-(--ui-text-tertiary)',
              view === item
                ? 'bg-(--ui-bg-tertiary) text-foreground'
                : 'hover:bg-(--chrome-action-hover) hover:text-foreground'
            )}
            key={item}
            onClick={() => setWorkbenchNarrowView(item)}
            title={viewLabel(item, t)}
            type="button"
          >
            <Codicon name={VIEW_ICON[item]} size="0.75rem" />
          </button>
        ))}
      </div>

      {view === 'tab' ? (
        <div className="flex min-w-0 items-center gap-0.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {tabs.length === 0 ? (
            <button
              className="flex h-6 shrink-0 items-center gap-1 rounded-sm bg-(--ui-bg-tertiary) px-1.5 text-[0.7rem] text-foreground"
              onClick={showWorkbenchNewTab}
              type="button"
            >
              <Codicon name="add" size="0.75rem" />
              {t.workbench.newTab}
            </button>
          ) : (
            tabs.map(key => (
              <button
                aria-selected={active === key}
                className={cn(
                  'flex h-6 max-w-36 shrink-0 items-center gap-1 rounded-sm border border-transparent px-1.5 text-[0.68rem]',
                  active === key
                    ? 'border-(--ui-stroke-secondary) bg-(--ui-bg-tertiary) text-foreground'
                    : 'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
                )}
                key={key}
                onClick={() => setWorkbenchNarrowViewActive(key)}
                role="tab"
                title={workbenchTabTitle(key, t)}
                type="button"
              >
                <Codicon name={workbenchTabIcon(key)} size="0.7rem" />
                <span className="truncate">{workbenchTabTitle(key, t)}</span>
              </button>
            ))
          )}
        </div>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              className={cn(
                'flex h-6 min-w-0 items-center gap-1 rounded-sm border border-(--ui-stroke-secondary) bg-(--ui-bg-tertiary) px-1.5 text-[0.7rem] text-foreground',
                view === 'drawer' ? 'flex-1' : 'max-w-44'
              )}
              data-testid="narrow-menu-trigger"
              type="button"
            >
              <Codicon name={active ? workbenchTabIcon(active) : VIEW_ICON[view]} size="0.75rem" />
              <span className="min-w-0 flex-1 truncate text-left">
                {active ? workbenchTabTitle(active, t) : viewLabel(view, t)}
              </span>
              <Codicon name="chevron-down" size="0.65rem" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="start"
            className={cn('flex max-h-[70vh] flex-col', view === 'drawer' ? 'w-[min(92vw,28rem)]' : 'w-64')}
          >
            <div className="px-1.5 pb-1 pt-1">
              <input
                aria-label={t.workbench.narrowSearchPlaceholder}
                autoFocus
                className="h-6 w-full rounded-sm border border-(--ui-stroke-tertiary) bg-(--ui-bg-quinary) px-1.5 text-[0.68rem] text-foreground outline-none placeholder:text-(--ui-text-tertiary)"
                onChange={event => setWorkbenchNarrowQuery(view, event.target.value)}
                placeholder={t.workbench.narrowSearchPlaceholder}
                value={cache.query}
              />
            </div>
            <DropdownMenuLabel>{t.workbench.tabsAria}</DropdownMenuLabel>
            <div className="min-h-0 flex-1 overflow-y-auto">
              {visible.length === 0 ? (
                <div className="px-2 py-1.5 text-[0.68rem] text-muted-foreground">{t.workbench.searchEmpty}</div>
              ) : (
                visible.map(({ key, pane }) => (
                  <DropdownMenuItem
                    key={`${pane}:${key}`}
                    onSelect={() => setWorkbenchNarrowViewActive(key)}
                  >
                    <Codicon name={workbenchTabIcon(key)} />
                    <span className="min-w-0 flex-1 truncate">{workbenchTabTitle(key, t)}</span>
                    <span className="text-[0.58rem] uppercase tracking-wide text-muted-foreground">{pane}</span>
                  </DropdownMenuItem>
                ))
              )}
            </div>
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
      )}

      {addMenu}
    </div>
  )
}
