import { strict as assert } from 'node:assert'
import { test } from 'node:test'

import { canonical, fenceRepeats } from '../lib/repeat.js'

/** The harness's three waterfalls, run as it runs them: a refused call still goes through post-execute. */
function harness(options) {
  const on = new Map(), agent = { session: { id: 's' }, cancelled: [], cancel(cause, opts) { this.cancelled.push([cause, opts]) } }
  fenceRepeats({ on: (event, fn) => on.set(event, fn) }, options)
  // each call is a step of its own unless it goes `beside` the one before it
  const call = async (args, answer, name = 'bash', beside = false) => {
    if (!beside) await on.get('agent/pre-step')?.({ agent, messages: [] }, async () => ({}))
    const exec = { name, arguments: args, agent }
    const pre = on.get('tools/pre-execute'), before = pre ? await pre(exec, async () => ({ kind: 'allow' })) : { kind: 'allow' }
    const result = { content: [{ type: 'text', text: before.kind === 'deny' ? before.reason : answer }] }
    const after = on.get('tools/post-execute') ? await on.get('tools/post-execute')(exec, result, async () => ({ kind: 'accept' })) : { kind: 'accept' }
    assert.equal(after.kind, 'accept')
    return before.kind
  }
  const says = (kind) => on.get('agent/pre-step')({ agent, messages: [{ source: { kind } }] }, async () => ({}))
  const turn = (type) => on.get('session/event')({ id: 's' }, { type })
  return { agent, call, says, turn, on }
}
const times = async (n, f) => { const got = []; for (let i = 0; i < n; i += 1) got.push(await f(i)); return got }

test('the same call with the same answer runs eight times, and is refused after that', async () => {
  const { agent, call } = harness()
  assert.deepEqual(await times(8, () => call({ command: 'ls', cwd: '/x' }, 'a')), Array(8).fill('allow'))
  assert.equal(await call({ cwd: '/x', command: 'ls' }, 'a'), 'deny', 'whatever the order of its keys')
  assert.equal(agent.cancelled.length, 0, 'one refusal ends nothing')
})

test('one that insists ends its turn, with the reason on it, and what waits in line stays', async () => {
  const { agent, call } = harness()
  await times(12, () => call({ command: 'ls' }, 'a'))
  const [[cause, opts]] = agent.cancelled
  assert.equal(agent.cancelled.length, 1)
  assert.equal(cause.kind, 'hook')
  assert.match(cause.reason, /12 פעמים/)
  assert.equal(opts.keepInbox, true)
})

test('waiting is not a loop: an answer that changes starts the count again', async () => {
  const { call } = harness()
  assert.ok((await times(40, (i) => call({ command: 'tail log' }, `line ${i}`))).every((k) => k === 'allow'))
})

test('another call, or a person\'s word, starts it again; a plugin\'s reminder does not', async () => {
  const { call, says } = harness()
  await times(8, () => call({ command: 'ls' }, 'a'))
  await call({ command: 'pwd' }, '/')
  assert.deepEqual(await times(8, () => call({ command: 'ls' }, 'a')), Array(8).fill('allow'))
  await says('plugin')
  assert.equal(await call({ command: 'ls' }, 'a'), 'deny')
  await says('user')
  assert.equal(await call({ command: 'ls' }, 'a'), 'allow')
})

test('waiting for a helper or a job is never counted, however long it says «not yet»', async () => {
  const { agent, call } = harness()
  for (const tool of ['wait_agent', 'job_output']) assert.ok((await times(30, () => call({ wait: true }, '{"timedOut":true}', tool))).every((k) => k === 'allow'))
  assert.equal(agent.cancelled.length, 0)
})

test('a scheduled wake that looks at the same thing every time is a turn of its own', async () => {
  const { agent, call, turn } = harness()
  for (let i = 0; i < 30; i += 1) { turn('turn/start'); assert.equal(await call({ command: 'status' }, 'fine'), 'allow'); turn('turn/end') }
  assert.equal(agent.cancelled.length, 0)
})

test('the same call many times in one step is one insistence', async () => {
  const { agent, call } = harness()
  await times(8, () => call({ command: 'ls' }, 'a'))
  await call({ command: 'ls' }, 'a')
  await times(5, () => call({ command: 'ls' }, 'a', 'bash', true))
  assert.equal(agent.cancelled.length, 0)
  await times(3, () => call({ command: 'ls' }, 'a'))
  assert.equal(agent.cancelled.length, 1)
})

test('a call with no agent behind it is nobody\'s loop, and 0 leaves the fence off', async () => {
  const { on } = harness()
  const exec = { name: 'bash', arguments: {} }
  for (let i = 0; i < 20; i += 1) {
    assert.equal((await on.get('tools/pre-execute')(exec, async () => ({ kind: 'allow' }))).kind, 'allow')
    await on.get('tools/post-execute')(exec, {}, async () => ({ kind: 'accept' }))
  }
  assert.equal(harness({ same: 0 }).on.size, 0)
})

test('arguments are compared by what they say', () => {
  assert.equal(canonical({ b: [1, { d: 1, c: null }], a: 'x' }), canonical({ a: 'x', b: [1, { c: null, d: 1 }] }))
  assert.notEqual(canonical({ a: '1' }), canonical({ a: 1 }))
})
