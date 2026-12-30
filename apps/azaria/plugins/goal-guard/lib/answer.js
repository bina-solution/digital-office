/**
 * answer — a person's message does not end with nothing written (DGO-4607, requirement r06).
 *
 * The harness knows an answer with no content at all (EMPTY_RESPONSE) and asks again. One that holds only spaces, or only
 * thinking, is an ordinary end to it: the turn closed as finished and the person had nothing. Here such a turn is asked,
 * once and inside itself, to write its answer. What it did is kept, and nothing of this is shown. If it still writes
 * nothing the turn ends, and the screen says that it ended with no written answer (web/app.js).
 *
 * Only a turn that a person's message is in: a goal's round, a scheduled wake or a helper's report may end in silence.
 * A turn that a tool ended (a plan handed over, a question asked) has a call in its last message, and is left alone.
 */
import { randomUUID } from 'node:crypto'

const ASK = '<system-reminder> Your last message had no text in it, so the person sees no answer. Do not repeat work that is done. ' +
  'Write your answer to them now, in their language: what you did or found, or what stopped you. </system-reminder>'

/** A user message as the harness makes one (dsh-llm createMessage: a frozen copy with a fresh id). */
function ask() {
  return Object.freeze({
    role: 'user',
    content: Object.freeze([Object.freeze({ type: 'text', text: ASK })]),
    source: Object.freeze({ kind: 'written-answer', form: 'notice', summary: 'the answer had no text' }),
    id: randomUUID(),
  })
}

/**
 * Install the rule.
 * @param ctx - the harness context.
 * @param options - `{warn}`.
 */
export function askForAnswer(ctx, { warn = () => {} } = {}) {
  /** session id → {person, silent, asked}: a person spoke in this turn; its last message says nothing; it was asked already. */
  const turns = new Map()

  ctx.on('session/event', (session, event) => {
    const type = event?.type
    if (type === 'turn/start') { turns.set(session.id, { person: false, silent: false, asked: false }); return }
    if (type === 'turn/end') { turns.delete(session.id); return }
    const turn = turns.get(session.id)
    if (turn === undefined) return
    if (type === 'user/message') { if (event.data?.source?.kind === 'user') turn.person = true }
    else if (type === 'assistant/message') {
      const blocks = event.data?.message?.content ?? []
      turn.silent = !blocks.some((b) => b?.type === 'tool-call' || (b?.type === 'text' && String(b.text ?? '').trim() !== ''))
    }
  })

  ctx.on('agent/turn-stopping', ({ agent, signal }) => {
    const turn = turns.get(agent?.session?.id)
    if (turn === undefined || !turn.person || !turn.silent || turn.asked || signal?.aborted) return
    turn.asked = true
    try {
      agent.inject(ask())
      warn('a turn was ending with nothing written: asked once for its answer')
    } catch (error) {
      warn(`could not ask for the answer: ${String(error?.message ?? error)}`)
    }
  })
}
