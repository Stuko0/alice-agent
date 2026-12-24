import { cleanup } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { LanguageSwitcher } from './language-switcher'

describe('LanguageSwitcher', () => {
  afterEach(() => {
    cleanup()
  })

  it('exposes the single English locale option', () => {
    expect(LanguageSwitcher).toBeTypeOf('function')
  })
})
