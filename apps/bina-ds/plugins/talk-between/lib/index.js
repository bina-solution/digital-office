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
 * `hardAfter` (6) silent calls the `tools/pre-execute` gate REFUSES the next tool call, and its error tells the
 * model to write a sentence to the owner and then call again — words reopen the gate.
 */
import { randomUUID } from 'node:crypto'

/** The plugin's cordis id. */
export const name = '@bina/dsh-talk-between'

/** Tool calls allowed with no word between them (the owner: «2-3 גג 6»): the one after them brings a reminder. */
export const AFTER = 3

/** The hard ceiling (owner: «2-3 גג 6»): past it, the next step's tool calls are refused until the model speaks. */
export const HARD_AFTER = 6

/** Seconds with no word before the next step is reminded, whatever the count (msg 2697: «לא יתן לבן אדם לחכות»). */
export const QUIET_S = 40

/** The effort that sends no reasoning (dsh-llm-deepseek: `thinking: {type: disabled}`). */
export const BARE = 'off'

/** The reminder the next step reads; `%d` commands and `%s` seconds have passed with no word. */
export const REMINDER = '<system-reminder>הבעלים לא שמע ממך כבר %d פקודות ו-%s שניות — הוא רואה רק את המילים שלך, לא את הפקודות ולא את החשיבה. עכשיו, לפני כל כלי, כתוב לו משפט או שניים: מה מצאת עד עכשיו ומה הצעד הבא. אחר כך המשך לעבוד.</system-reminder>'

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
  const providers = new Set(Array.isArray(config.providers) ? config.providers : [])
  const now = typeof config.now === 'function' ? config.now : Date.now
  /** agent → its count since the last words, and this attempt's */
  const state = new WeakMap()
  /** agent → the selection it had before its reminded step was opened bare */
  const bared = new WeakMap()
  const fresh = () => ({ silent: 0, next: after, since: now(), quietNext: quietMs, calls: 0, spoke: false, finished: false })
  const of = (agent) => {
    let s = state.get(agent)
    if (!s) state.set(agent, (s = fresh()))
    return s
  }
  const warn = (agent, what, error) =>
    process.stderr.write(`talk-between: ${agent?.session?.id ?? '?'}: ${what} (${String(error?.message ?? error)})\n`)

  const bare = (agent) => {
    const cur = agent?.model?.current?.()
    if (!cur || !providers.has(cur.provider) || cur.reasoningEffort === BARE || bared.has(agent)) return
    try {
      agent.model.select({ ...cur, reasoningEffort: BARE })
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
    // THE HARD CEILING: talk-between's reminder is advisory and the model can pass it over (measured 2026-12-15:
    // 16 calls with no word on deepseek-flash). Past `hardAfter` silent calls the next tool call is refused — the
    // error tells the model to say a sentence first and then carry on, so a model that was ignoring the reminder
    // cannot keep hammering tools without a word.
    ctx.on('tools/pre-execute', async (exec, next) => {
      const s = exec?.agent ? state.get(exec.agent) : undefined
      if (s && s.silent > hardAfter) {
        return {
          kind: 'deny',
          reason: `לא דיברת לבעלים כבר ${s.silent} פקודות — המקסימום הוא ${hardAfter} פקודות בלי משפט. `
            + 'עצור כאן: כתוב לו עכשיו משפט או שניים (מה מצאת ומה הצעד הבא), ואחר כך קרא שוב לכלי.',
        }
      }
      return next()
    })
    ctx.on('agent/status', ({ agent, status }) => {
      if (status === 'running') state.set(agent, fresh())
      else back(agent)                                    // stopped before the bare step's request: its own selection
    })
    ctx.on('agent/assistant-stream', ({ agent, frame }) => {
      const s = of(agent)
      if (frame?.type === 'start') {
        back(agent)                                       // the reminded step's request is fixed: the next ones think
        s.calls = 0; s.spoke = false; s.finished = false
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
        if (s.spoke) { s.silent = 0; s.next = after; s.since = now(); s.quietNext = quietMs }
        s.silent += s.calls
        s.calls = 0; s.spoke = false; s.finished = false
        const quiet = now() - s.since
        if (s.silent > 0 && (s.silent > s.next || quiet >= s.quietNext)) remind(agent, s, quiet)
      }
    })
  })
}
