import { atom } from 'nanostores'

import { openWorkbenchTabKey } from '@/store/workbench'

import { closeOtherStudyDrawers } from '../shell/study-layout'

/**
 * A file tab key is `file://<encoded absolute path>`. Encoding the whole path
 * (rather than path segments) keeps Windows drive letters, spaces and `#` from
 * changing the key and lets one file have exactly one tab.
 */
/** Files that no longer exist on disk; the tab is drawn struck through. */
export const $missingFiles = atom<Record<string, boolean>>({})

/** Files changed on disk while their tab was hidden; shown as an activity dot. */
export const $fileActivity = atom<Record<string, boolean>>({})

export function markFileMissing(path: string, missing = true): void {
  const current = $missingFiles.get()

  if (Boolean(current[path]) === missing) {return}
  $missingFiles.set({ ...current, [path]: missing })
}

export function markFileActivity(path: string, active = true): void {
  const current = $fileActivity.get()

  if (Boolean(current[path]) === active) {return}
  $fileActivity.set({ ...current, [path]: active })
}

export function clearFileState(key: string): void {
  const path = fileTabPath(key)

  if (!path) {return}
  const missing = { ...$missingFiles.get() }
  const activity = { ...$fileActivity.get() }

  delete missing[path]
  delete activity[path]
  $missingFiles.set(missing)
  $fileActivity.set(activity)
}

export function fileTabKey(path: string): string {
  return `file://${encodeURIComponent(path)}`
}

export function fileTabPath(key: string): string | null {
  if (!key.startsWith('file://')) {return null}

  try {
    return decodeURIComponent(key.slice('file://'.length))
  } catch {
    return null
  }
}

export function openFileWorkbenchTab(path: string, options: { preview?: boolean } = {}): void {
  const trimmed = path.trim()

  if (!trimmed) {return}

  // Same drawer exclusivity as every manual open: the workbench takes the
  // stage, so a floating sessions drawer closes instead of lingering beside
  // it. Auto-opened plan/walkthrough artifacts used to skip this, which made
  // the left sidebar look like it opened together with the preview.
  closeOtherStudyDrawers('workbench')
  openWorkbenchTabKey(fileTabKey(trimmed), { preview: options.preview })
}
