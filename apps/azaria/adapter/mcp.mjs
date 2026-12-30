// mcp.mjs — the tool servers (MCP) a person connects from the settings screen (DGO-4610): the list, one more by its
// address, its key or its sign-in, off and on, and gone. What it writes is what plugins/mcp-on-demand reads at each use, so
// nothing is restarted. A server that runs as a command is declared in the file by whoever runs the office, never from here.
import { existsSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";
import { sdk, Servers } from "../plugins/mcp-on-demand/lib/index.js";
import { Access } from "../plugins/mcp-on-demand/lib/signin.js";

const NAME = /^[a-z][a-z0-9_-]{0,40}$/, SIGNIN_MS = 15 * 60_000;
const fail = (status, code) => Object.assign(new Error(code), { status, code });

export function createMcp({ home, load = sdk, log = () => {} }) {
  const file = path.join(home, "mcp-servers.json"), access = new Access(path.join(home, "mcp-access"));
  // a file that is there and is not read is never written over: it may name servers this door did not put in it
  const all = () => {
    if (!existsSync(file)) return {};
    try { const v = JSON.parse(readFileSync(file, "utf8")); if (v && typeof v === "object" && !Array.isArray(v)) return v; } catch { /* said below */ }
    throw fail(503, "mcp/unread");
  };
  const held = new Set();                                            // the names of servers being added now
  const save = (v) => { writeFileSync(`${file}.tmp`, JSON.stringify(v, null, 2), { mode: 0o600 }); renameSync(`${file}.tmp`, file); };
  const one = (name) => { const v = all(); if (!NAME.test(String(name)) || !Object.hasOwn(v, name)) throw fail(404, "mcp/none"); return v[name]; };
  const hostOf = (e) => { try { return new URL(e.url).host; } catch { return ""; } };
  const row = ([name, e]) => { const a = e.access ? access.read(name) : {};
    return { name, title: e.title || name, host: hostOf(e), kind: e.url ? "web" : "command", on: e.enabled !== false,
             access: e.access || null, ready: e.access === "signin" ? !!a.tokens : e.access === "key" ? !!a.key : true }; };
  const view = () => ({ servers: Object.entries(all()).filter(([n, e]) => NAME.test(n) && e && (e.url || e.command)).map(row) });

  /** Does it answer: the names of its tools. The same client that will use it, for one question, and closed. */
  async function tools(name, entry) {
    const s = new Servers({ file: "/nowhere", offFile: "/nowhere", access, load, startMs: 20_000, callMs: 20_000, log });
    s.declared = () => ({ [name]: entry });
    try { return JSON.parse(await s.tools("", name)).map((t) => t.tool); } finally { await s.closeAll(); }
  }

  async function join(name, entry, k) {
    if (k) access.write(name, { key: k });
    let n = null;
    try { n = (await tools(name, entry)).length; } catch (e) {
      access.drop(name);
      const refused = !!e.refused;
      if (refused && !k) entry.access = "signin";
      else { log(`mcp: ${hostOf(entry)} was not added: ${k ? String(e.message).split(k).join("•••") : e.message}`); throw fail(refused ? 401 : 502, refused ? "mcp/refused" : "mcp/silent"); }
    }
    const now = all(); if (Object.values(now).some((e) => e && e.url === entry.url)) { access.drop(name); throw fail(409, "mcp/there"); }      // added by another press meanwhile
    save({ ...now, [name]: entry });
    return { ...row([name, entry]), tools: n };
  }

  return {
    view,
    /** {title, url, key?} → its row and how many tools it has. One that does not answer is not kept; one that wants a
     *  sign-in is kept, and waits for it. */
    async add({ title, url, key } = {}) {
      let u; try { u = new URL(String(url || "").trim()); } catch { throw fail(400, "mcp/address"); }
      if (!/^https?:$/.test(u.protocol) || u.username || u.password) throw fail(400, "mcp/address");
      const said = String(title || "").trim().slice(0, 60) || u.host, k = String(key || "").trim();
      if (k && (k.length > 4096 || /[^\x21-\x7e]/.test(k))) throw fail(400, "mcp/key");
      const base = (u.hostname.replace(/^(www|mcp|api)\./, "").split(".")[0].toLowerCase().replace(/[^a-z0-9_-]/g, "").replace(/^[^a-z]+/, "") || "server").slice(0, 30), was = all();
      if (Object.values(was).some((e) => e && e.url === u.href)) throw fail(409, "mcp/there");
      let name = base; for (let i = 2; Object.hasOwn(was, name) || held.has(name) || existsSync(access.file(name)); i += 1) name = `${base}-${i}`;
      held.add(name);
      try { return await join(name, { title: said, url: u.href, ...(k ? { access: "key" } : {}) }, k); } finally { held.delete(name); }
    },
    turn(name, on) { const e = { ...one(name), enabled: on }; if (on) delete e.enabled; save({ ...all(), [name]: e }); return view(); },
    remove(name) { one(name); const v = all(); delete v[name]; save(v); access.drop(name); return view(); },
    /** Where a person signs in to it. `back`: this office's own address, which the server returns them to. */
    async signin(name, back) {
      const e = one(name); if (e.access !== "signin") throw fail(409, "mcp/no-signin");
      const { auth } = await load(); let to = "";
      // asked for anew, whatever is there; the tokens it has stand until the new ones come
      try { await auth(access.provider(name, { back, go: (url) => { to = url; } }), { serverUrl: e.url, forceReauthorization: true }); }
      catch (x) { log(`mcp: ${name}: no sign-in: ${x.message}`); throw fail(502, "mcp/no-signin"); }
      if (!/^https?:\/\//.test(to)) throw fail(502, "mcp/no-signin");
      return { url: to };
    },
    /** They are back from there. The state names the sign-in, and works once. */
    async back({ state, code, iss, error }) {
      const name = state && Object.keys(all()).find((n) => { const a = NAME.test(n) ? access.read(n) : {}; return a.state === state && Date.now() - a.asked < SIGNIN_MS; });
      if (!name) throw fail(400, "mcp/no-state");
      if (!code) { access.write(name, { state: undefined, verifier: undefined }); log(`mcp: ${name}: the sign-in came back without a code: ${String(error || "").slice(0, 60)}`); throw fail(403, "mcp/denied"); }
      const e = one(name), { auth } = await load(), { asking: back } = access.read(name);
      access.write(name, { state: undefined });
      try { await auth(access.provider(name, { back, go: () => {} }), { serverUrl: e.url, authorizationCode: code, ...(iss ? { iss } : {}) }); }
      catch (x) { log(`mcp: ${name}: the sign-in did not end: ${x.message}`); throw fail(502, "mcp/no-signin"); }
      return row([name, e]);
    },
  };
}
