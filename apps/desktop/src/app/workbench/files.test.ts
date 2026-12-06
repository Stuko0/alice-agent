import { beforeEach, describe, expect, it } from 'vitest'

import {
  $fileActivity,
  $missingFiles,
  clearFileState,
  fileTabKey,
  fileTabPath,
  markFileActivity,
  markFileMissing
} from './files'

describe('file tab keys', () => {
  it('round-trips a path with spaces and hashes', () => {
    const path = '/repo/src/a #1.tsx'

    expect(fileTabPath(fileTabKey(path))).toBe(path)
  })

  it('keeps Windows drive letters intact', () => {
    const path = 'C:\\repo\\src\\app.tsx'

    expect(fileTabPath(fileTabKey(path))).toBe(path)
  })

  it('rejects keys from another provider', () => {
    expect(fileTabPath('review:main')).toBeNull()
  })
})

describe('file tab status', () => {
  beforeEach(() => {
    $missingFiles.set({})
    $fileActivity.set({})
  })

  it('tracks missing and changed files per path', () => {
    markFileMissing('/repo/a.ts')
    markFileActivity('/repo/a.ts')

    expect($missingFiles.get()['/repo/a.ts']).toBe(true)
    expect($fileActivity.get()['/repo/a.ts']).toBe(true)

    markFileMissing('/repo/a.ts', false)
    markFileActivity('/repo/a.ts', false)

    expect($missingFiles.get()['/repo/a.ts']).toBe(false)
    expect($fileActivity.get()['/repo/a.ts']).toBe(false)
  })

  it('clears both flags when the tab closes', () => {
    markFileMissing('/repo/a.ts')
    markFileActivity('/repo/a.ts')

    clearFileState(fileTabKey('/repo/a.ts'))

    expect($missingFiles.get()['/repo/a.ts']).toBeUndefined()
    expect($fileActivity.get()['/repo/a.ts']).toBeUndefined()
  })
})
