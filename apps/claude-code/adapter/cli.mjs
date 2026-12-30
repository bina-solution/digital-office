// cli.mjs — the verbs of `./dgo claude-code …`, run INSIDE the app's container (hooks/ run it with `dcx exec`), where the
// agent token is: nothing secret leaves the container, and no address or key is needed outside it (DGO-4336).
//   node cli.mjs status [--json]    is the copy up, and is it signed in to a Claude account — exit 0 yes · 3 no · 1 unknown
//   node cli.mjs sessions [--json]  its sessions, newest first
//   node cli.mjs keep               before a recreate (hooks/before-recreate): who is at work, and a copy of the sessions' list,
//                                   in STATE/recreate; exit 1 = not kept, and then nothing is recreated
//   node cli.mjs resume [seconds]   after it (hooks/after-recreate): each session that was at work is told, once, to go on
//   node cli.mjs busy               exit 0 and a line while a turn runs or waits; exit 1 when idle (hooks/busy's contract)
import fs from "node:fs";
import path from "node:path";

const PORT = Number(process.env.CLAUDE_CODE_AGENT_PORT_IN || 3091);
const base = `http://127.0.0.1:${PORT}`;
const STATE = process.env.CLAUDE_CODE_STATE || "/data/state", KEPT = path.join(STATE, "recreate"), AT_WORK = path.join(KEPT, "at-work.json");
const [verb = "status", ...rest] = process.argv.slice(2);
const asJson = rest.includes("--json");
const token = () => { try { return fs.readFileSync(process.env.AGENT_TOKEN_FILE || "/data/state/api-token", "utf8").trim(); } catch { return ""; } };
async function get(p, auth) {
  const r = await fetch(base + p, { headers: auth ? { authorization: `Bearer ${token()}` } : {}, signal: AbortSignal.timeout(20000) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok && r.status !== 200) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}
const day = (iso) => (iso ? String(iso).slice(0, 10) : "?");

try {
  if (verb === "status" || verb === "signed-in") {
    const h = await get("/v1/health?deep=1");
    const l = await get("/v1/login", true).catch(() => h.login || {});
    if (asJson) console.log(JSON.stringify({ ...h, login: l }));
    else {
      console.log(`${h.provider} · Claude Code ${h.version || "?"} · up ${h.uptime_s}s · ${h.sessions ?? "?"} sessions · ${h.running || 0} running, ${h.queued || 0} waiting (cap ${h.max_turns || "none"})`);
      console.log(l.logged_in ? `signed in${l.email ? ` as ${l.email}` : ""}${l.plan ? ` (${l.plan})` : ""}, until ${day(l.expires_at)}`
        : l.known === false ? "unknown — Claude Code did not answer `auth status`" : "NOT signed in — the app's screen signs it in (its link: ./dgo claude-code connect)");
    }
    process.exit(l.logged_in ? 0 : l.known === false ? 1 : 3);
  }
  if (verb === "sessions") {
    const { sessions = [] } = await get("/v1/sessions", true);
    if (asJson) console.log(JSON.stringify(sessions));
    else for (const s of sessions) console.log(`${s.id}  ${s.running ? "running" : "idle   "}  ${String(s.updated_at || "").slice(0, 16)}  ${s.model && s.model.model || ""}  ${s.title || ""}`);
    process.exit(0);
  }
  if (verb === "busy") {
    const h = await get("/v1/health");
    const n = (h.running || 0) + (h.queued || 0);
    if (n > 0) { console.log(`${h.running || 0} Claude Code turn(s) running and ${h.queued || 0} waiting in ${h.provider}`); process.exit(0); }
    process.exit(1);
  }
  if (verb === "keep") {
    let sessions = [];
    try { ({ sessions = [] } = await get("/v1/sessions", true)); }
    catch (e) {
      // no adapter listens: nothing it runs can be cut, and a repair of it must not be refused. Any other silence is at work
      if (e.cause?.code !== "ECONNREFUSED") throw e;
      console.log("the adapter is down: no session is at work");
    }
    const ids = [];
    for (const s of sessions) {
      // (what a screen sent and was never read is kept with the conversation, and goes in after the notice: claude.mjs `hold`)
      const waits = s.queue_items || [], lost = s.queue_items ? waits.filter((q) => !q.rid).length : s.queue || 0;
      if (!s.running && !lost && !waits.some((q) => !q.held)) continue;
      // one that waits in the adapter's line runs nothing yet: its words live in its memory alone, so they are kept
      const said = s.line ? (await get(`/v1/sessions/${s.id}/messages?limit=500`, true)).events || [] : [];
      const texts = [];
      for (let i = said.length - 1; i >= 0 && said[i].type === "user" && said[i].queued; i--) texts.unshift(said[i].text);
      ids.push({ id: s.id, lost, ...(texts.length ? { texts } : {}) });
    }
    fs.mkdirSync(KEPT, { recursive: true, mode: 0o700 });
    // the conversations and the sign-in are on the host's disk and no recreate touches them; the list alone is rewritten
    const list = path.join(STATE, "sessions.json");
    if (fs.existsSync(list)) fs.copyFileSync(list, path.join(KEPT, "sessions.json"));
    fs.writeFileSync(AT_WORK, JSON.stringify(ids), { mode: 0o600 });
    // the hook runs this as root; the adapter, which takes the list again at the cut, is the owner of STATE (DGO-4618)
    const own = fs.statSync(STATE);
    if (process.getuid() === 0) for (const f of [KEPT, AT_WORK, path.join(KEPT, "sessions.json")]) if (fs.existsSync(f)) fs.chownSync(f, own.uid, own.gid);
    console.log(`kept: ${ids.length} session(s) at work`);
    process.exit(0);
  }
  if (verb === "resume") {
    let ids = [];
    try { ids = JSON.parse(fs.readFileSync(AT_WORK, "utf8")); } catch { /* none was kept */ }
    if (!ids.length) { console.log("no session was at work, nothing to resume"); process.exit(0); }
    const until = Date.now() + (Number(rest[0]) || 300) * 1000;
    let inside = false;
    while (!(inside = await get("/v1/health").then((h) => !!(h.login && h.login.logged_in), () => false)) && Date.now() < until) await new Promise((r) => setTimeout(r, 2000));
    if (!inside) { console.error(`not signed in, or no answer: ${ids.length} session(s) at work were not resumed (${AT_WORK} keeps them)`); process.exit(1); }
    fs.rmSync(AT_WORK, { force: true });            // told once: a second run never says it twice
    const at = new Date().toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit" });
    const missed = [];
    for (const { id, lost, texts } of ids) {
      const text = texts ? texts.join("\n\n")                 // it never started: his own words, sent again
        : `«קלוד קוד» הופעל מחדש בעדכון של הלשכה ב-${at}. מה שרץ אצלך נקטע: התור שלך, וכל פקודה ברקע. בדוק מה כבר נעשה, והמשך מאותה נקודה.`
          + (lost ? ` ${lost === 1 ? "הודעה אחת שנשלחה אליך בזמן התור לא נקלטה" : `${lost} הודעות שנשלחו אליך בזמן התור לא נקלטו`}, ותוכנן אבד.` : "");
      const r = await fetch(`${base}/v1/sessions/${id}/messages`, { method: "POST", signal: AbortSignal.timeout(60000), body: JSON.stringify({ text, ...(texts ? {} : { source: "claude-code" }) }),
        headers: { authorization: `Bearer ${token()}`, "content-type": "application/json" } }).catch(() => null);
      if (!r || !r.ok) missed.push(id);
    }
    console.log(`resumed ${ids.length - missed.length} of ${ids.length} session(s)${missed.length ? `; no answer from: ${missed.join(" ")}` : ""}`);
    process.exit(missed.length ? 1 : 0);
  }
  console.error(`unknown verb «${verb}»: status | sessions | busy | keep | resume`);
  process.exit(2);
} catch (e) {
  console.error(`the adapter does not answer: ${e.message}`);
  process.exit(verb === "busy" ? 0 : 1);          // a busy that cannot be asked is taken as busy: a recreate is never a guess
}
