import { strToU8, zipSync } from 'fflate'
import { describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/desktop-fs', () => ({
  readDesktopFileDataUrl: vi.fn(async () => {
    const xml =
      '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p><w:p><w:r><w:t>World</w:t></w:r></w:p></w:body></w:document>'

    const zipped = zipSync({ 'word/document.xml': strToU8(xml) })
    const base64 = Buffer.from(zipped).toString('base64')

    return `data:application/vnd.openxmlformats-officedocument.wordprocessingml.document;base64,${base64}`
  })
}))

import { loadOffice, officeExtension } from './office-preview'

describe('office preview', () => {
  it('detects Office extensions', () => {
    expect(officeExtension('/repo/report.docx')).toBe(true)
    expect(officeExtension('/repo/slides.pptx')).toBe(true)
    expect(officeExtension('/repo/data.xlsx')).toBe(true)
    expect(officeExtension('/repo/notes.txt')).toBe(false)
  })

  it('extracts docx paragraphs', async () => {
    const view = await loadOffice('/repo/report.docx')

    expect(view.kind).toBe('docx')
    expect(view.paragraphs).toEqual(['Hello', 'World'])
  })
})
