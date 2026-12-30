// mcp-on-demand against a real MCP server over stdio, with the client the harness ships (DGO-4610, r12). It needs the
// harness, so it runs in the azaria image (G72); elsewhere it is NOT RUN, never a pass.
import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { apply, Servers, marked } from '../lib/index.js'

if (!existsSync('/opt/bina/harness/profile/node_modules/.pnpm')) { console.error("No module named '@modelcontextprotocol/client' — the harness is not installed here; this test runs in the azaria image"); process.exit(1) }

const dir = mkdtempSync(path.join(tmpdir(), 'mcp-')), file = path.join(dir, 'mcp-servers.json'), offFile = path.join(dir, 'mcp-off.json')
const bench = { command: process.execPath, args: [fileURLToPath(new URL('server.mjs', import.meta.url)), 'wrap'], env: { TOKEN: '${credential:BENCH_TOKEN}' } }
const declare = (o) => writeFileSync(file, JSON.stringify(o))
const secret = { BENCH_TOKEN: 's3cret-value' }
const make = (more = {}) => new Servers({ file, offFile, idleMs: 400, closeMs: 300, credential: async (ref) => secret[ref], ...more })
const alive = (pid) => { try { process.kill(pid, 0); return true } catch { return false } }
const until = async (is, ms = 15000) => { for (const end = Date.now() + ms; !is() && Date.now() < end;) await new Promise((r) => setTimeout(r, 50)); return is() }
process.env.MCP_TEST_API_KEY = 'of-the-harness'
declare({ bench, broken: { command: '/nowhere/at-all' }, needy: { ...bench, env: { TOKEN: '${credential:NOT_THERE}' } }, asleep: { ...bench, enabled: false } })
after(() => rmSync(dir, { recursive: true, force: true }))

test('nothing runs until it is used; after a while with no use it is closed, with all it started', async () => {
  const s = make()
  assert.deepEqual(s.list('a').map((x) => x.server), ['bench', 'broken', 'needy'])
  assert.equal(s.up.size, 0)
  const [one, two] = await Promise.all([s.call('a', 'bench', 'echo', { n: 1 }), s.call('b', 'bench', 'echo', { n: 2 })])
  assert.deepEqual([one, two], ['echo {"n":1}', 'echo {"n":2}'])
  const { mark } = s.up.get('bench'), pids = marked(mark)
  assert.equal(pids.length, 3, 'one start for the two: the wrapper, the server and its child')
  assert.ok(await until(() => s.up.size === 0 && marked(mark).length === 0 && !pids.some(alive)), 'something is still running')
  assert.equal(await s.call('a', 'bench', 'echo', {}), 'echo {}', 'and the next use starts it again')
  await s.closeAll()
})

test('a secret comes from the vault, reaches the server, and is in nothing it says back', async () => {
  const s = make()
  const env = JSON.parse(await s.call('a', 'bench', 'env'))
  assert.deepEqual([env.TOKEN, env.TOKEN_LENGTH, env.MCP_TEST_API_KEY], ['•••', 12, undefined], 'it had the secret, and what it says back is without it')
  await assert.rejects(s.call('a', 'bench', 'fail'), (e) => /refused with •••/.test(e.message) && !/s3cret/.test(e.message))
  await assert.rejects(s.tools('a', 'needy'), /NOT_THERE is not in the vault/)
  await s.closeAll()
})

test('one conversation turns a server off, the others keep it, and a restart does not forget', async () => {
  const s = make()
  s.turn('a', 'bench', true)
  await assert.rejects(s.tools('a', 'bench'), /turned off in this conversation/)
  assert.equal(s.up.size, 0)
  assert.equal(JSON.parse(await s.tools('b', 'bench')).length, 4)
  await s.closeAll()
  const again = make()
  assert.equal(again.list('a')[0].off, true)
  again.turn('a', 'bench', false)
  assert.equal(make().isOff('a', 'bench'), false)
})

test('a server that will not start or that died is said, and does not hold the next use', async () => {
  const s = make({ callMs: 3000, pingMs: 1000 })
  await assert.rejects(s.tools('a', 'broken'), /broken: /)
  await assert.rejects(s.call('a', 'broken', 'x'), /broken: /)
  await assert.rejects(s.tools('a', 'asleep'), /no MCP server/)
  await assert.rejects(s.call('a', 'bench', 'die'))                // its wrapper lives on and holds the line: only a ping tells
  assert.equal(await s.call('a', 'bench', 'echo', {}), 'echo {}')
  await s.closeAll()
})

test('closed while it starts, declared otherwise while at work, stopped by a person: nothing is left, nobody is cut', async () => {
  const s = make({ idleMs: 60000 }), marks = []
  const first = s.call('a', 'bench', 'echo', {}); marks.push(s.up.get('bench').mark)
  await Promise.all([assert.rejects(first), s.closeAll()])
  const long = s.call('a', 'bench', 'slow'); marks.push(s.up.get('bench').mark)
  await s.call('b', 'bench', 'echo', {})
  declare({ bench: { ...bench, title: 'other' } })
  assert.equal(await s.call('b', 'bench', 'echo', {}), 'echo {}')
  marks.push(s.up.get('bench').mark)
  assert.equal(await long, 'slow', 'the one at work ends on the server it began on')
  assert.ok(await until(() => marked(marks[1]).length === 0))
  const stop = new AbortController(), cut = s.call('a', 'bench', 'slow', {}, stop.signal)
  setTimeout(() => stop.abort(), 100)
  await assert.rejects(cut, /bench: /)
  const last = s.call('a', 'bench', 'never')                      // replaced while at work, and then everything ends
  declare({ bench }); await s.call('b', 'bench', 'echo', {}); marks.push(s.up.get('bench').mark)
  await Promise.all([assert.rejects(last), s.closeAll()])
  assert.deepEqual([marks.map((m) => marked(m).length), s.all.size], [[0, 0, 0, 0], 0])
})

test('a helper is without the server its parent turned off', async () => {
  process.env.DSH_HOME = dir
  writeFileSync(offFile, JSON.stringify({ top: ['bench'] }))
  const shown = [], ends = [], top = { id: 'top', header: {} }, mid = { id: 'mid', header: { origin: 'subagent', parentSession: 'top' } }
  const agents = new Map([['top', { session: top }], ['mid', { session: mid }]])
  apply({ get: (k) => (k === 'agents' ? agents : undefined), effect: (f) => ends.push(f()), tools: { register: (t) => { shown.push(t); return () => {} } }, commands: { register() {} } }, { file })
  const as = (session) => shown[0].execute({ action: 'list' }, { agent: { session } }).then((v) => JSON.parse(v.text)[0].off === true)
  const low = { id: 'low', header: { origin: 'subagent', parentSession: 'mid' } }
  assert.deepEqual(await Promise.all([top, mid, low, { id: 'else', header: {} }, { id: 'branch', header: { parentSession: 'top' } }].map(as)), [true, true, true, false, false])
  for (const end of ends) end()
})

test('the model sees one tool with fixed words, and none while no server is declared', () => {
  process.env.DSH_HOME = dir
  const shown = [], commands = [], ends = []
  const ctx = { get: () => undefined, effect: (f) => ends.push(f()), tools: { register: (t) => { shown.push(t); return () => shown.splice(shown.indexOf(t), 1) } }, commands: { register: (c) => commands.push(c.name) } }
  apply(ctx, { file })
  assert.deepEqual([shown.map((t) => t.name), commands], [['mcp'], ['mcp-off', 'mcp-on']])
  assert.ok(!JSON.stringify([shown[0].description, shown[0].parameters]).includes('bench'), 'a server’s name in the opening breaks the cache when it changes')
  apply(ctx, { file: path.join(dir, 'none.json') })
  assert.equal(shown.length, 1)
  for (const end of ends) end()
})
