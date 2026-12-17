// talk-between — after a few commands, or seconds, with no word to the owner, the next step is reminded to say
// something; on the routes in `providers` that step runs bare (DGO-2758, msgs 2696/2697). The harness is replaced by
// its seams: the agent's status and stream, its inbox and its model selection.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { apply, AFTER, BARE, HARD_AFTER } from '../lib/index.js'

function harness(config = {}, selection = { provider: 'deepseek-official', model: 'deepseek-flash', reasoningEffort: 'high' }) {
  const listeners = {}
  const injected = [], picks = []
  const clock = { t: 0 }
  const agent = {
    session: { id: 's1' },
    inject(m) { injected.push(m) },
    model: { sel: selection, current() { return this.sel }, select(s) { this.sel = { ...s }; picks.push(s.reasoningEffort) } },
  }
  const ctx = {
    effect: (fn) => { const it = fn(); if (it && typeof it.next === 'function') it.next() },
    on: (name, fn) => { listeners[name] = fn },
  }
  apply(ctx, { now: () => clock.t, ...config })
  const frame = (type, chunk) => listeners['agent/assistant-stream']({ agent, frame: chunk ? { type, chunk } : { type } })
  /** one finished step of `secs` seconds: `words` written first, then `calls` tool calls */
  const step = (calls, words = '', { finish = true, secs = 1 } = {}) => {
    frame('start')
    if (words) frame('chunk', { type: 'text-delta', index: 0, text: words })
    for (let i = 0; i < calls; i++) {
      frame('chunk', { type: 'block-start', index: i + 1, blockType: 'tool-call' })
      frame('chunk', { type: 'tool-call-delta', index: i + 1, id: `c${i}`, argumentsDelta: '{}' })
    }
    clock.t += secs * 1000
    if (finish) frame('chunk', { type: 'finish', reason: { kind: calls ? 'tool-calls' : 'stop' } })
    frame('end')
  }
  const status = (s) => listeners['agent/status']({ agent, status: s })
  /** the gate a tool call passes: allow, or the deny that tells the model to speak first */
  const decide = async (a = agent) => {
    let nextCalled = false
    const d = await listeners['tools/pre-execute']({ agent: a }, async () => { nextCalled = true; return { kind: 'allow' } })
    return { ...d, nextCalled }
  }
  status('running')
  return { step, status, injected, agent, picks, clock, decide }
}

test(`the command after ${AFTER} with no word brings one reminder; the reminded step keeps its thinking`, () => {
  const { step, injected, agent, picks } = harness()
  step(2); step(1)
  assert.equal(injected.length, 0)
  step(1)
  assert.equal(injected.length, 1)
  const m = injected[0]
  assert.equal(m.role, 'user')
  assert.equal(m.source.kind, 'talk-between')                     // not a person's message: the app never shows it
  assert.match(m.content[0].text, /^<system-reminder>הבעלים לא שמע ממך כבר 4 פקודות/)
  assert.ok(Object.isFrozen(m) && Object.isFrozen(m.content[0]) && typeof m.id === 'string')
  assert.equal(agent.model.current().reasoningEffort, 'high')      // a bare step only carries on with its pattern
  assert.deepEqual(picks, [])
})

test('on a route named in `providers` the reminded step runs bare, and the steps after it think again', () => {
  const { step, agent, picks } = harness({ providers: ['deepseek-official'] })
  step(4)
  assert.equal(agent.model.current().reasoningEffort, BARE)        // what the reminded step's preparation reads
  step(1, 'מצאתי את מבנה התיקייה; עכשיו קורא את הקוד.')
  assert.equal(agent.model.current().reasoningEffort, 'high')
  assert.deepEqual(picks, [BARE, 'high'])
})

test('words between the commands keep it quiet', () => {
  const { step, injected, picks } = harness()
  for (let i = 0; i < 10; i++) step(3, 'מצאתי את הקובץ, בודק את ההגדרות שלו.')
  assert.equal(injected.length, 0)
  assert.deepEqual(picks, [])
})

test('the calls after the words are the ones counted', () => {
  const { step, injected } = harness()
  step(3)
  step(3, 'בודק עכשיו את הלוגים.')                                 // words, then three calls: the run is 3, not 6
  assert.equal(injected.length, 0)
  step(1)
  assert.equal(injected.length, 1)
})

test('a long silence brings a reminder whatever the count', () => {
  const { step, injected } = harness()
  step(1, 'מריץ את הסריקה, זה ייקח רגע.')
  step(1, '', { secs: 45 })                                         // one more command, but 45 s with no word
  assert.equal(injected.length, 1)
  assert.match(injected[0].content[0].text, /כבר 2 פקודות ו-45 שניות/)   // the call after the words counts, and the clock runs from them
})

test('the next reminder only after as many more calls, and none when the model is already bare', () => {
  const { step, injected, picks } = harness({ providers: ['deepseek-official'] }, { provider: 'deepseek-official', model: 'deepseek-flash', reasoningEffort: BARE })
  step(4)
  assert.equal(injected.length, 1)
  step(3)
  assert.equal(injected.length, 1)
  step(1)
  assert.equal(injected.length, 2)
  assert.deepEqual(picks, [])                                       // a session already on `off` is left alone
})

test('another provider is reminded but not made bare', () => {
  const { step, injected, picks } = harness({ providers: ['deepseek-official'] }, { provider: 'glm', model: 'glm-4.6', reasoningEffort: 'high' })
  step(4)
  assert.equal(injected.length, 1)
  assert.deepEqual(picks, [])
})

test('a failed attempt is not counted twice', () => {
  const { step, injected } = harness()
  step(3, '', { finish: false })                                    // no finish: retried
  step(3)
  assert.equal(injected.length, 0)
})

test('a turn that stops before the bare step gets its effort back', () => {
  const { step, status, agent } = harness({ providers: ['deepseek-official'] })
  step(4)
  assert.equal(agent.model.current().reasoningEffort, BARE)
  status('idle')
  assert.equal(agent.model.current().reasoningEffort, 'high')
})

test('an inbox or a selection that refuses leaves the turn as it was', () => {
  const { step, agent } = harness({ providers: ['deepseek-official'] })
  agent.inject = () => { throw new Error('agent is idle') }
  agent.model.select = () => { throw new Error('session append cannot reenter') }
  assert.doesNotThrow(() => { step(5) })
  assert.equal(agent.model.current().reasoningEffort, 'high')
})

test(`up to ${HARD_AFTER} silent calls pass the gate; the next one is refused until the model speaks`, async () => {
  const { step, decide } = harness()
  step(3)
  assert.equal((await decide()).kind, 'allow')
  step(3)
  assert.equal((await decide()).kind, 'allow')                      // exactly six silent calls still pass
  step(1)
  const denied = await decide()
  assert.equal(denied.kind, 'deny')
  assert.equal(denied.nextCalled, false)
  assert.match(denied.reason, /כבר 7 פקודות/)
  assert.equal((await decide()).kind, 'deny')                      // still admitted to neither the first nor a retry
})

test('a word opens the gate again, and the calls of the step that spoke count from zero', async () => {
  const { step, decide } = harness()
  step(3); step(3); step(1)
  assert.equal((await decide()).kind, 'deny')
  step(3, 'מצאתי את הסיבה; עכשיו מריץ את התיקון.')                  // words, then three calls
  assert.equal((await decide()).kind, 'allow')
  step(3)
  assert.equal((await decide()).kind, 'allow')
})

test('a tool call with no agent, or of an agent the plugin never saw, passes untouched', async () => {
  const { step, decide } = harness()
  step(7)
  assert.equal((await decide(null)).kind, 'allow')
  assert.equal((await decide({ session: { id: 'other' } })).kind, 'allow')
})
