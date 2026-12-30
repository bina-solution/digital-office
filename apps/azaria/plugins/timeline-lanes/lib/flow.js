/**
 * flow.js — every turn of the office agent, told on the office's event stream (flow.v1, `dgo:flow:azaria`; DGO-1885).
 *
 * The owner, 2026-11-25: «תדאג שיראו שם את כל האפליקציות» — «כל מקביל»'s `flow` lane reads every `dgo:flow:*`
 * stream, and an agent or an automation that wants to know what Azaria is doing listens there instead of polling.
 * The turns are already projected here, live, for the timeline's `bina` lane (mapping.js); this tells the same
 * rows once more: a turn's opening row (`e: null`) is a bar's start, its closing row the bar's end. index.js hands
 * it only what the session feed produces now — never a replay of a session adopted at mount, whose past is the
 * lane's, not news.
 *
 * THROUGH THE ONE PUBLISHER. The harness is node; flowpub.py (platform-base/redis, mounted at /opt/dgo by the
 * compose file) has a command line for what cannot import it: `start <app> <kind> <title> --span <id>` and `end`.
 * The span is the TURN's own id, so a start and an end always meet — across a plugin reload mid-turn, or a start
 * whose process was cut before it answered (the second reader, DGO-1885) — and the end carries the turn's own start
 * as t0, so a turn whose start was not told is still one bar from its start. No flowpub mounted is no stream, and
 * the lane is what it was.
 *
 * WHAT A BAR SAYS: «סבב <n> · <the session's row>» and {session, turn} — the rows of a turn carry no prompt (the
 * prompt is `user/message`'s, which is not told), and every agent of the office reads the stream.
 */
import { execFile } from 'node:child_process'
import fs from 'node:fs'
import { L } from './lang.js'

export const APP = process.env.DGO_APP_ID || 'azaria'   // the app's own id (compose sets it: azaria, DGO-3933)
const KIND = 'turn'
const FAILED = new Set(['error', 'crashed'])
const sidOf = (id) => String(id).replace(/[^A-Za-z0-9_-]/g, '-').slice(-64)
const isTurn = (r) => r && typeof r.id === 'string' && /:turn:/.test(r.id)

export function createFlow ({ flowpub = process.env.FLOWPUB || '/opt/dgo/flowpub.py', run = execFile, exists = fs.existsSync } = {}) {
  const open = new Map() // turn row id → { pending, end }
  const turnOf = (r) => (r.meta && Number.isFinite(Number(r.meta.turn)) ? Number(r.meta.turn) : null)
  const title = (r) => `${L('סבב', 'Turn')} ${turnOf(r) ?? '?'} · ${String(r.svc || '').slice(0, 40)}`
  const data = (r) => JSON.stringify({ session: String(r.svcid || '').slice(0, 8), turn: turnOf(r) })
  const call = (args, then) => {
    try {
      run('python3', [flowpub, ...args], { timeout: 10000, windowsHide: true }, () => then && then())
    } catch { if (then) then() } // never in the session's way
  }
  const finish = (r) => {
    const t0 = Number.isFinite(Number(r.s)) ? Number(r.s) : Date.now()
    call(['end', APP, KIND, sidOf(r.id), String(Math.round(t0)), FAILED.has(r.status) ? 'failed' : 'ok', title(r), '--data', data(r)])
  }

  function observe (rows) {
    if (!Array.isArray(rows) || rows.length === 0 || !exists(flowpub)) return
    for (const r of rows) {
      if (!isTurn(r)) continue
      let o = open.get(r.id)
      if (r.e === null || r.e === undefined) {
        if (o) continue // an update of a running turn: told when it ends
        o = { pending: true, end: null }
        open.set(r.id, o)
        // the end waits for its start to be sent: an end that reached redis first would be reopened by it
        call(['start', APP, KIND, title(r), '--span', sidOf(r.id), '--data', data(r)], () => {
          o.pending = false
          if (o.end) finish(o.end)
        })
        continue
      }
      open.delete(r.id)
      if (o && o.pending) o.end = r
      else finish(r)
    }
  }
  return { observe }
}
