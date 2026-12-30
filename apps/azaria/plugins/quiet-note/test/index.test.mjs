// quiet-note — an app's word joins a conversation and starts nothing, and never speaks as the person (DGO-4606). The
// harness is replaced by its seams, the command registry and the agent's three ways in; the real path, with a turn that
// does not start and the next one that reads the note, is tools/fence-bench/run.sh (case 14).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { apply } from '../lib/index.js'

function run(rawInput, origin) {
  let command
  const calls = []
  const agent = Object.fromEntries(['inject', 'followup', 'steer'].map((way) => [way, (m) => calls.push([way, m])]))
  agent.session = { header: { origin } }
  apply({ commands: { register: (c) => { command = c } } })
  return { result: command.handler({ agent, rawInput }), calls, command }
}

test('a note waits in the inbox: none of the ways that start a turn is used', () => {
  const { result, calls } = run(JSON.stringify({ text: 'two\nlines', from: 'calendar' }))
  assert.equal(result.kind, 'success')
  assert.deepEqual(calls.map(([way]) => way), ['inject'])
  const text = calls[0][1].content[0].text
  assert.match(text, /two\nlines$/)
  assert.match(text, /note from calendar/)
})

test('it carries who left it, and is never the person’s', () => {
  for (const from of ['user', undefined, 'a\nb']) {
    const { source } = run(JSON.stringify({ text: 'x', from })).calls[0][1]
    assert.equal(source.kind, 'quiet-note')
    assert.ok(source.summary && !source.summary.includes('\n'))
  }
})

test('a note without words is refused', () => {
  assert.throws(() => run('{"text":"  "}'))
  assert.throws(() => run('hello'))
})

test('a helper takes none: one waiting would keep its result from its parent', () => {
  const { result, calls } = run(JSON.stringify({ text: 'x' }), 'subagent')
  assert.deepEqual([result.kind, calls.length], ['error', 0])
})

test('the harness loads it, and the door has no other way for a message that does not wake', () => {
  const at = (p) => readFileSync(new URL(`../../../${p}`, import.meta.url), 'utf8')
  assert.match(at('harness/profile/cordis.patch.yml'), /- id: quiet-note\n\s+name: '\/opt\/bina\/plugins\/quiet-note\/lib\/index\.js'/)
  assert.match(at('adapter/server.mjs'), /if \(b\.wake === false\) \{ await leave\(id, b\); return/)
})
