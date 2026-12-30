/**
 * cost-meter tests — the arithmetic, and the fold, against hand-built durable events.
 *
 * The events here are the shapes the harness actually logs (see `@deepseek-ai/dsh-token-meter`'s
 * own `usageOf`/`deriveTurnTokenUsage`): an `assistant/attempt` carries a stream whose last `usage`
 * chunk is the provider's report; an `assistant/message` carries `data.usage` and the route it was
 * served by. They are fixtures, not a live session — the live proof is the deployment's own
 * projection, read back over the API after the image that carries this plugin is up.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'

import { costOfSample, isPeak, money, priceRow, tokens, usageOf } from '../lib/pricing.js'
import { fold, initial, view } from '../lib/cost.js'

const FLASH = 'deepseek-flash'
const PRO = 'deepseek-v4-pro'
/** 2026-10-12 is a Monday; 12:00 UTC is outside every peak window, 02:00 UTC is inside one. */
const OFF_PEAK = Date.UTC(2026, 9, 12, 12, 0, 0)
const PEAK = Date.UTC(2026, 9, 12, 2, 0, 0)

/** One durable attempt event, with its usage embedded in the stream, exactly as the harness writes it. */
const attempt = (turn, step, usage, time = OFF_PEAK) => ({
  type: 'assistant/attempt',
  time,
  data: { turn, step, stream: [{ type: 'chunk', chunk: { type: 'text-delta', text: 'x' } }, { type: 'chunk', chunk: { type: 'usage', usage } }] },
})

/** One durable Assistant settlement carrying usage and its route. */
const message = (turn, step, usage, model, time = OFF_PEAK) => ({
  type: 'assistant/message',
  time,
  data: { turn, step, usage, message: { source: { provider: 'deepseek', model } } },
})

const usage = (input, output, cacheRead = 0, cacheWrite = 0) => ({
  inputTokens: input,
  outputTokens: output,
  cacheReadTokens: cacheRead,
  cacheWriteTokens: cacheWrite,
})

const foldAll = (events) => events.reduce(fold, initial())
const settings = { currency: '₪', usdRate: 3.7, peakPricing: true }

test('peak hours are DeepSeek’s own windows, in UTC, on weekdays only', () => {
  assert.equal(isPeak(PEAK), true, '02:00 UTC on a Monday is peak')
  assert.equal(isPeak(OFF_PEAK), false, '12:00 UTC is off-peak')
  assert.equal(isPeak(Date.UTC(2026, 9, 11, 2, 0, 0)), false, 'Sunday 02:00 UTC is off-peak')
  assert.equal(isPeak(Date.UTC(2026, 9, 12, 5, 0, 0)), false, 'the 04:00-06:00 gap is off-peak')
  assert.equal(isPeak(Date.UTC(2026, 9, 12, 9, 59, 0)), true, '09:59 UTC is still peak')
  assert.equal(isPeak(Date.UTC(2026, 9, 12, 10, 0, 0)), false, '10:00 UTC is not')
})

test('legacy and current model names price at the row they actually run as', () => {
  assert.deepEqual(priceRow('deepseek-flash'), { key: 'flash', known: true })
  assert.deepEqual(priceRow('deepseek-v4-flash-vision-exp'), { key: 'flash', known: true })
  assert.deepEqual(priceRow('deepseek-v4-pro'), { key: 'pro', known: true })
  assert.deepEqual(priceRow('gpt-4o'), { key: 'flash', known: false }, 'an unknown model is priced at the fallback row and REPORTED as unknown')
})

test('one million uncached Flash tokens at peak cost $0.30, and half that off-peak', () => {
  const at = costOfSample(usage(1e6, 0), { modelId: FLASH, timeMs: PEAK, peakPricing: true })
  assert.equal(Number(at.toFixed(6)), 0.3)
  const off = costOfSample(usage(1e6, 0), { modelId: FLASH, timeMs: OFF_PEAK, peakPricing: true })
  assert.equal(Number(off.toFixed(6)), 0.15)
  assert.equal(costOfSample(usage(1e6, 0), { modelId: FLASH, timeMs: OFF_PEAK, peakPricing: false }), 0.3, 'peakPricing off bills everything at the peak rate')
})

test('cache reads are priced 50x below misses, and cache writes are priced as input', () => {
  const hit = costOfSample(usage(0, 0, 1e6), { modelId: FLASH, timeMs: PEAK, peakPricing: true })
  const miss = costOfSample(usage(1e6, 0), { modelId: FLASH, timeMs: PEAK, peakPricing: true })
  assert.equal(Number((miss / hit).toFixed(3)), 50)
  assert.equal(
    costOfSample(usage(0, 0, 0, 1e6), { modelId: FLASH, timeMs: PEAK, peakPricing: true }),
    miss,
    'a cache write has no published price; it is prompt input',
  )
})

test('a usage sample is read from the stream exactly as the harness writes it', () => {
  const event = attempt(1, 1, usage(10, 5))
  assert.deepEqual(usageOf(event), usage(10, 5))
  assert.equal(usageOf({ type: 'assistant/attempt', data: { stream: [{ type: 'chunk', chunk: { type: 'text-delta', text: 'x' } }] } }), undefined)
  assert.equal(usageOf({ type: 'step/start', data: { turn: 1, step: 1 } }), undefined)
})

test('the settlement replaces its own step’s attempt sample — the same tokens the token pill counts', () => {
  const state = foldAll([attempt(1, 1, usage(1000, 100)), message(1, 1, usage(1000, 100), FLASH)])
  assert.equal(state.windows['flash|off'].cacheMiss, 1000, 'not 2000: the settlement supersedes the attempt')
  assert.equal(state.windows['flash|off'].output, 100)
})

test('a retried attempt adds on top instead of replacing', () => {
  const state = foldAll([
    attempt(1, 1, usage(1000, 0)),
    { type: 'llm/retry-started', time: OFF_PEAK, data: { turn: 1, step: 1 } },
    message(1, 1, usage(1200, 50), FLASH),
  ])
  assert.equal(state.windows['flash|off'].cacheMiss, 2200, 'the failed attempt is billed and kept')
})

test('every event of another type returns the same state reference', () => {
  const state = foldAll([message(1, 1, usage(10, 1), FLASH)])
  assert.equal(fold(state, { type: 'tool/result', time: OFF_PEAK, data: {} }), state)
  assert.equal(fold(state, { type: 'step/start', time: OFF_PEAK, data: { turn: 1, step: 2 } }), state)
})

test('a step that crosses the peak boundary keeps its tokens in the window that billed them', () => {
  const state = foldAll([attempt(1, 1, usage(1000, 0), PEAK), message(1, 1, usage(1000, 0), FLASH, OFF_PEAK)])
  assert.equal(state.windows['flash|peak'].cacheMiss, 0, 'the peak sample was undone in its own window')
  assert.equal(state.windows['flash|off'].cacheMiss, 1000)
})

test('the published value is money in the configured currency, and the rate re-prices it', () => {
  const state = foldAll([message(1, 1, usage(1e6, 0), FLASH, PEAK)])
  const shekels = view(state, settings)
  assert.equal(Number(shekels.usd.toFixed(6)), 0.3)
  assert.equal(shekels.amount, 1.11, '0.30 * 3.7')
  assert.equal(shekels.text, '₪1.11')
  assert.equal(shekels.totalTokens, 1e6)
  assert.deepEqual(shekels.models, [FLASH])
  assert.deepEqual(shekels.unpriced, [])

  const dollars = view(state, { currency: 'USD', usdRate: 1, peakPricing: true })
  assert.equal(dollars.text, '0.30 USD')
  assert.equal(dollars.amount, 0.3)
})

test('an unpriced model is priced at the fallback row AND named in the value', () => {
  const state = foldAll([message(1, 1, usage(1000, 100), 'some-new-model')])
  const published = view(state, settings)
  assert.deepEqual(published.unpriced, ['some-new-model'])
  assert.equal(Number(published.usd.toFixed(9)), Number((((1000 * 0.3 + 100 * 1.2) / 1e6) * 0.5).toFixed(9)))
})

test('the peak/off-peak split is published, and turning it off bills at the peak rate', () => {
  const state = foldAll([message(1, 1, usage(1e6, 0), FLASH, PEAK), message(2, 1, usage(1e6, 0), FLASH, OFF_PEAK)])
  const split = view(state, settings)
  assert.equal(split.peak.tokens + split.offPeak.tokens, 2e6)
  assert.equal(Number(split.peak.usd.toFixed(6)), 0.3)
  assert.equal(Number(split.offPeak.usd.toFixed(6)), 0.15)
  assert.equal(Number(split.usd.toFixed(6)), 0.45)
  assert.equal(Number(view(state, { ...settings, peakPricing: false }).usd.toFixed(6)), 0.6)
})

test('money and token formatting keep a small bill readable', () => {
  assert.equal(money(0.00423, { currency: '₪', usdRate: 3.7 }).text, '₪0.02')
  assert.equal(money(1, { currency: '$', usdRate: 0.5 }).text, '$0.50')
  assert.equal(tokens(950), '950')
  assert.equal(tokens(12000), '12K')
  assert.equal(tokens(1900000), '1.9M')
})

test('a GLM session is priced at Z.ai’s own rate, at every hour (DGO-3637)', () => {
  // the night's glm-5.3 session of msg 5742: it showed $0.031 when GLM fell back to Flash at the off-peak half
  const night = usage(93338, 14684, 2845696)
  const usd = (93338 * 1.4 + 14684 * 4.4 + 2845696 * 0.26) / 1e6
  for (const timeMs of [PEAK, OFF_PEAK]) {
    assert.equal(Number(costOfSample(night, { modelId: 'glm-5.3', timeMs, peakPricing: true }).toFixed(6)), Number(usd.toFixed(6)))
  }
  assert.ok(usd > 0.9 && usd < 1, `the session cost about a dollar, not three cents (${usd})`)
  assert.deepEqual(priceRow('glm/glm-5.3'), { key: 'glm', known: true }, 'a route that names its provider')
  assert.deepEqual(priceRow('GLM-5.4'), { key: 'glm', known: true }, 'the provider’s own case')
  assert.deepEqual(priceRow('glm-5.3-flash'), { key: 'glm-flash', known: true })
  assert.equal(Number(costOfSample(usage(1e6, 1e6, 1e6), { modelId: 'glm-5.3-flash', timeMs: OFF_PEAK }).toFixed(6)), 0.68)
})

test('a GLM window is flat: never halved, and on neither side of the peak split', () => {
  const state = foldAll([message(1, 1, usage(1e6, 0), 'glm-5.3', OFF_PEAK), message(2, 1, usage(1e6, 0), FLASH, OFF_PEAK)])
  const shown = view(state, settings)
  assert.deepEqual(shown.unpriced, [])
  assert.equal(Number(shown.flat.usd.toFixed(6)), 1.4)
  assert.equal(Number(shown.offPeak.usd.toFixed(6)), 0.15)
  assert.equal(shown.peak.tokens, 0)
  assert.equal(Number(shown.usd.toFixed(6)), 1.55)
  assert.equal(Number(view(state, { ...settings, peakPricing: false }).usd.toFixed(6)), 1.7, 'turning peak pricing off moves only DeepSeek')
})

test('a GLM the book does not list is priced as GLM and still named as unpriced', () => {
  assert.deepEqual(priceRow('glm-4.5-air'), { key: 'glm', known: false })
  const shown = view(foldAll([message(1, 1, usage(1e6, 0), 'glm-9', OFF_PEAK)]), settings)
  assert.deepEqual(shown.unpriced, ['glm-9'])
  assert.equal(Number(shown.usd.toFixed(6)), 1.4, 'not DeepSeek Flash at the off-peak half (0.15)')
})

// DGO-3871: an OpenRouter model is priced from the routes' price book (llm-routes' cloud-prices.json), read when the
// value is published — Glimmer 1.5 at OpenRouter's own $0.30 / $1.20 / $0.04 per 1M (its live catalog, 2026-12-20)
const routed = (turn, step, u, provider, model, time = OFF_PEAK) => ({
  type: 'assistant/message', time, data: { turn, step, usage: u, message: { source: { provider, model } } },
})
const GLIMMER = 'meta/muse-glimmer-1.5'
const BOOK = { openrouter: { [GLIMMER]: { input: 0.3, output: 1.2, cacheRead: 0.04 },
                             'anthropic/claude-opus-5.5': { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 5 } } }

test('an OpenRouter model is priced from the routes’ book, at every hour, and is not called unpriced (DGO-3871)', () => {
  const state = foldAll([attempt(1, 1, usage(1e6, 1e6, 1e6)), routed(1, 1, usage(1e6, 1e6, 1e6), 'openrouter', GLIMMER)])
  // the session's very first attempt names no route and was filed at the default row; its settlement emptied it
  const live = Object.keys(state.windows).filter((k) => Object.values(state.windows[k]).some((n) => n > 0))
  assert.deepEqual(live, [`openrouter:${GLIMMER}|off`], 'filed under its route and model; the attempt replaced')
  const shown = view(state, settings, BOOK)
  assert.equal(Number(shown.usd.toFixed(6)), 1.54, '0.30 in + 1.20 out + 0.04 cache read')
  assert.deepEqual(shown.unpriced, [])
  assert.equal(Number(shown.flat.usd.toFixed(6)), 1.54, 'one rate at every hour: on neither side of the peak split')
  assert.equal(shown.offPeak.tokens + shown.peak.tokens, 0)
  for (const timeMs of [PEAK, OFF_PEAK]) {
    const at = view(foldAll([routed(1, 1, usage(1e6, 0), 'openrouter', GLIMMER, timeMs)]), settings, BOOK)
    assert.equal(Number(at.usd.toFixed(6)), 0.3, 'never halved off-peak')
  }
})

test('Claude by its own key costs what Claude costs, and a model on the DGO’s own computer costs nothing (DGO-3360)', () => {
  const book = { anthropic: { 'claude-opus-5-5': { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 5 } } }
  const opus = view(foldAll([routed(1, 1, usage(1e6, 1e6), 'anthropic', 'claude-opus-5-5')]), settings, book)
  assert.equal(Number(opus.usd.toFixed(6)), 24, 'it was shown as $0.75, DeepSeek Flash off-peak')
  assert.deepEqual(opus.unpriced, [])
  const local = view(foldAll([routed(1, 1, usage(1e6, 1e6), 'dgo-ollama-examplen', 'qwen3.5:4b')]), settings, book)
  assert.equal(local.usd, 0)
  assert.deepEqual(local.unpriced, [])
  // …and a GLM at home is paid to nobody too, though Z.ai's own GLM has a price
  const glm = view(foldAll([routed(1, 1, usage(1e6, 1e6), 'dgo-ollama-examplen', 'glm-4.7-flash:latest')]), settings, book)
  assert.equal(glm.usd, 0)
  assert.deepEqual(glm.unpriced, [])
})

test('with no book, an OpenRouter model is priced exactly as before — the fallback row — and named as unpriced', () => {
  const u = usage(1e6, 1e6, 1e6)
  const shown = view(foldAll([routed(1, 1, u, 'openrouter', GLIMMER)]), settings)
  const before = view(foldAll([message(1, 1, u, 'some-new-model')]), settings)
  assert.equal(shown.usd, before.usd)
  assert.deepEqual(shown.unpriced, [GLIMMER])
  assert.deepEqual(view(foldAll([routed(1, 1, u, 'openrouter', GLIMMER)]), settings, { openrouter: 'not a book' }).unpriced, [GLIMMER])
  assert.deepEqual(view(foldAll([routed(1, 1, u, 'openrouter', GLIMMER)]), settings, { openrouter: { [GLIMMER]: { input: -1, output: 1 } } }).unpriced, [GLIMMER])
})

test('an attempt takes the row its route was filed under; a cache write is billed at the book’s own price', () => {
  const state = foldAll([routed(1, 1, usage(1e6, 0), 'openrouter', GLIMMER), attempt(2, 1, usage(1000, 0))])
  assert.deepEqual(Object.keys(state.windows), [`openrouter:${GLIMMER}|off`])
  assert.equal(state.windows[`openrouter:${GLIMMER}|off`].cacheMiss, 1e6 + 1000)
  const opus = view(foldAll([routed(1, 1, usage(0, 0, 0, 1e6), 'openrouter', 'anthropic/claude-opus-5.5')]), settings, BOOK)
  assert.equal(Number(opus.usd.toFixed(6)), 5, 'Anthropic’s cache write through OpenRouter: 1.25 times input')
  assert.equal(Number(opus.rows.find((r) => r.bucket === 'cacheWrite').usd.toFixed(6)), 5)
  const flash = view(foldAll([message(1, 1, usage(0, 0, 0, 1e6), FLASH)]), settings, BOOK)
  assert.equal(Number(flash.usd.toFixed(6)), 0.15, 'a row with no write price bills a write as input, as before')
})

test('a GLM or DeepSeek model through OpenRouter is OpenRouter’s, at its price — never the direct row its name ends like', () => {
  const book = { openrouter: { 'z-ai/glm-5.3': { input: 0.07, output: 1.4 }, 'deepseek/deepseek-v4-pro': { input: 0.88, output: 1.51 } } }
  const state = foldAll([routed(1, 1, usage(1e6, 1e6), 'openrouter', 'z-ai/glm-5.3'),
                         routed(2, 1, usage(1e6, 1e6), 'openrouter', 'deepseek/deepseek-v4-pro')])
  assert.deepEqual(Object.keys(state.windows).sort(), ['openrouter:deepseek/deepseek-v4-pro|off', 'openrouter:z-ai/glm-5.3|off'])
  const shown = view(state, settings, book)
  assert.equal(Number(shown.usd.toFixed(6)), Number((0.07 + 1.4 + 0.88 + 1.51).toFixed(6)), 'OpenRouter’s prices, never halved')
  assert.deepEqual(shown.unpriced, [])
  assert.deepEqual(view(state, settings).unpriced, ['z-ai/glm-5.3', 'deepseek/deepseek-v4-pro'], 'no book: named, not hidden under a neighbour’s row')
  const own = foldAll([routed(1, 1, usage(1e6, 0), 'glm', 'glm/glm-5.3')])
  assert.deepEqual(Object.keys(own.windows), ['glm|flat'], 'a route naming its model with its own id keeps its row')
})

test('a GLM and a DeepSeek model on their routes keep their own rows; the book prices only what it lists', () => {
  const state = foldAll([routed(1, 1, usage(1e6, 0), 'glm', 'glm-9'), routed(2, 1, usage(1e6, 0), 'deepseek-official', PRO)])
  assert.deepEqual(Object.keys(state.windows).sort(), ['glm|flat', 'pro|off'])
  assert.equal(Number(view(state, settings, BOOK).usd.toFixed(6)), Number((1.4 + 1.32 * 0.5).toFixed(6)))
})

test('a state folded before the GLM rows still reads: its DeepSeek window halved as before', () => {
  // stateVersion 1 filed every sample as `<row>|<peak|off>`; such a key must keep its meaning under the new view
  const old = { windows: { 'flash|off': { cacheHit: 0, cacheMiss: 1e6, cacheWrite: 0, output: 0 } }, models: ['deepseek-flash'], unpriced: [], last: null }
  const shown = view(old, settings)
  assert.equal(Number(shown.usd.toFixed(6)), 0.15)
  assert.equal(shown.flat.tokens, 0)
})
