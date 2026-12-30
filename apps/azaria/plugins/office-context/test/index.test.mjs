// office-context — the section is an index of the installed apps, built from the compiler's structured
// twin, and falls back to the whole briefs when the twin cannot be read (EXU-64).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { apply, purposeOf, renderIndex, skipLines } from '../lib/index.js'

const BRIEF = '# Operating «עזריה»\n\n<!-- a comment -->\nThe office\'s **AI**: a Hebrew agent harness.\n\n## Traps\n- a long trap the index must not carry\n'

function office({ json = true } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'office-context-'))
  mkdirSync(join(root, '.generated/registry'), { recursive: true })
  mkdirSync(join(root, 'platform-base/drive'), { recursive: true })
  writeFileSync(join(root, 'platform-base/drive/AGENT.md'), 'x')
  writeFileSync(join(root, '.generated/registry/agent-context.md'), `# whole briefs\n${BRIEF}`)
  if (json) {
    writeFileSync(join(root, '.generated/registry/agent-context.json'), JSON.stringify({
      apps: [
        { id: 'azaria', title: 'עזריה', file: 'AGENT.md', endpoint: 'http://azaria:3081',
          capabilities: [{ interface: 'agent.v1' }, { interface: 'agent.v1' }], brief: BRIEF },
        { id: 'drive', title: 'קבצים', file: 'AGENT.md', capabilities: [], brief: '' },
      ],
    }))
  }
  return root
}

function section(root, config = {}) {
  let registered
  const ctx = { effect: (fn) => fn(), systemPrompt: { section: (s) => { registered = s } } }
  apply(ctx, { path: join(root, '.generated/registry/agent-context.md'), ...config })
  return registered
}

test('the purpose is the first line of prose, without emphasis', () => {
  assert.equal(purposeOf(BRIEF), "The office's AI: a Hebrew agent harness.")
  assert.equal(purposeOf(''), '')
  const long = purposeOf(`${'word '.repeat(60)}`, 50)
  assert.ok(long.endsWith('…') && long.length <= 51, long)
})

test('the section is an index: one line per app, its address, and where its brief is', () => {
  const root = office()
  const s = section(root)
  assert.equal(s.interpolate, false)
  const text = s.text()
  assert.match(text, /2 app\(s\):/)
  assert.match(text, /- \*\*עזריה\*\* `azaria` · `http:\/\/azaria:3081` \(agent\.v1\) — The office's AI: a Hebrew agent harness\. · brief: `apps\/azaria\/AGENT\.md`/)
  assert.match(text, /- \*\*קבצים\*\* `drive` · brief: `platform-base\/drive\/AGENT\.md`/)
  assert.doesNotMatch(text, /a long trap the index must not carry/)
  assert.equal(text, s.text(), 'the same file renders the same bytes (a stable prompt prefix)')
})

test('without the structured twin, the whole briefs are given, as before', () => {
  const text = section(office({ json: false })).text()
  assert.match(text, /^# whole briefs/)
  assert.match(text, /a long trap the index must not carry/)
})

test("mode 'full' keeps the whole briefs on purpose", () => {
  assert.match(section(office(), { mode: 'full' }).text(), /a long trap the index must not carry/)
})

test('the section is read once, and again only when the compiler rewrites its file (DGO-2758)', async () => {
  const root = office()
  const twin = join(root, '.generated/registry/agent-context.json')
  const s = section(root, { recheckMs: 0 })
  const first = s.text()
  rmSync(twin)                                       // a disk that reads nothing keeps the last text…
  rmSync(join(root, '.generated/registry/agent-context.md'))
  s.text(); await new Promise((r) => setTimeout(r, 30))
  assert.equal(s.text(), first)
  writeFileSync(twin, JSON.stringify({ apps: [{ id: 'mail', title: 'דואר', brief: 'Mail.' }] }))
  // …and a rewritten file is the next text (read in the background: waited for, not timed)
  for (let i = 0; i < 1000 && !s.text().includes('`mail`'); i++) await new Promise((r) => setTimeout(r, 30))
  assert.match(s.text(), /1 app\(s\):[\s\S]*`mail`/)
})

test('a new session reuses the render: the first turn of a new conversation reads nothing (DGO-2758)', () => {
  const root = office()
  const first = section(root).text()
  rmSync(join(root, '.generated/registry/agent-context.json'))   // a second session's row, with nothing left to read
  rmSync(join(root, '.generated/registry/agent-context.md'))
  assert.equal(section(root).text(), first)
})

test('the live registry renders: every app has a line', () => {
  const doc = { apps: [{ id: 'a', title: 'א', brief: 'Does A.' }] }
  assert.equal(renderIndex(doc, '/nowhere').split('\n- ').length - 1, 1)
})

// DGO-3636 (msg 5735: «המחשב הלבן זה המחשב שאתה רץ עליו»): the index says which office and machine the agent runs on —
// the compiler's own words (agent-context.json `where.text`), carried as they are, after the apps.
test('the index ends with where the agent runs, as the compiler wrote it', () => {
  const where = { office: 'hp-laptop', herd_office: 'white-laptop', names: ['המחשב הלבן', 'HP'],
    text: '## איפה אתה רץ — where you run\n\n- This office\'s herd id is `hp-laptop`.\n- The names people call this machine: המחשב הלבן · HP' }
  const text = renderIndex({ apps: [{ id: 'a', title: 'א', brief: 'Does A.' }], where }, '/nowhere')
  assert.ok(text.endsWith(`- **א** \`a\` — Does A. · brief: \`apps/a/AGENT.md\`\n\n${where.text}\n`), text)
  // a twin compiled before it, or one whose `where` carries no text, renders as it did
  const before = renderIndex({ apps: [] }, '/nowhere')
  for (const odd of [undefined, null, {}, { text: 7 }, { text: '' }, 'text']) {
    assert.equal(renderIndex({ apps: [], where: odd }, '/nowhere'), before, JSON.stringify(odd))
  }
})

// DGO-3117: a second row gives Azaria the office's memory index whole, as Claude starts with it.
const MEMORY = '- [The office moved](office-moved.md) — the checkout is /home/x/MyDGO now\n- [Gates](gates.md) — one at a time\n'

function memory() {
  const root = office()
  mkdirSync(join(root, 'context/private/memory'), { recursive: true })
  writeFileSync(join(root, 'context/private/memory/MEMORY.md'), MEMORY)
  return root
}

test('two rows, two sections: the index and the memory side by side, neither shadowing the other', () => {
  const root = memory()
  const apps = section(root)
  const mem = section(root, { path: join(root, 'context/private/memory/MEMORY.md'), mode: 'full',
    section: 'bina:office-memory', order: 410, lead: 'The memory index; its files are in context/private/memory/.' })
  assert.equal(apps.name, 'bina:office-context')
  assert.equal(apps.order, 400)
  assert.equal(mem.name, 'bina:office-memory')
  assert.equal(mem.order, 410)
  assert.equal(mem.interpolate, false)
  assert.equal(mem.text(), `The memory index; its files are in context/private/memory/.\n\n${MEMORY}`)
  assert.match(apps.text(), /2 app\(s\):/)
})

test('a relative path is read from the office checkout', () => {
  const root = memory()
  const was = process.env.DSH_OFFICE_ROOT
  process.env.DSH_OFFICE_ROOT = `${root}/`
  try {
    let registered
    const ctx = { effect: (fn) => fn(), systemPrompt: { section: (s) => { registered = s } } }
    apply(ctx, { path: 'context/private/memory/MEMORY.md', mode: 'full', section: 'bina:office-memory-rel' })
    assert.equal(registered.text(), MEMORY)
  } finally {
    if (was === undefined) delete process.env.DSH_OFFICE_ROOT; else process.env.DSH_OFFICE_ROOT = was
  }
})

test("a row that names a section names its own: outside bina:, the default's name or not a word is refused", () => {
  const bad = ['deployment:persona-x', 'harness:identity', 'bina:', 'bina:Has Space', 7, 'bina:office-context']
  for (const section of bad) {
    let registered = 'none'
    const ctx = { effect: (fn) => fn(), systemPrompt: { section: (s) => { registered = s } } }
    apply(ctx, { path: join(memory(), 'context/private/memory/MEMORY.md'), mode: 'full', section })
    assert.equal(registered, 'none', String(section))
  }
})

test('an order is a number, written as one or as a string; anything else adds nothing', () => {
  const root = memory()
  const path = join(root, 'context/private/memory/MEMORY.md')
  assert.equal(section(root, { path, mode: 'full', section: 'bina:office-memory-o1', order: '410' }).order, 410)
  assert.equal(section(root, { path, mode: 'full', section: 'bina:office-memory-o2', order: 'soon' }), undefined)
})

test('the lead comes before the index too, not only before a whole file', () => {
  const text = section(office(), { section: 'bina:office-context-led', lead: 'Read the brief first.' }).text()
  assert.match(text, /^Read the brief first\.\n\n# /)
})

test('an absolute path stays as given, the platform\'s own kind included', () => {
  const was = process.env.DSH_OFFICE_ROOT
  process.env.DSH_OFFICE_ROOT = '/office'
  try {
    let registered
    const ctx = { effect: (fn) => fn(), systemPrompt: { section: (s) => { registered = s } } }
    const abs = join(memory(), 'context/private/memory/MEMORY.md')   // C:\… on Windows, /tmp/… elsewhere
    apply(ctx, { path: abs, mode: 'full', section: 'bina:office-memory-abs' })
    assert.equal(registered.text(), MEMORY)
  } finally {
    if (was === undefined) delete process.env.DSH_OFFICE_ROOT; else process.env.DSH_OFFICE_ROOT = was
  }
})

test('a memory that is not there gives an empty section, never a throw', () => {
  const s = section(office(), { path: '/nowhere/MEMORY.md', mode: 'full', section: 'bina:office-memory-none',
    lead: 'never alone' })
  assert.equal(s.text(), '')
})

test('what an agent loads at start, counted: the entry file and one file per row (DGO-3117)', (t) => {
  // The office's own entry file as the harness gives it (cap 64 KB, adapter/server.mjs), and one section per row:
  // files and bytes, so a change that grows what every turn carries shows here first. The rows read this test's
  // fixture office; the office's real numbers are the log line each row writes at start («… bytes from …»).
  const agentsMd = fileURLToPath(new URL('../../../../../AGENTS.md', import.meta.url))   // the checkout's root
  if (!existsSync(agentsMd)) return t.skip('no checkout around this copy of the plugin (an image), no AGENTS.md')
  const root = memory()
  const parts = [
    ['AGENTS.md', readFileSync(agentsMd, 'utf8')],
    ['the apps index (fixture)', section(root).text()],
    ['the memory index (fixture)', section(root, { path: join(root, 'context/private/memory/MEMORY.md'), mode: 'full',
      section: 'bina:office-memory-count' }).text()],
  ]
  const bytes = parts.map(([, text]) => Buffer.byteLength(text))
  t.diagnostic(`start context: ${parts.length} files, ${bytes.reduce((a, b) => a + b, 0)} bytes`
    + ` (${parts.map(([n], i) => `${n} ${bytes[i]}`).join(', ')})`)
  assert.equal(parts.filter(([, text]) => text.length > 0).length, 3, 'each of the three is loaded')
  assert.ok(bytes[0] <= 64 * 1024, `AGENTS.md is ${bytes[0]} bytes, over the harness's 64 KB cap: it is cut`)
})

test('a skip file drops the index lines whose note it names, and nothing else (DGO-3932)', () => {
  const dir = mkdtempSync(join(tmpdir(), 'office-context-skip-'))
  try {
    const skip = join(dir, 'skip.txt')
    writeFileSync(skip, '# a comment\nwindows-git.md   # trailing comment\n\n')
    const body = 'head\n- [Git on Windows](windows-git.md) — never inside WSL\n- [DNS after boot](dns.md) — restart cures\n'
    assert.equal(skipLines(body, skip), 'head\n- [DNS after boot](dns.md) — restart cures\n')
    assert.equal(skipLines(body, undefined), body)                       // no skip: the file as it is
    assert.equal(skipLines(body, join(dir, 'missing.txt')), body)        // unreadable: drops nothing
    writeFileSync(skip, '# only comments\n')
    assert.equal(skipLines(body, skip), body)                            // an empty list drops nothing
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

// ── mode 'main' (DGO-3962): one main file per language, and the system message is that file alone ──
function mainOffice(active = 'he') {
  const root = mkdtempSync(join(tmpdir(), 'office-main-'))
  mkdirSync(join(root, '.generated/registry'), { recursive: true })
  mkdirSync(join(root, 'ctx'), { recursive: true })
  writeFileSync(join(root, '.generated/registry/locale.json'), JSON.stringify({ active, default: 'he' }))
  writeFileSync(join(root, 'ctx/main.he.md'), 'אתה עזריה, על {{model}}.\n')
  writeFileSync(join(root, 'ctx/main.en.md'), 'You are Azaria, on {{model}}.\n')
  return root
}

function mainRow(root, config = {}, contexts = {}, extra = {}) {
  let registered
  const listeners = [], disposers = []
  const sections = new Map(), providers = contexts instanceof Map ? contexts : new Map(Object.entries(contexts))
  const ctx = {
    ...extra,
    effect: (fn) => { const undo = fn(); if (typeof undo === 'function') disposers.push(undo) },
    on: (name, fn) => { if (name === 'system-prompt/assemble') listeners.push(fn) },
    systemPrompt: {
      section: (s) => { registered = s; sections.set(s.name, s); return () => sections.delete(s.name) },
      // the harness's registry, as a main row reads it: one view per request scope, nearest registration winning
      layers: { merge: (scope, pick) => new Map(pick(scope === 'other' ? { sections: new Map(), contexts: providers } : { sections, contexts: providers })) },
    },
  }
  const before = process.env.DSH_OFFICE_ROOT
  process.env.DSH_OFFICE_ROOT = root
  try { apply(ctx, { section: 'bina:main', mode: 'main', order: 0, path: 'ctx/main.{lang}.md', ...config }) }
  finally { if (before === undefined) delete process.env.DSH_OFFICE_ROOT; else process.env.DSH_OFFICE_ROOT = before }
  // `prepend` listeners: the last registered is the outermost, as the harness's waterfall runs them
  const waterfall = listeners.length === 0 ? undefined : (assembly, context, next) => {
    const run = (i) => (i < 0 ? next() : listeners[i](assembly, context, () => run(i - 1)))
    return run(listeners.length - 1)
  }
  const dispose = () => { for (const undo of disposers.reverse()) undo() }
  return { registered, waterfall, providers, dispose }
}

const ASSEMBLY = () => ({
  sections: [{ name: 'harness:identity', text: 'You are an AI agent powered by DeepSeek Harness.' },
    { name: 'bina:main', text: 'x' }, { name: 'plan:policy', text: '' }, { name: 'tool:bash', text: 'Check the exit code' },
    { name: 'deployment:persona-prefix', text: 'a persona' }],
  contexts: [{ name: 'working-directory:current', text: 'Current working directory: "/x".' }],
  variables: {},
})

test("main: the file is the office's language, its {{model}} left for the harness to fill", () => {
  assert.equal(mainRow(mainOffice('he')).registered.text(), 'אתה עזריה, על {{model}}.\n')
  assert.equal(mainRow(mainOffice('en')).registered.text(), 'You are Azaria, on {{model}}.\n')
  const s = mainRow(mainOffice('he')).registered
  assert.equal(s.name, 'bina:main')
  assert.notEqual(s.interpolate, false, 'the main file is interpolated: {{model}} is its one variable')
})

test('main: the system message is the main file alone (plan mode kept), and no context turn is left', async () => {
  const { waterfall } = mainRow(mainOffice('he'))
  const out = await waterfall(ASSEMBLY(), {}, async () => ASSEMBLY())
  assert.deepEqual(out.sections.map((s) => s.name), ['bina:main', 'plan:policy'])
  assert.deepEqual(out.contexts, [])
})

test("main: a delegated child keeps its own contract — the filter leaves a subagent's assembly as it is", async () => {
  const { waterfall } = mainRow(mainOffice('he'))
  const child = () => ({ ...ASSEMBLY(), contexts: [{ name: 'subagent:identity', text: 'You are a subagent delegated by agent "lead".' }] })
  const out = await waterfall(child(), {}, async () => child())
  assert.equal(out.sections.length, 5)
  assert.equal(out.contexts.length, 1)
  const root = () => ({ ...ASSEMBLY(), contexts: [{ name: 'subagent:identity', text: 'You are the root agent. Your name is "lead".' }] })
  assert.deepEqual((await waterfall(root(), {}, async () => root())).contexts, [])
})

test('main: an unreadable main file never leaves the agent with no prompt — nothing is dropped', async () => {
  const root = mainOffice('he')
  rmSync(join(root, 'ctx/main.he.md'))
  const { registered, waterfall } = mainRow(root)
  assert.equal(registered.text(), '')
  const out = await waterfall(ASSEMBLY(), {}, async () => ASSEMBLY())
  assert.equal(out.sections.length, 5)
})

test('main: a path without {lang} registers nothing (one file per language, never one for all)', () => {
  const { registered, waterfall } = mainRow(mainOffice('he'), { path: 'ctx/main.he.md' })
  assert.equal(registered, undefined)
  assert.equal(waterfall, undefined)
})

test("main: the office's language falls back to the default, then to he", () => {
  const root = mainOffice('he')
  writeFileSync(join(root, '.generated/registry/locale.json'), JSON.stringify({ default: 'en' }))
  assert.equal(mainRow(root).registered.text(), 'You are Azaria, on {{model}}.\n')
  rmSync(join(root, '.generated/registry/locale.json'))
  assert.equal(mainRow(root).registered.text(), 'אתה עזריה, על {{model}}.\n')
})

test('main: the working directory and the identity, which the harness restores at admission, say nothing to the root session', async () => {
  const providers = {
    'working-directory:current': { name: 'working-directory:current', required: true, text: () => 'Current working directory: "/x".' },
    'subagent:identity': { name: 'subagent:identity', required: true, text: (c) => (c.child ? 'You are a subagent delegated by agent "lead".' : 'You are the root agent. Your name is "lead".') },
  }
  const row = mainRow(mainOffice('he'), {}, providers)
  await row.waterfall(ASSEMBLY(), {}, async () => ASSEMBLY())
  const wd = row.providers.get('working-directory:current'), id = row.providers.get('subagent:identity')
  assert.equal(wd.text({}), '', 'the root session: no working-directory turn')
  assert.equal(id.text({}), '', 'the root session: no identity turn')
  assert.equal(wd.text({ child: true }), 'Current working directory: "/x".', 'a delegated child keeps its directory')
  assert.match(id.text({ child: true }), /^You are a subagent/, 'and its identity')
  assert.equal(wd.text({ scope: 'other' }), 'Current working directory: "/x".', 'another preset is not this row\'s')
  await row.waterfall(ASSEMBLY(), {}, async () => ASSEMBLY())
  assert.equal(wd.text({}), '', 'wrapped once, not twice')
  row.dispose()
  assert.equal(wd.text({}), 'Current working directory: "/x".', 'the row gone, the harness\'s own text is back')
})

test('main: with no main file to read, the runtime contexts are the harness\'s own', async () => {
  const root = mainOffice('he')
  rmSync(join(root, 'ctx/main.he.md'))
  const row = mainRow(root, {}, { 'working-directory:current': { text: 'Current working directory: "/x".' } })
  await row.waterfall(ASSEMBLY(), {}, async () => ASSEMBLY())
  assert.equal(row.providers.get('working-directory:current').text({}), 'Current working directory: "/x".')
})

test('main: two rows on one provider stack once each, and either may go first without bringing the turn back', async () => {
  const WD = 'Current working directory: "/x".'
  const shared = new Map([['working-directory:current', { text: () => WD }]])
  const a = mainRow(mainOffice('he'), {}, shared), b = mainRow(mainOffice('he'), {}, shared)
  for (let i = 0; i < 3; i++) { await a.waterfall(ASSEMBLY(), {}, async () => ASSEMBLY()); await b.waterfall(ASSEMBLY(), {}, async () => ASSEMBLY()) }
  const wd = shared.get('working-directory:current')
  assert.equal(wd.text({}), '')
  a.dispose()
  await b.waterfall(ASSEMBLY(), {}, async () => ASSEMBLY())
  assert.equal(wd.text({}), '', 'the other row still empties its own root session')
  b.dispose()
  assert.equal(wd.text({}), WD, 'both gone: the harness\'s own text')
})

test("main: a child is the harness's to name — a sub-agent whose root has ended keeps everything", async () => {
  const WD = 'Current working directory: "/x".'
  const subagents = { namesOf: (agent) => { if (agent === 'orphan') throw new Error('UNAUTHORIZED'); return { self: agent, parent: agent === 'kid' ? 'lead' : undefined } } }
  const row = mainRow(mainOffice('he'), {}, { 'working-directory:current': { text: () => WD } }, { get: (n) => (n === 'subagents' ? subagents : undefined) })
  for (const agent of ['lead', 'kid', 'orphan']) {
    const out = await row.waterfall(ASSEMBLY(), { agent }, async () => ASSEMBLY())
    const wd = row.providers.get('working-directory:current').text({ agent })
    if (agent === 'lead') { assert.deepEqual(out.contexts, []); assert.equal(wd, '') }
    else { assert.equal(out.sections.length, 5, `${agent}: its sections kept`); assert.equal(wd, WD, `${agent}: its directory kept`) }
  }
})
