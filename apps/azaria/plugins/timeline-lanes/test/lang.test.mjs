/** The timeline speaks the DGO's language: an English DGO reads no Hebrew in any label (DGO-3313). */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { L, holdLanguage, readLanguage } from '../lib/lang.js'
import { closeAll, createTrack, project, sessionInfo } from '../lib/mapping.js'

const HEBREW = /[\u0590-\u05FF]/
const source = readFileSync(new URL('../lib/mapping.js', import.meta.url), 'utf8')
const types = [...new Set([...source.matchAll(/^ {2}'([a-z-]+(?:\/[a-z-]+)+)':/gm)].map((m) => m[1]))]

function labels (lang) {
  holdLanguage(lang)
  try {
    const out = []
    for (const header of [{}, { parentSession: 'session-1' }]) {
      const track = createTrack(sessionInfo({ id: 'session-1234abcd', header }), { verbose: true })
      types.forEach((type, i) => out.push(...project(track, { type, seq: i, time: i, data: { turn: 1, step: 1, removed: 2, removedCount: 1 } })))
      project(track, { type: 'step/start', seq: 900, time: 900, data: { turn: 2, step: 1 } })
      out.push(...project(track, { type: 'assistant/message', seq: 901, time: 901, data: { turn: 2, step: 1, interrupted: true, usage: { totalTokens: 5 } } }))
      project(track, { type: 'turn/start', seq: 902, time: 902, data: { turn: 3 } })
      out.push(...project(track, { type: 'user/message', seq: 903, time: 903, data: { source: { kind: 'user' }, content: 'hello' } }))
      out.push(...closeAll(track, 999))
    }
    return out.map((r) => `${r.svc} | ${r.label}`)
  } finally { holdLanguage() }
}

test('every event this build names is read in English on an English DGO', () => {
  assert.ok(types.length > 45, `the vocabulary was found (${types.length})`)
  assert.deepEqual(labels('en').filter((l) => HEBREW.test(l)), [])
})

test('and in Hebrew on a Hebrew one', () => {
  const he = labels('he')
  assert.ok(he.every((l) => HEBREW.test(l)))
  assert.equal(he.length, labels('en').length)
})

test('the language is the compiled locale\'s, Hebrew without one', () => {
  const root = mkdtempSync(join(tmpdir(), 'lang-'))
  try {
    assert.equal(readLanguage(root), 'he')
    mkdirSync(join(root, '.generated/registry'), { recursive: true })
    writeFileSync(join(root, '.generated/registry/locale.json'), JSON.stringify({ active: 'en', default: 'he' }))
    assert.equal(readLanguage(root), 'en')
  } finally { rmSync(root, { recursive: true, force: true }) }
  holdLanguage('en')
  assert.equal(L('סבב', 'Turn'), 'Turn')
  holdLanguage()
})
