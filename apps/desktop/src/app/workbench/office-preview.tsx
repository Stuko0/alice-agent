import { strFromU8, unzipSync } from 'fflate'
import { useEffect, useState } from 'react'

import { Codicon } from '@/components/ui/codicon'
import { readDesktopFileDataUrl } from '@/lib/desktop-fs'

type OfficeKind = 'docx' | 'pptx' | 'xlsx' | 'odf'

interface OfficeView {
  kind: OfficeKind
  paragraphs?: string[]
  slides?: string[][]
  sheets?: { name: string; rows: string[][] }[]
}

interface OfficePreviewProps {
  path: string
  reloadKey: number
}

function extension(path: string): string {
  return path.split('.').pop()?.toLowerCase() ?? ''
}

function xmlText(xml: string, tag: string): string[] {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')

  return Array.from(doc.getElementsByTagName(tag)).map(node => node.textContent || '')
}

function parseDocx(files: Record<string, Uint8Array>): OfficeView {
  const xml = files['word/document.xml']

  if (!xml) {throw new Error('document.xml is missing')}

  const doc = new DOMParser().parseFromString(strFromU8(xml), 'application/xml')

  const paragraphs = Array.from(doc.getElementsByTagName('w:p'))
    .map(paragraph =>
      Array.from(paragraph.getElementsByTagName('w:t'))
        .map(text => text.textContent || '')
        .join('')
    )
    .filter(Boolean)

  return { kind: 'docx', paragraphs }
}

function parsePptx(files: Record<string, Uint8Array>): OfficeView {
  const slides = Object.keys(files)
    .filter(name => /^ppt\/slides\/slide\d+\.xml$/.test(name))
    .sort((a, b) => Number(a.match(/slide(\d+)/)?.[1] || 0) - Number(b.match(/slide(\d+)/)?.[1] || 0))
    .map(name => xmlText(strFromU8(files[name]), 'a:t').filter(Boolean))

  return { kind: 'pptx', slides }
}

function parseSharedStrings(files: Record<string, Uint8Array>): string[] {
  const xml = files['xl/sharedStrings.xml']

  if (!xml) {return []}

  const doc = new DOMParser().parseFromString(strFromU8(xml), 'application/xml')

  return Array.from(doc.getElementsByTagName('si')).map(item =>
    Array.from(item.getElementsByTagName('t'))
      .map(text => text.textContent || '')
      .join('')
  )
}

function cellRef(value: string): { col: number; row: number } {
  const match = /^([A-Z]+)(\d+)$/.exec(value)

  if (!match) {return { col: 0, row: 0 }}
  let col = 0

  for (const char of match[1]) {col = col * 26 + (char.charCodeAt(0) - 64)}

  return { col: Math.max(0, col - 1), row: Math.max(0, Number(match[2]) - 1) }
}

function parseXlsx(files: Record<string, Uint8Array>): OfficeView {
  const shared = parseSharedStrings(files)

  const sheetNames = files['xl/workbook.xml']
    ? Array.from(
        new DOMParser()
          .parseFromString(strFromU8(files['xl/workbook.xml']), 'application/xml')
          .getElementsByTagName('sheet')
      ).map(sheet => sheet.getAttribute('name') || 'Sheet')
    : []

  const sheets = Object.keys(files)
    .filter(name => /^xl\/worksheets\/sheet\d+\.xml$/.test(name))
    .sort((a, b) => Number(a.match(/sheet(\d+)/)?.[1] || 0) - Number(b.match(/sheet(\d+)/)?.[1] || 0))
    .map((name, index) => {
      const doc = new DOMParser().parseFromString(strFromU8(files[name]), 'application/xml')
      const rows: string[][] = []

      for (const cell of Array.from(doc.getElementsByTagName('c')).slice(0, 4000)) {
        const ref = cellRef(cell.getAttribute('r') || '')
        const type = cell.getAttribute('t')
        const raw = cell.getElementsByTagName('v')[0]?.textContent || ''
        const value = type === 's' ? (shared[Number(raw)] ?? '') : raw
        const row = rows[ref.row] ?? (rows[ref.row] = [])
        row[ref.col] = value
      }

      return {
        name: sheetNames[index] || `Sheet ${index + 1}`,
        rows: rows.slice(0, 200).map(row => (row || []).slice(0, 24).map(value => value ?? ''))
      }
    })

  return { kind: 'xlsx', sheets }
}

function parseOdf(files: Record<string, Uint8Array>): OfficeView {
  const xml = files['content.xml']

  if (!xml) {throw new Error('content.xml is missing')}

  const text = xmlText(strFromU8(xml), 'text:p').filter(Boolean)

  return { kind: 'odf', paragraphs: text }
}

export async function loadOffice(path: string): Promise<OfficeView> {
  const dataUrl = await readDesktopFileDataUrl(path)
  const base64 = dataUrl.includes(',') ? dataUrl.slice(dataUrl.indexOf(',') + 1) : dataUrl
  const binary = atob(base64)
  const bytes = Uint8Array.from(binary, char => char.charCodeAt(0))

  if (bytes.byteLength > 40 * 1024 * 1024) {throw new Error('This document is too large to preview inline')}
  const files = unzipSync(bytes)
  const ext = extension(path)

  if (ext === 'docx' || ext === 'doc') {return parseDocx(files)}

  if (ext === 'pptx' || ext === 'ppt') {return parsePptx(files)}

  if (ext === 'xlsx' || ext === 'xls') {return parseXlsx(files)}

  return parseOdf(files)
}

/**
 * A dependency-free Office preview: unzip the OOXML/ODF container and render
 * its text/rows/slides. It is intentionally read-only and basic, but it lets
 * the panel show the document instead of pushing every Office file outward.
 */
export function OfficePreview({ path, reloadKey }: OfficePreviewProps) {
  const [state, setState] = useState<
    { status: 'error'; message: string } | { status: 'loading' } | { status: 'ready'; view: OfficeView }
  >({ status: 'loading' })

  useEffect(() => {
    let cancelled = false

    setState({ status: 'loading' })
    void loadOffice(path).then(
      view => {
        if (!cancelled) {setState({ status: 'ready', view })}
      },
      (error: unknown) => {
        if (!cancelled) {
          setState({ status: 'error', message: error instanceof Error ? error.message : String(error) })
        }
      }
    )

    return () => {
      cancelled = true
    }
  }, [path, reloadKey])

  if (state.status === 'loading') {
    return (
      <div className="flex h-full items-center gap-2 p-4 text-[0.72rem] text-muted-foreground" role="status">
        <Codicon name="loading" size="0.8rem" spinning />
        Loading document…
      </div>
    )
  }

  if (state.status === 'error') {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center">
        <Codicon name="file-binary" size="1.2rem" />
        <div className="text-[0.72rem] font-medium text-foreground">Could not preview this document</div>
        <div className="max-w-64 break-words text-[0.66rem] text-muted-foreground">{state.message}</div>
      </div>
    )
  }

  const view = state.view

  if (view.kind === 'xlsx') {
    return (
      <div className="min-h-0 flex-1 overflow-auto p-3">
        {(view.sheets || []).map(sheet => (
          <section className="mb-5" key={sheet.name}>
            <div className="mb-1 text-[0.7rem] font-medium text-foreground">{sheet.name}</div>
            <table className="border-collapse text-[0.64rem] text-(--ui-text-secondary)">
              <tbody>
                {sheet.rows.map((row, rowIndex) => (
                  <tr key={rowIndex}>
                    {row.map((cell, cellIndex) => (
                      <td
                        className="max-w-48 truncate border border-(--ui-stroke-tertiary) px-1.5 py-0.5"
                        key={cellIndex}
                        title={cell}
                      >
                        {cell}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ))}
      </div>
    )
  }

  if (view.kind === 'pptx') {
    return (
      <div className="min-h-0 flex-1 overflow-auto p-3">
        <div className="grid gap-3">
          {(view.slides || []).map((slide, index) => (
            <section
              className="aspect-video max-h-72 overflow-auto rounded-md border border-(--ui-stroke-tertiary) bg-(--ui-bg-elevated) p-3"
              key={index}
            >
              <div className="mb-2 text-[0.62rem] uppercase tracking-wide text-muted-foreground">Slide {index + 1}</div>
              <div className="flex flex-col gap-1 text-[0.72rem] text-foreground">
                {slide.length ? slide.map((line, lineIndex) => <div key={lineIndex}>{line}</div>) : <div>—</div>}
              </div>
            </section>
          ))}
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-0 flex-1 overflow-auto p-4">
      <div className="mx-auto flex max-w-2xl flex-col gap-2">
        {(view.paragraphs || []).map((paragraph, index) => (
          <p className="text-[0.74rem] leading-relaxed text-(--ui-text-secondary)" key={index}>
            {paragraph}
          </p>
        ))}
      </div>
    </div>
  )
}

export function officeExtension(path: string): boolean {
  return /\.(docx?|xlsx?|pptx?|odt|ods|odp)$/i.test(path)
}
