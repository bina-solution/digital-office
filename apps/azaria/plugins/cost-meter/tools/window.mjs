// window.mjs — what each conversation of the office agent spent in a window of time, by the meter's own fold (DGO-3507).
//
// The owner, msg 5002: «הטענתי עכשו 5 דולר אז עד שזה נגמר אני רוצה לדעת בדיוק איך זה התבזבז … מבוסס על חישוב מרכזי».
// The meter (lib/cost.js) folds a conversation's whole life, so a long one carries money spent before a top-up into
// it. This folds the SAME events with the SAME fold, only those whose `time` falls in [since, until): the price of
// the window, per conversation, by the one calculation the composer pill and the session list show.
//
// Measured 2026-12-16: the load of 12-15 (13:08–18:09Z by the provider's own balance) — $4.94 here; the load of 12-16
// (12:13–17:14Z) — $4.87: each one $5 less what the hour of the top-up had already spent.
//
// Run inside the agent's container, where the plugin and the conversations are (apps/azaria/hooks/costs):
//   node --input-type=module - --since 2026-12-15T13:47Z [--until …] [--top 12] [--json] < window.mjs
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'

export const SESSIONS = process.env.COST_SESSIONS || '/data/dsh/sessions'
export const LIB = process.env.COST_LIB || '/opt/bina/plugins/cost-meter/lib/cost.js'
export const BOOK = process.env.COST_BOOK || '/data/dsh/cloud-prices.json'

/** The window's spend of one conversation: the meter's price of its life up to `until`, less its price up to `since`
 *  — exact under the fold's own rule (a later sample of a step REPLACES the earlier one), where folding only the
 *  window's events would count a step whose attempt fell before `since` and its settlement inside it twice. */
export function spendIn(events, since, until, { fold, initial, view }, settings, book) {
  const upTo = (end) => {
    let state = initial()
    for (const e of events) if (typeof e?.time === 'number' && e.time < end) state = fold(state, e)
    return view(state, settings, book).usd
  }
  return { usd: Math.max(0, upTo(until) - upTo(since)) }
}

/** The day a time falls on, where the DGO is («2026-12-28»). A quarter of an hour is one answer: no zone turns a day
 *  inside one, and a conversation has tens of thousands of events. */
export function dayIn(zone) {
  const said = new Map(), words = new Intl.DateTimeFormat('en-CA', { timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit' })
  return (time) => {
    const quarter = Math.floor(time / 900000)
    if (!said.has(quarter)) said.set(quarter, words.format(quarter * 900000))
    return said.get(quarter)
  }
}

/** The same spend, and where it went: {usd, days: {<day>: usd}, models: {<the meter's own name of a price row>: usd},
 *  unpriced: [<model>]}. One pass in the order of time: the price of the life so far is read each time the day turns,
 *  and a day is what was added to it — so the days, like the windows, add up to the whole. */
export function spendBy(events, since, until, { fold, initial, view }, settings, book, dayOf) {
  const priced = (state) => {
    const each = {}
    for (const key of Object.keys(state.windows)) {
      const row = key.slice(0, key.lastIndexOf('|'))
      each[row] = (each[row] || 0) + view({ ...state, windows: { [key]: state.windows[key] } }, settings, book).usd
    }
    return each
  }
  const sum = (o) => Object.values(o).reduce((s, x) => s + x, 0)
  const timed = events.filter((e) => typeof e?.time === 'number' && e.time < until).sort((x, y) => x.time - y.time)
  let state = initial(), day = null, last = {}, first = null
  const days = {}
  const turn = (next) => {
    const now = priced(state)
    if (day !== null) { const spent = sum(now) - sum(last); if (spent > 0) days[day] = (days[day] || 0) + spent }
    last = now
    day = next
  }
  for (const e of timed) {
    if (e.time >= since) {
      const d = dayOf(e.time)
      if (d !== day) { turn(d); first = first || last }
    }
    state = fold(state, e)
  }
  if (first === null) return { usd: 0, days, models: {}, unpriced: [] }
  turn(null)
  const models = {}
  for (const row of Object.keys(last)) { const spent = last[row] - (first[row] || 0); if (spent > 0) models[row] = spent }
  return { usd: Math.max(0, sum(last) - sum(first)), days, models, unpriced: view(state, settings, book).unpriced || [] }
}

/** The conversation's own title, the last one it was given. */
export function titleOf(events) {
  let title = ''
  for (const e of events) if ((e?.type === 'session/title' || e?.type === 'session/renamed') && e.data?.title) title = e.data.title
  return title
}

/** A conversation's events. Its file is appended frame by frame: a read that meets a frame cut mid-write is tried
 *  once more a second later, and a file still unreadable is named by the caller, never dropped in silence. */
function eventsOf(file) {
  let text
  try {
    text = zlib.zstdDecompressSync(fs.readFileSync(file)).toString('utf8')
  } catch {
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 1000)
    text = zlib.zstdDecompressSync(fs.readFileSync(file)).toString('utf8')
  }
  const out = []
  for (const line of text.split('\n')) {
    if (!line) continue
    try { out.push(JSON.parse(line)) } catch { /* a line half-written while it was read is no event */ }
  }
  return out
}

export function args(argv) {
  const a = { since: NaN, until: Infinity, top: 12, json: false, zone: process.env.TZ || 'Asia/Jerusalem' }
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i]
    if (k === '--since') a.since = Date.parse(argv[++i])
    else if (k === '--until') a.until = Date.parse(argv[++i])
    else if (k === '--zone') a.zone = argv[++i] || a.zone
    else if (k === '--top') a.top = Number(argv[++i])
    else if (k === '--json') a.json = true
  }
  return a
}

async function main() {
  const a = args(process.argv.slice(2))
  if (!Number.isFinite(a.since) || Number.isNaN(a.until) || !(a.top > 0)) {
    console.error('usage: --since <ISO time> [--until <ISO time>] [--top N] [--json]')
    process.exit(2)
  }
  const meter = await import(LIB)
  const settings = { currency: '₪', rate: 3.7, peakPricing: true }
  // the routes' price book, as the composer pill reads it (lib/index.js; an OpenRouter model, DGO-3871)
  let book
  try { book = JSON.parse(fs.readFileSync(BOOK, 'utf8')) } catch { book = undefined }
  const rows = []
  const skipped = []
  const dayOf = dayIn(a.zone), days = {}, models = {}, unpriced = new Set()
  const add = (to, from) => { for (const [k, usd] of Object.entries(from)) to[k] = (to[k] || 0) + usd }
  for (const project of fs.readdirSync(SESSIONS)) {
    for (const id of fs.readdirSync(path.join(SESSIONS, project))) {
      const file = path.join(SESSIONS, project, id, 'session.v4.jsonl.zstd')
      let stat
      try { stat = fs.statSync(file) } catch { continue }
      if (stat.mtimeMs < a.since) continue               // nothing written since the window opened
      let events
      try { events = eventsOf(file) } catch (e) { skipped.push(id); console.error(`skipped ${id}: ${e.code || e.message}`); continue }
      const v = spendBy(events, a.since, a.until, meter, settings, book, dayOf)
      if (v.usd > 0) rows.push({ id, title: titleOf(events), usd: v.usd })
      add(days, v.days); add(models, v.models)
      for (const m of v.unpriced) unpriced.add(m)
    }
  }
  rows.sort((x, y) => y.usd - x.usd)
  const total = rows.reduce((s, r) => s + r.usd, 0)
  if (a.json) {
    console.log(JSON.stringify({ since: new Date(a.since).toISOString(), until: Number.isFinite(a.until)
      ? new Date(a.until).toISOString() : null, conversations: rows.length, usd: total, skipped,
      currency: settings.currency, rate: settings.rate, days, models, unpriced: [...unpriced], rows: rows.slice(0, a.top) }))
    return
  }
  const both = (usd) => `$${usd.toFixed(2)} (${settings.currency}${(usd * settings.rate).toFixed(2)})`
  console.log(`${both(total)} in ${rows.length} conversation(s), ${new Date(a.since).toISOString()} → `
    + `${Number.isFinite(a.until) ? new Date(a.until).toISOString() : 'now'}`
    + (skipped.length ? ` — ${skipped.length} conversation(s) could not be read (stderr)` : ''))
  for (const day of Object.keys(days).sort()) console.log(`  ${day}  ${both(days[day])}`)
  for (const [m, usd] of Object.entries(models).sort((x, y) => y[1] - x[1])) console.log(`  ${both(usd)}  ${m}`)
  if (unpriced.size) console.log(`  no price of its own, counted at the default row: ${[...unpriced].join(', ')}`)
  for (const r of rows.slice(0, a.top)) console.log(`  $${r.usd.toFixed(2)}  ${(r.title || r.id).slice(0, 80)}  ${r.id}`)
  if (rows.length > a.top) console.log(`  … and ${rows.length - a.top} more`)
}

if (!process.env.COST_WINDOW_NO_MAIN) await main()
