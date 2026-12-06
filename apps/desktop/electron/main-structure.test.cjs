'use strict'

// Guard against over-broad edits to main.cjs: the primary window factory was
// deleted once (commit 48598e1, while removing the pet overlay) but its call
// sites stayed, so `electron .` crashed on boot with
// "ReferenceError: createWindow is not defined".

const test = require('node:test')
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')

const source = fs.readFileSync(path.join(__dirname, 'main.cjs'), 'utf8')

test('main.cjs defines the primary window factory it calls', () => {
  assert.match(source, /function createWindow\s*\(\)/)
  assert.match(source, /createWindow\(\)/)
})

test('the primary window wires the shared chrome handlers and starts Alice', () => {
  const body = source.slice(source.indexOf('function createWindow('))

  assert.match(body, /wireCommonWindowHandlers\(mainWindow\)/)
  assert.match(body, /startAlice\(\)/)
})

test('main.cjs does not reference the removed pet overlay', () => {
  assert.doesNotMatch(source, /closePetOverlay|petOverlayWindow|petOverlay/)
})
