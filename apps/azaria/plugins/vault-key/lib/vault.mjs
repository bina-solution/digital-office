/**
 * vault.mjs — the office's credential plane (`connections`) as a LIVE credential source.
 *
 * WHAT PROBLEM THIS SOLVES. The office keeps its keys in one place — the `connections` app — and
 * every app that needs one declares it in its own `app.json` and receives it as an environment
 * variable at boot (`platform-base/connections/inject.sh`). That is a snapshot: a key that changes
 * in the vault reaches the app only at the next restart, and a key the operator types into the
 * harness's Models page is a copy that lives on the harness volume instead of the vault.
 *
 * This module is the per-request half of that plane. A credential reference whose stored value is
 * `vault:<connection-id>` is not a key at all — it is a POINTER to a connection — and the value
 * behind it is fetched here, at the moment it is used, through the broker (`POST /api/broker/lease`)
 * with this container's own identity. Nothing is written back: the key lives in the vault's memory
 * and in this process's short cache, never in `.credentials.yaml`.
 *
 * THE DOOR IS THE BROKER, NOT A SHORTCUT. `/api/reveal/<cid>` would return any secret to anything on
 * the office network; the broker is the one route that (a) names the caller as a compose service,
 * (b) grants only the connections THAT SERVICE declares in app.json, and (c) audits every grant.
 * The container-id header is the second factor the broker's `identity.py` documents, read here the
 * same way `inject.sh` reads it: out of `/proc/self/mountinfo`, where docker bind-mounts it.
 *
 * WHAT IT DOES NOT DO. It never caches a value for longer than `cacheSeconds`, and it never serves a
 * value the vault REFUSED — a refusal drops it at once, and a vault that cannot be reached with nothing
 * granted in the last `cacheSeconds` makes the credential UNRESOLVED (the reason is logged), which is the
 * safe direction: an app must not talk to a provider with a key nobody can vouch for. A grant still inside
 * its `cacheSeconds` serves out that life when a renewal gets no answer (DGO-2758: the loaded HP's broker).
 */

import fs from 'node:fs'

/** The prefix that turns a stored credential value into a pointer at one vault connection. */
export const VAULT_PREFIX = 'vault:'

/** A connection id, as the vault spells them (`deepseek-key`, `n8n-postgres`). */
const CONNECTION_ID = /^[a-z0-9][a-z0-9-]*$/

/**
 * The connection a stored credential value points at.
 * @param value - the value stored for a credential reference.
 * @returns the connection id, or `undefined` when the value is a literal secret (or malformed).
 */
export function vaultConnectionOf(value) {
  if (typeof value !== 'string' || !value.startsWith(VAULT_PREFIX)) return undefined
  const cid = value.slice(VAULT_PREFIX.length).trim()
  return CONNECTION_ID.test(cid) ? cid : undefined
}

/**
 * The value an operator's pick stores for one connection — the whole of the binding.
 * @param connection - a vault connection id.
 * @returns the credential value to store under the reference.
 */
export function vaultBindingFor(connection) {
  if (typeof connection !== 'string' || !CONNECTION_ID.test(connection)) {
    throw new TypeError(`not a vault connection id: ${String(connection)}`)
  }
  return `${VAULT_PREFIX}${connection}`
}

/**
 * This container's own docker id — the broker's container-id factor.
 *
 * Docker bind-mounts `/var/lib/docker/containers/<64-hex>/{hostname,hosts,resolv.conf}` into every
 * container, so the id is legible from inside with no engine access. `inject.sh` reads it the same
 * way (mountinfo first, cgroup second); this is the same scan in JavaScript.
 * @returns the 64-character id, or `''` when it cannot be found.
 */
export function selfContainerId() {
  for (const [path, marker] of [['/proc/self/mountinfo', '/containers/'], ['/proc/self/cgroup', '/docker/']]) {
    let text
    try {
      text = fs.readFileSync(path, 'utf8')
    } catch {
      continue
    }
    let at = text.indexOf(marker)
    while (at !== -1) {
      const candidate = text.slice(at + marker.length, at + marker.length + 64)
      if (/^[0-9a-f]{64}$/.test(candidate)) return candidate
      at = text.indexOf(marker, at + 1)
    }
  }
  return ''
}

/**
 * The markers `.env.ex` ships as fill-me-in values, copied verbatim from the vault's own rule
 * (`platform-base/connections/app.py`, `_PLACEHOLDER_MARKERS`): the vault reports such a connection
 * as «לא מוגדר», so a lease that returns one must not read to us as a key either. Two ideas of
 * "configured" that disagree is the bug this list prevents.
 */
const PLACEHOLDER_MARKERS = [
  'your-', 'your_', 'change_me', 'changeme', 'example.com', '<', 'todo',
  'placeholder', 'xxx', 'fill-me', 'fillme', 'replace_me', 'replace-me',
  // The fabricated stand-in older builds minted into derived fields; never configured again.
  'derived:',
]

/**
 * Whether a value is a fill-me-in marker rather than a secret.
 * @param value - a value the vault returned.
 * @returns true when it must not be used as a key.
 */
export function isPlaceholder(value) {
  const low = String(value).trim().toLowerCase()
  return PLACEHOLDER_MARKERS.some((marker) => low.includes(marker))
}

/**
 * Pick the value a reference asks for out of one connection's leased environment.
 *
 * The broker answers the lease with the connection's OWN environment names (`DEEPSEEK_API_KEY` for
 * `deepseek-key`), so the reference names its value directly. The single-value fallback covers a
 * connection whose primary field is spelled differently from the reference that points at it.
 * @param env - the `env` map of one lease.
 * @param ref - the credential reference being resolved.
 * @returns the value, or `undefined` when the connection holds nothing usable.
 */
export function secretFrom(env, ref) {
  if (env === null || typeof env !== 'object') return undefined
  const named = env[ref]
  if (typeof named === 'string' && named.length > 0 && !isPlaceholder(named)) return named
  const values = Object.values(env).filter(
    (value) => typeof value === 'string' && value.length > 0 && !isPlaceholder(value),
  )
  return values.length === 1 ? values[0] : undefined
}

/**
 * A lease answer, normalised.
 * @typedef {{ok: true, env: Record<string, string>} | {ok: false, reason: string, passing?: boolean}} Lease — `passing`: the
 *   vault did not answer (no answer in time, a 5xx), as opposed to refusing
 */

/**
 * The vault, as a cached per-request source.
 *
 * One cache entry per connection, `cacheSeconds` long, dropped on the first failed lease: a value
 * the vault has just refused must not keep being served from memory. Only a GRANTED lease is kept —
 * a failure is answered once and forgotten, so the next read asks again (DGO-2758: one 500 from the
 * broker at 15:38:41Z, an I/O error on C:, was served from memory to all five retries of the
 * owner's turn, and the turn failed on a vault that answered again a second later).
 *
 * A kept lease is renewed in the background at half its life, so a request never waits on the broker
 * while the vault answers: measured 2026-11-30 on the HP, one lease took 1.8–3.2 s, and with 30 s of
 * life every message after a quiet half-minute paid it before the model was asked.
 *
 * …but only a lease that was READ since it was granted. A renewal nobody reads is the office asking its
 * vault at rest: three keys renewed every 150 s, read or not, were 72 of the HP's 84 vault reads an hour
 * at rest (2026-12-17, stbl-306 wants ≤ 60 for the whole office, DGO-3549). An idle lease serves out its
 * life; a read inside it renews it in the background again; a read after it asks, as the first one did
 * (120–190 ms on the HP that night).
 */
export class VaultSource {
  /**
   * @param {object} options - how to reach the vault and how long to remember an answer.
   * @param {string} options.url - the connections app's base URL (`http://connections:8990`).
   * @param {string} options.service - this app's compose service, the broker's cross-check.
   * @param {number} [options.cacheSeconds] - how long one connection's lease is reused.
   * @param {number} [options.timeoutMs] - one lease's whole timeout.
   * @param {(message: string, error?: unknown) => void} [options.log] - a warning sink.
   */
  constructor({ url, service, cacheSeconds = 30, timeoutMs = 4000, log }) {
    this.url = String(url || 'http://connections:8990').replace(/\/+$/, '')
    this.service = service
    this.ttlMs = Math.max(0, cacheSeconds) * 1000
    this.timeoutMs = timeoutMs
    this.log = log ?? (() => {})
    /** @type {Map<string, {at: number, lease: Lease}>} */
    this.cache = new Map()
    /** @type {Map<string, Promise<Lease>>} */
    this.inflight = new Map()
    /** @type {Map<string, ReturnType<typeof setTimeout>>} the background renewal of each kept lease */
    this.renewals = new Map()
    /** @type {Map<string, number>} bumped by {@link forget}: an ask that began before it is not kept */
    this.generation = new Map()
    /** @type {Set<string>} the connections read since their lease was granted — a renewal is for a lease in use */
    this.readSince = new Set()
  }

  /**
   * The secret behind one connection, for one reference.
   * @param {string} ref - the credential reference asking (audit and env lookup).
   * @param {string} connection - the vault connection id.
   * @returns {Promise<string | undefined>} the value, or `undefined` when the vault holds none.
   * @throws {Error} when the vault could not be asked at all — the caller must fail loudly.
   */
  async secret(ref, connection) {
    const lease = await this.lease(connection)
    if (!lease.ok) throw new Error(`vault: ${connection} could not be read — ${lease.reason}`)
    return secretFrom(lease.env, ref)
  }

  /**
   * Whether one connection currently holds a value, without ever moving the value out of here.
   * @param {string} connection - the vault connection id.
   * @returns {Promise<{configured: boolean, reason?: string}>} the state, never a value.
   */
  async state(connection) {
    const lease = await this.lease(connection)
    if (!lease.ok) return { configured: false, reason: lease.reason }
    const values = Object.values(lease.env ?? {}).filter(
      (value) => typeof value === 'string' && value.length > 0 && !isPlaceholder(value),
    )
    return { configured: values.length > 0 }
  }

  /**
   * One connection's leased environment: the kept grant while it lives, else a fresh ask.
   * @param {string} connection - the vault connection id.
   * @returns {Promise<Lease>} the normalised answer.
   */
  async lease(connection) {
    this.readSince.add(connection)
    const hit = this.cache.get(connection)
    if (hit !== undefined && Date.now() - hit.at < this.ttlMs) {
      // an idle lease let its renewal go: read again inside its life, it is renewed in the background now
      if (!this.renewals.has(connection) && !this.inflight.has(connection)) void this.ask(connection)
      return hit.lease
    }
    return this.ask(connection)
  }

  /**
   * A kept lease's renewal, at half its life: asked only when the lease was read since it was granted.
   * @param {string} connection - the vault connection id.
   */
  renew(connection) {
    this.renewals.delete(connection)
    if (this.cache.has(connection) && !this.readSince.has(connection)) return
    void this.ask(connection)
  }

  /**
   * Ask the broker now — one ask in flight per connection. A grant is kept and its renewal scheduled; a
   * failure drops what was kept and is not remembered.
   * @param {string} connection - the vault connection id.
   * @returns {Promise<Lease>} the normalised answer.
   */
  ask(connection) {
    const running = this.inflight.get(connection)
    if (running !== undefined) return running
    const generation = this.generation.get(connection) ?? 0
    const attempt = this.fetchLease(connection)
      .then((lease) => {
        if ((this.generation.get(connection) ?? 0) !== generation) return lease
        clearTimeout(this.renewals.get(connection))
        this.renewals.delete(connection)
        // a grant with no value in it is not kept either: at 17:27:25Z the broker answered 200 with an empty
        // connection (its store unreadable on C:), and a kept empty grant made every request «no API key» until the
        // next renewal (DGO-2758)
        const holds = lease.ok && Object.values(lease.env ?? {}).some((v) => typeof v === 'string' && v.length > 0 && !isPlaceholder(v))
        if (!holds) {
          if (lease.ok) this.log(`vault: ${connection} was granted with no value in it — not kept, the next request asks again`)
          // A vault that did not ANSWER (no answer in time, a 5xx) while a granted lease still lives: that lease serves
          // out its own life — never past cacheSeconds — and is asked for again within half a minute. Only a refusal (or
          // an empty grant) drops it at once. On the loaded HP the broker answered after the 4 s timeout for minutes on
          // end (2026-11-30 19:44Z), and each such renewal dropped a valid key under every request (DGO-2758).
          const kept = this.cache.get(connection)
          if (lease.passing && kept && Date.now() - kept.at < this.ttlMs) {
            const renewal = setTimeout(() => { void this.ask(connection) },
              Math.min(30_000, Math.max(1000, this.ttlMs - (Date.now() - kept.at))))
            renewal.unref?.()
            this.renewals.set(connection, renewal)
            return kept.lease
          }
          this.cache.delete(connection)
          return lease
        }
        this.cache.set(connection, { at: Date.now(), lease })
        this.readSince.delete(connection)
        if (this.ttlMs > 0) {
          const renewal = setTimeout(() => { this.renew(connection) }, this.ttlMs / 2)
          renewal.unref?.()
          this.renewals.set(connection, renewal)
        }
        return lease
      })
      .finally(() => { if (this.inflight.get(connection) === attempt) this.inflight.delete(connection) })
    this.inflight.set(connection, attempt)
    return attempt
  }

  /**
   * Forget one connection's lease — its value was just replaced — so the next read asks the vault.
   * @param {string} connection - the vault connection id.
   */
  forget(connection) {
    this.generation.set(connection, (this.generation.get(connection) ?? 0) + 1)
    clearTimeout(this.renewals.get(connection))
    this.renewals.delete(connection)
    this.cache.delete(connection)
    this.inflight.delete(connection)
  }

  /**
   * Ask the broker for one connection. Narrow by construction: the body names one id, and the broker
   * intersects it with what this service declares.
   * @param {string} connection - the vault connection id.
   * @returns {Promise<Lease>} the normalised answer.
   */
  async fetchLease(connection) {
    const headers = { 'content-type': 'application/json' }
    const containerId = selfContainerId()
    if (containerId !== '') headers['x-conn-container'] = containerId
    let response
    try {
      response = await fetch(`${this.url}/api/broker/lease`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ service: this.service, connections: [connection] }),
        signal: AbortSignal.timeout(this.timeoutMs),
      })
    } catch (error) {
      const reason = `the connections app did not answer at ${this.url} (${
        error instanceof Error ? error.message : String(error)
      })`
      this.log(`vault: ${reason}`)
      return { ok: false, reason, passing: true }
    }
    let body
    try {
      body = await response.json()
    } catch {
      body = undefined
    }
    if (!response.ok) {
      const reason = `${this.url} refused the lease for ${connection} (HTTP ${response.status}): ${
        (body && (body.error || body.reason)) || 'no reason given'
      }`
      this.log(`vault: ${reason}`)
      return { ok: false, reason, passing: response.status >= 500 }
    }
    const refused = Array.isArray(body?.refused) ? body.refused : []
    if (refused.length > 0) {
      const reason = refused.map((row) => row?.reason || `${row?.id} refused`).join('; ')
      this.log(`vault: ${connection} is not granted to ${this.service} — ${reason}`)
      return { ok: false, reason }
    }
    const env = body?.env && typeof body.env === 'object' ? body.env : {}
    return { ok: true, env }
  }
}
