// signin.mjs — the Claude account of this copy of «קלוד קוד», signed in through Claude Code's OWN flow (DGO-4336).
//
// The standard way Anthropic allows for a platform that hosts Claude Code (code.claude.com/docs/en/legal-and-compliance,
// read 2026-12-26): the person signs in to the unmodified binary with their own subscription, «sign-in to a Claude account
// must complete through Anthropic's own flow», and the platform does not «collect, store, or intermediate» the credential.
// So: `claude auth login --claudeai` runs in a terminal (pty-login.py); the person approves on claude.ai and pastes the
// code Anthropic shows into the app's screen; the code goes to the CLI as keystrokes and nowhere else; the CLI writes its
// own credential into its own CLAUDE_CONFIG_DIR, which nothing here reads. What this file reads is `claude auth status
// --json`: signed in or not, the account's address and plan, and when the sign-in ends (`loginExpiresAt`: a sign-in lasts
// about 30 days whatever the use — «the underlying refresh-token grant is capped at 30 days»). Before it ends, the owner
// is told with the direct link to the screen, and the renewal is the same 20 seconds.
import { execFile, spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STATUS_MS = 30000;                 // `auth status` is asked at most this often, unless something changed
const HOLD_MS = 300000;                  // a check the CLI did not answer keeps the last known answer this long (DGO-4453)
const LOGIN_TTL_MS = 270000;            // a URL older than this is not handed out again: Anthropic's code lives ~5 min
const WARN_DAYS = 7;
const CODE = /^[A-Za-z0-9_#.\-]{8,512}$/;

// a promise, or `v` after `ms` — the timer cleared once either is in (an uncleared one holds the process for its length)
function within(promise, ms, v) {
  let t;
  return Promise.race([promise, new Promise((r) => { t = setTimeout(() => r(v), ms); })]).finally(() => clearTimeout(t));
}

export class SigninFail extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

export function createSignin({ bin, env, configDir, stateDir, notify = async () => {}, link = "", log = () => {},
                               pty = path.join(HERE, "pty-login.py"), python = "python3", statusMs = STATUS_MS, holdMs = HOLD_MS } = {}) {
  let cached = null, cachedAt = 0, asking = null;
  let pending = null;                    // { child, url, prompt, started, done: Promise<{ok, said}> }
  const seenFile = path.join(stateDir, "signin.json");
  const seen = (() => { try { return JSON.parse(fs.readFileSync(seenFile, "utf8")); } catch { return {}; } })();
  const keep = () => { try { fs.writeFileSync(seenFile + ".tmp", JSON.stringify(seen) + "\n"); fs.renameSync(seenFile + ".tmp", seenFile); } catch (e) { log(`signin state not kept: ${e.message}`); } };

  function ask() {
    return new Promise((resolve) => {
      execFile(bin, ["auth", "status", "--json"], { env, timeout: 20000, maxBuffer: 1 << 20 }, (err, out) => {
        let j = null;
        try { j = JSON.parse(String(out || "").trim()); } catch { j = null; }
        if (!j || typeof j !== "object") return resolve({ known: false, logged_in: false, why: (err && err.message) || "no answer" });
        const ends = j.loginExpiresAt ? Date.parse(j.loginExpiresAt) || Number(j.loginExpiresAt) || null : null;
        resolve({ known: true, logged_in: !!j.loggedIn, method: j.authMethod || null,
                  email: j.email || j.emailAddress || (j.account && j.account.email) || null,
                  organization: j.orgName || j.organization || null,
                  plan: j.subscriptionType || j.subscription || null,
                  expires_at: ends ? new Date(ends).toISOString() : null });
      });
    });
  }

  async function status(fresh = false) {
    if (!fresh && cached && Date.now() - cachedAt < statusMs) return cached;
    if (!asking) asking = ask().then((s) => {
      const at = new Date().toISOString();
      // a question the CLI did not answer (`known:false`: it ran out of its 20 s on a loaded host) is NOT an answer: the last
      // KNOWN one stands — signed in or signed out — for `holdMs` after it was given (its `checked_at`, which a held answer
      // keeps), and never past its own sign-in end; after that it is «not known», said as such (DGO-4453: a slow check made the
      // owner's model picker say «not signed in» for a minute on an account that had been signed in for a day). Only an
      // explicit `loggedIn:false`, or a turn Anthropic refused (markOut), signs it out.
      const age = cached && cached.checked_at ? Date.now() - Date.parse(cached.checked_at) : Infinity;
      const holds = !s.known && cached && cached.known && age < holdMs && !(cached.logged_in && cached.expires_at && Date.parse(cached.expires_at) < Date.now());
      cached = holds ? { ...cached, unanswered: s.why || "no answer", unanswered_at: at } : { ...s, checked_at: at };
      cachedAt = Date.now(); asking = null; return cached;
    });
    return asking;
  }
  const known = () => cached;                                 // the last answer, never waiting (health, the line)
  // a turn that Anthropic refused as signed out says it before the next `auth status` would (claude.mjs)
  function markOut(why) {
    if (cached && cached.logged_in) { cached = { ...cached, logged_in: false, why, checked_at: new Date().toISOString() }; cachedAt = Date.now(); }
  }

  function pendingNow() {
    if (!pending || !pending.url) return null;
    const age = Date.now() - pending.started;
    return { url: pending.url, prompt: !!pending.prompt, started_at: new Date(pending.started).toISOString(),
             expires_in: Math.max(0, Math.round((LOGIN_TTL_MS + 30000 - age) / 1000)) };
  }

  function stop() {
    if (pending && pending.child && pending.child.exitCode === null) { try { pending.child.kill("SIGTERM"); } catch { /* gone */ } }
    pending = null;
  }

  // the URL of a new sign-in; one still fresh is handed out again (two taps on the button are one sign-in) — and so is
  // one still opening: a second tap before the URL came waits for the same one, never kills it (second reader)
  let starting = null;
  function start(opts = {}) {
    if (!starting) starting = open(opts).finally(() => { starting = null; });
    return starting;
  }
  async function open({ email } = {}) {
    if (pending && pending.url && Date.now() - pending.started < LOGIN_TTL_MS && pending.child.exitCode === null) return pendingNow();
    stop();
    const args = [pty, bin, "auth", "login", "--claudeai"];
    if (typeof email === "string" && /^[^\s@]{1,64}@[^\s@]{1,190}$/.test(email.trim())) args.push("--email", email.trim());
    const child = spawn(python, ["-I", ...args], { env: { ...env, BROWSER: "/bin/true" }, stdio: ["pipe", "pipe", "pipe"] });
    const me = { child, url: null, prompt: false, started: Date.now(), result: null };
    pending = me;
    let gotUrl;
    const urlSeen = new Promise((r) => { gotUrl = r; });
    me.done = new Promise((resolve) => {
      readline.createInterface({ input: child.stdout }).on("line", (line) => {
        let e;
        try { e = JSON.parse(line); } catch { return; }
        if (e.url) { me.url = e.url; gotUrl(true); }
        if (e.prompt) me.prompt = true;
        if ("exit" in e) me.result = { ok: !!e.ok, said: String(e.said || "") };
      });
      child.stderr.on("data", () => {});                    // never logged: it could hold what the person typed
      child.on("close", (rc) => { gotUrl(false); resolve(me.result || { ok: rc === 0, said: "" }); });
      // a bridge that could not start, or a stdin that closed under a write: a failed sign-in, never the adapter's crash
      child.on("error", () => { gotUrl(false); resolve(me.result || { ok: false, said: "" }); });
      child.stdin.on("error", () => {});
    });
    const ok = await within(urlSeen, 30000, false);
    if (!ok || !me.url) {
      const r = me.child.exitCode === null ? (me.child.kill("SIGTERM"), { said: "" }) : await me.done;
      if (pending === me) pending = null;
      throw new SigninFail(502, "no-url", `Claude Code did not open a sign-in (${(r && r.said) || "no URL in 30 s"})`);
    }
    log(`sign-in opened (${me.child.pid})`);
    return pendingNow();
  }

  // the code the person pasted, typed into the CLI — and then what the CLI and `auth status` say
  async function submit(code) {
    const c = String(code || "").trim();
    if (!CODE.test(c)) throw new SigninFail(400, "bad-code", "the code is the one claude.ai shows after «Authorize», copied whole");
    const me = pending;
    if (!me || me.child.exitCode !== null) throw new SigninFail(409, "no-login", "no sign-in is open: press «חבר את חשבון Claude» again");
    me.child.stdin.write(c + "\n");
    const r = await within(me.done, 60000, null);
    if (pending === me) pending = null;
    if (!r) { try { me.child.kill("SIGTERM"); } catch { /* gone */ } throw new SigninFail(504, "slow", "Claude Code did not finish the sign-in in 60 s"); }
    const s = await status(true);
    // a held answer is not the CLI's word that this sign-in worked: only an answered check says «signed in» here
    const signed = !!s.logged_in && !s.unanswered;
    if (signed) { seen.signed_in_at = new Date().toISOString(); seen.warned = null; seen.out_told = null; keep(); log("signed in"); }
    return { ok: signed, said: r.said, status: s };
  }

  function cancel() { stop(); return { cancelled: true }; }

  function logout() {
    stop();
    return new Promise((resolve) => {
      execFile(bin, ["auth", "logout"], { env, timeout: 30000 }, async (err) => {
        // the CLI ended its sign-in: what was held about it is gone with it (a silent check after must not read «signed in»)
        if (!err) cached = { known: true, logged_in: false, why: "signed out", checked_at: new Date().toISOString() };
        const s = await status(true);
        resolve({ ok: !s.logged_in, status: s });
      });
    });
  }

  // the owner is told before the sign-in ends, and when it is gone — once each, with the screen's own link
  async function watch() {
    const s = await status(true);
    if (!s.known) return s;
    const day = new Date().toISOString().slice(0, 10);
    if (s.logged_in && s.expires_at) {
      const left = (Date.parse(s.expires_at) - Date.now()) / 86400000;
      if (left <= WARN_DAYS && seen.warned !== day) {
        seen.warned = day; keep();
        const d = Math.max(0, Math.ceil(left));
        // one day is said as one (G89's rule): «מחר», never «בעוד 1 ימים»; the screen is the notice's link, not its text
        const when = d === 0 ? "היום" : d === 1 ? "מחר" : d === 2 ? "בעוד יומיים" : `בעוד ${d} ימים`;
        const whenEn = d === 0 ? "today" : d === 1 ? "tomorrow" : `in ${d} days`;
        await notify({ level: "warning", source_id: `claude-code-expiring-${s.expires_at.slice(0, 10)}`,
                       title: `החיבור של קלוד קוד לחשבון Claude נגמר ${when}`,
                       body: "חידוש לוקח כ-20 שניות, במסך של קלוד קוד: לחיצה על «חבר את חשבון Claude», אישור ב-claude.ai והדבקת הקוד.",
                       title_en: `Claude Code's sign-in ends ${whenEn}`, body_en: "Renewing takes about 20 seconds, on Claude Code's screen.", link }).catch((e) => log(`notice: ${e.message}`));
      }
    }
    if (!s.logged_in && seen.signed_in_at && !seen.out_told) {
      seen.out_told = new Date().toISOString(); keep();
      await notify({ level: "error", source_id: `claude-code-signed-out-${seen.signed_in_at}`,
                     title: "קלוד קוד התנתק מחשבון Claude — עזריה לא שולח אליו עד שיתחבר מחדש",
                     body: "חיבור מחדש לוקח כ-20 שניות, במסך של קלוד קוד: «חבר את חשבון Claude».",
                     title_en: "Claude Code is signed out of Claude", body_en: "Signing in again takes about 20 seconds, on Claude Code's screen.", link }).catch((e) => log(`notice: ${e.message}`));
    }
    return s;
  }

  return { status, known, markOut, start, submit, cancel, logout, watch, pending: pendingNow, stop };
}
