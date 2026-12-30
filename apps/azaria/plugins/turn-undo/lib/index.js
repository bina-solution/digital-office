/**
 * turn-undo — a restore point for every turn, and its undo (DGO-4612, «עזריה מושלם» r14).
 *
 * The harness has a record of a turn's changes (workspace-changes), off here because it runs git over the whole office
 * at every turn (cordis.patch.yml), and it has no undo. This one copies only the files the conversation itself writes to,
 * at the moment it does: the harness announces every write, edit, patch and delete of its file tools before it happens
 * (`fs/*-intent`) and after it went through (`fs/observed`). What a helper changes belongs to the turn of the
 * conversation that opened it. The record and the rule of the undo: store.js.
 *
 *   /turn-undo {"turn": 3, "files": [...]}    take back; without a turn the last one that changed something, without files all
 *   /turn-redo {…}                            bring back what was taken
 *
 * It answers in JSON, for the office's door (adapter/server.mjs: `POST …/undo`). The conversation gets a note, which
 * does not wake it, so its next turn does not trust what it remembers of those files.
 *
 * Not seen here: a file a shell command changed. There is no word of it before it happens, and a guess would let an undo
 * write over somebody else's work.
 */
import { note } from '../../quiet-note/lib/index.js'
import { Changes, markOf } from './store.js'

export const name = '@bina/dsh-turn-undo'
export const inject = ['commands', 'fs']

const SCRATCH = /^\/(?:tmp|var\/tmp|dev)\//

export function apply(ctx, config = {}) {
  const log = (m) => process.stderr.write(`turn-undo: ${m}\n`)
  const store = config.store ?? new Changes({ home: process.env.DSH_HOME || '/data/dsh', log })
  const turns = new Map()                                          // conversation → the turn it is in, or was last in
  const working = new Map()                                        // a conversation or helper in a turn → the conversation it belongs to
  const writes = new WeakMap()                                     // a tool's call → the files it is about to write

  /** The conversation a session belongs to: itself, or for a helper the one at the top. */
  const topOf = (session) => {
    const seen = new Set()
    let id = session.id
    for (let at = session; at && !seen.has(at.id);) {
      seen.add(id = at.id)
      if (at.header?.origin !== 'subagent' || !at.header.parentSession) break
      id = at.header.parentSession
      at = ctx.get('agents')?.get(id)?.session
    }
    return id
  }
  const safe = (step) => Promise.resolve().then(step).catch((e) => log(e.message))      // a copy that failed never stops the work itself

  ctx.on('session/event', (session, event) => {
    if (event.type === 'turn/start') { const top = topOf(session); working.set(session.id, top); if (top === session.id) turns.set(top, event.data.turn) }
    else if (event.type === 'turn/end') { working.delete(session.id); if (turns.has(session.id)) safe(() => store.trim(session.id)) }
  })
  ctx.on('session/disposed', (session) => { working.delete(session.id); turns.delete(session.id) })

  const capture = async (target, actor, next) => {
    const intent = await next()                                    // refused there: nothing is about to change
    await safe(async () => {
      const session = actor?.agent?.session, file = ctx.fs.processPath(target)
      if (!session || SCRATCH.test(file)) return
      const id = topOf(session), turn = turns.get(id) ?? store.read(id).turns.at(-1)?.turn ?? 0
      await store.before(id, turn, file)
      if (!writes.has(actor)) writes.set(actor, new Map())
      writes.get(actor).set(file, { id, turn })
    })
    return intent
  }
  for (const event of ['fs/write-intent', 'fs/edit-intent', 'fs/delete-intent']) ctx.on(event, capture, { prepend: true })
  ctx.on('fs/observed', (target, _seen, actor) => {
    const mine = actor && typeof actor === 'object' ? writes.get(actor) : undefined
    if (!mine) return
    const file = ctx.fs.processPath(target), at = mine.get(file)
    if (at) { mine.delete(file); let mark = '?'; try { mark = markOf(file) } catch (e) { log(e.message) } safe(() => store.after(at.id, at.turn, file, mark)) }
  })

  for (const [command, redo] of [['turn-undo', false], ['turn-redo', true]]) ctx.commands.register({
    name: command,
    description: redo ? 'Bring back the file changes an undo took' : 'Take back the file changes of a turn',
    input: { hint: '{"turn": 3}' },
    recordInput: false,
    handler: async ({ agent, rawInput }) => {
      const id = agent.session.id, { turn, files } = JSON.parse(rawInput.trim() || '{}')
      if (agent.session.header?.origin === 'subagent') return { kind: 'error', text: JSON.stringify({ error: 'helper' }) }
      if ((turn !== undefined && !Number.isSafeInteger(turn)) || (files !== undefined && !(Array.isArray(files) && files.length && files.every((f) => typeof f === 'string')))) return { kind: 'error', text: JSON.stringify({ error: 'arguments' }) }
      if ([...working.values()].includes(id)) return { kind: 'error', text: JSON.stringify({ error: 'running' }) }
      const r = await store.back(id, { turn, files, redo })
      if (r.files.length) agent.inject(note(JSON.stringify({ from: 'undo', text: `The person ${redo ? 'brought back' : 'took back'} the changes of turn ${r.turn} in these files; read them again before you rely on them:\n${r.files.join('\n')}` })))
      return { kind: r.blocked ? 'error' : 'success', text: JSON.stringify(r) }
    },
  })

  ctx.effect(() => {
    const sweep = () => { try { store.sweep() } catch (e) { log(e.message) } }
    sweep(); const t = setInterval(sweep, 86_400_000); t.unref?.()
    return () => clearInterval(t)
  }, 'turn-undo')
}
