import { useStore } from '@nanostores/react'
import { useEffect, useState } from 'react'

import { RightSidebarPane } from '@/app/right-sidebar'
import { ReviewPane } from '@/app/right-sidebar/review'
import { TerminalPaneBody } from '@/app/right-sidebar/terminal/pane-body'
import { cn } from '@/lib/utils'
import { $browserUnread } from '@/store/browser-tabs'
import {
  $workbenchActiveTab,
  $workbenchOpen,
  $workbenchTab,
  selectWorkbenchTab,
  WORKBENCH_TABS,
  type WorkbenchTab
} from '@/store/workbench'

import { BrowserPane } from '../browser'

const SUIT: Record<WorkbenchTab, string> = {
  browser: '✦',
  files: '♦',
  review: '♥',
  terminal: '♣'
}

const LABEL: Record<WorkbenchTab, string> = {
  browser: 'Browser',
  files: 'Files',
  review: 'Review',
  terminal: 'Terminal'
}

/** The tab strip, rendered in the drawer header so it never eats content height. */
export function WorkbenchTabs() {
  const active = useStore($workbenchActiveTab)
  const unread = useStore($browserUnread)

  return (
    <div aria-label="Workbench" className="flex items-center gap-0.5" role="tablist">
      {WORKBENCH_TABS.map(tab => (
        <button
          aria-selected={active === tab}
          className={cn(
            'flex h-6 items-center gap-1 rounded-sm px-1.5 text-[0.7rem] transition-colors',
            active === tab
              ? 'bg-(--ui-bg-tertiary) text-foreground'
              : 'text-(--ui-text-tertiary) hover:bg-(--chrome-action-hover) hover:text-foreground'
          )}
          key={tab}
          onClick={() => selectWorkbenchTab(tab)}
          role="tab"
          title={LABEL[tab]}
          type="button"
        >
          <span aria-hidden="true" className="font-serif text-[0.8rem] text-(--accent-text)">
            {SUIT[tab]}
          </span>
          <span className="hidden md:inline">{LABEL[tab]}</span>
          {tab === 'browser' && unread > 0 ? (
            <span className="ml-0.5 min-w-3 rounded-full bg-(--theme-primary) px-1 text-center text-[0.55rem] leading-3 text-background tabular-nums">
              {unread}
            </span>
          ) : null}
        </button>
      ))}
    </div>
  )
}

interface WorkbenchPaneProps {
  chatOpen: boolean
  /** A root overlay (settings, palette) is covering the shell. */
  overlayOpen: boolean
  /** Active session workspace; switching it remounts the repo-backed tabs. */
  cwd: string
  onActivateFile: (path: string) => void
  onActivateFolder: (path: string) => void
}

/**
 * One panel, four tabs: Review · Terminal · Files · Browser.
 *
 * Every tab is mounted the first time it is shown and then kept mounted
 * (hidden), so switching tabs preserves the diff selection, the tree's expanded
 * folders, the terminal viewport and the browser's page instead of rebuilding
 * them on every click.
 */
export function WorkbenchPane({
  chatOpen,
  cwd,
  overlayOpen,
  onActivateFile,
  onActivateFolder
}: WorkbenchPaneProps) {
  const open = useStore($workbenchOpen)
  const tab = useStore($workbenchTab)
  const [mounted, setMounted] = useState<WorkbenchTab[]>([tab])

  useEffect(() => {
    if (!open) {
      return
    }

    setMounted(current => (current.includes(tab) ? current : [...current, tab]))
  }, [open, tab])

  const body = (entry: WorkbenchTab) => {
    switch (entry) {
      case 'review':
        // Key on the workspace so switching projects remounts the diff list
        // instead of showing the previous repo's files for a frame.
        return <ReviewPane key={cwd || 'no-cwd'} />

      case 'terminal':
        return <TerminalPaneBody />

      case 'files':
        return (
          <RightSidebarPane
            key={cwd || 'no-cwd'}
            onActivateFile={onActivateFile}
            onActivateFolder={onActivateFolder}
          />
        )

      case 'browser':
        return <BrowserPane visible={open && tab === 'browser' && chatOpen && !overlayOpen} />
    }
  }

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col">
      {mounted.map(entry => (
        <div
          className={cn('min-h-0 min-w-0 flex-1 flex-col', open && tab === entry ? 'flex' : 'hidden')}
          key={entry}
        >
          {body(entry)}
        </div>
      ))}
    </div>
  )
}
