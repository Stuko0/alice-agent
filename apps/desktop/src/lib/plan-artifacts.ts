/**
 * Recognise the markdown artifacts the desktop treats specially.
 *
 * Plans and walkthroughs are ordinary markdown files, so their path is the only
 * reliable signal. Keep this module pure: the tool-row auto-open effect, the
 * workbench file panel, and tests all share it.
 */

export function isMarkdownPath(path: string): boolean {
  const clean = path.split(/[?#]/, 1)[0] || ''

  return /\.(?:md|markdown)$/i.test(clean)
}

export function isPlanPath(path: string): boolean {
  if (!isMarkdownPath(path)) {
    return false
  }

  const normalized = path.replace(/\\/g, '/').toLowerCase()

  return normalized.includes('/.alice/plans/') || normalized.includes('/docs/plans/')
}

export function isWalkthroughPath(path: string): boolean {
  if (!isMarkdownPath(path)) {
    return false
  }

  const normalized = path.replace(/\\/g, '/').toLowerCase()
  const name = normalized.split('/').filter(Boolean).pop() || ''

  return normalized.includes('/.alice/walkthroughs/') || name.includes('walkthrough')
}

export function planOrWalkthrough(path: string): 'plan' | 'walkthrough' | null {
  if (isPlanPath(path)) {
    return 'plan'
  }

  if (isWalkthroughPath(path)) {
    return 'walkthrough'
  }

  return null
}

/** Human title from a plan/walkthrough filename (`2026-01-02_1200-add-auth.md`). */
export function artifactTitle(path: string): string {
  const name = path.replace(/\\/g, '/').split('/').filter(Boolean).pop() || path
  const withoutExt = name.replace(/\.(?:md|markdown)$/i, '')
  const withoutStamp = withoutExt.replace(/^\d{4}-\d{2}-\d{2}[_-]\d{4,6}[-_]?/, '')

  return (withoutStamp || withoutExt)
    .split(/[-_]+/)
    .filter(Boolean)
    .map(part => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

/** Should the desktop surface this tool result as a workbench tab? */
export function shouldAutoOpenMarkdownArtifact(path: string, toolName: string): boolean {
  if (!isMarkdownPath(path)) {
    return false
  }

  return isPlanPath(path) || isWalkthroughPath(path) || toolName === 'write_file'
}
