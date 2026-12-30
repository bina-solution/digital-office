/**
 * quiet-note — a message that joins a conversation and never wakes it (DGO-4606, «עזריה מושלם» r02).
 *
 * The harness's door takes a message in two ways, queue and steer, and both start a turn in a quiet conversation: an
 * app that only wanted to leave a word there started work, and its cost. The agent has a third way, `inject`: the message
 * waits in the inbox and is read by the next step, whoever starts it — the way a background job's notice arrives. In a
 * conversation at work that is the turn already running, which reads it before it ends.
 * This plugin gives the office's door that way, as a command it calls (adapter/server.mjs: `POST …/messages` with
 * `"wake": false`): `/quiet-note {"text": …, "from": …}`.
 *
 * The message carries who left it (`source`), and never `user`: what a person wrote may set a goal or approve a plan,
 * and a note left by an app may not.
 */
import { randomUUID } from 'node:crypto'

export const name = '@bina/dsh-quiet-note'
export const inject = ['commands']

/** The note as the harness's message; throws on one with no words. */
export function note(raw) {
  const { text, from } = JSON.parse(raw)
  if (typeof text !== 'string' || !text.trim()) throw new Error('a note without words')
  const who = String(from || 'app').replace(/\s+/g, ' ').trim().slice(0, 80) || 'app'
  return deepFreeze({
    id: randomUUID(),
    role: 'user',
    content: [{ type: 'text', text: `[A note from ${who}, left without waking you: not a request of the person's.]\n${text}` }],
    source: { kind: 'quiet-note', form: 'notice', summary: who },
  })
}

/** The harness makes its messages frozen (dsh-llm createMessage); so is this one. */
function deepFreeze(value) {
  if (value && typeof value === 'object') { for (const v of Object.values(value)) deepFreeze(v); Object.freeze(value) }
  return value
}

export function apply(ctx) {
  ctx.commands.register({
    name: 'quiet-note',
    description: 'Leave a word in this conversation without starting a turn (the office\'s apps)',
    recordInput: false, // the message itself is in the log
    handler: (invocation) => {
      // a helper with a note waiting never settles, and its parent would wait for its result (dsh-subagent settlementState)
      if (invocation.agent.session?.header?.origin === 'subagent') return { kind: 'error', text: 'a helper takes no notes: leave it in the conversation that opened it' }
      invocation.agent.inject(note(invocation.rawInput))
      return { kind: 'success', text: 'left' }
    },
  })
}
