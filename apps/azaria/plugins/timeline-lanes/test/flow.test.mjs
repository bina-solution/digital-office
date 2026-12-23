// flow.test.mjs — every turn of the office agent is one bar on dgo:flow:bina-ds, through flowpub's command line (DGO-1885).
//   node --test apps/bina-ds/plugins/timeline-lanes/test/flow.test.mjs
// What is asked, on rows the plugin's own projection makes: a turn that opens is a `start` whose span is the turn's
// own id; its end is an `end` with that span and the turn's own start as t0, failed only for an error; an update of a running turn is
// not a second start; a close while the start is on its way ends once it answers; a close with no open turn (a
// session adopted late) is an `end` alone; a session disposed closes its turn; steps, tools and messages are not
// told, and no prompt travels; no flowpub mounted is nothing.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createTrack, project, sessionInfo, closeAll } from '../lib/mapping.js'
import { createFlow, APP } from '../lib/flow.js'   // the app's own id (DGO_APP_ID, else bina-ds): the stream it tells

function harness ({ mounted = true, defer = false } = {}) {
  const calls = []
  const waiting = []
  const run = (cmd, args, opts, cb) => {
    calls.push(args.slice(1))
    const answer = () => cb(null, '', '')
    if (defer && args[1] === 'start') waiting.push(answer); else answer()
  }
  return { flow: createFlow({ flowpub: '/opt/dgo/flowpub.py', run, exists: () => mounted }), calls, release: () => waiting.splice(0).forEach((f) => f()) }
}
const track = () => createTrack(sessionInfo({ id: 'sess1234-abcd', header: {} }))
const ev = (type, data, time) => ({ type, data, time, seq: time })

test('a turn opens a bar and closes it', () => {
  const { flow, calls } = harness()
  const t = track()
  flow.observe(project(t, ev('turn/start', { turn: 1 }, 1000)))
  flow.observe(project(t, ev('user/message', { content: 'הסוד של הבעלים' }, 1001)))
  flow.observe(project(t, ev('step/start', { turn: 1, step: 1 }, 1002)))
  flow.observe(project(t, ev('turn/end', { turn: 1, reason: { kind: 'completed' } }, 4000)))
  assert.equal(calls.length, 2, calls)
  assert.deepEqual(calls[0].slice(0, 6), ['start', APP, 'turn', 'סבב 1 · סשן sess1234', '--span', 'sess1234-abcd-turn-1'])
  assert.deepEqual(JSON.parse(calls[0][7]), { session: 'sess1234', turn: 1 })
  assert.deepEqual(calls[1].slice(0, 5), ['end', APP, 'turn', 'sess1234-abcd-turn-1', '1000'])
  assert.ok(!JSON.stringify(calls).includes('הסוד'))
})

test('an error is failed, anything else ok', () => {
  const { flow, calls } = harness()
  const t = track()
  flow.observe(project(t, ev('turn/start', { turn: 2 }, 2000)))
  const rows = project(t, ev('turn/end', { turn: 2, reason: { kind: 'error' } }, 2500))
  flow.observe(rows)
  const end = calls.find((c) => c[0] === 'end')
  assert.equal(end[5], rows[0].status === 'error' ? 'failed' : 'ok')
})

test('a close while the start is on its way ends once it answers', () => {
  const { flow, calls, release } = harness({ defer: true })
  const t = track()
  flow.observe(project(t, ev('turn/start', { turn: 3 }, 3000)))
  flow.observe(project(t, ev('turn/end', { turn: 3, reason: { kind: 'completed' } }, 3500)))
  assert.equal(calls.length, 1)
  release()
  assert.deepEqual(calls[1].slice(0, 5), ['end', APP, 'turn', 'sess1234-abcd-turn-3', '3000'])
})

test('a close with no open turn is an end alone, and a disposed session closes its turn', () => {
  const { flow, calls } = harness()
  const late = track()
  flow.observe(project(late, ev('turn/end', { turn: 9, reason: { kind: 'completed' } }, 9000)))
  assert.equal(calls[0][0], 'end')
  const t = track()
  flow.observe(project(t, ev('turn/start', { turn: 4 }, 4000)))
  flow.observe(closeAll(t, 4800, 'canceled'))
  assert.deepEqual(calls.at(-1).slice(0, 6), ['end', APP, 'turn', 'sess1234-abcd-turn-4', '4000', 'ok'])
})

test('no flowpub mounted is nothing', () => {
  const { flow, calls } = harness({ mounted: false })
  flow.observe(project(track(), ev('turn/start', { turn: 1 }, 1)))
  assert.equal(calls.length, 0)
})
