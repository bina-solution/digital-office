/**
 * image-reader — a picture in a conversation whose model takes no images is read by the SAME provider's model
 * that does, and the conversation's model answers from that reading (DGO-3644, msgs 5740/5748/5763).
 *
 * WHY. 12-17, session b83cf2ee («@glm», glm-5.3): the owner's screenshot hit read_image → IMAGE_UNSUPPORTED_MODEL;
 * the session decided «no GLM model sees» and moved the work to Gemini. The owner: «לא ביקשתי שתשתמש בספק אחר»
 * (5748), «תחליף לגלם שיש לו ראייה» (5740). Z.ai's glm-5.4 and glm-5.3-flash read that very picture correctly
 * (measured 12-18 00:26Z) — the provider had the eyes; the harness only knew to refuse. The persona's rule
 * (DGO-3638) made a session do the move by hand in five commands, and a model switch moved the office's default
 * on the way (DGO-3645). This does the move inside the harness, for every way a picture arrives.
 *
 * WHERE. The harness refuses a picture on a route whose model declares `input` without `image` in three places —
 * the prompt's admission (a picture pasted on the screen), the read_image tool (a file the session opened: every
 * photo from the group arrives that way) and, at dispatch, it swaps each image of the history for a placeholder
 * line. customize.sh puts one question to this reader in each (§ "the same provider's eyes"): the two gates let
 * the picture in when `reads()` says it can be read, and the dispatch hands its messages to `project()` first,
 * which replaces each image with what the reader saw. The session keeps its own model and the image stays in its
 * history as it was — a later step on a model that sees gets the picture itself.
 *
 * WHICH MODEL READS. Only the provider the conversation is on — never another (the owner's rule, msg 5748) —
 * and its models in the catalog's own order (the Models page's order, the office's preference), those that
 * declare `image` input. One that fails (a 429, a timeout) hands the picture to the next, all of them inside one
 * budget per picture; when none can read it, the image becomes a line that says so and why, so the model tells
 * the owner instead of guessing. A provider with no model that sees changes nothing: the gates refuse as they
 * always did. At most two pictures of one provider are read at once, the newest first (a history of twenty
 * pictures sent at once would be twenty 429s), and a step waits for its pictures one budget at most: what is not
 * read by then is said to be on its way, and its reading is in a later step.
 *
 * COST. A reading is one call per picture (~1–3k tokens in, ~1k out), kept per attachment and provider for the
 * life of the process, so the steps after it send the same text (and the provider's prompt cache still holds).
 * It is not on the session's cost line: the meter counts the session's own steps.
 *
 * Disable with `BINA_IMAGE_READER_DISABLED=1`.
 */

/** The plugin's cordis id. */
export const name = '@bina/dsh-image-reader'
/** The model catalog and the call it makes. */
export const inject = ['llm']

/** Where the harness's patched gates find this reader (customize.sh, § "the same provider's eyes"). */
export const HOOK = Symbol.for('bina.image-reader')

/** What the reading model is asked. The answer is all the conversation's model will know of the picture. */
export const INSTRUCTION = [
  'Another model, which cannot see images, will answer the user from your words alone. Write down everything this image shows, faithfully:',
  '1. Every piece of text, exactly as written and in its own language (Hebrew stays Hebrew), in reading order.',
  '2. Every table as a Markdown table — all of its rows and columns, with numbers, currencies and dates exactly as shown.',
  '3. Then, briefly, what else is there: the kind of image (screenshot, photo, document, chart…), its layout, and anything that is not text but matters.',
  'Do not summarise, translate, guess, or add anything that is not in the image.',
].join('\n')

const OFF = new Set(['1', 'true', 'yes', 'on'])
const CATALOG_MS = 60_000          // how long one provider's list of readers is reused
const ASK_MS = 10_000              // a gate's question never waits longer (the catalog is local: milliseconds)
const READ_MS = 150_000            // one picture's whole budget, across every reader (a GLM reading thinks first: 10–40 s)
const GRACE_MS = 5_000             // past the budget, a reading ends even if its stream does not end on its signal
const FAILED_MS = 300_000          // a picture no reader could read is not asked again for this long
const KEPT = 256                   // readings (and failures) kept, oldest out first
const PARALLEL = 2                 // readings of one provider at once

/** `promise`, or a rejection once `ms` have passed. */
function within(promise, ms, what) {
  let timer
  const late = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`${what} took over ${ms / 1000} s`)), ms) })
  return Promise.race([promise, late]).finally(() => clearTimeout(timer))
}

/** `promise`, or a rejection when THIS caller's signal aborts — a shared reading goes on for the others. */
function until(promise, signal) {
  if (signal === undefined) return promise
  if (signal.aborted) return Promise.reject(signal.reason ?? new Error('aborted'))
  let off
  const stop = new Promise((_, reject) => {
    off = () => reject(signal.reason ?? new Error('aborted'))
    signal.addEventListener('abort', off, { once: true })
  })
  return Promise.race([promise, stop]).finally(() => signal.removeEventListener('abort', off))
}

/**
 * The reader over one `llm` service.
 * @param {() => any} llmOf - the harness's `llm` service (`listModels`, `resolveModelInfo`, `stream`), read per call.
 * @param {{log?: (line: string) => void, now?: () => number, readMs?: number, graceMs?: number, waitMs?: number,
 *   parallel?: number}} [options] - `waitMs`, how long one step waits for its pictures, is readMs + 2 graces unless
 *   given: a picture read at once always ends (read, or failed) before its step stops waiting.
 * @returns {{reads: Function, project: Function, readersFor: Function}}
 */
export function createReader(llmOf, options = {}) {
  const log = options.log ?? ((line) => process.stderr.write(`image-reader: ${line}\n`))
  const now = options.now ?? Date.now
  const readMs = options.readMs ?? READ_MS
  const graceMs = options.graceMs ?? GRACE_MS
  const waitMs = options.waitMs ?? readMs + 2 * graceMs
  const parallel = options.parallel ?? PARALLEL
  /** provider → {at, models: Promise<string[]>} — the provider's models that take images, catalog order */
  const catalogs = new Map()
  /** `${attachmentId}|${provider}` → Promise<{text, reader}> — a reading in flight or done */
  const readings = new Map()
  /** the same key → {at, why} — a picture no reader could read, not asked again for FAILED_MS */
  const failed = new Map()
  /** provider → {active, waiting} — the readings of one provider that run now, and those that wait their turn */
  const lanes = new Map()

  /** A slot of the provider's lane: resolves, once one is free, to the function that gives it back. */
  function take(provider) {
    let lane = lanes.get(provider)
    if (lane === undefined) lanes.set(provider, (lane = { active: 0, waiting: [] }))
    const give = () => {
      const next = lane.waiting.shift()
      if (next !== undefined) next()        // the slot passes to the next in line
      else lane.active--
    }
    if (lane.active < parallel) { lane.active++; return Promise.resolve(give) }
    return new Promise((resolve) => lane.waiting.push(() => resolve(give)))
  }

  /**
   * Whether one exact route declares its input and leaves `image` out — the case the harness refuses. Read from
   * `resolveModelInfo`, the very value the three seams read, so a reader is never a model they call blind: the
   * reading's own call is never handed back here (it would wait on itself).
   */
  async function blind(llm, provider, model) {
    const info = await within(llm.resolveModelInfo(provider, model), ASK_MS, `${provider}/${model}'s model info`)
    return Array.isArray(info?.inputModalities) && !info.inputModalities.includes('image')
  }

  /** The provider's models that take images, in the catalog's order — `model` itself left out. */
  async function readersFor(provider, model) {
    const llm = llmOf()
    if (llm === undefined) return []
    let entry = catalogs.get(provider)
    if (entry === undefined || now() - entry.at > CATALOG_MS) {
      const models = (async () => {
        const listed = await llm.listModels(provider)
        const seeing = []
        for (const m of Array.isArray(listed) ? listed : []) {
          try {
            const info = await llm.resolveModelInfo(provider, m.id)
            if (Array.isArray(info?.inputModalities) && info.inputModalities.includes('image')) seeing.push(m.id)
          } catch (error) {
            log(`${provider}/${m?.id}: left out of the readers (${messageOf(error)})`)   // one bad row is not the provider
          }
        }
        return seeing
      })()
      entry = { at: now(), models }
      catalogs.set(provider, entry)
      models.catch(() => { if (catalogs.get(provider) === entry) catalogs.delete(provider) })
    }
    return (await within(entry.models, ASK_MS, `${provider}'s model list`)).filter((id) => id !== model)
  }

  /**
   * The gates' question: may a picture into a conversation on this route? Only when the route declares no image
   * input AND its provider has a model that reads one. Never throws, never waits past ASK_MS twice — a gate that
   * cannot ask refuses as it did.
   */
  async function reads(provider, model) {
    try {
      const llm = llmOf()
      if (llm === undefined || !(await blind(llm, provider, model))) return false
      return (await readersFor(provider, model)).length > 0
    } catch (error) {
      log(`${provider}/${model}: could not tell whether a picture can be read (${messageOf(error)})`)
      return false
    }
  }

  /** One reading by one model: the instruction and the image, the answer's text. */
  async function readWith(llm, provider, reader, image, signal) {
    const info = await llm.resolveModelInfo(provider, reader, signal)
    const efforts = info?.reasoning?.efforts?.map((e) => e.id) ?? []
    const effort = ['low', 'minimal'].find((e) => efforts.includes(e))
    const call = {
      provider,
      model: reader,
      messages: [{ role: 'user', content: [{ type: 'text', text: INSTRUCTION }, image] }],
      ...effort === undefined ? {} : { reasoningEffort: effort },
      signal,
    }
    const texts = new Map()
    let finish
    for await (const chunk of llm.stream(call)) {
      if (chunk?.type === 'text-delta') texts.set(chunk.index, (texts.get(chunk.index) ?? '') + chunk.text)
      else if (chunk?.type === 'block-end' && chunk.block?.type === 'text') texts.set(chunk.index, chunk.block.text)
      else if (chunk?.type === 'finish') finish = chunk.reason
    }
    if (finish?.kind === 'error' || finish?.kind === 'aborted') {
      throw new Error(finish.failure?.message ?? finish.kind)
    }
    const text = [...texts.entries()].sort((a, b) => a[0] - b[0]).map(([, t]) => t).join('\n').trim()
    if (text === '') throw new Error(`${reader} answered no text`)
    if (finish?.kind === 'max-tokens') return `${text}\n[the reading was cut short: ${reader} reached its output limit]`
    return text
  }

  /** Each reader in turn until one answers, inside the budget's signal. Rejects with every reader's reason. */
  async function readEach(llm, provider, model, readers, image, budget) {
    const why = []
    for (const reader of readers) {
      if (budget.aborted) { why.push(`${reader}: no time left of the ${readMs / 1000} s`); continue }
      try {
        const text = await readWith(llm, provider, reader, image, budget)
        log(`${provider}/${model}: ${image.attachment.attachmentId} read by ${provider}/${reader} (${text.length} chars)`)
        return { text, reader }
      } catch (error) {
        why.push(`${reader}: ${messageOf(error)}`)
        log(`${provider}/${model}: ${provider}/${reader} could not read ${image.attachment.attachmentId} (${messageOf(error)})`)
      }
    }
    throw new Error(why.length ? why.join('; ') : `no model of ${provider} takes images`)
  }

  /**
   * The reading of one image, shared by every caller that carries it: each reader in turn until one answers,
   * all of them inside ONE budget (readMs) that starts when the provider's lane has a slot for it. It belongs to
   * no caller — no caller's stop ends it — so a turn that is stopped does not leave the picture unread for the
   * next. Rejects with every reader's reason.
   */
  function readingOf(provider, model, image) {
    const key = `${image.attachment.attachmentId}|${provider}`
    const done = readings.get(key)
    if (done !== undefined) return done
    const promise = (async () => {
      const llm = llmOf()
      const readers = await readersFor(provider, model)
      const give = await take(provider)
      // An explicit timer, cleared when the reading ends: AbortSignal.timeout's timer is unref'd, so a reading
      // that waits on nothing else would let the process (or a test) end before the budget runs out.
      const stop = new AbortController()
      const timer = setTimeout(() => stop.abort(new Error(`the ${readMs / 1000} s budget ran out`)), readMs)
      try {
        // …and a hard end a grace after it, for a stream that does not end on its signal (it frees the slot)
        return await within(readEach(llm, provider, model, readers, image, stop.signal), readMs + graceMs, 'the reading')
      } finally {
        clearTimeout(timer)
        give()
      }
    })()
    readings.set(key, promise)
    while (readings.size > KEPT) readings.delete(readings.keys().next().value)
    promise.then(
      () => failed.delete(key),
      (error) => {
        failed.delete(key)
        failed.set(key, { at: now(), why: messageOf(error).slice(0, 400) })
        while (failed.size > KEPT) failed.delete(failed.keys().next().value)
        if (readings.get(key) === promise) readings.delete(key)
      },
    )
    return promise
  }

  /** The text that stands where the image was. */
  function placeOf(image, provider, model, outcome) {
    const a = image.attachment ?? {}
    const what = `${a.name ?? a.attachmentId ?? 'image'}${a.width && a.height ? `, ${a.width}x${a.height}` : ''}`
    const head = `[image ${what} — this conversation's model (${provider}/${model}) takes no images`
    if (outcome.text !== undefined) return `${head}; the same provider's ${provider}/${outcome.reader} read it for you:]\n${outcome.text}`
    if (outcome.pending) return `${head}; the same provider's image models are still reading it — its reading comes in a later step. Do not guess what it shows.]`
    return `${head}, and the same provider's image models could not read it (${outcome.why}). Tell the user the picture was not read and why; do not guess what it shows.]`
  }

  /**
   * The dispatch's question: these messages, each image replaced by its reading. Never throws — what it cannot
   * replace stays an image, and the harness's own placeholder takes it as before.
   * @param {Array<{content: Array<any>}>} messages - the call's messages, after the harness's file projection.
   * @param {{provider: string, model: string, signal?: AbortSignal}} call - the route the messages go to.
   */
  async function project(messages, call) {
    const { provider, model, signal } = call
    try {
      const llm = llmOf()
      if (llm === undefined || !(await blind(llm, provider, model))) return messages
      if ((await readersFor(provider, model)).length === 0) return messages
      const images = []
      for (const message of messages) {
        if (!Array.isArray(message?.content)) continue
        for (const block of message.content) if (block?.type === 'image' && block.attachment?.attachmentId) images.push(block)
      }
      if (images.length === 0) return messages
      const outcomes = new Map()
      // the newest first: the lane takes them in this order, so the picture just sent is read before the old ones
      const all = [...images].reverse().map(async (image) => {
        const key = `${image.attachment.attachmentId}|${provider}`
        const gaveUp = failed.get(key)
        if (gaveUp !== undefined && now() - gaveUp.at < FAILED_MS && !readings.has(key)) { outcomes.set(image, { why: gaveUp.why }); return }
        try {
          outcomes.set(image, await readingOf(provider, model, image))
        } catch (error) {
          outcomes.set(image, { why: messageOf(error).slice(0, 400) })
        }
      })
      try {
        await within(until(Promise.all(all), signal), waitMs, 'the readings')
      } catch {
        if (signal?.aborted) return messages              // this call was stopped; the readings go on for the next
      }
      for (const image of images) if (!outcomes.has(image)) outcomes.set(image, { pending: true })   // past waitMs
      return messages.map((message) => {
        if (!Array.isArray(message?.content) || !message.content.some((b) => outcomes.has(b))) return message
        const content = message.content.map((b) => (outcomes.has(b) ? { type: 'text', text: placeOf(b, provider, model, outcomes.get(b)) } : b))
        return { ...message, content }
      })
    } catch (error) {
      log(`${provider}/${model}: the images go to the model as the harness's placeholder (${messageOf(error)})`)
      return messages
    }
  }

  return { reads, project, readersFor }
}

/** An error's message, or what was thrown. */
function messageOf(error) {
  return String(error?.message ?? error)
}

/**
 * Install the reader where the harness's patched gates look for it.
 * @param ctx - the harness context; `llm` is injected.
 */
export function apply(ctx) {
  if (OFF.has(String(process.env.BINA_IMAGE_READER_DISABLED ?? '').trim().toLowerCase())) {
    process.stderr.write('image-reader: disabled by BINA_IMAGE_READER_DISABLED — a picture on a model without eyes is refused\n')
    return
  }
  const reader = createReader(() => ctx.get('llm'))
  ctx.effect(() => {
    globalThis[HOOK] = reader
    return () => { if (globalThis[HOOK] === reader) delete globalThis[HOOK] }
  })
}
