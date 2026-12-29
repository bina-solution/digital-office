// peers.mjs — who may reach «קלוד קוד»'s screen (DGO-4336; second reader: the screen had no gate of its own).
//
// The screen's port is on the office's shared network, where every app's container can reach it, and the office's
// sign-in runs at the edge, not here. So the screen answers only the ones that frame it after that sign-in: the edge
// (traefik), the console (its /a/<alias>/ proxy) and `dgo-net` (a LINKED office's console frames the tile through it,
// after its own edge signed the person in) — the same rule as Azaria's screen and «קלוד דסקטופ»'s gate (DGO-1074).
// Without it any container could open a session here (its sessions run the office's commands) or sign the copy into
// another account. The names resolve at run time; CLAUDE_CODE_SCREEN_PEERS overrides them.
//
// Re-asked every 10 s (a recreated edge's old address is admitted at most that long); ONE lookup at a time, shared by
// every request waiting on it, and a stranger can force a fresh one at most every 3 s, so a flood cannot queue the real
// edge behind DNS questions. A name whose lookup fails for a moment keeps its last answer unless DNS says it is gone.
import { lookup as dnsLookup } from "node:dns/promises";

export function createPeerGate(names, { lookup = dnsLookup, ttlMs = 10000, missMs = 3000 } = {}) {
  const known = new Map();                                                  // name → [addresses]
  let set = new Set(["127.0.0.1", "::1"]), at = 0, pending = null;
  function refresh() {
    if (!pending) {
      pending = Promise.all(names.map(async (name) => {                     // all at once: one slow name delays none
        try { known.set(name, (await lookup(name, { all: true })).map((a) => a.address)); }
        catch (e) { if (e && e.code === "ENOTFOUND") known.delete(name); }
      })).then(() => {
        set = new Set(["127.0.0.1", "::1", ...[...known.values()].flat()]);
        at = Date.now();
      }).finally(() => { pending = null; });
    }
    return pending;
  }
  return async function allowed(address) {
    const ip = String(address || "").replace(/^::ffff:/, "");
    // a peer it knows is answered at once, its addresses asked again behind it (second reader #2: every screen request
    // waited for DNS each 10 s — a name that does not resolve, on a slow resolver, stalls ~15 s, DGO-2761)
    if (at && set.has(ip)) { if (Date.now() - at > ttlMs) void refresh().catch(() => {}); return true; }
    if (!at || Date.now() - at > missMs) await refresh();                   // a first ask, or a recreated edge
    return set.has(ip);
  };
}

export function screenPeers(env = process.env) {
  const dn = env.DEPLOYMENT_NAME || "bina-deployment";
  return (env.CLAUDE_CODE_SCREEN_PEERS || `traefik-${dn},console-${dn},dgo-net`).split(",").map((s) => s.trim()).filter(Boolean);
}
