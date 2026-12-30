// gate.mjs — who may come in: a connection from the edge, the console or the link, by its ADDRESS.
//
// This door is a keyboard on the DGO's signed-in browser, and every container of the shared network can reach
// it. An identity header proves nothing (any container can write one); an address it cannot answer from. The
// three hops below have each signed the person in already: traefik with the edge's own sign-in, the console with
// its admins' check, and the link proxy (`dgo-net`) for a linked DGO's console. The same door as Bina Claude's
// (apps/bina-claude/adapter/gate.mjs, DGO-1074), with the same two clocks.
import dns from "node:dns/promises";

const TTL = 10000, MISS = 3000;
const plain = (a) => String(a || "").replace(/^::ffff:/, "");

export class Gate {
  constructor(names, { lookup = (n) => dns.lookup(n, { all: true }), now = Date.now } = {}) {
    Object.assign(this, { names, lookup, now, known: new Map(), allowed: new Set(), at: -Infinity, pending: null });
  }
  refresh() {
    this.pending ||= (async () => {
      await Promise.all(this.names.map(async (name) => {
        try { this.known.set(name, (await this.lookup(name)).map((a) => plain(a.address))); }
        catch (e) { if (e && e.code === "ENOTFOUND") this.known.delete(name); }     // any other failure keeps the last good answer
      }));
      this.allowed = new Set([...this.known.values()].flat());
      this.at = this.now();
    })().finally(() => { this.pending = null; });
    return this.pending;
  }
  async admits(address) {
    const a = plain(address);        // loopback too is a stranger: the pages themselves run on it
    if (this.now() - this.at > TTL) await this.refresh();
    if (this.allowed.has(a)) return true;
    if (this.now() - this.at > MISS) await this.refresh();
    return this.allowed.has(a);
  }
}

// A page of another site may not open this socket with the person's own cookie behind it.
export function sameOrigin(headers) {
  const site = headers["sec-fetch-site"];
  if (site && site !== "same-origin" && site !== "none") return false;
  if (!headers.origin) return true;
  let host;
  try { host = new URL(headers.origin).host; } catch { return false; }
  return [headers.host, ...String(headers["x-forwarded-host"] || "").split(",")].some((h) => h && h.trim() === host);
}
