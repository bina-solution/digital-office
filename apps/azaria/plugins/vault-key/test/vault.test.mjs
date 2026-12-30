/**
 * The vault source's own rules, tested without a vault: what a stored value means, what one lease's
 * environment yields for a reference, and how long a lease is reused. The harness-side behaviour
 * (`resolve`/`describe`) is a thin layer over these, and the app's acceptance run
 * (`/tmp/vault-key-acceptance.mjs` in the built image) exercises the real service.
 *
 *   node --test apps/azaria/plugins/vault-key/test/
 */

import test from 'node:test'
import assert from 'node:assert/strict'

import { VaultSource, isPlaceholder, secretFrom, vaultBindingFor, vaultConnectionOf } from '../lib/vault.mjs'

test('a literal key is not a binding', () => {
  assert.equal(vaultConnectionOf('sk-ebea1234'), undefined)
  assert.equal(vaultConnectionOf(''), undefined)
  assert.equal(vaultConnectionOf(undefined), undefined)
  assert.equal(vaultConnectionOf(42), undefined)
})

test('a binding names one connection and nothing else', () => {
  assert.equal(vaultConnectionOf('vault:deepseek-key'), 'deepseek-key')
  assert.equal(vaultConnectionOf('  vault:n8n-postgres '), undefined, 'whitespace is not a binding')
  assert.equal(vaultConnectionOf('vault:'), undefined)
  assert.equal(vaultConnectionOf('vault:DeepSeek'), undefined, 'connection ids are lowercase')
  assert.equal(vaultConnectionOf('vault:../etc/passwd'), undefined, 'a binding cannot be a path')
  assert.equal(vaultBindingFor('deepseek-key'), 'vault:deepseek-key')
  assert.throws(() => vaultBindingFor('not a connection'), TypeError)
})

test('a lease yields the value the reference names', () => {
  assert.equal(secretFrom({ DEEPSEEK_API_KEY: 'sk-1' }, 'DEEPSEEK_API_KEY'), 'sk-1')
  assert.equal(secretFrom({ OTHER: 'x' }, 'DEEPSEEK_API_KEY'), 'x', 'one field answers any reference')
  assert.equal(secretFrom({ A: 'x', B: 'y' }, 'A'), 'x')
  assert.equal(secretFrom({ A: 'x', B: 'y' }, 'C'), undefined, 'two fields and no match = no answer')
  assert.equal(secretFrom({ DEEPSEEK_API_KEY: '' }, 'DEEPSEEK_API_KEY'), undefined, 'an empty value is absent')
  assert.equal(secretFrom({}, 'DEEPSEEK_API_KEY'), undefined)
  assert.equal(secretFrom(undefined, 'DEEPSEEK_API_KEY'), undefined)
})

/** A VaultSource whose transport is a test double. */
function source(answers, { cacheSeconds = 30 } = {}) {
  const calls = []
  const vault = new VaultSource({ url: 'http://vault.test', service: 'azaria', cacheSeconds, timeoutMs: 500 })
  vault.fetchLease = async (connection) => {
    calls.push(connection)
    const answer = typeof answers === 'function' ? answers(connection, calls.length) : answers
    return answer
  }
  return { vault, calls }
}

test('a lease is reused for its lifetime, and asked again after it', async () => {
  const { vault, calls } = source({ ok: true, env: { DEEPSEEK_API_KEY: 'sk-1' } }, { cacheSeconds: 0 })
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  assert.deepEqual(calls, ['deepseek-key'])
  // cacheSeconds 0 means the next read is a new lease — a rotation reaches the next request.
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  assert.deepEqual(calls, ['deepseek-key', 'deepseek-key'])
})

test('a cached lease serves the second read without touching the vault', async () => {
  const { vault, calls } = source({ ok: true, env: { DEEPSEEK_API_KEY: 'sk-1' } })
  await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key')
  await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key')
  assert.deepEqual(calls, ['deepseek-key'])
})

test('a refused lease is an error, not "no key"', async () => {
  const reason = "'deepseek-key' is not in azaria's declared connections[]"
  const { vault } = source({ ok: false, reason })
  await assert.rejects(() => vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), /could not be read.*not in azaria/u)
  const state = await vault.state('deepseek-key')
  assert.equal(state.configured, false)
  assert.equal(state.reason, reason, 'the refusal the vault gave is kept, verbatim')
})

test('an empty connection reads as unconfigured and says nothing else', async () => {
  const { vault } = source({ ok: true, env: {} })
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), undefined)
  assert.equal((await vault.state('deepseek-key')).configured, false)
})

test('concurrent reads share one lease', async () => {
  const { vault, calls } = source({ ok: true, env: { DEEPSEEK_API_KEY: 'sk-1' } })
  await Promise.all([
    vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'),
    vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'),
    vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'),
  ])
  assert.deepEqual(calls, ['deepseek-key'])
})

test('a failed lease is not remembered: the next read asks again', async () => {
  // DGO-2758: one 500 from the broker was served from memory to all five retries of a turn
  const { vault, calls } = source((_, n) => (n === 1 ? { ok: false, reason: 'HTTP 500' } : { ok: true, env: { DEEPSEEK_API_KEY: 'sk-1' } }))
  await assert.rejects(() => vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), /HTTP 500/u)
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  assert.deepEqual(calls, ['deepseek-key', 'deepseek-key'])
  vault.forget('deepseek-key')
})

test('a grant with no value in it is not kept: the next read asks again', async () => {
  // DGO-2758, 17:27:25Z: the broker answered 200 with an empty connection, and the kept grant read as «no API key»
  const { vault, calls } = source((_, n) => (n === 1 ? { ok: true, env: {} } : { ok: true, env: { DEEPSEEK_API_KEY: 'sk-1' } }))
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), undefined)
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  assert.deepEqual(calls, ['deepseek-key', 'deepseek-key'])
  vault.forget('deepseek-key')
})

// the clock is the test's own: a lease of 0.2 s ran out between two lines of it on a machine at a load of 100 (DGO-3360)
function clock(t) {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'], now: Date.now() })
  return async (ms) => { t.mock.timers.tick(ms); for (let i = 0; i < 5; i++) await new Promise((done) => setImmediate(done)) }
}

test('a kept lease that is read is renewed in the background, before a request needs it', async (t) => {
  const pass = clock(t)
  const { vault, calls } = source((_, n) => ({ ok: true, env: { DEEPSEEK_API_KEY: `sk-${n}` } }), { cacheSeconds: 0.2 })
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  await pass(20)
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1', 'read inside its life')
  await pass(130)                                           // past half its life: the renewal ran
  assert.deepEqual(calls, ['deepseek-key', 'deepseek-key'])
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-2', 'served from the renewal, not asked again')
  vault.forget('deepseek-key')
})

test('a lease nobody reads is not renewed: at rest the vault is not asked (DGO-3549)', async (t) => {
  const pass = clock(t)
  // 2026-12-17: three keys renewed every 150 s, read or not, were 72 of the HP's 84 vault reads an hour at rest
  const { vault, calls } = source((_, n) => ({ ok: true, env: { DEEPSEEK_API_KEY: `sk-${n}` } }), { cacheSeconds: 0.2 })
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  await pass(120)                                           // past half its life, nobody read it (80 ms to its end)
  assert.deepEqual(calls, ['deepseek-key'], 'its renewal did not ask')
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1', 'read inside its life: served as kept…')
  assert.deepEqual(calls, ['deepseek-key', 'deepseek-key'], '…and renewed in the background at once')
  await pass(300)                                           // past the renewed lease's life, nobody reading
  assert.equal(calls.length, 2, 'nothing asked at rest')
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-3', 'a read after its life asks, as the first did')
  vault.forget('deepseek-key')
})

test('a renewal the vault does not answer keeps the grant to the end of its life; a refusal drops it', async () => {
  // DGO-2758, 19:44Z: the loaded HP's broker answered after the timeout for minutes, and each renewal dropped a valid key
  const silent = source((_, n) => (n === 1 ? { ok: true, env: { DEEPSEEK_API_KEY: 'sk-1' } }
    : { ok: false, reason: 'the connections app did not answer', passing: true }), { cacheSeconds: 30 })
  assert.equal(await silent.vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  await silent.vault.ask('deepseek-key')                           // the renewal: no answer
  assert.equal(await silent.vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1', 'still inside its 30 s')
  assert.deepEqual(silent.calls, ['deepseek-key', 'deepseek-key'])
  silent.vault.forget('deepseek-key')

  const refusing = source((_, n) => (n === 1 ? { ok: true, env: { DEEPSEEK_API_KEY: 'sk-1' } }
    : { ok: false, reason: "'deepseek-key' is not in azaria's declared connections[]" }), { cacheSeconds: 30 })
  assert.equal(await refusing.vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  await refusing.vault.ask('deepseek-key')                         // the renewal: refused
  await assert.rejects(() => refusing.vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), /not in azaria/u)
  refusing.vault.forget('deepseek-key')
})

test('a forgotten lease is asked again, and an ask begun before it is not kept', async () => {
  let release
  const { vault, calls } = source((_, n) => (n === 2 ? new Promise((r) => { release = () => r({ ok: true, env: { DEEPSEEK_API_KEY: 'sk-old' } }) }) : { ok: true, env: { DEEPSEEK_API_KEY: `sk-${n}` } }))
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-1')
  vault.forget('deepseek-key')
  const slow = vault.secret('DEEPSEEK_API_KEY', 'deepseek-key')        // ask 2, still on its way…
  vault.forget('deepseek-key')                                            // …when the key sheet saves a new key
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-3')
  release()
  assert.equal(await slow, 'sk-old')
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), 'sk-3', 'the older answer did not replace the new one')
  assert.deepEqual(calls, ['deepseek-key', 'deepseek-key', 'deepseek-key'])
  vault.forget('deepseek-key')
})

test('a fill-me-in value is not a key', () => {
  assert.equal(secretFrom({ DEEPSEEK_API_KEY: 'sk-your-deepseek-api-key' }, 'DEEPSEEK_API_KEY'), undefined)
  assert.equal(secretFrom({ DEEPSEEK_API_KEY: 'change_me' }, 'DEEPSEEK_API_KEY'), undefined)
  assert.equal(secretFrom({ A: 'xxx', B: 'sk-real' }, 'A'), 'sk-real', 'the placeholder is skipped, not chosen')
  assert.equal(isPlaceholder('your-openai-key'), true)
  assert.equal(isPlaceholder('sk-REDACTED'), false)
})

test('a connection holding only a placeholder reads as unconfigured', async () => {
  const { vault } = source({ ok: true, env: { DEEPSEEK_API_KEY: 'sk-your-deepseek-api-key' } })
  assert.deepEqual(await vault.state('deepseek-key'), { configured: false })
  assert.equal(await vault.secret('DEEPSEEK_API_KEY', 'deepseek-key'), undefined)
})

test('every cloud route the Models page draws has a row in the vault offer table', async () => {
  // DGO-3866 (msg 6453): the Models page offered no «בחר מהסודות» row for Google Gemini — the table was typed by
  // hand and the new route was not in it. A route added to cloud-routes.mjs without its OFFERS row fails here.
  const fs = await import('node:fs')
  const { CLOUD } = await import('../../../tools/cloud-routes.mjs')
  const src = fs.readFileSync(new URL('../lib/client.js', import.meta.url), 'utf8')
  const at = src.indexOf('const OFFERS = {')
  assert.ok(at > 0, 'client.js has the OFFERS table')
  const block = src.slice(at, src.indexOf('};', at))
  for (const id of Object.keys(CLOUD)) {
    const key = new RegExp(`(?:^|[\\s{,])${JSON.stringify(id)}|(?:^|[\\s{,])${id}\\s*:`, 'm')
    assert.ok(key.test(block), `OFFERS has no row for the cloud route ${id} — its provider card offers no vault secret`)
  }
})
