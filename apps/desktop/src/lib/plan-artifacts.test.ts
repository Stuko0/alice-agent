import { describe, expect, it } from 'vitest'

import { artifactTitle, isMarkdownPath, isPlanPath, isWalkthroughPath, shouldAutoOpenMarkdownArtifact } from './plan-artifacts'

describe('plan artifacts', () => {
  it('recognises markdown, plans and walkthroughs by path', () => {
    expect(isMarkdownPath('/work/notes.md')).toBe(true)
    expect(isMarkdownPath('/work/notes.txt')).toBe(false)
    expect(isPlanPath('/work/.alice/plans/2026-01-02_1200-add-auth.md')).toBe(true)
    expect(isPlanPath('/work/docs/plans/roadmap.md')).toBe(true)
    expect(isPlanPath('/work/README.md')).toBe(false)
    expect(isWalkthroughPath('/work/.alice/walkthroughs/2026-01-02_1200-add-auth.md')).toBe(true)
    expect(isWalkthroughPath('/work/notes/walkthrough-auth.md')).toBe(true)
    expect(isWalkthroughPath('/work/README.md')).toBe(false)
  })

  it('turns a stamped filename into a readable title', () => {
    expect(artifactTitle('/work/.alice/plans/2026-01-02_1200-add-auth.md')).toBe('Add Auth')
    expect(artifactTitle('/work/.alice/walkthroughs/add-auth.md')).toBe('Add Auth')
  })

  it('opens created markdown and always opens plans/walkthroughs', () => {
    expect(shouldAutoOpenMarkdownArtifact('/work/README.md', 'write_file')).toBe(true)
    expect(shouldAutoOpenMarkdownArtifact('/work/README.md', 'patch')).toBe(false)
    expect(shouldAutoOpenMarkdownArtifact('/work/.alice/plans/plan.md', 'patch')).toBe(true)
    expect(shouldAutoOpenMarkdownArtifact('/work/.alice/walkthroughs/run.md', 'patch')).toBe(true)
    expect(shouldAutoOpenMarkdownArtifact('/work/app.ts', 'write_file')).toBe(false)
  })
})
