/**
 * office-context — the installed apps' own briefs, straight from the platform compiler.
 *
 * The problem this closes: the agent's persona used to name apps by hand — a paragraph about
 * `computers`, and nothing about whatever was installed last week. A list living in a prompt is a
 * list that can only be as current as the last person who remembered to edit it.
 *
 * Instead, every app declares `agent.context` in its app.json (a Markdown file it owns), and
 * `platform/manager/reconcile.py` compiles the ENABLED apps' briefs into one file,
 * `.generated/registry/agent-context.md`. This row registers that file as a system-prompt section
 * that is read again WHENEVER THE COMPILER REWRITES IT — so `./dgo apps enable <id>` (which re-renders
 * it) changes the agent's prompt within a minute: no restart, no rebuild, no hand-maintained list.
 * Disable an app and its brief leaves with it.
 *
 * Two properties are deliberate and load-bearing:
 *
 *   * a missing or unreadable file contributes NOTHING and never throws (empty section text is
 *     dropped by the prompt renderer). An agent whose brief cannot be read loses the brief, not
 *     its session — and the log line below is the only place that failure is visible, because an
 *     absent section is otherwise completely silent;
 *   * `interpolate: false`. A brief is DATA written by app authors, and the harness's variable
 *     interpolation is strict: one stray `{{…}}` in a brief (an n8n expression is the obvious way
 *     in) would throw on every turn and kill the session.
 *
 * An INDEX, not the briefs (EXU-64, the decision of context/dgo/azaria-context-architecture.md §5,
 * DGO-647: "App briefs become an index plus on-demand reading"). The whole briefs grew to 99,903
 * characters — 22 apps, every «Traps» section of every one — and with them the system message to
 * 109,036. On the office's local model (a 32k window) the harness then had room for ONE answer
 * token: Azaria answered «ה» and stopped at max-tokens, after reading for 17 minutes; on a cloud
 * model it is the same prompt paid on every turn. So the section is now one line per app — what it
 * is for, where it answers, and where its brief is — and the agent READS the brief of the app a task
 * touches. The index is built from the compiler's structured twin (`agent-context.json`); when that
 * cannot be read the whole briefs are given, as before, so nothing is ever lost. `mode: 'full'`
 * keeps the old behaviour on purpose.
 *
 * One row, one file, one section — and a preset may hold more than one row (DGO-3117: Azaria starts with
 * the office's memory index as Claude does, so a second row reads MEMORY.md whole). A row names its own
 * section (`config.section`, always `bina:<name>`: a name outside the namespace is refused and the row
 * registers nothing, so it can never shadow a harness section or the first row) and its `config.order`;
 * a relative `config.path` is read from the office checkout ($DSH_OFFICE_ROOT); `config.lead` is a line
 * put before the file's text, verbatim (where the files an index names live).
 */
import { readFileSync, existsSync, statSync } from 'node:fs'
import { stat } from 'node:fs/promises'
import { isAbsolute } from 'node:path'

export const name = '@bina/dsh-office-context'
export const inject = ['systemPrompt']

/** Namespaced, so it can never shadow a harness-owned section (deployment:persona-*, harness:identity). */
const SECTION_NAME = 'bina:office-context'
/** After the identity (0), before every tool's instructions (1000). */
const SECTION_ORDER = 400
/** The compiler's output, relative to the office checkout. */
const RELATIVE_PATH = '.generated/registry/agent-context.md'

/**
 * The brief to read: an explicit `config.path`, else `$DSH_OFFICE_ROOT/.generated/registry/…`.
 * Trailing slashes are stripped but whitespace is NOT: this deployment's directory name ends in a
 * space, and `DSH_OFFICE_ROOT` carries it.
 */
function resolvePath(config) {
  const root = process.env.DSH_OFFICE_ROOT
  if (typeof config.path === 'string' && config.path.length > 0) {
    return isAbsolute(config.path) || !root ? config.path : `${root.replace(/\/+$/, '')}/${config.path}`
  }
  return root ? `${root.replace(/\/+$/, '')}/${RELATIVE_PATH}` : undefined
}

/** A row's own section name: `bina:<name>`, or the default when it names none. A row that names one names its
 *  OWN: the default's name, a name outside the namespace or not a word is refused (undefined). */
export function sectionOf(config = {}) {
  if (config.section === undefined) return SECTION_NAME
  const s = config.section
  return typeof s === 'string' && s !== SECTION_NAME && /^bina:[a-z0-9][a-z0-9-]*$/.test(s) ? s : undefined
}

/** An index's lines whose link names a file listed in `skip` (a file of names, one per line, `#` comments),
 *  dropped (DGO-3932): the office's memory is Claude's, and some of its notes are about Claude Code on Windows
 *  (Windows git, the Bash tool's quoting, a share's exec bit) — wrong for an agent in a container, and paid in
 *  every session. The memory itself is never changed; a skip file that cannot be read drops nothing. */
export function skipLines(body, skipFile) {
  if (!skipFile) return body
  let names
  try {
    names = new Set(readFileSync(skipFile, 'utf8').split('\n')
      .map((l) => l.replace(/#.*/, '').trim()).filter(Boolean))
  } catch {
    return body
  }
  if (!names.size) return body
  return String(body).split('\n').filter((line) => {
    const m = line.match(/\]\(([^)\s]+)\)/)
    return !(m && names.has(m[1]))
  }).join('\n')
}

/** The checkout the brief paths are relative to: the file's own `.generated/registry/` parent. */
const rootOf = (file) => file.replace(/\/?\.generated\/registry\/[^/]*$/, '') || '.'

/** The section's text per file (and mode), shared by every session's instance of this row: see `apply`. */
const rendered = new Map()

/** What an app is FOR, in one line: the first sentence of the brief's first paragraph of prose (the
 *  briefs wrap at ~100 columns, so a line is not a sentence), without emphasis, cut at a word. */
export function purposeOf(brief, max = 180) {
  const para = []
  for (const raw of String(brief || '').split('\n')) {
    const line = raw.trim()
    if (!line) { if (para.length) break; continue }
    if (/^(#|<!--|\||```|>|-{3,}|[-*] )/.test(line)) { if (para.length) break; continue }
    para.push(line)
  }
  // a brief that opens with its own label («What it is FOR:») says what it is for right after it
  const plain = para.join(' ').replace(/\*\*/g, '').replace(/\s+/g, ' ').trim().replace(/^What it is for[.:]\s*/i, '')
  const end = plain.search(/[.!?](\s|$)/)
  const first = end > 0 ? plain.slice(0, end + 1) : plain
  if (first.length <= max) return first
  const cut = first.slice(0, max)
  return `${cut.slice(0, Math.max(cut.lastIndexOf(' '), max - 30))}…`
}

/** Where an app's brief lives, relative to the checkout (apps/ or platform-base/). */
function briefPath(root, app) {
  const file = app.file || 'AGENT.md'
  for (const base of ['apps', 'platform-base']) {
    if (existsSync(`${root}/${base}/${app.id}/${file}`)) return `${base}/${app.id}/${file}`
  }
  return `apps/${app.id}/${file}`
}

/** The index: the rules every app shares once, then one line per installed app. Deterministic, so the
 *  prompt prefix stays byte-identical between turns (the cache, principle 7). */
export function renderIndex(doc, root) {
  const apps = Array.isArray(doc && doc.apps) ? doc.apps : []
  const lines = [
    '# יישומי הלשכה — מה מותקן (אינדקס)',
    '',
    'The apps installed in this office, compiled from app.json + platform.state.yaml: an app that is not',
    'listed here is NOT installed — do not invent it. Each line says what the app is for and where it',
    'answers. Its brief (vocabulary, ops, traps) is a file: READ IT with the `read` tool before you',
    'operate that app, and only for the apps the task touches.',
    '',
    'How every app is used: call its ops over HTTP at its endpoint on `traefik-network`;',
    '`GET <endpoint>/manifest` is the live contract (when a brief and `/manifest` disagree, `/manifest`',
    'is right); accounts live in `connections` (`http://connections:8990`); never reach into another',
    "app's volume, database or files; a machine outside the platform goes through `computers`; a",
    'secret through the account the app already holds — never ask the owner to paste a key.',
    '',
    `${apps.length} app(s):`,
  ]
  for (const app of apps) {
    const ifaces = [...new Set((app.capabilities || []).map((c) => c && c.interface).filter(Boolean))]
    const where = app.endpoint ? ` · \`${app.endpoint}\`${ifaces.length ? ` (${ifaces.join(', ')})` : ''}` : ''
    const what = purposeOf(app.brief)
    lines.push(`- **${app.title || app.id}** \`${app.id}\`${where}${what ? ` — ${what}` : ''} · brief: \`${briefPath(root, app)}\``)
  }
  // which office and machine the agent runs on (DGO-3636, msg 5735: «המחשב הלבן זה המחשב שאתה רץ עליו»): the
  // compiler's own words, as they are — the names people call this machine are said there, never derived here
  const here = doc && doc.where && typeof doc.where === 'object' ? doc.where.text : undefined
  if (typeof here === 'string' && here.length > 0) lines.push('', here)
  return `${lines.join('\n')}\n`
}

/** The office's language: `active` of the compiler's `.generated/registry/locale.json`, else its `default`, else he. */
export function officeLanguage(root) {
  try {
    const doc = JSON.parse(readFileSync(`${String(root || '.').replace(/\/+$/, '')}/.generated/registry/locale.json`, 'utf8'))
    for (const code of [doc && doc.active, doc && doc.default]) if (typeof code === 'string' && /^[a-z]{2}$/.test(code)) return code
  } catch { /* no compiled locale: the office's own default below */ }
  return 'he'
}

/** The sections a main row keeps beside its own: plan mode's policy (empty unless the session is in plan mode). */
const MAIN_KEEPS = ['plan:policy']

/**
 * `mode: 'main'` (DGO-3962): the ONE main file of the agent's context, in the office's language. `config.path`
 * names it with `{lang}` (`apps/azaria/context/azaria.{lang}.md`), read again when the office's language or the
 * file changes. The row then owns the system message: every other section (the harness's identity and tool notes,
 * a deployment persona) and every runtime-context turn is dropped at assembly, so a session opens with this file
 * alone — what the rest of the office holds is read on demand from the file's own index. `{{model}}` and
 * `{{provider}}` are the file's only variables (the gate, G144, refuses any other: one would fail every turn).
 */
function applyMain(ctx, config, name, order, report) {
  const root = (process.env.DSH_OFFICE_ROOT || '').replace(/\/+$/, '')
  const pattern = typeof config.path === 'string' ? config.path : ''
  if (!pattern.includes('{lang}')) {
    report(`${name}: a main row names its file with {lang} (got ${JSON.stringify(pattern)}) — this row adds nothing`)
    return
  }
  const keeps = new Set([name, ...(Array.isArray(config.keep) ? config.keep : MAIN_KEEPS)])
  const fileOf = (lang) => {
    const p = pattern.replace('{lang}', lang)
    return isAbsolute(p) || !root ? p : `${root}/${p}`
  }
  const state = { key: '', text: '', looked: 0 }
  const read = () => {
    const lang = officeLanguage(root)
    const file = fileOf(lang)
    let mtime = -1
    try { mtime = statSync(file).mtimeMs } catch { /* reported below */ }
    const key = `${file}|${mtime}`
    if (key === state.key) return state.text
    try {
      const body = readFileSync(file, 'utf8')
      state.text = body
      state.key = key   // only a read that worked is remembered: a failed one is tried again at the next look
      report(`${name}: the main file, ${Buffer.byteLength(body)} bytes, ${lang}, from ${file}`)
    } catch (error) {
      report(`${name}: cannot read the main file ${file} (${error?.code ?? error?.message}) — the last text is kept`)
    }
    return state.text
  }
  const text = () => {
    if (Date.now() - state.looked >= (config.recheckMs ?? 60_000)) { state.looked = Date.now(); read() }
    return state.text
  }
  text()
  const section = { name, order, text }
  ctx.effect(() => ctx.systemPrompt.section(section), 'office-context.main()')
  const own = (context) => {
    try { return ctx.systemPrompt.layers.merge(context?.scope, (l) => l.sections).get(name) === section } catch { return false }
  }
  const contexts = (context) => {
    try { return ctx.systemPrompt.layers.merge(context?.scope, (l) => l.contexts) } catch { return undefined }
  }
  // A delegated child: the harness's own tree says so (`subagents.namesOf`); when it cannot tell (the root is gone),
  // the child is kept as one — never stripped. Without that service, the identity's own words («You are a subagent»).
  const child = (context) => {
    if (context?.agent !== undefined) {
      try {
        const names = (typeof ctx.get === 'function' ? ctx.get('subagents') : undefined)?.namesOf?.(context.agent)   // optional, as the harness reads it
        if (names) return names.parent !== undefined
      } catch { return true }
    }
    const identity = contexts(context)?.get('subagent:identity')
    return /^You are a subagent\b/.test(identity === undefined ? '' : textOf(unwrapped(identity.text), context))
  }
  // The waterfall runs after every section and context is collected: what this row does not keep leaves here.
  // `prepend`, and registered after the harness's own (a preset row loads with its session): this listener is the
  // outermost, so one that adds a context after `next()` (working-directory does) adds it before this one filters.
  ctx.on('system-prompt/assemble', async (_assembly, context, next) => {
    const assembly = await next()
    if (!state.text) return assembly   // an unreadable main file never leaves the agent with no prompt at all
    if (child(context) || isSubagent(assembly)) return assembly   // a delegated child keeps its own contract
    return { ...assembly, sections: assembly.sections.filter((s) => keeps.has(s.name)), contexts: [] }
  }, { prepend: true })
  // The harness puts back every context marked `required` when a request is admitted (dsh-system-prompt
  // `refreshContext`), whatever the waterfall did: the working directory and the agent's identity came back as an
  // English turn of their own, re-read from their providers. Neither can be shadowed by name — the identity is
  // registered in this very scope (the delegation row), where a second registration throws — so this row wraps the
  // provider that serves each name: '' for this preset's own root session (the main file says where it runs and
  // who it is), the harness's own text for everyone else — a delegated child, another preset, a row with no file.
  // Rows that share a provider (working-directory is one for the whole process) stack, each at most once; a row that
  // goes puts the text back only while it is still the top, and below another row it passes everything through.
  const token = Symbol(name)
  const wrapped = new Map()   // provider → this row's wrapper
  const mute = (context) => {
    const providers = contexts(context)
    if (!providers) return
    for (const cname of RUNTIME_MUTED) {
      const provider = providers.get(cname)
      if (!provider || wrapsOf(provider.text).has(token)) continue
      const original = provider.text
      const wrapper = (c) => {
        const said = textOf(original, c)
        return !state.text || !own(c) || child(c) ? said : ''
      }
      wrapper[kWrap] = { original, rows: new Set([...wrapsOf(original), token]) }
      provider.text = wrapper
      wrapped.set(provider, wrapper)
    }
  }
  ctx.effect(() => () => {
    state.text = ''   // a wrapper left under another row's passes everything through from now on
    for (const [provider, wrapper] of wrapped) if (provider.text === wrapper) provider.text = wrapper[kWrap].original
    wrapped.clear()
  }, 'office-context.unmute()')
  ctx.on('system-prompt/assemble', async (_assembly, context, next) => { mute(context); return next() }, { prepend: true })
}

/** The required runtime contexts a main row empties for its own root session. */
const RUNTIME_MUTED = ['working-directory:current', 'subagent:identity']

/** Marks a main row's wrapper of a runtime context's text: what it wrapped, and every row in its stack. */
const kWrap = Symbol('office-context.wrap')
const wrapsOf = (text) => (typeof text === 'function' && text[kWrap] ? text[kWrap].rows : new Set())
/** A provider's text under every main row's wrapper: what the harness registered. */
function unwrapped(text) {
  while (typeof text === 'function' && text[kWrap]) text = text[kWrap].original
  return text
}

/** A context provider's text as the harness resolves it (`resolveContext`); '' when it has none or throws. */
function textOf(text, context) {
  try { return String((typeof text === 'function' ? text(context) : text) ?? '') } catch { return '' }
}

/** A delegated child's assembly: the harness says so in its identity context (dsh-tool-subagent-control). The
 *  preset's scope is its children's parent scope too, so this row's listener sees their assemblies as well. */
export function isSubagent(assembly) {
  return (assembly.contexts || []).some((c) => c && c.name === 'subagent:identity'
    && /^You are a subagent\b/.test(String(c.text || '')))
}

export function apply(ctx, config = {}) {
  const file = resolvePath(config)
  const full = config.mode === 'full'
  const name = sectionOf(config)
  const lead = typeof config.lead === 'string' && config.lead.length > 0 ? `${config.lead}\n\n` : ''
  let reported = ''

  // Log only when the READING CHANGES — every turn would flood the container log, and a silent
  // path failure is exactly the state this line exists to make visible.
  const report = (line) => {
    if (line === reported) return
    reported = line
    process.stderr.write(`office-context: ${line}\n`)
  }

  if (name === undefined) {
    report(`section ${JSON.stringify(String(config.section))} refused: a row names its own section, bina:<name> — this row adds nothing`)
    return
  }
  const order = config.order === undefined ? SECTION_ORDER : Number(config.order)
  if (!Number.isFinite(order)) {
    report(`${name}: order ${JSON.stringify(String(config.order))} is not a number — this row adds nothing`)
    return
  }
  if (config.mode === 'main') return applyMain(ctx, config, name, order, report)

  const read = () => {
    if (file === undefined) {
      report('no path: DSH_OFFICE_ROOT is unset and no config.path was given — section stays empty')
      return ''
    }
    if (!full) {
      const twin = file.replace(/\.md$/, '.json')
      try {
        const doc = JSON.parse(readFileSync(twin, 'utf8'))
        const body = renderIndex(doc, rootOf(file))
        const count = Array.isArray(doc && doc.apps) ? doc.apps.length : 0   // not its lines: `where` has some too
        report(`${name}: an index of ${count} app(s), ${body.length} characters, from ${twin}`)
        return lead + body
      } catch (error) {
        report(`${name}: no index (${twin}: ${error?.code ?? error?.message}) — the whole briefs instead`)
      }
    }
    try {
      const whole = readFileSync(file, 'utf8')
      const skip = typeof config.skip === 'string' && config.skip ? resolvePath({ path: config.skip }) : undefined
      const body = skipLines(whole, skip)
      report(`${name}: ${body.length} bytes from ${file}${body.length !== whole.length ? ` (${whole.length - body.length} skipped by ${skip})` : ''}`)
      return body.length ? lead + body : ''
    } catch (error) {
      report(`${name}: cannot read ${file} (${error?.code ?? error?.message}) — section stays empty`)
      return ''
    }
  }

  // Rendered once, at boot, and again only when the compiler rewrites its files: their dates are looked at
  // asynchronously, at most once a minute, while the turn that asked already has its text (DGO-2758). On the
  // HP a render is ~75 synchronous reads on the C: mount — 0.1 s on a good minute, the whole event loop held
  // on a bad one — and it ran on every prompt assembly; one I/O error in it changed a brief's path, so the
  // system prompt itself changed between two turns of the owner's conversation (8,997 → 8,979 characters).
  // A re-read that finds nothing keeps the last text: an unreadable disk never empties the section.
  // ONE render for every conversation: the preset's plugins are built anew for each new session, so a render kept
  // per instance was paid again by the first turn of every new conversation (~210 ms of the harness's one thread,
  // CPU profile 2026-11-30) — it is kept per file, in this module.
  const recheckMs = config.recheckMs ?? 60_000
  const dateOf = async () => (await Promise.all([file.replace(/\.md$/, '.json'), file]
    .map((f) => stat(f).then((s) => s.mtimeMs, () => -1)))).join('|')
  const key = `${file}|${full ? 'full' : 'index'}|${lead}`
  const text = () => {
    let r = rendered.get(key)
    if (r === undefined) {
      rendered.set(key, r = { kept: read(), date: '', looked: Date.now() })
      if (file !== undefined) void dateOf().then((d) => { r.date = d })
    } else if (file !== undefined && Date.now() - r.looked >= recheckMs) {
      r.looked = Date.now()
      void dateOf().then((d) => {
        if (d === r.date) return
        r.date = d
        r.kept = read() || r.kept
      })
    }
    return r.kept
  }
  text()

  ctx.effect(() => ctx.systemPrompt.section({
    name,
    order,
    interpolate: false,
    text,
  }), 'office-context.section()')
}
