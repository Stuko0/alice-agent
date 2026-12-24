/**
 * Structural equality for JSON-like values (primitives, arrays, plain objects).
 *
 * Used to compare chat message parts on session resume. The previous
 * `JSON.stringify(a) === JSON.stringify(b)` allocated two full strings per part
 * (and >1 s on 1000+ message sessions); this exits on the first difference and
 * allocates nothing.
 */
export function jsonLikeEqual(a: unknown, b: unknown): boolean {
  if (a === b) {
    return true
  }

  if (a === null || b === null || typeof a !== typeof b) {
    return false
  }

  if (typeof a !== 'object') {
    return false
  }

  const aIsArray = Array.isArray(a)
  const bIsArray = Array.isArray(b)

  if (aIsArray !== bIsArray) {
    return false
  }

  if (aIsArray) {
    const left = a as unknown[]
    const right = b as unknown[]

    if (left.length !== right.length) {
      return false
    }

    for (let i = 0; i < left.length; i += 1) {
      if (!jsonLikeEqual(left[i], right[i])) {
        return false
      }
    }

    return true
  }

  const left = a as Record<string, unknown>
  const right = b as Record<string, unknown>
  const leftKeys = Object.keys(left)

  if (leftKeys.length !== Object.keys(right).length) {
    return false
  }

  for (const key of leftKeys) {
    if (!(key in right) || !jsonLikeEqual(left[key], right[key])) {
      return false
    }
  }

  return true
}
