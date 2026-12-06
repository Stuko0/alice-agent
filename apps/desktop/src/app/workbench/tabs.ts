import { $terminals } from '@/app/right-sidebar/terminal/terminals'
import type { Translations } from '@/i18n'
import { $browserTabs } from '@/store/browser-tabs'
import type { CoreWorkbenchTab } from '@/store/workbench'
import { tabKindFromKey } from '@/store/workbench'

/**
 * Presentation metadata for the built-in tabs. Labels live in i18n under
 * `workbench.<kind>`; icons are Codicon names so the strip can stay compact.
 */
export interface WorkbenchTabMeta {
  kind: CoreWorkbenchTab
  icon: string
}

export const WORKBENCH_TAB_META: Record<CoreWorkbenchTab, WorkbenchTabMeta> = {
  review: { kind: 'review', icon: 'git-pull-request' },
  files: { kind: 'files', icon: 'folder' },
  terminal: { kind: 'terminal', icon: 'terminal' },
  browser: { kind: 'browser', icon: 'globe' },
  context: { kind: 'context', icon: 'pulse' }
}

export const WORKBENCH_TAB_ORDER: readonly CoreWorkbenchTab[] = [
  'review',
  'files',
  'terminal',
  'browser',
  'context'
]

export function isBuiltinTab(kind: string): kind is CoreWorkbenchTab {
  return kind in WORKBENCH_TAB_META
}

/** The tab title for any key, including future per-file/per-page tabs. */
export function workbenchTabTitle(key: string, t: Translations): string {
  const kind = tabKindFromKey(key)

  if (kind === 'file') {
    const raw = key.slice('file:'.length)
    const path = raw.startsWith('//') ? decodeURIComponent(raw.slice(2)) : raw
    const name = path.split(/[\\/]/).filter(Boolean).pop()

    return name || t.workbench.file
  }

  if (kind === 'review') {return t.workbench.review}

  if (kind === 'files') {return t.workbench.files}

  if (kind === 'context') {return t.workbench.context}

  if (kind === 'terminal') {
    const id = key.slice('terminal:'.length)
    const term = $terminals.get().find(item => item.id === id)

    return term?.title || t.workbench.terminal
  }

  if (kind === 'browser') {
    const id = key.slice('browser:'.length)
    const tab = $browserTabs.get().find(item => item.id === id)
    const title = tab?.title && tab.title !== 'about:blank' ? tab.title : ''

    return title || t.workbench.newTab
  }

  return key
}

/** The Codicon name for any key. */
export function workbenchTabIcon(key: string): string {
  const kind = tabKindFromKey(key)

  if (kind === 'file') {return 'file'}

  if (isBuiltinTab(kind)) {return WORKBENCH_TAB_META[kind].icon}

  return 'window'
}

