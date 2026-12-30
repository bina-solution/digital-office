// turn-undo — a turn's file changes go back, and nobody else's do (DGO-4612). Real files and the real store and door; the
// harness is replaced by its seams, the file events and the command registry. The real tools: tools/fence-bench (case 16).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, utimesSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import path from 'node:path'
import { apply } from '../lib/index.js'
import { Changes } from '../lib/store.js'
import { createChanges } from '../../../adapter/changes.mjs'
import { createForget } from '../../../adapter/forget.mjs'

const uuid = (n) => `session-00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
const base = mkdtempSync(path.join(homedir(), 'turn-undo-'))       // not under /tmp: what is there is scratch, and not kept
process.on('exit', () => rmSync(base, { recursive: true, force: true }))
let count = 0

/** An office of its own: a home, a folder of files, the plugin on them, and what the harness would do. */
function office(t, config = {}) {
  const at = path.join(base, String(count += 1)), home = path.join(at, 'home'), file = (n) => path.join(at, n)
  mkdirSync(home, { recursive: true })
  process.env.DSH_HOME = home
  const on = {}, commands = {}, notes = [], agents = new Map(), store = new Changes({ home, ...config })
  const settled = async () => { await new Promise((r) => setImmediate(r)); await Promise.all(store.queues.values()) }
  apply({
    on: (e, f) => { (on[e] ||= []).push(f) }, get: (n) => (n === 'agents' ? agents : undefined), effect: (f) => t.after(f()),
    fs: { processPath: (x) => x }, commands: { register: (c) => { commands[c.name] = c } },
  }, { store })
  const session = (n, parent) => { const s = { id: uuid(n), header: parent ? { origin: 'subagent', parentSession: parent.id } : {} }; agents.set(s.id, { session: s, inject: (m) => notes.push([s.id, m.content[0].text]) }); return s }
  const emit = (e, ...a) => (on[e] || []).forEach((f) => f(...a))
  const turn = (s, n) => emit('session/event', s, { type: 'turn/start', data: { turn: n } })
  const end = (s, n) => emit('session/event', s, { type: 'turn/end', data: { turn: n } })
  /** One call of a file tool: announced, carried out, told. `text` null deletes; `broken`: the write itself fails. */
  const write = async (s, name, text, broken, over) => {
    const exec = { agent: agents.get(s.id) }, target = file(name)
    await on[`fs/${text === null ? 'delete' : 'write'}-intent`][0](target, exec, async () => undefined)
    if (broken) return
    if (text === null) rmSync(target); else writeFileSync(target, text)
    emit('fs/observed', target, { kind: 'present' }, exec)
    if (over !== undefined) writeFileSync(target, over)              // somebody else, before the copy was taken
    await settled()
  }
  const door = createChanges({ home, run: async (id, line) => { const [, c, raw] = /^\/(\S+) (.*)$/s.exec(line); return { result: await commands[c].handler({ agent: agents.get(id), rawInput: raw }) } } })
  return { store, settled, home, file, session, turn, end, write, door, notes, read: (n) => (existsSync(file(n)) ? readFileSync(file(n), 'utf8') : null), put: (n, x) => writeFileSync(file(n), x) }
}
const why = (code, words) => (e) => e.code === code && (!words || words.test(e.message))

test('a turn goes back whole: a changed file, a new one and a deleted one; and forward again', async (t) => {
  const o = office(t), s = o.session(1)
  o.put('changed', 'one\n'); o.put('gone', 'keep me\n'); chmodSync(o.file('gone'), 0o755)
  o.turn(s, 1); await o.write(s, 'changed', 'two\n'); await o.write(s, 'changed', 'three\n'); await o.write(s, 'new', 'x'); await o.write(s, 'gone', null); o.end(s, 1)
  const r = await o.door.undo(s.id, {})
  assert.deepEqual([r.turn, r.files.length], [1, 3])
  assert.deepEqual(['changed', 'new', 'gone'].map(o.read), ['one\n', null, 'keep me\n'])
  assert.equal(statSync(o.file('gone')).mode & 0o777, 0o755)
  assert.deepEqual(o.door.turns(s.id)[0].files.map((f) => [f.change, f.state]), [['changed', 'undone'], ['added', 'undone'], ['deleted', 'undone']])
  assert.match(o.notes[0][1], /took back the changes of turn 1/)
  assert.deepEqual((await o.door.undo(s.id, {})).files, [])       // there is nothing more to take back
  await o.door.undo(s.id, { redo: true })
  assert.deepEqual(['changed', 'new', 'gone'].map(o.read), ['three\n', 'x', null])
})

test('what somebody else wrote is never written over, and then nothing of the turn moves', async (t) => {
  const o = office(t), s = o.session(1), other = o.session(2)
  o.put('a', 'a0'); o.put('b', 'b0'); o.put('c', 'c0')
  o.turn(s, 1); o.turn(other, 1)
  await o.write(s, 'a', 'a1'); await o.write(s, 'b', 'b1'); await o.write(other, 'c', 'c1')
  await o.write(s, 'd', 'd1'); o.put('d', 'by hand'); await o.write(s, 'd', 'd2')      // in the middle of the turn
  await o.write(s, 'e', 'e1', false, 'by hand')                  // and in the moment after the write
  o.end(s, 1); o.end(other, 1); o.put('b', 'by hand')
  await assert.rejects(o.door.undo(s.id, { turn: 1 }), why('undo/blocked', /\/b: it was changed after[^]*\/d: something else wrote[^]*\/e: something else wrote/))
  assert.deepEqual(['a', 'b', 'c', 'd', 'e'].map(o.read), ['a1', 'by hand', 'c1', 'd2', 'by hand'])
  assert.deepEqual(o.door.turns(s.id)[0].files.map((f) => path.basename(f.file)), ['a', 'b', 'd', 'e'])  // the other's is not in it
  assert.deepEqual((await o.door.undo(s.id, { turn: 1, files: [o.file('a')] })).files, [o.file('a')])
  assert.equal(o.read('a'), 'a0')
  await assert.rejects(o.door.undo(s.id, { turn: 1, files: [o.file('c')] }), why('undo/blocked', /no such change/))
})

test('an older turn goes back only after the later one on the same file', async (t) => {
  const o = office(t), s = o.session(1); o.put('a', '0')
  for (const n of [1, 2]) { o.turn(s, n); await o.write(s, 'a', String(n)); o.end(s, n) }
  await assert.rejects(o.door.undo(s.id, { turn: 1 }), why('undo/blocked'))
  await o.door.undo(s.id, {}); assert.equal(o.read('a'), '1')
  await o.door.undo(s.id, {}); assert.equal(o.read('a'), '0')
  await o.door.undo(s.id, { redo: true }); assert.equal(o.read('a'), '1')      // and forward in the order it was made
  await o.door.undo(s.id, { redo: true }); assert.equal(o.read('a'), '2')
})

test('a write cut in the middle and tried again: the first copy stays, and is not passed off as the whole', async (t) => {
  const o = office(t), s = o.session(1); o.put('a', 'whole')
  o.turn(s, 1); await o.write(s, 'a', 'x', true); o.put('a', 'wh'); await o.write(s, 'a', 'new'); o.end(s, 1); await o.settled()
  await assert.rejects(o.door.undo(s.id, {}), why('undo/blocked', /something else wrote/))
  assert.equal(readFileSync(o.store.sides(s.id, 1, o.file('a')).before, 'utf8'), 'whole')
})

test('forward again is the change taken last, also when an older one was taken before it', async (t) => {
  const o = office(t), s = o.session(1); o.put('a', '0')
  for (const n of [1, 2]) { o.turn(s, n); await o.write(s, 'a', String(n)); o.end(s, n); await o.settled(); await o.door.undo(s.id, {}) }
  await o.door.undo(s.id, { redo: true }); assert.equal(o.read('a'), '2')
})

test('an undo that cannot read a later file puts nothing over a person either', async (t) => {
  const o = office(t), s = o.session(1), look = o.store.look
  for (const n of ['a', 'b']) o.put(n, `${n}0`)
  o.turn(s, 1); for (const n of ['a', 'b']) await o.write(s, n, `${n}1`); o.end(s, 1); await o.settled()
  o.store.look = function (file, id) { if (file === o.file('b') && o.read('a') === 'a0') { o.put('a', 'by hand'); return Promise.reject(new Error('EACCES')) } return look.call(this, file, id) }
  await assert.rejects(o.door.undo(s.id, {}), why('undo/blocked', /\/b: EACCES/))
  assert.deepEqual(['a', 'b'].map(o.read), ['by hand', 'b1'])
})

test('an undo that falls in the middle puts back what it did, and never over a person who wrote meanwhile', async (t) => {
  const o = office(t), s = o.session(1)
  for (const n of ['a', 'b', 'c']) o.put(n, `${n}0`)
  o.turn(s, 1); for (const n of ['a', 'b', 'c']) await o.write(s, n, `${n}1`); o.end(s, 1); await o.settled()
  const put = o.store.put
  o.store.put = async function (id, file, ...more) { if (file === o.file('c') && o.read('c') === 'c1') { o.put('a', 'by hand'); o.put('c', ''); throw new Error('ENOSPC') } return put.call(this, id, file, ...more) }
  await assert.rejects(o.door.undo(s.id, {}), why('undo/blocked', /\/c: ENOSPC/))
  assert.deepEqual(['a', 'b', 'c'].map(o.read), ['by hand', 'b1', 'c1'])
})

test('one long turn is bounded too, and the last turn is never dropped whole', async (t) => {
  const o = office(t, { maxTalk: 25 }), s = o.session(1)
  o.turn(s, 1); for (const n of ['a', 'b', 'c', 'd', 'e', 'f', 'g']) await o.write(s, n, n.repeat(10))
  assert.equal(o.store.sizes(s.id).reduce((sum, [, size]) => sum + size, 0), 50)
  o.end(s, 1); await o.settled()
  assert.deepEqual(o.door.turns(s.id)[0].files.map((f) => f.state), ['done', 'done', 'done', 'done', 'done', 'too-big', 'too-big'])
  o.turn(s, 2); await o.write(s, 'h', 'h'.repeat(10)); o.end(s, 2); await o.settled()      // and the turn after it has its own point
  assert.deepEqual(o.door.turns(s.id).map((x) => [x.turn, x.files[0].state]), [[2, 'done']])
})

test('not while it works, nor while a helper of it does; a helper’s change belongs to the turn that opened it', async (t) => {
  const o = office(t), s = o.session(1), helper = o.session(2, s), deep = o.session(3, helper); o.put('a', '0')
  o.turn(s, 4); o.turn(deep, 1); await o.write(deep, 'a', '1')
  await assert.rejects(o.door.undo(s.id, {}), why('undo/running'))
  o.end(s, 4)
  await assert.rejects(o.door.undo(s.id, {}), why('undo/running'))
  o.end(deep, 1)
  assert.equal((await o.door.undo(s.id, {})).turn, 4); assert.equal(o.read('a'), '0')
  await assert.rejects(o.door.undo(helper.id, {}), why('undo'))
})

test('a write that failed, or that left the file as it was, is no change; the record outlives a restart', async (t) => {
  const o = office(t), s = o.session(1); o.put('a', '0'); o.put('b', '0')
  o.turn(s, 1); await o.write(s, 'a', 'x', true); await o.write(s, 'b', '0'); o.end(s, 1)
  assert.deepEqual(o.door.turns(s.id), [])
  o.turn(s, 2); await o.write(s, 'a', '2'); o.end(s, 2)
  const later = new Changes({ home: o.home })
  assert.equal(later.turns(s.id)[0].turn, 2)
  assert.equal((await later.back(s.id)).files.length, 1); assert.equal(o.read('a'), '0')
})

test('one file’s difference, and a file too large to keep', async (t) => {
  const o = office(t, { maxFile: 100 }), s = o.session(1); o.put('a', 'one\ntwo\n'); o.put('big', 'x'.repeat(200))
  o.turn(s, 1); await o.write(s, 'a', 'one\nthree\n'); await o.write(s, 'new', 'n\n'); await o.write(s, 'big', 'y'); o.end(s, 1)
  assert.match((await o.door.diff(s.id, 1, o.file('a'))).diff, /^--- a\/.*\n\+\+\+ b\/.*\n@@.*@@\n one\n-two\n\+three\n$/)
  assert.match((await o.door.diff(s.id, 1, o.file('new'))).diff, /^--- \/dev\/null\n[^]*\+n\n$/)
  assert.equal((await o.door.diff(s.id, 1, o.file('big'))).tooBig, true)
  await assert.rejects(o.door.diff(s.id, 1, '/etc/passwd'), why('changes/file'))
  await assert.rejects(o.door.undo(s.id, { files: [o.file('big')] }), why('undo/blocked', /too large/))
  assert.deepEqual(o.door.turns('../../etc'), []); assert.throws(() => o.store.dir('../../etc'))
})

test('copies are bounded, private, and go with a conversation deleted for good', async (t) => {
  const o = office(t, { maxTalk: 25 }), s = o.session(1), store = o.store, dir = store.dir(s.id); o.put('a', '0'.repeat(10))
  for (const n of [1, 2, 3]) { o.turn(s, n); await o.write(s, 'a', String(n).repeat(10)); o.end(s, n); await o.settled() }
  assert.deepEqual(store.turns(s.id).map((x) => x.turn), [3])
  assert.equal(readdirSync(dir).length, 3)
  assert.deepEqual([dir, ...readdirSync(dir).map((n) => path.join(dir, n))].map((p) => statSync(p).mode & 0o777), [0o700, 0o600, 0o600, 0o600])
  createForget({ home: o.home, open: () => new Set() }).forget([s.id]); assert.equal(existsSync(dir), false)
  o.turn(s, 9); await o.write(s, 'a', 'z'); o.end(s, 9)
  store.sweep(); assert.equal(existsSync(dir), true)
  for (const n of readdirSync(dir)) utimesSync(path.join(dir, n), 1, 1)
  store.sweep(); assert.equal(existsSync(dir), false)
})

test('the harness loads it, and the door has its ways in', () => {
  const at = (p) => readFileSync(new URL(`../../../${p}`, import.meta.url), 'utf8')
  assert.match(at('harness/profile/cordis.patch.yml'), /- id: turn-undo\n\s+name: '\/opt\/bina\/plugins\/turn-undo\/lib\/index\.js'/)
  assert.match(at('adapter/server.mjs'), /sub === "changes" && req\.method === "GET"\) \|\| \(sub === "undo" && req\.method === "POST"/)
})
