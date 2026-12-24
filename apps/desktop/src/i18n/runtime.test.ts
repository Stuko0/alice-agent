import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { fieldCopyForSchemaKey } from '@/app/settings/field-copy'

import { TRANSLATIONS } from './catalog'
import { setRuntimeI18nLocale, translateNow } from './runtime'

describe('desktop i18n runtime translator', () => {
  beforeEach(() => {
    setRuntimeI18nLocale('en')
  })

  afterEach(() => {
    setRuntimeI18nLocale('en')
  })

  it('translates string paths for the active runtime locale', () => {
    setRuntimeI18nLocale('en')

    expect(translateNow('boot.ready')).toBe('Alice Desktop is ready')
    expect(translateNow('notifications.updateReadyMessage', 2)).toBe('2 new changes available.')
  })

  it('keeps English field copy addressable from schema keys', () => {
    const field = ['display', 'show_reasoning'].join('.')

    expect(fieldCopyForSchemaKey(TRANSLATIONS.en.settings.fieldLabels, field)).toBe('Reasoning Blocks')
  })

  it('returns the key when no locale can resolve a path', () => {
    setRuntimeI18nLocale('en')

    expect(translateNow('missing.path')).toBe('missing.path')
  })
})
