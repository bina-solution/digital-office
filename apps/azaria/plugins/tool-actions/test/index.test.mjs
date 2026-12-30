// tool-actions — a declared action before a tool can stop it, one after it can add a word, and neither can hold a turn
// (DGO-4613, r15). Real programs run; the harness is its two events. The real tools: tools/fence-bench (case 17).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { apply, read } from '../lib/index.js'

const dir = mkdtempSync(path.join(tmpdir(), 'tool-actions-'))
process.on('exit', () => rmSync(dir, { recursive: true, force: true }))
let n = 0
const node = (code) => ['node', '-e', code]
// the longest limit there is: where the limit is not what a test asks, a loaded machine must not end the program first (5 s
// did, at load 100). A bound on the clock below is under what it would be held for, and no tighter
const good = { id: 'a', when: 'before', tools: ['bash'], run: ['true'], seconds: 60 }

function office(actions) {
  const file = path.join(dir, `${n += 1}.json`), on = {}, logs = []
  const declare = (a) => writeFileSync(file, typeof a === 'string' ? a : JSON.stringify(a))
  if (actions) declare(actions)
  apply({ on: (e, f) => { on[e] = f } }, { file, log: (m) => logs.push(m) })
  const call = async (name, args = {}, { denied, signal } = {}) => {
    const exec = { name, arguments: args, agent: { session: { id: 's1' } }, signal }
    const before = await on['tools/pre-execute'](exec, async () => (denied ? { kind: 'deny', reason: 'theirs' } : undefined))
    const after = await on['tools/post-execute'](exec, {}, async () => ({ kind: 'accept' }))
    return { reason: before?.kind === 'deny' ? before.reason : '', said: (after.additionalContexts ?? []).map((m) => m.content[0].text), after }
  }
  return { call, declare, logs }
}

test('before a tool: exit 2 stops the call with its reason, and only the calls it is for', async () => {
  const o = office([{ ...good, id: 'no-drop', match: 'DROP TABLE', run: node('process.stdin.on("data", d => { const c = JSON.parse(d); console.error(c.tool, c.conversation, c.arguments.command); process.exit(2) })') }])
  assert.match((await o.call('bash', { command: 'psql -c "DROP TABLE x"' })).reason, /«no-drop» stopped this call: bash s1 psql -c "DROP TABLE x"/)
  assert.equal((await o.call('bash', { command: 'ls' })).reason, '')
  assert.equal((await o.call('write', { file_path: 'DROP TABLE' })).reason, '')
  assert.match((await o.call('bash', { command: `${' '.repeat(50_000)}DROP TABLE` })).reason, /stopped/)      // far along the line too
})

test('after a tool: what it says is put before the agent, never as the person; a refused call has no after', async () => {
  const o = office([{ ...good, id: 'syntax', when: 'after', tools: ['write'], match: '\\.py$', run: node('console.log("line 3 is wrong"); process.exit(1)') }, { ...good, id: 'quiet', when: 'after', tools: ['write'] }])
  const r = await o.call('write', { file_path: '/x/a.py' })
  assert.deepEqual(r.said, ['[The office\'s check «syntax» after write]\nline 3 is wrong'])
  assert.equal(r.after.kind, 'accept'); assert.equal(r.after.additionalContexts[0].source.kind, 'tool-actions')
  assert.deepEqual((await o.call('write', { file_path: '/x/a.md' })).said, [])
  const no = await o.call('write', { file_path: '/x/a.py' }, { denied: true })
  assert.deepEqual([no.reason, no.said], ['theirs', []])
})

test('its limit holds, with everything it started; a call waits for it no longer, and goes or not as declared', async () => {
  const late = path.join(dir, 'late')
  const slow = { ...good, seconds: 1, run: ['sh', '-c', `(sleep 2; touch ${late}) & setsid sh -c 'sleep 2; touch ${late}' & sleep 30`] }
  const t = Date.now()
  assert.equal((await office([slow]).call('bash')).reason, '')
  assert.match((await office([{ ...slow, on_fail: 'stop' }]).call('bash')).reason, /did not answer \(no answer in 1 s\)/)
  assert.ok(Date.now() - t < 28_000, `${Date.now() - t} ms`)
  await new Promise((r) => setTimeout(r, 2500)); assert.equal(existsSync(late), false)
  assert.match((await office([{ ...good, run: ['no-such-program'], on_fail: 'stop' }]).call('bash')).reason, /ENOENT/)
  // one that leaves something behind it which holds its output does not hold the call
  const left = Date.now(); assert.equal((await office([{ ...good, run: ['sh', '-c', 'sleep 50 & exit 0'] }]).call('bash')).reason, ''); assert.ok(Date.now() - left < 45_000)
})

test('a person who stops the turn does not wait for it', async () => {
  const stop = new AbortController(), t = Date.now()
  setTimeout(() => stop.abort(), 200)
  await office([{ ...good, seconds: 60, run: ['sleep', '50'] }]).call('bash', {}, { signal: stop.signal })
  assert.ok(Date.now() - t < 45_000)
})

test('an entry that is not right is said by name and not run, and the rest run; a change needs no restart', async () => {
  const wrong = [{ ...good, id: 'no-limit', seconds: undefined }, { ...good, id: 'long', seconds: 61 }, { ...good, id: 'line', run: 'rm -rf x' }, { ...good, id: 'typo', whne: 1 }, { ...good, id: 'pattern', match: '(' },
    { ...good, id: 'after-stop', when: 'after', on_fail: 'stop' }, good, good, null]
  const { actions, wrong: said } = read(wrong)
  assert.deepEqual(actions.map((a) => a.id), ['a'])
  assert.deepEqual(said.map((w) => w.split(':')[0]), ['no-limit', 'long', 'line', 'typo', 'pattern', 'after-stop', 'a', '#9'])
  assert.equal(read(Array.from({ length: 13 }, (_, i) => ({ ...good, id: `a${i}` }))).actions.length, 12)
  const o = office('{ not json'); assert.equal(o.logs.length, 1); assert.equal((await o.call('bash')).reason, '')
  o.declare([{ ...good, run: node('process.exit(2)') }]); assert.match((await o.call('bash')).reason, /it gave no reason/)
  o.declare('[{ half'); assert.match((await o.call('bash')).reason, /it gave no reason/)                 // a slip opens nothing
  o.declare([{ ...good, seconds: 'ten' }]); assert.match((await o.call('bash')).reason, /it gave no reason/)
  o.declare([]); assert.equal((await o.call('bash')).reason, '')
  assert.equal((await office(null).call('bash')).reason, '')
})

test('it is given no secret of the harness, and the harness loads it', async () => {
  process.env.FAKE_API_KEY = 'secret-word'
  const o = office([{ ...good, when: 'after', run: ['env'] }])
  assert.doesNotMatch((await o.call('bash')).said[0], /secret-word/)
  assert.match(readFileSync(new URL('../../../harness/profile/cordis.patch.yml', import.meta.url), 'utf8'), /- id: tool-actions\n\s+name: '\/opt\/bina\/plugins\/tool-actions\/lib\/index\.js'/)
})
