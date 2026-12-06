import type { DragEvent as ReactDragEvent } from 'react'

/** Drag payload for reordering/moving Workbench tabs between panes. */
export const WORKBENCH_TAB_MIME = 'application/x-alice-workbench-tab'

export function tabKeyFromDrag(event: ReactDragEvent): string {
  return event.dataTransfer.getData(WORKBENCH_TAB_MIME)
}

export function markDragTab(event: ReactDragEvent, key: string): void {
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData(WORKBENCH_TAB_MIME, key)
  event.dataTransfer.setData('text/plain', key)
}

export function acceptsTabDrag(event: ReactDragEvent): boolean {
  return Array.from(event.dataTransfer.types).includes(WORKBENCH_TAB_MIME)
}
