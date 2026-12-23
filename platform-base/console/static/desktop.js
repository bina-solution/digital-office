/* desktop.js — the console on a computer ("שולחן עבודה"): the ONE shell of a screen 1024px wide or wider (DGO-2132).
 *
 * A spatial window manager for the shell, after Scott Jenson's Akademy 2026 prototype (the idea
 * inventory is context/private/docs/console-desktop-working-memory.md §3.S):
 *   - a centred FOCUS ZONE with a FLANK either side; a window's scale is a function of WHERE it is —
 *     full size in the zone, shrinking along one curve into the flanks (S3, S5, S6);
 *   - the background grid is drawn with that same curve, so the shrink reads as space compressing,
 *     and the rows under a dragged window light up as rails to the screen edge;
 *   - a stashed window stays a live window (S8) and its page reflows narrower so it stays legible;
 *     a window that publishes a widget becomes that widget (S10), any other one an icon far out;
 *   - shaking a dragged window sends every other window to the flanks (S12), stacked in columns;
 *   - Exposé is kept (E) as the contrast the demo drew: modal, and nothing in it can be worked in.
 * Written clean-room — the reference prototypes carry no licence, so no code or asset is taken.
 *
 * Loaded BEFORE app.js. Everything borrowed from the shell (MODULES, mIcon, joinEmbed, route,
 * openPalette, parseModuleHash, themeSaved, applyThemeTo, esc) is read at call time, never at load.
 */
(function () {
  "use strict";

  const BARE = new URLSearchParams(location.search).has("bare");
  if (BARE) document.documentElement.classList.add("bare");

  // THE COMPUTER'S ONE SHELL (DGO-2132 — the owner, 2026-11-20: «חייב לנקות את המצב קונסולה אחת ולתמיד שתפסיק
  // להתבלבל כי זה ישן ולא רלוונטי היום במחשב משתמשים במצב דסקטופ»). The desk was opt-in — a switch in the settings
  // view (`do-desktop`), and `?desktop` for the public site's simulator — so every computer that never pressed it
  // opened the old shell with its side rail, and the two shells were built, measured and shown side by side. A
  // screen 1024px wide or wider IS the desk now; below that the console is the phone's shell (its home and its bar).
  // There is nothing to turn on or off, and the old switch's key is taken out of the browser at boot.
  const K = { prefs: "do-desktop-prefs", layout: "do-desktop-layout" };
  const DESK_FRAME = "dgo-desk-window";   // the name of every frame a desk window holds (createWin, inDesk)
  const load = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } };
  const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode: layout is simply not kept */ } };

  const CFG = {
    MIN_WIDTH: 1024,        // below this the phone's shell (app.js: the home and its bar) is the right tool
    BAR_TOP: 6, BAR_H: 30, DOCK_H: 64, DOCK_GAP: 10,
    S_MIN: 0.16,            // flank scale runs from 1 at the zone edge to this at the screen edge
    WIDGET_S: 0.42,         // a window that publishes a widget becomes it below this scale
    ICON_S: 0.24,           // any other window becomes an icon below this scale
    READ_Z: 0.8,            // a stashed window's page is drawn at no less than this zoom (it reflows narrower)
    GRID: 44,
    SHAKE_REV: 4, SHAKE_TRAVEL: 24, SHAKE_MS: 650, SHAKE_SPREAD: 320, SHAKE_COOL: 900,
    MIN_W: 380, MIN_H: 260, MAX_WINS: 40,
    APP_W: 1200,            // a maximised window's floor (the screen less 32px where narrower): the width the apps' desktop layouts hold at (DGO-2156)
  };
  const DEF_PREFS = { bg: "grid", pill: true, rails: true, morph: false, live: 10, history: true };
  let prefs = Object.assign({}, DEF_PREFS, load(K.prefs, {}));

  let root = null, cvBg = null, cvFx = null, layer = null, dimEl = null, bar = null, dock = null;
  let snapEl = null, helpEl = null, toastEl = null, menuEl = null, menuName = "";
  let wins = [], order = [], seq = 0, focused = null, drag = null, expose = null, flash = null;
  let G = null, booted = false, clockT = 0, saveT = 0, toastT = 0, resizeRaf = 0, measCtx = null;

  // what the rest of the desktop (desktop-memory.js) hangs off: window events, and the native tools
  const listeners = {};
  const emit = (ev, a, b) => (listeners[ev] || []).forEach(fn => { try { fn(a, b); } catch (e) { console.error("[desktop]", ev, e); } });
  const natives = {};

  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const h = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const modules = () => (typeof MODULES !== "undefined" && Array.isArray(MODULES) ? MODULES : []);
  // ONE IS SAID AS ONE (DGO-530): a count of one is its own sentence — «נפתחו 1 יישומים» is not Hebrew —
  // and any other count is the number with the plural. The rule is written out in the shell's app.js.
  const num = n => Number(n).toLocaleString("he-IL");
  const one = (n, single, many) => (Number(n) === 1 ? single : `${num(n)} ${many}`);
  const modById = id => modules().find(m => m.id === id);
  // name, icon (and embed/service) of what a window shows: a module, a native tool, or an external
  // app (its own host, framed as is — see openExternal)
  const metaOf = w => modById(w.mid) ||
    (w.native && natives[w.native] ? { id: w.mid, name: natives[w.native].name, icon: natives[w.native].icon }
      : w.ext ? { id: w.mid, name: w.ext.name, icon: w.ext.icon || "external" } : { id: w.mid, name: w.mid, icon: "app" });
  const icon = name => (typeof mIcon === "function" ? mIcon(name) : "");
  // The shell's ONE reading of a remote app (app.js: `remote: {office, label}` on a module entry —
  // an app that runs on a LINKED office, context/private/docs/dgo-remote-apps.md §4). Borrowed, like
  // `externalUrl` below and for the same reason: one derivation, resolved at call time, empty when
  // the shell has not loaded yet (then a module is simply a module).
  const remoteInfo = m => (typeof window.remoteInfo === "function" ? window.remoteInfo(m) : null);
  const remoteTip = m => (typeof window.remoteTip === "function" ? window.remoteTip(m) : ((m && m.name) || ""));
  const remoteCls = m => (typeof window.remoteCls === "function" ? window.remoteCls(m) : "");
  // …and its MARK (flt-004): the office's colour, as the attribute app.js spells it — borrowed for the
  // same reason and resolved at the same time, so the dock's icons and its «עוד» panel carry the hue
  // the rail, the launcher and the palette carry. Empty when the office publishes no colour.
  const officeHue = m => (typeof window.officeHue === "function" ? window.officeHue(m) : "");
  // The remote facts of a WINDOW: an app on its own host carries them on `w.ext` (openExternal),
  // every other window reads them off the module it shows.
  const remoteOfWin = w => (w && w.ext ? w.ext.remote : remoteInfo(modById(w && w.mid)));
  const escH = s => (typeof esc === "function" ? esc(s) : String(s == null ? "" : s).replace(/[&<>"']/g, ""));
  const colorFor = id => { let x = 7; for (const c of String(id)) x = (x * 31 + c.charCodeAt(0)) >>> 0; return "dk-c" + (x % 7); };
  const SEARCH_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>';
  const GLYPH = {
    play: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13l11-6.5z"/></svg>',
    pause: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M7 5h3.6v14H7zM13.4 5H17v14h-3.6z"/></svg>',
  };

  // ── geometry: the zone, the flanks, and the one curve ─────────────────────────────────────
  function computeGeom() {
    const W = window.innerWidth, H = window.innerHeight;
    // an ultra-wide screen gives each flank a quarter of the width (the zone is the middle half, S5);
    // an ordinary one keeps a narrower flank so the zone still fits a real app
    const f = 0.18 + 0.07 * clamp((W - 1440) / 1120, 0, 1);
    const F = Math.max(200, Math.round(W * f));
    const top = CFG.BAR_TOP + CFG.BAR_H + 12, bottom = H - (CFG.DOCK_H + CFG.DOCK_GAP + 14);
    // The curve's steepness follows the flank: halfway out, a typical window must fit the flank's
    // width. On an ultra-wide screen that lands near the reference prototype's gentle curve; on an
    // ordinary one the flank is a narrow shelf and the curve drops faster to match.
    const zw = W - 2 * F, typ = Math.min(1180, zw * 0.7);
    const sMid = clamp(F / typ, 0.25, 0.7);
    const curve = Math.log((1 - sMid) / (1 - CFG.S_MIN)) / Math.log(0.5);
    G = { W, H, F, zl: F, zr: W - F, top, bottom, cy: (top + bottom) / 2, reach: Math.max(80, F - 12), curve };
  }
  const depth = cx => (cx < G.zl ? clamp((G.zl - cx) / G.reach, 0, 1) : cx > G.zr ? clamp((cx - G.zr) / G.reach, 0, 1) : 0);
  const scaleAt = cx => 1 - (1 - CFG.S_MIN) * Math.pow(depth(cx), G.curve);
  const inZone = w => w.s >= 0.995 || w.max;

  function modeFor(w, s) {
    if (w.max || (expose && expose.active)) return "win";
    if (w.dock === "icon") return w.widget ? "widget" : "icon";   // parked on a flank's icon shelf
    if (w.widget && s <= CFG.WIDGET_S) return "widget";
    if (s <= CFG.ICON_S) return "icon";
    return "win";
  }
  const WG_BOX = { widget: [120, 94], icon: [120, 90] };
  const boxOf = (w, s) => { const m = modeFor(w, s); return m === "win" ? [w.w * s, w.h * s] : WG_BOX[m]; };

  // ── windows ─────────────────────────────────────────────────────────────────────────────
  function urlFor(m, route) {
    if (m.embed && typeof joinEmbed === "function") return joinEmbed(m.embed, route || "");
    return "/?bare=1#/m/" + m.id + (route || "");   // a console-own view: the shell itself, bare
  }

  function createWin(m, o) {
    const w = Object.assign({
      id: "w" + (++seq), mid: m.id, route: "", w: 900, h: 640, cx: G.W / 2, cy: G.cy, s: 1, max: false,
      prev: null, home: null, mode: "", lastFocus: Date.now(), title: "", titleFull: "", widget: null, sleeping: false, rf: 0, native: null,
    }, o);
    const e = h("div", "dk-win" + (w.native ? " native" : "") + (!w.native && ownFrameOf(m) ? " own" : ""));
    e.dataset.id = w.id;
    e.setAttribute("role", "region");
    // a native window (a desktop tool such as the memory view) draws DOM into its body; every other
    // window is an app page in an iframe
    const body = w.native ? '<div class="dk-body"><div class="dk-native"></div></div>'
      // allow: as the shell's own frame (app.js frameAllow) — an app may ask for the camera, microphone and screen, and
      // the browser still asks the person; and an app that declares it may READ the clipboard: a desktop app the
      // office streams (Claude Desktop, the office browser) takes a paste, text or a picture, that way (DGO-3149, the
      // owner: «לא הצלחתי להדביק מהלוח בתוך הקלוד דסקטופ בתוך הלשכה … וגם הדבקת תמונות»)
      // `name`: the page inside reads it as `window.name` on any origin — how a console framed here (a linked office's
      // «המרכז», on its own host too) knows it is a desk's window and grows no desk of its own (inDesk)
      : '<div class="dk-body"><iframe name="' + DESK_FRAME + '" title="' + escH(m.name) + '" allow="' +
        (typeof frameAllow === "function" ? frameAllow(m) : "camera *; microphone *; display-capture *; fullscreen *; autoplay *; clipboard-write *; clipboard-read 'none'") + '"></iframe>' +
        '<div class="dk-sleep">' + icon(m.icon) + '<div>' + escH(m.name) + ' במנוחה · לחצו כדי להעיר</div></div></div>';
    e.innerHTML =
      '<div class="dk-tb"><div class="dk-lights">' +
      '<button class="dk-l close" data-a="close" aria-label="סגירה" title="סגירה"></button>' +
      '<button class="dk-l min" data-a="stash" aria-label="שליחה לצד" title="שליחה לצד"></button>' +
      '<button class="dk-l zoom" data-a="max" aria-label="הגדלה" title="הגדלה"></button></div>' +
      '<div class="dk-title">' + icon(m.icon) + '<span class="dk-t"></span></div><div class="dk-end"></div></div>' + body +
      ["n", "s", "e", "w", "ne", "nw", "se", "sw"].map(d => '<div class="dk-rz ' + d + '" data-rz="' + d + '"></div>').join("") +
      '<div class="dk-wg"><button class="dk-wg-btn" type="button"></button><span class="dk-wg-lbl"></span></div>';
    w.el = e;
    w.frame = e.querySelector("iframe");
    w.body = e.querySelector(".dk-native");
    w.tEl = e.querySelector(".dk-t");
    w.wgBtn = e.querySelector(".dk-wg-btn");
    w.wgLbl = e.querySelector(".dk-wg-lbl");
    if (w.frame) w.frame.addEventListener("load", () => { instrument(w); watchWinRoute(w); });
    else e.querySelector(".dk-body").addEventListener("pointerdown", () => { if (focused !== w) focusWin(w, { keepFocus: true }); });
    const tb = e.querySelector(".dk-tb");
    tb.addEventListener("pointerdown", ev => startMove(ev, w, false));
    tb.addEventListener("dblclick", ev => { if (!ev.target.closest(".dk-l")) toggleMax(w); });
    e.querySelector(".dk-wg").addEventListener("pointerdown", ev => startMove(ev, w, true));
    e.querySelectorAll(".dk-rz").forEach(r => r.addEventListener("pointerdown", ev => startResize(ev, w, r.dataset.rz)));
    e.querySelector(".dk-lights").addEventListener("click", ev => {
      const a = ev.target.closest("[data-a]");
      if (!a) return;
      ev.stopPropagation();
      if (a.dataset.a === "close") closeWin(w);
      else if (a.dataset.a === "stash") stashWins([w], false);
      else toggleMax(w);
    });
    if (!w.native) e.querySelector(".dk-sleep").addEventListener("click", () => focusWin(w));
    // chrome clicks raise at once; clicks INSIDE the page raise on release (instrument), so a drag
    // out of a background window never pulls it forward (P4)
    e.addEventListener("pointerdown", () => { if (!expose && focused !== w) focusWin(w, { keepFocus: true }); }, true);
    layer.appendChild(e);
    wins.push(w);
    order.push(w);
    setTitle(w, "");
    applyPos(w, false);
    return w;
  }

  // The address a window on an app's own host loads: that host, plus the inner route the console
  // link carried (`#/m/<module>/<route>`). One derivation, used by every path that frames one.
  const extSrc = w => BinaExtRoute.framedUrl(w.ext && w.ext.url, w.ext && w.ext.route);

  // ── the route of the page in a window, read from the page's own URL ──────────────────────
  // The same contract the classic shell keeps in `watchFrameRoute`: a window's address IS the page's
  // own path under its mount (`/a/<alias>/folder/5` ⇄ `#/m/drive/folder/5`), read from the page's own
  // navigations. It used to arrive as a `bina:route` postMessage — the office protocol the owner
  // retired («אסור שזה תהיה תלוי בסריקות וקוד מורכב») — and the last two carriers (`mailview`,
  // `incoming`) were converted, deployed and measured on 2026-10-13, so the reader is now the
  // mechanism every web app already has. Without this a window's route would never move: the
  // desktop shell has no other source for it.
  function watchWinRoute(w) {
    if (!w.frame || w.ext || w.native) return;            // a page of another host cannot be read
    const m = modById(w.mid);
    if (!m || !m.embed) return;                           // a console-own view writes the hash itself
    let win = null;
    try { win = w.frame.contentWindow; } catch (err) { return; }
    if (!win || !win.location || !win.location.pathname) return;
    const mount = String(m.embed).replace(/\/+$/, "");
    const inner = (href) => {
      const url = new URL(href, location.origin);
      if (!url.pathname.startsWith(mount)) return null;   // the page left the app
      const path = url.pathname.slice(mount.length);
      // the mount itself IS the root, and the page's fragment is deliberately not carried: an app
      // that routes by hash translates the path it was handed into its own hash on load
      return (path === "/" ? "" : path) + url.search;
    };
    const reflect = (href) => {
      const route = inner(href);
      if (route === null || route === w.route) return;
      w.route = route;
      if (w === focused) writeHash(w);
      emit("route", w);
      saveSoon();
    };
    if (!win.__binaWinWatched) {
      win.__binaWinWatched = true;
      if (win.navigation && typeof win.navigation.addEventListener === "function") {
        win.navigation.addEventListener("navigate", (ev) => reflect(ev.destination.url));
      } else {
        win.addEventListener("hashchange", () => reflect(win.location.href));
        win.addEventListener("popstate", () => reflect(win.location.href));
      }
    }
    reflect(win.location.href);
  }

  function loadFrame(w) {
    w.offer = null;                       // a search offer belongs to the page that made it (offerOf)
    if (w.ext) {
      // A linked office the platform has already MEASURED as not answering: the card, never the frame.
      // A window on a cross-origin host that fails shows the edge's `Bad Gateway` and cannot be
      // detected from here (a cross-origin frame that never painted throws on read) — so a window that
      // is opened on such an office would show a browser error page over a fact the shell holds.
      // Measured 2026-10-06: vps1's console, `bina.macbook`, the MacBook switched off.
      const m = modById(String(w.mid).replace(/^ext:/, ""));
      const r = remoteOfWin(w) || (m ? remoteInfo(m) : null);
      if (m && r && r.off) { remoteDownCard(w, m); return; }
      if (w.ext.refused) return;        // #63: the app refuses a frame — the window is its card (guardFrame)
      const md = realDomainTile(w);     // a real domain: asked first, as the shell's frame is (DGO-2238)
      if (md) openWinOnDomain(w, md, true); else if (w.ext.ask) askOwnHost(w, true); else if (w.frame) aimFrame(w.frame, extSrc(w));
      return;
    }
    const m = modById(w.mid);
    if (!m || !w.frame) return;
    // re-aimed with no entry of its own in the page's back list — a wake, a reload, an answer (app.js aimFrame)
    aimFrame(w.frame, urlFor(m, w.route));
  }

  // The same card the content frame shows (app.js: externalNotice), drawn in a desktop window.
  function remoteDownCard(w, m) {
    if (!w.frame) return;
    const box = w.el.querySelector(".dk-ask") || w.el.querySelector(".dk-body").appendChild(h("div", "dk-ask"));
    box.innerHTML = externalNotice(m, w.ext.url, "");
  }

  // A window on an app's own host is ASKED where that host cannot show its sign-in inside a frame
  // (app.js: ownHostState) — the shell's own card instead of the browser's error page, and the app
  // once the sign-in is done. Asked again on every return to the tab (askOwnHosts), so a sign-in that
  // ran out becomes the card, and the card becomes the app. A window that is being OPENED takes the
  // browser to that sign-in itself (app.js: enterOwnHost) — nothing is under anybody's hands yet; one
  // that is already open only says so, with the button.
  //
  // WHERE THE QUESTION COMES IN THE ORDER IS THE CONSOLE'S, NOT THIS FILE'S: on a `.localhost` console
  // a cross-site frame can never sign itself in, so the host is asked BEFORE it is opened; on a real
  // domain the frame signs itself in silently while the provider's session is alive, so the frame goes
  // first and the host is asked straight after it (app.js: watchOwnHost) — `probed` is that "it has
  // had its chance" mark, and it is what keeps the silently-signed-in case from being interrupted.
  // ON A REAL DOMAIN A WINDOW IS ASKED FIRST TOO (DGO-2238) — framed first, a host whose sign-in had run out showed the
  // browser's dead page (its login page refuses a frame) until the card came. The same decision as the shell's own frame
  // (app.js domainOpen), with this window's closures: known, or no answer within 4 s → the frame (left as it is when it
  // already shows the app); «sign in» → the «מתחבר…» card, a hidden silent sign-in, asked again → the frame; still
  // «sign in» → the trip, only for a window being OPENED; else the card. EVERY ask of such a window comes here — the
  // first, a return to the tab, a wake, «נסה שוב» — so none is unlimited and none draws a wrong card over a working
  // frame; a run token makes an older ask of the same window stop drawing. Which windows: decided from the tile as the
  // registry has it NOW (a window restored from an old layout carries no `ask`), never on `*.localhost` or an address,
  // whose order stays askOwnHost's below. (The reader of the first attempt, context/private/notes/DGO-2238-desktop.md.)
  function realDomainTile(w) {
    if (noNestedHost(location.hostname)) return null;
    const m = modById(String(w.mid).replace(/^ext:/, "")) || w.ext.ask;
    return m && m.signed_in ? m : null;
  }
  function openWinOnDomain(w, m, opening) {
    const box = () => w.el.querySelector(".dk-ask") || w.el.querySelector(".dk-body").appendChild(h("div", "dk-ask"));
    // a new run before anything is drawn, the office card included: an older run still in flight stops drawing
    const run = (w.ext.run = (w.ext.run || 0) + 1);
    // «נסה שוב» is ONE try: after it, an office measured off is its card again (the old order: `off` outranked the answer)
    const anyway = !!w.ext.anyway; w.ext.anyway = false;
    if (isOff(m) && !anyway) { box().innerHTML = externalNotice(m, w.ext.url, ""); return; }   // the office, first
    // …and never over guardFrame's answer: an app that refuses a frame (#63) keeps its «refused» card, whatever this asks
    const here = () => wins.includes(w) && !w.sleeping && w.ext.run === run && !w.ext.refused && !!w.frame;
    w.ext.probed = 1;
    return domainOpen(() => askHostBriefly(m), here,
      () => {
        const card = w.el.querySelector(".dk-ask"), was = card && card.innerHTML;
        if (card) card.innerHTML = "";
        if (was || w.frame.getAttribute("src") !== extSrc(w)) aimFrame(w.frame, extSrc(w));
      },
      () => {                            // the opening card; the «if the window stays empty» hint would contradict it
        const hint = w.el.querySelector(".dk-exthint"); if (hint) hint.remove();
        box().innerHTML = externalNotice(m, w.ext.url, "opening");
      },
      () => silentSignIn(externalUrl(m) + m.signed_in),
      () => !!opening && enterOwnHost(m),
      () => { box().innerHTML = externalNotice(m, w.ext.url, "signin"); });
  }

  async function askOwnHost(w, opening) {
    const md = realDomainTile(w);
    if (md) return openWinOnDomain(w, md, opening);
    // the tile as the registry has it now: a window restored from a saved layout carries it as it was
    const m = modById(String(w.mid).replace(/^ext:/, "")) || w.ext.ask;
    // …and a window of a LINKED office whose office is measured unreachable (app.js: isOff) is the
    // same card for the same reason — until the person asks for it anyway (the card's «נסה שוב»).
    const need = isOff(m) && !w.ext.anyway ? ""
      : m.signed_in && (noNestedHost(location.hostname) || w.ext.probed) ? await ownHostState(m) : "ok";
    if (!wins.includes(w) || w.sleeping) return;
    if (need === "signin" && opening && enterOwnHost(m)) return;
    const card = w.el.querySelector(".dk-ask") || w.el.querySelector(".dk-body").appendChild(h("div", "dk-ask"));
    const was = card.innerHTML;
    // An office that is not answering outranks whatever this host answered: "נדרשת כניסה" about a
    // machine that is switched off is a sentence that sends the owner to the wrong place.
    const off = !!(m && (remoteOfWin(w) || remoteInfo(m) || {}).off);
    card.innerHTML = (need === "ok" && !off) ? "" : externalNotice(m, w.ext.url, off ? "" : need);
    if (need === "ok" && !off && (was || w.frame.getAttribute("src") !== extSrc(w))) aimFrame(w.frame, extSrc(w));
    // …and a window that was just opened on a host this browser has not signed in on gets the answer
    // three seconds later, when the frame has had its chance: a host still asking for a sign-in is a
    // frame that will stay empty, and this window's card is what says so (the shell's own frame does
    // the same thing, on its own card, in app.js).
    if (need === "ok" && !off && m.signed_in && !w.ext.probed) {
      w.ext.probed = 1;
      watchOwnHost(m, extSrc(w), () => { if (wins.includes(w) && !w.sleeping) askOwnHost(w, false); });
    }
  }

  // the page is same-origin (the console proxies every app under /a/<name>/), so the shell can read
  // its title, theme it, and listen for the gestures it needs; a foreign page is simply left alone
  function instrument(w) {
    let d;
    try { d = w.frame.contentDocument; } catch (e) { return; }
    if (!d || w.sleeping || !d.documentElement || String(w.frame.src).endsWith("about:blank")) return;
    const of = ownFrameOf(modById(w.mid));
    if (of && w.el.classList.contains("own")) BinaOwnFrame.hook(d, of, ownHands(w));
    try { if (typeof applyThemeTo === "function" && typeof themeSaved === "function") applyThemeTo(d, themeSaved()); } catch (e) { /* not ours */ }
    const upd = () => setTitle(w, d.title || "");
    upd();
    try { new MutationObserver(upd).observe(d.head || d.documentElement, { subtree: true, childList: true, characterData: true }); } catch (e) { /* ignore */ }
    d.addEventListener("pointerdown", () => { w.raise = focused !== w; }, true);
    d.addEventListener("dragstart", () => { w.raise = false; }, true);
    d.addEventListener("pointerup", () => { if (w.raise) { w.raise = false; focusWin(w, { keepFocus: true }); } }, true);
    d.addEventListener("keydown", ev => { if (w !== focused) focusWin(w, { keepFocus: true }); globalKeys(ev); }, true);
    emit("load", w, d);
  }

  // ── an app that draws its own window bar (own-frame.js, DGO-3149) ────────────────────────
  // Claude Desktop draws its caption and its own –▢✕; while its stream is drawn its window here draws none (desktop.css
  // `.dk-win.own.own-on`). A press on its caption is held as one on the desk's bar is (startMove, moveStep, onUp:
  // snapping, docking, shaking alike); the page's pointer is in the page's own pixels, so each is placed on the desk
  // through the frame's box as it stands at that moment (the window's scale included, and the page's zoom). Its
  // buttons do what the desk's three lights do — on a compact desk, where a window is the whole screen, only its ✕.
  function ownFrameOf(m) { return typeof BinaOwnFrame !== "undefined" ? BinaOwnFrame.frameOf(m) : null; }
  function ownHands(w) {
    const at = ev => {
      const r = w.frame.getBoundingClientRect(), k = w.frame.clientWidth ? r.width / w.frame.clientWidth : 1;
      return { clientX: r.left + ev.clientX * k, clientY: r.top + ev.clientY * k, shiftKey: false };
    };
    const mine = () => !!(drag && drag.w === w);
    return {
      live: () => wins.includes(w) && !w.sleeping,
      canMove: () => !expose && !compact,
      shown: on => w.el.classList.toggle("own-on", !!on),
      begin(ev) {
        const p = at(ev);
        startMove({ button: 0, target: w.el, currentTarget: null, clientX: p.clientX, clientY: p.clientY, shiftKey: false,
          pointerId: ev.pointerId, preventDefault() {} }, w, false);
      },
      move(ev) { if (mine()) onMove(at(ev)); },
      end() { const moved = mine() && drag.moved; if (mine()) onUp(); return moved; },
      act(a) {
        if (a === "close") closeWin(w);
        else if (compact || expose) return;
        else if (a === "min") stashWins([w], false);
        else toggleMax(w);
      },
    };
  }

  function applyPos(w, anim) {
    const s = w.max ? 1 : scaleAt(w.cx);
    w.s = s;
    const mode = modeFor(w, s);
    if (mode !== w.mode) setMode(w, mode);
    const e = w.el;
    e.classList.toggle("anim", !!anim);
    if (mode === "win") {
      e.style.width = w.w + "px";
      e.style.height = w.h + "px";
      e.style.left = (w.cx - w.w / 2) + "px";
      e.style.top = (w.cy - w.h / 2) + "px";
      let tf = "scale(" + s.toFixed(4) + ")";
      // the morph the talk tried and dropped (S7): kept behind a switch, off by default
      if (prefs.morph && s < 0.995) tf = "perspective(1600px) rotateY(" + ((w.cx < G.W / 2 ? 1 : -1) * (1 - s) * 50).toFixed(2) + "deg) " + tf;
      e.style.transform = tf;
    } else {
      const bw = WG_BOX[mode][0], bh = WG_BOX[mode][1];
      e.style.width = bw + "px";
      e.style.height = bh + "px";
      e.style.left = (w.cx - bw / 2) + "px";
      e.style.top = (w.cy - bh / 2) + "px";
      e.style.transform = "none";
    }
    e.classList.toggle("stashed", s < 0.995 && !w.max);
    e.classList.toggle("maxed", !!w.max);
    if (!(drag && drag.w === w)) reflow(w);
    emit("pos", w);
  }

  function setMode(w, mode) {
    w.mode = mode;
    w.el.classList.toggle("m-widget", mode === "widget");
    w.el.classList.toggle("m-icon", mode === "icon");
    renderWidget(w);
  }

  // A stashed window keeps working (S8): below READ_Z its page gets a NARROWER viewport, drawn back up,
  // so the app's own responsive layout takes over — the "responsive web" move the talk borrows (S10).
  function reflow(w) {
    const f = w.frame;
    if (!f) return;
    if (w.mode !== "win" || w.max || w.s >= CFG.READ_Z - 0.01) {
      if (w.rf) { f.style.width = ""; f.style.height = ""; f.style.transform = ""; w.rf = 0; }
      return;
    }
    const k = Math.round((w.s / CFG.READ_Z) * 100) / 100;
    if (w.rf === k) return;
    w.rf = k;
    f.style.width = (100 * k) + "%";
    f.style.height = (100 * k) + "%";
    f.style.transform = "scale(" + (1 / k).toFixed(4) + ")";
  }

  function renderWidget(w) {
    const m = metaOf(w);
    if (w.mode === "widget" && w.widget) {
      const a = w.widget.action;
      w.wgBtn.className = "dk-wg-btn";
      w.wgBtn.innerHTML = (a && GLYPH[a.icon]) || icon(m.icon);
      w.wgBtn.setAttribute("aria-label", a && a.label ? a.label : m.name);
      label(w, w.widget.label ? m.name + " · " + w.widget.label : m.name);
    } else {
      w.wgBtn.className = "dk-wg-btn " + colorFor(w.mid);
      w.wgBtn.innerHTML = icon(m.icon);
      w.wgBtn.setAttribute("aria-label", "החזרת " + m.name + " למרכז");
      label(w, w.title || m.name);
    }
  }

  // THE WHOLE OF A LINE THAT IS CUT (DGO-532). A window pushed aside is a round button in a 120px box
  // (`WG_BOX`) with ONE line under it, `.dk-wg-lbl`: 12px, `max-width:120px`, an ellipsis past that.
  // The shell composes the line from what the screen posted — «התראות · 120 לא נקראו» needs 123px in
  // Segoe UI and 130px with this distro's fonts — so the end of it was cut with no way to read it, and
  // the SCREEN cannot help: it does not know how much room the shell gave it. The box cannot grow (a
  // widget sits in a flank beside its neighbours), so the line says its whole in a title and keeps its
  // ellipsis drawing. Set wherever the label is set, so a window reused for another app cannot keep
  // the previous line's title.
  function label(w, text) {
    w.wgLbl.textContent = text;
    w.wgLbl.title = text;
  }

  // P3: long names keep both ends — the start says what it is, the end says which one
  function midTrunc(text, px, font) {
    measCtx = measCtx || document.createElement("canvas").getContext("2d");
    measCtx.font = font;
    if (measCtx.measureText(text).width <= px) return text;
    const cut = k => text.slice(0, Math.ceil(k / 2)) + "…" + text.slice(text.length - Math.floor(k / 2));
    let lo = 0, hi = text.length;
    while (lo < hi) { const k = Math.ceil((lo + hi) / 2); if (measCtx.measureText(cut(k)).width <= px) lo = k; else hi = k - 1; }
    return cut(lo);
  }
  function setTitle(w, t, force) {
    const m = metaOf(w);
    const name = m.name;
    t = String(t || "").trim();
    // a console view in a window is the shell itself: its page title is the brand line, not a place
    if (!m.embed || t === document.title) t = "";
    const r = remoteOfWin(w);
    // …and the office's own colour ON THE TITLE (flt-004): written before the early return below, so a
    // window REUSED for another module can never keep the previous office's hue.
    if (r && r.hue) w.tEl.setAttribute("data-office-hue", r.hue); else w.tEl.removeAttribute("data-office-hue");
    const full = (t && t !== name && !t.startsWith(name) ? name + " · " + t : (t || name)) +
      // a remote window's title carries the office, for the same reason the bar does: the two
      // entries of one alias are the same name in the same shell
      (r ? " · " + r.label + (r.off ? " (אין חיבור כרגע)" : "") : "");
    if (!force && w.titleFull === full) return;
    w.titleFull = full;
    w.title = t;
    const font = "600 13px " + getComputedStyle(document.body).fontFamily;
    w.tEl.textContent = midTrunc(full, Math.max(60, w.w - 170), font);
    w.tEl.title = full;
    w.el.setAttribute("aria-label", full);
    if (w.mode === "icon") renderWidget(w);
    if (w === focused) updateBar();
  }

  function applyZ() { order.forEach((x, i) => { x.el.style.zIndex = String(10 + i); }); }

  function focusWin(w, opts) {
    opts = opts || {};
    if (!w || wins.indexOf(w) < 0) return;
    if (w.sleeping) wake(w);
    order = order.filter(x => x !== w);
    order.push(w);
    applyZ();
    if (focused !== w) {
      const prev = focused;
      focused = w;
      wins.forEach(x => x.el.classList.toggle("focused", x === w));
      updateBar();
      emit("focus", w, prev);
    }
    w.lastFocus = Date.now();
    if (!opts.noHash && !w.native && !w.ext) writeHash(w);
    if (!opts.keepFocus && w.mode === "win" && w.frame) { try { w.frame.focus({ preventScroll: true }); } catch (e) { /* ignore */ } }
    enforceLive();
    saveSoon();
  }

  // the address bar is always the FOCUSED window's deep link — replaceState, so no hashchange loop
  function writeHash(w) {
    // An app of its own host is still a window of a MODULE, so its address is that module's deep
    // link — `#/m/project-pln/bina/projects/…`, the same address the content frame writes and the
    // same one a person copies. Writing `ext:<id>` (which is this file's window id for it, not a
    // module) named nothing: a reload of that address fell through route() to the FIRST tile, which
    // is a teleport, not a 404 anybody can see.
    const id = String(w.mid).replace(/^ext:/, "");
    const target = BinaExtRoute.deepLink(modById(id) ? id : "",
                                         modById(id) ? "" : w.mid,
                                         (w.ext ? w.ext.route : w.route) || "");
    if (location.hash !== target) history.replaceState(null, "", target);
  }

  function openModule(m, rest, o) {
    o = o || {};
    rest = rest || "";
    // Opening an app is the desktop's "navigation" — it moves no hash, so this is the one moment
    // the shell is asked what a navigation asks (app.js freshen): is there a newer build of this
    // page, and is this page's own sign-in still alive. Without it a desktop left open for days kept
    // running the build it was loaded with, and kept opening windows onto a sign-in that had run out.
    if (typeof freshen === "function") freshen(true);
    closeHome();                               // an app opened by its address (a link, ⌘K) is not opened under «בית»
    if (m && m.id) noteUse(m);                 // the dock's order is this number, nothing else
    // An app of its own host: a window on that host, not a frame of the shell's proxy. `externalUrl`
    // is the shell's one derivation of that origin (app.js, loaded after this file, so it is resolved
    // at call time) — the same URL the content frame uses. The INNER ROUTE travels with it: a console
    // link names a screen inside the app (`#/m/project-pln/bina/projects/<id>/issues/<id>`, which is
    // what the office's own task tool hands the owner), and the content frame has always applied it
    // (app.js openModule); the desktop dropped it, so that link opened Plane at its home screen.
    if (m && m.external && typeof externalUrl === "function") {
      return openExternal({ id: m.id, name: m.name, url: externalUrl(m), route: rest, icon: m.icon,
                            remote: remoteInfo(m), ask: (m.signed_in && noNestedHost(location.hostname)) || m.remote ? m : null }, o);
    }
    const same = wins.filter(x => x.mid === m.id).sort((a, b) => b.lastFocus - a.lastFocus);
    if (same.length && !o.fresh) {
      const w = same[0];
      if (rest && rest !== w.route) { w.route = rest; if (!w.sleeping) loadFrame(w); }
      if (!inZone(w) || w.mode !== "win") bringToZone(w);
      focusWin(w);
      return w;
    }
    return openWin(m, rest, o);
  }

  function openWin(m, rest, o) {
    o = o || {};
    if (!m) return null;
    if (wins.length >= CFG.MAX_WINS) { toast("הגעתם למספר החלונות המרבי"); return null; }
    const n = wins.length % 7, zw = G.zr - G.zl, wh = G.bottom - G.top;
    const ww = o.w || Math.round(clamp(zw * 0.7, 520, 1180));
    const hh = o.h || Math.round(clamp(wh * 0.84, 360, 880));
    const cy = o.cy != null ? o.cy : clamp(G.cy + (n - 3) * 22, G.top + hh / 2, Math.max(G.top + hh / 2, G.bottom - hh / 2));
    const w = createWin(m, { route: rest || "", w: ww, h: hh, cx: o.cx != null ? o.cx : G.W / 2 + (n - 3) * 36, cy });
    if (inZone(w)) w.home = { cx: w.cx, cy: w.cy };
    if (o.sleep) { w.sleeping = true; w.el.classList.add("sleeping"); } else loadFrame(w);
    emit("open", w);
    if (!o.noFocus) focusWin(w); else { applyZ(); enforceLive(); }
    updateDock();
    saveSoon();
    return w;
  }

  // A desktop tool drawn by the shell itself rather than an app page — see api.wm.registerNative.
  function openNative(key, o) {
    o = o || {};
    const spec = natives[key];
    if (!spec || !root) return null;
    const ex = wins.find(x => x.native === key);
    if (ex && !o.fresh) { if (!inZone(ex) || ex.mode !== "win") bringToZone(ex); focusWin(ex); return ex; }
    const zw = G.zr - G.zl, wh = G.bottom - G.top;
    const ww = o.w || Math.round(clamp(spec.w || zw * 0.82, 560, 1400));
    const hh = o.h || Math.round(clamp(spec.h || wh * 0.88, 380, 920));
    const w = createWin({ id: "native:" + key, name: spec.name, icon: spec.icon }, {
      native: key, w: ww, h: hh, cx: o.cx != null ? o.cx : G.W / 2,
      cy: o.cy != null ? o.cy : clamp(G.cy, G.top + hh / 2, Math.max(G.top + hh / 2, G.bottom - hh / 2)),
    });
    if (inZone(w)) w.home = { cx: w.cx, cy: w.cy };
    try { spec.render(w.body, w); } catch (e) { console.error("[desktop] native", key, e); }
    emit("open", w);
    if (!o.noFocus) focusWin(w); else applyZ();
    updateDock();
    saveSoon();
    return w;
  }

  // An app whose UI lives on its OWN host (embed:false — n8n and the like) opens as a window on that
  // host, framed as it is. Whether it shows depends on the app letting the console frame it
  // (X-Frame-Options / CSP frame-ancestors, set where the app is routed); the window always carries a
  // way out to a tab, and says so for a moment, so a refusal is never a mystery.
  function openExternal(spec, o) {
    o = o || {};
    if (!root || !spec || !/^https?:\/\//.test(String(spec.url || ""))) return null;
    const id = "ext:" + (spec.id || spec.url);
    const route = String(spec.route || "");
    const ex = wins.find(x => x.mid === id);
    if (ex && !o.fresh) {
      // A second link to the SAME app is a different SCREEN of it: the window is already open, so
      // what changes is the route it is framing (a work item, a project), not the window.
      if (route && route !== ex.ext.route) { ex.ext.route = route; if (!ex.sleeping) loadFrame(ex); }
      if (!inZone(ex) || ex.mode !== "win") bringToZone(ex);
      focusWin(ex);
      return ex;
    }
    const zw = G.zr - G.zl, wh = G.bottom - G.top;
    const ww = o.w || Math.round(clamp(zw * 0.82, 560, 1400));
    const hh = o.h || Math.round(clamp(wh * 0.88, 380, 920));
    const ext = { url: String(spec.url), route, name: String(spec.name || spec.id || spec.url), icon: spec.icon || "external",
                  remote: spec.remote || null, ask: spec.ask || null };
    const w = createWin({ id, name: ext.name, icon: ext.icon }, {
      ext, w: ww, h: hh, cx: o.cx != null ? o.cx : G.W / 2,
      cy: o.cy != null ? o.cy : clamp(G.cy, G.top + hh / 2, Math.max(G.top + hh / 2, G.bottom - hh / 2)),
    });
    w.el.classList.add("external");
    const out = h("button", "dk-tbtn", icon("external"));
    out.type = "button";
    out.title = "פתיחה בלשונית נפרדת";
    out.setAttribute("aria-label", "פתיחה בלשונית נפרדת");
    out.addEventListener("pointerdown", e => e.stopPropagation());
    out.addEventListener("click", e => { e.stopPropagation(); window.open(ext.url, "_blank", "noopener"); });
    w.el.querySelector(".dk-end").appendChild(out);
    if (!ext.ask) {                     // a host that is asked first never comes up empty unexplained
      const hint = h("div", "dk-exthint");
      hint.textContent = "אם החלון נשאר ריק, היישום אינו מאפשר הטמעה · אפשר לפתוח אותו בלשונית (הכפתור בכותרת, או בתפריט של שם היישום)";
      w.el.querySelector(".dk-body").appendChild(hint);
      setTimeout(() => hint.classList.add("gone"), 7000);
    }
    if (inZone(w)) w.home = { cx: w.cx, cy: w.cy };
    if (o.sleep) { w.sleeping = true; w.el.classList.add("sleeping"); } else loadFrame(w);
    if (!ext.ask && !ext.remote) guardFrame(w, !o.sleep);
    emit("open", w);
    if (!o.noFocus) focusWin(w); else { applyZ(); enforceLive(); }
    updateDock();
    saveSoon();
    return w;
  }

  // A WINDOW IS NEVER DEAD (#63). An app that forbids being framed (X-Frame-Options, CSP
  // frame-ancestors) used to leave this window empty with a 7-second hint. The app's own answer is
  // asked server-side (app.js frameVerdict); a refusal empties the frame and the window carries the
  // card whose button opens the app in a tab. When the answer is already known at the click — still
  // the person's gesture — the tab opens straight away as well.
  function guardFrame(w, gesture) {
    if (typeof frameVerdict !== "function") return;
    const show = v => {
      if (!wins.includes(w) || !v || v.verdict !== "refused") return;
      w.ext.refused = v;
      if (w.frame && w.frame.getAttribute("src")) aimFrame(w.frame, "about:blank");
      const hint = w.el.querySelector(".dk-exthint"); if (hint) hint.remove();
      const card = w.el.querySelector(".dk-ask") || w.el.querySelector(".dk-body").appendChild(h("div", "dk-ask"));
      card.innerHTML = externalNotice({ id: w.mid, name: w.ext.name, desc: "" }, w.ext.url, "refused", v.why || "");
    };
    const known = frameKnown(w.ext.url);
    if (known) { if (gesture) window.open(w.ext.url, "_blank", "noopener"); show(known); return; }
    frameVerdict(w.ext.url).then(show);
  }

  function closeWin(w) {
    emit("close", w);
    w.el.remove();
    wins = wins.filter(x => x !== w);
    order = order.filter(x => x !== w);
    if (focused === w) {
      focused = null;
      const next = order[order.length - 1];
      if (next) focusWin(next);
      else { updateBar(); history.replaceState(null, "", "#/"); }
    }
    updateDock();
    saveSoon();
  }

  function toggleMax(w) {
    w.dock = null;
    if (!w.max) {
      w.prev = { cx: w.cx, cy: w.cy, w: w.w, h: w.h };
      w.max = true;
      maxGeom(w);
    } else {
      const p = w.prev || {};
      w.max = false;
      w.cx = p.cx != null ? p.cx : G.W / 2;
      w.cy = p.cy != null ? p.cy : G.cy;
      w.w = p.w || Math.round(w.w * 0.8);
      w.h = p.h || Math.round(w.h * 0.8);
    }
    applyPos(w, true);
    setTitle(w, w.title, true);
    focusWin(w);
  }
  // "maximise" fills the focus zone — the periphery stays in view (S3) — but gives an app at least the width its own
  // desktop layout needs: APP_W, or the screen less 32px where the screen is narrower (1172 on the owner's 1204-wide
  // MacBook), taking from the flanks only that much, centred. A laptop's zone alone is ~63% of its screen (754px there,
  // 906px at 1440), and there INDOX's wide toolbar wrapped, a my-docs amount spilled its tile, and a press on a mail
  // row's subject landed on its hover actions (DGO-2156). The price, chosen on a laptop: while such a window is
  // maximized it covers the flanks' inner part (at 1204 nearly all of them) — their windows stay live beneath it and
  // come back into view when it is restored or they are raised. A wide screen's zone (≥ 1216px, from about 2250px up)
  // already holds APP_W, so there it is the zone, as before. The snap preview (snapCheck) uses the same frame.
  const maxW = () => Math.round(Math.max(G.zr - G.zl - 16, Math.min(G.W - 32, CFG.APP_W)));
  function maxGeom(w) {
    w.cx = G.W / 2;
    w.cy = (G.top + G.bottom) / 2;
    w.w = maxW();
    w.h = Math.round(G.bottom - G.top);
  }

  function bringToZone(w) {
    w.dock = null;
    const hm = w.home && w.home.cx >= G.zl && w.home.cx <= G.zr ? w.home : { cx: G.W / 2, cy: G.cy };
    w.cx = hm.cx;
    w.cy = hm.cy;
    applyPos(w, true);
  }

  function sleepWin(w) {
    if (w.sleeping || w.native) return;
    w.sleeping = true;
    w.el.classList.add("sleeping");
    w.offer = null;                       // …and is let go with it: a sleeping window frees its page
    try { aimFrame(w.frame, "about:blank"); } catch (e) { /* ignore */ }
  }
  function wake(w) {
    if (!w.sleeping) return;
    w.sleeping = false;
    w.el.classList.remove("sleeping");
    loadFrame(w);
  }
  // Every page a window shows is proxied by the console. Past the live budget the least-recently-used
  // windows sleep — title and route kept, page unloaded — until touched.
  // A window in a flank is there to be WATCHED — an agent's browser working beside the chat that
  // drives it, a widget with a count — so it is never the one put to sleep, however long since it was
  // focused. Sleep takes the zone's back windows and the icon shelf.
  function enforceLive() {
    const pages = () => wins.filter(x => !x.sleeping && !x.native);
    let live = pages();
    if (live.length <= prefs.live) return;
    const watched = x => !inZone(x) && x.mode !== "icon";
    const victims = live.filter(x => x !== focused && !watched(x)).sort((a, b) => a.lastFocus - b.lastFocus);
    while (live.length > prefs.live && victims.length) {
      sleepWin(victims.shift());
      live = pages();
    }
  }

  // ── moving, resizing, shaking ────────────────────────────────────────────────────────────
  function startMove(ev, w, fromWidget) {
    if (ev.button !== 0 || expose || compact) return;
    if (!fromWidget && ev.target.closest(".dk-l")) return;
    ev.preventDefault();
    const r = w.el.getBoundingClientRect(), isWin = w.mode === "win";
    drag = {
      kind: "move", w, widget: fromWidget, sx: ev.clientX, sy: ev.clientY, px: ev.clientX, py: ev.clientY,
      u: isWin ? clamp((ev.clientX - r.left) / r.width, 0, 1) : 0.5,
      v: isWin ? clamp((ev.clientY - r.top) / r.height, 0, 1) : 18 / w.h,
      moved: false, shift: ev.shiftKey, snap: null, raf: 0,
      dir: 0, ext: ev.clientX, rev: [], lastShake: 0, pid: ev.pointerId, cap: ev.currentTarget,
    };
    try { ev.currentTarget.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
    focusWin(w, { keepFocus: true });
  }

  function startResize(ev, w, dir) {
    if (ev.button !== 0 || expose || compact || !inZone(w)) return;
    ev.preventDefault();
    ev.stopPropagation();
    if (w.max) { w.max = false; w.el.classList.remove("maxed"); }
    drag = {
      kind: "size", w, dir, sx: ev.clientX, sy: ev.clientY, px: ev.clientX, py: ev.clientY, moved: true, raf: 0,
      r0: { l: w.cx - w.w / 2, t: w.cy - w.h / 2, r: w.cx + w.w / 2, b: w.cy + w.h / 2 }, pid: ev.pointerId, cap: ev.currentTarget,
    };
    try { ev.currentTarget.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
    root.classList.add("dragging");
    focusWin(w, { keepFocus: true });
  }

  // The window follows the pointer on every move (no frame of lag); only the rails, which are a
  // canvas redraw, are coalesced onto animation frames.
  function onMove(ev) {
    if (!drag) return;
    drag.px = ev.clientX;
    drag.py = ev.clientY;
    drag.shift = ev.shiftKey;
    if (drag.kind === "move") moveStep(); else sizeStep();
  }
  let fxRaf = 0;
  function requestFx() { if (!fxRaf) fxRaf = requestAnimationFrame(() => { fxRaf = 0; drawFx(); }); }

  function moveStep() {
    const d = drag, w = d.w;
    if (!d.moved) {
      if (Math.hypot(d.px - d.sx, d.py - d.sy) < 4) return;
      d.moved = true;
      w.dock = null;   // once grabbed, a parked window follows the curve again
      root.classList.add("dragging");
      if (w.max) { const p = w.prev || {}; w.max = false; w.w = p.w || Math.round(w.w * 0.75); w.h = p.h || Math.round(w.h * 0.8); }
    }
    // keep the grabbed point under the pointer while the scale changes under it: cx and the scale
    // at cx depend on each other, so settle them by fixed-point iteration (converges in a few steps)
    let cx = d.px - (d.u - 0.5) * w.w * scaleAt(d.px);
    for (let i = 0; i < 5; i++) cx = d.px - (d.u - 0.5) * w.w * scaleAt(cx);
    const s = scaleAt(cx);
    let cy = d.py - (d.v - 0.5) * w.h * s;
    if (modeFor(w, s) !== "win") { cx = d.px; cy = d.py; }
    else cy = Math.max(cy, G.top - 16 + (w.h * s) / 2);
    w.cx = clamp(cx, 4, G.W - 4);
    w.cy = clamp(cy, 20, G.H - 24);
    applyPos(w, false);
    shakeCheck(d);
    snapCheck(d);
    requestFx();
  }

  function sizeStep() {
    const d = drag, w = d.w, dx = d.px - d.sx, dy = d.py - d.sy;
    let l = d.r0.l, t = d.r0.t, r = d.r0.r, b = d.r0.b;
    if (d.dir.indexOf("e") >= 0) r += dx;
    if (d.dir.indexOf("w") >= 0) l += dx;
    if (d.dir.indexOf("s") >= 0) b += dy;
    if (d.dir.indexOf("n") >= 0) t += dy;
    if (r - l < CFG.MIN_W) { if (d.dir.indexOf("w") >= 0) l = r - CFG.MIN_W; else r = l + CFG.MIN_W; }
    if (b - t < CFG.MIN_H) { if (d.dir.indexOf("n") >= 0) t = b - CFG.MIN_H; else b = t + CFG.MIN_H; }
    t = Math.max(t, G.top - 16);
    const cx = (l + r) / 2;
    if (cx < G.zl || cx > G.zr) return;   // a resize never carries the centre out of the zone
    w.w = Math.round(r - l);
    w.h = Math.round(b - t);
    w.cx = cx;
    w.cy = (t + b) / 2;
    applyPos(w, false);
  }

  function onUp() {
    if (!drag) return;
    const d = drag, w = d.w;
    drag = null;
    try { if (d.cap) d.cap.releasePointerCapture(d.pid); } catch (e) { /* ignore */ }
    root.classList.remove("dragging");
    snapEl.style.display = "none";
    if (d.kind === "move") {
      if (!d.moved) {
        if (d.widget) widgetClick(w);
        else if (d.shift) stashWins([w], false);
      } else if (d.snap) {
        if (d.snap.max) { w.prev = { cx: w.cx, cy: w.cy, w: w.w, h: w.h }; w.max = true; maxGeom(w); }
        else { w.max = false; w.w = Math.round(d.snap.w); w.h = Math.round(d.snap.h); w.cx = d.snap.l + d.snap.w / 2; w.cy = d.snap.t + d.snap.h / 2; }
      } else if (!inZone(w)) {
        // released in a flank: it docks into that side's column, on the curve and fully on screen
        stashWins([w], false);
        drawFx();
        saveSoon();
        return;
      }
    }
    if (w.s >= 0.995 && !w.max) w.home = { cx: w.cx, cy: w.cy };
    applyPos(w, !!d.snap);
    if (d.kind === "size" || d.snap) setTitle(w, w.title, true);
    drawFx();
    saveSoon();
  }

  // S12: a window shaken while dragged sends every OTHER window to the flanks. Stateless on purpose,
  // as in the reference prototype — nothing is remembered; a window comes back by being dragged back.
  function shakeCheck(d) {
    const x = d.px, now = performance.now();
    if (d.dir === 0) { if (Math.abs(x - d.ext) >= CFG.SHAKE_TRAVEL) { d.dir = Math.sign(x - d.ext); d.ext = x; } return; }
    if ((x - d.ext) * d.dir > 0) { d.ext = x; return; }
    if (Math.abs(x - d.ext) < CFG.SHAKE_TRAVEL) return;
    d.rev.push({ t: now, x: d.ext });
    d.dir = -d.dir;
    d.ext = x;
    d.rev = d.rev.filter(r => now - r.t <= CFG.SHAKE_MS);
    if (d.rev.length < CFG.SHAKE_REV || now - d.lastShake < CFG.SHAKE_COOL) return;
    const xs = d.rev.map(r => r.x);
    if (Math.max.apply(null, xs) - Math.min.apply(null, xs) > CFG.SHAKE_SPREAD) return;
    d.lastShake = now;
    d.rev = [];
    stashWins(wins.filter(x2 => x2 !== d.w), true);
  }

  function snapCheck(d) {
    const w = d.w;
    if (!d.shift || !inZone(w)) { d.snap = null; snapEl.style.display = "none"; return; }
    const zw = G.zr - G.zl, hh = G.bottom - G.top, mw = maxW(), ml = (G.W - mw) / 2;
    let r = null;
    // the halves split the frame a maximized window fills: at the owner's 1204 a half is 582px, where a half of the zone
    // was 373 (under MIN_W); each half's centre stays inside the zone, so it is drawn at full size. On a wide screen the
    // frame IS the zone less 16px, and the halves are what they were.
    if (d.py < G.top + 24) r = { l: ml, t: G.top, w: mw, h: hh, max: true };
    else if (d.px < G.zl + zw * 0.2) r = { l: ml, t: G.top, w: mw / 2 - 4, h: hh };
    else if (d.px > G.zr - zw * 0.2) r = { l: ml + mw / 2 + 4, t: G.top, w: mw / 2 - 4, h: hh };
    d.snap = r;
    if (!r) { snapEl.style.display = "none"; return; }
    snapEl.style.display = "block";
    snapEl.style.left = r.l + "px";
    snapEl.style.top = r.t + "px";
    snapEl.style.width = r.w + "px";
    snapEl.style.height = r.h + "px";
  }

  function widgetClick(w) {
    if (w.mode === "widget" && w.widget && w.widget.action) {
      if (w.sleeping) wake(w);
      try { w.frame.contentWindow.postMessage({ type: "bina:widget-action", id: w.widget.action.id }, location.origin); } catch (e) { /* ignore */ }
    } else {
      bringToZone(w);
      focusWin(w);
    }
  }

  // ── the stash: two columns per flank, most recent inside ───────────────────────────────
  function stashWins(list, fromShake) {
    list = list.filter(Boolean);
    if (!list.length) return;
    const all = new Set(list);
    // windows already out in a flank join the re-pack of their side, so the columns stay tidy
    wins.forEach(x => { if (!inZone(x) && !(drag && drag.w === x)) all.add(x); });
    const L = [], R = [];
    let alt = 0;
    all.forEach(x => {
      if (x.max) { const p = x.prev || {}; x.max = false; x.w = p.w || x.w; x.h = p.h || x.h; }
      if (inZone(x)) x.home = { cx: x.cx, cy: x.cy };
      const side = Math.abs(x.cx - G.W / 2) < 2 ? (alt++ % 2 ? 1 : -1) : (x.cx < G.W / 2 ? -1 : 1);
      (side < 0 ? L : R).push(x);
    });
    packSide(L, -1);
    packSide(R, 1);
    if (fromShake) { flash = { t0: performance.now(), dur: 900 }; drawFx(); toast("ניעור · שאר החלונות נשלחו לצדדים"); }
    saveSoon();
  }

  // The centre x, on the curve, for a window docked in a flank: the innermost (largest) position whose
  // box is fully on screen and clears `lim` (the zone edge, or the inner column). Where no position
  // does both — a very wide window on a narrow flank — the on-screen one that overlaps `lim` least.
  // A scan, not a bisection: moving inward grows the box, so neither edge is monotone in general.
  function fitCx(w, side, lim, reserve) {
    const edge = side < 0 ? 8 + (reserve || 0) : G.W - 8 - (reserve || 0);
    let best = null, fallback = null;
    for (let i = 0; i <= 600; i++) {
      const cx = side < 0 ? edge + i * 2 : edge - i * 2;
      if (side < 0 ? cx > lim : cx < lim) break;
      const bw = boxOf(w, scaleAt(cx))[0];
      if (side < 0 ? cx - bw / 2 < edge : cx + bw / 2 > edge) continue;
      const gap = side < 0 ? lim - (cx + bw / 2) : (cx - bw / 2) - lim;
      if (gap >= 0) best = cx;
      else if (!fallback || gap > fallback.gap) fallback = { cx, gap };
    }
    if (best != null) return { cx: best, ok: true };
    return { cx: fallback ? fallback.cx : edge - side * 60, ok: false };
  }

  // One flank's stash. The most recent windows form a column of live windows on the curve (S8).
  // What does not fit goes to a second, outer column when the flank is wide enough to hold one —
  // an ultra-wide screen, as in the demo (S13) — or else to a shelf of icons at the foot of the
  // flank: on an ordinary screen the curve leaves room for one column of live windows, not two.
  function packSide(list, side) {
    if (!list.length) return;
    const GAP = 10, avail = G.bottom - G.top, zoneLim = side < 0 ? G.zl - GAP : G.zr + GAP;
    list.forEach(w => { w.dock = null; });
    list.sort((a, b) => b.lastFocus - a.lastFocus);
    const hOf = (w, lim, rsv) => boxOf(w, scaleAt(fitCx(w, side, lim, rsv).cx))[1];
    const split = rsv => {
      const inner = [], outer = [];
      let used = 0;
      for (const w of list) {
        const bh = hOf(w, zoneLim, rsv);
        if (!inner.length || used + bh <= avail) { inner.push(w); used += bh + GAP; } else outer.push(w);
      }
      return { inner, outer };
    };
    // within a column windows keep their vertical order; the stack starts at the top, as in the demo
    const stack = (col, lim, rsv) => {
      col.sort((a, b) => a.cy - b.cy);
      let y = G.top, wrap = 0, edge = side < 0 ? G.zl : G.zr;
      for (const w of col) {
        const cx = fitCx(w, side, lim, rsv).cx;
        const b = boxOf(w, scaleAt(cx));
        if (y + b[1] > G.bottom && y > G.top) { wrap++; y = G.top + wrap * 26; }
        w.cx = cx;
        w.cy = y + b[1] / 2;
        w.dock = "col";
        y += b[1] + GAP;
        edge = side < 0 ? Math.min(edge, cx - b[0] / 2) : Math.max(edge, cx + b[0] / 2);
        applyPos(w, true);
      }
      return edge;
    };
    const one = split(0);
    if (!one.outer.length) { stack(one.inner, zoneLim, 0); return; }
    // two columns: the inner one gives up a strip at the screen edge for the outer one
    const rsv = Math.max(WG_BOX.icon[0], Math.round(G.F * 0.3)) + GAP;
    const two = split(rsv);
    if (two.inner.every(w => fitCx(w, side, zoneLim, rsv).ok)) {
      // dry run of the inner column's outer edge, to see whether the outer column fits beside it
      let innerEdge = side < 0 ? G.zl : G.zr;
      two.inner.forEach(w => {
        const cx = fitCx(w, side, zoneLim, rsv).cx, bw = boxOf(w, scaleAt(cx))[0];
        innerEdge = side < 0 ? Math.min(innerEdge, cx - bw / 2) : Math.max(innerEdge, cx + bw / 2);
      });
      const outerLim = innerEdge + (side < 0 ? -GAP : GAP);
      if (two.outer.every(w => fitCx(w, side, outerLim, 0).ok)) {
        stack(two.inner, zoneLim, rsv);
        stack(two.outer, outerLim, 0);
        return;
      }
    }
    // a narrow flank: one column of live windows, and a shelf of icons under it for the rest
    const IW = WG_BOX.icon[0] + 8, IH = WG_BOX.icon[1] + 8;
    const perRow = Math.max(1, Math.floor((G.F - 16) / IW));
    const shelfH = n => (n ? Math.ceil(n / perRow) * IH : 0);
    let k = one.inner.length;
    const colH = n => list.slice(0, n).reduce((s, w) => s + hOf(w, zoneLim, 0) + GAP, 0);
    while (k > 1 && colH(k) + shelfH(list.length - k) > avail) k--;
    stack(list.slice(0, k), zoneLim, 0);
    list.slice(k).forEach((w, i) => {
      const row = Math.floor(i / perRow), col = i % perRow;
      w.dock = "icon";
      w.cx = side < 0 ? 8 + IW / 2 + col * IW : G.W - 8 - IW / 2 - col * IW;
      w.cy = G.bottom - IH / 2 - row * IH;
      applyPos(w, true);
    });
  }

  function gatherAll() {
    let i = 0;
    wins.forEach(w => {
      if (inZone(w) && w.mode === "win") return;
      const hm = w.home && w.home.cx >= G.zl && w.home.cx <= G.zr ? w.home : { cx: G.W / 2 + (i % 5 - 2) * 40, cy: G.cy + (i % 5 - 2) * 26 };
      i++;
      w.dock = null;
      w.cx = hm.cx;
      w.cy = hm.cy;
      applyPos(w, true);
    });
    saveSoon();
  }

  // ── Exposé (kept for contrast, S2): modal; pick one to leave ────────────────────────────
  function toggleExpose() { if (expose) exitExpose(null); else enterExpose(); }
  function enterExpose() {
    const list = order.slice();
    if (!list.length) return;
    closeMenu();
    expose = { active: true, labels: [] };
    root.classList.add("expose");
    const ax = 40, ay = G.top + 6, aw = G.W - 80, ah = G.bottom - G.top - 30, n = list.length;
    let best = null;
    for (let c = 1; c <= n; c++) {
      const r = Math.ceil(n / c), cw = aw / c, ch = ah / r;
      const sc = Math.min.apply(null, list.map(w => Math.min((cw - 30) / w.w, (ch - 50) / w.h, 1)));
      if (!best || sc > best.sc) best = { c, cw, ch, sc };
    }
    list.forEach((w, i) => {
      const r = Math.floor(i / best.c), c = i % best.c;
      const s = Math.min((best.cw - 30) / w.w, (best.ch - 50) / w.h, 1);
      const cx = ax + (c + 0.5) * best.cw, cy = ay + (r + 0.5) * best.ch - 12;
      if (w.mode !== "win") setMode(w, "win");
      const e = w.el;
      e.classList.add("anim");
      e.style.width = w.w + "px";
      e.style.height = w.h + "px";
      e.style.left = (cx - w.w / 2) + "px";
      e.style.top = (cy - w.h / 2) + "px";
      e.style.transform = "scale(" + s.toFixed(4) + ")";
      const lb = h("div", "dk-xl");
      lb.textContent = w.titleFull || w.mid;
      lb.style.left = cx + "px";
      lb.style.top = (cy + (w.h * s) / 2 + 8) + "px";
      layer.appendChild(lb);
      expose.labels.push(lb);
    });
  }
  function exitExpose(pick) {
    if (!expose) return;
    expose.labels.forEach(l => l.remove());
    expose = null;
    root.classList.remove("expose");
    wins.forEach(w => { w.mode = ""; applyPos(w, true); });
    if (pick) { if (!inZone(pick) || pick.mode !== "win") bringToZone(pick); focusWin(pick); }
  }

  // ── the demo's other levers ────────────────────────────────────────────────────────────
  function doubleWins() {
    const base = wins.slice();
    base.forEach(w => {
      const m = modById(w.mid);
      if (m) openWin(m, w.route, { w: w.w, h: w.h, cx: clamp(w.cx + 60, G.zl, G.zr), cy: clamp(w.cy + 40, G.top + 120, G.bottom - 120), noFocus: true });
    });
    toast("החלונות הוכפלו · נסו עכשיו ניעור");
  }
  function openAll() {
    const todo = modules().filter(m => !wins.some(w => w.mid === m.id));
    todo.forEach(m => openWin(m, "", { noFocus: true }));
    if (todo.length) toast("נפתחו " + one(todo.length, "יישום אחד", "יישומים"));
  }
  function closeAll() { wins.slice().forEach(closeWin); }
  // A FRESH DESK OPENS NOTHING BY ITSELF (DGO-2132). It used to open the registry's first three apps in windows —
  // whichever came first, on our offices another machine's admins-only agent — the same arbitrary first app the
  // phone's home replaced (DGO-2122). The address decides now: an app's address opens its window, and an address
  // that names none opens the home (route() → openHome).
  function resetDesk() {
    closeAll();
    try { localStorage.removeItem(K.layout); } catch (e) { /* ignore */ }
    const hm = typeof parseModuleHash === "function" ? parseModuleHash() : null;
    const m = hm && modById(hm[1]);
    if (m) openModule(m, hm[2] || ""); else openHome();
    toast("שולחן העבודה אופס");
  }
  function cycle(dir) {
    if (order.length < 2) return;
    const next = dir > 0 ? order[0] : order[order.length - 2];
    if (!inZone(next) || next.mode !== "win") bringToZone(next);
    focusWin(next);
  }

  // ── background: the tension grid, and the rails ─────────────────────────────────────────
  function sizeCanvas(c) {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    c.width = Math.round(G.W * dpr);
    c.height = Math.round(G.H * dpr);
    const x = c.getContext("2d");
    x.setTransform(dpr, 0, 0, dpr, 0, 0);
    return x;
  }
  // rows are pinched toward the middle in the flanks by the SAME curve that scales windows, so a
  // window pulled out shrinks exactly as fast as the space under it narrows
  function rowPath(x, y0, x0, x1) {
    const mid = G.H / 2, st = x1 > x0 ? 5 : -5;
    let first = true;
    for (let px = x0; st > 0 ? px <= x1 : px >= x1; px += st) {
      const y = mid + (y0 - mid) * scaleAt(px);
      if (first) { x.moveTo(px, y); first = false; } else x.lineTo(px, y);
    }
  }
  // The desk is drawn in the palette's colours, read where they are written (the theme block, through
  // the stage's element): the sky where the work is, paling toward the flanks as a sky does toward
  // the horizon, and its lines in the sky's own deep step. No colour is named in this file.
  const tok = n => getComputedStyle(root).getPropertyValue("--" + n).trim();
  const tint = (n, a) => { const v = parseInt(tok(n).slice(1), 16); return "rgba(" + (v >> 16) + "," + (v >> 8 & 255) + "," + (v & 255) + "," + a + ")"; };
  function drawBg() {
    const x = sizeCanvas(cvBg), W = G.W, H = G.H, mid = H / 2, step = CFG.GRID;
    sizeCanvas(cvFx);
    x.clearRect(0, 0, W, H);
    root.classList.toggle("wall", prefs.bg === "wallpaper");
    if (prefs.bg === "wallpaper") return;
    const g = x.createLinearGradient(0, 0, W, 0), desk = tok("desk"), far = tok("sky-line");
    g.addColorStop(0, far);
    g.addColorStop(G.zl / W, desk);
    g.addColorStop(G.zr / W, desk);
    g.addColorStop(1, far);
    x.fillStyle = g;
    x.fillRect(0, 0, W, H);
    [[0, H * 0.55], [H, H * 0.5]].forEach(p => {
      const rg = x.createRadialGradient(W / 2, p[0], 0, W / 2, p[0], p[1]);
      rg.addColorStop(0, tint("sky-line", 0.45));
      rg.addColorStop(1, tint("sky-line", 0));
      x.fillStyle = rg;
      x.fillRect(0, 0, W, H);
    });
    x.lineWidth = 1;
    x.strokeStyle = tint("sky-d", 0.16);
    // enough rows that, pinched at the edge, they still fill the height
    const R = Math.ceil(mid / step / CFG.S_MIN) + 1;
    x.beginPath();
    for (let r = -R; r <= R; r++) {
      const y0 = mid + r * step;
      if (Math.abs(y0 - mid) <= mid + step) { x.moveTo(G.zl, y0); x.lineTo(G.zr, y0); }
      rowPath(x, y0, G.zl, 0);
      rowPath(x, y0, G.zr, W);
    }
    x.stroke();
    const cols = [];
    for (let px = W / 2; px <= G.zr; px += step) cols.push(px);
    for (let px = W / 2 - step; px >= G.zl; px -= step) cols.push(px);
    let px = Math.max.apply(null, cols);
    while (px < W) { px += step * scaleAt(px); cols.push(px); }
    px = Math.min.apply(null, cols);
    while (px > 0) { px -= step * scaleAt(px); cols.push(px); }
    x.beginPath();
    cols.forEach(c => { x.moveTo(c, 0); x.lineTo(c, H); });
    x.stroke();
  }
  function drawFx() {
    if (!cvFx) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1), x = cvFx.getContext("2d"), W = G.W, H = G.H;
    x.setTransform(dpr, 0, 0, dpr, 0, 0);
    x.clearRect(0, 0, W, H);
    if (!prefs.rails || prefs.bg === "wallpaper") return;
    let sides = [], band = null, alpha = 1, glow = null, from = null;
    if (drag && drag.kind === "move" && drag.moved) {
      const w = drag.w, b = boxOf(w, w.s);
      band = [w.cy - b[1] / 2, w.cy + b[1] / 2];
      sides = w.cx < G.zl ? [-1] : w.cx > G.zr ? [1] : [-1, 1];
      glow = [w.cx, w.cy];
      from = { "-1": Math.min(G.zl, w.cx - b[0] / 2), "1": Math.max(G.zr, w.cx + b[0] / 2) };
    } else if (flash) {
      const t = (performance.now() - flash.t0) / flash.dur;
      if (t >= 1) { flash = null; return; }
      alpha = 1 - t;
      sides = [-1, 1];
      band = [G.top, G.bottom];
      requestAnimationFrame(drawFx);
    } else return;
    const mid = H / 2, step = CFG.GRID, lo = tint("sky-d", (0.25 * alpha).toFixed(3)), hi = tint("sky-d", (0.95 * alpha).toFixed(3));
    x.lineWidth = 1.6;
    x.shadowBlur = 10;
    x.shadowColor = hi;
    for (let r = -Math.ceil(mid / step); r <= Math.ceil(mid / step); r++) {
      const y0 = mid + r * step;
      if (y0 < band[0] - 2 || y0 > band[1] + 2) continue;
      sides.forEach(sd => {
        const x0 = sd < 0 ? G.zl : G.zr, x1 = sd < 0 ? 0 : W;
        const gr = x.createLinearGradient(x0, 0, x1, 0);
        gr.addColorStop(0, lo);
        gr.addColorStop(1, hi);
        x.strokeStyle = gr;
        x.beginPath();
        if (from && from[String(sd)] !== x0) { x.moveTo(from[String(sd)], y0); x.lineTo(x0, y0); }
        rowPath(x, y0, x0, x1);
        x.stroke();
      });
    }
    if (glow) {
      x.shadowBlur = 0;
      const rg = x.createRadialGradient(glow[0], glow[1], 0, glow[0], glow[1], 280);
      rg.addColorStop(0, tint("sky-line", 0.5));
      rg.addColorStop(1, tint("sky-line", 0));
      x.fillStyle = rg;
      x.fillRect(0, 0, W, H);
    }
  }

  // ── menu bar ────────────────────────────────────────────────────────────────────────────
  function buildBar() {
    // The mark has one owner, index.html's #brandMark (a template, stamped by G27 — the side rail that carried it went
    // with DGO-2132); the bar reuses its SVG. A template's content is not in the document: read it there.
    const markT = document.getElementById("brandMark");
    const mark = markT && markT.content ? markT.content.querySelector("svg") : null;
    bar.innerHTML =
      '<button class="dk-logo" data-menu="sys" aria-label="תפריט הלשכה">' + (mark ? mark.outerHTML : "ל") + '</button>' +
      '<button class="dk-appname" data-menu="app"></button>' +
      '<button data-menu="win">חלון</button><button data-menu="view">תצוגה</button><button data-menu="help">עזרה</button>' +
      '<span class="dk-grow"></span>' +
      '<button class="dk-srch" data-act="palette" title="חיפוש (Ctrl K)">' + SEARCH_SVG + '<span>חיפוש</span></button>' +
      '<span class="dk-clock" aria-live="off"></span>' +
      // THE ACCOUNT, WHERE EVERY OTHER BAR KEEPS IT (DGO-1892, and bs114: «ואפשרות התנתקות»): the person's
      // initial in a circle at the bar's last slot, opening the SAME menu the phone's bar opens — who is signed
      // in, «הגדרות החשבון», «חברי הלשכה» for the office's admins, and «התנתקות» (app.js meMenu). Until now the
      // desk's bar carried no account at all, so on a computer the way out lived only inside the office's mark
      // menu — one press further, and a disabled row when /api/signout answers nothing.
      '<button class="dk-me" data-act="account" type="button" aria-label="' +
      (window.t ? window.t("החשבון שלך", "Your account") : "החשבון שלך") +       // DGO-3868: EXW's desk read it in Hebrew
      '" aria-haspopup="menu" aria-expanded="false"></button>';
    bar.addEventListener("click", ev => {
      const b = ev.target.closest("button");
      if (!b) return;
      if (b.dataset.act === "account") {
        closeMenu();
        if (window.BinaMe) window.BinaMe.open(b);
        return;
      }
      if (b.dataset.act === "palette") {
        closeMenu();
        if (offerOf(focused)) postTo(focused, "bina:find");   // a compact desk: the bar's search IS the app's
        else if (typeof openPalette === "function") openPalette();
        return;
      }
      if (b.dataset.menu) { if (menuName === b.dataset.menu) closeMenu(); else openMenu(b.dataset.menu, b); }
    });
    bar.addEventListener("mouseover", ev => {
      const b = ev.target.closest("[data-menu]");
      if (b && menuEl && menuName !== b.dataset.menu) openMenu(b.dataset.menu, b);
    });
    tickClock();
    updateBar();
    // what changes an item's width without a resize: the focused app's name, the account chip (drawn
    // late, after its service answers), the search's word (an app's own, in compact)
    if (window.ResizeObserver) {
      barRO = new ResizeObserver(() => fitBar());
      bar.querySelectorAll(".dk-appname,.dk-srch").forEach(el => barRO.observe(el));
    }
  }
  function applyBarGeom(full) {
    // a compact desk is one screen: its bar runs the full width, never the focus zone's pill
    const pill = prefs.pill && !full && !compact;
    bar.classList.toggle("pill", pill);
    const at = barEdges(pill);
    bar.style.left = at.left + "px";
    bar.style.right = at.right + "px";
    fitBar();
    if (window.BinaWco) BinaWco.ink();      // the window's buttons take the ink of the bar under them (glass or sky)
  }
  // Where the bar stands: the focus zone's pill, or the full width — and, in the Digital Office app, never under the
  // window's own buttons, at whichever edge they are (wco.js, DGO-3149)
  // The pill keeps clear of them by where it stands; the full-width bar runs under them — one ground with the window's
  // top, as in Claude — and keeps its items clear by its padding (desktop.css `.wco .dk-bar:not(.pill)`, which barNeed
  // counts).
  function barEdges(pill) {
    if (!pill) return { left: 0, right: 0 };
    const c = window.BinaWco ? BinaWco.rect() : null;
    return { left: Math.max(G.zl, c ? c.left : 0), right: Math.max(G.W - G.zr, c ? c.right : 0) };
  }
  function onWco() { if (bar && G) applyBarGeom(); }

  // ── the bar fits the room it has (DGO-1637) ────────────────────────────────────────────
  // «התפריט … נחתך באמצע ברגע שהמסך צר מדי, זה באג» (MEET-28, 44:43). The bar is one row of items
  // whose widths are their words, and a row wider than its room is cut — at a narrow window, in the
  // focus zone's pill, at a large zoom, with a long account name. So the ROOM decides what the row
  // carries, in a fixed order of what steps aside first: the clock; then the window/view/help menus,
  // which move into the office's mark menu (nothing is lost, it is one press further); then the
  // search's word (its glass stays). The app's name
  // is the one item that may shorten, so the row fits at every width. Measured on the bar's own items
  // after each step — never a breakpoint, because the words, the account and the zoom decide.
  const FOLDS = ["f-clock", "f-menus", "f-srch"];
  let barRO = null;
  // the width the bar is GOING to have: its pill transition may still be running, so not its box
  const barRoom = () => { const at = barEdges(bar.classList.contains("pill")); return G.W - at.left - at.right; };
  function barNeed() {
    const cs = getComputedStyle(bar), px = v => parseFloat(v) || 0;
    let need = px(cs.paddingLeft) + px(cs.paddingRight) + px(cs.borderLeftWidth) + px(cs.borderRightWidth), n = 0;
    for (const el of bar.children) {
      if (getComputedStyle(el).display === "none") continue;
      n++;                              // every item shown is a gap, the spacer included (it is a flex item)
      if (el.classList.contains("dk-grow")) continue;
      const ms = getComputedStyle(el);
      // the app's name is measured whole: it is the item that shortens, so its box may already be short
      need += (el.classList.contains("dk-appname") ? el.scrollWidth : el.offsetWidth) + px(ms.marginLeft) + px(ms.marginRight);
    }
    return need + Math.max(0, n - 1) * px(cs.columnGap);
  }
  function fitBar() {
    if (!bar || !G) return;
    FOLDS.forEach(c => bar.classList.remove(c));
    const room = barRoom();
    for (const c of FOLDS) {
      if (barNeed() <= room) break;
      bar.classList.add(c);
    }
  }
  function updateBar() {
    if (!bar) return;
    const n = bar.querySelector(".dk-appname");
    // For a remote app the bar names the OFFICE as well: the bar is the one place that says what the
    // focused window IS, and "עזריה" is two different windows on two different machines. The
    // office's MARK rides on that second half (flt-004) — the animal beside its name, the hue on the
    // name itself — so the answer is in the bar itself and not only in a tooltip.
    const r = focused ? remoteOfWin(focused) : null;
    if (n) n.innerHTML = escH(focused ? metaOf(focused).name : "הלשכה הדיגיטלית") + (!r ? ""
      : ` · <span class="dk-office"${r.hue ? ` data-office-hue="${escH(r.hue)}"` : ""}>` +
        (r.animal ? `<span class="office-animal">${icon(r.animal)}</span>` : "") +
        escH(r.label) + (r.off ? " (אין חיבור כרגע)" : "") + "</span>");
    syncBarSearch();
    // the account's circle (buildBar), filled from the shell's own answer about who is signed in — repainted
    // here because the desk builds its bar before /api/me has answered, and again if the person changes
    const me = bar.querySelector(".dk-me");
    if (me) me.textContent = window.BinaMe ? window.BinaMe.initial() : "?";
    // (an app's account chip stood here, following focus: an app's accounts are its own screen's — DGO-1624)
  }
  function tickClock() {
    const c = bar && bar.querySelector(".dk-clock");
    if (!c) return;
    try {
      c.textContent = new Intl.DateTimeFormat("he-IL", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date());
    } catch (e) { c.textContent = new Date().toLocaleTimeString(); }
  }
  function winLabel(w) { return w.titleFull || metaOf(w).name; }
  function menuItems(name) {
    const f = focused, fm = f && !f.native ? modById(f.mid) : null;
    // the menus the bar had no room for (fitBar) open from here, at the mark
    const folded = bar && bar.classList.contains("f-menus") ? bar.querySelector(".dk-logo") : null;
    if (name === "sys") return (folded ? [
      { label: "חלון", kbd: "‹", act: () => openMenu("win", folded) },
      { label: "תצוגה", kbd: "‹", act: () => openMenu("view", folded) },
      { label: "עזרה", kbd: "‹", act: () => openMenu("help", folded) },
      "-",
    ] : []).concat([
      { label: "הגדרות מסוף…", act: openSettings },
      { label: "קיצורי מקלדת", kbd: "?", act: () => toggleHelp(true) },
      "-",
      // (no «חזרה לתצוגה הרגילה»: the desk IS the computer's console since DGO-2132 — there is no other view to go to)
      // the way out (DGO-1621): the office's own sign-out, as the phone's account menu offers it — read once
      // by the shell at boot (app.js signoutUrl). The row reads what the shell KNOWS NOW (BinaMe.signout), not the
      // bare SIGNOUT binding: that one is null while the boot's read is in flight, and reading it here made this
      // row `disabled: true` on a computer that merely pressed within the first round-trip (DGO-2992). An office
      // with none here still shows it disabled — and a press before the answer arrives FINISHES the boot's read
      // instead of offering nothing (the shell has already asked; this joins it, no second request).
      (() => {
        const u = window.BinaMe && window.BinaMe.signout ? window.BinaMe.signout() : null;
        const leave = () => { location.href = u + (u.includes("?") ? "&" : "?") + "rd=" + encodeURIComponent(location.origin + "/"); };
        return u === null
          ? { label: "התנתקות…", disabled: true,
              act: () => { window.BinaMe.ask().then((v) => { if (v) { location.href = v + (v.includes("?") ? "&" : "?") + "rd=" + encodeURIComponent(location.origin + "/"); } }); } }
          : { label: "התנתקות", disabled: !u, act: leave };
      })(),
      // C1 — the build, visible: "is this the version with the fix?" is answered here on a computer (app.js reads it
      // once at boot, STAMP), as the phone's account menu answers it. Words, not a control.
      ...(typeof STAMP === "object" && STAMP && STAMP.version
        ? ["-", { label: "digital-office " + STAMP.version, disabled: true }] : []),
    ]);
    if (name === "app") return [
      { label: fm ? "חלון נוסף של " + fm.name : "חלון נוסף", disabled: !fm, act: () => openWin(fm, f.route) },
      // a compact desk draws no window title bar, and an app on its own host keeps its way out here
      ...(f && f.ext ? [{ label: "פתיחה בלשונית נפרדת", act: () => window.open(f.ext.url, "_blank", "noopener") }] : []),
      { label: "טעינה מחדש", disabled: !f, act: () => { if (f.sleeping) wake(f); else loadFrame(f); } },
      { label: "שליחה לצד", disabled: !f, act: () => stashWins([f], false) },
      { label: "הגדלה / שחזור", disabled: !f, act: () => toggleMax(f) },
      { label: "סגירת החלון", disabled: !f, act: () => closeWin(f) },
    ];
    if (name === "win") {
      const list = order.slice().reverse().map(w => ({ label: winLabel(w), chk: w === focused, act: () => { if (!inZone(w) || w.mode !== "win") bringToZone(w); focusWin(w); } }));
      return [
        { label: "ניעור: כל השאר לצדדים", kbd: "S", disabled: !f, act: () => stashWins(wins.filter(x => x !== focused), true) },
        { label: "החזרת הכל למרכז", act: gatherAll },
        { label: "כל החלונות", kbd: "E", act: toggleExpose },
        { label: "זיכרון: סיפור, עוגנים וציר זמן", kbd: "M", disabled: !natives.memory, act: () => openNative("memory") },
        "-",
        { label: "פתיחת כל היישומים", act: openAll },
        { label: "הכפלת החלונות (הדגמה)", kbd: "D", act: doubleWins },
        { label: "איפוס שולחן העבודה", kbd: "4", act: resetDesk },
        { label: "סגירת כל החלונות", disabled: !wins.length, act: closeAll },
      ].concat(list.length ? ["-"].concat(list) : []);
    }
    if (name === "view") return [
      { label: "רקע רשת מתיחה", kbd: "G", chk: prefs.bg === "grid", act: () => setPref("bg", prefs.bg === "grid" ? "wallpaper" : "grid") },
      { label: "תפריט עליון ממורכז", kbd: "1", chk: prefs.pill, act: () => setPref("pill", !prefs.pill) },
      { label: "מסילות אור בגרירה", chk: prefs.rails, act: () => setPref("rails", !prefs.rails) },
      { label: "כיפוף בצדדים (ניסוי שנדחה)", kbd: "0", chk: prefs.morph, act: () => setPref("morph", !prefs.morph) },
    ];
    return [
      { label: "קיצורי מקלדת", kbd: "?", act: () => toggleHelp(true) },
      { label: "הגדרות שולחן העבודה", act: openSettings },
    ];
  }
  function openMenu(name, btn) {
    closeMenu();
    const items = menuItems(name);
    menuEl = h("div", "dk-menu");
    menuEl.setAttribute("role", "menu");
    items.forEach(it => {
      if (it === "-") { menuEl.appendChild(h("hr")); return; }
      const b = h("button", "", '<span class="lbl">' + (it.chk != null ? '<span class="chk' + (it.chk ? " on" : "") + '"></span>' : "") +
        "<span></span></span>" + (it.kbd ? "<kbd>" + escH(it.kbd) + "</kbd>" : ""));
      b.querySelector(".lbl span:last-child").textContent = it.label;
      b.setAttribute("role", "menuitem");
      if (it.disabled) b.disabled = true;
      b.addEventListener("click", ev => { ev.stopPropagation(); closeMenu(); it.act(); });
      menuEl.appendChild(b);
    });
    root.appendChild(menuEl);
    const r = btn.getBoundingClientRect();
    const mw = menuEl.offsetWidth;
    menuEl.style.top = (r.bottom + 6) + "px";
    // the screen's width, not the desk's: a compact desk keeps the width it had (G) for its windows
    menuEl.style.left = clamp(r.right - mw, 6, window.innerWidth - mw - 6) + "px";
    menuName = name;
    btn.classList.add("open");
  }
  function closeMenu() {
    if (menuEl) menuEl.remove();
    menuEl = null;
    menuName = "";
    if (bar) bar.querySelectorAll("button.open").forEach(b => b.classList.remove("open"));
  }
  // the sign-out answer landed while the office's mark menu stood open (DGO-2992): draw that menu again from what
  // is known now, so its row stops saying «…» — app.js calls this from its one read's own resolution.
  function repaintSysMenu() {
    if (menuName !== "sys" || !bar) return;
    const b = bar.querySelector('[data-menu="sys"]');
    if (b) openMenu("sys", b);
  }
  window.BinaDeskMenu = { repaintSys: repaintSysMenu };
  function openSettings() {
    const m = modById("settings");
    if (m) openModule(m, "");
  }

  // ── dock ────────────────────────────────────────────────────────────────────────────────
  // WHY THE DOCK IS BUDGETED (context/private/docs/console-dock-capacity-design.md): one 46px tile per
  // (app × machine) in an uncapped row made the dock's WIDTH a function of how many apps exist —
  // 2189px of content against a pill capped at `100vw - 40px`, hard-clipped, which at the owner's
  // own width left 17 of 40 tiles unreachable by pointer while the desktop's rail was hidden.
  //
  // The answer is the one `platform-navigation-design.md` §3.14 already chose for the rail: how many
  // destinations are visible is a function of the VIEWPORT, never of the estate. The arithmetic is
  // `static/dock-budget.js` (pure, unit-tested by `platform-base/console/test_dock_budget.mjs`); this
  // code spends it — the tiles that fit are drawn, and everything else lives behind ONE overflow door
  // in the last slot, which opens the grouped launcher grid with a filter. Geometry stops depending
  // on N, so no install can move or clip a tile, and nothing is ever unreachable.
  function dockBudget() {
    const B = window.BinaDockBudget || {};
    const L = B.DOCK || { tile: 46, gap: 8, pad: 20, sep: 5, min: 3 };
    const keys = Object.keys(natives);
    const groups = dockGroups(modules());     // one entry per KIND, the copies live in its stack
    const apps = groups;
    const fixed = keys.length + 2;            // «בית» + the desk's own tools + «כל החלונות»
    const budget = (B.resolveDock || (() => ({ slots: apps.length + fixed + 1, showMore: false })))({
      available: Math.max(0, window.innerWidth - 40), count: apps.length + fixed,
      tile: L.tile, gap: L.gap, pad: L.pad, sep: L.sep, min: L.min,
    });
    // The door takes the LAST slot, and the desk's own tools never go behind it: what is left for app
    // tiles is slots − fixed − 1 (`dockRoom` never returns fewer than one, and below CFG.MIN_WIDTH the
    // compact shell takes over, so this cannot degenerate into "a dock with no apps").
    const room = budget.showMore
      ? (B.dockRoom ? B.dockRoom(budget, budget.slots, fixed) : Math.max(1, budget.slots - fixed - 1))
      : apps.length;
    // `all` is every KIND, shown or behind: what the next build compares against to know which one
    // just arrived (DGO-1427). `shown`/`behind` were previously app entries and are now group entries.
    return { L: L, budget: budget, shown: apps.slice(0, room), behind: apps.slice(room), keys: keys,
             all: apps };
  }

  // ── THE DOCK GROUPS (the owner, msg 337, DGO-1426) ─────────────────────────────────────────────
  // One tile per KIND of app, not per (app × office). An office that links three others showed «בינה»
  // four times, «טלגרם» twice, «מחשבים» twice — the row was a list of installations, which is the
  // estate's shape and not a person's. The kinds a person uses sit side by side; the copies live one
  // hover away, this office's own first, and everything opens what a click always opened.
  const USAGE_KEY = "bina.dock.usage";

  function kindOf(m) {                          // «bina.hp-laptop» and «bina» are one kind: bina
    return String((m && (m.alias || m.id)) || "").split(".")[0] || "";
  }

  function dockUsage() {
    try { return JSON.parse(localStorage.getItem(USAGE_KEY) || "{}") || {}; } catch (e) { return {}; }
  }

  function noteUse(m) {                         // the count behind "most used first", nothing else
    const k = kindOf(m);
    if (!k) return;
    const u = dockUsage();
    u[k] = (u[k] || 0) + 1;
    try { localStorage.setItem(USAGE_KEY, JSON.stringify(u)); } catch (e) {}
  }

  function dockGroups(apps) {
    const by = new Map();
    for (const m of apps) {
      const k = kindOf(m);
      if (!by.has(k)) by.set(k, []);
      by.get(k).push(m);
    }
    const usage = dockUsage();
    const groups = [];
    for (const [kind, items] of by) {
      // this office's own copy first: a click on the tile must open the one that always answers, and
      // "closest" is exactly the meaning of a non-remote entry here.
      items.sort((a, b) => (remoteInfo(a) ? 1 : 0) - (remoteInfo(b) ? 1 : 0));
      groups.push({ kind: kind, items: items, primary: items[0], uses: usage[kind] || 0 });
    }
    // Most used first, and the sort is stable: an untouched office keeps the registry's own order.
    return groups.sort((a, b) => b.uses - a.uses);
  }

  let seenKinds = null;                         // what was on the row at the previous build

  function stackPanel(g) {
    // The copies of one kind, above the tile, the way macOS opens a stack. Only drawn when there is
    // more than one — a single copy needs no menu, and the tile already says its name on hover.
    if (g.items.length < 2) return null;
    const box = h("div", "dk-stack");
    box.setAttribute("role", "menu");
    g.items.forEach((m, i) => {
      const r = remoteInfo(m);
      const b = h("button", "dk-stack-i" + (i === 0 ? " is-own" : ""),
        icon(m.icon) + '<span class="dk-stack-t"></span><span class="dk-stack-o"></span>');
      b.querySelector(".dk-stack-t").textContent = m.name || m.id;
      b.querySelector(".dk-stack-o").textContent = r ? r.label : "הלשכה הזאת";
      if (r && r.hue) b.dataset.officeHue = r.hue;
      b.setAttribute("aria-label", (m.name || m.id) + " — " + (r ? r.label : "הלשכה הזאת"));
      b.addEventListener("click", ev => {
        ev.stopPropagation();
        const mm = modById(m.id);
        if (mm) openModule(mm, "");
      });
      box.appendChild(b);
    });
    return box;
  }

  function groupTile(g) {
    // The tile keeps every mark it had (colour, remote bracket, running dot) — it is the PRIMARY copy
    // that carries them, and the stack says which copy is which.
    const m = g.primary;
    const b = h("button", "dk-ic " + colorFor(m.id) + remoteCls(m), icon(m.icon) + '<span class="tip"></span>');
    b.querySelector(".tip").textContent = g.items.length > 1
      ? (m.name || "") + " · " + one(g.items.length, "עותק אחד", "עותקים")
      : remoteTip(m);
    const r = remoteInfo(m);
    if (r && r.hue) b.dataset.officeHue = r.hue;
    b.dataset.mid = m.id;
    b.dataset.kind = g.kind;
    b.setAttribute("aria-label", b.querySelector(".tip").textContent);
    b.addEventListener("click", ev => {
      const mm = modById(m.id);
      if (!mm) return;
      if (ev.ctrlKey || ev.metaKey || ev.shiftKey) openWin(mm, ""); else openModule(mm, "");
    });
    const slot = h("div", "dk-slot");
    slot.dataset.kind = g.kind;
    if (g.items.length > 1) {
      const n = h("span", "dk-n num");
      n.textContent = String(g.items.length);
      slot.appendChild(n);
    }
    slot.appendChild(b);
    const panel = stackPanel(g);
    if (panel) {
      // A stack that opens past the window's edge is half a menu: the row's last slots sit against the
      // screen, so the panel is nudged back inside before it is ever shown (measured 2026-11-05: the
      // first tile's stack ran off the right edge). Measured, not guessed — once per hover.
      slot.addEventListener("mouseenter", () => {
        panel.style.setProperty("--stack-dx", "0px");
        const r = panel.getBoundingClientRect();
        const pad = 12;
        let dx = 0;
        if (r.right > window.innerWidth - pad) dx = (window.innerWidth - pad) - r.right;
        else if (r.left < pad) dx = pad - r.left;
        if (dx) panel.style.setProperty("--stack-dx", Math.round(dx) + "px");
      });
      slot.appendChild(panel);
    }
    return slot;
  }

  function appTile(m) {
    // A remote app (one that runs on a LINKED office — the shell's remoteInfo, resolved at call time
    // like everything else borrowed from app.js) sits in the dock beside the local ones, with the
    // same corner mark the rail gives it and its office's name in the tooltip. Two tiles for one
    // alias is the normal case, so the mark and the tip are what tell a person which of the two opens
    // the other machine.
    const b = h("button", "dk-ic " + colorFor(m.id) + remoteCls(m),
      icon(m.icon) + '<span class="tip"></span>');
    b.querySelector(".tip").textContent = remoteTip(m);
    // …and WHICH other machine, in the office's own colour (flt-004): the dock's bracket above is the
    // "not this machine" mark every surface gives a remote app, and this is the half that names it.
    const r = remoteInfo(m);
    if (r && r.hue) b.dataset.officeHue = r.hue;
    b.dataset.mid = m.id;
    b.setAttribute("aria-label", remoteTip(m));
    b.addEventListener("click", ev => {
      const mm = modById(m.id);
      if (!mm) return;
      if (ev.ctrlKey || ev.metaKey || ev.shiftKey) openWin(mm, ""); else openModule(mm, "");
    });
    return b;
  }

  function moreTile(behind) {
    // One door, always in the same place (last child — leftmost in RTL) and always the same size, and
    // it says how many apps are behind it. Its glyph is its own: it first wore the all-windows one,
    // and the two sat side by side as the same grey tile twice, told apart by a count badge
    // (hp-laptop, 2026-10-06). Three dots is what "there is more behind this" looks like everywhere.
    const b = h("button", "dk-ic dk-c6 dk-more-ic",
      icon("more") + '<span class="tip"></span><span class="dk-more-n num"></span>');
    b.querySelector(".tip").textContent = "עוד " + one(behind.length, "יישום אחד", "יישומים");
    b.querySelector(".dk-more-n").textContent = String(behind.length);
    b.setAttribute("aria-label", "עוד " + one(behind.length, "יישום אחד", "יישומים") + " — כל היישומים");
    b.setAttribute("aria-haspopup", "dialog");
    b.addEventListener("click", () => openHome(null, b));
    return b;
  }

  // ── THE HOME (DGO-2122 · DGO-2132) ─────────────────────────────────────────────────────────────────────────────
  // «בית» on a computer: every app of the office in the home's seven groups, one tile per KIND, and the machines and
  // offices this office links — the SAME model and the same tiles as the phone's home (app.js homeBody, officePage),
  // drawn over the desk, so the two cannot drift. A linked office's card opens that office's own page in place (every
  // app it gives this office, the copies the home folds into one tile), and «כל היישומים» comes back from it. It
  // opens from the dock's first tile, from the door at the dock's end when apps are behind it, from an address that
  // names no app (route()) and from an office's address (`#/o/<office>`); Escape or a press beside it closes it.
  // Search filters in place: a kind stays when any of its copies answers the shell's one matcher (app.js
  // moduleMatches), an office when its name does — and the apps this console does not frame join the result (EXF-107:
  // an app whose screen lives only on its own host has no module; app.js otherApps reads app-management's list, and
  // they open the way ⌘K opens them, app.js openOutside).
  let homeRedraw = null;                  // the open home's own drawing: a new registry redraws it (refresh)
  let homeFrom = null;                    // the dock's tile that opened it: dismissed, the focus goes back there
  function openHome(office, opener) {
    if (!root) return;
    closeHome();
    homeFrom = opener || null;
    let at = office || null;              // null: every app; an office's id: that office's page
    let others = [];
    const ov = h("div", "dk-more dk-home");
    ov.setAttribute("role", "dialog");
    ov.setAttribute("aria-modal", "true");
    ov.setAttribute("aria-label", "בית — כל היישומים");
    const box = h("div", "dk-more-box");
    const head = h("div", "dk-more-head");
    const q = h("input", "dk-more-q");
    q.type = "search";
    q.placeholder = "חיפוש יישום או לשכה…";
    q.setAttribute("aria-label", "חיפוש יישום או לשכה");
    const list = h("div", "dk-more-list");
    const draw = () => {
      const { kinds, offices } = homeModel();
      const typed = q.value;
      const o = at ? offices.find(x => x.id === at) : null;
      if (at && !o) at = null;            // an office that is not linked (any more): every app
      if (o) {
        head.innerHTML = `<button type="button" class="btn ghost sm dk-home-back" title="חזרה לכל היישומים">` +
          `${icon("back")}<span>כל היישומים</span></button>`;
        list.innerHTML = officePage(o, o.mods.filter(m => moduleMatches(m, typed)));
      } else {
        const outs = others.filter(m => moduleMatches(m, typed));
        head.innerHTML = `<b>כל היישומים</b><small class="num">${kinds.length + others.length}</small>`;
        // nothing found is «אין תוצאות»; nothing at all — a registry that came back empty — is said as the phone says it
        list.innerHTML = homeBody(kinds.filter(e => e.copies.some(m => moduleMatches(m, typed))),
          offices.filter(x => moduleMatches({ name: x.label, id: x.id }, typed)), outs) ||
          `<div class="dk-more-none">${String(typed).trim() || kinds.length || others.length ? "אין תוצאות"
            : "רשימת היישומים חזרה ריקה. ודאו שהשירותים פועלים, ורעננו את הדף."}</div>`;
      }
    };
    // One listener for every tile and card the panel draws (they are redrawn on every keystroke).
    list.addEventListener("click", ev => {
      const card = ev.target.closest("[data-office]");
      if (card) {                         // a machine or an office: its page, here
        ev.preventDefault();
        at = card.dataset.office; q.value = ""; draw(); list.scrollTop = 0;
        const back = head.querySelector(".dk-home-back");
        if (back) back.focus();
        return;
      }
      const t = ev.target.closest("[data-hid]");
      if (!t) return;
      ev.preventDefault();
      const mm = modById(t.dataset.hid);
      const out = mm ? null : others.find(x => x.id === t.dataset.hid);
      closeHome();
      if (out) { openOutside(out); return; }
      if (!mm) return;
      if (ev.ctrlKey || ev.metaKey || ev.shiftKey) openWin(mm, ""); else openModule(mm, "");
    });
    head.addEventListener("click", ev => {
      if (!ev.target.closest(".dk-home-back")) return;
      at = null; draw(); q.focus();
    });
    q.addEventListener("input", draw);
    ov.addEventListener("pointerdown", ev => { if (ev.target === ov) closeHome(true); });
    box.append(head, q, list);
    ov.appendChild(box);
    root.appendChild(ov);
    draw();
    homeRedraw = draw;
    q.focus();
    if (typeof otherApps === "function") otherApps().then(l => {
      others = Array.isArray(l) ? l : [];
      if (others.length && ov.isConnected) draw();
    });
  }
  // `back` = the home was DISMISSED (Escape, a press beside it), not used to open an app: focus goes back to the
  // dock's tile that opened it («בית», or the door at the dock's end), else to «בית». It used to land on <body>, so a
  // keyboard had to walk the whole dock again to reach the place it had just left.
  function closeHome(back) {
    if (!root) return;
    const ov = root.querySelector(".dk-home");
    homeRedraw = null;
    const from = homeFrom;
    homeFrom = null;
    if (!ov) return;
    ov.remove();
    const door = back && dock && ((from && from.isConnected && from) || dock.querySelector(".dk-home-ic"));
    if (door) door.focus();
  }

  function buildDock() {
    if (!dock) return;
    const d = dockBudget();
    // One source for the dock's dimensions: they are set HERE, from dock-budget.js, and consumed by
    // CSS as custom properties (a number that exists in two places is a future inconsistency).
    dock.style.setProperty("--dock-tile", d.L.tile + "px");
    dock.style.setProperty("--dock-gap", d.L.gap + "px");
    dock.style.setProperty("--dock-pad", (d.L.pad / 2) + "px");
    dock.innerHTML = "";
    // A kind that was not on the row a moment ago arrived — it gets its entrance (DGO-1427), and it
    // is never the first paint: the desk opening for the first time is not "an app was created".
    const nowKinds = new Set(d.shown.map(g => g.kind));
    const born = seenKinds ? new Set([...nowKinds].filter(k => !seenKinds.has(k))) : new Set();
    seenKinds = new Set(d.all.map(g => g.kind));
    // «בית» first, always — the right edge, the page being right to left — as on the phone's bar: every app, in the
    // home's groups (openHome). A fixed slot of the budget (dockBudget), like the desk's own tools.
    const home = h("button", "dk-ic dk-c0 dk-home-ic", icon("home") + '<span class="tip">בית — כל היישומים</span>');
    home.setAttribute("aria-label", "בית — כל היישומים");
    home.setAttribute("aria-haspopup", "dialog");
    home.addEventListener("click", () => openHome(null, home));
    dock.appendChild(home);
    d.shown.forEach(g => {
      const slot = groupTile(g);
      if (born.has(g.kind)) slot.classList.add("dk-born");
      dock.appendChild(slot);
    });
    dock.appendChild(h("span", "sep"));
    // the desktop's own tools (registered by desktop-memory.js), then the all-windows view
    d.keys.forEach(key => {
      const sp = natives[key];
      const b = h("button", "dk-ic " + (sp.color || "dk-c2"), icon(sp.icon) + '<span class="tip"></span>');
      b.querySelector(".tip").textContent = sp.name;
      b.dataset.mid = "native:" + key;
      b.setAttribute("aria-label", sp.name);
      b.addEventListener("click", () => openNative(key));
      dock.appendChild(b);
    });
    const all = h("button", "dk-ic dk-c6", icon("grid") + '<span class="tip">כל החלונות</span>');
    all.setAttribute("aria-label", "כל החלונות");
    all.addEventListener("click", toggleExpose);
    dock.appendChild(all);
    if (d.behind.length) dock.appendChild(moreTile(d.behind));
    updateDock();
  }
  function updateDock() {
    if (!dock) return;
    const open = new Set(wins.map(w => w.mid));
    dock.querySelectorAll("[data-mid]").forEach(b => b.classList.toggle("run", open.has(b.dataset.mid)));
  }

  // ── help, toast, keys ───────────────────────────────────────────────────────────────────
  function buildHelp() {
    const rows = [
      ["S", "ניעור: כל החלונות האחרים נשלחים לצדדים. אפשר גם לנער חלון בזמן שגוררים אותו"],
      ["E", "כל החלונות: התצוגה הישנה, להשוואה. בוחרים חלון כדי לצאת"],
      ["D", "הכפלת החלונות, כדי לראות איך הסידור עומד בעומס"],
      ["1", "תפריט עליון: ממורכז לאזור המיקוד, או לכל הרוחב"],
      ["G", "רקע: רשת מתיחה או טפט"],
      ["0", "כיפוף החלונות בצדדים (ניסוי שנדחה)"],
      ["4", "איפוס שולחן העבודה"],
      ["M", "זיכרון: מה עשיתם, מה היה חשוב, ומה עשתה המערכת באותו זמן"],
      ["Alt `", "מעבר בין חלונות"],
      ["Ctrl K", "חיפוש ופתיחה של יישום"],
      ["Shift", "בגרירה: הצמדה לחצי המסך או להגדלה. בלחיצה על כותרת: שליחה לצד"],
      ["?", "הצגה או הסתרה של הכרטיס הזה"],
    ];
    helpEl.innerHTML = "<h3>שולחן העבודה</h3><dl>" + rows.map(r => "<dt><kbd>" + r[0] + "</kbd></dt><dd>" + r[1] + "</dd>").join("") + "</dl>" +
      '<p class="dk-note">גררו חלון אל אחד הצדדים: הוא מתכווץ לאורך הרשת ונשאר חי ופעיל. חלון שמפרסם יישומון הופך לכפתור.</p>';
  }
  function toggleHelp(show) {
    const on = show == null ? !helpEl.classList.contains("show") : show;
    helpEl.classList.toggle("show", on);
  }
  function toast(msg) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    clearTimeout(toastT);
    toastT = setTimeout(() => toastEl.classList.remove("show"), 1900);
  }
  function globalKeys(e) {
    if (e.altKey && e.code === "Backquote") { e.preventDefault(); cycle(e.shiftKey ? -1 : 1); return; }
    // Ctrl-K from INSIDE a window: the page's own document never reaches app.js's listener
    if ((e.ctrlKey || e.metaKey) && e.code === "KeyK" && e.target && e.target.ownerDocument && e.target.ownerDocument !== document) {
      e.preventDefault();
      // …not behind an open dialog (DGO-1634): the key waits for it to close
      if (typeof openPalette === "function" && !document.querySelector(".modal-ov")) openPalette();
    }
  }
  function onKey(e) {
    // an open dialog is over the desktop (DGO-1634): the desktop's own keys (E, S, M, 4, ?) wait for it to close —
    // and so does ⌘K's palette: its Escape is its own, and «בית» under it stays (the second reader, DGO-2132)
    if (!root || document.querySelector(".modal-ov") || document.querySelector(".pal-ov")) return;
    // «בית» open is a dialog over the desk too: Escape closes it, and no other key is the desk's — a letter typed
    // with the focus on its back button or a card duplicated windows (D), opened Exposé (E), reset the desk (4)
    if (root.querySelector(".dk-home")) {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeHome(true); }
      return;
    }
    if (e.key === "Escape") {
      if (menuEl) { closeMenu(); return; }
      if (helpEl.classList.contains("show")) { toggleHelp(false); return; }
      if (expose) { exitExpose(null); return; }
    }
    globalKeys(e);
    if (e.defaultPrevented) return;
    const t = e.target, typing = t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ""));
    if (typing || e.ctrlKey || e.metaKey || e.altKey || document.querySelector(".pal-ov")) return;
    const acts = {
      Digit1: () => setPref("pill", !prefs.pill),
      KeyE: toggleExpose,
      KeyD: doubleWins,
      KeyS: () => { if (focused) stashWins(wins.filter(x => x !== focused), true); },
      Digit4: resetDesk,
      KeyG: () => setPref("bg", prefs.bg === "grid" ? "wallpaper" : "grid"),
      Digit0: () => setPref("morph", !prefs.morph),
      KeyM: () => { if (natives.memory) openNative("memory"); },
    };
    const a = !e.shiftKey && acts[e.code];
    if (a) { e.preventDefault(); a(); return; }
    if (e.key === "?" || (e.code === "Slash" && e.shiftKey)) { e.preventDefault(); toggleHelp(); }
  }
  function onRootDown(e) {
    if (menuEl && !e.target.closest(".dk-menu") && !e.target.closest("[data-menu]")) closeMenu();
    if (expose) {
      const we = e.target.closest(".dk-win");
      e.preventDefault();
      e.stopPropagation();
      exitExpose(we ? wins.find(w => w.el === we) : null);
      return;
    }
    if (e.target === root || e.target === layer || e.target === dimEl) root.focus({ preventScroll: true });
  }

  // ── messages from the pages in the windows ──────────────────────────────────────────────
  function sanitizeWidget(d) {
    const a = d.action && typeof d.action === "object" ? d.action : null;
    const action = a && a.id ? { id: String(a.id).slice(0, 40), label: String(a.label || "").slice(0, 40), icon: a.icon === "play" || a.icon === "pause" ? a.icon : "" } : null;
    return { label: String(d.label || "").slice(0, 40), action };
  }
  window.addEventListener("message", e => {
    if (!root || e.origin !== location.origin || !e.data || typeof e.data !== "object") return;
    const w = wins.find(x => x.frame && x.frame.contentWindow === e.source);
    if (!w) return;
    // A window's route is READ from the page (watchWinRoute), never sent: the `bina:route` branch
    // that used to sit here was the office protocol, retired 2026-10-13.
    if (e.data.type === "bina:widget") {
      // an app that can collapse to a control says so; the shell draws it when the window is far out
      w.widget = sanitizeWidget(e.data);
      w.mode = "";
      applyPos(w, false);
    }
  });

  // ── persistence ─────────────────────────────────────────────────────────────────────────
  function saveSoon() { clearTimeout(saveT); saveT = setTimeout(saveLayout, 400); }
  function saveLayout() {
    if (!root) return;
    save(K.layout, {
      v: 1, W: G.W,
      wins: order.map(w => ({ mid: w.mid, native: w.native || null, ext: w.ext || null, route: w.route, cx: Math.round(w.cx), cy: Math.round(w.cy), w: w.w, h: w.h, max: w.max, prev: w.prev, home: w.home, dock: w.dock || null, lf: w.lastFocus })),
    });
  }
  function restoreLayout() {
    const L = load(K.layout, null);
    if (!L || !Array.isArray(L.wins) || !L.wins.length) return false;
    const kx = L.W ? G.W / L.W : 1;
    const items = L.wins.filter(x => x && (x.native ? natives[x.native] : x.ext ? x.ext.url : modById(x.mid)));
    if (!items.length) return false;
    const live = new Set(items.filter(x => !x.native).sort((a, b) => (b.lf || 0) - (a.lf || 0)).slice(0, prefs.live));
    items.forEach(x => {
      const o = { w: x.w, h: x.h, cx: x.cx * kx, cy: x.cy, noFocus: true, sleep: !x.native && !live.has(x) };
      const w = x.native ? openNative(x.native, o) : x.ext ? openExternal(Object.assign({ id: String(x.mid).replace(/^ext:/, "") }, x.ext), o) : openWin(modById(x.mid), x.route || "", o);
      if (!w) return;
      w.prev = x.prev || null;
      w.home = x.home ? { cx: x.home.cx * kx, cy: x.home.cy } : null;
      w.lastFocus = x.lf || 0;
      w.dock = x.dock === "icon" || x.dock === "col" ? x.dock : null;
      if (x.max) { w.max = true; maxGeom(w); }
      applyPos(w, false);
    });
    const top = order[order.length - 1];
    if (top) focusWin(top, { noHash: true, keepFocus: true });
    return true;
  }

  // ── a hand-off: the office browser BESIDE the window that asked, and that window back (DGO-1434) ──────
  // The owner, 2026-11-06: «in desktop mode in a new window so both shown … and later even after login it
  // should open back that application». handoffs.js decides WHEN (a hand-off `needed` for a window in
  // view, and its end); this places it. The window that asked keeps its side and gives up half the width,
  // the browser takes the other half (handoffs.js `beside`, the rule its test holds). The asking window says
  // it waits, with «show the browser» and «cancel»; the browser's title says whom it serves. At the end the
  // browser window the errand OPENED goes — one that was open before goes back where it was — and the asking
  // window gets its place back, in front: «activate the app that asked», not a new window. Compact (a
  // narrow desk, one window at a time) has no «beside»: the browser comes to the front, and the app back.
  let ho = null, hoClosing = false;
  const hoCancel = [];
  const tileOf = w => (w && !w.native ? String(w.mid).replace(/^ext:/, "") : "");
  const winOfTile = id => wins.filter(x => tileOf(x) === id).sort((a, b) => b.lastFocus - a.lastFocus)[0] || null;
  const geomOf = w => ({ cx: w.cx, cy: w.cy, w: w.w, h: w.h, max: !!w.max, dock: w.dock || null });
  const hoSay = () => hoCancel.forEach(fn => { try { fn(); } catch (e) { console.error("[desktop] handoff", e); } });
  function placeWin(w, r) {
    w.dock = r.dock || null;            // a window parked on a flank's shelf goes back to it
    w.max = !!r.max;                    // `w.prev` (the size before a maximise) is kept for the next toggle
    w.cx = r.cx; w.cy = r.cy; w.w = r.w; w.h = r.h;
    if (w.max) maxGeom(w);
    applyPos(w, true);
    setTitle(w, w.title, true);
  }
  function hoMark(w, spec) {
    let r = w.el.querySelector(".dk-ho");
    if (!r) {
      r = h("div", "dk-ho");
      r.setAttribute("role", "status");
      r.innerHTML = '<span class="dk-ho-pulse" aria-hidden="true"></span><span class="dk-ho-t">ממתין לך בדפדפן הלשכה</span>' +
        '<span class="dk-ho-grow"></span>' +
        '<button type="button" class="btn sm ghost" data-ho="show" title="מביא את חלון הדפדפן לחזית">הצגת הדפדפן</button>' +
        '<button type="button" class="btn sm ghost" data-ho="cancel" title="סוגר את מה שנפתח בשביל החלון הזה ומחזיר אותו לחזית">ביטול</button>';
      r.addEventListener("click", ev => {
        const b = ev.target.closest("[data-ho]");
        if (!b) return;
        ev.stopPropagation();
        if (b.dataset.ho === "cancel") { hoSay(); return; }
        if (ho && ho.bro && wins.includes(ho.bro)) { if (!inZone(ho.bro) || ho.bro.mode !== "win") bringToZone(ho.bro); focusWin(ho.bro); }
      });
      w.el.querySelector(".dk-body").appendChild(r);
    }
    r.title = spec.sentence || "";
  }
  function hoPill(w, spec) {
    let p = w.el.querySelector(".dk-ho-pill");
    if (!p) { p = h("span", "pill need dk-ho-pill"); w.el.querySelector(".dk-title").appendChild(p); }
    p.textContent = "עבור " + (spec.name || "");
    p.title = spec.sentence || "";
  }
  function hoUnmark(x) {
    [x.app, x.bro].forEach(w => { if (w && w.el) w.el.querySelectorAll(".dk-ho, .dk-ho-pill").forEach(e => e.remove()); });
  }
  // open({at, for, route, name, sentence}) → true when the desktop took it (false: let the address do it).
  // The browser window first: when it cannot open (the window limit, an address that is not one), nothing
  // else has moved (the second reader of DGO-1434).
  function hoOpen(spec) {
    const m = spec && modById(spec.at);
    if (!root || !m) return false;
    if (ho && (ho.at !== spec.at || ho.for !== spec.for)) hoEnd({ back: false });   // another errand's windows back
    const app = winOfTile(spec.for);
    const before = winOfTile(spec.at);
    // where a browser window he already had sits — read BEFORE opening, which brings it to the zone (the
    // second reader: one parked on a flank went back to the middle)
    const beforeAt = before ? geomOf(before) : null;
    const r = compact || !(window.BinaHandoffs && BinaHandoffs.beside) ? null
      : BinaHandoffs.beside(app ? { cx: app.cx } : null, { W: G.W, top: G.top, bottom: G.bottom });
    const b = openModule(m, spec.route || "", r ? { cx: r.bro.cx, cy: r.bro.cy, w: r.bro.w, h: r.bro.h } : {});
    if (!b) return false;
    if (!ho) ho = { at: spec.at, for: spec.for, app: null, appPrev: null, appClosed: false, bro: null, broPrev: null, opened: false };
    if (!ho.bro) { ho.opened = !before; ho.broPrev = beforeAt; }
    ho.bro = b;
    if (before && r) placeWin(b, r.bro);
    if (app) {
      if (ho.app !== app) { ho.app = app; ho.appPrev = geomOf(app); ho.appClosed = false; }
      if (r) placeWin(app, r.app);
      // both halves in front of whatever else is open: the app right under the browser (a press inside a
      // window on its own host does not raise it — the frame is another origin)
      focusWin(app, { noHash: true, keepFocus: true });
      hoMark(app, spec);
    }
    hoPill(b, spec);
    focusWin(b);
    // the address names what is in front (a window on its own host writes none itself): a reload lands here
    const to = "#/m/" + spec.at + (spec.route || "");
    if (location.hash !== to) history.replaceState(null, "", to);
    return true;
  }
  // end({for, back, from}) — the marks go and the windows get their places back: the browser window the
  // errand OPENED closes (one that was open before goes back where it was), the asking window returns to its
  // place. That is done even when he is in another window — quietly, his focus stays where it is. With
  // `back` the asking window comes to the front as well. A window he closed himself is never reopened;
  // after a reload (no record of the places) the asking app is only brought to the front.
  function hoEnd(spec) {
    spec = spec || {};
    const x = ho;
    ho = null;
    if (!root) return;
    if (x) {
      hoUnmark(x);
      // …but the window he is working in is never closed or moved under him by a QUIET end (the record
      // gone, another app's ask): only its mark goes (the second reader of DGO-1434)
      const busy = !spec.back && focused === x.bro;
      if (x.bro && wins.includes(x.bro) && !busy) {
        if (x.opened) { hoClosing = true; try { closeWin(x.bro); } finally { hoClosing = false; } }
        else if (x.broPrev) placeWin(x.bro, x.broPrev);
      }
      if (x.app && wins.includes(x.app) && x.appPrev) placeWin(x.app, x.appPrev);
    }
    if (!spec.back) return;
    const app = x ? (x.app && wins.includes(x.app) ? x.app : null) : winOfTile(spec.for);
    if (app) {
      if (!inZone(app) || app.mode !== "win") bringToZone(app);
      focusWin(app);
    } else if (!x && spec.for && modById(spec.for)) openModule(modById(spec.for), "");
    if (!app && x && x.appClosed) return;                 // he closed it: the address stays where he is
    const to = typeof spec.from === "string" && /^#\/m\//.test(spec.from) ? spec.from : (spec.for ? "#/m/" + spec.for : "");
    if (to && location.hash !== to) history.replaceState(null, "", to);
  }
  // the person closed the browser's window while it served another app: that is his «cancel». His closing
  // the asking window is remembered, so the end never brings it back (closing all windows closes both).
  (listeners.close = listeners.close || []).push(w => {
    if (!ho || hoClosing) return;
    if (w === ho.bro) { ho.bro = null; ho.opened = false; hoSay(); }
    else if (w === ho.app) { ho.app = null; ho.appClosed = true; }
  });

  // ── mounting ────────────────────────────────────────────────────────────────────────────
  function mount() {
    if (root) return;
    compact = false;
    computeGeom();
    document.documentElement.classList.add("dk-on");
    root = h("div", "dk");
    root.id = "dk";
    root.tabIndex = -1;
    root.setAttribute("aria-label", "שולחן עבודה");
    cvBg = h("canvas");
    cvFx = h("canvas");
    layer = h("div", "dk-layer");
    dimEl = h("div", "dk-dim");
    layer.appendChild(dimEl);
    bar = h("div", "dk-bar");
    bar.setAttribute("role", "menubar");
    dock = h("nav", "dk-dock");
    dock.setAttribute("aria-label", "יישומים");
    snapEl = h("div", "dk-snap");
    helpEl = h("div", "dk-help");
    toastEl = h("div", "dk-toast");
    toastEl.setAttribute("role", "status");
    // the window's handle where its buttons stand over the desk (the Digital Office app, wco.js — DGO-3149): the sky
    // beside the pill; nothing anywhere else. FIRST of all: the system reads the page's drag regions in the page's
    // order and the later one wins, so a window, the bar's buttons and every layer drawn after it stay presses
    const capEl = h("div", "dk-caption");
    root.append(cvBg, cvFx, capEl, layer, snapEl, bar, dock, helpEl, toastEl);
    document.body.appendChild(root);
    buildBar();
    buildDock();
    buildHelp();
    drawBg();
    // S4: the menu bar starts full width and pulls in to the focus zone, as the demo's first step
    applyBarGeom(true);
    if (prefs.pill) setTimeout(() => { if (bar) applyBarGeom(); }, 350);
    // the window's buttons moved, came or went (the Digital Office app, wco.js): the bar steps clear of them again —
    // one listener for the page, however many times the desk is built
    if (window.BinaWco) BinaWco.on(onWco);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    window.addEventListener("keydown", onKey, true);
    root.addEventListener("pointerdown", onRootDown, true);
    emit("mount");
    restoreLayout();                      // a fresh desk opens nothing by itself: route() opens what the address names
    clockT = setInterval(tickClock, 20000);
  }
  // (No unmount: the desk is not taken down once it is up — DGO-2132. A screen that narrows keeps it, compact, below.)
  const wideEnough = () => window.innerWidth >= CFG.MIN_WIDTH;
  // A console SHOWN BY ANOTHER CONSOLE — a linked office's «המרכז», mounted under /a/console-home.<office>/ (mount.js,
  // DGO_MOUNT) and framed in a window of this desk — is that window's content, not a computer's screen: it never mounts
  // a desk of its own (a maximized window, or an ultrawide's first one, is 1024px wide, and it grew a desk inside a
  // desk — the second reader, DGO-2132). A page that frames the console and is no console (the public site's
  // simulator) still gets the desk.
  // A desk's window names its frame (createWin): `window.name` is what a page can read about its frame on ANY origin —
  // a peer's «המרכז» on its own host is cross-origin, where neither DGO_MOUNT nor the parent can be read (round 2).
  // DGO_MOUNT counts only as ANOTHER CONSOLE's mount (`/a/console-home.<office>`): mount.js sets it to any base path
  // that is not `/`, and the simulation (file://…/platform-sim.html) and the public site's simulator are served below
  // one — the desktop flow suite caught it: they lost their desk (probe 6, 2026-11-20).
  const inDesk = () => {
    if (window.name === DESK_FRAME || /\/a\/console-home\.[^/]+$/.test(String(window.DGO_MOUNT || ""))) return true;
    try { return window.parent !== window && !!window.parent.BinaDesktop; } catch (e) { return false; }
  };
  // The desk comes up over a page whose phone shell may already run an app in its one frame (a window opened narrow,
  // then widened): that frame is emptied, and the address opens as a window — never one app twice (a meeting's camera
  // and sound twice, the second reader).
  function takeOver() {
    const f = document.getElementById("frame");
    if (f && f.getAttribute("src") && f.getAttribute("src") !== "about:blank") aimFrame(f, "about:blank");
    const sheet = document.querySelector(".switcher");   // the phone's «פתוחים»: the desk's windows are its open apps
    if (sheet) sheet.remove();
    mount();
    if (typeof route === "function") route();
  }

  // A desktop that is already up and gets NARROWER — a side pane dragged in, a window halved — stays
  // up in a compact form: the focused window fills the screen and every other one waits behind it,
  // still loaded. Handing back to the phone's shell here would tear every window down and reload its
  // page, an agent's running chat and the live browser it drives included. A screen that is narrow
  // from the start (a phone) never mounts the desktop at all; that is the phone's shell's job.
  //
  // COMPACT IS THE CLASSIC SHELL'S SHAPE, NOT LESS OF IT (DGO-1637). It used to hide the menu bar and
  // keep the dock it had at the wide width: the search and every menu were gone, the dock ran off the
  // screen's edge as a sideways scroller, and Files drew its own phone tabs above the dock — two bars.
  // Now the screen keeps one bar on top (the office's mark and menus, the app's name, the search, all
  // fitted by fitBar), the focused window under it without a title bar of its own (the bar names it),
  // and the dock under it, budgeted again for the width it has. And the shell's bars stand over the
  // app the way the classic shell's do, by the same contract: an app that offered its search
  // (`bina:search-offer`) is told `bina:search-taken`, so it drops its own magnifier and phone tabs,
  // and the bar's search becomes its search (`bina:find`). Back to wide, it is `bina:search-released`.
  let compact = false;
  function setCompact(on) {
    if (!root || compact === on) return;
    compact = on;
    root.classList.toggle("compact", on);
    closeMenu();
    wins.forEach(w => { if (offerOf(w, true)) postTo(w, on ? "bina:search-taken" : "bina:search-released"); });
    syncBarSearch();
    if (!on) return;
    if (expose) exitExpose(null);
    // …a window on a flank too, not only an icon: its page keeps the flank's reading zoom otherwise
    if (focused && (focused.mode !== "win" || !inZone(focused))) bringToZone(focused);
  }

  // The offer belongs to the DOCUMENT that made it (the window's frame keeps its window object across
  // navigations, its document does not), exactly as app.js keeps the classic frame's. `any` asks
  // whether the window offered at all; without it, whether the bar's search is the app's right now.
  function offerOf(w, any) {
    if (!w || !w.offer || !w.frame || (!any && !compact)) return null;
    try { return w.frame.contentWindow.document === w.offer.doc ? w.offer : null; } catch (e) { return null; }
  }
  function postTo(w, type) {
    try { w.frame.contentWindow.postMessage({ type }, location.origin); } catch (e) { /* the window went */ }
  }
  function syncBarSearch() {
    const b = bar && bar.querySelector(".dk-srch");
    if (!b) return;
    const o = offerOf(focused);
    b.querySelector("span").textContent = o ? o.label : "חיפוש";
    b.title = o ? o.label + " (Ctrl K: חיפוש מסך)" : "חיפוש (Ctrl K)";
    b.setAttribute("aria-label", o ? o.label : "חיפוש");   // its word may be folded away (fitBar)
  }
  window.addEventListener("message", e => {
    if (e.origin !== location.origin || !e.data || e.data.type !== "bina:search-offer" || !root) return;
    const w = wins.find(x => x.frame && x.frame.contentWindow === e.source);
    if (!w) return;                       // the classic frame's offer is app.js's
    let doc = null;
    try { doc = w.frame.contentWindow.document; } catch (err) { return; }
    w.offer = { doc, label: String(e.data.label || "").trim().slice(0, 40) || "חיפוש" };
    if (compact) postTo(w, "bina:search-taken");
    if (w === focused) syncBarSearch();
  });

  // debounced with a timer, not a frame: a backgrounded tab gets no frames, and a resize there must
  // still be handled
  window.addEventListener("resize", () => {
    if (BARE || !booted || resizeRaf) return;
    resizeRaf = setTimeout(() => {
      resizeRaf = 0;
      if (root && !wideEnough()) {
        // the windows keep the geometry of the wide desk (G) for when it comes back; the bar and the
        // dock are this screen's, so they are fitted again on every narrower width
        setCompact(true);
        applyBarGeom();
        buildDock();
        return;
      }
      // a page that opened narrow and was widened: the desk comes up, and the address opens in it
      if (!root && !inDesk() && wideEnough()) { takeOver(); return; }
      if (!root) return;
      if (compact) setCompact(false);   // back to the full desktop; positions rescale from the width it had
      const oldW = G.W;
      computeGeom();
      const k = G.W / oldW;
      wins.forEach(w => { if (w.max) maxGeom(w); else w.cx *= k; if (w.home) w.home.cx *= k; applyPos(w, false); });
      applyBarGeom();
      // The dock's budget is a function of the viewport (and zoom is a resize), so a new width is a
      // new dock — never a timer, never a frame: this runs inside the same debounced resize.
      buildDock();
      drawBg();
      drawFx();
    }, 80);
  });
  // the desk is drawn from the theme's values, so the machine turning dark or light redraws it
  matchMedia("(prefers-color-scheme:dark)").addEventListener("change", () => { if (root && !compact) drawBg(); });

  function setPref(k, v) {
    prefs[k] = v;
    save(K.prefs, prefs);
    if (!root) return;
    if (k === "bg" || k === "rails") { drawBg(); drawFx(); }
    else if (k === "pill") applyBarGeom();
    else if (k === "morph") wins.forEach(w => applyPos(w, true));
    else if (k === "live") enforceLive();
  }

  // ── the settings view (classic #content, or a bare window inside the desktop) ───────────
  function renderSettings(c) {
    // inside a desktop window the switches steer the desktop around it, not this bare copy
    let host = null;
    try { if (BARE && window.parent !== window && window.parent.BinaDesktop) host = window.parent.BinaDesktop; } catch (e) { /* ignore */ }
    const target = host || api;
    prefs = Object.assign({}, DEF_PREFS, load(K.prefs, {}));
    const row = (k, label, note, on) => '<label class="dk-row"><input type="checkbox" data-k="' + k + '"' + (on ? " checked" : "") + "><b>" + label + "</b>" +
      (note ? '<span class="sub">' + note + "</span>" : "") + "</label>";
    // in the office's language (shell-lang.js `window.t`, DGO-3311): an English office read this card in Hebrew
    const say = (he, en) => (window.t ? window.t(he, en) : he);
    // No switch for the desk itself: on a screen 1024px wide or wider it IS the console (DGO-2132).
    c.innerHTML = '<div class="wcard dk-set"><h3>' + say("שולחן עבודה", "Desktop") + "</h3>" +
      '<div class="sub">' + say("במחשב כל יישום נפתח בחלון משלו. במרכז המסך אזור המיקוד; חלון שנגרר אל אחד הצדדים מתכווץ ונשאר חי ופעיל. " +
        "ניעור של חלון שולח את כל השאר לצדדים, וחלון שמפרסם יישומון הופך לכפתור.",
        "On a computer every app opens in its own window. The middle of the screen is the focus area; a window dragged to " +
        "either side shrinks and stays live. Shaking a window sends all the others to the sides, and a window that " +
        "publishes a widget becomes a button.") + "</div>" +
      row("grid", say("רקע רשת מתיחה", "Stretch-grid background"),
        say("הרשת נדחסת בצדדים באותה עקומה שמכווצת את החלונות", "The grid tightens at the sides along the curve that shrinks the windows"),
        prefs.bg === "grid") +
      row("pill", say("תפריט עליון ממורכז", "Centred top menu"), say("התפריט נמשך אל אזור המיקוד", "The menu follows the focus area"), prefs.pill) +
      row("rails", say("מסילות אור בזמן גרירה", "Light rails while dragging"), "", prefs.rails) +
      row("morph", say("כיפוף חלונות בצדדים", "Bend windows at the sides"),
        say("ניסוי שנדחה בהרצאה: הטקסט מפסיק להיות קריא", "An experiment turned down in the talk: the text stops being readable"), prefs.morph) +
      row("history", say("היסטוריית עבודה", "Work history"),
        say("נשמרת בדפדפן הזה בלבד ל-30 יום, בלי תוכן: זמן, גלילה ומספר פעולות",
          "Kept in this browser only, for 30 days, with no content: time, scrolling and the number of actions"), prefs.history !== false) +
      '<label class="dk-row"><b>' + say("חלונות פעילים בו-זמנית", "Windows live at once") + '</b><select data-k="live">' +
      [6, 10, 14, 20].map(n => "<option" + (prefs.live === n ? " selected" : "") + ">" + n + "</option>").join("") +
      '</select><span class="sub">' + say("חלונות ותיקים יותר נכנסים למנוחה עד שנוגעים בהם", "Older windows rest until they are touched") +
      "</span></label>" +
      '<div class="dk-row"><button class="btn ghost sm" type="button" data-k="reset">' + say("איפוס סידור החלונות", "Reset the window layout") +
      "</button></div></div>" +
      // The office's language, in Settings (DGO-3313, msg 4658: «a clear place to change the language in Settings»):
      // the control plane owns the write (/api/language → app-management → reconcile lang); the row is filled by GET.
      '<div class="wcard dk-set"><h3>' + say("שפת הלשכה", "Office language") + "</h3>" +
      '<div class="sub">' + say("אחת לכל הלשכה — המסכים, הסוכנים וההודעות. החלפה בונה את הלשכה מחדש ועשויה לקחת כמה דקות.",
        "One for the whole office — the screens, the agents and the messages. A switch rebuilds the office and may take a few minutes.") + "</div>" +
      '<label class="dk-row"><b>' + say("שפה", "Language") + '</b><select id="dk-lang" aria-label="' +
      say("שפת הלשכה", "Office language") + '"></select><span class="sub" id="dk-lang-note"></span></label></div>';
    c.querySelectorAll("[data-k]").forEach(inp => {
      const k = inp.dataset.k;
      if (k === "reset") { inp.addEventListener("click", () => target.reset()); return; }
      inp.addEventListener("change", () => {
        if (k === "grid") target.setPref("bg", inp.checked ? "grid" : "wallpaper");
        else if (k === "live") target.setPref("live", Number(inp.value) || DEF_PREFS.live);
        else target.setPref(k, inp.checked);
      });
    });
    // the language row: filled when GET /api/language answers; a switch is asked first (binaAsk), then the plane
    // writes it and the whole shell is loaded again in the new language (the contract settings-app.js uses too).
    const langSel = c.querySelector("#dk-lang");
    if (langSel) {
      const langNote = c.querySelector("#dk-lang-note");
      fetch("/api/language", { cache: "no-store" }).then(r => r.json()).then(doc => {
        const langs = (doc && doc.available) || [];
        if (!langs.length) { if (langNote) langNote.textContent = say("אין כאן רשימת שפות", "No list of languages came back"); return; }
        langSel.innerHTML = langs.map(l => '<option value="' + escH(l.code) + '"' + (l.code === doc.active ? " selected" : "") + ">" +
          escH(l.label || l.code) + "</option>").join("");
        langSel.addEventListener("change", () => {
          const pick = langSel.value, was = doc.active;
          if (pick === was) return;
          langSel.value = was;                       // asked first; the select shows what IS
          const from = langs.find(l => l.code === was) || {}, to = langs.find(l => l.code === pick) || {};
          const noAnswer = () => new Error(say("אין תשובה מהשירות", "The service did not answer"));
          const run = () => fetch("/api/language", {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lang: pick }),
          }).then(r => { if (!r.ok) throw new Error(say("לא הצלחתי להחליף שפה — נסו שוב", "The language could not be changed — try again")); },
                  () => { throw noAnswer(); });
          const asked = window.binaAsk ? window.binaAsk({
            title: say("להעביר את הלשכה ל" + (to.label || pick) + "?", "Move the office to " + (to.label_en || to.label || pick) + "?"),
            body: say("השפה אחת לכל הלשכה — כל המסכים, הסוכנים וההודעות עוברים אליה. הלשכה נבנית מחדש בשפה החדשה, וזה לוקח עד כמה דקות.",
              "The language is one for the whole office — every screen, agent and message moves to it. The office is rebuilt in the new language, which can take a few minutes."),
            facts: [[say("עכשיו", "Now"), from.label || was], [say("אחרי", "After"), to.label || pick]],
            ok: say("העברה", "Move"), cancel: say("ביטול", "Cancel"), run,
          }) : run().then(() => true, () => false);
          asked.then(done => {
            if (!done) return;
            setTimeout(() => { try { (window.top || window).location.reload(); } catch (e) { location.reload(); } }, 800);
          });
        });
      }).catch(() => { if (langNote) langNote.textContent = say("אין תשובה מהשירות", "The service did not answer"); });
    }
    // What the office does when this machine locks, turns its display off or closes its lid —
    // the machine service owns it; power-settings.js draws the card.
    if (window.BinaPower) window.BinaPower.render(c);
  }

  const api = {
    // called by app.js boot() once MODULES is loaded, right before the first route(): a wide screen gets the desk
    boot() {
      booted = true;
      try { localStorage.removeItem("do-desktop"); } catch (e) { /* the old switch's key: nothing reads it any more */ }
      // a console shown in a desk window keeps the phone's shell at every width — its home and its bar are the way
      // around it there (style.css html.in-desk; round 2: a wide window of it had no navigation at all)
      if (inDesk()) document.documentElement.classList.add("in-desk");
      if (!BARE && !inDesk() && wideEnough()) mount();
    },
    isOn: () => !!root,
    // «בית»: every app in the home's groups, or one office's page (route(): a bare address, `#/o/<office>`)
    home: office => openHome(office),
    openModule: (m, rest) => openModule(m, rest),
    refresh() { if (!root) return; buildDock(); if (homeRedraw) homeRedraw(); },
    askOwnHosts() { wins.forEach(w => { if (w.ext && (w.ext.ask || realDomainTile(w)) && !w.sleeping) askOwnHost(w); }); },
    askAnyway(id) { const w = wins.find(x => x.mid === "ext:" + id); if (w) { w.ext.anyway = true; askOwnHost(w); } },
    renderSettings,
    setPref,
    reset() { if (root) resetDesk(); else try { localStorage.removeItem(K.layout); } catch (e) { /* ignore */ } },
    // The desk is not a choice (DGO-2132): this only puts it up NOW where it is not up yet and the screen is wide
    // enough — a tool that drives a page it sized after load. There is no way to take it down.
    enable() {
      if (BARE || root || inDesk() || !wideEnough()) return;
      takeOver();
    },
    // an app on its own host (embed:false), opened as a window — app-management's "open" calls this
    openExternal: spec => openExternal(spec),
    // a hand-off (handoffs.js, DGO-1434): the browser beside the window that asked, and that window back
    handoff: {
      open: hoOpen,
      end: hoEnd,
      onCancel(fn) { if (typeof fn === "function" && !hoCancel.includes(fn)) hoCancel.push(fn); },
      toast: msg => toast(msg),
    },
    // The window manager as the rest of the desktop sees it (desktop-memory.js): events —
    // mount, unmount, open, close, focus(w, prev), route, load(w, doc), pos — the windows, and the
    // few verbs a tool needs. A window object is shared, not copied: read it, do not rewrite it.
    wm: {
      on(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
      wins: () => wins.slice(),
      focused: () => focused,
      root: () => root,
      geom: () => G,
      meta: metaOf,
      modById,
      openModule: (m, rest) => (root ? openModule(m, rest || "") : null),
      openNative: (key, o) => openNative(key, o),
      focus: w => { if (!inZone(w) || w.mode !== "win") bringToZone(w); focusWin(w); },
      close: closeWin,
      toast,
      icon,
      colorFor,
      prefs: () => prefs,
      setPref,
      // a desktop tool: {key, name, icon, color, w, h, render(bodyEl, win)} — a dock icon and a window
      registerNative(spec) { natives[spec.key] = spec; if (root) buildDock(); },
    },
  };
  window.BinaDesktop = api;
})();
