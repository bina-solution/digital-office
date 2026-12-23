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

/** A user message as the harness makes one (dsh-llm createMessage: a frozen copy with a fresh id). */
function message(text) {
  return deepFreeze({
    role: 'user',
    content: [{ type: 'text', text }],
    source: { kind: 'talk-between', form: 'notice', summary: 'a word to the owner between commands' },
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
 *   (default none) · `now`: the clock in ms (tests).
 */
export function apply(ctx, config = {}) {
  const after = Number(config.after) > 0 ? Math.floor(Number(config.after)) : AFTER
  const hardAfter = Number(config.hardAfter) > 0 ? Math.floor(Number(config.hardAfter)) : HARD_AFTER
  const quietMs = (Number(config.quietSeconds) > 0 ? Number(config.quietSeconds) : QUIET_S) * 1000
  // `providers`: a list (each runs the reminded step at BARE) or a map route → the effort that step runs at — Anthropic
  // has no `off`, its least is `low` (DGO-3927: Opus wrote the owner's sentence INSIDE its thinking, 3 of 5 steps).
  const bareOf = new Map(Array.isArray(config.providers) ? config.providers.map((p) => [p, BARE])
    : Object.entries(config.providers && typeof config.providers === 'object' ? config.providers : {}).map(([p, e]) => [p, String(e)]))
  const now = typeof config.now === 'function' ? config.now : Date.now
  /** agent → its count since the last words, and this attempt's */
  const state = new WeakMap()
  /** session id → its agent's state, so the committed message (a session event) reaches the same counter */
  const bySession = new Map()
  /** agent → the selection it had before its reminded step was opened bare */
  const bared = new WeakMap()
  const fresh = () => ({ silent: 0, next: after, since: now(), quietNext: quietMs, calls: 0, spoke: false, finished: false, gateAt: -1 })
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
    try {
      agent.model.select(before)
    } catch (error) {
      warn(agent, 'its reasoning was not selected back', error)
    }
  }

  const remind = (agent, s, quiet) => {
    try {
      agent.inject(message(REMINDER.replace('%d', String(s.silent)).replace('%s', String(Math.round(quiet / 1000)))))
    } catch (error) {
      warn(agent, 'no reminder', error)
      return
    }
    s.next = s.silent + after
    s.quietNext = quiet + quietMs
    bare(agent)
  }

  ctx.effect(function* () {
    // THE CEILING, AS A REMINDER (owner, msg 6765, 2026-12-21): «השומר לא צריך להגיד לו לעצור אלא פשוט לדבר ולהמשיך».
    // Past `hardAfter` silent calls the next tool call is NOT refused: the model gets a reminder to write a sentence
    // and the call runs (a denial made an Anthropic session give up and end its turn, DGO-3927). One reminder per
    // `after` calls — `s.next` advances so a step's remaining calls do not get one each.
    ctx.on('tools/pre-execute', async (exec, next) => {
      const s = exec?.agent ? state.get(exec.agent) : undefined
      if (s && s.silent > hardAfter && s.gateAt !== s.silent) {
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
        let lastText = -1
        parts.forEach((p, i) => { if (p?.type === 'text' && /\S/.test(String(p.text ?? ''))) lastText = i })
        if (lastText < 0) return
        if (!s.ended) { s.spoke = true; return }           // the stream's `end` will reset with it
        s.silent = parts.slice(lastText + 1).filter((p) => /tool/i.test(String(p?.type ?? ''))).length
        s.next = after; s.since = now(); s.quietNext = quietMs; s.gateAt = -1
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
          s.finished = true
        }
      } else if (frame?.type === 'end') {
        if (!s.finished) return                           // a failed attempt: its retry is counted instead
        if (s.spoke) { s.silent = 0; s.next = after; s.since = now(); s.quietNext = quietMs; s.gateAt = -1 }
        s.silent += s.calls
        s.calls = 0; s.spoke = false; s.finished = false; s.ended = true
        const quiet = now() - s.since
        if (s.silent > 0 && (s.silent > s.next || quiet >= s.quietNext)) remind(agent, s, quiet)
      }
    })
  })
}
