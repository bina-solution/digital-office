// office-context — the section is an index of the installed apps, built from the compiler's structured
// twin, and falls back to the whole briefs when the twin cannot be read (EXU-64).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { apply, purposeOf, renderIndex } from '../lib/index.js'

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
        { id: 'bina-ds', title: 'עזריה', file: 'AGENT.md', endpoint: 'http://bina-ds:3081',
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
  assert.match(text, /- \*\*עזריה\*\* `bina-ds` · `http:\/\/bina-ds:3081` \(agent\.v1\) — The office's AI: a Hebrew agent harness\. · brief: `apps\/bina-ds\/AGENT\.md`/)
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
  s.text(); await new Promise((r) => setTimeout(r, 30))   // …and a rewritten file is the next text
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
