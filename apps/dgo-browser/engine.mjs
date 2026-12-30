// engine.mjs — one headless Chromium, spoken to over a pipe.
//
// The DevTools protocol goes through two inherited file descriptors (--remote-debugging-pipe), so no port of
// this container ever answers "drive the browser". There is no X server, no window manager and no VNC: a page
// is laid out by Chromium and leaves here as HTML (page/agent.js), and pixels are made only when asked for.
import { spawn, spawnSync } from "node:child_process";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import path from "node:path";

const FLAGS = [
  "--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check", "--no-startup-window",
  "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-extensions",
  "--disable-breakpad", "--disable-default-apps", "--disable-gpu", "--mute-audio", "--password-store=basic",
  "--disk-cache-dir=/tmp/dgo-browser-cache", "--disk-cache-size=268435456",      // the profile is backed up; what can be fetched again is not in it
  "--metrics-recording-only", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", // The last one drops, without a word, a press on another site's frame that moved in the last half second — and a picture
  // taken of that frame counts as moving it. What it guards against (a frame slid under a press) browser.mjs checks itself.
  "--disable-features=Translate,MediaRouter,OptimizationHints,DiscardInputEventsToRecentlyMovedFrames",
];

export class Engine extends EventEmitter {
  constructor({ bin = "/usr/bin/chromium", profile = "/profile", args = [], log = console.log } = {}) {
    super();
    Object.assign(this, { bin, profile, args, log, proc: null, starting: null, sandbox: null });
    this.next = 1;
    this.calls = new Map();
  }

  get awake() { return Boolean(this.proc); }

  start() {
    if (this.proc) return Promise.resolve();
    this.starting ||= this.#start().finally(() => { this.starting = null; });
    return this.starting;
  }

  async #start() {
    fs.mkdirSync(this.profile, { recursive: true });
    // A recreated container has a new hostname, and Chromium reads the old one's lock as "in use elsewhere".
    for (const f of ["SingletonLock", "SingletonCookie", "SingletonSocket"]) fs.rmSync(path.join(this.profile, f), { force: true });
    // Chromium's own sandbox where the host allows it; where it does not, say so and go on without it. Whether it is
    // allowed is asked of the kernel first: a Chromium that starts only to refuse costs every wake its start twice.
    this.sandbox ??= spawnSync("unshare", ["--user", "--map-root-user", "--net", "true"]).status === 0;
    const tries = this.sandbox ? [true, false] : [false];
    let last;
    for (const sandbox of tries) {
      try {
        await this.#launch(sandbox);
        this.sandbox = sandbox;
        this.log(`[engine] up${sandbox ? "" : " (this host does not allow Chromium's sandbox)"}`);
        return;
      } catch (e) { last = e; }
    }
    throw last;
  }

  async #launch(sandbox) {
    const args = [...FLAGS, ...(sandbox ? [] : ["--no-sandbox"]), `--user-data-dir=${this.profile}`, ...this.args];
    const proc = spawn(this.bin, args, { stdio: ["ignore", "ignore", "pipe", "pipe", "pipe"] });
    let said = "";
    proc.stderr.on("data", (d) => { said = (said + d).slice(-2000); });
    const [, , , out, inn] = proc.stdio;
    out.on("error", () => {});
    let parts = [];
    inn.on("data", (chunk) => {
      let from = 0;
      for (let at = chunk.indexOf(0); at >= 0; at = chunk.indexOf(0, from)) {
        parts.push(chunk.subarray(from, at));
        const text = (parts.length === 1 ? parts[0] : Buffer.concat(parts)).toString("utf8");
        parts = [];
        from = at + 1;
        this.#heard(text);
      }
      if (from < chunk.length) parts.push(chunk.subarray(from));
    });
    this.proc = proc;
    const gone = new Promise((_, no) => {
      proc.once("error", no);
      proc.once("exit", (code, signal) => {
        const mine = this.proc === proc;
        if (mine) this.proc = null;
        for (const c of this.calls.values()) c.no(new Error("the browser closed"));
        this.calls.clear();
        no(new Error(`chromium exited (${signal || code}): ${said.trim().split("\n").slice(-2).join(" · ")}`));
        if (mine) this.emit("exit", { code, signal });
      });
    });
    gone.catch(() => {});
    await Promise.race([this.send("Browser.getVersion", {}, undefined, 60000), gone]);
  }

  #heard(text) {
    let m;
    try { m = JSON.parse(text); } catch { return; }
    if (m.id) {
      const c = this.calls.get(m.id);
      if (!c) return;
      this.calls.delete(m.id);
      clearTimeout(c.timer);
      if (m.error) c.no(new Error(`${c.method}: ${m.error.message}`)); else c.yes(m.result);
    } else this.emit("event", m.method, m.params || {}, m.sessionId);
  }

  // A minute, not less: on a busy machine a page that is still loading answers after 20 s and more, and what was asked of
  // it (a press, its size) was dropped as if it were dead.
  send(method, params = {}, sessionId, ms = 60000) {
    const proc = this.proc;
    if (!proc) return Promise.reject(new Error("the browser is asleep"));
    const id = this.next++;
    return new Promise((yes, no) => {
      const timer = setTimeout(() => { this.calls.delete(id); no(new Error(`${method}: no answer in ${ms / 1000}s`)); }, ms);
      this.calls.set(id, { yes, no, timer, method });
      proc.stdio[3].write(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }) + "\0");
    });
  }

  // Closed, not killed: a clean exit is what writes the cookies to the profile.
  async stop() {
    const proc = this.proc;
    if (!proc) return;
    const done = new Promise((r) => proc.once("exit", r));
    this.send("Browser.close").catch(() => {});
    const kill = setTimeout(() => proc.kill("SIGKILL"), 15000);
    await done;
    clearTimeout(kill);
  }
}
