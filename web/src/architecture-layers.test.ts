import { readdirSync, readFileSync, statSync } from "node:fs"
import { join } from "node:path"

import { describe, expect, it } from "vitest"

// Layer contract for the dashboard (`web/`): the data/state layer must not
// import runtime values from the UI layer. Type-only imports are erased at
// build time and are allowed. Mirrors apps/desktop/src/architecture-layers.test.ts.

const ROOT = import.meta.dirname
const UI_PREFIXES = ["@/pages/", "@/components/", "../pages/", "../components/", "../../pages/", "../../components/"]

function walk(dir: string, files: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)

    if (statSync(full).isDirectory()) {
      walk(full, files)
    } else if (/\.(ts|tsx)$/.test(entry) && !/\.test\.(ts|tsx)$/.test(entry)) {
      files.push(full)
    }
  }

  return files
}

interface ImportStatement {
  clause: string
  source: string
}

function importsOf(source: string): ImportStatement[] {
  const found: ImportStatement[] = []
  const re = /(?:^|\n)\s*(?:import|export)\s+([\s\S]*?)\s+from\s+['"]([^'"]+)['"]/g
  let match: RegExpExecArray | null

  while ((match = re.exec(source)) !== null) {
    found.push({ clause: match[1].trim(), source: match[2] })
  }

  return found
}

function isTypeOnly(clause: string): boolean {
  if (clause.startsWith("type ")) return true
  const named = clause.match(/^\{([\s\S]*)\}$/)
  if (!named) return false
  const specifiers = named[1].split(",").map(part => part.trim()).filter(Boolean)
  return specifiers.length > 0 && specifiers.every(part => part.startsWith("type "))
}

describe("web layer contract", () => {
  it("lib/ and contexts/ import no runtime values from pages/ or components/", () => {
    const violations: string[] = []

    for (const file of [...walk(join(ROOT, "lib")), ...walk(join(ROOT, "contexts"))]) {
      for (const statement of importsOf(readFileSync(file, "utf8"))) {
        const crossesLayer = UI_PREFIXES.some(prefix => statement.source.startsWith(prefix))
        if (!crossesLayer || isTypeOnly(statement.clause)) continue
        violations.push(`${file.replace(`${ROOT}/`, "")} → ${statement.source}`)
      }
    }

    expect(violations).toEqual([])
  })

  it("api slices depend only on the API client/types modules", () => {
    const violations: string[] = []
    for (const file of walk(join(ROOT, "lib", "api", "slices"))) {
      for (const statement of importsOf(readFileSync(file, "utf8"))) {
        if (statement.source !== "../client" && statement.source !== "../types") {
          violations.push(`${file.replace(`${ROOT}/`, "")} → ${statement.source}`)
        }
      }
    }
    expect(violations).toEqual([])
  })
})
