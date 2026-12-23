// first-words — a DeepSeek turn's first step runs without reasoning, the later steps on the session's own effort
// (DGO-2758). The harness is replaced by its seams: the agent's status and stream, and its model selection.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { apply, BARE } from '../lib/index.js'

function harness(selection) {
  const listeners = {}
  const picks = []
  const agent = {
    session: { id: 's1' },
    model: {
      sel: selection,
      current() { return this.sel },
      select(s) { this.sel = { ...s }; picks.push(s.reasoningEffort ?? 'adapter default') },
    },
  }
  const ctx = {
    effect: (fn) => { const it = fn(); if (it && typeof it.next === 'function') it.next() },
    on: (name, fn) => { listeners[name] = fn },
  }
  apply(ctx, {})
  const status = (s) => listeners['agent/status']({ agent, status: s })
  const frame = (type) => listeners['agent/assistant-stream']({ agent, frame: { type } })
  return { status, frame, agent, picks }
}

test('the first step runs bare, the steps after it on the session\'s own effort', () => {
  const { status, frame, agent, picks } = harness({ provider: 'deepseek-official', model: 'deepseek-flash', reasoningEffort: 'high' })
  status('running')
  assert.equal(agent.model.current().reasoningEffort, BARE)        // what step 1's preparation reads
  frame('start')                                                    // step 1's request is on its way
  assert.equal(agent.model.current().reasoningEffort, 'high')       // step 2 reads this
  frame('chunk'); frame('end'); frame('start'); frame('end')        // step 2: nothing more to do
  status('idle')
  assert.deepEqual(picks, [BARE, 'high'])                           // two selections per turn, never more
})

test('a turn that stops before its first request gets its effort back', () => {
  const { status, agent } = harness({ provider: 'deepseek-official', model: 'deepseek-flash' })   // the adapter default
  status('running')
  assert.equal(agent.model.current().reasoningEffort, BARE)
  status('idle')
  assert.equal(agent.model.current().reasoningEffort, undefined)
})

test('another provider, and a session already bare, are left alone', () => {
  for (const sel of [{ provider: 'dgo-ollama-exampleu', model: 'qwen3.5:4b' },
    { provider: 'deepseek-official', model: 'deepseek-flash', reasoningEffort: BARE }]) {
    const { status, frame, picks } = harness(sel)
    status('running'); frame('start'); status('idle')
    assert.deepEqual(picks, [])
  }
})

test('a selection the harness refuses leaves the turn as it was', () => {
  const { status, frame, agent } = harness({ provider: 'deepseek-official', model: 'deepseek-flash', reasoningEffort: 'high' })
  agent.model.select = () => { throw new Error('session append cannot reenter') }
  status('running'); frame('start'); status('idle')
  assert.equal(agent.model.current().reasoningEffort, 'high')
})
