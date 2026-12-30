// accounts.mjs — several accounts of one provider (DGO-4609, «עזריה מושלם» r25). Each is an account in the office's
// secrets (the vault's own instances, one protocol a provider); what Azaria works with is still the provider's one
// connection, and going over to an account writes its key there. Only a person goes over: nothing here does it by itself.
// Which one is in use is not remembered but asked: the account whose key is the one there now. So a key changed in the
// secrets themselves is in use under no name, and it is kept as an account before another takes its place.
import { createHash } from "node:crypto";
import { readFileSync, renameSync, writeFileSync } from "node:fs";

const fail = (status, code) => Object.assign(new Error(code), { status, code });
const proto = (id) => `azaria_key_${id.replace(/-/g, "_")}`, print = (key) => createHash("sha256").update(key).digest("hex");
export const ACCOUNT = /^azaria_key_[a-z0-9_]+-[0-9a-f]{8}$/;

/** `file`: {account: its key's fingerprint}. `keyNow(offer)`: the key the provider's connection holds, asked afresh;
 *  `forget(offer)`: this door's own copy of it is old. */
export function createAccounts({ file, url, keyNow, forget = () => {}, call = fetch }) {
  const prints = () => { try { return JSON.parse(readFileSync(file, "utf8")) || {}; } catch { return {}; } };
  const mark = (acc, key) => { const v = prints(); if (key) v[acc] = print(key); else delete v[acc]; writeFileSync(`${file}.tmp`, JSON.stringify(v), { mode: 0o600 }); renameSync(`${file}.tmp`, file); };
  const ask = async (method, p, body) => {
    const r = await call(`${url}/api/instances${p}`, { method, ...(body ? { headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {}), signal: AbortSignal.timeout(15000) }).catch(() => null);
    if (!r || !r.ok) throw fail(r && r.status === 404 ? 404 : 502, r && r.status === 404 ? "account/none" : "account/vault");
    return r.json();
  };
  const all = async (id) => ((await ask("GET", `?protocol=${id ? proto(id) : "azaria_key_*"}`)).instances || []).filter((r) => !id || r.protocol === proto(id)).sort((a, b) => a.created_at - b.created_at);
  const now = (offer) => keyNow(offer).then((k) => k || "", () => { throw fail(502, "account/vault"); });
  const mine = (id, acc) => { if (!ACCOUNT.test(acc) || !acc.startsWith(`${proto(id)}-`)) throw fail(404, "account/none"); };
  const make = async (id, label, key) => { const acc = (await ask("POST", "", { protocol: proto(id), label, secret: { key } })).id; mark(acc, key); return acc; };
  const holding = (rows, key) => { const p = prints(); return key ? rows.find((r) => p[r.id] === print(key)) : undefined; };
  /** The key there now is in one of the accounts, or it becomes one: nothing takes its place before that. */
  const keep = async (id, offer, { has, vault }, name) => {
    if (!has) return "";
    const key = vault ? await now(offer) : "";
    if (!key) throw fail(409, "account/elsewhere");
    if (!holding(await all(id), key)) await make(id, name, key);
    return key;
  };
  const busy = new Map();                                          // a provider's changes, one after the other
  const line = (id, work) => { const p = (busy.get(id) || Promise.resolve()).catch(() => {}).then(work); busy.set(id, p); return p; };
  return {
    fresh: forget,
    /** {provider: [{id, name, used}]} for {provider: offer}; null when the secrets did not answer. */
    async list(offers) {
      try {
        const rows = await all();
        return Object.fromEntries(await Promise.all(Object.entries(offers).map(async ([id, o]) => {
          const its = rows.filter((r) => r.protocol === proto(id)), at = its.length ? holding(its, await now(o)) : null;
          return [id, its.map((r) => ({ id: r.id, name: r.label, used: r === at }))];
        })));
      } catch { return null; }
    },
    /** One more. The key that is there stays in use, and is an account too; with none there, the new one is in use at once. */
    add: (id, offer, { title, key, first }, state, put) => line(id, async () => {
      if (state.has && state.vault && await now(offer) === key) throw fail(409, "account/same");
      await keep(id, offer, state, first);
      await make(id, title, key);
      if (!state.has) await put(id, key);
    }),
    go: (id, offer, acc, first, state, put) => line(id, async () => {
      mine(id, acc);
      const key = (await ask("GET", `/${acc}/secret`)).secret?.key;
      if (!key) throw fail(404, "account/none");
      await keep(id, offer, state, first);
      mark(acc, key); await put(id, key);
    }),
    remove: (id, offer, acc) => line(id, async () => { mine(id, acc); if (holding(await all(id), await now(offer))?.id === acc) throw fail(409, "account/used"); await ask("DELETE", `/${acc}`); mark(acc, ""); }),
    /** Another key for the account in use: it goes where Azaria reads, and into the account. */
    renew: (id, offer, key, put) => line(id, async () => {
      const its = await all(id).catch(() => []), at = its.length ? holding(its, await now(offer).catch(() => "")) : null, done = await put();
      if (at) { await ask("PUT", `/${at.id}/secret`, { secret: { key }, replace: true }); mark(at.id, key); }
      return done;
    }),
  };
}
