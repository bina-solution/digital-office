// claude.mjs — the sessions of «קלוד קוד»: each one the unmodified Claude Code binary, headless (DGO-4336).
//
// A live session is ONE `claude -p --input-format stream-json --output-format stream-json` process, the CLI's documented
// programmatic mode (code.claude.com/docs/en/headless), kept open across turns: a message is a line on its stdin, and
// every answer comes back as a line on its stdout. What Claude Desktop's screen could only be read for, the CLI SAYS:
//   - a message written while a turn runs is queued by the CLI itself and read at the turn's next tool boundary
//     (`priority: "next"`, a steer) or after it (`"later"`);
//   - a stop is a control request, and its answer is a receipt (`interrupt` → `still_queued`, capability
//     interrupt_receipt_v1); so are a model (`set_model` → the model now in effect) and a run mode (`set_permission_mode`);
//   - a refused sign-in is `authentication_failed`, a usage limit is a `rate_limit_event` with `resetsAt`, and every turn
//     ends with a `result`. Measured against 2.1.355 on the HP, 2026-12-26 (ci-artifacts/dgo-4336/NOTES.md).
// A session with no turn for IDLE_MIN is closed and opened again with `--resume` by its next message (0.12–0.15 s).
// Its record is kept in /data; its transcript is the CLI's own (CLAUDE_CONFIG_DIR/projects/…/<uuid>.jsonl).
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";
import { createBetween, isUpdate } from "./between.mjs";
import { createChanges } from "./changes.mjs";
import { effortOn } from "./office-effort.mjs";

export const MODES = [
  { id: "bypassPermissions", name: "Bypass permissions" }, { id: "auto", name: "Auto" }, { id: "acceptEdits", name: "Accept edits" },
  { id: "default", name: "Manual" }, { id: "plan", name: "Plan" }, { id: "dontAsk", name: "Don't ask" },
];
const MODE_IDS = new Set(MODES.map((m) => m.id));
export const EFFORTS = ["low", "medium", "high", "xhigh", "max"];
const KEEP = 3000;                                   // events a session keeps in memory (the rest are in its transcript)
const ID = /^local_([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/;
const minutes = (v, d) => Math.max(1, Number(v) || d) * 60000;
export const SIGNED_OUT = "«קלוד קוד» אינו מחובר לחשבון Claude. מחברים אותו במסך היישום «קלוד קוד», בכפתור «חבר את חשבון Claude».";

/** THE CLI'S ENVIRONMENT (DGO-4365). This app's own knobs are named CLAUDE_CODE_* — and that is Claude Code's own namespace:
 *  the CLI reads CLAUDE_CODE_MAX_TURNS as ITS cap of steps a message (2.1.355: «CLAUDE_CODE_MAX_TURNS must be a positive
 *  integer»), so the app's «4 workers' turns at once» stopped every message after 4 steps (`terminal_reason: max_turns`,
 *  the owner's «שלח לי סמס שלום» among them). None of them is passed on: the CLI is told what it needs by its flags and its
 *  settings.json. Nor is a credential of anyone's that would sign it in behind the person's back — a key in the env
 *  outranks the person's sign-in. → the environment the CLI runs in. */
export function cliEnv(env, own) {
  const out = { ...env, ...own };
  for (const k of Object.keys(out)) if (k.startsWith("CLAUDE_CODE_")) delete out[k];
  for (const k of ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE", "AGENT_TOKEN_FILE"]) delete out[k];
  return out;
}

/** what every shell command of a session goes through (low.sh, DGO-2907) — none where the file cannot be run (a checkout that
 *  lost the mode bit): a command then runs as before, never not at all. */
export function lowPrefix(file = path.join(path.dirname(fileURLToPath(import.meta.url)), "low.sh")) {
  try { fs.accessSync(file, fs.constants.X_OK); return { CLAUDE_CODE_SHELL_PREFIX: file }; } catch { return {}; }
}

export class Fail extends Error {
  constructor(status, code, message, extra) { super(message); this.status = status; this.code = code; this.extra = extra; }
}

// The files of a message (agent.v1 `files`, each by what its upload answered) go to Claude Code by their names, as the
// message's last lines, and it opens them from there — the very lines Azaria's screen writes (azaria ui.mjs withFiles), so
// the screen knows them and shows his own words. They were dropped without a word: `dgo azaria --app claude-code new -f
// <picture>` said «uploaded», and Claude answered that no picture came (2026-12-28, DGO-3651). One that is not a file of
// THIS conversation is refused, never left out.
export function withFiles(id, text, files) {
  if (files === undefined || files === null) return text;
  if (!Array.isArray(files) || files.length > 20) throw new Fail(400, "files", "files is a list, 20 at most");
  if (!files.length) return text;
  const dir = `.claude/uploads/bina-door/${id.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 80)}/`;
  const names = files.map((f) => {
    const r = typeof f === "string" ? f : f && (f.receipt || f.attachment);
    if (typeof r !== "string" || !r.startsWith(dir) || !/^[0-9a-f]{8}-[^/\\\0\r\n]+$/.test(r.slice(dir.length)))
      throw new Fail(400, "files", "a file that was not uploaded to this conversation — upload it first (POST …/upload)");
    return `~/${r}`;
  });
  const he = !text || /[\u0590-\u05ff]/.test(text);
  return `${text || "(קבצים מצורפים)"}\n\n${he ? "הקבצים שצורפו להודעה הזאת:" : "The files attached to this message:"}\n${names.join("\n")}`;
}

// …AND ITS PICTURES GO IN THE MESSAGE ITSELF (DGO-4544; the owner: «למה אתה פותח את התמונה וזה לא מגיע לך ביחד עם הטקסט»).
// Named by its path alone, a picture cost a step before every answer: the model had to open it. It is an `image` block
// beside the text now, as the API and the Agent SDK take one, and its line stays, for work on the file itself. Read off
// those lines, at the one place a message is written to the CLI: so it holds for whoever wrote them — this door's `files`,
// Azaria's screen, a message that waited in line. By its bytes, never its name; what is no such picture, is gone or is
// past the room keeps its line alone, as before. The CLI itself shrinks one that is too large, and says one it cannot
// read (measured on 2.1.355: 6 MB, 9,000 px, a broken file — the conversation went on after each).
const PICTURE_LINE = /^~\/(\.claude\/uploads\/bina-door\/[^\n/.][^\n/]*\/[0-9a-f]{8}-[^\n/]+)$/gm;
const PICTURES_ROOM = 20 << 20;                      // bytes of pictures in one message (the API takes 32 MB, in base64)
function pictureType(b) {
  if (b.subarray(0, 8).toString("hex") === "89504e470d0a1a0a") return "image/png";
  if (b.subarray(0, 3).toString("hex") === "ffd8ff") return "image/jpeg";
  if (b.toString("latin1", 0, 4) === "RIFF" && b.toString("latin1", 8, 12) === "WEBP") return "image/webp";
  return /^GIF8[79]a$/.test(b.toString("latin1", 0, 6)) ? "image/gif" : null;
}
export function withPictures(home, text) {
  const pictures = [];
  let room = PICTURES_ROOM;
  for (const [, receipt] of text.matchAll(PICTURE_LINE)) {
    try {
      const file = path.join(home, receipt), info = fs.lstatSync(file);
      if (!info.isFile() || info.size > room) continue;
      const bytes = fs.readFileSync(file), media_type = pictureType(bytes);
      if (!media_type) continue;
      room -= bytes.length;
      pictures.push({ type: "image", source: { type: "base64", media_type, data: bytes.toString("base64") } });
    } catch { /* gone, or not readable: its line still names it */ }
  }
  return pictures.length ? [{ type: "text", text }, ...pictures] : text;
}

const iso = (ms) => (ms ? new Date(ms).toISOString() : null);
const SENT_BACK = /^Stop hook feedback/;       // how Claude Code opens what a Stop hook told it
function textOf(content) {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content.map((b) => (typeof b === "string" ? b : b && b.type === "text" ? b.text : b && b.type === "image" ? "[image]" : "")).filter(Boolean).join("\n");
}

// ── one session ────────────────────────────────────────────────────────────────────────────────────────────────────
export class Session {
  constructor(hub, rec) {
    Object.assign(this, { hub, rec, proc: null, events: [], seq: 0, subs: new Set(), running: false, queued: 0, waiting: [],
                          ctl: new Map(), lastOut: 0, lastActive: Date.now(), turnAt: 0, restartAfter: false,
                          unread: null, early: null,        // the message the CLI did not echo yet, and a result that came before it (ended)
                          interrupting: 0, crashTold: 0, loaded: false, stderr: "", authFail: false,
                          silent: 0, shows: "updates" });   // the display its process is started with (between.settings), until the CLI names one
  }
  get id() { return this.rec.id; }
  // its process has work in hand: a turn, or a message the CLI was given and has not taken in yet (`waiting`, by uuid)
  get busy() { return this.running || this.waiting.length > 0; }

  // a session opened again after a restart: its past read back from the CLI's transcript, so `seq` goes on from it
  load() {
    if (this.loaded) return;
    this.loaded = true;
    if (!this.rec.started) return;
    const h = this.hub.transcriptEvents(this.rec);
    if (h.length) { this.events = h.concat(this.events); this.seq = Math.max(this.seq, h[h.length - 1].seq); }
  }

  emit(type, data = {}) {
    this.load();
    const ev = { type, seq: ++this.seq, at: new Date().toISOString(), turn: this.rec.turns + (this.running ? 1 : 0), ...data };
    if (type !== "delta") {                               // live tokens reach the readers; the message itself is kept
      this.events.push(ev);
      if (this.events.length > KEEP) this.events.splice(0, this.events.length - KEEP);
    }
    for (const s of this.subs) { try { s(ev); } catch { /* a reader that went away */ } }
    return ev;
  }

  // the process: spawned on the first message, again with --resume after it was closed
  ensure() {
    if (this.proc) return this.proc;
    const h = this.hub, r = this.rec;
    // --replay-user-messages: the CLI echoes each message (its uuid) when it takes it in — the only sure word of which waiting
    // message a turn is (measured on 2.1.355: `queued_turn_count` says 0 with two waiting, and each one gets a turn of its own)
    const args = ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--include-partial-messages", "--replay-user-messages",
                  r.started ? "--resume" : "--session-id", r.uuid,
                  "--permission-mode", r.mode, "--allow-dangerously-skip-permissions", "--add-dir", h.office,
                  "--settings", h.between.settings(r.uuid)];   // the reminder to speak between commands (between.mjs)
    if (r.model) args.push("--model", r.model);
    if (!r.effort && (r.effort = h.effortFor(r.model))) h.save();   // none named: the DGO's own, never the CLI's unsaid (DGO-3976)
    if (r.effort) args.push("--effort", r.effort);
    const p = spawn(h.bin, args, { cwd: h.office, env: h.sessionEnv, stdio: ["pipe", "pipe", "pipe"] });
    this.proc = p;
    this.stderr = "";
    this.lastOut = Date.now();
    // a process already let go (close()) still prints its last lines: they belong to no turn of this session any more
    readline.createInterface({ input: p.stdout }).on("line", (line) => { if (this.proc === p) this.take(line); });
    p.stderr.on("data", (d) => { this.stderr = (this.stderr + d.toString()).slice(-4000); });
    p.stdin.on("error", () => {});
    // a start that failed (no binary, no office folder) is a turn that crashed, said as such — never an exception that
    // would take the whole adapter down with every other session
    p.on("error", (e) => { this.stderr += `\n${e.code || e.message}`; this.closed(p, null, e.code || "error"); });
    p.on("close", (code, sig) => this.closed(p, code, sig));
    // the catalog and the account, asked once of the first live process (the answer to `initialize`); the one that waits
    // ready asks for itself (hub.warm), once
    if (!h.initialized && !this.madeAt) this.control({ subtype: "initialize" }, 30000).then((resp) => h.initFrom(resp)).catch(() => {});
    return p;
  }

  write(obj) {
    const p = this.ensure();
    p.stdin.write(JSON.stringify(obj) + "\n");
  }

  control(request, ms = 15000) {
    const request_id = randomUUID().slice(0, 12);
    return new Promise((resolve, reject) => {
      const t = setTimeout(() => { this.ctl.delete(request_id); reject(new Fail(504, "no-receipt", `Claude Code did not answer «${request.subtype}» in ${ms / 1000} s`)); }, ms);
      this.ctl.set(request_id, { resolve: (v) => { clearTimeout(t); resolve(v); }, reject: (e) => { clearTimeout(t); reject(e); } });
      try { this.write({ type: "control_request", request_id, request }); }
      catch (e) { clearTimeout(t); this.ctl.delete(request_id); reject(e); }
    });
  }

  // a person's (or a caller's) message: a new turn, or — a turn running — the CLI's own queue
  // `source` "user" is a person's message, as «קלוד דסקטופ» says it: Azaria's screen lets go of the message it holds
  // («sent, not taken in yet») only on a `user` event with no source or "user" (the owner's phone, 2026-12-26: «עזריה
  // עובד…» for good under each answer, his message below it, while its turn had ended). `told`: it was said already, in
  // the line it waited in. `rid`: the name the sender gave it, said back wherever the message is (DGO-4616)
  send(text, { steer = false, source = "user", told = false, rid = null } = {}) {
    const uuid = randomUUID();
    const msg = { type: "user", message: { role: "user", content: withPictures(this.hub.env.HOME, text) }, parent_tool_use_id: null, uuid };
    // busy = a turn runs, or a message waits for its own (between one turn's result and the next one's init)
    const joins = this.busy;
    if (joins) msg.priority = steer ? "next" : "later";
    if (!this.rec.title) this.rec.title = text.replace(/\s+/g, " ").trim().slice(0, 80);
    this.write(msg);
    this.lastActive = Date.now();
    this.rec.updated_at = new Date().toISOString();
    // it waits until the CLI echoes it: inside this turn (a steer taken at a tool's end, measured) or as a turn of its
    // own. A queued message is said (`user`) when ITS turn opens, never now: said now, its bubble stood in the middle of
    // the answer still running (second reader #2) — the way «קלוד דסקטופ» says it, when it is taken in
    if (joins) {
      this.waiting.push({ uuid, text, source, told, steer, rid });
      this.queued = this.waiting.length;
      if (steer) this.emit("inbox", { text, source, uuid });
    } else { this.running = true; this.unread = text.startsWith("/") ? null : uuid; this.turnAt = this.lastOut = Date.now(); this.silent = 0; this.emit("turn.start", { uuid }); if (!told) this.emit("user", { text, source, uuid, ...(rid ? { rid } : {}) }); }
    this.hub.save();
    return { uuid, joined: joins, steer: joins && steer };
  }

  take(line) {
    let m;
    try { m = JSON.parse(line); } catch { return; }
    this.lastOut = Date.now();
    const t = m.type;
    if (t === "control_response") {
      const r = m.response || {}, w = this.ctl.get(r.request_id);
      if (!w) return;
      this.ctl.delete(r.request_id);
      return r.subtype === "error" ? w.reject(new Fail(409, r.error_code || "refused", String(r.error || "refused"))) : w.resolve(r.response || {});
    }
    if (t === "control_request") {
      // the CLI asking this side something (a permission, a hook): nothing here answers for a person
      const id = m.request_id;
      try { this.proc.stdin.write(JSON.stringify({ type: "control_response", response: { subtype: "error", request_id: id, error: "«קלוד קוד» answers no question on a person's behalf" } }) + "\n"); } catch { /* gone */ }
      return;
    }
    if (t === "system") {
      if (m.subtype === "init") {
        if (!this.rec.started) { this.rec.started = true; this.hub.save(); }
        if (m.model) this.rec.resolved = m.model;
        if (m.permissionMode && MODE_IDS.has(m.permissionMode)) this.rec.mode = m.permissionMode;
        if (this.early) { clearTimeout(this.early); this.early = null; }   // the turn that began is the message's own
        // an init opens a turn, and only a turn (2.1.355: none at a start with no message): one with no turn running is
        // a waiting message's own turn — a steer first, as the CLI takes `next` before `later` — or, none known, a turn
        // all the same, never one running unseen (second reader #2: a stop, then a message, its turn ran with running off)
        if (!this.running) this.queuedTurn(this.waiting.find((w) => w.steer && !w.started && !w.moving) || this.waiting.find((w) => !w.started && !w.moving));
        return;
      }
      if (m.subtype === "status" && m.permissionMode && MODE_IDS.has(m.permissionMode)) { this.rec.mode = m.permissionMode; return; }
      if (m.subtype === "api_retry") {
        this.emit("retry", { reason: m.error || "retry", attempt: m.attempt ?? null });
        if (m.usage_limit && m.usage_limit.resets_at) this.cut(Number(m.usage_limit.resets_at), m.usage_limit.rate_limit_type);
        return;
      }
      if (m.subtype === "compact_boundary") return void this.emit("step.end", { compacted: true });
      return;
    }
    if (t === "stream_event") {
      const e = m.event || {};
      if (e.type === "content_block_delta" && e.delta) {
        const d = e.delta;
        if (d.type === "text_delta" && d.text) this.emit("delta", { kind: "text", text: d.text });
        else if (d.type === "thinking_delta" && d.thinking) this.emit("delta", { kind: this.shows === "updates" ? "text" : "reasoning", text: d.thinking });
        else if (d.type === "input_json_delta" && d.partial_json) this.emit("delta", { kind: "tool", text: d.partial_json });
      }
      return;
    }
    if (t === "assistant") {
      if (m.parent_tool_use_id) return;                      // a sub-agent's own words stay in its transcript
      if (m.error) {
        const auth = m.error === "authentication_failed" || m.api_error === "no_credential";
        if (auth) { this.authFail = true; this.hub.signedOut(m.api_error || m.error); }
        // the CLI's own words send a person to a terminal; this app has none: its screen is where one signs in
        this.emit("error", { code: auth ? "signed-out" : m.error, message: auth ? SIGNED_OUT : textOf(m.message && m.message.content) || m.error });
        return;
      }
      // the model's line to the person between commands comes inside a thinking block (between.mjs isUpdate). Said as
      // `reasoning` it went into the screen's grey list of steps: 44 commands on end with no word, while the model had
      // written one every 2–4 of them (DGO-4537, the owner's msg 8944)
      if (m.thinking_display) this.shows = m.thinking_display;
      for (const b of (m.message && m.message.content) || []) {
        if (b.type === "text" && b.text) { this.silent = 0; this.emit("assistant", { text: b.text }); }
        else if (b.type === "thinking" && isUpdate(b.thinking, m.thinking_display)) { this.silent = 0; this.emit("assistant", { text: b.thinking.trim(), update: true }); }
        else if (b.type === "thinking" && b.thinking) this.emit("reasoning", { text: b.thinking });
        else if (b.type === "tool_use") { this.silent++; this.emit("tool.call", { id: b.id, name: b.name, args: b.input }); }
      }
      const u = m.message && m.message.usage;
      if (u) this.rec.context = (u.input_tokens || 0) + (u.cache_read_input_tokens || 0) + (u.cache_creation_input_tokens || 0);
      return;
    }
    if (t === "user") {
      if (m.parent_tool_use_id) return;
      if (m.isReplay) {                                     // the CLI took a message in: it waits no more
        if (m.uuid === this.unread) this.unread = null;
        if (this.held.some((h) => h.uuid === m.uuid)) { this.rec.held = this.held.filter((h) => h.uuid !== m.uuid); this.hub.save(); }   // read after all, as the process was closing
        const i = this.waiting.findIndex((w) => w.uuid === m.uuid);
        if (i >= 0) {
          const [w] = this.waiting.splice(i, 1);
          this.queued = this.waiting.length;
          // its init was not seen: the turn opens now — never a second time for one whose turn opened already
          // (reader #3: an echo after that turn's end opened a turn no result would close)
          if (!this.running && !w.started) this.queuedTurn(w);
          // taken in inside a running turn without its own init: said all the same, once — a steer too: unsaid, his words
          // were in the answer and nowhere on the screen (DGO-4616)
          else if (this.running && !w.told) { w.told = true; this.emit("user", { text: w.text, source: w.source, uuid: w.uuid, ...(w.rid ? { rid: w.rid } : {}) }); }
        }
        return;
      }
      const c = m.message && m.message.content;
      // the DGO's Stop hook sent Claude back after its answer (measured on the CLI, 2026-12-29: `isSynthetic`,
      // `hook_feedback`): nobody's message, and what comes next is the same turn going on — as «קלוד דסקטופ» says it
      if (m.isSynthetic && SENT_BACK.test(textOf(c))) return void this.emit("hook", { text: textOf(c).slice(0, 400) });
      if (Array.isArray(c)) for (const b of c) if (b && b.type === "tool_result") this.emit("tool.result", { id: b.tool_use_id, ok: !b.is_error, text: textOf(b.content).slice(0, 20000) });
      return;
    }
    if (t === "rate_limit_event") {
      const i = m.rate_limit_info || {};
      this.hub.limitSeen(i);
      if (i.status === "rejected" && i.resetsAt) this.cut(i.resetsAt * (i.resetsAt < 1e12 ? 1000 : 1), i.rateLimitType);
      return;
    }
    if (t === "result") return this.ended(m);
  }

  /** One message that waits, put into the running turn («steer»), taken back («remove»), or — nothing running — sent on
   *  with all that waits («go»), as Azaria's own queue does it (DGO-4616). The CLI is asked to let go of it first, and only
   *  its yes counts: one it took in meanwhile is not sent twice. */
  async requeue(uuid, action) {
    const gone = () => new Fail(409, "not-waiting", "that message is no longer in the queue"), done = { id: this.id, item_id: uuid };
    const kept = this.held.find((x) => x.uuid === uuid), w = kept || this.waiting.find((x) => x.uuid === uuid);
    if (!w || w.started || w.moving) throw gone();
    if (action === "go") {
      if (!this.busy) return { ...done, sent: this.sendHeld() };
      if (!kept || !this.running) return { ...done, sent: 0 };   // on its way already: the CLI has it
    }
    if (action === "steer" && !this.running) throw new Fail(409, "steer-unavailable", "no turn is running");
    if (kept) this.rec.held = this.held.filter((x) => x !== kept);
    else {
      w.moving = true;
      let r;
      try { r = await this.control({ subtype: "cancel_async_message", message_uuid: uuid }, 20000); } finally { w.moving = false; }
      if (this.held.some((x) => x.uuid === uuid)) {        // a stop came in between, and it is kept: it does not run after it
        if (action === "remove") { this.rec.held = this.held.filter((x) => x.uuid !== uuid); this.hub.save(); return { ...done, removed: true }; }
        return done;
      }
      if (!r || r.cancelled !== true) throw gone();
      this.waiting = this.waiting.filter((x) => x !== w);
      this.queued = this.waiting.length;
      if (action === "steer" && this.interrupting) { this.hold([w]); this.hub.save(); return done; }
    }
    this.hub.save();
    if (action === "remove") {
      if (!this.busy) this.hub.turnEnded(this);            // the last one that held the conversation busy
      return { ...done, removed: true };
    }
    // (the turn may have ended while the CLI answered: then it goes as a message of its own, never lost)
    return { ...done, ...this.send(w.text, { steer: true, source: w.source, told: w.told, rid: w.rid }) };
  }

  /** What was never read and has nowhere to wait — the turn was stopped, the process ended — is kept with the conversation,
   *  in its place in the queue: his words are never lost, and never sent on by themselves. Only what a screen sent (`rid`):
   *  there somebody sees it. */
  get held() { return this.rec.held || []; }
  hold(list) {
    const mine = list.filter((w) => w.rid && !w.told && !w.started && !this.held.some((h) => h.uuid === w.uuid));
    if (mine.length) this.rec.held = [...this.held, ...mine.map(({ uuid, text, source, rid }) => ({ uuid, text, source, rid }))].slice(-50);
  }
  /** …until something goes in again: then they follow, in their order. One that is refused stays, with those after it. */
  sendHeld() {
    let n = 0;
    while (this.held.length) {
      const h = this.held[0];
      if (!this.busy && !this.hub.mayStart(this.rec.lane)) break;   // no place for a turn now: it waits here, not in the line's memory
      this.hub.message(this, { text: h.text, source: h.source, rid: h.rid, held: true });
      this.rec.held = this.held.slice(1); n += 1;
    }
    this.hub.save();
    return n;
  }

  // a waiting message's own turn begins (its init, or its echo with none running): said here, at its turn's start
  queuedTurn(w) {
    clearTimeout(this.unseen);
    this.running = true; this.turnAt = Date.now(); this.silent = 0;
    this.emit("turn.start", { queued: true, ...(w ? { uuid: w.uuid } : {}) });
    if (w) { w.started = true; if (!w.told) this.emit("user", { text: w.text, source: w.source, uuid: w.uuid, ...(w.rid ? { rid: w.rid } : {}) }); w.told = true; }
    this.hub.save();
  }

  cut(resetsAtMs, type) {
    if (!resetsAtMs) return;
    this.rec.cut = { resets_at: iso(resetsAtMs), type: type || null, at: new Date().toISOString(), woke: false };
    this.emit("error", { code: "usage-limit", message: `the account's ${type || "usage"} limit; it resets at ${iso(resetsAtMs)}` });
    this.hub.save();
  }

  ended(m) {
    // A resumed conversation first runs a turn of its own over what was left in it (a background task's notice), and its
    // result came 1 s before the CLI took the message in: said as the message's end, his question was «ended with
    // nothing said» while its answer was being written (msg 9419, DGO-3683). A message the CLI did not echo yet has no
    // end: the result waits for the next turn to begin, and stands only when none does.
    if (this.unread && !m.is_error && !this.interrupting) {
      clearTimeout(this.early);
      this.early = setTimeout(() => { this.early = null; this.unread = null; if (this.running) this.ended(m); }, 30000);
      if (this.early.unref) this.early.unref();
      return;
    }
    this.unread = null;
    const u = m.usage || {};
    this.rec.tokens = { input: (this.rec.tokens?.input || 0) + (u.input_tokens || 0), output: (this.rec.tokens?.output || 0) + (u.output_tokens || 0) };
    const limit = m.is_error && (Number(m.api_error_status) === 429 || /limit/i.test(String(m.result || "")));
    const cancelled = this.interrupting && Date.now() - this.interrupting < 120000;
    this.hub.hungKill.delete(this.id);                    // it ended: whatever stopped it, it is not hung any more
    const reason = cancelled ? "cancelled" : limit ? "usage-limit" : m.is_error ? (m.api_error || m.terminal_reason || "error") : "done";
    if (limit && (!this.rec.cut || this.rec.cut.woke)) {
      // the limit said in words only («You've hit your session limit · resets 3:45pm»): its time is read by the hub
      const at = this.hub.resetOf(String(m.result || ""));
      if (at) this.cut(at, "five_hour");
    }
    const auth = m.is_error && (this.authFail || m.api_error === "no_credential" || /authentication|not logged in/i.test(String(m.api_error || m.result || "")));
    this.authFail = false;
    if (auth) this.hub.signedOut(m.api_error || "authentication_failed");
    const said = auth ? SIGNED_OUT : String(m.result || m.api_error || "");
    this.rec.last_end = { reason: auth ? "signed-out" : reason, at: new Date().toISOString(), ...(m.is_error ? { error: said.slice(0, 300) } : {}) };
    this.rec.updated_at = this.rec.last_end.at;
    this.emit("turn.end", { reason: this.rec.last_end.reason, ok: !m.is_error, ...(m.is_error ? { error: this.rec.last_end.error } : {}),
                            usage: { input: u.input_tokens || 0, output: u.output_tokens || 0 }, duration_ms: m.duration_ms ?? null });
    this.rec.turns = (this.rec.turns || 0) + 1;
    // a result ends ITS turn, always; a message still waiting opens the next one with the CLI's own init (take), never a
    // count the CLI does not keep (`queued_turn_count` is 0 on 2.1.355 with two waiting) — so no turn is left open
    // the stop dropped what was waiting WHEN it was asked (cancel_queued); a message sent after it goes on, its own turn
    // (measured on 2.1.355: interrupt, then a message → the cancelled result, then an init and the message's turn)
    if (cancelled) {
      const dropped = this.dropOnStop || new Set();
      this.interrupting = 0; this.dropOnStop = null;
      this.hold(this.waiting.filter((w) => dropped.has(w.uuid)));
      this.waiting = this.waiting.filter((w) => !dropped.has(w.uuid));
    }
    // a message whose turn this was waits no more, echoed or not (reader #3: kept, it held a worker's slot 30 s)
    this.waiting = this.waiting.filter((w) => !w.started);
    this.queued = this.waiting.length;
    this.running = false;
    // a message that waits is taken in within moments (the next init); one never taken in must not hold the session
    // busy for good — no idle close, no wake after a limit, no new effort (second reader #2) — and letting it go ends
    // what a turn's end ends (the line, a restart that waited for the session to be free)
    clearTimeout(this.unseen);
    if (this.waiting.length) {
      const was = this.waiting.map((w) => w.uuid).join();
      this.unseen = setTimeout(() => {
        if (this.hub.stopped || this.running || this.waiting.map((w) => w.uuid).join() !== was) return;
        this.hub.log(`${this.id}: ${this.waiting.length} message(s) never taken in by Claude Code — let go`);
        this.hold(this.waiting); this.waiting = []; this.queued = 0; this.hub.save();
        this.hub.turnEnded(this);
      }, 30000);
      if (this.unseen.unref) this.unseen.unref();
    }
    // a turn that went through: the limit is behind it (a retry won, a fallback answered); a turn the limit refused ends
    // as an error, and its cut stays (reader #3: «this very turn» kept the cut of a retry that won, and woke a done task)
    if (!m.is_error && this.rec.cut) this.rec.cut = null;
    this.lastActive = Date.now();
    this.hub.save();
    this.hub.turnEnded(this);
  }

  closed(p, code, sig) {
    if (this.proc !== p) return;
    this.proc = null;
    clearTimeout(this.early); this.early = null; this.unread = null;
    for (const [, w] of this.ctl) w.reject(new Fail(502, "closed", "Claude Code's process ended"));
    this.ctl.clear();
    if (this.busy) {                                        // a turn, or messages it had not taken in yet, went with it
      // (one a person stopped, whose process ended before it said so, is stopped: nothing goes on by itself)
      const stopped = this.interrupting && Date.now() - this.interrupting < 120000 && !this.hub.hungKill.has(this.id);
      const why = stopped ? "cancelled" : this.hub.hungKill.has(this.id) ? "hung" : "crashed";
      this.interrupting = 0; this.dropOnStop = null;
      this.hub.hungKill.delete(this.id);
      this.hold(this.waiting);
      this.running = false; this.waiting = []; this.queued = 0;
      this.rec.last_end = { reason: why, at: new Date().toISOString(), error: (this.stderr.trim().split("\n").pop() || `exit ${code ?? sig}`).slice(0, 300) };
      this.emit("turn.end", { reason: why, ok: false, error: this.rec.last_end.error });
      this.hub.save();
      this.hub.turnEnded(this, why);
    }
  }

  close() {
    const p = this.proc;
    if (!p) return;
    // an idle process is let go at once (second reader): a message in the seconds it takes to exit would be written
    // to a closed stdin and lost — the next one opens a fresh `--resume` instead, and closed() ignores this one
    if (!this.busy) {
      this.proc = null;
      for (const [, w] of this.ctl) w.reject(new Fail(502, "closed", "Claude Code's process ended"));
      this.ctl.clear();
    }
    try { p.stdin.end(); } catch { /* gone */ }
    setTimeout(() => { if (p.exitCode === null && p.signalCode === null) { try { p.kill("SIGINT"); } catch { /* gone */ } } }, 5000).unref();
    setTimeout(() => { if (p.exitCode === null && p.signalCode === null) { try { p.kill("SIGTERM"); } catch { /* gone */ } } }, 15000).unref();
  }

  async interrupt() {
    if (!this.running) return { cancelled: false, why: "no turn is running" };
    this.interrupting = Date.now();
    this.dropOnStop = new Set(this.waiting.map((w) => w.uuid));   // what cancel_queued drops: what waits now, no later one
    const receipt = await this.control({ subtype: "interrupt", cancel_queued: true }, 20000);
    this.hub.dropLine(this.id);
    return { cancelled: true, receipt };
  }

  rss() {
    if (!this.proc || !this.proc.pid) return 0;
    try { const m = /VmRSS:\s+(\d+)/.exec(fs.readFileSync(`/proc/${this.proc.pid}/status`, "utf8")); return m ? Number(m[1]) / 1024 : 0; }
    catch { return 0; }
  }

  // the conversation as events: what this process saw, else read back from the CLI's transcript
  past(limit = 500) { this.load(); return this.events.slice(-limit); }

  summary() {
    const r = this.rec, place = this.hub.placeOf(r.id);
    return { id: r.id, title: r.title || "", running: this.running || place > 0, blank: !r.turns && !this.running && place === 0,
             created_at: r.created_at, updated_at: r.updated_at, preset: "claude-code", permissions: r.mode,
             model: { provider: "anthropic", model: r.resolved || this.hub.resolve(r.model) || null }, effort: r.effort || null,
             goal: null, todos: null, turns: r.turns || 0, tokens: r.tokens || { input: 0, output: 0 },
             context: r.context ? { used: r.context, window: null } : null, queue: this.queued + this.held.length,
             queue_items: [...this.held.map((h) => ({ ...h, held: true })), ...this.waiting.filter((w) => !w.started)].map((w) => ({ id: w.uuid, ...(w.held ? { held: true } : {}), ...(w.rid ? { rid: w.rid } : {}), placement: w.steer ? "steering" : "queued", text: w.text, source: w.source })),
             ...(place > 0 ? { line: place, queued: true } : {}), live: !!this.proc,
             ...(r.cut && !r.cut.woke ? { stopped: { why: "usage-limit", resets_at: r.cut.resets_at, type: r.cut.type } } : {}),
             ...(r.last_end ? { last_end: r.last_end } : {}), ...(r.archived ? { archived: true } : {}) };
  }
}

// ── every session of this copy ─────────────────────────────────────────────────────────────────────────────────────
export function createHub({ bin, env, office, configDir, stateDir, signin, notify = async () => {}, log = () => {},
                            maxTurns = 4, maxLive = 6, idleMin = 10, hungMin = 20, rssMaxMb = 1500, ticks = true,
                            readyMin = 20, readyFreeMb = 700, effort = () => null } = {}) {
  const file = path.join(stateDir, "sessions.json"), born = Date.now();
  const sessions = new Map();
  const line = [];                                   // { id, text, steer, lane, qid, at } waiting for a turn
  const hub = { bin, env, sessionEnv: { ...env, ...lowPrefix() }, office, configDir, log, initialized: false, models: [], account: null, version: null, limits: {}, hungKill: new Set() };
  hub.changes = createChanges({ home: stateDir, office, log });
  hub.between = createBetween({ silentOf: (uuid) => { const s = sessions.get(`local_${uuid}`); return s && s.running ? s.silent : 0; },
                                onWrite: (uuid, input, gone) => hub.changes.tool(uuid, sessions.get(`local_${uuid}`)?.turnAt, input, gone), log });

  try {
    const kept = JSON.parse(fs.readFileSync(file, "utf8"));
    for (const rec of kept.sessions || []) if (rec && ID.test(rec.id)) sessions.set(rec.id, new Session(hub, rec));
    // the CLI's catalog from its last `initialize`: after a restart Azaria's picker lists the same models, not the four
    // aliases, until a session asks again (seen 2026-12-26: 14 models, then 4 after a restart)
    if (Array.isArray(kept.models)) hub.models = kept.models.filter((m) => m && typeof m.value === "string");
    if (kept.shape && MODE_IDS.has(kept.shape.mode)) hub.shape = kept.shape;
    // none kept yet: the shape of the person's last conversation, so the first one after a restart finds its process ready
    // too, and not one of the defaults that fits none of theirs
    else {
      const last = [...sessions.values()].map((s) => s.rec).filter((r) => r.lane === "owner" && r.turns && MODE_IDS.has(r.mode))
        .sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))[0];
      if (last) hub.shape = { model: last.model || null, effort: last.effort || null, mode: last.mode };
    }
  } catch { /* a first start */ }
  let saveT = null;
  hub.save = () => {
    if (saveT) return;
    saveT = setTimeout(() => {
      saveT = null;
      const out = JSON.stringify({ sessions: [...sessions.values()].map((s) => s.rec), models: hub.models, shape: hub.shape || undefined }, null, 1);
      try { fs.writeFileSync(file + ".tmp", out); fs.renameSync(file + ".tmp", file); } catch (e) { log(`sessions not kept: ${e.message}`); }
    }, 200);
  };

  hub.initFrom = (resp) => {
    if (!resp) return;
    if (Array.isArray(resp.models) && resp.models.length) { hub.models = resp.models; hub.save(); }
    if (resp.account) hub.account = resp.account;
    if (resp.claude_code_version) hub.version = resp.claude_code_version;
    hub.initialized = true;
  };
  hub.resolve = (m) => {
    if (!m) return null;
    const row = hub.models.find((x) => x.value === m);
    return (row && row.resolvedModel) || m;
  };
  hub.limitSeen = (i) => { if (i && i.rateLimitType) hub.limits[i.rateLimitType] = { status: i.status, resets_at: i.resetsAt ? iso(i.resetsAt * (i.resetsAt < 1e12 ? 1000 : 1)) : null, utilization: i.utilization ?? null, at: new Date().toISOString() }; };
  hub.signedOut = (why) => { if (signin) signin.markOut(why); hub.letGoReady(); };
  // «resets 3:45pm» / «resets 15:45» → the next such time, in this container's clock (TZ is the office's)
  hub.resetOf = (s) => {
    const m = /resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?/i.exec(s);
    if (!m) return null;
    let h = Number(m[1]) % 24; const min = Number(m[2] || 0), ap = (m[3] || "").toLowerCase();
    if (ap === "pm" && h < 12) h += 12; if (ap === "am" && h === 12) h = 0;
    const d = new Date(); d.setHours(h, min, 0, 0);
    if (d.getTime() < Date.now() - 60000) d.setDate(d.getDate() + 1);
    return d.getTime();
  };
  hub.transcriptEvents = (rec) => {
    const out = [];
    let f = null;
    try {
      const root = path.join(configDir, "projects");
      for (const dir of fs.readdirSync(root)) { const p = path.join(root, dir, `${rec.uuid}.jsonl`); if (fs.existsSync(p)) { f = p; break; } }
    } catch { return out; }
    if (!f) return out;
    let seq = 0;
    for (const line of fs.readFileSync(f, "utf8").split("\n")) {
      let e; try { e = JSON.parse(line); } catch { continue; }
      if (e.isSidechain || e.parent_tool_use_id) continue;
      const at = e.timestamp || null, c = e.message && e.message.content;
      // a message taken in inside a running turn is kept as an attachment, never as a user record (read on 2.1.355)
      if (e.type === "attachment" && e.attachment && e.attachment.type === "queued_command" && e.attachment.commandMode === "prompt") {
        const text = textOf(e.attachment.prompt);
        if (text) out.push({ type: "user", seq: ++seq, at, text });
      }
      if (e.type === "user") {
        if (e.isMeta && SENT_BACK.test(textOf(c))) out.push({ type: "hook", seq: ++seq, at, text: textOf(c).slice(0, 400) });
        else if (typeof c === "string") out.push({ type: "user", seq: ++seq, at, text: c });
        else if (Array.isArray(c)) for (const b of c) {
          if (b.type === "tool_result") out.push({ type: "tool.result", seq: ++seq, at, id: b.tool_use_id, ok: !b.is_error, text: textOf(b.content).slice(0, 20000) });
          // (the CLI's own note of where it keeps a message's picture is no word of his)
          else if (b.type === "text" && b.text && !(e.isMeta && b.text.startsWith("[Image: "))) out.push({ type: "user", seq: ++seq, at, text: b.text });
        }
      } else if (e.type === "assistant" && Array.isArray(c)) {
        for (const b of c) {
          if (b.type === "text" && b.text) out.push({ type: "assistant", seq: ++seq, at, text: b.text });
          else if (b.type === "thinking" && isUpdate(b.thinking, e.thinkingDisplay)) out.push({ type: "assistant", seq: ++seq, at, text: b.thinking.trim(), update: true });
          else if (b.type === "thinking" && b.thinking) out.push({ type: "reasoning", seq: ++seq, at, text: b.thinking });
          else if (b.type === "tool_use") out.push({ type: "tool.call", seq: ++seq, at, id: b.id, name: b.name, args: b.input });
        }
      }
    }
    return out.slice(-KEEP);
  };

  const owners = new Set(["owner", "group"]);         // the owner's own turns never wait in the line (as in bina-claude)
  // busy, not running: a session between its turn's result and its waiting message's turn is not free (second reader #2:
  // the line started a turn in that gap, cap + 1 at once)
  const runningWorkers = () => [...sessions.values()].filter((s) => s.busy && !owners.has(s.rec.lane)).length;
  const liveCount = () => [...sessions.values()].filter((s) => s.proc).length;
  hub.turnsNow = () => {
    const all = [...sessions.values()];
    return { running: all.filter((s) => s.busy).length, workers: runningWorkers(), owner: all.filter((s) => s.busy && owners.has(s.rec.lane)).length, live: liveCount() };
  };
  hub.placeOf = (id) => { const i = line.findIndex((x) => x.id === id); return i < 0 ? 0 : i + 1; };
  hub.dropLine = (id) => { for (let i = line.length - 1; i >= 0; i--) if (line[i].id === id) line.splice(i, 1); };
  hub.lineLength = () => line.length;
  const mayStart = hub.mayStart = (lane) => owners.has(lane) || !maxTurns || runningWorkers() < maxTurns;

  // room for one more live process: the oldest idle one is closed first
  function makeRoom() {
    if (!maxLive || liveCount() < maxLive) return;
    const idle = [...sessions.values()].filter((s) => s.proc && !s.busy).sort((a, b) => a.lastActive - b.lastActive);
    if (idle[0]) idle[0].close();
  }

  function startTurn(s, text, opts) {
    if (!s.proc) makeRoom();
    return s.send(text, opts);
  }

  function drain() {
    while (!hub.stopped && line.length && mayStart(line[0].lane)) {
      const it = line.shift(), s = sessions.get(it.id);
      if (!s) continue;
      try { s.sendHeld(); startTurn(s, it.text, { steer: it.steer, source: it.source, told: true }); }
      catch (e) { s.emit("error", { code: "line-failed", message: e.message }); }
    }
  }
  hub.turnEnded = (s, why) => {
    if (s.restartAfter && !s.busy) { s.restartAfter = false; s.close(); }
    drain();
    if (why === "crashed" || why === "hung") hub.afterCrash(s, why);
  };

  // the process died with a turn in hand: opened again on its transcript, and told once an hour to go on
  hub.afterCrash = (s, why) => {
    if (hub.stopped || Date.now() - s.crashTold < 3600000) return;
    s.crashTold = Date.now();
    log(`${s.id}: the turn ended «${why}»; resuming it once`);
    setTimeout(() => {
      if (hub.stopped || s.busy || !signedIn()) return;
      try { startTurn(s, `⟳ התהליך של Claude Code נעצר באמצע (${why === "hung" ? "בלי שום התקדמות" : "נפל"}). המשך בדיוק מאיפה שעצרת.`, { source: "claude-code" }); s.sendHeld(); }
      catch (e) { log(`${s.id}: resume failed: ${e.message}`); }
    }, 3000);
  };
  const signedIn = () => { const k = signin && signin.known(); return !k || k.logged_in !== false; };

  hub.get = (given) => {
    const id = decodeURIComponent(String(given || ""));
    if (sessions.has(id)) return sessions.get(id);
    const hits = [...sessions.keys()].filter((k) => k.startsWith(id) || k.slice(6).startsWith(id));
    if (hits.length === 1) return sessions.get(hits[0]);
    if (hits.length > 1) throw new Fail(409, "ambiguous", `${hits.length} sessions start with ${id}`);
    throw new Fail(404, "no-session", `no session ${id}`);
  };
  hub.list = (all = false) => [...sessions.values()].filter((s) => all || !s.rec.archived).map((s) => s.summary())
    .sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));

  const setting = (b) => {
    const out = {};
    if (b.model != null && b.model !== "") { if (!/^[A-Za-z0-9._\-[\]]{2,80}$/.test(String(b.model))) throw new Fail(400, "model", "model is a model's id or alias, e.g. opus or claude-opus-5-6"); out.model = String(b.model); }
    if (b.effort != null && b.effort !== "") { if (!EFFORTS.includes(String(b.effort))) throw new Fail(400, "effort", `effort is one of ${EFFORTS.join(", ")}`); out.effort = String(b.effort); }
    if (b.mode != null && b.mode !== "") { if (!MODE_IDS.has(String(b.mode))) throw new Fail(400, "mode", `mode is one of ${[...MODE_IDS].join(", ")}`); out.mode = String(b.mode); }
    return out;
  };
  // the level of a session that names none: the DGO's own (office-effort.mjs), as its model has it
  hub.effortFor = (model) => { const word = effort(); return word ? effortOn(word, model, hub.models) : null; };
  hub.defaults = { model: null, get effort() { return effort(); }, mode: "bypassPermissions" };

  // ── THE ONE THAT WAITS READY (DGO-2907, the owner's msg 8936: «המהירות פה קריטית למוצר») ───────────────────────────
  // A new conversation's process was started by its first message, so the person waited for Claude Code to load, run the
  // office's start hook and read its briefs: 0.8 s on a quiet HP, 214 s of the 240 to a «היי» at load 60. One process is
  // started ahead instead, in the shape the person's conversations open with (model, effort, mode), and the next one
  // TAKES it: its message is a line on a stdin that listens. It is no session until then — in no list, under no cap.
  // It read the briefs and the git status when it started, so it is renewed after readyMin; the old one stays until the
  // new one answered `initialize`. None is kept while signed out; under readyFreeMb of free memory none is started, and an
  // old one is let go.
  let ready = null, coming = null, notBefore = 0;
  const shapeOf = (r) => [r.model || "", r.effort || "", r.mode || ""].join("|");
  const record = (set, now) => { const uuid = randomUUID(); return { id: `local_${uuid}`, uuid, title: "", created_at: now, updated_at: now, ...set, lane: null, turns: 0, started: false }; };
  hub.ready = () => ready;
  hub.letGoReady = () => { for (const s of [ready, coming]) if (s) s.close(); ready = coming = null; };
  hub.warm = () => {
    if (!readyMin || hub.stopped) return;
    if (ready && !ready.proc) ready = null;
    if (!signedIn()) return hub.letGoReady();
    const of = hub.shape || hub.defaults, want = { model: of.model, effort: (hub.shape && of.effort) || hub.effortFor(of.model), mode: of.mode };
    if (coming || Date.now() < notBefore) return;
    if (ready && shapeOf(ready.rec) === shapeOf(want) && Date.now() - ready.madeAt < readyMin * 60000) return;
    if (os.freemem() / 1048576 < readyFreeMb) return hub.letGoReady();
    const s = coming = new Session(hub, record({ model: want.model || null, effort: want.effort || null, mode: want.mode }, new Date().toISOString()));
    s.madeAt = Date.now();
    s.control({ subtype: "initialize" }, 180000).then((resp) => {
      hub.initFrom(resp);
      if (coming !== s) return;                           // taken before it was all the way up, or let go
      const old = ready;
      ready = s; coming = null;
      if (old) old.close();
    }).catch((e) => {
      if (coming !== s) return;
      coming = null; s.close();
      notBefore = Date.now() + 10 * 60000;                // it did not come up: not again at every round
      log(`no process waits ready: ${e.message}`);
    });
  };
  // → the ready process as this conversation's own, or null: only the person's, and only one of the very same shape
  function takeReady(set, whose, title, lane) {
    if (!owners.has(whose)) return null;
    const s = [ready, coming].find((x) => x && x.proc && shapeOf(x.rec) === shapeOf(set));
    if (!s) return null;
    if (s === ready) ready = null; else coming = null;
    makeRoom();                                            // it is a live session from here on, under maxLive like any other
    const now = new Date().toISOString();
    Object.assign(s.rec, { title, lane, created_at: now, updated_at: now });
    s.lastActive = Date.now();
    return s;
  }

  function refuseSignedOut() {
    const k = signin && signin.known();
    if (k && k.known && !k.logged_in) throw new Fail(503, "signed-out", SIGNED_OUT + " (nothing was sent)");
  }

  // POST /v1/sessions → [status, body]
  hub.create = (b = {}) => {
    const set = setting(b);
    const text = typeof b.text === "string" ? b.text.trim() : "";
    if (text) refuseSignedOut();
    const full = { model: set.model || hub.defaults.model, effort: set.effort || hub.effortFor(set.model || hub.defaults.model), mode: set.mode || hub.defaults.mode };
    const lane = typeof b.lane === "string" ? b.lane : null, title = typeof b.title === "string" ? b.title.slice(0, 120) : "";
    // a conversation opened with no message is a person's, on a screen: Azaria's opens it, then sends the words to it
    // with their lane (ui.mjs create) — the way every «היי» from the phone's home comes
    const s = takeReady(full, text ? lane : "owner", title, lane) || new Session(hub, { ...record(full, new Date().toISOString()), title, lane });
    const rec = s.rec;
    sessions.set(rec.id, s);
    if (lane === "owner" || (owners.has(lane) && !hub.shape)) hub.shape = full;
    // the next one is started once this message is on its way: not beside it, for the same cores
    notBefore = Math.max(notBefore, Date.now() + 8000);
    if (ticks) setTimeout(hub.warm, 8100).unref();
    hub.save();
    if (!text) return [201, { id: rec.id, preset: "claude-code" }];
    if (!mayStart(rec.lane)) {
      const qid = randomUUID().slice(0, 8);
      line.push({ id: rec.id, text, steer: false, lane: rec.lane, qid, at: Date.now(), source: b.source || "user" });
      s.emit("user", { text, source: b.source || "user", queued: true, line: line.length });
      return [202, { id: rec.id, preset: "claude-code", queued: true, queue: line.length, qid }];
    }
    startTurn(s, text, { source: b.source || "user" });
    return [201, { id: rec.id, preset: "claude-code" }];
  };

  // POST /v1/sessions/{id}/messages → [status, body]
  hub.message = (s, b = {}) => {
    const text = withFiles(s.id, typeof b.text === "string" ? b.text.trim() : "", b.files);
    if (!text) throw new Fail(400, "no-text", "text is required");
    refuseSignedOut();
    if (b.lane && !s.rec.lane) s.rec.lane = String(b.lane);
    if (b.lane === "owner" && !s.rec.turns) hub.shape = { model: s.rec.model, effort: s.rec.effort, mode: s.rec.mode };
    const rid = typeof b.rid === "string" && /^[\w-]{8,64}$/.test(b.rid) ? b.rid : null;
    if (s.busy) return [202, { accepted: true, ...s.send(text, { steer: !!b.steer, source: b.source || "user", rid }) }];
    if (!mayStart(s.rec.lane)) {
      const qid = randomUUID().slice(0, 8);
      line.push({ id: s.id, text, steer: false, lane: s.rec.lane, qid, at: Date.now(), source: b.source || "user" });
      s.emit("user", { text, source: b.source || "user", queued: true, line: line.length });
      return [202, { accepted: true, queued: true, queue: line.length, qid }];
    }
    // what waits from before (`hold`) goes with it: before his next message, after another's
    const before = s.held.length && !b.held && rid;
    if (before) { s.sendHeld(); return [202, { accepted: true, ...s.send(text, { source: b.source || "user", rid }) }]; }
    const out = startTurn(s, text, { source: b.source || "user", rid });
    if (s.held.length && !b.held) s.sendHeld();
    return [202, { accepted: true, ...out }];
  };

  hub.model = async (s, b = {}) => {
    const set = setting({ model: b.model, effort: b.effort });
    if (set.model) {
      if (s.proc) { const r = await s.control({ subtype: "set_model", model: set.model }); s.rec.resolved = r.model || hub.resolve(set.model); }
      else s.rec.resolved = hub.resolve(set.model);
      s.rec.model = set.model;
    }
    if (set.effort && set.effort !== s.rec.effort) {
      s.rec.effort = set.effort;
      if (s.proc) { if (s.busy) s.restartAfter = true; else s.close(); }   // --effort is a start flag: the next turn opens with it
    }
    hub.save();
    return { id: s.id, provider: "anthropic", model: s.rec.resolved || hub.resolve(s.rec.model), effort: s.rec.effort || null, default: "kept" };
  };
  hub.mode = async (s, b = {}) => {
    const set = setting({ mode: b.mode });
    if (!set.mode) throw new Fail(400, "mode", "mode is required");
    if (s.proc) { const r = await s.control({ subtype: "set_permission_mode", mode: set.mode }); s.rec.mode = (r && r.mode) || set.mode; }
    else s.rec.mode = set.mode;
    hub.save();
    return { id: s.id, model: s.rec.resolved || hub.resolve(s.rec.model), effort: s.rec.effort || null, mode: s.rec.mode };
  };
  hub.rename = (s, title) => { s.rec.title = String(title || "").slice(0, 120); hub.save(); return { id: s.id, title: s.rec.title }; };
  hub.archive = (s) => { s.rec.archived = true; s.close(); hub.save(); return { id: s.id, archived: true }; };
  hub.unarchive = (s) => { delete s.rec.archived; hub.save(); return { id: s.id, archived: false }; };

  // ── the rounds: idle processes closed, hung turns stopped, fat processes renewed, limited sessions woken ──────────
  const IDLE = minutes(idleMin, 10), HUNG = minutes(hungMin, 20);
  const woke = [];
  hub.round = () => {
    const now = Date.now();
    // the person's last conversation keeps its process for an hour, not ten minutes: their next message in it is a line on
    // a stdin that listens, never a boot (DGO-2907). One, so it costs one idle process; `makeRoom` may still close it
    const last = [...sessions.values()].filter((s) => s.proc && s.rec.lane === "owner").sort((a, b) => b.lastActive - a.lastActive)[0];
    for (const s of sessions.values()) {
      if (s.proc && !s.busy && now - s.lastActive > (s === last ? Math.max(IDLE, 3600000) : IDLE)) { log(`${s.id}: idle ${Math.round((now - s.lastActive) / 60000)} min, closed`); s.close(); }
      if (s.running && now - s.lastOut > HUNG && !hub.hungKill.has(s.id)) {
        log(`${s.id}: no word from Claude Code for ${Math.round((now - s.lastOut) / 60000)} min — stopped`);
        hub.hungKill.add(s.id);
        s.interrupt().catch(() => {});
        // the same process in the same turn, or nothing: a turn begun after the stop is not the hung one (second reader)
        const p = s.proc, at = s.turnAt;
        setTimeout(() => {
          if (s.running && s.proc && s.proc === p && s.turnAt === at) { try { p.kill("SIGKILL"); } catch { /* gone */ } }
          else hub.hungKill.delete(s.id);
        }, 90000).unref();
      }
      if (s.proc && rssMaxMb && s.rss() > rssMaxMb) { if (s.busy) s.restartAfter = true; else { log(`${s.id}: ${Math.round(s.rss())} MB, renewed`); s.close(); } }
      const c = s.rec.cut;
      if (c && !c.woke && !s.busy && Date.parse(c.resets_at) + 60000 <= now) {
        if (now - Date.parse(c.at) > 6 * 3600000) { c.woke = true; hub.save(); continue; }
        while (woke.length && now - woke[0] > 600000) woke.shift();
        if (woke.length >= 3 || !signedIn()) continue;
        woke.push(now); c.woke = true; hub.save();
        log(`${s.id}: the account's limit reset at ${c.resets_at}; going on`);
        try { startTurn(s, "⟳ המכסה של המנוי התאפסה. המשך בדיוק מאיפה שעצרת.", { source: "claude-code" }); }
        catch (e) { log(`${s.id}: wake failed: ${e.message}`); }
      }
    }
    drain();
    hub.warm();
  };
  if (ticks) setTimeout(() => { try { hub.warm(); } catch (e) { log(`ready: ${e.message}`); } }, 3000).unref();
  if (ticks) setInterval(() => { try { hub.round(); } catch (e) { log(`round: ${e.message}`); } }, 30000).unref();

  // who is at work at this moment, in the words `cli.mjs resume` reads (its `keep` asks the same from outside)
  hub.atWork = () => [...sessions.values()].filter((s) => !s.rec.archived && (s.busy || hub.placeOf(s.id) > 0)).map((s) => {
    const texts = line.filter((x) => x.id === s.id).map((x) => x.text);
    return s.busy ? { id: s.id, lost: s.waiting.filter((w) => !w.rid).length + texts.length } : { id: s.id, lost: 0, texts };
  });
  // A recreate is under way when `keep` has left its list — and the list is taken again here, at the cut itself: an image
  // built in between held the stop back 34 minutes on 2026-12-28, and a session opened in them (the owner's msg 9088)
  // was cut, was told nothing, and «resumed 12 of 12» was said (DGO-4618). A write that fails leaves the list of `keep`.
  // Taken once, and only over a list this process saw kept: an older one is still owed to those a stop before it cut.
  hub.shutdown = () => {
    const again = hub.stopped;
    hub.stopped = true;
    const kept = path.join(stateDir, "recreate", "at-work.json");
    try {
      if (!again && fs.statSync(kept).mtimeMs > born) { fs.writeFileSync(`${kept}.new`, JSON.stringify(hub.atWork()), { mode: 0o600 }); fs.renameSync(`${kept}.new`, kept); }
    } catch (e) { if (e.code !== "ENOENT") log(`who is at work was not taken again: ${e.message}`); }
    hub.letGoReady();
    for (const s of sessions.values()) { s.hold(s.waiting); s.close(); }
    hub.save();
  };
  hub.all = () => [...sessions.values()];
  return hub;
}
