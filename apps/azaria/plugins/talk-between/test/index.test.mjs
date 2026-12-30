// talk-between — after a few commands, or seconds, with no word to the owner, the next step is reminded to say
// something; on the routes in `providers` that step runs bare (DGO-2758, msgs 2696/2697). The harness is replaced by
// its seams: the agent's status and stream, its inbox and its model selection.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { apply, AFTER, BARE, DOOR, HARD_AFTER, ON_KIND, ONLY_KIND } from '../lib/index.js'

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
  /** a step opens on what waits for it (the harness's `agent/pre-step`), on the model that is chosen now */
  const preStep = (messages) => listeners['agent/pre-step']({ agent, modelSelection: agent.model.current() }, async () => ({ kind: 'enter', messages }))
  status('running')
  /** the committed message of a step, as the session's event stream carries it (every provider) */
  const message = (content) => listeners['session/event']({ id: 's1' }, { type: 'assistant/message', data: { message: { content } } })
  return { step, status, injected, agent, picks, clock, decide, message, frame, preStep }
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

test(`past ${HARD_AFTER} silent calls the next tool call is reminded to speak and still runs (never a denial)`, async () => {
  const { step, decide, injected } = harness()
  step(3)
  assert.equal((await decide()).kind, 'allow')
  assert.equal(injected.length, 0)
  step(3)
  assert.equal((await decide()).kind, 'allow')                      // exactly six silent calls: no gate reminder
  assert.equal(injected.length, 1)                                  // the count passed `after` at step 2 — one reminder
  step(1)                                                           // seven silent: the gate reminds, the call runs
  assert.equal((await decide()).kind, 'allow')
  assert.equal((await decide()).nextCalled, true)
  assert.equal(injected.length, 2)
  assert.match(injected[1].content[0].text, /כבר 7 פקודות/)
  assert.match(injected[1].content[0].text, /אל תעצור/)
})

test('the gate reminder comes once per silent call past the ceiling, and words reset the count', async () => {
  const { step, decide, injected } = harness()
  step(3); step(3); step(1)                                         // 7 silent
  const before = injected.length
  await decide()                                                    // 7: reminded, allowed
  await decide()
  assert.equal(injected.length, before + 1)                         // 7 still: no second reminder in the same step
  step(1)                                                           // 8
  assert.equal((await decide()).kind, 'allow')
  assert.equal(injected.length, before + 2)                         // one more silent call: one more reminder
  step(1, 'מצאתי את הסיבה; עכשיו מריץ את התיקון.')                  // words, then one call
  step(2)                                                           // 3 silent since the words
  assert.equal((await decide()).kind, 'allow')
  assert.equal(injected.length, before + 2)                         // no gate reminder below the ceiling
})

test('a tool call with no agent, or of an agent the plugin never saw, passes untouched', async () => {
  const { step, decide } = harness()
  step(7)
  assert.equal((await decide(null)).kind, 'allow')
  assert.equal((await decide({ session: { id: 'other' } })).kind, 'allow')
})

test('words seen only in the committed message reset the count (the Anthropic route, DGO-3927)', () => {
  const { step, injected, message } = harness()
  for (let i = 0; i < 6; i++) {
    step(1)                                               // the stream carries no text-delta on this route
    message([{ type: 'text', text: 'מצאתי X, עכשיו Y.' }, { type: 'tool-call', id: 'c' }])
  }
  assert.equal(injected.length, 0)
})

test('the message may come before the stream ends: the step still counts as spoken', () => {
  const h = harness()
  for (let i = 0; i < 6; i++) {
    h.message([{ type: 'text', text: 'ממשיך.' }, { type: 'tool-call', id: 'c' }])
    h.step(1)
  }
  assert.equal(h.injected.length, 0)
})

test('a message with no words leaves the count alone', () => {
  const { step, injected, message } = harness()
  for (let i = 0; i < 4; i++) { step(1); message([{ type: 'tool-call', id: 'c' }]) }
  assert.equal(injected.length, 1)
})

test('a map of providers runs the reminded step at that route\'s own least effort (Anthropic: low)', () => {
  const { step, agent, picks } = harness({ providers: { 'deepseek-official': 'off', anthropic: 'low' } },
    { provider: 'anthropic', model: 'claude-opus-5-5', reasoningEffort: 'max' })
  step(4)
  assert.equal(agent.model.current().reasoningEffort, 'low')
  step(0, 'מדבר.')
  assert.equal(agent.model.current().reasoningEffort, 'max')
  assert.deepEqual(picks, ['low', 'max'])
})

// ── a step that can only speak (DGO-4540): the order, the door that asks, and the turn that goes on ──
/** Steps on the harness's real order of events: the step opens on what waits in the inbox, start, the door is asked, chunks,
 * the message is written to the log, end. `go` → whether that step's request left with no tool. */
function turnOf(config = {}, selection) {
  const h = harness({ wordsOnly: ['deepseek-official'], ...config }, selection)
  let read = 0
  const said = []                                                    // the plugin's notes, by the step that got them
  const open = async ({ person = false } = {}) => {
    const messages = h.injected.slice(read); read = h.injected.length
    if (person) messages.push({ role: 'user', source: { kind: 'user' } })
    const d = await h.preStep(messages)
    said.push(...d.messages.map((m) => m.source.kind).filter((k) => k !== 'user'))
    h.frame('start')
  }
  const door = (more = {}) => globalThis[DOOR]({ sessionId: 's1', messages: [], ...more })
  const write = (calls, words = '') => {
    if (words) h.frame('chunk', { type: 'text-delta', index: 0, text: words })
    for (let i = 0; i < calls; i++) h.frame('chunk', { type: 'block-start', index: i + 1, blockType: 'tool-call' })
    h.clock.t += 1000
    h.frame('chunk', { type: 'finish', reason: { kind: calls ? 'tool-calls' : 'stop' } })
    h.message([...(words ? [{ type: 'text', text: words }] : []), ...Array.from({ length: calls }, (_, i) => ({ type: 'tool-call', id: `c${i}` }))])
    h.frame('end')
  }
  const go = async (calls, words = '', how = {}) => { await open(how); const only = door(how.options); write(calls, words); return only }
  /** what waits for a next step: with none, a step that called nothing is the end of the turn */
  const waits = () => h.injected.slice(read).map((m) => m.source.kind)
  return { ...h, open, door, write, go, said, waits }
}

test('a reminder that is passed over is followed, at six commands, by a step that can only speak; then the turn goes on', async () => {
  const { go, said, waits, decide, injected } = turnOf()
  for (let i = 0; i < 6; i++) assert.equal(await go(1), false)
  assert.deepEqual(said, ['talk-between'])                          // the first one is still only a reminder
  await decide()
  assert.deepEqual(waits(), [])                                     // the order does not wait where a stop would leave it
  assert.equal(await go(0, 'מצאתי את הקובץ, עכשיו בודק אותו.'), true)   // its request has no tools
  assert.deepEqual(said, ['talk-between', ONLY_KIND])
  assert.deepEqual(waits(), [ON_KIND])                              // …and a note is waiting, so the turn does not end
  assert.equal(await go(1), false)                                  // the tools are back
  assert.equal(injected.length, 2)
})

test('many commands in one step are followed by words at once, and the running commands bring no note of their own', async () => {
  const { go, said, decide } = turnOf()
  await go(26)
  await decide(); await decide()
  assert.equal(await go(0, 'עברתי על הכול.'), true)
  assert.deepEqual(said, [ONLY_KIND])
})

test('time alone: a reminder first, and when it is passed over the next step that is due can only speak', async () => {
  const { go, said, clock } = turnOf()
  clock.t += 41000; await go(1)
  clock.t += 41000; assert.equal(await go(1), false)
  assert.equal(await go(0, 'עוד רגע.'), true)
  assert.deepEqual(said, ['talk-between', ONLY_KIND])
})

test('a person who wrote meanwhile is answered with every tool, is told nothing of an order, and that answer ends the turn', async () => {
  const { go, said, waits } = turnOf()
  await go(6)
  assert.equal(await go(0, 'כן, זה מוכן.', { person: true }), false)
  assert.deepEqual([said, waits()], [[], []])
})

test('a stop leaves no order for the next message', async () => {
  const { go, said, status, waits } = turnOf()
  await go(6)
  status('idle'); status('running')
  assert.equal(await go(0, 'הנה.', { person: true }), false)
  assert.equal(await go(1), false)
  assert.deepEqual([said, waits()], [[], []])
})

test('another model was chosen while the commands ran: it keeps its tools, gets no order, and stays chosen', async () => {
  const { go, said, waits, agent } = turnOf({ providers: ['deepseek-official'] })
  await go(6)
  agent.model.select({ provider: 'zai', model: 'glm-5.3', reasoningEffort: 'high' })
  assert.equal(await go(0, 'הנה.'), false)
  assert.deepEqual([said, waits()], [[], []])
  assert.equal(agent.model.current().provider, 'zai')
})

test('only the step that can only speak runs with no reasoning: a reminded step still chooses its commands (DGO-4819)', async () => {
  const { open, door, write, agent } = turnOf({ providers: ['deepseek-official'] })
  const seen = []
  const step = async (calls, words) => { const effort = agent.model.current().reasoningEffort; await open(); seen.push([effort, door()]); write(calls, words) }
  for (let i = 0; i < 6; i++) await step(1)                          // the fourth or the fifth of them reads the reminder
  await step(0, 'מצאתי את הקובץ, עכשיו בודק אותו.')
  await step(1)
  assert.deepEqual(seen, [...Array(6).fill(['high', false]), [BARE, true], ['high', false]])
})

test('a step that wrote nothing even so goes on, and is not ordered again at once', async () => {
  const { go, said, waits } = turnOf()
  await go(6)
  assert.equal(await go(0), true)
  assert.deepEqual(waits(), [ON_KIND])
  assert.equal(await go(1), false)
  assert.equal(await go(1), false)
  assert.deepEqual(said, [ONLY_KIND, ON_KIND])
})

test('a request that failed is sent again with no tool, and only the words that landed are followed by a note', async () => {
  const { go, open, door, write, frame, waits } = turnOf()
  await go(6)
  await open()
  assert.equal(door(), true)
  frame('chunk', { type: 'finish', reason: { kind: 'error' } }); frame('end')     // how the harness ends one that failed
  assert.deepEqual(waits(), [])
  frame('start')
  assert.equal(door(), true)
  write(0, 'הנה מה שמצאתי.')
  assert.deepEqual(waits(), [ON_KIND])
})

test('an answer whose first request failed is the end: the failed one brought neither a reminder nor an order', async () => {
  for (const calls of [2, 4]) {                                     // before any reminder, and after one was read
    const { go, open, write, frame, waits, said, clock } = turnOf()
    for (let i = 0; i < calls; i++) await go(1)
    await open()
    const told = said.length
    clock.t += 90000                                                // its request fails after a long wait, a call half written
    frame('chunk', { type: 'block-start', index: 1, blockType: 'tool-call' })
    frame('chunk', { type: 'finish', reason: { kind: 'error' } }); frame('end')
    frame('start'); write(0, 'התשובה המלאה.')
    assert.deepEqual(waits(), [])                                   // nothing waits, so the turn ends with the answer
    await open()
    assert.equal(said.length, told)
  }
})

test('a title\'s request, another route and a helper keep their tools', async () => {
  const a = turnOf(); await a.go(6)
  await a.open()
  assert.deepEqual([a.door({ purpose: 'title' }), a.door({ sessionId: 'other' }), a.door()], [false, false, true])
  const b = turnOf({}, { provider: 'zai', model: 'glm-5.3', reasoningEffort: 'high' }); await b.go(6)
  assert.equal(await b.go(1), false)
  assert.deepEqual(b.said, ['talk-between'])
  const c = turnOf(); c.agent.session.header = { origin: 'subagent' }; await c.go(6)
  assert.equal(await c.go(1), false)
  assert.deepEqual(c.said, ['talk-between'])
})
