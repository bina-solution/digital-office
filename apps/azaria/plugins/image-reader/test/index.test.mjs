// image-reader — a picture on a model without eyes is read by the same provider's model that has them (DGO-3644).
// The harness is replaced by its one seam: the `llm` service (listModels, resolveModelInfo, stream), with the
// catalog shape of the HP's live GLM sheet (12-18): glm-5.4 [text, image] first, glm-5.3 [text], glm-5.3-flash
// [text, image]; DeepSeek with no model that sees.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { apply, createReader, HOOK, INSTRUCTION } from '../lib/index.js'

const CATALOG = {
  glm: [
    { id: 'glm-5.4', inputModalities: ['text', 'image'], efforts: ['low', 'high', 'max'] },
    { id: 'glm-5.3', inputModalities: ['text'], efforts: ['low', 'high', 'max'] },
    { id: 'glm-5.3-flash', inputModalities: ['text', 'image'], efforts: ['low', 'high', 'max'] },
  ],
  'deepseek-official': [{ id: 'deepseek-flash', inputModalities: ['text'] }],
  undeclared: [{ id: 'mystery' }],
}

/** A fake `llm`: `answers[model]` is the reading text, or an Error the model's call ends with. */
function fakeLlm(answers = {}) {
  const calls = []
  const llm = {
    async listModels(provider) {
      if (!CATALOG[provider]) throw new Error(`no adapter registered for provider "${provider}"`)
      return CATALOG[provider].map((m) => ({ provider, id: m.id, name: m.id }))   // the catalog drops `input` (the issue's measurement)
    },
    async resolveModelInfo(provider, model) {
      const m = (CATALOG[provider] ?? []).find((x) => x.id === model)
      if (!m) throw new Error(`unknown model ${provider}/${model}`)
      return {
        provider, id: model, name: model,
        ...m.inputModalities ? { inputModalities: m.inputModalities } : {},
        ...m.efforts ? { reasoning: { efforts: m.efforts.map((id) => ({ id, name: id })) } } : {},
      }
    },
    stream(options) {
      calls.push(options)
      const answer = answers[options.model] ?? `reading by ${options.model}`
      return (async function* () {
        if (answer === HANG) {                                               // one that never answers: only its signal ends it
          await new Promise((resolve) => options.signal?.addEventListener('abort', resolve, { once: true }))
          yield { type: 'finish', reason: { kind: 'aborted', failure: { code: 'ABORTED', message: 'This operation was aborted' } } }
          return
        }
        if (answer === DEAF) { await new Promise(() => {}); return }        // one that does not even hear its signal
        if (answer instanceof Error) {
          yield { type: 'finish', reason: { kind: 'error', failure: { code: 'RATE_LIMITED', message: answer.message } } }
          return
        }
        if (typeof answer === 'object') {                                    // {wait?, text, finish?}: takes its time, or is cut short
          if (answer.wait) await answer.wait
          yield { type: 'text-delta', index: 0, text: answer.text }
          yield { type: 'finish', reason: { kind: answer.finish ?? 'stop' } }
          return
        }
        yield { type: 'block-start', index: 0, blockType: 'reasoning' }
        yield { type: 'reasoning-delta', index: 0, text: 'looking…' }
        yield { type: 'block-start', index: 1, blockType: 'text' }
        yield { type: 'text-delta', index: 1, text: answer.slice(0, 5) }
        yield { type: 'text-delta', index: 1, text: answer.slice(5) }
        yield { type: 'finish', reason: { kind: 'stop' } }
      })()
    },
  }
  return { llm, calls }
}

const HANG = Symbol('hang')
const DEAF = Symbol('deaf')
const idOf = (call) => call.messages[0].content[1].attachment.attachmentId
const image =(id = 'att-1') => ({ type: 'image', attachment: { attachmentId: id, mediaType: 'image/jpeg', bytes: 53518, width: 591, height: 1280, name: 'tg-5737' } })
const history = (...images) => [
  { role: 'user', content: [{ type: 'text', text: 'מה המחיר של GLM-5.3-Flash?' }] },
  { role: 'tool', content: [{ type: 'text', text: '<path>/tmp/tg-5737</path>' }, ...images] },
]
const quiet = { log: () => {} }

test('a picture on glm-5.3 is read by glm-5.4, the first GLM model in the catalog that sees, and nothing else changes', async () => {
  const { llm, calls } = fakeLlm({ 'glm-5.4': 'GLM-5.3-Flash input=$0.15 cached=$0.03' })
  const r = createReader(() => llm, quiet)
  const before = history(image())
  const after = await r.project(before, { provider: 'glm', model: 'glm-5.3' })
  assert.equal(calls.length, 1)
  assert.equal(calls[0].provider, 'glm')                     // the same provider — never another
  assert.equal(calls[0].model, 'glm-5.4')
  assert.equal(calls[0].reasoningEffort, 'low')             // GLM refuses thinking off (1210, measured); the least it takes
  assert.equal(calls[0].sessionId, undefined)               // a reading is no session's step: no session listener runs on it
  assert.deepEqual(calls[0].messages[0].content, [{ type: 'text', text: INSTRUCTION }, image()])
  assert.equal(after[0], before[0])                         // a message without an image is the same object
  const place = after[1].content[1]
  assert.equal(place.type, 'text')
  assert.match(place.text, /this conversation's model \(glm\/glm-5\.3\) takes no images; the same provider's glm\/glm-5\.4 read it/)
  assert.match(place.text, /GLM-5\.3-Flash input=\$0\.15 cached=\$0\.03$/)
  assert.deepEqual(before[1].content[1], image())           // the history itself keeps the image
})

test('a reader that fails hands the picture to the next one of the same provider', async () => {
  const { llm, calls } = fakeLlm({ 'glm-5.4': new Error('429 Insufficient balance or no resource package') })
  const after = await createReader(() => llm, quiet).project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.deepEqual(calls.map((c) => c.model), ['glm-5.4', 'glm-5.3-flash'])
  assert.match(after[1].content[1].text, /glm\/glm-5\.3-flash read it/)
})

test('when no reader can read it, the image becomes a line that says so — and it is not asked again at once', async () => {
  let t = 1_000
  const { llm, calls } = fakeLlm({ 'glm-5.4': new Error('429 one'), 'glm-5.3-flash': new Error('429 two') })
  const r = createReader(() => llm, { ...quiet, now: () => t })
  const after = await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.match(after[1].content[1].text, /could not read it \(glm-5\.4: 429 one; glm-5\.3-flash: 429 two\)\. Tell the user the picture was not read/)
  await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })       // the next step of the same turn
  assert.equal(calls.length, 2)                                                  // not asked again inside five minutes
  t += 301_000
  await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.equal(calls.length, 4)                                                  // after them, both are asked again
})

test('one budget per picture: readers that never answer end inside it, the next ones are not even started', async () => {
  const { llm, calls } = fakeLlm({ 'glm-5.4': HANG, 'glm-5.3-flash': HANG })
  const started = Date.now()
  const after = await createReader(() => llm, { ...quiet, readMs: 80 }).project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.ok(Date.now() - started < 2_000, `ended in ${Date.now() - started} ms`)
  assert.deepEqual(calls.map((c) => c.model), ['glm-5.4'])
  assert.match(after[1].content[1].text, /could not read it \(glm-5\.4: This operation was aborted; glm-5\.3-flash: no time left of the 0\.08 s\)/)
})

test('a stream that does not end on its signal is cut off a grace after the budget', async () => {
  const { llm } = fakeLlm({ 'glm-5.4': DEAF })
  const after = await createReader(() => llm, { ...quiet, readMs: 40, graceMs: 40 }).project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.match(after[1].content[1].text, /could not read it \(the reading took over 0\.08 s\)/)
})

test('at most two readings of a provider at once, the newest picture first', async () => {
  let release
  const { llm, calls } = fakeLlm({ 'glm-5.4': { wait: new Promise((r) => { release = r }), text: 'read' } })
  const r = createReader(() => llm, quiet)
  const done = r.project(history(image('a'), image('b'), image('c')), { provider: 'glm', model: 'glm-5.3' })
  await new Promise((res) => setTimeout(res, 20))
  assert.deepEqual(calls.map(idOf), ['c', 'b'])                                   // two at once, the newest first
  release()
  const after = await done
  assert.deepEqual(calls.map(idOf), ['c', 'b', 'a'])                              // the third when a slot was free
  assert.equal(after[1].content.filter((b) => b.type === 'text' && /read it for you:\]\nread$/.test(b.text)).length, 3)
})

test('a step waits for its pictures one budget at most: what is not read yet is said to be on its way, and comes later', async () => {
  let release
  const { llm, calls } = fakeLlm({ 'glm-5.4': { wait: new Promise((r) => { release = r }), text: 'the table' } })
  const r = createReader(() => llm, { ...quiet, waitMs: 50 })
  const first = await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.match(first[1].content[1].text, /still reading it — its reading comes in a later step\. Do not guess/)
  release()
  const next = await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.match(next[1].content[1].text, /glm\/glm-5\.4 read it for you:\]\nthe table$/)
  assert.equal(calls.length, 1)
})

test('a reading cut short at the reader\'s output limit says so', async () => {
  const { llm } = fakeLlm({ 'glm-5.4': { text: '| a | b |', finish: 'max-tokens' } })
  const after = await createReader(() => llm, quiet).project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.match(after[1].content[1].text, /\| a \| b \|\n\[the reading was cut short: glm-5\.4 reached its output limit\]$/)
})

test('a stopped turn does not leave the picture unread for the next: the reading goes on, and is kept', async () => {
  let release
  const { llm, calls } = fakeLlm({ 'glm-5.4': { wait: new Promise((r) => { release = r }), text: 'the table' } })
  const r = createReader(() => llm, quiet)
  const stop = new AbortController()
  const h = history(image())
  const first = r.project(h, { provider: 'glm', model: 'glm-5.3', signal: stop.signal })
  await new Promise((res) => setTimeout(res, 20))
  stop.abort()                                                                    // the owner pressed stop mid-reading
  assert.equal(await first, h)                                                    // that call gets its messages back untouched
  release()
  const next = await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.match(next[1].content[1].text, /glm\/glm-5\.4 read it for you:\]\nthe table$/)
  assert.equal(calls.length, 1)                                                   // the same reading, not a second call
})

test('a catalog row the harness cannot resolve is left out, not the whole provider', async () => {
  const { llm, calls } = fakeLlm()
  const resolve = llm.resolveModelInfo
  llm.resolveModelInfo = async (provider, model) => { if (model === 'glm-5.4') throw new Error('unknown model'); return resolve(provider, model) }
  const r = createReader(() => llm, quiet)
  assert.deepEqual(await r.readersFor('glm', 'glm-5.3'), ['glm-5.3-flash'])
  const after = await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.equal(calls[0].model, 'glm-5.3-flash')
  assert.match(after[1].content[1].text, /glm\/glm-5\.3-flash read it/)
})

test('a message whose content is plain text is passed as it is, beside the one that is replaced', async () => {
  const { llm } = fakeLlm()
  const plain = { role: 'user', content: 'a plain string' }
  const after = await createReader(() => llm, quiet).project([plain, ...history(image())], { provider: 'glm', model: 'glm-5.3' })
  assert.equal(after[0], plain)
  assert.match(after[2].content[1].text, /read it for you/)
})

test('a reading is kept: the steps after it send the same text without a second call', async () => {
  const { llm, calls } = fakeLlm()
  const r = createReader(() => llm, quiet)
  const one = await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  const two = await r.project(history(image()), { provider: 'glm', model: 'glm-5.3' })
  assert.equal(calls.length, 1)
  assert.deepEqual(one, two)
})

test('two pictures are two readings', async () => {
  const { llm, calls } = fakeLlm()
  const after = await createReader(() => llm, quiet).project(history(image('a'), image('b')), { provider: 'glm', model: 'glm-5.3' })
  assert.equal(calls.length, 2)
  assert.equal(after[1].content.filter((b) => b.type === 'text' && b.text.startsWith('[image')).length, 2)
})

test('a provider with no model that sees, a model that sees, and a model that declares nothing are left as they are', async () => {
  const { llm, calls } = fakeLlm()
  const r = createReader(() => llm, quiet)
  for (const [provider, model] of [['deepseek-official', 'deepseek-flash'], ['glm', 'glm-5.4'], ['undeclared', 'mystery']]) {
    const h = history(image())
    assert.equal(await r.project(h, { provider, model }), h, `${provider}/${model}`)
    assert.equal(await r.reads(provider, model), false, `${provider}/${model}`)
  }
  assert.equal(calls.length, 0)
})

test('the gates may let a picture in on glm-5.3, never on a provider that has no eyes', async () => {
  const { llm } = fakeLlm()
  const r = createReader(() => llm, quiet)
  assert.equal(await r.reads('glm', 'glm-5.3'), true)
  assert.deepEqual(await r.readersFor('glm', 'glm-5.3'), ['glm-5.4', 'glm-5.3-flash'])
  assert.equal(await r.reads('deepseek-official', 'deepseek-flash'), false)
  assert.equal(await r.reads('nowhere', 'x'), false)                  // an unknown provider: refused as before, never thrown
})

test('a failure of the reader itself leaves the messages to the harness\'s placeholder', async () => {
  const llm = { resolveModelInfo: async () => { throw new Error('boom') } }
  const h = history(image())
  assert.equal(await createReader(() => llm, quiet).project(h, { provider: 'glm', model: 'glm-5.3' }), h)
  assert.equal(await createReader(() => undefined, quiet).project(h, { provider: 'glm', model: 'glm-5.3' }), h)
})

test('apply installs the reader where the gates look, and its disposal takes it away', () => {
  const disposers = []
  const ctx = { get: () => fakeLlm().llm, effect: (fn) => { const d = fn(); if (typeof d === 'function') disposers.push(d) } }
  apply(ctx)
  assert.equal(typeof globalThis[HOOK]?.project, 'function')
  assert.equal(typeof globalThis[HOOK]?.reads, 'function')
  disposers.forEach((d) => d())
  assert.equal(globalThis[HOOK], undefined)
})

test('BINA_IMAGE_READER_DISABLED=1 installs nothing', () => {
  process.env.BINA_IMAGE_READER_DISABLED = '1'
  const origWrite = process.stderr.write
  process.stderr.write = () => true
  try {
    apply({ get: () => undefined, effect: () => { throw new Error('must not install') } })
  } finally {
    process.stderr.write = origWrite
    delete process.env.BINA_IMAGE_READER_DISABLED
  }
  assert.equal(globalThis[HOOK], undefined)
})
