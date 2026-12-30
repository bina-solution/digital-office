/**
 * repeat — a call that keeps getting the same answer is not run for ever (DGO-3360, requirement r04).
 *
 * The harness reminds a model that repeats itself, in words, at the 3rd, 5th and 8th identical call, and never stops it.
 * A model that does not listen goes on: every step of it is a paid request with the whole conversation in it. So:
 *
 *   - the SAME call (tool and arguments) that got the SAME answer `same` times in a row (8) is not run again: it is
 *     refused, and the refusal says what to do instead;
 *   - one that is asked for again all the same, `stubborn` times (4), ends the turn, with the reason written on it.
 *
 * Waiting is not a loop: an answer that changes (a counter, a log that grows) starts the count again, and so does any
 * other call, any word of a person, and a new turn (a scheduled wake that looks at the same thing every hour). The tools
 * that wait for a helper or a job answer «not yet» in the same words for as long as it takes: they are never counted.
 * Everything here is per conversation and in memory.
 */
const WAITS = new Set(['wait_agent', 'job_output'])

/** The same arguments whatever the order of their keys. */
export function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`
  if (value !== null && typeof value === 'object') return `{${Object.keys(value).sort().map((k) => `${JSON.stringify(k)}:${canonical(value[k])}`).join(',')}}`
  return JSON.stringify(value) ?? 'null'
}

/**
 * Install the fence.
 * @param ctx - the harness context.
 * @param options - `{same, stubborn, warn}`; `same: 0` leaves it off.
 */
export function fenceRepeats(ctx, { same = 8, stubborn = 4, warn = () => {} } = {}) {
  if (!(same > 0)) return
  /** session id → {call, answer, count, refused, said}: the run of identical calls it is in; `said`: refused in this step already. */
  const runs = new Map()
  const of = (exec) => (WAITS.has(exec.name) ? undefined : exec.agent?.session?.id)
  const refusing = new WeakSet()

  ctx.on('tools/pre-execute', async (exec, next) => {
    const run = runs.get(of(exec))
    if (run === undefined || run.count < same || run.call !== `${exec.name} ${canonical(exec.arguments)}`) return next()
    // calls side by side in one step are one insistence: the model has not read the refusal yet
    if (!run.said) run.refused += 1
    run.said = true
    refusing.add(exec)
    warn(`${exec.name} asked ${same + run.refused} times with the same answer: refused`)
    if (run.refused >= stubborn) {
      try {
        exec.agent.cancel({ kind: 'hook', reason: `אותה פעולה (${exec.name}) חזרה ${same + run.refused} פעמים עם אותה תשובה, ולכן העבודה נעצרה כאן.` }, { keepInbox: true })   // what waits in line is a person's, and stays
      } catch (error) {
        warn(`could not end the turn: ${String(error?.message ?? error)}`)
      }
    }
    return {
      kind: 'deny',
      reason: `This exact call already ran ${same} times in a row and answered the same every time, so it was not run again. ` +
        'Use the answer you have, try a different way, or tell the person what is missing. If you are waiting for something, ' +
        'wait inside one command, or end your turn and say what you are waiting for.',
    }
  })

  ctx.on('tools/post-execute', async (exec, result, next) => {
    const decision = await next()
    const id = of(exec)
    if (id !== undefined && !refusing.has(exec)) {
      const call = `${exec.name} ${canonical(exec.arguments)}`, answer = canonical(result?.content ?? result?.error ?? null)
      const run = runs.get(id)
      if (run !== undefined && run.call === call && run.answer === answer) run.count += 1
      else runs.set(id, { call, answer, count: 1, refused: 0, said: false })
    }
    return decision
  })

  // a person's word changes what is known: the same call after it is a new one
  ctx.on('agent/pre-step', ({ agent, messages }, next) => {
    const id = agent?.session?.id, run = runs.get(id)
    if (run !== undefined) run.said = false
    if ((messages ?? []).some((m) => m?.source?.kind === 'user')) runs.delete(id)
    return next()
  })
  ctx.on('session/event', (session, event) => { if (event?.type === 'turn/start' || event?.type === 'turn/end') runs.delete(session?.id) })
}
