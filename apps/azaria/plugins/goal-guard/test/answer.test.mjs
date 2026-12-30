import { strict as assert } from 'node:assert'
import { test } from 'node:test'

import { askForAnswer } from '../lib/answer.js'

/** One turn as the harness runs it: the events, and the question it asks before it ends. */
function harness() {
  const on = new Map(), said = []
  askForAnswer({ on: (event, fn) => on.set(event, fn) }, { warn: (m) => said.push(m) })
  const agent = { session: { id: 's' }, got: [], inject(message) { this.got.push(message) } }
  const event = (type, data) => on.get('session/event')(agent.session, { type, data })
  const from = (kind) => event('user/message', { source: { kind }, content: [] })
  const says = (...content) => event('assistant/message', { message: { content } })
  const stopping = (signal = {}) => { const before = agent.got.length; on.get('agent/turn-stopping')({ agent, turn: 1, signal }); return agent.got.length - before }
  return { agent, event, from, says, stopping, said }
}
const text = (t) => ({ type: 'text', text: t }), thinking = { type: 'reasoning', text: 'hm' }, call = { type: 'tool-call', id: '1', name: 'bash' }

test('spaces, thinking alone, or nothing: asked once, and no more', () => {
  for (const content of [[text(' \n\t ')], [thinking], [], [thinking, text('')]]) {
    const h = harness()
    h.event('turn/start'); h.from('user'); h.says(...content)
    assert.equal(h.stopping(), 1)
    h.says(...content)
    assert.equal(h.stopping(), 0, 'the second time the turn ends, and the screen says so')
    const [message] = h.agent.got
    assert.equal(message.role, 'user')
    assert.notEqual(message.source.kind, 'user', 'never taken for a person’s')
    assert.ok(message.id && Object.isFrozen(message))
  }
})

test('an answer is an answer, and so is one after the work', () => {
  const h = harness()
  h.event('turn/start'); h.from('user'); h.says(text('בודק'), call); h.says(text('הכול תקין'))
  assert.equal(h.stopping(), 0)
})

test('words before the work are not its answer', () => {
  const h = harness()
  h.event('turn/start'); h.from('user'); h.says(text('בודק'), call); h.says(text(' '))
  assert.equal(h.stopping(), 1)
})

test('a tool that ends the turn, a turn no person is in, and one that was stopped are left alone', () => {
  const h = harness()
  h.event('turn/start'); h.from('user'); h.says(call)
  assert.equal(h.stopping(), 0)
  h.event('turn/end'); h.event('turn/start'); h.from('goal'); h.says(text(''))
  assert.equal(h.stopping(), 0)
  h.event('turn/end'); h.event('turn/start'); h.from('user'); h.says(text(''))
  assert.equal(h.stopping({ aborted: true }), 0)
  h.event('turn/end')
  assert.equal(h.stopping(), 0)
})

test('a new turn may be asked again, and a harness that refuses the question breaks nothing', () => {
  const h = harness()
  for (const _ of [1, 2]) { h.event('turn/start'); h.from('user'); h.says(text('')); assert.equal(h.stopping(), 1); h.event('turn/end') }
  h.agent.inject = () => { throw new Error('gone') }
  h.event('turn/start'); h.from('user'); h.says(text(''))
  assert.equal(h.stopping(), 0)
  assert.match(h.said.at(-1), /gone/)
})
