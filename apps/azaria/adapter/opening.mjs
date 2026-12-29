// opening.mjs — a model's first words, through Azaria's app, for every provider the office has (DGO-3143).
//
// The owner, msg 3844 (2026-12-09): «שעזריה בקבוצה מדבר רק עם עזריה ולא עם הספק … יישום עזריה כבר נותן (או צריך לתת)
// שכבה אחידה לכל הספקים שלו ושזה לא ישנה באיזה ספק ישתמשו». The group's relay asked DeepSeek ITSELF for a «@ds» reply's
// opening (azaria-group relay/quick.py, DGO-2758) — a key leased in the relay's own name, its own line to the provider:
// a second way to a provider beside this app, for one provider only. That way is here now, one door for any provider:
//
//   GET  /v1/opening   → {providers: [the ids this door opens], balances: [those whose balance it reads]}; its lines to
//                        them, and their keys, are kept warm
//   GET  /v1/opening/balance?provider=<id> → 200 {status: <the provider's HTTP status>, balance: <its JSON answer>} —
//                        what the provider says is left (azaria-group relay balance.py, DGO-3139), with the same key
//   POST /v1/opening   {provider, model, system?, text, max_tokens?} → text/event-stream:
//                        `event: delta` {text} as the model writes · `event: end` {} · `event: error` {message}
//                      a provider with no opening here: 404 {code: "no-opening"} — its session's own words are its first
//                        (the relay then waits for those, the same way for every provider)
//                      «claude» is «קלוד קוד»'s own opening (its /v1/opening, DGO-2907), handed on as it comes: listed
//                        while that app says it opens (signed in), read again with each GET
//                      a provider that refused: 502 {code: "provider", status: <its HTTP status>, message} — never its
//                        status as this door's own (a 401 here is this door's token, which the caller renews)
//
// WHY THE FIRST WORDS ARE ASKED APART FROM THE SESSION. Measured 2026-11-30 (DGO-2758): through the harness the model's
// first letter reached his phone 2.24 s after his message (a session opened, its turn prepared, a 17k-token context read);
// asked alone with a short brief on an open line, 0.50–0.78 s. The session still does the work; the opening is its first
// sentence. THE TABLE names, per provider, an API that speaks Anthropic's messages shape (DeepSeek's, with thinking off:
// its first token is then text — plugins/first-words), the vault connection that holds its key and the name the key has
// there. The key is leased in this container's own name (plugins/vault-key VaultSource, the broker's cross-check) and
// kept in memory only: never written, never logged. The line to each host is kept open (a keep-alive agent) and renewed
// while nothing waits on it (warm), so neither a key nor a TLS handshake is on the way to the first word.
import https from "node:https";

export const OPENERS = {
  "deepseek-official": { host: "api.deepseek.com", path: "/anthropic/v1/messages", connection: "deepseek-key",
                         ref: "DEEPSEEK_API_KEY", body: { thinking: { type: "disabled" } }, balance: "/user/balance", small: "deepseek-flash" },
};
const CLAUDE = "claude";
export const SMALL = "deepseek-official";   // whose small model does this app's own small asks
const MAX_TOKENS = 160;           // an opening, not the answer
const FIRST_MS = 6000;            // no first word by then: the caller goes on without an opening
const READ_MS = 30000;            // once it writes, a pause this long ends the stream
const WARM_MS = 20000;            // a host's line is renewed when it was last used longer ago (one idle 45 s still answered)

class OpenFail extends Error {
  constructor(status, code, message, extra = {}) { super(message); this.status = status; this.code = code; this.extra = extra; }
}

// the words a provider answered with, its key's masked end taken out (it echoes «sk-****abcd»)
const masked = (s) => String(s || "").replace(/\*{2,}\S*/g, "***").replace(/\s+/g, " ").trim().slice(0, 300);

export function createOpening({ secret, forget = () => {}, claude = null, request = https.request, clock = Date.now,
                                agent = new https.Agent({ keepAlive: true, maxSockets: 8, timeout: 40000 }) } = {}) {
  const used = new Map();         // host → when its line was last used or renewed
  let claudeOpens = false, asking = false;

  // does «קלוד קוד» open for «claude» now — its read also keeps its standing process (one read at a time)
  async function claudeWarm() {
    if (!claude || asking) return;
    asking = true;
    try {
      const r = await claude("GET", null, AbortSignal.timeout(5000));
      claudeOpens = !!(r && r.ok && ((await r.json()).providers || []).includes(CLAUDE));
    } catch { claudeOpens = false; }
    finally { asking = false; }
  }

  // its stream, handed on as it comes; rejects (with nothing written) on a refusal, as open() does
  async function claudeOpen(b, res) {
    const gone = new AbortController();
    res.on("close", () => gone.abort());
    let r;
    try { r = await claude("POST", b, AbortSignal.any([gone.signal, AbortSignal.timeout(READ_MS)])); }
    catch (e) { throw new OpenFail(502, "unreached", `«${CLAUDE}» did not answer (${e.code || e.name})`); }
    if (!r) throw new OpenFail(404, "no-opening", "no Claude Code app in this DGO");
    if (!r.ok) {
      const said = await r.json().catch(() => ({}));
      if (said.code === "no-opening") { claudeOpens = false; throw new OpenFail(404, "no-opening", masked(said.error)); }
      throw new OpenFail(r.status === 504 ? 504 : 502, said.code === "timeout" ? "timeout" : "provider", masked(said.error), { status: r.status });
    }
    res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", "x-accel-buffering": "no" });
    try { for await (const chunk of r.body) res.write(chunk); }
    catch (e) { if (!gone.signal.aborted) res.write(`event: error\ndata: ${JSON.stringify({ message: masked(e.message) })}\n\n`); }
    try { res.end(); } catch { /* gone */ }
  }

  function warm() {
    claudeWarm();
    for (const spec of Object.values(OPENERS)) {
      secret(spec).catch(() => {});                 // the key leased ahead (VaultSource keeps and renews it)
      if (clock() - (used.get(spec.host) || 0) < WARM_MS) continue;
      used.set(spec.host, clock());
      // a HEAD of the host's root on the kept-alive agent: the handshake done, the socket left free for the next opening
      const r = request({ host: spec.host, path: "/", method: "HEAD", agent, timeout: 5000 }, (res) => res.resume());
      r.on("timeout", () => r.destroy());
      r.on("error", () => {});
      r.end();
    }
  }

  // the provider's stream → `event: delta` lines on `res`, as they come; rejects (with nothing written) on a refusal
  async function open(b, res) {
    const provider = String((b && b.provider) || ""), model = String((b && b.model) || "");
    const spec = Object.hasOwn(OPENERS, provider) ? OPENERS[provider] : null;
    if (!spec) throw new OpenFail(404, "no-opening", `${provider || "this provider"} has no opening here: its session's own words are its first`);
    if (!model) throw new OpenFail(400, "model", "model is required");
    let key;
    try { key = await secret(spec); } catch (e) { throw new OpenFail(503, "vault", `${spec.connection}: ${masked(e && e.message)}`); }
    if (!key) throw new OpenFail(503, "no-key", `the vault holds no ${spec.connection}`);
    const max = Math.max(1, Math.min(1024, Number(b.max_tokens) || MAX_TOKENS));
    const body = Buffer.from(JSON.stringify({ model, stream: true, max_tokens: max, ...(b.system ? { system: String(b.system) } : {}),
                                              messages: [{ role: "user", content: String(b.text || ".") }], ...spec.body }));
    used.set(spec.host, clock());
    return new Promise((resolve, reject) => {
      let wrote = false, buf = "";
      const up = request({ host: spec.host, path: spec.path, method: "POST", agent, timeout: FIRST_MS,
                           headers: { "content-type": "application/json", "content-length": body.length, "x-api-key": key,
                                      "anthropic-version": "2023-06-01" } }, (pr) => {
        if (pr.statusCode !== 200) {
          const chunks = [];
          pr.on("data", (c) => chunks.push(c));
          pr.on("end", () => {
            if (pr.statusCode === 401) forget(spec);  // a key rotated in the vault since the lease: the next one asks again
            reject(new OpenFail(502, "provider", `${provider}: HTTP ${pr.statusCode} ${masked(Buffer.concat(chunks).toString("utf8"))}`,
                                { status: pr.statusCode }));
          });
          pr.on("error", () => reject(new OpenFail(502, "provider", `${provider}: HTTP ${pr.statusCode}`, { status: pr.statusCode })));
          return;
        }
        res.writeHead(200, { "content-type": "text/event-stream; charset=utf-8", "cache-control": "no-store", "x-accel-buffering": "no" });
        const send = (type, data) => { try { res.write(`event: ${type}\ndata: ${JSON.stringify(data)}\n\n`); } catch { /* gone */ } };
        res.on("close", () => up.destroy());          // the caller went away: the provider is asked no further
        pr.setEncoding("utf8");
        pr.on("data", (c) => {
          buf += c;
          let cut;
          while ((cut = buf.indexOf("\n\n")) >= 0) {
            const frame = buf.slice(0, cut); buf = buf.slice(cut + 2);
            let kind = "", data = "";
            for (const line of frame.split("\n")) {
              if (line.startsWith("event:")) kind = line.slice(6).trim();
              else if (line.startsWith("data:")) data += line.slice(5).trim();
            }
            let ev = {};
            try { ev = data ? JSON.parse(data) : {}; } catch { ev = {}; }
            const d = (ev && ev.delta) || {};
            if (kind === "error" || ev.type === "error") send("error", { message: masked(JSON.stringify(ev.error || ev)) });
            else if (ev.type === "content_block_delta" && d.type === "text_delta" && d.text) {
              if (!wrote) { wrote = true; up.setTimeout(READ_MS); }
              send("delta", { text: d.text });
            }
          }
        });
        pr.on("end", () => { used.set(spec.host, clock()); send("end", {}); try { res.end(); } catch { /* gone */ } resolve(null); });
        pr.on("error", () => { send("error", { message: "the provider's stream broke" }); try { res.end(); } catch { /* gone */ } resolve(null); });
      });
      up.on("timeout", () => up.destroy(new OpenFail(504, "timeout", wrote ? `${provider} paused over ${READ_MS / 1000} s` : `${provider}: no word in ${FIRST_MS / 1000} s`)));
      up.on("error", (e) => {
        if (res.headersSent) { try { res.write(`event: error\ndata: ${JSON.stringify({ message: masked(e.message) })}\n\n`); res.end(); } catch { /* gone */ } resolve(null); }
        else reject(e instanceof OpenFail ? e : new OpenFail(502, "unreached", `${spec.host} did not answer (${e.code || e.message})`));
      });
      up.end(body);
    });
  }

  // what the provider says is left → {status, balance}: its own status and JSON, whatever they are (a 402 or a 401 is the
  // provider's word, not this door's); a provider with no balance here is 404 «no-balance»
  async function balance(provider) {
    const spec = Object.hasOwn(OPENERS, provider) ? OPENERS[provider] : null;
    if (!spec || !spec.balance) throw new OpenFail(404, "no-balance", `${provider || "this provider"} has no balance here`);
    let key;
    try { key = await secret(spec); } catch (e) { throw new OpenFail(503, "vault", `${spec.connection}: ${masked(e && e.message)}`); }
    if (!key) throw new OpenFail(503, "no-key", `the vault holds no ${spec.connection}`);
    used.set(spec.host, clock());
    return new Promise((resolve, reject) => {
      const r = request({ host: spec.host, path: spec.balance, method: "GET", agent, timeout: 15000,
                          headers: { accept: "application/json", authorization: `Bearer ${key}` } }, (pr) => {
        const chunks = [];
        pr.on("data", (c) => chunks.push(c));
        pr.on("end", () => {
          if (pr.statusCode === 401) forget(spec);
          let doc = {};
          try { doc = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}"); } catch { doc = {}; }
          resolve({ status: pr.statusCode, balance: doc && typeof doc === "object" && !Array.isArray(doc) ? doc : {} });
        });
        pr.on("error", () => reject(new OpenFail(502, "unreached", `${spec.host}: the answer broke`)));
      });
      r.on("timeout", () => r.destroy(new OpenFail(504, "timeout", `${spec.host} did not answer in 15 s`)));
      r.on("error", (e) => reject(e instanceof OpenFail ? e : new OpenFail(502, "unreached", `${spec.host} did not answer (${e.code || e.message})`)));
      r.end();
    });
  }

  function failTo(res, e) {
    if (res.headersSent) { try { res.end(); } catch { /* gone */ } return; }
    const status = e instanceof OpenFail ? e.status : e && e.status ? e.status : 500;
    res.writeHead(status, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" });
    res.end(JSON.stringify({ error: e.message, code: e.code || "opening", ...((e && e.extra) || {}) }));
  }

  const json = (res, body) => {
    res.writeHead(200, { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" });
    res.end(JSON.stringify(body));
  };

  // GET / POST /v1/opening, GET /v1/opening/balance → true when it answered (`readJson`: the server's own body reader)
  async function handle(req, res, p, readJson) {
    if (p !== "/v1/opening" && p !== "/v1/opening/balance") return false;
    try {
      if (p === "/v1/opening/balance") {
        if (req.method !== "GET") throw new OpenFail(405, "method", "GET");
        json(res, await balance(new URL(req.url, "http://x").searchParams.get("provider") || ""));
      } else if (req.method === "GET") {
        warm();
        json(res, { providers: [...Object.keys(OPENERS), ...(claudeOpens ? [CLAUDE] : [])], balances: Object.keys(OPENERS).filter((id) => OPENERS[id].balance) });
      } else if (req.method === "POST") {
        const b = await readJson(req);
        if (claude && b && b.provider === CLAUDE) await claudeOpen(b, res); else await open(b, res);
      }
      else throw new OpenFail(405, "method", "GET or POST");
    } catch (e) { failTo(res, e); }
    return true;
  }

  // a model's words, whole, for this app's own small asks (titles.mjs)
  async function words({ system, text, max_tokens }) {
    let out = "", bad = "", rest = "";
    const sink = { headersSent: false, writeHead() { this.headersSent = true; }, on() {}, end() {}, write(f) {
      rest += f;
      for (let cut = rest.indexOf("\n\n"); cut >= 0; cut = rest.indexOf("\n\n")) {
        const [, kind, data] = /^event: (\w+)\ndata: (.*)$/s.exec(rest.slice(0, cut)) || []; rest = rest.slice(cut + 2);
        if (kind === "delta") out += JSON.parse(data).text; else if (kind === "error") bad = JSON.parse(data).message;
      }
    } };
    await open({ provider: SMALL, model: OPENERS[SMALL].small, system, text, max_tokens }, sink);
    if (bad) throw new OpenFail(502, "provider", bad);
    return out;
  }

  return { handle, open, warm, balance, words };
}
