import { beforeEach, describe, expect, it } from 'vitest'

import { $reviewScrollByFile, reviewScrollKey, setReviewScroll } from './review'
import { $currentCwd } from './session'

describe('review scroll memory', () => {
  beforeEach(() => {
    $currentCwd.set('/repo')
    $reviewScrollByFile.set({})
  })

  it('stores scroll offsets per repo and file', () => {
    setReviewScroll('src/a.ts', 120)

    expect($reviewScrollByFile.get()[reviewScrollKey('src/a.ts')]).toBe(120)

    $currentCwd.set('/other-repo')
    expect($reviewScrollByFile.get()[reviewScrollKey('src/a.ts')]).toBeUndefined()

    setReviewScroll('src/a.ts', 40)
    expect($reviewScrollByFile.get()[reviewScrollKey('src/a.ts')]).toBe(40)
  })
})
