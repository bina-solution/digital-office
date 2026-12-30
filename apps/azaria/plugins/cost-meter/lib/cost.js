/**
 * cost-meter/cost — the fold and the published value, as pure functions over durable events.
 *
 * Kept apart from lib/index.js on purpose: index.js needs the harness's own packages (zod for the
 * projection schemas, schemastery for the settings section) and therefore cannot be imported
 * outside the harness process, while THIS file must be — the tests and the display mock import it
 * so the number in a screenshot and the number in the footer are computed by one implementation.
 *
 * See lib/index.js for why the fold mirrors the harness's own `tokenUsage` unit.
 */
import { BUCKETS, FALLBACK_MODEL, bookKey, bookRow, isPeak, money, priceRow, routeOf, rowOf, usageOf } from './pricing.js'

/** Empty bucket set. */
export const zero = () => ({ cacheHit: 0, cacheMiss: 0, cacheWrite: 0, output: 0 })

/** The state of a session that has billed nothing yet. */
export const initial = () => ({ windows: {}, models: [], unpriced: [], last: null })

/** Total tokens of one bucket set. */
export const sumOf = (buckets) => buckets.cacheHit + buckets.cacheMiss + buckets.cacheWrite + buckets.output

/**
 * The buckets of one provider sample. Cache traffic is kept apart because it is priced 50x
 * differently; a bucket the provider did not send is a zero, never a hole.
 * @param usage - provider usage object.
 * @returns the four non-negative counts.
 */
export function bucketsOf(usage) {
  const count = (value) => (typeof value === 'number' && Number.isFinite(value) && value > 0 ? Math.round(value) : 0)
  return {
    cacheHit: count(usage.cacheReadTokens),
    cacheMiss: count(usage.inputTokens),
    cacheWrite: count(usage.cacheWriteTokens),
    output: count(usage.outputTokens),
  }
}

/** `buckets` with `minus` subtracted and `plus` added, per bucket. */
function replace(buckets, minus, plus) {
  return {
    cacheHit: buckets.cacheHit - minus.cacheHit + plus.cacheHit,
    cacheMiss: buckets.cacheMiss - minus.cacheMiss + plus.cacheMiss,
    cacheWrite: buckets.cacheWrite - minus.cacheWrite + plus.cacheWrite,
    output: buckets.output - minus.output + plus.output,
  }
}

/**
 * The fold. Every branch that is not this unit's own returns the SAME state reference — an unchanged
 * reference is what tells the projection registry there is nothing to publish.
 * @param state - state covering every prior event.
 * @param event - the next committed session event.
 * @returns the next state.
 */
export function fold(state, event) {
  if (event.type === 'llm/retry-started') {
    return state.last !== null && state.last.turn === event.data.turn && state.last.step === event.data.step
      ? { ...state, last: null }
      : state
  }
  if (event.type !== 'assistant/message' && event.type !== 'assistant/attempt') return state
  const usage = usageOf(event)
  if (usage === undefined) return state
  const { turn, step } = event.data
  const buckets = bucketsOf(usage)
  const previous = state.last !== null && state.last.turn === turn && state.last.step === step ? state.last : undefined
  // An attempt is logged before the settlement that names its route, so a session's first attempt is
  // priced at the last model it ran — or at the office's default for the very first one.
  const route = routeOf(event)
  const model = route?.model ?? state.models[state.models.length - 1] ?? FALLBACK_MODEL
  const priced = priceRow(model)
  // a model served under another company's name («z-ai/glm-5.3», «deepseek/deepseek-v4-pro» on the openrouter route)
  // is that route's, at that route's price — never the row its last word matches: OpenRouter bills z-ai/glm-5.3 at
  // $0.07 / $1.40, not Z.ai's own $1.40 / $4.40 (the second reader, DGO-3871). A route naming its model with its own
  // id («glm/glm-5.3») is not another company's.
  const at = route !== undefined ? route.model.indexOf('/') : -1
  // …and one on a computer of the DGO's own is that route's too: Z.ai is not paid for a GLM that runs at home (DGO-3360)
  const foreign = route !== undefined && (route.provider.startsWith('dgo-ollama-') || (at > 0 && route.model.slice(0, at).toLowerCase() !== route.provider.toLowerCase()))
  const known = priced.known && !foreign
  // A model this file's book does not know, on a named route (an OpenRouter model, DGO-3871), is filed under its
  // route and model, so the routes' price book prices it when the value is published (pricing.js BOOK_FILE); an
  // attempt, which names no route, takes the row of the sample before it — the same row its model's last
  // settlement was filed under. Never a GLM one: GLM keeps its own row. Pure: the book is read by view() alone.
  const rowKey = route !== undefined && (foreign || (!known && priced.key === FALLBACK_MODEL)) ? bookKey(route.provider, route.model)
    : route === undefined && state.last !== null ? state.last.key.slice(0, state.last.key.lastIndexOf('|'))
      : priced.key
  // a row with one rate at every hour (Z.ai's GLM) is filed `flat`: only an `off` window is halved
  const key = `${rowKey}|${!rowOf(rowKey).peak ? 'flat' : isPeak(event.time) ? 'peak' : 'off'}`
  if (previous !== undefined && previous.key === key && BUCKETS.every((bucket) => previous.buckets[bucket] === buckets[bucket])) {
    return state
  }
  const windows = { ...state.windows }
  // Undo the sample this one supersedes in ITS OWN window and row, then add this one: a step that
  // crosses a peak boundary must not move tokens between windows.
  if (previous !== undefined) windows[previous.key] = replace(windows[previous.key] ?? zero(), previous.buckets, zero())
  windows[key] = replace(windows[key] ?? zero(), zero(), buckets)
  // a session's very first attempt names no model: FALLBACK_MODEL stands in for one only to file its sample, and
  // is never a model the session ran on, nor an «unpriced» one (Examplex's Gemini sessions named «flash» so, DGO-3870)
  const placeholder = route === undefined && state.models.length === 0
  return {
    windows,
    models: placeholder || state.models.includes(model) ? state.models : [...state.models, model],
    unpriced: placeholder || known || state.unpriced.includes(model) ? state.unpriced : [...state.unpriced, model],
    last: { turn, step, key, buckets },
  }
}

/** USD of one window entry at the settings in force when it is read. A cache write is input unless the row
 *  prices it (an Anthropic model through OpenRouter: 1.25 times input). */
function usdOf(row, window, buckets, peakPricing) {
  const factor = row.peak && peakPricing && window === 'off' ? 0.5 : 1
  const write = buckets.cacheWrite * (row.cacheWrite ?? row.cacheMiss)
  return ((buckets.cacheHit * row.cacheHit + buckets.cacheMiss * row.cacheMiss + write + buckets.output * row.output) / 1e6) * factor
}

/** USD of one bucket inside one window entry, for the panel's per-row figures. */
function usdBucket(row, window, bucket, count, peakPricing) {
  if (count === 0) return 0
  const price = bucket === 'output' ? row.output : bucket === 'cacheHit' ? row.cacheHit
    : bucket === 'cacheWrite' ? row.cacheWrite ?? row.cacheMiss : row.cacheMiss
  return (count * price) / 1e6 * (row.peak && peakPricing && window === 'off' ? 0.5 : 1)
}

/**
 * Publish the value the browser reads: money in the configured currency, plus the breakdown that
 * lets the owner check it. Money is derived HERE rather than folded, so a changed rate or currency
 * re-prices every session on its next published value instead of being frozen into its state.
 * @param state - folded token state.
 * @param settings - resolved `cost-meter` settings.
 * @param book - the routes' price book (pricing.js BOOK_FILE), or undefined: a `<route>:<model>` window it does not
 *   price is priced at the fallback row, as before.
 * @returns the client-visible payload.
 */
export function view(state, settings, book) {
  const peakPricing = settings?.peakPricing !== false
  const entries = Object.entries(state.windows).map(([key, buckets]) => {
    const cut = key.lastIndexOf('|')
    const rowKey = key.slice(0, cut), window = key.slice(cut + 1)
    const row = rowOf(rowKey, book)
    return { rowKey, row, window, buckets, usd: usdOf(row, window, buckets, peakPricing) }
  })
  const usd = entries.reduce((total, entry) => total + entry.usd, 0)
  const buckets = zero()
  for (const entry of entries) for (const bucket of BUCKETS) buckets[bucket] += entry.buckets[bucket]
  const shown = money(usd, settings)
  const rows = BUCKETS.map((bucket) => {
    const bucketUsd = entries.reduce(
      (total, entry) => total + usdBucket(entry.row, entry.window, bucket, entry.buckets[bucket], peakPricing),
      0,
    )
    return { bucket, tokens: buckets[bucket], usd: bucketUsd, amount: bucketUsd * shown.rate }
  })
  const peak = { tokens: 0, usd: 0 }
  const offPeak = { tokens: 0, usd: 0 }
  const flat = { tokens: 0, usd: 0 } // a provider with one rate at every hour (Z.ai's GLM, the routes' book): neither side
  for (const entry of entries) {
    const side = !entry.row.peak ? flat : entry.window === 'peak' ? peak : offPeak
    side.tokens += sumOf(entry.buckets)
    side.usd += entry.usd
  }
  // a model the routes' book prices is priced, whatever the fold could know when it ran
  const byBook = new Set(entries.filter((e) => bookRow(e.rowKey, book) !== undefined).map((e) => e.rowKey.slice(e.rowKey.indexOf(':') + 1)))
  return {
    usd,
    amount: shown.amount,
    currency: shown.currency,
    rate: shown.rate,
    text: shown.text,
    totalTokens: sumOf(buckets),
    buckets,
    rows,
    models: state.models,
    unpriced: byBook.size ? state.unpriced.filter((m) => !byBook.has(m)) : state.unpriced,
    peak,
    offPeak,
    flat,
    peakPricing,
  }
}
