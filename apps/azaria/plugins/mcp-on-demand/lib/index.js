/**
 * mcp-on-demand — MCP servers that run only while a conversation uses them (DGO-4610, «עזריה מושלם» r12).
 *
 * The harness has a whole MCP client, and its manager starts every server at boot and puts every tool of every server
 * before every conversation. Two costs come with that: a process per server all day, and an opening that changes when a
 * server comes or goes, which the provider then reads at full price instead of from its cache (r11). So the office gives
 * the model ONE tool, `mcp`, whose words never change: `list` the servers, see a server's `tools`, `call` one.
 *
 *   on demand   a server starts at its first `tools` or `call`, and is closed after `idleSeconds` with no use.
 *   its tree    a server started by a wrapper (npx, uvx) leaves children the SDK's close does not know. Each start puts a
 *               mark of its own in the server's environment, which its children inherit: whatever still carries the mark
 *               after a close, a fall or a start that failed is ended, also when its parent is gone.
 *   secrets     `${credential:REF}` in env, headers, args or url is resolved by the harness's credential service — in the
 *               office the vault (plugins/vault-key) — at each start, and is taken out of everything a server says back.
 *   let in      `access: "key"` or `"signin"` on a server with a url: what lets it in is in a file of its own (signin.js),
 *               written by the settings screen (adapter/mcp.mjs), and is taken out of its words the same way.
 *   per talk    `/mcp-off <server>` and `/mcp-on <server>`: one conversation, with the helpers it opens, without that
 *               server; kept over a restart.
 *
 * The servers are declared in `$DSH_HOME/mcp-servers.json`, {name: {title, transport, command, args, env, cwd, url,
 * headers}} — the same words as the harness's own. The file is read at each use, so a change needs no restart; while it
 * names no server the tool is not there at all.
 */
import { randomUUID } from 'node:crypto'
import { existsSync, readdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { Access } from './signin.js'

export const name = '@bina/dsh-mcp-on-demand'
export const inject = ['tools', 'commands']

const NAME = /^[a-z][a-z0-9_-]{0,40}$/i
const TOKEN = /\$\{credential:([A-Za-z_][A-Za-z0-9_]*)\}/g
const MAX_TEXT = 60_000
const MARK = 'DGO_MCP_MARK'
const wait = (ms) => new Promise((r) => setTimeout(r, ms))

/** The SDK the harness itself ships, by its place in the image (a plugin loaded by path has no node_modules). */
export async function sdk(root = '/opt/bina/harness/profile/node_modules/.pnpm') {
  const at = readdirSync(root).find((d) => d.startsWith('@modelcontextprotocol+client@'))
  if (!at) throw new Error('the MCP client is not in this image')
  const dir = path.join(root, at, 'node_modules', '@modelcontextprotocol', 'client')
  const exportsOf = JSON.parse(readFileSync(path.join(dir, 'package.json'), 'utf8')).exports
  const file = (key) => { let e = exportsOf[key]; while (e && typeof e === 'object') e = e.import ?? e.node ?? e.default; return pathToFileURL(path.join(dir, e)).href }
  const [main, stdio] = await Promise.all([import(file('.')), import(file('./stdio'))])
  return { Client: main.Client, Http: main.StreamableHTTPClientTransport, auth: main.auth, Unauthorized: main.UnauthorizedError, Stdio: stdio.StdioClientTransport }
}

/** Every process that carries this mark in its environment (Linux: /proc). */
export function marked(mark, key = MARK) {
  const out = []
  for (const d of existsSync('/proc') ? readdirSync('/proc') : []) {
    if (!/^\d+$/.test(d)) continue
    try { if (readFileSync(`/proc/${d}/environ`, 'latin1').split('\0').includes(`${key}=${mark}`)) out.push(Number(d)) } catch { /* it ended, or it is not ours */ }
  }
  return out
}

/** What a child may see of the harness's own environment: where programs are, never a key. */
const plainEnv = () => Object.fromEntries(['PATH', 'HOME', 'LANG', 'LC_ALL', 'TZ', 'TMPDIR', 'USER'].filter((k) => process.env[k]).map((k) => [k, process.env[k]]))

export class Servers {
  constructor({ file, offFile, access = new Access(path.join(path.dirname(file), 'mcp-access')), idleMs = 300_000, startMs = 60_000, callMs = 180_000, pingMs = 5000, closeMs = 5000, credential = async () => undefined, load = sdk, log = () => {} }) {
    Object.assign(this, { file, offFile, access, idleMs, startMs, callMs, pingMs, closeMs, credential, load, log })
    this.up = new Map()                                           // name → {ready, client, mark, stop, busy, timer, secrets}
    this.all = new Map()                                          // every one not swept yet, also one replaced or closing → its server
    this.off = this.read(offFile)
  }

  read(file) { try { const v = JSON.parse(readFileSync(file, 'utf8')); return v && typeof v === 'object' && !Array.isArray(v) ? v : {} } catch (e) { if (e.code !== 'ENOENT') this.log(`${file}: ${e.message}`); return {} } }
  declared() { return Object.fromEntries(Object.entries(this.read(this.file)).filter(([n, e]) => NAME.test(n) && e && (e.command || e.url) && e.enabled !== false)) }

  /** `session`: a conversation's id, or its line — a helper's own id and those of who opened it. */
  isOff(session, server) { return [session].flat().some((id) => (this.off[id] || []).includes(server)) }
  turn(session, server, off) {
    const now = new Set(this.off[session] || [])
    if (off) now.add(server); else now.delete(server)
    const next = { ...this.off, [session]: [...now] }
    if (!now.size) delete next[session]
    writeFileSync(`${this.offFile}.tmp`, JSON.stringify(next), { mode: 0o600 }); renameSync(`${this.offFile}.tmp`, this.offFile)
    this.off = next                                               // only once it is written: a refusal that is not kept is no refusal
  }

  entry(session, server) {
    const e = Object.hasOwn(this.declared(), server) ? this.declared()[server] : null
    if (!e) throw new Error(`there is no MCP server «${server}»; mcp {"action":"list"} names them`)
    if (this.isOff(session, server)) throw new Error(`the server «${server}» is turned off in this conversation`)
    return e
  }

  async filled(e, secrets) {
    const one = async (v) => {
      let out = String(v)
      for (const [token, ref] of [...out.matchAll(TOKEN)]) {
        const value = await this.credential(ref)
        if (!value) throw new Error(`the secret ${ref} is not in the vault`)
        secrets.add(value); out = out.split(token).join(value)
      }
      return out
    }
    const all = async (o) => Object.fromEntries(await Promise.all(Object.entries(o || {}).map(async ([k, v]) => [k, await one(v)])))
    return e.url ? { url: await one(e.url), headers: await all(e.headers) }
      : { command: await one(e.command), args: await Promise.all((e.args || []).map(one)), env: await all(e.env), cwd: e.cwd || undefined }
  }

  /** The server, running. Two that ask at once share one start; one that failed is started anew by the next. */
  open(server, e) {
    const was = this.up.get(server), key = JSON.stringify(e)
    if (was && was.key === key) return was
    if (was) { this.up.delete(server); was.retired = true; if (!was.busy) this.close(server, was) }   // declared otherwise since: whoever is on it ends first
    const it = { key, busy: 0, timer: null, secrets: new Set(), client: null, mark: randomUUID(), stop: new AbortController() }
    it.ready = (async () => {
      const { Client, Http, Stdio } = await this.load(), f = await this.filled(e, it.secrets)
      it.stop.signal.throwIfAborted()                             // closed before it began: nothing is started
      const has = f.url && e.access ? this.access.read(server) : {}
      if (e.access === 'key') { if (!has.key) throw new Error('its key is not here: Azaria\'s settings, «חיבורי כלים»'); it.secrets.add(has.key); f.headers = { ...f.headers, authorization: `Bearer ${has.key}` } }
      // asked of the server without one, it would register this office a second time, beside a sign-in that may be on its way
      if (e.access === 'signin' && !has.tokens) throw new Error('it needs a sign-in: Azaria\'s settings, «חיבורי כלים»')
      const transport = f.url ? new Http(new URL(f.url), { requestInit: { headers: f.headers }, ...(e.access === 'signin' ? { authProvider: this.access.provider(server) } : {}) })
        : new Stdio({ command: f.command, args: f.args, env: { ...plainEnv(), ...f.env, [MARK]: it.mark }, cwd: f.cwd, stderr: 'ignore' })
      it.client = new Client({ name: 'dgo-azaria', version: '1' })
      it.client.onclose = () => { this.close(server, it) }        // it fell: what it left is ended, and the next use starts it
      await it.client.connect(transport, { timeout: this.startMs, signal: it.stop.signal })
      this.log(`${server}: started`)
    })()
    it.ready.catch(() => this.close(server, it))
    this.up.set(server, it); this.all.set(it, server)
    return it
  }

  /** A server's words without the secrets it was given. */
  clean(it, text) {
    let out = String(text)
    const t = this.all.has(it) ? this.access.read(this.all.get(it)).tokens : null      // renewed while it runs, so read now
    for (const s of new Set([...it.secrets, ...[t?.access_token, t?.refresh_token].filter(Boolean)])) for (const form of new Set([s, encodeURIComponent(s), JSON.stringify(s).slice(1, -1)])) out = out.split(form).join('•••')
    return out
  }

  async use(session, server, act, signal) {
    const it = this.open(server, this.entry(session, server))
    it.busy += 1; clearTimeout(it.timer)
    let stopped
    const stop = new Promise((_, no) => { stopped = () => no(new Error('stopped')); signal?.addEventListener('abort', stopped, { once: true }); if (signal?.aborted) stopped() })
    stop.catch(() => {})
    try { return this.clean(it, await Promise.race([it.ready.then(() => act(it.client)), stop])) } catch (error) {
      // a wrapper can outlive the server it started and hold the line open: one that does not answer a ping is closed —
      // by the last one on it, for a server at another's long call may be slow to answer and is not dead
      if (it.busy === 1 && it.client && /timed? ?out/i.test(`${error?.code} ${error?.message}`) && !(await it.client.ping({ timeout: this.pingMs }).then(() => true, () => false))) this.close(server, it)
      throw Object.assign(new Error(`${server}: ${this.clean(it, error?.message ?? error)}`), { refused: (error?.status ?? error?.data?.status) === 401 || error?.name === 'UnauthorizedError' })
    } finally {
      signal?.removeEventListener('abort', stopped)
      it.busy -= 1
      if (!it.busy && it.retired) this.close(server, it)
      else if (!it.busy && this.up.get(server) === it) { it.timer = setTimeout(() => { if (!it.busy) this.close(server, it) }, this.idleMs); it.timer.unref?.() }
    }
  }

  close(server, it = this.up.get(server)) {
    if (!it) return Promise.resolve()
    if (this.up.get(server) === it) this.up.delete(server)
    clearTimeout(it.timer)
    return it.closing ??= (async () => {
      it.stop.abort(new Error('closed'))
      await Promise.race([(async () => { await it.ready.catch(() => {}); await it.client?.close() })().catch(() => {}), wait(this.closeMs)])
      for (const sig of ['SIGTERM', 'SIGKILL']) {
        const left = marked(it.mark)
        if (!left.length) break
        for (const pid of left) try { process.kill(pid, sig) } catch { /* it ended */ }
        await wait(500)
      }
      this.all.delete(it)
      this.log(`${server}: closed`)
    })()
  }
  closeAll() { return Promise.all([...this.all].map(([it, server]) => this.close(server, it))) }

  list(session) {
    return Object.entries(this.declared()).map(([n, e]) => ({ server: n, title: e.title || n, ...(this.isOff(session, n) ? { off: true } : {}) }))
  }
  /** What one server can do, as JSON. */
  tools(session, server, signal) {
    return this.use(session, server, async (c) => {
      const all = []; let cursor
      do { const page = await c.listTools(cursor ? { cursor } : {}, { timeout: this.callMs, ...(signal ? { signal } : {}) }); all.push(...page.tools); cursor = page.nextCursor } while (cursor && all.length < 500)
      return JSON.stringify(all.map((t) => ({ tool: t.name, description: t.description || '', arguments: t.inputSchema })))
    }, signal)
  }
  call(session, server, tool, args, signal) {
    return this.use(session, server, async (c) => {
      const r = await c.callTool({ name: tool, arguments: args || {} }, { timeout: this.callMs, ...(signal ? { signal } : {}) })
      const text = (r.content || []).map((p) => (p.type === 'text' ? p.text : `[${p.type}${p.mimeType ? ` ${p.mimeType}` : ''}]`)).join('\n') || JSON.stringify(r.structuredContent ?? null)
      if (r.isError) throw new Error(text)
      return text
    }, signal)
  }
}

/** A conversation's id, and for a helper those of who opened it: what is off for the parent is off for it. */
function lineOf(session, agents) {
  const ids = []
  for (let at = session; at && !ids.includes(at.id);) {
    ids.push(at.id)
    const parent = at.header?.origin === 'subagent' ? at.header.parentSession : null
    if (parent) ids.includes(parent) || ids.push(parent)
    at = parent ? agents?.get(parent)?.session : null
    if (at && ids.at(-1) === at.id) ids.pop()
  }
  return ids
}

const DESCRIPTION = 'Use an MCP server the office is connected to. {"action":"list"} names the servers; {"action":"tools","server":…} shows what one can do, with each tool\'s arguments; {"action":"call","server":…,"tool":…,"arguments":{…}} runs one. A server starts when it is first used, so its first answer can take a while.'

export function apply(ctx, config = {}) {
  const home = process.env.DSH_HOME || '/data/dsh'
  const log = (m) => process.stderr.write(`mcp-on-demand: ${m}\n`)
  const servers = new Servers({
    file: config.file || path.join(home, 'mcp-servers.json'), offFile: path.join(home, 'mcp-off.json'), log,
    ...(config.idleSeconds ? { idleMs: config.idleSeconds * 1000 } : {}),
    credential: async (ref) => (await ctx.get('credentials')?.resolve(ref))?.value,
  })
  const tool = {
    name: 'mcp',
    description: DESCRIPTION,
    parameters: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['list', 'tools', 'call'] },
        server: { type: 'string', description: 'The server, by its name in the list.' },
        tool: { type: 'string', description: 'With call: the tool, by its name on that server.' },
        arguments: { type: 'object', description: 'With call: that tool\'s own arguments.', additionalProperties: true },
      },
      required: ['action'],
      additionalProperties: false,
    },
    output: {
      schema: { type: 'object', properties: { text: { type: 'string' } }, required: ['text'], additionalProperties: false },
      render: (_args, value) => [{ type: 'text', text: value.text }],
    },
    async execute(args, exec) {
      const id = lineOf(exec.agent?.session, ctx.get('agents'))
      if (args.action !== 'list' && !args.server) throw new Error('name the server')
      if (args.action === 'call' && !args.tool) throw new Error('name the tool')
      const out = args.action === 'list' ? JSON.stringify(servers.list(id))
        : args.action === 'tools' ? await servers.tools(id, args.server, exec.signal)
          : await servers.call(id, args.server, args.tool, args.arguments, exec.signal)
      return { text: out.length > MAX_TEXT ? `${out.slice(0, MAX_TEXT)}\n[cut: ${out.length} characters in all]` : out }
    },
  }
  // the tool is there only while a server is declared
  let shown = null
  const look = () => {
    const any = Object.keys(servers.declared()).length > 0
    if (any && !shown) shown = ctx.tools.register(tool)
    else if (!any && shown) { shown(); shown = null }
  }
  ctx.effect(() => { look(); const t = setInterval(look, 30_000); t.unref?.(); return () => { clearInterval(t); return servers.closeAll() } }, 'mcp-on-demand')
  for (const [command, off] of [['mcp-off', true], ['mcp-on', false]]) ctx.commands.register({
    name: command,
    description: off ? 'This conversation goes on without one MCP server' : 'This conversation may use that MCP server again',
    input: { hint: '<server>' },
    handler: ({ agent, rawInput }) => {
      const server = rawInput.trim()
      if (!Object.hasOwn(servers.declared(), server)) return { kind: 'error', text: `no MCP server «${server}»` }
      servers.turn(agent.session?.id ?? agent.id, server, off)
      return { kind: 'success', text: `${server}: ${off ? 'off' : 'on'}` }
    },
  })
}
