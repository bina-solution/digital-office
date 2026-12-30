/**
 * propose — «only plan» and «only propose» are held by the tools, not by the words alone (DGO-4611, requirement r13).
 *
 * A conversation in plan mode, and every conversation of Raphael (the guardian: he scans and proposes, Azaria carries
 * out), were told in their prompt not to change anything, and nothing stopped one that did. Here a call that changes the
 * office is refused in those two, and in the helpers they open; the refusal says what to do instead:
 *
 *   - the file tools that write (`write`, `edit`, `apply_patch`), except into a temporary folder;
 *   - a shell command that writes, deletes, moves, restarts, installs, commits or pushes;
 *   - a call to an MCP server (plugins/mcp-on-demand): what it does over there is not seen here, so none goes through.
 *
 * It is a fence against a slip, not a sandbox: a program that writes by itself is not seen here. Reading, searching,
 * the gates, `./dgo status`, opening a work item and commenting on it all go through — a proposal is made with them.
 *
 * The command is read word by word, once, never by one large expression: it runs inside the agent's own event loop.
 */
const WRITERS = new Set(['write', 'edit', 'apply_patch'])
const SHELLS = new Set(['bash', 'pwsh'])
const set = (words) => new Set(words.split(' '))

const GIT = set('add am checkout cherry-pick commit merge mv pull push rebase reset restore revert rm switch')
const DOCKER = set('build cp create kill pause prune restart rm rmi start stop unpause update')
const COMPOSE = set('build create down kill pull restart rm start stop unpause pause up')
const DGO = set('disable down enable install remove restart rollback run stop uninstall up update')
const SERVICE = set('disable enable reload restart start stop')
const PACKAGES = set('add ci i install remove uninstall upgrade update')
const KILLS = set('kill pkill killall reboot shutdown')
const FILES = set('chmod chown cp dd install ln mkdir mv rm rmdir shred tee touch truncate unlink')
const SHELL_NAMES = set('sh bash zsh dash ash')
const PLAIN_BEFORE = set('! { } if then else elif do while until time command builtin exec nohup env')
/** Options that take the next word, of the programs that run another one. */
const TAKES = { sudo: set('-u -g -h -p -C'), nice: set('-n'), timeout: set('-k -s'), xargs: set('-n -P -I -L -d -s -a'), ionice: set('-c -n') }

/** Is this path a temporary one? `temps`: the variables that hold one here (`d=$(mktemp -d)`); `cwd`: after `cd /tmp`. */
function temporary(path, { temps, cwd }) {
  if (/(?:^|\/)\.\.(?:\/|$)/.test(path)) return false
  if (/^\/(?:tmp|var\/tmp)(?:\/|$)|^\/dev\/(?:null|stdout|stderr|tty|fd\/)/.test(path)) return true
  const variable = /^\$\{?(\w+)/.exec(path)
  if (variable) return variable[1] === 'TMPDIR' || temps.has(variable[1])
  return cwd && !/^[/~]/.test(path)
}

/**
 * The simple commands of a line: `[{words, to, body, piped}]` — what is run, the files it is redirected into, and the
 * here-document it is fed. Quotes keep a word whole, a comment is dropped, and what `$(…)` or backticks run is a
 * command of its own. One pass; a substitution is read again, at most `depth` deep.
 */
function commandsOf(text, depth = 0) {
  const out = [], n = text.length, waiting = []
  let now = { words: [], to: [], body: '', piped: false }, word = null, i = 0, into = null, test = false
  const inner = (code) => { if (depth < 4) out.push(...commandsOf(code, depth + 1)) }
  const endWord = () => {
    if (word === null) return
    if (into === '>') now.to.push(word)
    else if (into === '<<') waiting.push([word, now])
    else if (into === null) { now.words.push(word); if (word === '[[') test = true; else if (word === ']]') test = false }
    into = null
    word = null
  }
  const endCommand = (piped = false) => {
    endWord()
    if (now.words.length > 0 || now.to.length > 0) out.push(now)
    now = { words: [], to: [], body: '', piped }
    into = null
    test = false
  }
  /** From just after `$(`: the index of its closing bracket. */
  const closing = (from) => { let open = 1, at = from; for (; at < n; at += 1) { if (text[at] === '\\') at += 1; else if (text[at] === '(') open += 1; else if (text[at] === ')' && (open -= 1) === 0) return at } return n }
  const substitution = () => {
    const end = text[i] === '`' ? (text.indexOf('`', i + 1) + 1 || n + 1) - 1 : closing(i + 2)
    const code = text.slice(text[i] === '`' ? i + 1 : i + 2, end)
    if (!code.startsWith('(')) inner(code)
    word = `${word ?? ''}$(${/^\s*mktemp\b/.test(code) ? 'mktemp' : ''})`
    i = end + 1
  }
  while (i < n) {
    const c = text[i]
    if (c === '\\') { if (text[i + 1] !== '\n') word = (word ?? '') + (text[i + 1] ?? ''); i += 2 }
    else if (c === "'") { const end = text.indexOf("'", i + 1); word = (word ?? '') + text.slice(i + 1, end < 0 ? n : end); i = end < 0 ? n : end + 1 }
    else if (c === '"') {
      word ??= ''
      let from = i += 1
      while (i < n && text[i] !== '"') {
        if (text[i] === '\\') { word += text.slice(from, i) + (text[i + 1] ?? ''); i += 2; from = i }
        else if (text[i] === '`' || (text[i] === '$' && text[i + 1] === '(')) { word += text.slice(from, i); substitution(); from = i }
        else i += 1
      }
      word += text.slice(from, i)
      i += 1
    }
    else if (c === '`' || (c === '$' && text[i + 1] === '(')) substitution()
    else if (c === '#' && word === null) { const end = text.indexOf('\n', i); i = end < 0 ? n : end }
    else if (c === '\n') {
      endCommand()
      i += 1
      for (const [end, command] of waiting.splice(0)) {
        const from = i
        while (i < n) { const stop = text.indexOf('\n', i), next = stop < 0 ? n : stop; const line = text.slice(i, next); i = next + 1; if (line.trim() === end) { command.body = text.slice(from, i - line.length - 1); break } }
      }
    }
    else if (c === ' ' || c === '\t' || c === '\r') { endWord(); i += 1 }
    else if (test && (c === '>' || c === '<' || c === '(' || c === ')' || c === '&' || c === '|')) { endWord(); i += 1 }
    else if (c === '<') {
      if (word !== null && /^\d+$/.test(word)) word = null
      endWord()
      if (text.startsWith('<<<', i)) { into = '<'; i += 3 }
      else if (text.startsWith('<<', i)) { into = '<<'; i += text[i + 2] === '-' ? 3 : 2 }
      else if (text[i + 1] === '(') { inner(text.slice(i + 2, closing(i + 2))); i = closing(i + 2) + 1 }
      else { into = '<'; i += 1 }
    }
    else if (c === '>' || (c === '&' && text[i + 1] === '>')) {
      if (word !== null && /^\d+$/.test(word)) word = null
      endWord()
      i += c === '&' ? 2 : 1
      if (text[i] === '>' || text[i] === '|') i += 1
      into = '>'
      // `>&2` and `2>&-` go to an open stream, and `>& file` to a file
      if (text[i] === '&') { const stream = /^&[ \t]*(?:\d+|-)(?![\w./-])/.exec(text.slice(i, i + 16)); i += stream ? stream[0].length : 1; if (stream) into = null }
    }
    else if (c === '|' || c === '&' || c === ';' || c === '(' || c === ')') { endCommand(c === '|' && text[i + 1] !== '|'); i += 1 }
    else { word = (word ?? '') + c; i += 1 }
  }
  endCommand()
  return out
}

/** The words after a program's own options; `takes`: the options that bring a word with them. */
function past(words, takes = new Set()) {
  let at = 0
  while (at < words.length && words[at].startsWith('-')) at += takes.has(words[at]) ? 2 : 1
  return words.slice(at)
}

/** The change one simple command makes, in a word or two; "" when none is seen. */
function changeIn({ words: all, to, body }, state, depth) {
  const file = to.find((path) => !temporary(path, state))
  if (file !== undefined) return `> ${file}`
  let words = all, fed = false
  for (;;) {
    const given = /^(\w+)\+?=(.*)$/s.exec(words[0] ?? '')
    if (given) { if (/^\$\(mktemp\)/.test(given[2]) || temporary(given[2], state) && /^\//.test(given[2])) state.temps.add(given[1]); words = words.slice(1); continue }
    const first = (words[0] ?? '').split('/').pop()
    if (PLAIN_BEFORE.has(first)) { words = past(words.slice(1)); continue }
    if (TAKES[first] === undefined) break
    if (first === 'xargs') fed = true
    words = past(words.slice(1), TAKES[first])
    if (first === 'timeout') words = words.slice(1)
  }
  if (words.length === 0) return ''
  const name = words[0].split('/').pop(), rest = words.slice(1), again = (code) => (depth < 4 ? changeOf(code, depth + 1) : '')
  const run = (inside) => changeIn({ words: inside, to: [], body: '' }, state, depth)
  const one = (known, inside, who = name) => (known.has(inside[0]) ? `${who} ${inside[0]}` : '')
  if (name === 'cd') { state.cwd = temporary(rest[0] ?? '~', state); return '' }
  if (SHELL_NAMES.has(name)) { const at = rest.findIndex((a) => /^-\w*c$/.test(a)); return at >= 0 ? again(rest[at + 1] ?? '') : again(body) }
  if (name === 'eval') return again(rest.join(' '))
  if (name === 'ssh') return again(past(rest, set('-p -i -o -l -F -J')).slice(1).join(' '))
  if (name === 'git') {
    const inside = past(rest, set('-C -c --git-dir --work-tree')), [verb, ...args] = inside
    if (verb === 'apply') return args.some((a) => ['--check', '--stat', '--numstat', '--summary'].includes(a)) ? '' : 'git apply'
    if (verb === 'clean') return args.some((a) => a === '--dry-run' || /^-\w*n/.test(a)) ? '' : 'git clean'
    if (verb === 'stash') return ['list', 'show'].includes(args[0]) ? '' : 'git stash'
    if (verb === 'branch') return args.some((a) => /^-[dDmMcCf]$|^--(?:delete|move|copy|force)$/.test(a)) ? 'git branch' : ''
    if (verb === 'tag') return args.length > 0 && !args.some((a) => /^-(?:l|n\d*)$|^--(?:list|contains|points-at|merged|no-merged|sort)/.test(a)) ? 'git tag' : ''
    return one(GIT, inside)
  }
  if (name === 'docker' || name === 'docker-compose' || name === 'dc') {
    let inside = past(rest, set('-H --host --context -f --file -p --project-name --profile --env-file'))
    if (name === 'docker') {
      if (['container', 'image', 'volume', 'network', 'system', 'builder', 'buildx'].includes(inside[0])) inside = past(inside.slice(1))
      if (inside[0] !== 'compose' && inside[0] !== 'exec') return one(DOCKER, inside)
      if (inside[0] === 'compose') inside = past(inside.slice(1), set('-f --file -p --project-name --profile --env-file'))
    }
    if (inside[0] === 'exec') return run(past(inside.slice(1), set('-u --user -w --workdir -e --env --env-file --index')).slice(1))
    return one(COMPOSE, inside)
  }
  if (name === 'dgo') {
    if (rest[0] === 'n8n' && rest[1] === 'push') return 'dgo n8n push'
    if (rest[0] === 'project-pln' && rest[2] === 'delete') return 'dgo project-pln delete'
    return one(DGO, rest)
  }
  if (name === 'systemctl') return one(SERVICE, past(rest))
  if (name === 'service') return SERVICE.has(rest[1]) ? `service ${rest[1]}` : ''
  if (['npm', 'pnpm', 'yarn', 'pip', 'pip3', 'apt', 'apt-get', 'apk', 'brew'].includes(name)) return one(PACKAGES, past(rest, set('-C --prefix --dir')))
  if (KILLS.has(name) || name.startsWith('mkfs')) return rest[0] === '-l' || rest[0] === '-0' ? '' : name
  if (name === 'sed' || name === 'perl') {
    const inPlace = rest.some((a) => a.startsWith('--in-place') || (name === 'sed' ? /^-[nErsuz]*i/ : /^-[pnlaw0]*i/).test(a))
    return inPlace && !temporary(rest[rest.length - 1], state) ? `${name} -i` : ''
  }
  if (name === 'find') {
    if (rest.includes('-delete')) return rest[0] !== undefined && temporary(rest[0], state) ? '' : 'find -delete'
    const at = rest.findIndex((a) => ['-exec', '-execdir', '-ok'].includes(a))
    return at >= 0 ? run(rest.slice(at + 1)) : ''
  }
  if (FILES.has(name)) {
    const into = rest.findIndex((a) => a === '-t' || a.startsWith('--target-directory'))
    let paths = rest.filter((a) => !a.startsWith('-'))
    if (into >= 0) paths = [rest[into].includes('=') ? rest[into].split('=')[1] : rest[into + 1] ?? '']
    // a copy out of the office changes nothing: only where it goes counts
    else if (name === 'cp' || name === 'ln' || name === 'install') paths = paths.slice(-1)
    else if (name === 'dd') paths = paths.filter((a) => a.startsWith('of=')).map((a) => a.slice(3))
    else if (name === 'chmod' || name === 'chown') paths = paths.slice(1)
    return fed || paths.some((a) => !temporary(a, state)) ? name : ''      // xargs brings paths that are not written here
  }
  return ''
}

/**
 * The change a shell command would make, in a word or two; "" when none is seen.
 * @param command - the whole command line; its first 40,000 characters are read.
 */
export function changeOf(command, depth = 0) {
  const state = { temps: new Set(), cwd: false }
  for (const one of commandsOf(String(command ?? '').slice(0, 40000))) {
    const change = changeIn(one, state, depth)
    if (change !== '') return change
  }
  return ''
}

/**
 * Install the fence.
 * @param ctx - a harness context that has `sessionProjections` (and `agents`, to find who opened a helper).
 * @param options - `{presets, warn}`: the agents that only ever propose.
 */
export function fenceProposals(ctx, { presets = ['raphael'], warn = () => {} } = {}) {
  /** Why this conversation may not change anything: "plan", "propose", or "". A helper is held as who opened it is. */
  const held = (session) => {
    const seen = new Set()
    for (let at = session; at !== undefined && !seen.has(at.id); at = at.header?.origin === 'subagent' ? ctx.agents?.get(at.header.parentSession)?.session : undefined) {
      seen.add(at.id)
      const { values = {} } = ctx.sessionProjections.snapshot(at, ['plan', 'agentPreset']) ?? {}
      if (presets.includes(values.agentPreset)) return 'propose'
      if (values.plan?.active === true) return at === session ? 'plan' : 'propose'     // only the one in plan mode presents the plan
    }
    return ''
  }
  ctx.on('tools/pre-execute', async (exec, next) => {
    const writes = WRITERS.has(exec.name), far = exec.name === 'mcp' && exec.arguments?.action === 'call', session = exec.agent?.session
    if (session === undefined || !(writes || far || SHELLS.has(exec.name))) return next()
    let why = '', change = ''
    try {
      why = held(session)
      const args = exec.arguments ?? {}
      if (why !== '') change = far ? `mcp ${args.server ?? ''} ${args.tool ?? ''}`.trim() : !writes ? changeOf(args.command) : temporary(String(args.file_path ?? ''), { temps: new Set(), cwd: false }) ? '' : `${exec.name} ${args.file_path ?? ''}`.trim()
    } catch (error) {
      warn(`the call could not be read: ${String(error?.message ?? error)}`)
    }
    if (change === '') return next()
    warn(`${change}: refused (${why})`)
    return {
      kind: 'deny',
      reason: why === 'plan'
        ? `This conversation is in plan mode, so nothing is changed: «${change}» was not run. Read and check as much as you need, put this change into the plan, and present it with exit_plan_mode.`
        : `You propose and do not change: «${change}» was not run. Write it as an exact proposal (what, where, why, what it affects) in your answer or on a work item, and Azaria carries it out.`,
    }
  })
}
