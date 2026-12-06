import { TerminalPaneChrome } from './chrome'

/**
 * The terminal pane's body.
 *
 * Since the terminal became a tab of the workbench panel it is never a bottom
 * row, so this is a plain full-height column: no row/column flag to subscribe
 * to, no extra border on the rail edge.
 */
export function TerminalPaneBody({ showRail = true, visible = true }: { showRail?: boolean; visible?: boolean } = {}) {
  return (
    <div className="relative flex h-full min-h-0 min-w-0 flex-col overflow-hidden bg-(--ui-editor-surface-background)">
      <TerminalPaneChrome showRail={showRail} visible={visible} />
    </div>
  )
}
