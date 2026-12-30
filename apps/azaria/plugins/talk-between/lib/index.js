/**
 * talk-between — a turn never runs a long stretch of commands with no word to the person reading it (DGO-2758).
 *
 * The owner, msg 2696 (Examplen's office, 2026-11-30): asked «תעבור על התוכנה החדשה של wzo», Azaria on DeepSeek Flash ran
 * 78 commands over 4 min 43 s and wrote its first word only at the end, while the app showed «חושב…»: «זה באג … עם
 * קונטקסט נכון שתמיד ידבר ויריץ 2-3 גג 6 פקודות ויסביר בין לבין». Msg 2697: «שירגיש טבעי ולא יתן לבן אדם לחכות
 * יותר מידי». The persona says so (agent-presets/azaria: «מדבר בין הפקודות»); this is the floor under it, for the
 * stretch where a model forgets its prompt in the middle of a long tool loop.
 *
 * It counts the tool calls the model makes since its last visible words, from the agent's own stream
 * (`agent/assistant-stream`: a `block-start` of a `tool-call` block per call, `text-delta` chunks for words — the
 * same in the DeepSeek and the pi-ai adapters), and the seconds since them. An attempt counts once it finishes (a
 * retried attempt's calls never ran). When more than `after` calls, or `quietSeconds`, have passed with no word, it
 * injects ONE reminder for the next step — the inbox's `next-step` delivery, the way a background job's notice arrives — and
 * another only after as many more. Words reset it. The reminder is a user message from this plugin, not from the
 * person: the app shows only a person's messages (web/app.js), so he never sees it.
 *
 * Measured on the HP, 2026-12-02, Examplen's ask on Flash with the persona (DGO-2758), three runs each, the longest stretch
 * with no word (median) and its longest gap: a reminder past 3 calls, thinking kept — 11 commands, 235 s (no time
 * limit: long commands went unsaid); + 40 s and the reminded step bare on DeepSeek, this wording — 8, 62 s; an English
 * directive every 30 s — 22, 273 s; 60 s and a softer wording — 23, 98 s. Reminded steps spoke 21–67 % of the time:
 * more and louder reminders were passed over more. So this file's defaults with `providers: [deepseek-official]` in
 * cordis.patch.yml are the measured best, not a guarantee of «6 at most»: the model still decides. Running it bare is still here for the
 * routes in `providers` (default none): the effort is selected `off` when the reminder is given and the session's own
 * selection is put back when that step's request starts, as first-words does.
 *
 * The hard ceiling (2026-12-15, msg 4964: 16 commands with no word): the model passed the reminder over. Past
 * `hardAfter` (6) silent calls the `tools/pre-execute` gate used to REFUSE the next tool call; the owner's ruling
 * of 2026-12-21 (msg 6765, «השומר לא צריך להגיד לו לעצור אלא פשוט לדבר ולהמשיך») changed it: the gate now injects a
 * reminder to speak and lets the call keep running — never a denial. The model is told the six-command ceiling
 * upfront, in its brief and in REMINDER.
 *
 * A STEP THAT CAN ONLY SPEAK (DGO-4540, msg 8944 «שלא יקרה שוב לא משנה איזה ספק»). Measured on 2026-12-28 over 48
 * DeepSeek conversations: six ran more than 6 commands with no word, up to 26; in one, some 38 reminders were passed
 * over. More wording does not help, so on the routes in `wordsOnly` the first reminder stays a reminder, and once it was
 * passed over, or at `hardAfter` silent calls, the next step is sent with its tools switched off (`tool_choice: none`):
 * all it can do is write. Nothing is refused and nothing is stopped: a note for the step after it says that the tools
 * are back, and with a note waiting the harness does not end the turn. The order never waits in the inbox, where a stop
 * or another model would leave it to a step it was not meant for: it joins its step as that step opens
 * (`agent/pre-step`), when it is known whether a person wrote meanwhile — they are answered with every tool — and which
 * route answers. The request's door then asks here (harness/customize.sh, dsh-llm-deepseek). A helper has no person
 * reading it and is only reminded. Those words are told as an update, never as the answer (adapter/updates.mjs).
 * There only the ordered step runs bare: a reminded step still chooses its commands, and without its reasoning it chose
 * them blind (DGO-4819, 2026-12-30: 13 of 41 steps of one conversation, words in 4 of them).
 * What it cannot hold: the commands of ONE step (DeepSeek Pro wrote 26 together) — nothing can be said between them; and
 * words cut by the model's length limit, after which the harness ends the turn one step later.
 */
import { randomUUID } from 'node:crypto'

/** The plugin's cordis id. */
export const name = '@bina/dsh-talk-between'

/** Tool calls allowed with no word between them (the owner: «2-3 גג 6»): the one after them brings a reminder. */
export const AFTER = 3

/** The ceiling (owner: «2-3 גג 6»): past it, the next step's tool calls are reminded to speak, and the call still runs. */
export const HARD_AFTER = 6

/** The reminder the gate hands the model instead of a denial (owner, msg 6765: «השומר לא צריך להגיד לו לעצור אלא פשוט
 * לדבר ולהמשיך»): `%d` commands and `%s` seconds with no word. The call runs after it. */
export const HARD_REMINDER = '<system-reminder>הבעלים לא שמע ממך כבר %d פקודות ו-%s שניות — כתוב לו עכשיו משפט או שניים (מה מצאת ומה הצעד הבא) כטקסט גלוי בתשובה — לא בתוך החשיבה, שהוא לא רואה — ואחר כך המשך לעבוד. אל תעצור ואל תסיים את התור.</system-reminder>'

/** Seconds with no word before the next step is reminded, whatever the count (msg 2697: «לא יתן לבן אדם לחכות»). */
export const QUIET_S = 40

/** The effort that sends no reasoning (dsh-llm-deepseek: `thinking: {type: disabled}`). */
export const BARE = 'off'

/** The reminder the next step reads; `%d` commands and `%s` seconds have passed with no word. */
export const REMINDER = '<system-reminder>הבעלים לא שמע ממך כבר %d פקודות ו-%s שניות — הוא רואה רק את המילים שלך, לא את הפקודות ולא את החשיבה. אל תריץ יותר מ-6 פקודות ברצף בלי מילה אליו. עכשיו, לפני כל כלי, כתוב לו משפט או שניים כטקסט גלוי בתשובה (לא בתוך החשיבה — משפט שנכתב בחשיבה לא מגיע אליו): מה מצאת עד עכשיו ומה הצעד הבא. אחר כך המשך לעבוד.</system-reminder>'

/** The order for a step that can only speak: `%d` commands and `%s` seconds have passed with no word. */
export const WORDS_ONLY = '<system-reminder>הבעלים לא שמע ממך כבר %d פקודות ו-%s שניות. בהודעה הזאת אין לך כלים, והם חוזרים מיד אחריה. כתוב לו עכשיו משפט או שניים כטקסט גלוי, בשפה שבה הוא כותב: מה מצאת עד עכשיו ומה הצעד הבא. זה עדכון ולא התשובה, גם אם סיימת: את התשובה תכתוב בהודעה הבאה. אל תכתוב קריאה לכלי בתוך הטקסט.</system-reminder>'

/** What the step after it reads, so the turn goes on. */
export const GO_ON = '<system-reminder>הכלים חזרו. המשך לעבוד מהמקום שבו עצרת, בלי לחזור על מה שכבר כתבת. אם העבודה הסתיימה, כתוב עכשיו את התשובה המלאה לבעלים.</system-reminder>'

/** The kinds of those two messages; adapter/updates.mjs reads the first. */
export const ONLY_KIND = 'talk-between-words'
export const ON_KIND = 'talk-between-go-on'

/** Where the request's door finds this plugin (harness/customize.sh). */
export const DOOR = Symbol.for('bina.talk-between')

/** A user message as the harness makes one (dsh-llm createMessage: a frozen copy with a fresh id). */
function message(text, kind = 'talk-between') {
  return deepFreeze({
    role: 'user',
    content: [{ type: 'text', text }],
    source: { kind, form: 'notice', summary: 'a word to the owner between commands' },
    id: randomUUID(),
  })
}

function deepFreeze(value) {
  if (value && typeof value === 'object') {
    for (const v of Object.values(value)) deepFreeze(v)
    Object.freeze(value)
  }
  return value
}

/**
 * @param ctx - the harness context.
 * @param config - `after` (AFTER) · `quietSeconds` (QUIET_S) · `providers`: routes whose reminded step runs bare
 *   (default none) · `wordsOnly`: routes whose door can switch a step's tools off (default none) · `now`: the clock in
 *   ms (tests).
 */
export function apply(ctx, config = {}) {
  const after = Number(config.after) > 0 ? Math.floor(Number(config.after)) : AFTER
  const hardAfter = Number(config.hardAfter) > 0 ? Math.floor(Number(config.hardAfter)) : HARD_AFTER
  const quietMs = (Number(config.quietSeconds) > 0 ? Number(config.quietSeconds) : QUIET_S) * 1000
  // `providers`: a list (each runs the reminded step at BARE) or a map route → the effort that step runs at — Anthropic
  // has no `off`, its least is `low` (DGO-3927: Opus wrote the owner's sentence INSIDE its thinking, 3 of 5 steps).
  const bareOf = new Map(Array.isArray(config.providers) ? config.providers.map((p) => [p, BARE])
    : Object.entries(config.providers && typeof config.providers === 'object' ? config.providers : {}).map(([p, e]) => [p, String(e)]))
  const wordsOnly = new Set(Array.isArray(config.wordsOnly) ? config.wordsOnly : [])
  const now = typeof config.now === 'function' ? config.now : Date.now
  /** agent → its count since the last words, and this attempt's */
  const state = new WeakMap()
  /** session id → its agent's state, so the committed message (a session event) reaches the same counter */
  const bySession = new Map()
  /** agent → the selection it had before its reminded step was opened bare */
  const bared = new WeakMap()
  const fresh = () => ({ silent: 0, next: after, since: now(), quietNext: quietMs, calls: 0, spoke: false, finished: false, gateAt: -1,
    passed: false, onlyNext: hardAfter, order: false, only: false, goOn: false })
  /** the person heard something: the count starts again from the calls after it */
  const heard = (s, silent) => {
    s.silent = silent; s.next = after; s.since = now(); s.quietNext = quietMs; s.gateAt = -1
    s.passed = false; s.onlyNext = hardAfter; s.order = false
  }
  const of = (agent) => {
    let s = state.get(agent)
    if (!s) state.set(agent, (s = fresh()))
    return s
  }
  const warn = (agent, what, error) =>
    process.stderr.write(`talk-between: ${agent?.session?.id ?? '?'}: ${what} (${String(error?.message ?? error)})\n`)

  const bare = (agent) => {
    const cur = agent?.model?.current?.()
    const to = cur ? bareOf.get(cur.provider) : undefined
    if (!cur || to === undefined || cur.reasoningEffort === to || bared.has(agent)) return
    try {
      agent.model.select({ ...cur, reasoningEffort: to })
      bared.set(agent, { ...cur })
    } catch (error) {
      warn(agent, 'the reminded step keeps its reasoning', error)
    }
  }
  const back = (agent) => {
    const before = agent ? bared.get(agent) : undefined
    if (before === undefined) return
    bared.delete(agent)
    const cur = agent.model.current?.()
    if (cur && (cur.provider !== before.provider || cur.model !== before.model)) return   // another model was chosen since: it stays
    try {
      agent.model.select(before)
    } catch (error) {
      warn(agent, 'its reasoning was not selected back', error)
    }
  }

  const filled = (text, s) => text.replace('%d', String(s.silent)).replace('%s', String(Math.round((now() - s.since) / 1000)))
  const remind = (agent, s, quiet) => {
    try {
      agent.inject(message(filled(REMINDER, s)))
    } catch (error) {
      warn(agent, 'no reminder', error)
      return
    }
    s.next = s.silent + after
    s.quietNext = quiet + quietMs
    s.passed = true                                       // the next one that is due finds this one passed over
    if (!canOrder(agent)) bare(agent)                     // there the ordered step speaks: this one works, and thinks (DGO-4819)
  }

  /** The next step can only speak, unless a person wrote meanwhile or another route answers it (`agent/pre-step`). */
  const order = (agent, s, quiet) => {
    s.order = true
    s.next = s.silent + after
    s.quietNext = quiet + quietMs
    s.passed = false
    s.onlyNext = s.silent + hardAfter                     // a step that wrote nothing even so is not ordered again at once
    bare(agent)
  }

  /** A step of this agent can be made to speak: its route's door knows how, and a person reads it. */
  const canOrder = (agent, selection = agent?.model?.current?.()) =>
    wordsOnly.has(selection?.provider) && agent?.session?.header?.origin !== 'subagent'

  /** The request's door asks, as it builds one: may this step only speak? (not a title's or a summary's request) */
  const onlyWords = (options) => options?.purpose === undefined && bySession.get(options?.sessionId)?.only === true

  ctx.effect(function* () {
    globalThis[DOOR] = onlyWords
    ctx.on('agent/pre-step', async ({ agent, modelSelection }, next) => {
      const decision = await next()
      const s = state.get(agent)
      if (!s) return decision
      const due = s.order
      s.order = false; s.only = false
      if (!due || decision?.kind !== 'enter' || !canOrder(agent, modelSelection)) return decision
      if (decision.messages.some((m) => m?.source?.kind === 'user')) return decision
      s.only = true
      return { ...decision, messages: [...decision.messages, message(filled(WORDS_ONLY, s), ONLY_KIND)] }
    })
    // THE CEILING, AS A REMINDER (owner, msg 6765, 2026-12-21): «השומר לא צריך להגיד לו לעצור אלא פשוט לדבר ולהמשיך».
    // Past `hardAfter` silent calls the next tool call is NOT refused: the model gets a reminder to write a sentence
    // and the call runs (a denial made an Anthropic session give up and end its turn, DGO-3927). One reminder per
    // `after` calls — `s.next` advances so a step's remaining calls do not get one each.
    ctx.on('tools/pre-execute', async (exec, next) => {
      const s = exec?.agent ? state.get(exec.agent) : undefined
      if (s && s.silent > hardAfter && s.gateAt !== s.silent && !canOrder(exec.agent)) {   // there a step is ordered instead
        const quiet = now() - s.since
        try {
          exec.agent.inject(message(HARD_REMINDER.replace('%d', String(s.silent)).replace('%s', String(Math.round(quiet / 1000)))))
        } catch (error) {
          warn(exec.agent, 'no reminder', error)
        }
        s.gateAt = s.silent
      }
      return next()
    })
    // THE WORDS, FROM THE FINISHED MESSAGE (DGO-3927, 2026-12-21): on the Anthropic route the stream's text never
    // reached this counter — a step that wrote the owner a sentence AND ran a tool was counted silent (the reminder
    // said «4 פקודות» right after words). The committed `assistant/message` carries the step's whole content on every
    // provider, so words are read from it too: one rule for every route. Whichever of it and the stream's `end`
    // comes first, the step that spoke leaves only the calls after its last words.
    ctx.on('session/event', (session, event) => {
      try {
        if (event?.type !== 'assistant/message') return
        const s = bySession.get(session?.id)
        const parts = event?.data?.message?.content
        if (process.env.BINA_TALK_DEBUG !== '0') process.stderr.write(`talk-between: message of ${session?.id}: state ${s ? 'found' : 'MISSING'} (${bySession.size} known), parts ${Array.isArray(parts) ? parts.map((p) => p?.type).join(',') : typeof parts}, ended ${s?.ended}\n`)
        if (!s || !Array.isArray(parts)) return
        if (s.only && event.data.interrupted !== true && !parts.some((p) => /tool/i.test(String(p?.type ?? '')))) s.goOn = true
        let lastText = -1
        parts.forEach((p, i) => { if (p?.type === 'text' && /\S/.test(String(p.text ?? ''))) lastText = i })
        if (lastText < 0) return
        if (!s.ended) { s.spoke = true; return }           // the stream's `end` will reset with it
        heard(s, parts.slice(lastText + 1).filter((p) => /tool/i.test(String(p?.type ?? ''))).length)
      } catch (error) {
        warn(null, 'words not read from the message', error)
      }
    })
    ctx.on('agent/status', ({ agent, status }) => {
      if (status === 'running') {
        const s = fresh()
        state.set(agent, s)
        if (agent?.session?.id) bySession.set(agent.session.id, s)
      }
      else back(agent)                                    // stopped before the bare step's request: its own selection
    })
    ctx.on('agent/assistant-stream', ({ agent, frame }) => {
      const s = of(agent)
      if (agent?.session?.id) bySession.set(agent.session.id, s)
      if (frame?.type === 'start') {
        back(agent)                                       // the reminded step's request is fixed: the next ones think
        s.calls = 0; s.spoke = false; s.finished = false; s.ended = false
      } else if (frame?.type === 'chunk') {
        const c = frame.chunk || {}
        if (c.type === 'text-delta' && /\S/.test(String(c.text ?? c.delta ?? ''))) {
          s.spoke = true; s.calls = 0                     // calls before the words are behind them
        } else if (c.type === 'block-start' && c.blockType === 'tool-call') {
          s.calls++                                       // one block per call (dsh-llm-deepseek, dsh-llm-pi-ai)
        } else if (c.type === 'finish') {
          s.finished = !['error', 'aborted'].includes(c.reason?.kind)   // a request that failed ends its stream so too
        }
      } else if (frame?.type === 'end') {
        if (s.goOn) {                                     // its message is in the log: the turn goes on after it
          s.goOn = false
          try { agent.inject(message(GO_ON, ON_KIND)) } catch (error) { warn(agent, 'the turn ends with its update', error) }
        }
        if (!s.finished) return                           // a failed attempt: its retry is counted instead
        if (s.spoke) heard(s, 0)
        const called = s.calls > 0
        s.silent += s.calls
        s.calls = 0; s.spoke = false; s.finished = false; s.ended = true
        const quiet = now() - s.since
        if (s.silent === 0) return
        const due = s.silent > s.next || quiet >= s.quietNext
        // (a step that called nothing is the turn's end, and has its own rule: goal-guard/lib/answer.js)
        if (called && (s.silent >= s.onlyNext || (due && s.passed)) && canOrder(agent)) order(agent, s, quiet)
        else if (due) remind(agent, s, quiet)
      }
    })
    yield () => { if (globalThis[DOOR] === onlyWords) delete globalThis[DOOR] }
  })
}
