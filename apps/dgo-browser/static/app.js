// app.js — the viewer: the page rebuilt here from what the DGO's browser streams, and the person's hands sent back.
//
// The page in the frame is HTML and nothing in it can run: its frame allows no scripts (sandbox="allow-same-origin"), and
// on WebKit, where such a frame is deaf, the policy keeps every script but this file's out (`hears`).
// Scrolling, selecting, copying, zooming and finding are this machine's own; a press, a letter or a choice
// goes to the element with the same number in the real page.
(() => {
  const $ = (id) => document.getElementById(id);
  // the language of the DGO (platform-language.md): pinned in the address, said by the console that frames us, or kept from before
  let kept = ""; try { kept = localStorage.getItem("bina.lang"); } catch { /* storage is closed to a framed page */ }
  const root = document.documentElement;
  const lang = [new URLSearchParams(location.search).get("lang"), document.querySelector('meta[name="bina-lang"]')?.content, kept].find((x) => x === "he" || x === "en") || "he";
  const L = (he, en) => (lang === "en" ? en : he);
  root.lang = lang; root.dir = L("rtl", "ltr");
  const W = {
    back: L("אחורה", "Back"), fwd: L("קדימה", "Forward"), reload: L("טעינה מחדש", "Reload"), stop: L("עצירה", "Stop"), picture: L("תצוגה כתמונה", "Show as a picture"),
    tabs: L("לשוניות", "Tabs"), url: L("כתובת או חיפוש", "Address or search"), fresh: L("לשונית חדשה", "New tab"), empty: L("לשונית ריקה", "Empty tab"),
    close: L("סגירה", "Close"), wake: L("הדפדפן מתעורר…", "The browser is waking up…"), lost: L("החיבור נותק, מתחבר שוב…", "Disconnected, connecting again…"),
    hello: L("לאן גולשים?", "Where to?"), helloSub: L("כתבו כתובת או מילות חיפוש למעלה.", "Type an address or a search above."),
    net: L("הדף לא נפתח", "The page did not open"), crash: L("הדף קרס", "The page crashed"), engine: L("הדפדפן לא עלה", "The browser did not start"),
    address: L("הכתובת הזאת לא נפתחת כאן", "This address does not open here"), download: L("ההורדה נכשלה", "The download failed"), again: L("לנסות שוב", "Try again"),
    ok: L("אישור", "OK"), cancel: L("ביטול", "Cancel"), pick: L("הדף מבקש קובץ", "The page asks for a file"), choose: L("בחירת קובץ", "Choose a file"),
    quiet: L("יש כאן קול. נגיעה אחת מפעילה אותו.", "There is sound here. One touch turns it on."), sound: L("להפעיל קול", "Turn on sound"),
    save: L("שמירה", "Save"), sending: L("שולח…", "Sending…"), failed: L("הקובץ לא נשלח", "The file was not sent"),
  };
  document.title = L("דפדפן הלשכה", "DGO browser");
  for (const b of document.querySelectorAll("[data-say]")) { b.title = W[b.dataset.say]; b.setAttribute("aria-label", W[b.dataset.say]); }
  $("url").placeholder = W.url;

  const base = new URL(".", document.baseURI);
  // Whatever a page's stream names, nothing of the DGO is asked for but this app's /r and /m. The server cannot say it (it does
  // not know the address it is seen at), so it is said here, before the frame that takes this policy with it is made.
  { const m = document.createElement("meta"), at = (p) => new URL(p, base).href.replace(/[;,]/g, encodeURIComponent); m.httpEquiv = "Content-Security-Policy";
    m.content = `img-src ${at("r")} data: blob:; font-src ${at("r")} data:; style-src ${at("r")} 'unsafe-inline'; media-src ${at("m")} blob:`; document.head.append(m); }
  const touch = matchMedia("(pointer: coarse)").matches;
  const stage = $("stage");
  const size = () => ({ w: stage.clientWidth, h: stage.clientHeight, dpr: devicePixelRatio, touch });
  const stats = (window.dgo = { bytes: 0, events: 0, first: 0, since: performance.now() });

  // ── the line: a socket, or — where one cannot pass — a stream down and posts up ──
  // A linked DGO's app (/a/<app>.<dgo>/) is carried by the console, which passes no socket: straight to the stream.
  let line = null, tab = null, tabs = [], tries = 0, sockets = /^\/a\/[^/]+\.[^/]+\//.test(base.pathname) || new URLSearchParams(location.search).has("stream") ? 2 : 0, pixels = false;
  const post = (() => { let q = [], busy = false; const go = async () => {
    if (busy || !q.length || !line || !line.id) return;
    busy = true; const b = q; q = [];
    try { await fetch(new URL(`in?s=${line.id}`, base), { method: "POST", body: JSON.stringify(b) }); } catch { /* the stream says when the line is gone */ }
    busy = false; go();
  }; return (m) => { q.push(m); go(); }; })();
  // Where to go, said before the line is open (the first second, or a line that broke), waits for it; a hand on the page does not.
  const early = [];
  const say = (m) => {
    if (!line || !(line.ws ? line.ws.readyState === 1 : line.id)) { if (/^(go|new|look)$/.test(m.k)) early.splice(0, early.length, m); return; }
    if (line.ws) line.ws.send(JSON.stringify(m)); else post(m);
  };

  // The screen's address is the tab on it (?tab=…), so a link to it can be kept and sent; ?url=… opens an address.
  const here = new URL(location.href), asked = {};
  if (here.searchParams.get("url")) asked.open = here.searchParams.get("url"); else if (here.searchParams.get("tab")) asked.tab = here.searchParams.get("tab");
  const address = (id) => { here.searchParams.delete("url"); here.searchParams.set("tab", id); history.replaceState(history.state, "", here); };

  let soon = 0;
  function connect() {
    clearTimeout(soon);
    if (line) return;
    onWay = 0;
    const s = size();
    const q = new URLSearchParams({ ...(tab ? { tab: tab.id } : asked), w: s.w, h: s.h, dpr: s.dpr, touch: touch ? "1" : "0", can: media.can });
    let opened = false;
    const over = () => { if (!line || line !== me) return; line = null; if (!opened) sockets++; card(W.lost); soon = setTimeout(connect, Math.min(8000, 400 * 2 ** tries++)); };
    const up = () => { opened = true; tries = 0; if (pixels) say({ k: "pixels", on: true }); media.back(); for (const m of early.splice(0)) say(m); };
    let me;
    if (sockets < 2) {
      const ws = new WebSocket(new URL(`ws?${q}`, base).href.replace(/^http/, "ws"));
      ws.binaryType = "arraybuffer";
      me = line = { ws };
      ws.onopen = up;
      ws.onmessage = (e) => (typeof e.data === "string" ? heard(e.data) : drawn(new Uint8Array(e.data)));
      ws.onclose = over;
    } else {
      const es = new EventSource(new URL(`ev?${q}`, base));
      me = line = { es, id: null };
      // What is packed is opened a moment later than it came, so everything after it waits its turn.
      const raw = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
      let turn = null;
      const next = (fn) => { if (!turn) return fn(); const mine = (turn = turn.then(fn).catch((x) => console.warn("[dgo-browser]", x)).then(() => { if (turn === mine) turn = null; })); };
      es.onmessage = (e) => { const m = e.data; if (m.startsWith('{"t":"line"')) { me.id = JSON.parse(m).id; up(); } else next(() => heard(m)); };
      es.addEventListener("b", (e) => next(() => drawn(raw(e.data))));
      es.addEventListener("z", (e) => {
        turn ||= Promise.resolve();
        next(async () => heard(await new Response(new Blob([raw(e.data)]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).text(), e.data.length));
      });
      es.onerror = () => { if (es.readyState === 2) over(); };      // else it is coming back by itself, from where it stopped
    }
  }
  // A screen nobody looks at holds nothing: the page behind it may freeze, and it is here again when the screen is.
  const leave = () => { const l = line; line = null; if (l) (l.ws || l.es).close(); };
  const back = () => { if (!line) { tries = 0; connect(); } };
  let hidden = 0;
  const unseen = () => { hidden = setTimeout(() => (media.playing() ? unseen() : leave()), 60000); };      // what is listened to goes on
  document.addEventListener("visibilitychange", () => { clearTimeout(hidden); if (document.hidden) unseen(); else back(); });
  addEventListener("pagehide", leave);
  addEventListener("pageshow", (e) => { if (e.persisted) back(); });

  function heard(s, sent = s.length) {
    stats.bytes += sent;
    const m = JSON.parse(s);
    switch (m.t) {
      // where the time of a page went: the site's answer and the page's telling, both since it was asked for; then here
      case "e": if (m.at) stats.at = { site: m.at[0], told: m.at[1], got: Math.round(performance.now()), built: 0 }; return play(m.e, m.d);
      case "p": return media.heard(m);
      case "keys": if (m.on) keys.focus({ preventScroll: true }); return;
      case "tab": {
        const other = !tab || tab.id !== m.id;
        tab = m;
        if (document.activeElement !== $("url")) $("url").value = m.url === "about:blank" ? "" : m.url;
        $("back").disabled = !m.back; $("fwd").disabled = !m.fwd;
        $("work").hidden = !m.loading;
        $("reload").dataset.stop = m.loading ? "1" : "";
        if (other) { mine.clear(); draft.clear(); address(m.id); media.heard({ l: [], new: 1 }); }
        if (m.url === "about:blank" && !m.loading) card(W.hello, W.helloSub); else if (other) card();
        return rows();
      }
      case "tabs": tabs = m.tabs; return rows();
      case "wake": return card(W.wake);
      case "typed": return typed(m);
      case "did": if (onWay && !--onWay) { clearTimeout(slow); $("work").hidden = !(tab && tab.loading); } return;
      case "ask": return ask(m);
      case "asked": return shut("ask");
      case "pick": return pick(m);
      case "file": return shelf("file" + m.id, m.name, [[W.save, null, new URL(`dl/${m.id}`, base).href, m.name]], 60000);
      case "bad":
        $("work").hidden = true;
        if (m.why === "address" || m.why === "download") return shelf("bad", W[m.why] + (m.say ? `: ${m.say}` : ""), [], 5000);
        return card(W[m.why] || W.net, m.say || "", [W.again, () => { card(W.wake); m.url ? say({ k: "go", url: m.url }) : say({ k: "look", id: tab.id }); }]);
    }
  }

  // ── the page ──
  const Replayer = window.rrwebReplay.Replayer;
  // WebKit calls no listener, not even this page's own, in a frame where scripts are off. There the frame is allowed
  // them, and three things keep a site's own out: `clean` below, rrweb (a script is built as noscript), and the policy
  // the frame inherits (server.mjs: a number a site cannot know). The last is tried here at every opening, by a script and
  // a handler of nobody's: a frame that hears nothing, or runs one of them, is not used, and the page is a picture.
  function hears(scripts) {
    const f = document.createElement("iframe"); f.setAttribute("sandbox", scripts ? "allow-same-origin allow-scripts" : "allow-same-origin");
    f.style.display = "none"; document.body.append(f);
    let heard = false, ran = false; const d = f.contentDocument;
    if (d && d.body) {
      d.addEventListener("click", () => { heard = true; });
      if (scripts) {
        const s = d.createElement("script"); s.textContent = "document.documentElement.id='ran'"; d.body.append(s);
        d.body.setAttribute("onclick", "document.documentElement.id='ran'");
      }
      d.body.dispatchEvent(new Event("click", { bubbles: true }));
      ran = d.documentElement.id === "ran";
    }
    f.remove(); return heard && !ran;
  }
  const scripted = !hears(false), deaf = scripted && !hears(true);
  let player = null, frame = null, doc = 0;
  // A hand on the page carries the number of the document it was laid on: the server drops it when the page has moved on.
  // What was scrolled a moment ago goes first: a press is meant for the page as it stands here.
  const touchPage = (m) => { if (m.k !== "scroll" && scrollDue) { clearTimeout(scrollDue); sendScrolls(); } say({ ...m, d: doc }); };
  const mine = new Map();        // what this person scrolled a moment ago: number → when
  let onWay = 0, slow = 0;       // presses the page has not taken yet: the line under the bar moves until it has
  const tried = new WeakMap();   // a picture that failed → how many times it was asked again
  const placed = new Map();      // where the stream put a scroll, so its echo here is not taken for a hand
  const draft = new Map();       // a field being typed in: number → { n, sent, value, late }
  const through = (u) => (/^https?:/i.test(u) && tab ? new URL(`r?t=${tab.id}&u=${encodeURIComponent(u)}`, base).href : u);
  const css = (s) => (typeof s === "string" && /url\(|@import/i.test(s)
    ? s.replace(/@import\s+(["'])(https?:.*?)\1/gi, (w, q, u) => `@import url("${through(u)}")`)
       .replace(/url\(\s*(["']?)(https?:.*?)\1\s*\)/gi, (w, q, u) => `url("${through(u)}")`) : s);
  const set = (s) => s.replace(/(^|,\s+|,(?=https?:))(https?:\S+)/gi, (w, a, u) => a + through(u.replace(/,$/, "")) + (u.endsWith(",") ? "," : ""));
  // A page can write the stream itself (its recorder lives beside the page's own code), so a name is read in any case, and
  // a list where a word should be is dropped: the replayer would make the word of it after this has let it pass.
  function clean(tag, a, id) {
    for (const k of Object.keys(a)) {
      const v = a[k], name = k.toLowerCase();
      if (name.startsWith(LATER)) { delete a[k]; continue; }       // `hold` alone writes it, after the address was read here
      // what is played, and when, is media.js's to say
      if (/^(video|audio|source)$/.test(tag) && /^(src|srcset|srcobject|autoplay|rr_media.*)$/.test(name)) { if (tag !== "source" || name === "src") { delete a[k]; continue; } }
      if (k === "style" && v && typeof v === "object") { for (const p of Object.keys(v)) { if (typeof v[p] === "string") v[p] = css(v[p]); else if (Array.isArray(v[p])) v[p][0] = css(v[p][0]); } continue; }
      // no script runs here, and nothing is asked to try
      if ((v && typeof v === "object") || /^on|^(http-equiv|ping|autofocus|srcdoc)$/.test(name)) { delete a[k]; continue; }
      if (typeof v !== "string") continue;
      const goes = /^(src|href|xlink:href|data|action|formaction|to|from|values)$/.test(name);
      if ((goes && /^javascript:/i.test(v.replace(/[\0- ]/g, ""))) || (tag === "iframe" && name === "src") || (tag === "base" && name === "href")) delete a[k];
      else if (k === "_cssText" || name === "style") a[k] = css(v);
      else if (name === "srcset" || name === "imagesrcset") a[k] = set(v);
      else if (/^(src|poster|background|rr_src|data)$/.test(name)) a[k] = tag === "iframe" ? "" : through(v);
      else if ((name === "href" || name === "xlink:href") && tag !== "a" && tag !== "area") a[k] = through(v);
    }
    if (tag === "link" && !/stylesheet/i.test(a.rel || "") && !a._cssText) delete a.href;
    // (an address held for a picture that is not built yet is known by its number alone)
    if (tag === "img" || tag === "source" || far.has(id)) hold(a, id);
  }
  // Every picture goes the whole way through the DGO, and a site names hundreds: those on the screen go first and alone,
  // the next screen and a half after them, and the rest when they are scrolled to. The address waits in an attribute.
  const LATER = "data-dgo-later-", far = new Set();
  let farDue = 0, farAt = 0;
  function hold(a, id) {
    for (const k of Object.keys(a)) {
      const name = k.toLowerCase(), v = a[k];
      if (name !== "src" && name !== "srcset") continue;
      if (typeof v === "string" && v.includes(new URL("r?", base).href)) { delete a[k]; a[LATER + name] = v; far.add(id); }
      else a[LATER + name] = null;                                // it has another address now, or none
    }
  }
  const near = (ms = 60) => {
    const at = performance.now() + ms;
    if (!far.size || (farDue && farAt <= at)) return;
    clearTimeout(farDue); farAt = at; farDue = setTimeout(ahead, ms);
  };
  function ahead() {
    farDue = 0;
    if (!player || !frame.contentWindow || document.hidden || frame.style.visibility === "hidden") return near(500);
    const W = frame.clientWidth || 1, H = frame.clientHeight || 1, m = player.getMirror(), seen = [], next = [];
    for (const id of far) {
      const n = m.getNode(id), el = n && (n.nodeName === "SOURCE" ? n.parentNode && n.parentNode.querySelector("img") : n);
      if (!n || !n.isConnected || !el || !/^(IMG|SOURCE)$/.test(n.nodeName)) { far.delete(id); continue; }
      const r = el.getClientRects()[0], dot = (k) => el.hasAttribute(k) && el.getAttribute(k) < 2;
      if (!r || (r.width < 2 && r.height < 2 && dot("width") && dot("height"))) continue;      // not shown: a closed menu, a counter's dot
      let x = r.left, y = r.top;
      for (let w = el.ownerDocument.defaultView; w && w !== frame.contentWindow && w.frameElement; w = w.parent) { const b = w.frameElement.getBoundingClientRect(); x += b.left; y += b.top; }
      const down = Math.max(0, y - H, -(y + r.height)) / H, side = Math.max(0, x - W, -(x + r.width)) / W;
      if (!down && !side) seen.push(n); else if (down <= 1.5 && side <= 1) next.push(n);
    }
    for (const n of seen.length ? seen : next) {
      far.delete(m.getId(n));
      for (const k of ["srcset", "src"]) { const v = n.getAttribute(LATER + k); if (v) { n.removeAttribute(LATER + k); n.setAttribute(k, v); } }
    }
    near(seen.length ? 350 : 1000);
  }
  function walk(n, around) {
    if (n.type === 2) { n.tagName = String(n.tagName).toLowerCase(); clean(n.tagName, n.attributes, n.id); }
    else if (n.type === 3 && (n.isStyle || around === "style")) n.textContent = css(n.textContent);
    if (n.childNodes) for (const c of n.childNodes) walk(c, n.tagName);
  }
  const named = (id) => { const n = player && player.getMirror().getNode(id); return n && n.tagName ? n.tagName.toLowerCase() : ""; };
  // An event as the replayer may have it, or null when this person's own hand is newer than it.
  function mend(e) {
    const d = e.data;
    if (e.type === 2) walk(d.node);
    else if (e.type === 3) {
      if (d.source === 0) {
        for (const a of d.adds) walk(a.node, named(a.parentId));
        // what is in a field being typed in is this side's to say
        for (const a of d.attributes) { if (draft.has(a.id)) delete a.attributes.value; clean(named(a.id), a.attributes, a.id); }
        for (const t of d.texts) { const n = player && player.getMirror().getNode(t.id); if (n && n.parentNode && n.parentNode.nodeName === "STYLE") t.value = css(t.value); }
      } else if (d.source === 3) {
        if (performance.now() - (mine.get(d.id) || -1e9) < 900) return null;
        placed.set(d.id, [d.x, d.y]);
      } else if (d.source === 5) {
        const f = draft.get(d.id);
        if (f && (f.n !== f.sent || f.secret)) { f.late = d.text; return null; }
      } else if (d.source === 8) { if (d.adds) for (const r of d.adds) r.rule = css(r.rule); if (d.replace) d.replace = css(d.replace); if (d.replaceSync) d.replaceSync = css(d.replaceSync); }
      else if (d.source === 13) { if (d.set) d.set.value = css(d.set.value); }
      else if (d.source === 15) { for (const s of d.styles || []) for (const r of s.rules || []) r.rule = css(r.rule); }
      else if (d.source === 2) { if (d.type === 5) follow(d.id); return null; }
      else if (d.source === 7 || d.source === 1 || d.source === 6 || d.source === 14) return null;
      else if (d.source === 9) return null;          // a canvas is an island here; its drawing, replayed, may name any object of this window
    }
    return e;
  }

  function fresh() {
    if (player) { try { player.destroy(); } catch { /* it had nothing yet */ } }
    $("page").textContent = "";
    player = new Replayer([], { root: $("page"), liveMode: true, mouseTail: false, useVirtualDom: false, showWarning: false, showDebug: false, triggerFocus: false, pauseAnimation: false, loadTimeout: 0, UNSAFE_replayCanvas: scripted && !deaf,
      insertStyleRules: ["html{-webkit-tap-highlight-color:transparent}", "a,button,[role=button]{cursor:pointer}",
        // where scripts are off a browser shows its own player's buttons on every film; the page has its own
        "video:not([controls])::-webkit-media-controls,audio:not([controls])::-webkit-media-controls{display:none!important}",
        // an iPhone makes a click of a tap only on what it takes for pressable, and a listener on the document is not that
        ...(touch && scripted ? ["*{cursor:pointer!important}"] : [])] });
    // rrweb parses every style sheet and writes it anew, to act out a recorded mouse's hover. The mouse here is a real
    // one, so a sheet stays as it came: that work was half of the time a large page took to appear.
    player.cache = { stylesWithHoverClass: { get: (css) => css, set() {} } };
    player.enableInteract();
    // every event is dated long before "now", so it is applied as it comes and nothing waits on a clock
    player.startLive(1e9);
    frame = player.iframe;
    player.on("fullsnapshot-rebuilded", () => { ears(frame.contentDocument); dress(frame.contentDocument); if (!tab || tab.url !== "about:blank" || tab.loading) card(); if (!stats.first) stats.first = performance.now() - stats.since; if (stats.at) stats.at.built = Math.round(performance.now()); });
  }
  function play(events, d) {
    stats.events += events.length;
    for (const raw of events) {
      if (raw.type === 2) doc = d; else if (raw.type !== 4 && d !== doc) continue;
      if (raw.type === 4 || raw.type === 2) { if (!player) fresh(); if (raw.type === 2) { mine.clear(); placed.clear(); draft.clear(); far.clear(); } }
      if (!player) continue;                                   // a change before its page: the page is on its way
      const e = mend(raw);
      if (!e || e.type === 0 || e.type === 1) continue;
      e.timestamp = 1;
      try { player.addEvent(e); } catch (x) { console.warn("[dgo-browser]", x); }
    }
    if (!player) return;
    const kept = player.service.state.context.events;          // the replayer keeps a film; this is a window
    if (kept.length > 400) kept.splice(1, kept.length - 2);
    for (const f of frame.contentDocument.querySelectorAll("iframe")) inner(f);
    near(0);
  }
  function inner(f) { const d = f.contentDocument; if (!d) return; ears(d); for (const g of d.querySelectorAll("iframe")) inner(g); }

  // ── the hands ──
  const heardDocs = new WeakMap();
  const num = (n) => (n && player ? player.getMirror().getId(n) : -1);
  const kind = (el) => (el && el.nodeType === 1 ? el.tagName.toLowerCase() : "");
  const TEXT = /^(text|search|email|url|tel|password|number|)$/;
  const field = (el) => kind(el) === "textarea" || (kind(el) === "input" && TEXT.test((el.getAttribute("type") || "").toLowerCase()));
  const editable = (el) => { const h = el && el.closest && el.closest("[contenteditable]"); return h && h.getAttribute("contenteditable") !== "false" ? h : null; };
  const mods = (e) => (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
  const real = (e) => { const p = e.composedPath && e.composedPath()[0]; return p && p.nodeType === 1 ? p : e.target; };

  // The element, then every frame around it: the server uses the first one it knows.
  function hits(el, x, y) {
    const out = [];
    let rects = [...el.getClientRects()], r = el.getBoundingClientRect(), i = 0;
    if (rects.length > 1) { i = rects.findIndex((q) => x >= q.left && x <= q.right && y >= q.top && y <= q.bottom); if (i > 0) r = rects[i]; else i = 0; if (i === 0) r = rects[0]; }
    const part = (v, lo, len) => (len ? Math.min(0.98, Math.max(0.02, (v - lo) / len)) : 0.5);
    out.push({ id: num(el), ...(i ? { r: i } : {}), fx: part(x, r.left, r.width), fy: part(y, r.top, r.height) });
    let w = el.ownerDocument.defaultView;
    while (w && w !== frame.contentWindow) {
      const f = w.frameElement; if (!f) break;
      const b = f.getBoundingClientRect(); x += f.clientLeft; y += f.clientTop;
      out.push({ id: num(f), x, y });        // for an island that is a frame, this is the first the page knows
      x += b.left; y += b.top; w = f.ownerDocument.defaultView;
    }
    return out.filter((h) => h.id > 0);
  }

  const scrolls = new Map();
  let scrollDue = 0, lastPress = 0;
  const sendScrolls = () => { scrollDue = 0; for (const [id, s] of scrolls) touchPage({ k: "scroll", id, ...s }); scrolls.clear(); };
  function scrolled(e) {
    near();
    const n = e.target, d = n.nodeType === 9 ? n.scrollingElement : n, id = num(n);
    if (!d || !(id > 0)) return;
    const x = d.scrollLeft, y = d.scrollTop, p = placed.get(id);
    if (p && Math.abs(p[0] - x) < 2 && Math.abs(p[1] - y) < 2) return;
    placed.delete(id);
    mine.set(id, performance.now());
    scrolls.set(id, { x: Math.round(x), y: Math.round(y) });
    if (!scrollDue) scrollDue = setTimeout(sendScrolls, 70);
  }

  // Typing is shown here at once, and what changed is sent: the place, and the letters. It is one rule for a
  // keyboard, a phone's suggestion, a paste and dictation, because it reads the field and not the keys.
  const fields = new WeakMap();
  const recall = (el) => { fields.set(el, el.value); };
  function edited(el) {
    const id = num(el), was = fields.get(el) ?? "", now = el.value;
    if (!(id > 0) || was === now) return;
    let a = 0; while (a < was.length && a < now.length && was[a] === now[a]) a++;
    let b = 0; while (b < was.length - a && b < now.length - a && was[was.length - 1 - b] === now[now.length - 1 - b]) b++;
    recall(el); lastPress = performance.now();
    const f = draft.get(id) || { n: 0, sent: 0 };
    f.sent++; f.secret = (el.getAttribute("type") || "").toLowerCase() === "password"; draft.set(id, f);
    touchPage({ k: "type", id, n: f.sent, from: a, to: was.length - b, text: now.slice(a, now.length - b), was, now, secret: f.secret });
  }
  function typed(m) {
    if (m.id === own) own = 0;                                   // the page has its caret there
    const f = draft.get(m.id); if (!f) return;
    f.n = m.n;
    if (f.n !== f.sent || m.value == null) return;
    const el = player.getMirror().getNode(m.id);
    if (el && el.value !== m.value) { const s = el.selectionStart; el.value = m.value; try { el.setSelectionRange(s, s); } catch { /* a number field has no caret */ } }
    if (el) recall(el);
  }
  // The page moved its own focus: the caret goes along. But the page also says back every focus this side made, late on a
  // slow line, and the one before last must not pull the caret out of the field being typed in: until the page has said
  // this side's own newest one, whatever it says is older than that.
  let own = 0, ownAt = 0;
  function follow(id) {
    if (own && performance.now() - ownAt < 8000) { if (id === own) own = 0; return; }
    own = 0;
    const el = player && player.getMirror().getNode(id);
    if (!el || !field(el) || el.ownerDocument.activeElement === el || performance.now() - lastPress > 2500) return;
    recall(el); moved = true; el.focus({ preventScroll: true }); moved = false;
  }
  let moved = false;
  const range = (d) => { const s = d.getSelection(); if (!s || !s.anchorNode) return undefined; const a = num(s.anchorNode), f = num(s.focusNode); return a > 0 && f > 0 ? [a, s.anchorOffset, f, s.focusOffset] : undefined; };

  const OWN = /^(checkbox|radio|submit|button|reset|image|file)$/;
  const island = (el) => /^(canvas|video|embed|object)$/.test(kind(el)) && !media.owns(el);
  // A page is seen when its styles are here, as in any browser, or after 10 s.
  let bare = 0;
  function dress(d) {
    const late = new Set([...d.querySelectorAll("link[rel~=stylesheet]")].filter((l) => l.href && !l.sheet && matchMedia(l.media || "all").matches));
    clearTimeout(bare);
    const show = () => { clearTimeout(bare); frame.style.visibility = ""; near(0); };
    if (!late.size) return show();
    frame.style.visibility = "hidden";
    bare = setTimeout(show, 10000);
    for (const l of late) l.addEventListener("load", () => { late.delete(l); if (!late.size && d === frame.contentDocument) show(); });
  }
  function ears(d) {
    if (!d || heardDocs.get(d) === d.documentElement) return;
    heardDocs.set(d, d.documentElement);
    const on = (n, f, o = true) => d.addEventListener(n, f, o);
    // A picture or a style that did not come is asked for again: on a busy machine, or a slow site, the first answer may be late.
    on("error", (e) => {
      const el = e.target, key = el.tagName === "IMG" ? "src" : el.tagName === "LINK" ? "href" : "", u = key && el[key], n = tried.get(el) || 0;
      if (!u || n === (key === "src" ? 2 : 5) || !u.startsWith(new URL("r?", base).href)) return;
      tried.set(el, n + 1);
      setTimeout(() => { if (el.isConnected && el[key] === u) { el.removeAttribute("srcset"); el[key] = u.replace(/&n=\d$/, "") + `&n=${n + 1}`; } }, 2500 * (n + 1));
    });
    on("load", () => near());                       // a picture that came may have moved others onto the screen, or off it
    on("scroll", scrolled, { capture: true, passive: true });
    on("pointerup", () => media.touched());
    on("click", (e) => {
      const el = real(e), k = kind(el), type = (el.getAttribute && el.getAttribute("type") || "").toLowerCase();
      closeList();
      if (media.owns(el)) return;                  // this machine's own player's buttons
      if (island(el)) { if (el.closest("a")) e.preventDefault(); return; }
      if (k === "select" || k === "option") return;
      if (k === "input" && !TEXT.test(type) && !OWN.test(type)) return;           // a date, a colour, a range: this machine's own picker
      if (!field(el)) e.preventDefault();
      const s = d.getSelection();
      if (e.detail === 1 && s && !s.isCollapsed && !field(el) && !editable(el)) return;     // the end of a selection, not a press
      lastPress = performance.now();
      const link = el.closest && el.closest("a[href]");
      if (link && (e.ctrlKey || e.metaKey) && /^https?:/.test(link.href)) return say({ k: "new", url: link.href });
      if (scrollDue) { clearTimeout(scrollDue); sendScrolls(); }
      touchPage({ k: "press", at: hits(el, e.clientX, e.clientY), n: e.detail || 1, mods: mods(e) });
      onWay++; clearTimeout(slow); slow = setTimeout(() => { if (onWay) $("work").hidden = false; }, 500);
    });
    on("auxclick", (e) => { const l = e.button === 1 && real(e).closest("a[href]"); if (l && /^https?:/.test(l.href)) { e.preventDefault(); say({ k: "new", url: l.href }); } });
    on("submit", (e) => e.preventDefault());
    on("dragstart", (e) => e.preventDefault());
    on("focusin", (e) => { const el = real(e); if (!field(el)) return; recall(el); if (!moved) { own = num(el); ownAt = performance.now(); } });
    on("input", (e) => { const el = real(e); if (field(el)) edited(el); });
    on("change", (e) => {
      const el = real(e), id = num(el);
      if (kind(el) === "select") touchPage({ k: "choose", id, picked: [...el.options].flatMap((o, i) => (o.selected ? [i] : [])) });
      else if (kind(el) === "input" && !field(el) && !OWN.test((el.getAttribute("type") || "").toLowerCase())) touchPage({ k: "set", id, value: el.value });
    });
    on("beforeinput", (e) => {
      const el = real(e); if (field(el) || !editable(el) || e.isComposing) return;
      e.preventDefault();
      const r = range(d), t = e.inputType;
      if (/^insert(Text|ReplacementText|FromPaste|FromDrop)$/.test(t)) { const s = e.data ?? (e.dataTransfer && e.dataTransfer.getData("text/plain")); if (s) touchPage({ k: "write", range: r, text: s }); }
      else if (/^insert(Paragraph|LineBreak)$/.test(t)) touchPage({ k: "key", range: r, key: "Enter", code: "Enter", mods: t === "insertLineBreak" ? 8 : 0 });
      else if (/^delete/.test(t)) { const f = /Forward/.test(t); touchPage({ k: "key", range: r, key: f ? "Delete" : "Backspace", code: f ? "Delete" : "Backspace", mods: /Word/.test(t) ? 2 : 0 }); }
    });
    // a composition (a phone's keyboard, a suggestion) changes this copy while it goes on: its place is where it began
    let began;
    on("compositionstart", (e) => { const el = real(e); began = !field(el) && editable(el) ? range(d) : undefined; });
    on("compositionend", (e) => { const el = real(e); if (!field(el) && editable(el) && e.data) touchPage({ k: "write", range: began, text: e.data }); });
    on("keydown", (e) => {
      const el = real(e), m = mods(e), inField = field(el);
      if (e.isComposing || e.key === "Process" || e.key === "Unidentified") return;
      if (e.key === "Enter" && inField && kind(el) !== "textarea") { e.preventDefault(); lastPress = performance.now(); own = 0; return touchPage({ k: "key", key: "Enter", code: "Enter", mods: m }); }
      if (e.key === "Tab" || e.key === "Escape" || /^F\d+$/.test(e.key)) { if (e.key === "F5" || e.key === "F12" || m & 6) return; e.preventDefault(); lastPress = performance.now(); own = 0; return touchPage({ k: "key", key: e.key, code: e.code, mods: m }); }
      if (inField) { if (/^Arrow(Up|Down)$/.test(e.key) && kind(el) !== "textarea") touchPage({ k: "key", key: e.key, code: e.code, mods: m }); return; }
      if (editable(el) || m & 6 || kind(el) === "select") return;
      if ([...e.key].length === 1 && e.key !== " ") touchPage({ k: "key", key: e.key, code: e.code, mods: m });
      else if (e.key === "Enter") touchPage({ k: "key", key: "Enter", code: "Enter", mods: m });
    });
    let hoverAt = 0, hoverOn = null;
    if (!touch) on("mousemove", (e) => {
      const el = real(e), now = performance.now();
      if (held || now - hoverAt < (el === hoverOn ? 300 : 80)) return;
      hoverAt = now; hoverOn = el;
      touchPage({ k: "hover", at: hits(el, e.clientX, e.clientY) });
    }, { capture: true, passive: true });
    // inside an island there are no elements, only places
    let held = null, movedAt = 0;
    on("pointerdown", (e) => { const el = real(e); if (!island(el)) return; e.preventDefault(); held = el; lastPress = performance.now(); touchPage({ k: "drag", as: "down", at: hits(el, e.clientX, e.clientY) }); });
    on("pointermove", (e) => { if (!held || performance.now() - movedAt < 30) return; movedAt = performance.now(); touchPage({ k: "drag", as: "move", at: hits(held, e.clientX, e.clientY) }); });
    for (const n of ["pointerup", "pointercancel"]) on(n, (e) => { if (!held) return; touchPage({ k: "drag", as: "up", at: hits(held, e.clientX, e.clientY) }); held = null; });
    on("wheel", (e) => { const el = real(e); if (!island(el) || e.ctrlKey) return; e.preventDefault(); touchPage({ k: "wheel", at: hits(el, e.clientX, e.clientY), dx: e.deltaX, dy: e.deltaY }); }, { capture: true, passive: false });
  }

  // ── films: played here, from the pieces the page was given ──
  const media = window.dgoMedia({ base, say, tab: () => (tab ? tab.id : ""), node: (id) => (player ? player.getMirror().getNode(id) : null), swap: (id, el) => player.getMirror().replace(id, el),
    pictured: () => pixels, quiet: (on) => (on ? shelf("quiet", W.quiet, [[W.sound, () => media.touched()]]) : shut("quiet")) });

  // ── pictures: an island's place, or the whole page when asked ──
  const sheets = new Map();
  async function drawn(u) {
    stats.bytes += u.length;
    if (u[0] === 2) {
      const b = await createImageBitmap(new Blob([u.subarray(1)]));
      const c = $("picture"); if (c.width !== b.width || c.height !== b.height) { c.width = b.width; c.height = b.height; }
      c.getContext("2d").drawImage(b, 0, 0); b.close(); if (pixels) card(); return;
    }
    if (u[0] !== 1 || !player) return;
    const dv = new DataView(u.buffer, u.byteOffset + 1, 36), [id, , , w, h, ox, oy, fw, fh] = Array.from({ length: 9 }, (_, i) => dv.getInt32(i * 4, true));
    const el = player.getMirror().getNode(id); if (!el) return;
    const b = await createImageBitmap(new Blob([u.subarray(37)]));
    let c = el;
    if (kind(el) === "iframe") {                       // a frame of another site: its picture lies inside its empty frame
      const d = el.contentDocument; if (!d || !d.body) return b.close();
      c = d.body.firstElementChild;
      if (!c || kind(c) !== "canvas") { d.body.textContent = ""; d.body.style.cssText = "margin:0;overflow:hidden"; c = d.createElement("canvas"); c.style.cssText = "display:block;touch-action:none"; d.body.append(c); ears(d); }
    } else if (kind(el) !== "canvas") { c = sheets.get(id) || document.createElement("canvas"); sheets.set(id, c); if (sheets.size > 12) sheets.delete(sheets.keys().next().value); }
    const k = b.width / w, W2 = Math.round(fw * k), H2 = Math.round(fh * k);       // as sharp as the screen it is on
    if (c.width !== W2 || c.height !== H2) { c.width = W2; c.height = H2; if (kind(el) !== "video") { c.style.width = fw + "px"; c.style.height = fh + "px"; } }
    c.getContext("2d").drawImage(b, ox * k, oy * k, w * k, h * k); b.close();
    if (c !== el && kind(el) === "video") c.toBlob((x) => { if (!x) return; const n = URL.createObjectURL(x), i = new Image(); i.onload = () => { const old = el.poster; media.drawn(el, n); if (old.startsWith("blob:")) URL.revokeObjectURL(old); }; i.src = n; }, "image/webp", 0.7);
  }
  const pic = $("picture"), keys = $("keys");
  const place = (e) => { const r = pic.getBoundingClientRect(); return { x: Math.round(e.clientX - r.left), y: Math.round(e.clientY - r.top) }; };
  let down = null;
  pic.addEventListener("pointerdown", (e) => { e.preventDefault(); keys.focus({ preventScroll: true }); down = { ...place(e), moved: false, touch: e.pointerType === "touch" }; pic.setPointerCapture(e.pointerId); if (!down.touch) say({ k: "raw", as: "down", ...place(e) }); });
  let rawAt = 0;
  pic.addEventListener("pointermove", (e) => {
    const p = place(e);
    if (down && down.touch) { const dx = down.x - p.x, dy = down.y - p.y; if (!down.moved && Math.hypot(dx, dy) < 8) return; down.moved = true; say({ k: "raw", as: "wheel", ...p, dx, dy }); Object.assign(down, p); return; }
    if (performance.now() - rawAt < 30) return; rawAt = performance.now(); say({ k: "raw", as: "move", ...p, held: Boolean(down) });
  });
  pic.addEventListener("pointerup", (e) => { if (!down) return; const p = place(e); if (down.touch && !down.moved) say({ k: "raw", as: "down", ...p }); if (!down.touch || !down.moved) say({ k: "raw", as: "up", ...p }); down = null; });
  pic.addEventListener("wheel", (e) => { if (e.ctrlKey) return; e.preventDefault(); say({ k: "raw", as: "wheel", ...place(e), dx: e.deltaX, dy: e.deltaY }); }, { passive: false });
  // One space always stands in the hidden field: a phone's backspace is known by its going, not by a key.
  const rest = () => { keys.value = " "; try { keys.setSelectionRange(1, 1); } catch { /* not in view */ } };
  const wrote = () => { const s = keys.value; rest(); if (s === "") say({ k: "key", key: "Backspace", code: "Backspace" }); else if (s.replace(/^ /, "")) say({ k: "write", text: s.replace(/^ /, "") }); };
  rest();
  keys.addEventListener("focus", rest);
  keys.addEventListener("input", (e) => { if (!e.isComposing) wrote(); });
  keys.addEventListener("compositionend", wrote);
  keys.addEventListener("keydown", (e) => { if (e.isComposing || [...e.key].length === 1 || mods(e) & 6 || /^(Shift|Control|Alt|Meta|Process|Unidentified|Dead)$/.test(e.key)) return; e.preventDefault(); say({ k: "key", key: e.key, code: e.code, mods: mods(e) }); });

  // ── the bar, the list, the cards ──
  function card(title, sub, act) {
    const c = $("card"); c.hidden = !title; c.textContent = ""; if (!title) return;
    const s = document.createElement("strong"); s.textContent = title; c.append(s);
    if (sub) { const p = document.createElement("p"); p.textContent = sub; c.append(p); }
    if (act) { const b = document.createElement("button"); b.className = "go"; b.textContent = act[0]; b.onclick = act[1]; c.append(b); }
  }
  function shelf(id, words, acts, ms, extra) {
    shut(id);
    const d = document.createElement("div"); d.dataset.id = id; d.setAttribute("role", "status");
    const p = document.createElement("p"); p.textContent = words; d.append(p); if (extra) d.append(extra);
    for (const [name, fn, href, as] of acts) {
      const b = document.createElement(href ? "a" : "button"); b.textContent = name; b.className = fn === "no" ? "no" : "go";
      if (href) { b.href = href; b.download = as || ""; b.style.textDecoration = "none"; }
      b.addEventListener("click", () => { if (typeof fn === "function") fn(); else if (id === "ask") say({ k: "answer", ok: false }); shut(id); });
      d.append(b);
    }
    $("shelf").append(d);
    if (ms) setTimeout(() => d.remove(), ms);
    return d;
  }
  const shut = (id) => { for (const d of $("shelf").querySelectorAll("[data-id]")) if (d.dataset.id === id) d.remove(); };
  function ask(m) {
    let i; if (m.kind === "prompt") { i = document.createElement("input"); i.value = m.value; }
    shelf("ask", m.say || "", [[W.ok, () => say({ k: "answer", ok: true, text: i ? i.value : "" })], ...(m.kind === "alert" ? [] : [[W.cancel, "no"]])], 0, i);
  }
  function pick(m) {
    const f = $("file"); f.multiple = m.many; f.value = "";
    f.onchange = async () => {
      const all = [...f.files]; if (!all.length) return;
      shelf("pick", W.sending, []);
      try { for (const [i, x] of all.entries()) { const r = await fetch(new URL(`up?t=${tab.id}&name=${encodeURIComponent(x.name)}&last=${i === all.length - 1 ? 1 : 0}`, base), { method: "POST", body: x }); if (!r.ok) throw 0; } shut("pick"); }
      catch { shelf("pick", W.failed, [], 5000); }
    };
    shelf("pick", W.pick, [[W.choose, () => f.click()], [W.cancel, "no"]]);
  }
  function rows() {
    $("count").textContent = tabs.length || 1;
    const l = $("list"); if (l.hidden) return;
    l.textContent = "";
    for (const t of tabs) {
      const r = document.createElement("div"); r.className = "row"; r.setAttribute("aria-current", tab && t.id === tab.id);
      const a = document.createElement("button"), b = document.createElement("b"), s = document.createElement("small");
      b.textContent = t.url === "about:blank" ? W.empty : t.title || t.url; s.textContent = t.url === "about:blank" ? "" : t.url; a.append(b, s);
      a.onclick = () => { closeList(); if (!tab || t.id !== tab.id) say({ k: "look", id: t.id }); };
      const x = document.createElement("button"); x.className = "ic"; x.setAttribute("aria-label", W.close); x.title = W.close; x.innerHTML = '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>'; x.onclick = () => say({ k: "close", id: t.id });
      r.append(a, x); l.append(r);
    }
    const n = document.createElement("button"); n.className = "go new"; n.textContent = W.fresh; n.onclick = () => { closeList(); say({ k: "new" }); $("url").focus(); };
    l.append(n);
  }
  function closeList() { $("list").hidden = true; $("tabs").setAttribute("aria-expanded", "false"); }
  $("tabs").onclick = () => { const l = $("list"); l.hidden = !l.hidden; $("tabs").setAttribute("aria-expanded", String(!l.hidden)); rows(); };
  $("back").onclick = () => say({ k: "back" });
  $("fwd").onclick = () => say({ k: "fwd" });
  $("reload").onclick = (e) => say($("reload").dataset.stop ? { k: "stop" } : { k: "reload", hard: e.shiftKey });
  $("where").onsubmit = (e) => { e.preventDefault(); const u = $("url").value; $("url").blur(); if (u.trim()) { $("work").hidden = false; card(); say({ k: "go", url: u }); } };
  $("url").onfocus = () => { closeList(); $("url").select(); };
  $("url").onblur = () => { if (tab) $("url").value = tab.url === "about:blank" ? "" : tab.url; };
  $("mode").onclick = () => { pixels = !pixels; $("mode").setAttribute("aria-pressed", String(pixels)); $("picture").hidden = !pixels; $("page").hidden = pixels; say({ k: "pixels", on: pixels }); };

  // A phone's keyboard shortens the screen; the page must not be laid out again under the fingers for it.
  let last = size(), due = 0;
  new ResizeObserver(() => { clearTimeout(due); due = setTimeout(() => {
    const s = size(); if (!s.w || !s.h || (s.w === last.w && s.h === last.h)) return;
    if (touch && s.w === last.w && s.h < last.h && last.h - s.h > 120) return;
    last = s; say({ k: "size", ...s });
  }, 200); }).observe(stage);

  if (deaf) $("mode").click();

  connect();
})();
