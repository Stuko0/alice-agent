'use client'

import { lazy, Suspense, type ComponentProps } from 'react'

// Shiki grammars + the diff panel are ~1MB of JS. Load them only when a diff
// actually renders; show a plain <pre> while the chunk is in flight.
const FileDiffPanel = lazy(() =>
  import('./diff-lines').then(mod => ({ default: mod.FileDiffPanel }))
)

type LazyFileDiffProps = ComponentProps<typeof FileDiffPanel>

export function LazyFileDiffPanel(props: LazyFileDiffProps) {
  return (
    <Suspense
      fallback={
        <pre className="overflow-x-auto whitespace-pre-wrap p-3 text-[0.75rem] leading-relaxed">
          {props.diff}
        </pre>
      }
    >
      <FileDiffPanel {...props} />
    </Suspense>
  )
}
