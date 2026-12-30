/**
 * window tests — a window's price is the meter's own fold over the events in it (DGO-3507, msg 5002).
 *
 * The events are the shapes pricing.test.mjs builds (an assistant settlement with its usage and route); the fold and
 * the view are lib/cost.js itself, so the window and the composer pill cannot price a step differently.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'

import * as meter from '../lib/cost.js'

process.env.COST_WINDOW_NO_MAIN = '1'
const { spendIn, spendBy, dayIn, titleOf, args } = await import('../tools/window.mjs')

const OFF_PEAK = Date.UTC(2026, 9, 12, 12, 0, 0)
const HOUR = 3600 * 1000
const SETTINGS = { currency: '₪', rate: 3.7, peakPricing: true }
const message = (turn, step, time, input, output) => ({
  type: 'assistant/message',
  time,
  data: { turn, step, usage: { inputTokens: input, outputTokens: output, cacheReadTokens: 0, cacheWriteTokens: 0 },
    message: { source: { provider: 'deepseek', model: 'deepseek-flash' } } },
})
const before = message(1, 1, OFF_PEAK, 1_000_000, 0)
const inside = message(2, 1, OFF_PEAK + 2 * HOUR, 1_000_000, 0)
const after = message(3, 1, OFF_PEAK + 5 * HOUR, 1_000_000, 0)
const usdOf = (events) => meter.view(events.reduce(meter.fold, meter.initial()), SETTINGS).usd

test('a window prices only the steps whose time is in it, by the same fold the meter uses', () => {
  const all = [before, inside, after]
  const v = spendIn(all, OFF_PEAK + HOUR, OFF_PEAK + 4 * HOUR, meter, SETTINGS)
  assert.ok(Math.abs(v.usd - usdOf([inside])) < 1e-9)
  assert.ok(v.usd > 0)
})

test('a step whose attempt is before the window and its settlement inside is not counted twice', () => {
  const attempt = { type: 'assistant/attempt', time: OFF_PEAK, data: { turn: 9, step: 1, stream: [
    { type: 'chunk', chunk: { type: 'usage', usage: inside.data.usage } }] } }
  const settled = { ...message(9, 1, OFF_PEAK + 2 * HOUR, 1_000_000, 0) }
  const v = spendIn([attempt, settled], OFF_PEAK + HOUR, Infinity, meter, SETTINGS)
  assert.ok(Math.abs(v.usd) < 1e-9, `the settlement replaces its own attempt's sample: ${v.usd}`)
})

test('the windows of a conversation add up to its whole life', () => {
  const all = [before, inside, after]
  const t = OFF_PEAK + HOUR
  const parts = spendIn(all, 0, t, meter, SETTINGS).usd + spendIn(all, t, Infinity, meter, SETTINGS).usd
  assert.ok(Math.abs(parts - usdOf(all)) < 1e-9)
})

test('the days and the models of a window add up to it, and a day is the one where the DGO is', () => {
  const NIGHT = Date.UTC(2026, 9, 12, 21, 30, 0)               // 00:30 on the 13th in Israel, still the 12th in UTC
  const glm = { ...message(4, 1, NIGHT, 0, 1_000_000) }
  glm.data = { ...glm.data, message: { source: { provider: 'nobody', model: 'a-model-with-no-price' } } }
  const attempt = { type: 'assistant/attempt', time: OFF_PEAK, data: { turn: 2, step: 1, stream: [
    { type: 'chunk', chunk: { type: 'usage', usage: inside.data.usage } }] } }
  const all = [before, attempt, inside, after, glm]
  for (const [since, until] of [[0, Infinity], [OFF_PEAK + HOUR, NIGHT], [OFF_PEAK + HOUR, Infinity], [NIGHT + 1, Infinity]]) {
    const v = spendBy(all, since, until, meter, SETTINGS, undefined, dayIn('Asia/Jerusalem'))
    const sum = (o) => Object.values(o).reduce((s, x) => s + x, 0)
    assert.ok(Math.abs(v.usd - spendIn(all, since, until, meter, SETTINGS).usd) < 1e-9, 'the same money as spendIn')
    assert.ok(Math.abs(sum(v.days) - v.usd) < 1e-9 && Math.abs(sum(v.models) - v.usd) < 1e-9, JSON.stringify(v))
  }
  const v = spendBy(all, 0, Infinity, meter, SETTINGS, undefined, dayIn('Asia/Jerusalem'))
  assert.deepEqual(Object.keys(v.days), ['2026-10-12', '2026-10-13'])
  assert.deepEqual(v.unpriced, ['a-model-with-no-price'])
  assert.equal(Object.keys(v.models).length, 2)
})

test('the window is half-open, and an event without a time is no spend', () => {
  assert.equal(spendIn([inside], inside.time, inside.time + 1, meter, SETTINGS).usd, usdOf([inside]))
  assert.equal(spendIn([inside], 0, inside.time, meter, SETTINGS).usd, 0)
  assert.equal(spendIn([{ ...inside, time: undefined }], 0, Infinity, meter, SETTINGS).usd, 0)
})

test('the title is the last one given, and the arguments are read as the hook passes them', () => {
  assert.equal(titleOf([{ type: 'session/title', data: { title: 'a' } }, { type: 'session/renamed', data: { title: 'b' } }]), 'b')
  const a = args(['--since', '2026-12-15T13:47:00Z', '--until', '2026-12-15T18:09:00Z', '--top', '5', '--json'])
  assert.equal(a.since, Date.UTC(2026, 11, 15, 13, 47))
  assert.equal(a.until, Date.UTC(2026, 11, 15, 18, 9))
  assert.equal(a.top, 5)
  assert.equal(a.json, true)
  assert.equal(args([]).until, Infinity)
})
