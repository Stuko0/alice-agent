import { useStore } from '@nanostores/react'
import { type ReactNode, useEffect } from 'react'

import { BrowserPane } from '@/app/browser'
import { RightSidebarPane } from '@/app/right-sidebar'
import { ReviewPane } from '@/app/right-sidebar/review'
import { TerminalPaneBody } from '@/app/right-sidebar/terminal/pane-body'
import {
  $terminals,
  closeTerminal,
  selectTerminal,
  terminalTabKey
} from '@/app/right-sidebar/terminal/terminals'
import { Codicon } from '@/components/ui/codicon'
import type { Translations } from '@/i18n'
import { $browserTabs, activateBrowserTab, browserTabKey, closeBrowserTab } from '@/store/browser-tabs'
import type { ClosedTabEntry, CoreWorkbenchTab, WorkbenchTabKey } from '@/store/workbench'
import { $workbenchActiveKey, tabKindFromKey } from '@/store/workbench'

import { ContextPane } from './context-pane'
import { FilePanel } from './file-panel'
import { fileTabPath } from './files'
import { WORKBENCH_TAB_META } from './tabs'

export interface WorkbenchRenderContext {
  t: Translations
  cwd: string
  chatOpen: boolean
  overlayOpen: boolean
  open: boolean
  activeKey: WorkbenchTabKey | null
  requestGateway: <T = unknown>(method: string, params?: Record<string, unknown>) => Promise<T>
  onActivateFile: (path: string) => void
  onActivateFolder: (path: string) => void
  onOpenTab: (key: WorkbenchTabKey) => void
  onCloseTab: (key: WorkbenchTabKey, closed?: ClosedTabEntry) => void
  onShowNewTab: () => void
}

export interface WorkbenchEntry {
  key: WorkbenchTabKey
  kind: string
  title: string
  icon: ReactNode
  /** The tab holds no focusable content and should join the tab order. */
  tabbable?: boolean
  /** A launcher/replaceable tab; the next preview replaces it. */
  transient?: boolean
  preview?: boolean
  /** Tabs in one group share one mounted render. */
  group?: string
  /** Listed but not drawn in the strip while a restored tab loads. */
  hidden?: boolean
  missing?: boolean
  closable?: boolean
}

interface WorkbenchProvider {
  kind: string
  resolve(key: WorkbenchTabKey, ctx: WorkbenchRenderContext): WorkbenchEntry | undefined
  render(entry: WorkbenchEntry, ctx: WorkbenchRenderContext): ReactNode
  closed?(entry: WorkbenchEntry, ctx: WorkbenchRenderContext): ClosedTabEntry | false
}

function builtinEntry(kind: CoreWorkbenchTab, title: string, icon: string): WorkbenchEntry {
  return {
    key: `${kind}:main`,
    kind,
    title,
    icon: <Codicon name={icon} size="0.8125rem" />
  }
}

function closedEntry(entry: WorkbenchEntry): ClosedTabEntry {
  return {
    key: entry.key,
    title: entry.title,
    detail: entry.kind,
    data: entry.key,
    closedAt: Date.now()
  }
}

const review: WorkbenchProvider = {
  kind: 'review',
  resolve(key, ctx) {
    if (key !== 'review:main') {return undefined}

    const entry = builtinEntry('review', ctx.t.workbench.review, WORKBENCH_TAB_META.review.icon)

    return { ...entry, tabbable: true }
  },
  render(entry, ctx) {
    return <ReviewPane key={ctx.cwd || 'no-cwd'} />
  },
  closed(entry) {
    return closedEntry(entry)
  }
}

const files: WorkbenchProvider = {
  kind: 'files',
  resolve(key, ctx) {
    if (key === 'files:main') {
      const entry = builtinEntry('files', ctx.t.workbench.files, WORKBENCH_TAB_META.files.icon)

      return { ...entry, tabbable: true }
    }

    if (key.startsWith('file://')) {
      const path = fileTabPath(key)

      if (!path) {return undefined}
      const name = path.split(/[\\/]/).filter(Boolean).pop() || ctx.t.workbench.file

      return {
        key,
        kind: 'file',
        title: name,
        icon: <Codicon name="file" size="0.8125rem" />
      }
    }

    return undefined
  },
  render(entry, ctx) {
    if (entry.kind === 'file') {return <FilePanel requestGateway={ctx.requestGateway} tabKey={entry.key} />}

    return (
      <RightSidebarPane
        key={ctx.cwd || 'no-cwd'}
        onActivateFile={ctx.onActivateFile}
        onActivateFolder={ctx.onActivateFolder}
      />
    )
  },
  closed(entry) {
    return closedEntry(entry)
  }
}

const terminal: WorkbenchProvider = {
  kind: 'terminal',
  resolve(key, ctx) {
    if (key === 'terminal:main') {
      return builtinEntry('terminal', ctx.t.workbench.terminal, WORKBENCH_TAB_META.terminal.icon)
    }

    const id = key.startsWith('terminal:') ? key.slice('terminal:'.length) : ''
    const entry = $terminals.get().find(term => term.id === id)

    if (!entry) {return undefined}

    return {
      key,
      kind: 'terminal',
      title: entry.title || ctx.t.workbench.terminal,
      icon: <Codicon name={entry.kind === 'agent' ? 'agent' : 'terminal'} size="0.8125rem" />
    }
  },
  render(entry) {
    if (entry.key === 'terminal:main') {return <TerminalPaneBody />}

    const id = entry.key.slice('terminal:'.length)

    return <TerminalTabPanel id={id} />
  },
  closed(entry) {
    return closedEntry(entry)
  }
}

function TerminalTabPanel({ id }: { id: string }) {
  const activeKey = useStore($workbenchActiveKey)
  const terminals = useStore($terminals)
  const term = terminals.find(item => item.id === id)
  const active = activeKey === terminalTabKey(id)

  useEffect(() => {
    if (active && term) {selectTerminal(id)}
  }, [active, id, term])

  if (!term) {return null}

  return <TerminalPaneBody showRail={false} visible={active} />
}

/**
 * Closing a terminal tab also closes its PTY/view. The host calls this before
 * removing the tab so the terminal does not keep running invisibly.
 */
export function disposeWorkbenchEntry(key: WorkbenchTabKey): void {
  if (key.startsWith('terminal:') && key !== 'terminal:main') {
    closeTerminal(key.slice('terminal:'.length))

    return
  }

  if (key.startsWith('browser:') && key !== 'browser:main') {
    closeBrowserTab(key.slice('browser:'.length))
  }
}

const browser: WorkbenchProvider = {
  kind: 'browser',
  resolve(key, ctx) {
    if (key === 'browser:main') {
      return builtinEntry('browser', ctx.t.workbench.browser, WORKBENCH_TAB_META.browser.icon)
    }

    const id = key.startsWith('browser:') ? key.slice('browser:'.length) : ''
    const tab = $browserTabs.get().find(item => item.id === id)

    if (!tab) {return undefined}

    return {
      key,
      kind: 'browser',
      title: tab.title || tab.url || ctx.t.workbench.browser,
      icon: <Codicon name={tab.kind === 'file' ? 'file' : 'globe'} size="0.8125rem" />
    }
  },
  render(entry, ctx) {
    if (entry.key === 'browser:main') {
      return <BrowserPane visible={ctx.open && ctx.activeKey === entry.key && ctx.chatOpen && !ctx.overlayOpen} />
    }

    return <BrowserTabPanel id={entry.key.slice('browser:'.length)} />
  },
  closed(entry) {
    return closedEntry(entry)
  }
}

function BrowserTabPanel({ id }: { id: string }) {
  const activeKey = useStore($workbenchActiveKey)
  const tabs = useStore($browserTabs)
  const tab = tabs.find(item => item.id === id)
  const active = activeKey === browserTabKey(id)

  useEffect(() => {
    if (active && tab) {activateBrowserTab(id)}
  }, [active, id, tab])

  if (!active || !tab) {return null}

  return <BrowserPane showTabStrip={false} visible />
}

const context: WorkbenchProvider = {
  kind: 'context',
  resolve(key, ctx) {
    if (key !== 'context:main') {return undefined}

    return builtinEntry('context', ctx.t.workbench.context, WORKBENCH_TAB_META.context.icon)
  },
  render(entry, ctx) {
    return <ContextPane requestGateway={ctx.requestGateway} />
  },
  closed(entry) {
    return closedEntry(entry)
  }
}

const PROVIDERS = new Map<string, WorkbenchProvider>(
  [review, files, terminal, browser, context].map(provider => [provider.kind, provider])
)

function providerForKind(kind: string): WorkbenchProvider | undefined {
  // `file:*` belongs to the Files provider; its tabs are handled in a later
  // phase, but routing keeps the contract stable.
  if (kind === 'file') {return PROVIDERS.get('files')}

  return PROVIDERS.get(kind)
}

export function resolveWorkbenchEntry(
  key: WorkbenchTabKey,
  ctx: WorkbenchRenderContext
): WorkbenchEntry | undefined {
  return providerForKind(tabKindFromKey(key))?.resolve(key, ctx)
}

export function renderWorkbenchEntry(entry: WorkbenchEntry, ctx: WorkbenchRenderContext): ReactNode {
  return providerForKind(entry.kind)?.render(entry, ctx) ?? null
}

export function closedWorkbenchEntry(
  entry: WorkbenchEntry,
  ctx: WorkbenchRenderContext
): ClosedTabEntry | false {
  return providerForKind(entry.kind)?.closed?.(entry, ctx) ?? { ...closedEntry(entry) }
}
