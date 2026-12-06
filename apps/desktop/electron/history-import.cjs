'use strict'

// Import browser history from the browsers installed on this computer.
//
// SQLite databases are copied to a temp file before opening: Chrome/Firefox keep
// them locked while running, and we must never touch the live store. All reads
// are local; nothing leaves the machine.

const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const crypto = require('node:crypto')

let DatabaseSync
try {
  ;({ DatabaseSync } = require('node:sqlite'))
} catch {
  DatabaseSync = null
}

const MAX_TOTAL = 3000
const MAX_PER_SOURCE = 800

function exists(file) {
  try {
    return fs.existsSync(file)
  } catch {
    return false
  }
}

function readDirs(dir) {
  try {
    return fs
      .readdirSync(dir, { withFileTypes: true })
      .filter(entry => entry.isDirectory())
      .map(entry => entry.name)
  } catch {
    return []
  }
}

function chromeBases() {
  const home = os.homedir()

  if (process.platform === 'darwin') {
    const support = path.join(home, 'Library', 'Application Support')

    return [
      ['chrome', 'Chrome', path.join(support, 'Google', 'Chrome')],
      ['chromium', 'Chromium', path.join(support, 'Chromium')],
      ['brave', 'Brave', path.join(support, 'BraveSoftware', 'Brave-Browser')],
      ['edge', 'Edge', path.join(support, 'Microsoft Edge')],
      ['arc', 'Arc', path.join(support, 'Arc', 'User Data')],
      ['vivaldi', 'Vivaldi', path.join(support, 'Vivaldi')]
    ]
  }

  if (process.platform === 'win32') {
    const local = process.env.LOCALAPPDATA || path.join(home, 'AppData', 'Local')

    return [
      ['chrome', 'Chrome', path.join(local, 'Google', 'Chrome', 'User Data')],
      ['chromium', 'Chromium', path.join(local, 'Chromium', 'User Data')],
      ['brave', 'Brave', path.join(local, 'BraveSoftware', 'Brave-Browser', 'User Data')],
      ['edge', 'Edge', path.join(local, 'Microsoft', 'Edge', 'User Data')],
      ['vivaldi', 'Vivaldi', path.join(local, 'Vivaldi', 'User Data')]
    ]
  }

  return [
    ['chrome', 'Chrome', path.join(home, '.config', 'google-chrome')],
    ['chromium', 'Chromium', path.join(home, '.config', 'chromium')],
    ['brave', 'Brave', path.join(home, '.config', 'BraveSoftware', 'Brave-Browser')],
    ['edge', 'Edge', path.join(home, '.config', 'microsoft-edge')],
    ['vivaldi', 'Vivaldi', path.join(home, '.config', 'vivaldi')],
    ['chrome', 'Chrome (Flatpak)', path.join(home, '.var', 'app', 'com.google.Chrome', 'config', 'google-chrome')]
  ]
}

function firefoxProfiles() {
  const home = os.homedir()
  const roots =
    process.platform === 'darwin'
      ? [path.join(home, 'Library', 'Application Support', 'Firefox', 'Profiles')]
      : process.platform === 'win32'
        ? [path.join(process.env.APPDATA || path.join(home, 'AppData', 'Roaming'), 'Mozilla', 'Firefox', 'Profiles')]
        : [
            path.join(home, '.mozilla', 'firefox'),
            path.join(home, 'snap', 'firefox', 'common', '.mozilla', 'firefox'),
            path.join(home, '.var', 'app', 'org.mozilla.firefox', '.mozilla', 'firefox')
          ]

  const found = []

  for (const root of roots) {
    for (const profile of readDirs(root)) {
      const db = path.join(root, profile, 'places.sqlite')

      if (exists(db)) found.push([profile, db])
    }
  }

  return found
}

function safariHistory() {
  if (process.platform !== 'darwin') return []
  const db = path.join(os.homedir(), 'Library', 'Safari', 'History.db')

  return exists(db) ? [db] : []
}

function chromeTime(value) {
  const number = Number(value)
  if (!Number.isFinite(number) || number <= 0) return 0

  return Math.round(number / 1000 - 11644473600000)
}

function firefoxTime(value) {
  const number = Number(value)
  if (!Number.isFinite(number) || number <= 0) return 0

  return Math.round(number / 1000)
}

function safariTime(value) {
  const number = Number(value)
  if (!Number.isFinite(number) || number <= 0) return 0

  return Math.round((number + 978307200) * 1000)
}

function withTempCopy(dbPath, fn) {
  const temp = path.join(os.tmpdir(), `alice-history-${crypto.randomUUID()}${path.extname(dbPath)}`)

  try {
    fs.copyFileSync(dbPath, temp)
    // Browser timestamps (WebKit microseconds) exceed JS's safe integer range;
    // read them as BigInt and convert explicitly.
    const db = new DatabaseSync(temp, { readBigInts: true, readOnly: true })

    try {
      return fn(db)
    } finally {
      db.close()
    }
  } finally {
    try {
      fs.unlinkSync(temp)
    } catch {
      // best-effort temp cleanup
    }
  }
}

function chromeEntries(source, label, base, limit) {
  const entries = []

  for (const profile of readDirs(base)) {
    const db = path.join(base, profile, 'History')

    if (!exists(db)) continue

    try {
      entries.push(
        ...withTempCopy(db, database =>
          database
            .prepare(
              'SELECT url, title, visit_count, last_visit_time FROM urls WHERE hidden = 0 ORDER BY last_visit_time DESC LIMIT ?'
            )
            .all(limit)
            .map(row => ({
              lastVisit: chromeTime(row.last_visit_time),
              profile,
              source,
              sourceLabel: label,
              title: String(row.title || ''),
              url: String(row.url || ''),
              visitCount: Number(row.visit_count) || 0
            }))
        )
      )
    } catch {
      // A locked/corrupt profile must not abort the other browsers.
    }
  }

  return entries
}

function firefoxEntries(limit) {
  const entries = []

  for (const [profile, db] of firefoxProfiles()) {
    try {
      entries.push(
        ...withTempCopy(db, database =>
          database
            .prepare(
              'SELECT url, title, visit_count, last_visit_date FROM moz_places WHERE last_visit_date IS NOT NULL ORDER BY last_visit_date DESC LIMIT ?'
            )
            .all(limit)
            .map(row => ({
              lastVisit: firefoxTime(row.last_visit_date),
              profile,
              source: 'firefox',
              sourceLabel: 'Firefox',
              title: String(row.title || ''),
              url: String(row.url || ''),
              visitCount: Number(row.visit_count) || 0
            }))
        )
      )
    } catch {
      // best-effort
    }
  }

  return entries
}

function safariEntries(limit) {
  const entries = []

  for (const db of safariHistory()) {
    try {
      entries.push(
        ...withTempCopy(db, database =>
          database
            .prepare(
              'SELECT i.url AS url, v.title AS title, i.visit_count AS visit_count, v.visit_time AS visit_time FROM history_items i LEFT JOIN history_visits v ON v.history_item = i.id ORDER BY v.visit_time DESC LIMIT ?'
            )
            .all(limit)
            .map(row => ({
              lastVisit: safariTime(row.visit_time),
              profile: 'Safari',
              source: 'safari',
              sourceLabel: 'Safari',
              title: String(row.title || ''),
              url: String(row.url || ''),
              visitCount: Number(row.visit_count) || 0
            }))
        )
      )
    } catch {
      // Safari's DB is often protected; other sources still import.
    }
  }

  return entries
}

function importHistory(options = {}) {
  if (!DatabaseSync) {
    return { entries: [], error: 'SQLite support is unavailable in this runtime', sources: [] }
  }

  const limit = Math.min(MAX_PER_SOURCE, Math.max(1, Number(options.limit) || MAX_PER_SOURCE))
  const entries = []

  for (const [source, label, base] of chromeBases()) entries.push(...chromeEntries(source, label, base, limit))
  entries.push(...firefoxEntries(limit))
  entries.push(...safariEntries(limit))

  const seen = new Set()
  const deduped = entries
    .filter(entry => {
      if (!entry.url || !/^https?:/i.test(entry.url)) return false
      if (seen.has(entry.url)) return false
      seen.add(entry.url)

      return true
    })
    .sort((a, b) => b.lastVisit - a.lastVisit)
    .slice(0, Math.min(MAX_TOTAL, Number(options.max) || MAX_TOTAL))

  const counts = new Map()

  for (const entry of deduped) {
    const key = `${entry.source}\n${entry.sourceLabel}`
    const current = counts.get(key) || { count: 0, source: entry.source, label: entry.sourceLabel }
    current.count += 1
    counts.set(key, current)
  }

  return {
    entries: deduped,
    sources: Array.from(counts.values()).sort((a, b) => b.count - a.count)
  }
}

module.exports = { importHistory }
