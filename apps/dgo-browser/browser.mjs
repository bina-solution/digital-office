// browser.mjs — the DGO's browser as its viewers know it: tabs, what each one shows, and the hands on it.
//
// A tab is a record (address, title); its Chromium page exists only while someone looks at it or works on it:
//   watched → live · nobody watches → frozen (no script runs) · a few minutes later → closed, the address kept
//   · nobody anywhere → Chromium itself exits, and the next visitor starts it (about a second).
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fetchFilm, goes, Reel } from "./film.mjs";
import { address, keyEvents, passive, sniff, screen, throughHere } from "./rules.mjs";

const random = () => "_" + crypto.randomBytes(12).toString("hex");
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// What is done INSIDE the page, in the order it was done.
const PAGE = new Set(["press", "hover", "wheel", "drag", "scroll", "type", "write", "key", "set", "choose", "raw"]);
// …and of that, what is done at a place on it.
const PLACE = new Set(["press", "hover", "wheel", "drag", "raw"]);

class Tab {
  constructor({ id = crypto.randomBytes(5).toString("hex"), url = "about:blank", title = "" } = {}) {
    Object.assign(this, { id, url, title, target: null, session: null, viewers: new Set(), used: Date.now(), busy: 0, loading: false,
      frozen: false, crashed: false, starting: null, line: Promise.resolve(), turn: Promise.resolve(), stirred: 0, view: null, islands: [], frames: new Set(), next: null, drawing: false, casting: false, dialog: null, chooser: null, reels: new Map(), players: null, can: "" });
  }
  get live() { return Boolean(this.session); }
}

export class Browser {
  constructor({ engine, recorder, agent, media = "", data = "/data", files = "/tmp/dgo-browser", limits = {}, search, log = console.log }) {
    Object.assign(this, { engine, data, files, search, log });
    this.limits = { tabs: 24, discardMs: 3 * 60e3, sleepMs: 5 * 60e3, ...limits };
    this.bind = random();
    this.handle = random();
    const names = `(()=>{const BIND=${JSON.stringify(this.bind)},HANDLE=${JSON.stringify(this.handle)},CAN=${JSON.stringify(this.can = random())};${media || "const MEDIA=undefined;"}\n`;
    // a frame of another site is not recorded and has no hands of ours in it: only what it plays is handed on
    this.within = `${names}delete globalThis[BIND];})();`;
    this.source = names +
      `const RECORD=(()=>{const module={exports:{}},exports=module.exports;const define=undefined;${recorder}\n;return module.exports;})();${agent}\n})();`;
    new vm.Script(this.source); new vm.Script(this.within);      // a recorder that does not parse fails here and not, silently, in every page
    this.tabs = new Map();
    this.sessions = new Map();       // DevTools session → { tab, page }
    this.fresh = new Map();          // a target that attached before its tab knew its name
    this.coming = new Map();
    this.cache = new Map();          // address → { type, body }: what several viewers and reloads ask again
    this.cached = 0;
    this.downloads = new Map();
    this.quiet = Date.now();
    engine.on("event", (...a) => this.#event(...a));
    engine.on("exit", () => this.#gone());
    try { for (const t of JSON.parse(fs.readFileSync(path.join(data, "tabs.json"), "utf8"))) { const tab = new Tab(t); this.tabs.set(tab.id, tab); } } catch { /* a first run */ }
    this.clock = setInterval(() => this.tidy().catch((e) => log(`[browser] tidy: ${e.message}`)), 15000);
  }

  // ── the engine ──
  async wake() {
    this.quiet = Date.now();
    if (this.waking) return this.waking;             // up, but not set up yet
    if (this.engine.awake) return;
    this.waking = (async () => {
      await this.engine.start();
      const s = (m, p) => this.engine.send(m, p);
      fs.mkdirSync(path.join(this.files, "down"), { recursive: true });
      await s("Target.setDiscoverTargets", { discover: true });
      await s("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true });
      await s("Browser.setDownloadBehavior", { behavior: "allowAndName", downloadPath: path.join(this.files, "down"), eventsEnabled: true });
      const { userAgent, product } = await s("Browser.getVersion");
      this.version = String(product).split("/")[1] || "150.0.0.0";
      this.agent = userAgent.replace("HeadlessChrome", "Chrome");
      await this.#cookies("in");
    })().finally(() => { this.waking = null; });
    return this.waking;
  }

  // A sign-in kept in a session cookie dies with the process, and this process sleeps every day.
  async #cookies(way) {
    const file = path.join(this.engine.profile, "dgo-session-cookies.json");
    try {
      if (way === "out") {
        const { cookies } = await this.engine.send("Storage.getCookies");
        fs.writeFileSync(file, JSON.stringify(cookies.filter((c) => c.session)), { mode: 0o600 });
      } else if (fs.existsSync(file)) {
        const cookies = JSON.parse(fs.readFileSync(file, "utf8")).map(({ size, session, expires, ...c }) => c);
        if (cookies.length) await this.engine.send("Storage.setCookies", { cookies });
      }
    } catch (e) { this.log(`[browser] session cookies ${way}: ${e.message}`); }
  }

  async sleep() {
    if (!this.engine.awake) return;
    await this.#cookies("out");
    await this.engine.stop();
  }

  #gone() {
    this.sessions.clear();
    this.fresh.clear();
    for (const t of this.tabs.values()) this.#drop(t);
    for (const t of this.tabs.values()) if (t.viewers.size) this.#show(t).catch((e) => this.#tell(t, { t: "bad", why: "engine", say: e.message }));
  }

  #drop(t) { for (const f of t.frames) this.sessions.delete(f); Object.assign(t, { frames: new Set(), target: null, session: null, frozen: false, islands: [], casting: false, dialog: null, chooser: null, loading: false, can: "" }); this.#films(t, true); }

  async tidy(now = Date.now()) {
    if (!this.engine.awake) return;
    let used = false;
    for (const t of this.tabs.values()) {
      if (t.viewers.size || t.busy) { used = true; continue; }
      if (t.live && now - t.used > this.limits.discardMs) await this.#discard(t);
    }
    if (used) this.quiet = now;
    else if (now - this.quiet > this.limits.sleepMs) { this.log("[browser] nobody is looking: asleep"); await this.sleep(); }
  }

  async #discard(t) {
    const target = t.target;
    if (t.session) this.sessions.delete(t.session);
    this.#drop(t);
    if (target) await this.engine.send("Target.closeTarget", { targetId: target }).catch(() => {});
  }

  save() {
    clearTimeout(this.saving);
    this.saving = setTimeout(() => {
      const file = path.join(this.data, "tabs.json");
      try {
        fs.writeFileSync(file + ".new", JSON.stringify([...this.tabs.values()].map(({ id, url, title }) => ({ id, url, title }))), { mode: 0o600 });
        fs.renameSync(file + ".new", file);
      } catch (e) { this.log(`[browser] tabs.json: ${e.message}`); }
    }, 300);
  }

  // ── tabs ──
  list() { return [...this.tabs.values()].map((t) => ({ id: t.id, url: t.url, title: t.title || t.url, live: t.live, watched: t.viewers.size })); }
  #everyone(m) { for (const t of this.tabs.values()) this.#tell(t, m); }
  #tell(t, m) { const s = JSON.stringify(m); for (const v of t.viewers) v.send(s); }
  #changed(t) { this.save(); this.#everyone({ t: "tabs", tabs: this.list() }); if (t) this.#tell(t, this.state(t)); }
  state(t) { return { t: "tab", id: t.id, url: t.url, title: t.title, loading: t.loading, back: Boolean(t.back), fwd: Boolean(t.fwd) }; }

  open(url = "about:blank") {
    if (this.tabs.size >= this.limits.tabs) throw new Error(`there are already ${this.tabs.size} tabs`);
    const t = new Tab({ url });
    this.tabs.set(t.id, t);
    this.#changed();
    return t;
  }

  async close(id) {
    const t = this.tabs.get(id);
    if (!t) return false;
    this.tabs.delete(id);
    const orphans = [...t.viewers];
    t.viewers.clear();
    await this.#discard(t);
    this.#changed();
    if (orphans.length) {
      const next = [...this.tabs.values()].pop() || this.open();
      for (const v of orphans) await this.look(v, next.id);
    }
    return true;
  }

  // The tab's page, made if there is none. Whoever needs it holds `busy` while working.
  async page(t) {
    await this.wake();
    t.used = Date.now();
    if (t.session) {
      if (t.frozen) { t.frozen = false; await this.#on(t, "Page.setWebLifecycleState", { state: "active" }); }
      return t;
    }
    t.starting ||= (async () => {
      const url = t.url;                       // the new page says "about:blank" of itself before it goes anywhere
      const { targetId } = await this.engine.send("Target.createTarget", { url: "about:blank" });
      for (const end = Date.now() + 20000; !this.fresh.has(targetId) && Date.now() < end;) await wait(10);
      const session = this.fresh.get(targetId);
      this.fresh.delete(targetId);
      if (!session) throw new Error("the page did not open");
      await this.#adopt(t, targetId, session);
      if (!this.tabs.has(t.id)) return void await this.#discard(t);       // closed while it was opening
      // an address typed while the page was opening is where it goes, and the one before it is not asked for
      for (let n = t.next || (url !== "about:blank" && url); n; n = t.next) { t.next = null; await this.#go(t, n); }
    })().finally(() => { t.starting = null; });
    await t.starting;
    return t;
  }

  async #adopt(t, target, session) {
    Object.assign(t, { target, session, crashed: false, lost: null });
    this.sessions.set(session, { tab: t, page: true });
    const s = (m, p) => this.engine.send(m, p, session);
    const all = [
      s("Page.enable"),
      s("Runtime.enable"),                    // without it the channel is gone at the first navigation
      s("Runtime.addBinding", { name: this.bind }),
      s("Page.addScriptToEvaluateOnNewDocument", { source: this.source, runImmediately: true }),
      s("Page.setInterceptFileChooserDialog", { enabled: true }),
      s("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true }),
      this.#fit(t),
      s("Runtime.runIfWaitingForDebugger"),
    ];
    const done = await Promise.allSettled(all);
    const bad = done.find((d) => d.status === "rejected");
    if (bad) this.log(`[browser] a page's set-up: ${bad.reason.message}`);
  }

  #on(t, method, params, ms) { return this.engine.send(method, params, t.session, ms); }

  #phone() { return `Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 (KHTML, like Gecko) ${(this.agent.match(/Chrome\/\d+/) || ["Chrome/150"])[0]}.0.0.0 Mobile Safari/537.36`; }

  // The name a page is given: Chromium's own, with its number, the same in the page, in frames of other sites and in the
  // hints a site asks for. A frame used to be told «HeadlessChrome» while the page round it was told «Chrome».
  #name(t, on) {
    const mobile = Boolean(([...t.viewers].pop()?.screen || t.view)?.mobile), brand = (n, m) => [{ brand: "Not:A-Brand", version: n }, { brand: "Chromium", version: m }];
    return on("Emulation.setUserAgentOverride", { userAgent: mobile ? this.#phone() : this.agent, acceptLanguage: "he-IL,he,en-US,en", userAgentMetadata: {
        brands: brand("8", this.version.split(".")[0]), fullVersionList: brand("8.0.0.0", this.version), mobile, model: "", wow64: false,
        ...(mobile ? { platform: "Android", platformVersion: "14.0.0", architecture: "", bitness: "" } : { platform: "Linux", platformVersion: "", architecture: "x86", bitness: "64" }) } });
  }

  // The page is laid out at the size of the screen it is seen on — that is what makes it a phone's page on a phone.
  async #fit(t) {
    const v = [...t.viewers].pop();
    const m = v ? v.screen : t.view || screen({ w: 1280, h: 800 });
    const was = t.view;
    t.view = m;
    await Promise.all([
      this.#plain(t),
      this.#on(t, "Emulation.setDeviceMetricsOverride", m),
      this.#on(t, "Emulation.setTouchEmulationEnabled", { enabled: m.mobile }),
      this.#name(t, (method, p) => this.#on(t, method, p)),
    ]);
    return Boolean(was && was.mobile !== m.mobile);
  }

  async #go(t, url) {
    t.loading = true;
    t.why = "";
    this.#tell(t, this.state(t));
    const r = await this.#on(t, "Page.navigate", { url }, 45000);
    if (r.errorText && r.errorText !== "net::ERR_ABORTED") {
      t.loading = false; t.why = r.errorText;
      if (t.lost) t.lost.say = t.why;
      this.#tell(t, t.lost || { t: "bad", why: "net", say: t.why, url });
    }
  }

  // ── events ──
  #event(method, p, sid) {
    if (method === "Target.attachedToTarget") return void this.#attached(p, sid).catch((e) => this.log(`[browser] attach: ${e.message}`));
    if (method === "Target.detachedFromTarget") {
      const at = this.sessions.get(p.sessionId);
      if (at && !at.page) {
        at.tab.frames.delete(p.sessionId); this.sessions.delete(p.sessionId);
        const gone = [...at.tab.players || []].filter(([, sid]) => sid === p.sessionId).map(([key]) => [key, 0]);
        if (gone.length) this.#tell(at.tab, { t: "p", l: gone });
      }
      return;
    }
    if (method === "Target.targetInfoChanged") {
      if (p.targetInfo.type === "iframe") { for (const at of this.sessions.values()) if (at.target === p.targetInfo.targetId) at.url = p.targetInfo.url; return; }
      const t = this.#byTarget(p.targetInfo.targetId);
      if (t && !t.title && p.targetInfo.title !== "about:blank") { t.title = p.targetInfo.title; this.#changed(t); }
      return;
    }
    if (method === "Target.targetDestroyed") {
      const t = this.#byTarget(p.targetId);
      if (t) { this.sessions.delete(t.session); this.#drop(t); this.close(t.id).catch(() => {}); }
      return;
    }
    if (method === "Browser.downloadWillBegin") {
      const t = [...this.tabs.values()].find((x) => x.viewers.size) || null;
      this.downloads.set(p.guid, { name: path.basename(p.suggestedFilename || "file"), tab: t, ready: false });
      return;
    }
    if (method === "Browser.downloadProgress") {
      const d = this.downloads.get(p.guid);
      if (!d || p.state === "inProgress") return;
      d.ready = p.state === "completed";
      if (d.tab) this.#tell(d.tab, d.ready ? { t: "file", id: p.guid, name: d.name, size: p.receivedBytes } : { t: "bad", why: "download", say: d.name });
      if (!d.ready) this.downloads.delete(p.guid);
      return;
    }
    const at = this.sessions.get(sid);
    if (!at) return;
    const t = at.tab;
    if (!at.page) {
      if (method === "Runtime.bindingCalled" && p.name === this.bind) this.#said(t, p.payload, sid);
      else if (method === "Page.frameNavigated") {
        if (p.frame.id === at.target) at.url = p.frame.url;
        this.#open(sid, p.frame.id === at.target).catch(() => {});
      }
      return;
    }
    switch (method) {
      case "Runtime.bindingCalled": if (p.name === this.bind) this.#said(t, p.payload); break;
      case "Page.frameNavigated":
        if (p.frame.parentId) break;
        // a site that did not open: Chromium shows a page of its own at an address of its own. The tab stays at the address
        // that was asked for, or «again» would ask for that page; and what is said of it is said here, in the DGO's words.
        t.lost = p.frame.unreachableUrl ? { t: "bad", why: "net", say: t.why || "", url: p.frame.unreachableUrl } : null;
        t.url = t.lost ? t.lost.url : p.frame.url + (p.frame.urlFragment || "");
        t.why = "";
        t.islands = [];
        t.title = "";
        t.came = Date.now() - (t.went || Date.now());                 // the site has answered; `went` is when it was asked
        this.#films(t);
        this.#history(t);
        if (t.lost) this.#tell(t, t.lost);
        if (p.type === "BackForwardCacheRestore") this.again(t);      // the same document as before: it has nothing new to say by itself
        break;
      case "Page.navigatedWithinDocument": if (p.frameId === t.target) { t.url = p.url; this.#history(t); } break;
      case "Page.frameStartedLoading": if (p.frameId === t.target) { t.loading = true; t.went = Date.now(); this.#tell(t, this.state(t)); } break;
      case "Page.frameStoppedLoading": if (p.frameId === t.target) { t.loading = false; this.#tell(t, this.state(t)); } break;
      case "Page.javascriptDialogOpening":
        if (t.viewers.size) { t.dialog = { t: "ask", kind: p.type, say: p.message, value: p.defaultPrompt || "" }; this.#tell(t, t.dialog); }
        else this.#on(t, "Page.handleJavaScriptDialog", { accept: p.type === "beforeunload" }).catch(() => {});
        break;
      case "Page.javascriptDialogClosed": t.dialog = null; this.#tell(t, { t: "asked" }); break;
      case "Page.fileChooserOpened": t.chooser = p.backendNodeId; this.#tell(t, { t: "pick", many: p.mode === "selectMultiple" }); break;
      case "Page.screencastFrame": this.#frame(t, p); break;
      case "Inspector.targetCrashed": { const lost = t.lost; t.crashed = true; this.#discard(t).then(() => { if (!lost) this.#tell(t, { t: "bad", why: "crash" }); }); break; }      // of a site that did not open nothing is lost
    }
  }

  #byTarget(id) { for (const t of this.tabs.values()) if (t.target === id) return t; return null; }

  async #attached({ sessionId, targetInfo, waitingForDebugger }, parent) {
    const s = (m, p) => this.engine.send(m, p, sessionId);
    if (targetInfo.type === "page") {
      if (this.#byTarget(targetInfo.targetId)) return void await this.engine.send("Target.detachFromTarget", { sessionId }, parent).catch(() => {});
      if (!targetInfo.openerId) { this.fresh.set(targetInfo.targetId, sessionId); return; }
      // a page opened a window: it is a tab here, and whoever was looking at the page follows it
      const from = this.#byTarget(targetInfo.openerId);
      if (this.tabs.size >= this.limits.tabs) return void await this.engine.send("Target.closeTarget", { targetId: targetInfo.targetId }).catch(() => {});
      const t = new Tab({ url: targetInfo.url || "about:blank" });
      this.tabs.set(t.id, t);
      if (from) t.view = from.view;
      const followers = from ? [...from.viewers] : [];
      await this.#adopt(t, targetInfo.targetId, sessionId);
      this.#changed();
      for (const v of followers) await this.look(v, t.id);
      return;
    }
    const owner = this.sessions.get(parent);
    if (targetInfo.type === "iframe" && owner) {
      this.sessions.set(sessionId, { tab: owner.tab, page: false, target: targetInfo.targetId, url: targetInfo.url });
      owner.tab.frames.add(sessionId);
      const can = owner.tab.can && `Object.defineProperty(globalThis,${JSON.stringify(this.can)},{value:${owner.tab.can},configurable:true})`;
      await Promise.allSettled([
        s("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true }),
        // no Runtime.enable: a page can tell that it is on, and a frame that asks «are you a robot» would
        this.#name(owner.tab, s),
        s("Page.enable"), s("Runtime.addBinding", { name: this.bind }),
        s("Page.addScriptToEvaluateOnNewDocument", { source: (can ? can + ";" : "") + this.within, runImmediately: true }),
        s("Runtime.runIfWaitingForDebugger"),
      ]);
      this.#owner(owner.tab, targetInfo.targetId, sessionId, parent).catch(() => {});
      return;
    }
    if (waitingForDebugger) await s("Runtime.runIfWaitingForDebugger").catch(() => {});
    await this.engine.send("Target.detachFromTarget", { sessionId }, parent).catch(() => {});
  }

  // A new page in a frame of another site has no way out until it is given one: that comes by itself only where Runtime
  // is on. The page may not be there yet when it is told of, so it is asked, and given it again until it has it.
  async #open(sid, root) {
    for (const ms of [0, 0, 50, 150, 400, 1000]) {
      await wait(ms);
      if (!this.sessions.has(sid)) return;
      await Promise.all(["Runtime.removeBinding", "Runtime.addBinding"].map((m) => this.engine.send(m, { name: this.bind }, sid)));
      const { result } = await this.engine.send("Runtime.evaluate", { expression: `globalThis[${JSON.stringify(this.handle)}]?.media?.open`, returnByValue: true }, sid);
      if (root && result.value) return;
    }
  }

  // Which element of the page a frame of another site sits in: its film is shown there.
  async #owner(t, frameId, sid, parent) {
    if (parent !== t.session) return;                 // a frame inside a frame of another site: its place is not known here
    for (let i = 0; i < 40 && t.live && this.sessions.has(sid); i++) {
      try {
        const { backendNodeId } = await this.engine.send("DOM.getFrameOwner", { frameId }, parent);
        const { object } = await this.engine.send("DOM.resolveNode", { backendNodeId }, parent);
        const { result } = await this.engine.send("Runtime.callFunctionOn", { objectId: object.objectId, functionDeclaration: `function(){return globalThis[${JSON.stringify(this.handle)}].id(this)}`, returnByValue: true }, parent);
        if (result.value > 0) { this.sessions.get(sid).owner = result.value; return void this.engine.send("Runtime.evaluate", { expression: `globalThis[${JSON.stringify(this.handle)}]?.media?.again()` }, sid).catch(() => {}); }
      } catch { /* not on the page yet */ }
      await wait(500);
    }
  }

  // What a page says is read here, never passed on as it is: a page can reach the channel, and all it may do with
  // it is describe itself — [its document's number, its events] or [its number, 0, its islands, its title].
  #said(t, payload, sid) {
    let doc, events, islands, title;
    try { const said = JSON.parse(payload); if (said[0] === "m" || said[0] === "p") return void this.#plays(t, said, sid); [doc, events, islands, title] = said; } catch { return; }
    if (t.lost) return;                               // Chromium's own page about a site that did not open
    if (sid) return;                                  // a frame of another site says nothing but what it plays
    if (!Number.isInteger(doc)) return;
    if (Array.isArray(events)) {
      const at = t.went && events.some((e) => e && e.type === 2) ? { at: [t.came, Date.now() - t.went] } : {};
      if (at.at) t.went = 0;                          // the first telling only: a page told again was not asked for again
      const m = JSON.stringify({ t: "e", d: doc, e: events, ...at });
      for (const v of t.viewers) {
        if (v.pixels || v.behind) continue;
        if (v.waiting() > 6e6) this.#late(t, v); else v.send(m);
      }
    } else if (Array.isArray(islands)) {
      if (typeof title === "string" && title && title !== t.title) { t.title = title.slice(0, 200); this.#changed(t); }
      t.islands = islands.filter((r) => Array.isArray(r) && r.length === 9 && r.every(Number.isFinite)).slice(0, 6);
      this.#draw(t);
    }
  }

  // ["m", film, what, …] a piece of a film, or ["p", states] what the players are doing. A viewer fetches the pieces itself.
  // Any page can say any of it, so each is rebuilt in the one shape it has, and what is kept has an end.
  #plays(t, [k, id, what, ...rest], sid) {
    if (k === "p") {
      if (!Array.isArray(id)) return;
      t.players ||= new Map();
      const n = (v) => (Number.isFinite(v) ? v : 0), list = [];
      for (const s of id.slice(0, 40)) {
        if (!Array.isArray(s) || typeof s[0] !== "string" || s[0].length > 40) continue;
        t.players.delete(s[0]); t.players.set(s[0], sid || "");
        const [key, ct, el, video, film, paused, rate, volume, muted, controls, jumps, loop, box] = s;
        if (s.length === 2) list.push([key, 0]);
        else if (typeof film === "string" && film.length <= 4000) list.push([key, n(ct), sid ? -1 : n(el), video ? 1 : 0, film, paused ? 1 : 0, n(rate), n(volume), muted ? 1 : 0, controls ? 1 : 0, n(jumps), loop ? 1 : 0, Array.isArray(box) ? box.slice(0, 4).map(n) : []]);
      }
      while (t.players.size > 200) t.players.delete(t.players.keys().next().value);
      const m = JSON.stringify({ t: "p", l: list, ...(sid ? { in: this.sessions.get(sid)?.owner || 0 } : {}) });
      for (const v of t.viewers) if (v.waiting() < 1e6) v.send(m);          // a page seen as a picture is heard too
      return;
    }
    if (typeof id !== "string" || id.length > 40) return;
    let r = t.reels.get(id);
    if (!r) {
      if (what !== "url") return;                     // it was let go: what comes after the start is no film by itself
      t.reels.set(id, r = new Reel());
    }
    const body = what === "put" || what === "file" ? Buffer.from(String(rest[2]), "base64") : null;
    r.add(what, rest, body);
    // eight films a tab, and 160 MB for all of them: the one longest untouched, there or here, goes first
    const all = [...this.tabs.values()].flatMap((x) => [...x.reels].map(([key, reel]) => ({ x, key, reel }))).sort((a, b) => a.reel.used - b.reel.used);
    let bytes = all.reduce((sum, a) => sum + a.reel.bytes, 0);
    for (const a of all) {
      if (a.reel === r || (bytes <= 160e6 && (a.x !== t || t.reels.size <= 8))) continue;
      bytes -= a.reel.bytes; a.reel.close(); a.x.reels.delete(a.key);
    }
  }
  // The page went: what plays is another's. Its films stay a while, for a page that is gone back to is the same one.
  #films(t, all) {
    if (all) { for (const r of t.reels.values()) r.close(); t.reels.clear(); }
    t.players = null;
    this.#tell(t, { t: "p", l: [], new: 1 });
  }
  reel(t, url) { for (const r of t.reels.values()) if (r.url === url) return r; return null; }
  // `key`: the player it is for. A frame's film is asked for from the frame's page.
  async film(t, port, url, range, key) {
    if (!t.live || !/^https?:\/\//i.test(url)) return null;
    // in a frame of another site only what was made for being sent from anywhere goes with it, as in any browser
    const whose = t.players?.get(key), from = this.sessions.get(whose)?.url || t.url, host = whose === "" && /^https?:/.test(t.url) ? new URL(t.url).hostname : "";
    const cookies = async (u) => (await this.#on(t, "Network.getCookies", { urls: [u] })).cookies.filter((c) => goes(c, host)).map((c) => `${c.name}=${c.value}`).join("; ");
    return fetchFilm({ port, url, range, agent: t.view?.mobile ? this.#phone() : this.agent, referer: /^https?:/.test(from) ? new URL(from).origin + "/" : "", cookies });
  }
  // What this viewer's machine can play is what the page is told it may give.
  async #plain(t) {
    const v = [...t.viewers].pop();
    const can = v ? v.can : t.can;
    if (can === t.can || !can) return;
    t.can = can;
    const source = `Object.defineProperty(globalThis,${JSON.stringify(this.can)},{value:${can},configurable:true})`;
    for (const sid of [t.session, ...t.frames]) this.engine.send("Page.addScriptToEvaluateOnNewDocument", { source, runImmediately: true }, sid).catch(() => {});
  }

  // A viewer whose line is full gets the whole page again when it is free, never a page with holes in it.
  async #late(t, v) {
    v.behind = true;
    while (v.waiting() > 2e5 && t.viewers.has(v)) await wait(250);
    v.behind = false;
    if (t.viewers.has(v)) await this.again(t);
  }

  // While one page gives way to the next (the old one goes to Chromium's own cache) this is refused for a moment.
  async #past(t) {
    for (let i = 0; ; i++) {
      try { return await this.#on(t, "Page.getNavigationHistory"); } catch (e) { if (i === 20 || !t.live || !/active page/i.test(e.message)) throw e; }
      await wait(50 + 10 * i);
    }
  }

  async #history(t) {
    try {
      const h = await this.#past(t);
      t.back = h.currentIndex > 1 || (h.currentIndex === 1 && h.entries[0].url !== "about:blank");
      t.fwd = h.currentIndex < h.entries.length - 1;
    } catch { /* the page closed under the question */ }
    this.#changed(t);
  }

  // ── pictures, only where HTML ends ──
  // One loop for each watched tab with an island on its screen. It rests three times as long as a picture took,
  // and up to a second while nothing in it moves.
  async #draw(t) {
    if (t.drawing) return;
    t.drawing = true;
    const last = new Map(), drawnAt = new Map();
    let still = 0;
    try {
      while (t.live && t.islands.length && [...t.viewers].some((v) => !v.pixels)) {
        const began = Date.now();
        let moved = false;
        for (const r of t.islands) {
          const [id, x, y, w, h] = r;
          const seen = [...t.viewers].filter((v) => !v.pixels);
          if (seen.every((v) => v.own.has(id))) continue;                 // each of them plays it by itself
          if (seen.every((v) => v.under.has(id)) && Date.now() - (drawnAt.get(id) || 0) < 2000) continue;       // the film covers it: only its buttons are for this
          drawnAt.set(id, Date.now());
          const sc = await this.#alone(t, async () => {
            try { return await this.#on(t, "Page.captureScreenshot", { format: "webp", quality: 55, optimizeForSpeed: true, clip: { x, y, width: w, height: h, scale: 1 } }, 8000); }
            finally { t.stirred = Date.now(); }
          });
          const body = Buffer.from(sc.data, "base64");
          const mark = crypto.createHash("sha1").update(body).digest("hex") + r.join();
          if (last.get(id) === mark) continue;
          last.set(id, mark);
          moved = true;
          const head = Buffer.alloc(1 + 9 * 4);
          head[0] = 1;
          r.forEach((n, i) => head.writeInt32LE(n, 1 + i * 4));
          const m = Buffer.concat([head, body]);
          for (const v of t.viewers) if (!v.pixels && v.waiting() < 1e6) v.send(m);
        }
        still = moved ? 0 : still + 1;
        await wait(Math.min(1000, Math.max(120, 3 * (Date.now() - began)) * (still > 3 ? 4 : 1)));
      }
    } catch { /* the page moved on; the next report of islands starts the loop again */ }
    t.drawing = false;
  }

  #frame(t, p) {
    const m = Buffer.concat([Buffer.from([2]), Buffer.from(p.data, "base64")]);
    let slow = 0;
    for (const v of t.viewers) if (v.pixels) { if (v.waiting() < 1e6) v.send(m); slow = Math.max(slow, v.waiting()); }
    setTimeout(() => { if (t.live) this.#on(t, "Page.screencastFrameAck", { sessionId: p.sessionId }).catch(() => {}); }, slow > 2e5 ? 400 : 0);
  }

  async #cast(t) {
    const want = t.live && [...t.viewers].some((v) => v.pixels);
    if (want === t.casting) return;
    t.casting = want;
    if (!want) { if (t.live) await this.#on(t, "Page.stopScreencast"); return; }
    // for a tenth of a second, just as a page arrives, Chromium says there is no page to show: it is asked again
    for (const end = Date.now() + 20000; t.casting && t.live; await wait(100)) {
      try { return void await this.#on(t, "Page.startScreencast", { format: "jpeg", quality: 60, everyNthFrame: 1 }); }
      catch (e) { if (/already active/.test(e.message)) return; if (Date.now() > end) { t.casting = false; throw e; } }
    }
  }

  // ── viewers ──
  async again(t) {
    if (t.lost) return this.#tell(t, t.lost);
    await this.call(t, "again()").catch(() => {});
    for (const sid of t.frames) this.engine.send("Runtime.evaluate", { expression: `globalThis[${JSON.stringify(this.handle)}]?.media?.again()` }, sid).catch(() => {});
  }

  async look(v, id) {
    const t = this.tabs.get(id) || [...this.tabs.values()].pop() || this.open();
    if (v.tab && v.tab !== t) this.leave(v);
    v.tab = t;
    t.viewers.delete(v);
    t.viewers.add(v);
    v.behind = false;
    v.send(JSON.stringify({ t: "tabs", tabs: this.list() }));
    v.send(JSON.stringify(this.state(t)));
    if (t.dialog) v.send(JSON.stringify(t.dialog));
    await this.#show(t);
  }

  async #show(t) {
    const had = t.live;
    if (!had) this.#tell(t, { t: "wake" });
    await this.page(t);
    if (had) {
      if (await this.#fit(t)) await this.#on(t, "Page.reload"); // a phone took over from a desk, or the other way
      else await this.again(t);
    }
    await this.#cast(t);
    if (t.islands.length) this.#draw(t);
    this.#tell(t, this.state(t));
  }

  leave(v) {
    const t = v.tab;
    v.tab = null;
    if (!t) return;
    t.viewers.delete(v);
    t.used = this.quiet = Date.now();
    this.#cast(t).catch(() => {});
    if (!t.viewers.size) setTimeout(() => {
      if (t.viewers.size || t.busy || !t.live || t.frozen) return;
      t.frozen = true;
      this.#on(t, "Page.setWebLifecycleState", { state: "frozen" }).catch(() => {});
    }, 5000);
  }

  // `doc`: the document the viewer had in front of it. When the page has moved on, nothing is done and null comes back.
  async call(t, expression, doc, ms) {
    const api = `globalThis[${JSON.stringify(this.handle)}]`;
    const r = await this.#on(t, "Runtime.evaluate", { expression: doc === undefined ? `${api}.${expression}` : `${api}&&${api}.doc===${+doc || 0}?${api}.${expression}:null`, returnByValue: true, userGesture: true }, ms);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description?.split("\n")[0] || r.exceptionDetails.text);
    return r.result.value;
  }

  // A picture of one place moves Chromium's whole view there for the moment it is taken, and a press made meanwhile lands
  // somewhere else: a press and a picture take turns.
  #alone(t, fn) { const p = t.turn.then(fn); t.turn = p.catch(() => {}); return p; }

  // Chromium finds what is under a press by the last picture it showed. Just after a scroll or a picture that is the
  // page as it stood before: two frames are waited for, and only then (measured: 9 presses in 24 were lost without it).
  async #settled(t) {
    if (Date.now() - t.stirred > 400) return;
    t.stirred = 0;
    await this.#on(t, "Runtime.evaluate", { expression: "new Promise((r)=>{setTimeout(r,400);requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(r,16)))})", awaitPromise: true }, 3000).catch(() => {});
  }

  // One line for each tab: a person's presses and letters land in the order they were made.
  hand(v, m) {
    const t = v.tab;
    if (!t) return;
    const act = () => this.#hand(v, t, m);
    const work = () => (PLACE.has(m.k) ? this.#alone(t, async () => { await this.#settled(t); return act(); }) : act()).catch((e) => { if (t.live) this.log(`[browser] ${m.k}: ${e.message}`); });
    if (!PAGE.has(m.k)) return work();          // the bar never waits for a slow site, nor an answer for the page it frees
    t.line = t.line.then(work);
    // the viewer shows that its press is still on the way for as long as it is
    if (m.k === "press") t.line = t.line.then(() => { if (t.viewers.has(v)) v.send(JSON.stringify({ t: "did" })); });
    return t.line;
  }

  async #hand(v, t, m) {
    const J = JSON.stringify;
    const mouse = (type, x, y, more = {}) => this.#on(t, "Input.dispatchMouseEvent", { type, x, y, modifiers: m.mods | 0, ...more });
    switch (m.k) {
      case "size": {
        v.screen = screen(m);
        t.viewers.delete(v); t.viewers.add(v);
        if (t.live && await this.#fit(t)) await this.#on(t, "Page.reload");
        return;
      }
      case "look": return this.look(v, String(m.id));
      case "new": { const u = m.url ? address(m.url, this.search) : "about:blank"; if (u) await this.look(v, this.open(u).id); return; }
      case "close": await this.close(String(m.id)); return;
      case "go": {
        const url = address(m.url, this.search);
        if (!url) { v.send(J({ t: "bad", why: "address" })); return; }
        if (t.starting) { t.next = url; t.loading = true; this.#tell(t, this.state(t)); return; }
        if (t.live) return this.#go(t, url);
        t.url = url;
        return void await this.page(t);
      }
      case "reload": await this.page(t); return void await this.#on(t, "Page.reload", { ignoreCache: Boolean(m.hard) });
      case "stop": return void await this.#on(t, "Page.stopLoading");
      case "back": case "fwd": {
        const h = await this.#past(t);
        const e = h.entries[h.currentIndex + (m.k === "back" ? -1 : 1)];
        if (e) await this.#on(t, "Page.navigateToHistoryEntry", { entryId: e.id });
        return;
      }
      case "again": return void await this.again(t);
      case "own": [v.own, v.under] = [m.ids, m.under].map((l) => new Set((Array.isArray(l) ? l : []).filter(Number.isInteger).slice(0, 40))); if (t.islands.length) this.#draw(t); return;
      // the viewer's own player: its buttons are the page's too
      case "media": {
        const sid = t.players?.get(String(m.key)); if (sid === undefined || !/^(play|pause|seek)$/.test(m.do)) return;
        return void await this.engine.send("Runtime.evaluate", { expression: `globalThis[${J(this.handle)}]?.media?.act(${J(String(m.key))},${J(m.do)},${Number(m.v) || 0})`, userGesture: true }, sid || t.session);
      }
      case "pixels": v.pixels = Boolean(m.on); await this.#cast(t); if (!v.pixels) await this.again(t); return;
      case "answer": return void await this.#on(t, "Page.handleJavaScriptDialog", { accept: Boolean(m.ok), promptText: String(m.text ?? "") });
      // the page itself
      case "press": {
        let at = await this.call(t, `point(${J(m.at)},true)`, m.d);
        if (!at || at.done) return;
        if (at.moved) { t.stirred = Date.now(); await this.#settled(t); }
        const button = m.button === 1 ? "middle" : m.button === 2 ? "right" : "left";
        const clickCount = Math.min(3, Math.max(1, m.n | 0));
        await mouse("mouseMoved", at.x, at.y);
        // the page heard the pointer come, and may have put something else under it: it is looked at once more
        at = await this.call(t, `point(${J(m.at)},true)`, m.d);
        if (!at || at.done) return;
        await mouse("mousePressed", at.x, at.y, { button, clickCount, buttons: 1 });
        return void await mouse("mouseReleased", at.x, at.y, { button, clickCount });
      }
      case "hover": { const at = await this.call(t, `point(${J(m.at)},false)`, m.d); if (at) await mouse("mouseMoved", at.x, at.y); return; }
      case "wheel": { const at = await this.call(t, `point(${J(m.at)},false)`, m.d); if (at) await mouse("mouseWheel", at.x, at.y, { deltaX: +m.dx || 0, deltaY: +m.dy || 0 }); return; }
      case "drag": {                                          // inside an island: the press, its way and its release
        const at = await this.call(t, `point(${J(m.at)},false)`, m.d);
        if (!at) return;
        const type = { down: "mousePressed", move: "mouseMoved", up: "mouseReleased" }[m.as];
        if (at.moved) { t.stirred = Date.now(); await this.#settled(t); }
        if (m.as === "down") await mouse("mouseMoved", at.x, at.y);
        if (type) await mouse(type, at.x, at.y, { button: "left", buttons: m.as === "up" ? 0 : 1, clickCount: 1 });
        if (m.as === "up") v.send(J({ t: "keys", on: await this.#writing(t) }));
        return;
      }
      case "scroll": await this.call(t, `scroll(${+m.id},${+m.x || 0},${+m.y || 0})`, m.d); t.stirred = Date.now(); return;
      case "type": {
        const now = await this.call(t, `edit(${+m.id},${+m.from},${+m.to},${J(String(m.was))})`, m.d);
        if (now) {
          const text = String(now.all ? m.now : m.text);
          if (text) await this.#on(t, "Input.insertText", { text });
          else if (now.all ? !now.empty : m.to > m.from) for (const e of keyEvents({ key: "Backspace", code: "Backspace" })) await this.#on(t, "Input.dispatchKeyEvent", e);
        }
        v.send(J({ t: "typed", id: m.id, n: m.n, value: m.secret ? null : await this.call(t, `value(${+m.id})`, m.d) }));
        return;
      }
      case "write": if (m.range && !(await this.call(t, `caret(${m.range.map((n) => +n).join()})`, m.d))) return; return void await this.#on(t, "Input.insertText", { text: String(m.text) });
      case "key": if (m.range ? !(await this.call(t, `caret(${m.range.map((n) => +n).join()})`, m.d)) : m.d !== undefined && !(await this.call(t, "doc", m.d))) return; for (const e of keyEvents(m)) await this.#on(t, "Input.dispatchKeyEvent", e); return;
      case "set": await this.call(t, `set(${+m.id},${J(String(m.value))})`, m.d); return;
      case "choose": await this.call(t, `choose(${+m.id},${J((m.picked || []).map(Number))})`, m.d); return;
      // the page as a picture
      case "raw": {
        const x = +m.x, y = +m.y;
        if (m.as === "wheel") return void await mouse("mouseWheel", x, y, { deltaX: +m.dx || 0, deltaY: +m.dy || 0 });
        const type = { down: "mousePressed", move: "mouseMoved", up: "mouseReleased" }[m.as];
        if (type) await mouse(type, x, y, type === "mouseMoved" && !m.held ? {} : { button: "left", buttons: m.as === "up" ? 0 : 1, clickCount: 1 });
      }
    }
  }

  // Did a press inside an island leave a caret in a frame of another site? Asked of the frame, told as yes or no.
  async #writing(t) {
    const ask = "(()=>{const e=document.activeElement;return document.hasFocus()&&!!e&&(e.isContentEditable||e.tagName==='TEXTAREA'||(e.tagName==='INPUT'&&!/^(checkbox|radio|button|submit|image|file|range|color)$/.test(e.type)))})()";
    const all = await Promise.all([...t.frames].map((f) => this.engine.send("Runtime.evaluate", { expression: ask, returnByValue: true }, f, 3000).then((r) => r.result.value === true, () => false)));
    return all.includes(true);
  }

  async give(t, paths) {
    const node = t.chooser;
    t.chooser = null;
    if (node && t.live) await this.#on(t, "DOM.setFileInputFiles", { files: paths, backendNodeId: node });
  }

  async #load(t, u) {
    const { resource } = await this.#on(t, "Network.loadNetworkResource", { frameId: t.target, url: u, options: { disableCache: false, includeCredentials: true } });
    if (!resource.success || !resource.stream || resource.httpStatusCode >= 400) return null;
    const parts = [];
    let size = 0;
    try {
      for (;;) {
        const r = await this.#on(t, "IO.read", { handle: resource.stream, size: 1 << 20 });
        const b = Buffer.from(r.data, r.base64Encoded ? "base64" : "utf8");
        parts.push(b); size += b.length;
        if (r.eof) break;
        if (size > 40e6) return null;
      }
    } finally { this.#on(t, "IO.close", { handle: resource.stream }).catch(() => {}); }
    const head = Object.fromEntries(Object.entries(resource.headers || {}).map(([k, x]) => [k.toLowerCase(), x]));
    const type = passive(head["content-type"], u);
    return type && { type, body: Buffer.concat(parts) };
  }

  // A site with a strict policy of its own (github.com, a bank) refuses the request above. What its page shows it has
  // already brought, so it is taken from the page; one it has not brought yet is asked for again by the viewer.
  async #held(t, u) {
    const ids = [], walk = (f) => { ids.push(f.frame.id); (f.childFrames || []).forEach(walk); };
    walk((await this.#on(t, "Page.getFrameTree")).frameTree);
    for (const frameId of ids) {
      const r = await this.#on(t, "Page.getResourceContent", { frameId, url: u }).catch(() => null);
      if (!r || !r.content) continue;
      const body = Buffer.from(r.content, r.base64Encoded ? "base64" : "utf8"), type = sniff(body) || passive("", u);
      return type && { type, body };
    }
    return null;
  }

  // ── what the page names: pictures, fonts, styles — fetched by the browser, as the browser ──
  async asset(t, u, wrap) {
    if (!t.live || !/^https?:\/\//i.test(u)) return null;
    let a = this.cache.get(u);
    if (a) { this.cache.delete(u); this.cache.set(u, a); }
    else {
      // asked for again while it is still on its way: it is the same one
      let coming = this.coming.get(u);
      if (!coming) {
        coming = this.#load(t, u).catch((e) => { if (/CSP/.test(e.message)) return this.#held(t, u); throw e; }).finally(() => this.coming.delete(u));
        this.coming.set(u, coming);
      }
      a = await coming;
      if (!a) return null;
      if (!this.cache.has(u) && a.body.length < 4e6) {
        this.cache.set(u, a); this.cached += a.body.length;
        for (const [k, old] of this.cache) { if (this.cached <= 48e6) break; this.cache.delete(k); this.cached -= old.body.length; }
      }
    }
    return /^text\/css/i.test(a.type) ? { type: "text/css; charset=utf-8", body: Buffer.from(throughHere(a.body.toString("utf8"), u, wrap)) } : a;
  }

  // ── for the DGO's agents and its CLI ──
  async work(t, ms, fn) {
    t.busy++;
    try {
      const was = t.live;
      await this.page(t);
      if (!was) await wait(150);
      for (const end = Date.now() + ms; t.loading && Date.now() < end;) await wait(100);
      return await fn();
    } finally { t.busy--; t.used = Date.now(); }
  }
  text(t, ms = 20000) { return this.work(t, ms, () => this.call(t, "text()")); }
  shot(t, full, ms = 20000) {
    return this.work(t, ms, async () => {
      let clip;
      if (full) { const { cssContentSize: c } = await this.#on(t, "Page.getLayoutMetrics"); clip = { x: 0, y: 0, width: c.width, height: Math.min(c.height, 12000), scale: 1 }; }
      return Buffer.from((await this.#on(t, "Page.captureScreenshot", { format: "png", ...(clip ? { clip, captureBeyondViewport: true } : {}) }, 45000)).data, "base64");
    });
  }
}
