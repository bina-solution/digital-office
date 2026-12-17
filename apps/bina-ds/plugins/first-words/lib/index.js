/**
 * first-words — a DeepSeek turn opens WITHOUT reasoning, so the model's first words come before any thinking (DGO-2758).
 *
 * The owner, msgs 2611 and 2670: the first letter must be the MODEL's, and fast. With thinking on, DeepSeek always
 * thinks before it writes: measured on the HP with the office's 17k-token context, the first answer text came 0.3–1.2 s
 * after the first thinking token (and msg 2668's first text 0.9 s after DeepSeek's first byte). With thinking off, the
 * first token IS text: 0.80–0.99 s after the request.
 *
 * So the first step of a turn runs with reasoning effort `off` — the opening words, and the first tool calls — and every
 * later step runs on the session's own effort again. The harness fixes a step's effort before it prepares the step and
 * refuses a change inside it («use agent.model.select() before step preparation», dsh-agent-loop agent.ts), and it
 * refuses a selection made from inside a session event («session append cannot reenter while another append is being
 * published», measured). So the two moments are the agent's own: when it starts running (`agent/status` → running,
 * emitted before its turn's first step is prepared) the plugin selects `off`; when that step's request has started
 * (its first `agent/assistant-stream` start frame: the step's selection is already fixed) — or when the agent stops,
 * if it never got there — it selects the session's own selection back, before the next step is prepared.
 * `agent.model.select` records the choice in the session alone; the office's default model is not touched (that is the
 * door's RPC, DGO-1731).
 *
 * A step after a bare one calls tools on a history whose first step has no thinking block; DeepSeek refuses that in
 * thinking mode (HTTP 400 «content[].thinking … must be passed back», measured), so customize.sh gives such a step an
 * empty thinking block when it is sent — accepted with thinking on and off alike (measured).
 *
 * Only for the providers named in config (`deepseek-official`): an effort `off` means something else, or nothing, on
 * other routes. A session already on `off` is left alone.
 */

/** The plugin's cordis id. */
export const name = '@bina/dsh-first-words'

/** The effort that sends no reasoning (dsh-llm-deepseek: `thinking: {type: disabled}`). */
export const BARE = 'off'

/**
 * @param ctx - the harness context.
 * @param config - `providers`: the routes whose first step opens bare (default `deepseek-official`).
 */
export function apply(ctx, config = {}) {
  const providers = new Set(Array.isArray(config.providers) ? config.providers : ['deepseek-official'])
  /** agent → the selection it had before its first step was opened bare */
  const opened = new WeakMap()
  const warn = (agent, message) => {
    process.stderr.write(`first-words: ${agent?.session?.id ?? '?'}: ${message}\n`)
  }

  const open = (agent) => {
    const cur = agent?.model?.current?.()
    if (!cur || !providers.has(cur.provider) || cur.reasoningEffort === BARE || opened.has(agent)) return
    try {
      agent.model.select({ ...cur, reasoningEffort: BARE })
      opened.set(agent, { ...cur })
    } catch (error) {
      warn(agent, `the first step keeps its reasoning (${String(error?.message ?? error)})`)
    }
  }

  const back = (agent) => {
    const before = agent ? opened.get(agent) : undefined
    if (before === undefined) return
    opened.delete(agent)
    try {
      agent.model.select(before)
    } catch (error) {
      warn(agent, `its reasoning was not selected back (${String(error?.message ?? error)})`)
    }
  }

  ctx.effect(function* () {
    ctx.on('agent/status', ({ agent, status }) => {
      if (status === 'running') open(agent)
      else back(agent)                       // stopped before its first request started: its own selection again
    })
    ctx.on('agent/assistant-stream', ({ agent, frame }) => {
      if (frame?.type === 'start') back(agent)    // the first step's request is fixed: the next steps think again
    })
  })
}
