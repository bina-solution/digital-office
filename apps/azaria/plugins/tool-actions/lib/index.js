/**
 * tool-actions — what the office runs before a tool and after it: a small declared set, each with a time limit
 * (DGO-4613, «עזריה מושלם» r15).
 *
 * They are declared in `$DSH_HOME/tool-actions.json`, a list of at most `MAX`:
 *   { "id": "py-syntax", "when": "after", "tools": ["write", "edit"], "match": "\\.py$",
 *     "run": ["python3", "/workspace/office/scripts/x.py"], "seconds": 10, "on_fail": "go" }
 *   match     read against the file the call names, for a shell the command, for another all of its words; without it every call of these tools
 *   run       a program and its words, never a shell line; it gets {when, tool, arguments, conversation} as JSON on its input
 *   seconds   its limit, 1–60; there is no default, whoever declares one says how long a person may wait for it
 *   on_fail   before: "stop" does not let the call go when the action could not answer (default "go": it goes, and the log says so)
 *
 * What it answers: before a tool, exit 2 stops the call and its words are the reason the agent reads; after a tool, what
 * it writes is put before the agent beside the tool's own answer. A call that was refused has no «after».
 * The file is read again when it changes. An entry that is not right is said by name at once, and is not run; one that was
 * right before stays as it was, and so does the whole list when the file cannot be read: a slip in it opens nothing.
 */
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { marked } from '../../mcp-on-demand/lib/index.js'

export const name = '@bina/dsh-tool-actions'

const MAX = 12, MAX_SAID = 4000, MARK = 'DGO_ACTION_MARK'
const KEYS = new Set(['id', 'when', 'tools', 'match', 'run', 'seconds', 'on_fail'])
const words = (v) => Array.isArray(v) && v.length > 0 && v.every((x) => typeof x === 'string' && x !== '')

/** The declared list → {actions, wrong: [«id: why»]}. */
export function read(list) {
  const actions = [], wrong = [], seen = new Set()
  if (!Array.isArray(list)) return { actions, wrong: ['the file is not a list'] }
  list.forEach((a, i) => {
    const id = typeof a?.id === 'string' && a.id ? a.id : `#${i + 1}`
    let match = null, why = ''
    if (!a || typeof a !== 'object') why = 'not an entry'
    else if (typeof a.id !== 'string' || !/^[a-z0-9-]{1,40}$/.test(a.id)) why = 'id: small letters, digits and dashes'
    else if (seen.has(a.id)) why = 'the same id twice'
    else if (Object.keys(a).some((k) => !KEYS.has(k))) why = `unknown: ${Object.keys(a).filter((k) => !KEYS.has(k)).join(', ')}`
    else if (a.when !== 'before' && a.when !== 'after') why = 'when: before or after'
    else if (!words(a.tools)) why = 'tools: a list of names'
    else if (!words(a.run)) why = 'run: a program and its words'
    else if (!(Number.isFinite(a.seconds) && a.seconds >= 1 && a.seconds <= 60)) why = 'seconds: 1 to 60'
    else if (a.on_fail !== undefined && !(a.on_fail === 'go' || (a.on_fail === 'stop' && a.when === 'before'))) why = 'on_fail: go, or before a tool also stop'
    else if (a.match !== undefined) try { if (typeof a.match !== 'string') throw new Error('not text'); match = new RegExp(a.match) } catch (e) { why = `match: ${e.message}` }
    if (!why && actions.length === MAX) why = `past the ${MAX} the office runs`
    if (why) { wrong.push(`${id}: ${why}`); return }
    seen.add(a.id); actions.push({ ...a, match })
  })
  return { actions, wrong }
}

const plainEnv = () => Object.fromEntries(['PATH', 'HOME', 'LANG', 'LC_ALL', 'TZ', 'TMPDIR'].filter((k) => process.env[k]).map((k) => [k, process.env[k]]))

/** Run one → {code, out, err, why}; `why`: it did not answer. At its limit it ends with everything it started. */
export function run(action, input, { cwd, signal } = {}) {
  return new Promise((done) => {
    const mark = randomUUID()
    let child, out = '', err = '', why = '', over = false
    const off = () => { clearTimeout(limit); signal?.removeEventListener('abort', cut) }
    const end = (code) => { if (over) return; over = true; off(); sweep(); done({ code, out: out.trim().slice(0, MAX_SAID), err: err.trim().slice(0, MAX_SAID), why }) }
    const sweep = () => {
      if (child?.pid) try { process.kill(-child.pid, 'SIGKILL') } catch { /* all of it ended */ }
      if (why) for (const pid of marked(mark, MARK)) try { process.kill(pid, 'SIGKILL') } catch { /* it ended */ }      // one that left the group (setsid)
    }
    const cut = () => { why ||= 'the turn was stopped'; sweep(); end(null) }
    const limit = setTimeout(() => { why = `no answer in ${action.seconds} s`; sweep(); end(null) }, action.seconds * 1000)
    try { child = spawn(action.run[0], action.run.slice(1), { cwd, env: { ...plainEnv(), [MARK]: mark }, detached: true, stdio: ['pipe', 'pipe', 'pipe'] }) } catch (e) { why = e.message; end(null); return }
    child.on('error', (e) => { why = e.message; end(null) })
    if (!child.pid || !child.stdin) return                         // it did not start: «error» follows, and so does the limit
    child.stdin.on('error', () => {})                              // it may answer without reading
    child.stdout.setEncoding('utf8'); child.stderr.setEncoding('utf8')
    child.stdout.on('data', (d) => { if (out.length < MAX_SAID) out += d }); child.stderr.on('data', (d) => { if (err.length < MAX_SAID) err += d })
    child.on('exit', (code, by) => { off(); if (code === null) why ||= `ended by ${by}`; setTimeout(() => end(code), 50) })      // its last words, but not a child of it that holds the pipe
    child.stdin.end(JSON.stringify(input))
    if (signal?.aborted) cut(); else signal?.addEventListener('abort', cut, { once: true })
  })
}

export function apply(ctx, config = {}) {
  const file = config.file || path.join(process.env.DSH_HOME || '/data/dsh', 'tool-actions.json')
  const cwd = config.cwd || process.env.DSH_OFFICE_ROOT || undefined
  const log = config.log || ((m) => process.stderr.write(`tool-actions: ${m}\n`))
  let mark = null, now = { actions: [], wrong: [] }
  const declared = () => {
    let at = ''
    try { const s = statSync(file); at = `${s.ino}.${s.size}.${s.mtimeMs}` } catch (e) { if (e.code !== 'ENOENT') log(`${file}: ${e.message}`) }
    if (at === mark) return now.actions
    mark = at
    try {
      const next = at ? read(JSON.parse(readFileSync(file, 'utf8'))) : { actions: [], wrong: [] }
      const ids = next.wrong.map((w) => w.split(':')[0])
      next.actions.push(...now.actions.filter((a) => ids.includes(a.id) && !next.actions.some((b) => b.id === a.id)))
      now = next
    } catch (e) { now = { actions: now.actions, wrong: [`${file}: ${e.message}`] } }
    for (const w of now.wrong) log(`WRONG, not run — ${w}`)
    return now.actions
  }
  const about = ({ arguments: a = {} }) => String(a.file_path ?? a.path ?? a.command ?? JSON.stringify(a))
  const of = (when, exec) => declared().filter((a) => a.when === when && a.tools.includes(exec.name) && (!a.match || a.match.test(about(exec))))
  const ask = (a, exec) => run(a, { when: a.when, tool: exec.name, arguments: exec.arguments ?? {}, conversation: exec.agent?.session?.id ?? null }, { cwd, signal: exec.signal })
  const went = new WeakSet()

  declared()                                                       // a wrong entry is said at the start, not at the first call
  ctx.on('tools/pre-execute', async (exec, next) => {
    const decision = await next()
    if (decision?.kind === 'deny') return decision
    for (const a of of('before', exec)) {
      const r = await ask(a, exec)
      if (r.code === 2) { log(`${a.id}: ${exec.name} stopped`); return { kind: 'deny', reason: `The office's check «${a.id}» stopped this call: ${r.err || r.out || 'it gave no reason'}` } }
      if (r.code === 0) continue
      const why = r.why || `ended with ${r.code}`
      log(`${a.id}: ${why}${a.on_fail === 'stop' ? `, and ${exec.name} was not let go` : ''}`)
      if (a.on_fail === 'stop') return { kind: 'deny', reason: `The office's check «${a.id}» did not answer (${why}), and nothing goes without it. Say so to the person; do not look for a way around it.` }
    }
    went.add(exec)
    return decision
  })
  ctx.on('tools/post-execute', async (exec, _result, next) => {
    const decision = await next()
    if (!went.has(exec)) return decision
    const said = []
    for (const a of of('after', exec)) {
      const r = await ask(a, exec), text = [r.out, r.err].filter(Boolean).join('\n')
      if (r.why || r.code !== 0) log(`${a.id}: ${r.why || `ended with ${r.code}`}`)
      if (text && !r.why) said.push(message(a.id, exec.name, text))
    }
    return said.length ? { ...decision, additionalContexts: [...said, ...(decision?.additionalContexts ?? [])] } : decision
  })
}

/** What an action said, as the harness's own frozen message, and never the person's. */
function message(id, tool, text) {
  const freeze = (v) => { if (v && typeof v === 'object') { Object.values(v).forEach(freeze); Object.freeze(v) } return v }
  return freeze({ id: randomUUID(), role: 'user', content: [{ type: 'text', text: `[The office's check «${id}» after ${tool}]\n${text}` }], source: { kind: 'tool-actions', form: 'notice', summary: id } })
}
