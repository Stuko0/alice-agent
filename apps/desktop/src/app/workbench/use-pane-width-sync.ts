import { useEffect, useRef } from 'react'

import { $paneStates, clearPaneWidthOverride, setPaneWidthOverride } from '@/store/panes'
import { setWorkbenchWidth, WORKBENCH_PANE_ID } from '@/store/workbench'

/**
 * Keep the workbench pane width and the per-panel remembered widths in sync
 * without the update loop the two naive effects used to form (#185).
 *
 * The old pair ping-ponged: effect A applied `widths[activeKind]` to the pane,
 * then effect B (same commit, stale render closure) saw the *previous* pane
 * width, decided it was a user resize and wrote it back to `widths`, which
 * re-ran A… The values swapped forever until React threw
 * "Maximum update depth exceeded".
 *
 * The fix:
 *  - A reacts only to `activeKind`. Reacting to `widths` was re-applying our
 *    own write-back.
 *  - B reads the live pane override from the store (not the render closure) so
 *    the commit that just applied a remembered width can never be mistaken for
 *    a drag.
 */
export function usePaneWidthSync(
  activeKind: string | null,
  paneWidth: number | undefined,
  widths: Record<string, number | undefined>
): void {
  const appliedWidthRef = useRef<number | undefined>(undefined)

  // Tab switch: adopt the panel's remembered width (or clear the override so
  // the pane falls back to its default).
  useEffect(() => {
    if (!activeKind) {
      return
    }

    const width = widths[activeKind]

    appliedWidthRef.current = width

    if (width) {
      setPaneWidthOverride(WORKBENCH_PANE_ID, width)
    } else {
      clearPaneWidthOverride(WORKBENCH_PANE_ID)
    }
    // `widths` is intentionally not a dependency: it is read once per tab
    // switch. Depending on it re-applied our own write-back forever (#185).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeKind])

  // User resize: remember the dragged width for the active panel. The live
  // store read is load-bearing — the effect closure's `paneWidth` is one
  // render behind when A runs in the same commit.
  useEffect(() => {
    if (!activeKind || !paneWidth) {
      return
    }

    const current = $paneStates.get()[WORKBENCH_PANE_ID]?.widthOverride

    if (!current || current === appliedWidthRef.current) {
      return
    }

    appliedWidthRef.current = current
    setWorkbenchWidth(activeKind, current)
  }, [activeKind, paneWidth])
}
