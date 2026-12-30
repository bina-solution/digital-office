/* THE PHONE'S HOME, ARRANGED (the owner, msg 9475: «הייתי רוצה לראות פה רק את עזריה, פגישות, אתרים, דוגמה אחזקות,
   דוגמה, כל השאר מאורגן בתקיות (ארגון, עבודה, לשכה) … שברירת מחדל זה יבוא מאוד נקי וגם שיהיה ממש קל … לסדר את זה בעצמי»).

   THE DEFAULT. On the home stand Azaria, the meetings, the sites and the business's own apps (`module.home` in an app's
   app.json); every other app is in one of three folders, by the group it already declares. An app that names a folder of
   its own (`module.folder`, DGO-4636) stands in that one.

   THE PERSON'S OWN. An arrangement is a list of kinds and folders, kept for the person (/api/home) and in this browser,
   so it is drawn at once and is the same on every device. It names KINDS, never tiles: a computer that is off takes its
   app off the screen and not out of the arrangement. An app installed later stands where the default puts it; an app
   taken off the home stays in the drawer, and does not come back by itself.

     { v: 1, home: ["bina", { f: "org", n: "its own name", a: ["drive", …] }, …], gone: ["zoom", …] }

   ARRANGING. Hold an app and move: it is in the hand. Beside another app it takes that place; on another app the two
   become a folder; on a folder it goes in; out of an open folder's box it comes back to the home. Hold and let go is the
   menu there was (tile-menu.js). While the home is being arranged every tile moves at a touch, has a «−», and a folder's
   name is written over.

   The first half is pure (test_home_layout.mjs runs it with no browser). Loaded before app.js, whose names are read only
   when a person acts. */
(function (root) {
  "use strict";
  const FRONT = ["bina", "meet", "sites"];
  const FOLDERS = [{ f: "org", he: "ארגון", en: "Organization" }, { f: "work", he: "עבודה", en: "Work" }, { f: "dgo", he: "לשכה", en: "DGO" }];
  // a group of the home (app.js GROUPS) → its folder; a group not here is «עבודה», the tools a person works with
  const OF_GROUP = { "ניהול העסק": "org", "העסק ברשת": "org", "ניהול הלשכה": "dgo", "פיתוח ואוטומציות": "dgo" };
  // what an organization keeps, though its group is the work's; and the engine of the local models, which nobody works in
  const OF_KIND = { plane: "org", "project-pln": "org", drive: "org", calendar: "org", "azaria-group": "org", ollama: "dgo" };
  const NAME_MAX = 40;

  // `e`: { k: its kind, group, front: module.home, folder: module.folder } → "" the home itself, or a folder's id
  function place(e) {
    if (e.front) return "";
    if (e.folder) return "app:" + e.folder;
    return FRONT.includes(e.k) ? "" : OF_KIND[e.k] || OF_GROUP[e.group] || "work";
  }
  const keyOf = (n) => (typeof n === "string" ? n : "f:" + n.f);
  const copy = (l) => ({ v: 1, home: l.home.map((n) => (typeof n === "string" ? n : { ...n, a: n.a.slice() })), gone: (l.gone || []).slice() });
  function sane(l) {
    const str = (s) => typeof s === "string" && !!s;
    return !!l && l.v === 1 && Array.isArray(l.home) && (l.gone === undefined || (Array.isArray(l.gone) && l.gone.every(str))) &&
      l.home.every((n) => str(n) || (!!n && typeof n === "object" && str(n.f) && Array.isArray(n.a) && n.a.every(str) && (n.n === undefined || str(n.n))));
  }
  // the whole arrangement of these apps: the person's own, and every app it does not know yet where the default puts it
  function whole(saved, entries) {
    const l = sane(saved) ? copy(saved) : { v: 1, home: FRONT.filter((k) => entries.some((e) => e.k === k && place(e) === "")), gone: [] };
    const known = new Set(l.gone);
    l.home.forEach((n) => (typeof n === "string" ? known.add(n) : n.a.forEach((k) => known.add(k))));
    const fresh = entries.filter((e) => !known.has(e.k)), at = (f) => l.home.find((n) => n.f === f);
    for (const e of fresh.filter((x) => place(x) === "")) {
      let i = l.home.length;                                    // after the last app that stands there, before the folders
      while (i > 0 && typeof l.home[i - 1] !== "string") i--;
      l.home.splice(i, 0, e.k);
    }
    const rest = fresh.filter((e) => place(e) !== ""), order = FOLDERS.map((d) => d.f);
    for (const f of order.concat(rest.map(place).filter((p) => !order.includes(p)))) {
      const mine = rest.filter((e) => place(e) === f && !known.has(e.k)).map((e) => e.k);
      if (!mine.length) continue;
      mine.forEach((k) => known.add(k));
      if (at(f)) at(f).a.push(...mine); else l.home.push({ f, a: mine });
    }
    return l;
  }
  function nameOf(n, t) {
    const d = FOLDERS.find((x) => x.f === n.f);
    return n.n || (d ? t(d.he, d.en) : n.f.startsWith("app:") ? n.f.slice(4) : t("תיקייה", "Folder"));
  }
  // what is drawn: the apps that run here now — a folder with none of them is not
  function shown(l, entries, t) {
    const here = new Set(entries.map((e) => e.k));
    return l.home.map((n) => (typeof n === "string" ? { k: n } : { f: n.f, name: nameOf(n, t), apps: n.a.filter((k) => here.has(k)) }))
      .filter((n) => (n.f ? n.apps.length : here.has(n.k)));
  }

  // ── the acts: each answers a new arrangement ──
  const without = (l, k) => {
    const o = copy(l);
    o.home = o.home.filter((n) => n !== k).map((n) => (typeof n === "string" ? n : { ...n, a: n.a.filter((x) => x !== k) })).filter((n) => typeof n === "string" || n.a.length);
    o.gone = o.gone.filter((x) => x !== k);
    return o;
  };
  const insert = (list, item, before, key) => { const i = before ? list.findIndex((n) => key(n) === before) : -1; list.splice(i < 0 ? list.length : i, 0, item); };
  // an app to the home, or into the folder `into`; before the item `before`, or last
  function put(l, k, { into, before } = {}) {
    const o = without(l, k), f = into && o.home.find((n) => n.f === into);
    if (f) insert(f.a, k, before, String);
    else if (into) {                                            // it was that folder's only app: the folder stays where it stood
      const was = l.home.findIndex((n) => n.f === into), node = was < 0 ? null : { ...l.home[was], a: [k] };
      if (node) o.home.splice(was, 0, node); else o.home.push(k);
    } else insert(o.home, k, before, keyOf);
    return o;
  }
  function moveFolder(l, f, before) {
    const o = copy(l), i = o.home.findIndex((n) => n.f === f);
    if (i < 0 || before === "f:" + f) return o;
    const [node] = o.home.splice(i, 1);
    insert(o.home, node, before, keyOf);
    return o;
  }
  // one app dropped on another: a folder of the two, where the other stood
  function join(l, target, k, name) {
    const o = without(l, k), i = o.home.indexOf(target);
    if (i < 0 || target === k) return copy(l);
    const n = 1 + Math.max(0, ...l.home.map((x) => (x.f && /^me:\d+$/.test(x.f) ? Number(x.f.slice(3)) : 0)));
    o.home[i] = { f: "me:" + n, ...(name ? { n: name.slice(0, NAME_MAX) } : {}), a: [target, k] };
    return o;
  }
  function rename(l, f, name) {
    const o = copy(l), node = o.home.find((n) => n.f === f), d = FOLDERS.find((x) => x.f === f), n = String(name || "").trim().slice(0, NAME_MAX);
    if (node) { if (!n || (d && (n === d.he || n === d.en))) delete node.n; else node.n = n; }
    return o;
  }
  const off = (l, k) => { const o = without(l, k); o.gone.push(k); return o; };

  const API = { FRONT, FOLDERS, place, sane, whole, shown, put, moveFolder, join, rename, off, keyOf };
  root.HOME_LAYOUT = API;
  if (typeof document === "undefined") return;

  /* global MODULES, ME, homeModel, kindOf, groupOf, groupName, renderHome, setFolder, folderNow, modName, mIcon, esc, t, TILE_MENU */
  const html = document.documentElement, $1 = (s, el) => (el || document).querySelector(s);
  const calm = () => matchMedia("(prefers-reduced-motion:reduce)").matches;
  const buzz = (ms) => { if (navigator.vibrate) try { navigator.vibrate(ms); } catch (e) { /* not allowed */ } };
  const homeShown = () => { const ph = $1("#content .ph"); return html.classList.contains("at-home") && !!ph && ph.getClientRects().length > 0; };

  // ── KEPT: here at once, and at the DGO for the person ──
  let SAVED = null, owed = false, putting = null;
  const cacheKey = () => "home-layout." + String((ME && ME.user) || "");
  function remember() { try { localStorage.setItem(cacheKey(), JSON.stringify({ l: SAVED, owed })); } catch (e) { /* private mode: this page keeps it */ } }
  // before the first drawing: what this browser holds; then the DGO's own copy, which wins unless a change made here never reached it
  function load() {
    try { const v = JSON.parse(localStorage.getItem(cacheKey()) || "null"); if (v) { SAVED = sane(v.l) ? v.l : null; owed = !!v.owed; } } catch (e) { /* not ours */ }
    if (owed) return void send();
    const was = JSON.stringify(SAVED);
    fetch("/api/home", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).then((d) => {
      // an answer that was slow, after a change made here meanwhile, is older than what is on the screen
      if (!d || !("layout" in d) || !d.signed_in || owed || JSON.stringify(SAVED) !== was) return;
      const next = sane(d.layout) ? d.layout : null;
      if (JSON.stringify(next) === was) return;
      SAVED = next; remember(); redraw();
    }).catch(() => {});
  }
  function send() {
    clearTimeout(putting);
    putting = setTimeout(() => {
      const sent = JSON.stringify({ layout: SAVED });
      fetch("/api/home", { method: "PUT", credentials: "same-origin", headers: { "content-type": "application/json" }, body: sent, keepalive: true })
        .then((r) => (r.ok ? r.json() : null)).catch(() => null)
        .then((d) => { if (d && d.ok && sent === JSON.stringify({ layout: SAVED })) { owed = false; remember(); } });
    }, 400);
  }
  // a change after the one that offered its way back takes the offer away: it would undo both
  function save(next) { SAVED = next; owed = true; remember(); send(); const s = $1(".he-snack"); if (s) s.remove(); }
  const entries = (kinds) => kinds.map((e) => ({ k: kindOf(e.tile), group: groupOf(e.tile), front: e.tile.home === true, folder: e.tile.folder }));
  const now = () => { const list = entries(homeModel().kinds); return { list, all: whole(SAVED, list) }; };
  API.load = load;
  API.view = (kinds) => { const list = entries(kinds); return shown(whole(SAVED, list), list, t); };

  // a change and the way back from it, in one line at the foot of the home
  let snackT = 0;
  function snack(words, undo) {
    const old = $1(".he-snack"); if (old) old.remove();
    clearTimeout(snackT);
    const el = document.createElement("div");
    el.className = "he-snack"; el.setAttribute("role", "status");
    el.innerHTML = `<span>${esc(words)}</span><button type="button">${t("ביטול", "Undo")}</button>`;
    el.querySelector("button").onclick = () => { el.remove(); save(undo); redraw(); };
    document.body.appendChild(el);
    snackT = setTimeout(() => el.remove(), 6000);
  }
  function act(next, words) { const was = SAVED; save(next); redraw(); if (words) snack(words, was); }
  function redraw() { if (homeShown() && !drag) renderHome(); }

  // ── ARRANGING ──
  let at = null;                                                 // where the finger is now: a hold forgives a small move
  let editing = false, drag = null, down = null, armed = null, swallow = false;
  API.editing = () => editing;
  // a drawing asked for while a tile is in the hand waits for the hand (app.js renderHome)
  API.busy = () => !!drag;
  API.drawn = () => {                                            // after every drawing of the home: does it need to scroll
    const ph = $1("#content .ph"); if (ph) { ph.classList.remove("scrolls"); ph.classList.toggle("scrolls", ph.scrollHeight > ph.clientHeight + 4); }
    document.querySelectorAll("#content>.ph,#content>.pf,#content>.pd").forEach((el) => el.addEventListener("touchmove", still, { passive: false }));
    const r = $1(".he-reset"); if (r) r.disabled = SAVED === null;
  };

  function bars() {
    if ($1(".he-bar")) return;
    const top = document.createElement("div"), bar = document.createElement("div");
    top.className = "he-top"; bar.className = "he-bar";
    top.innerHTML = `<b>${t("סידור מסך הבית", "Arrange the home")}</b><span>${t("גוררים יישום למקום שלו. יישום על יישום פותח תיקייה.", "Drag an app to its place. An app on an app makes a folder.")}</span>`;
    bar.innerHTML = `<button type="button" class="he-reset">${t("ברירת מחדל", "Default")}</button><button type="button" class="he-done">${t("סיום", "Done")}</button>`;
    bar.querySelector(".he-done").onclick = () => edit(false);
    bar.querySelector(".he-reset").onclick = () => { if (html.classList.contains("folder-on")) setFolder(false); act(null, t("מסך הבית חזר לברירת המחדל", "The home is back to its default")); };
    document.body.append(top, bar);
  }
  // it has its own step in the history, so the phone's back ends it; a folder that is open in it is one step more
  function edit(on, fromBack) {
    if (on === editing) return;
    editing = on;
    if (on) {
      bars(); API.drawn();
      const inFolder = html.classList.contains("folder-on"), over = history.state && (history.state.folder || history.state.drawer);
      try {
        history[over ? "replaceState" : "pushState"]({ homeEdit: 1 }, "");
        if (inFolder) history.pushState({ folder: 1 }, "");
      } catch (e) { /* no step: «סיום» ends it */ }
      if (html.classList.contains("drawer-on")) { html.classList.remove("drawer-on"); const pd = $1("#phoneDrawer"); if (pd) pd.inert = true; }
    } else {
      const s = history.state, steps = s && s.homeEdit ? 1 : s && s.folder ? 2 : 0;
      if (html.classList.contains("folder-on")) setFolder(false, { quiet: true });
      document.querySelectorAll(".he-bar,.he-top").forEach((x) => x.remove());
      if (steps && !fromBack) history.go(-steps);
    }
    html.classList.toggle("home-edit", on);
  }
  API.edit = edit;

  const keyAt = (el) => { const c = el.closest(".ph-cell"); if (c) return c.dataset.key; const m = MODULES.find((x) => x.id === el.dataset.hid); return m ? kindOf(m) : ""; };
  const onHome = (k) => now().all.home.includes(k);
  const isPlaced = (k) => !now().all.gone.includes(k);
  // the rows the held tile's menu adds (tile-menu.js): what can be done with it here, without dragging
  API.menuRows = (tile) => {
    if (!homeShown() || !tile.closest(".ph,.pf,.pd")) return [];
    const k = keyAt(tile), inDrawer = !!tile.closest(".pd"), name = tile.querySelector(".lt-nm").textContent;
    if (tile.closest(".pf") && !tile.closest(".ph-cell")) return [];           // a computer's copy of an app, not a place on the home
    return [
      ...(inDrawer && !onHome(k) ? [{ icon: "home", text: t("הוספה למסך הבית", "Add to the home"), go: () => { edit(true); act(put(now().all, k, { before: firstFolder() })); buzz(12); } }] : []),
      { icon: "grid", text: t("סידור מסך הבית", "Arrange the home"), go: () => edit(true) },
      ...(!inDrawer && isPlaced(k) ? [{ icon: "x", text: t("הסרה ממסך הבית", "Remove from the home"), small: t("היישום נשאר ברשימת כל היישומים", "The app stays in the list of all apps"), go: () => remove(k, name) }] : []),
    ];
  };
  const firstFolder = () => { const n = now().all.home.find((x) => typeof x !== "string"); return n ? keyOf(n) : null; };
  const remove = (k, name) => act(off(now().all, k), t(`«${name}» ירד ממסך הבית`, `“${name}” is off the home`));

  // held (tile-menu.js): from here a move of the finger takes the tile, and letting go leaves the menu
  API.arm = (tile) => { if (homeShown() && down && !(tile.closest(".pf") && !tile.closest(".ph-cell"))) armed = { ...down, ...at, tile }; };

  const holdFolder = TILE_MENU.hold({
    later: (f, ms) => setTimeout(f, ms), cancel: clearTimeout,
    // a folder's tile, or the empty home: held, the home is arranged — and a folder is in the hand already
    fire(tile) { swallow = true; buzz(12); edit(true); if (tile) armed = { ...down, ...at, tile }; },
  });
  const EMPTY = ".hbar,.hb-scrim,.topbar,.pd,.pf,.modal-ov,.shade,.switcher,.pal-ov,.nav-pill,.he-bar,.he-snack,a,button,input";

  document.addEventListener("pointerdown", (e) => {
    swallow = false; armed = null; down = null;
    if (!e.isPrimary || e.button || !homeShown()) return;
    down = { x: e.clientX, y: e.clientY, id: e.pointerId }; at = { x: e.clientX, y: e.clientY };
    if (!editing) {
      const f = e.target.closest(".ph .pf-tile");
      if (f || (e.pointerType !== "mouse" && !e.target.closest(EMPTY) && !html.classList.contains("folder-on") && !html.classList.contains("drawer-on"))) holdFolder.down(e.clientX, e.clientY, f);
      return;
    }
    const cell = e.target.closest(".ph-cell");
    if (!cell || e.target.closest(".ph-off")) return;
    armed = { ...down, tile: cell.querySelector(".lt") };
    // where the list scrolls, a finger that goes by scrolls it and one that rests a moment takes the tile
    const box = cell.closest(".pf-box,.ph");
    if (e.pointerType !== "mouse" && box && box.scrollHeight > box.clientHeight + 4) {
      const a = armed; a.wait = setTimeout(() => { a.wait = 0; if (armed === a) start(a, a.x, a.y); }, 170);
    }
  }, { passive: true });
  document.addEventListener("pointermove", (e) => {
    holdFolder.move(e.clientX, e.clientY); at = { x: e.clientX, y: e.clientY };
    if (drag) { if (e.pointerId === drag.id) follow(e.clientX, e.clientY); return; }
    if (!armed || e.pointerId !== armed.id || Math.hypot(e.clientX - armed.x, e.clientY - armed.y) < 8) return;
    if (armed.wait) { clearTimeout(armed.wait); armed = null; return; }          // it scrolls
    start(armed, e.clientX, e.clientY);
  }, { passive: true });
  const lift = (e) => { holdFolder.stop(); if (armed && armed.wait) clearTimeout(armed.wait); armed = null; if (drag && e.pointerId === drag.id) drop(e.type === "pointercancel"); };
  for (const ev of ["pointerup", "pointercancel"]) document.addEventListener(ev, lift, { passive: true });
  // a finger that holds a tile moves the tile and not the page under it, wherever the tile's place is by then (a link is
  // not dragged by the browser either). On the three lists themselves: a listener on the page would slow every scroll of it
  const still = (e) => { if (e.cancelable && (drag || (armed && !armed.wait))) e.preventDefault(); };
  document.addEventListener("dragstart", (e) => { if (e.target.closest && e.target.closest(".ph,.pf,.pd")) e.preventDefault(); });

  function start(a, x, y) {
    armed = null;
    const tile = a.tile; if (!tile || !tile.isConnected || !homeShown()) return;
    if (root.TILE_MENU.close) TILE_MENU.close(false);
    const ic = tile.querySelector(".lt-ic").getBoundingClientRect(), from = tile.getBoundingClientRect(), key = keyAt(tile), grid = $1("#content .ph-grid"); if (!key || !grid) return;
    let hole = tile.closest(".ph-cell");
    edit(true);
    const ghost = document.createElement("div");
    ghost.className = "he-ghost";
    ghost.style.cssText = `left:${from.left}px;top:${from.top}px;width:${from.width}px`;
    ghost.appendChild(tile.cloneNode(true));
    document.body.appendChild(ghost);
    if (!hole) {                                                 // out of the drawer: its own place on the home, or a new one
      hole = grid.querySelector(`.ph-cell[data-key="${CSS.escape(key)}"]`);
      if (!hole) { hole = document.createElement("div"); hole.className = "ph-cell"; hole.dataset.key = key; hole.appendChild(tile.cloneNode(true)); grid.appendChild(hole); }
    }
    hole.classList.add("he-hole");
    drag = { id: a.id, key, folder: key.startsWith("f:"), ghost, hole, dx: ic.left + ic.width / 2 - a.x, dy: ic.top + ic.height / 2 - a.y, x0: a.x, y0: a.y, want: "", timer: 0, hot: null };
    swallow = true;
    try { html.setPointerCapture(a.id); } catch (e) { /* the finger already left */ }
    html.classList.add("home-drag");
    buzz(8);
    follow(x, y);
  }
  function follow(x, y) {
    drag.x = x; drag.y = y;
    if (drag.raf) return;
    drag.raf = requestAnimationFrame(() => {
      if (!drag) return;
      drag.raf = 0;
      drag.ghost.style.transform = `translate3d(${drag.x - drag.x0}px,${drag.y - drag.y0}px,0)`;
      aim(drag.x + drag.dx, drag.y + drag.dy);
    });
  }
  // what the tile in the hand is over, and after a moment there — what that does
  function aim(cx, cy) {
    const box = drag.hole.closest(".pf-box");
    if (box) {
      const b = box.getBoundingClientRect();
      if (cx < b.left - 6 || cx > b.right + 6 || cy < b.top - 6 || cy > b.bottom + 6) return intend("out", 220, leaveFolder);
    }
    const grid = drag.hole.parentElement, g = grid.getBoundingClientRect(), px = cx - g.left, py = cy - g.top;
    const cells = [...grid.children], gap = 10;
    const over = cells.find((c) => px >= c.offsetLeft - 2 && px <= c.offsetLeft + c.offsetWidth + 2 && py >= c.offsetTop - gap && py <= c.offsetTop + c.offsetHeight + gap);
    edgeScroll(box || $1("#content .ph"), cy);
    if (over === drag.hole) return intend("", 0, null);
    if (!over) {
      const last = cells[cells.length - 1];
      return last !== drag.hole && py > last.offsetTop - gap && py < g.height + 60 ? intend("end", 160, () => settle(null)) : intend("", 0, null);
    }
    const ic = over.querySelector(".lt-ic"), ox = over.offsetLeft + over.offsetWidth / 2, oy = over.offsetTop + ic.offsetTop + ic.offsetHeight / 2;
    if (!box && !drag.folder && Math.hypot(px - ox, py - oy) < 24) return intend("in:" + over.dataset.key, 260, () => heat(over));
    const after = getComputedStyle(grid).direction === "rtl" ? px < ox : px > ox;
    const before = after ? over.nextElementSibling : over;
    if (before === drag.hole || (before && before.previousElementSibling === drag.hole) || (!before && cells[cells.length - 1] === drag.hole)) {
      return intend("", 0, null);                                // it already stands on that side of it
    }
    intend("at:" + (before ? before.dataset.key : ""), 170, () => settle(before));
  }
  function intend(what, ms, then) {
    if (drag.want === what) return;
    clearTimeout(drag.timer);
    drag.want = what;
    if (drag.hot) { drag.hot.classList.remove("he-hot"); drag.hot = null; }
    if (then) drag.timer = setTimeout(() => { if (drag && drag.want === what) then(); }, ms);
  }
  function heat(cell) { drag.hot = cell; cell.classList.add("he-hot"); buzz(6); }
  function edgeScroll(el, cy) {
    if (!el || el.scrollHeight <= el.clientHeight + 4) return;
    const b = el.getBoundingClientRect(), by = cy < b.top + 40 ? -7 : cy > b.bottom - 40 ? 7 : 0;
    if (by) { el.scrollTop += by; requestAnimationFrame(() => { if (drag && !drag.raf) follow(drag.x, drag.y); }); }
  }
  // the tile's place moves, and its neighbours slide to theirs
  function settle(before, grid) {
    const to = grid || drag.hole.parentElement, all = new Set([...to.children, ...drag.hole.parentElement.children]);
    const was = new Map([...all].map((c) => [c, c.getBoundingClientRect()]));
    to.insertBefore(drag.hole, before);
    drag.want = "";
    if (calm()) return;
    for (const [c, r] of was) {
      if (c === drag.hole || !c.isConnected) continue;
      const n = c.getBoundingClientRect(), dx = r.left - n.left, dy = r.top - n.top;
      if (dx || dy) c.animate([{ transform: `translate(${dx}px,${dy}px)` }, { transform: "none" }], { duration: 240, easing: "cubic-bezier(.2,.8,.2,1)" });
    }
  }
  function leaveFolder() {
    const grid = $1("#content .ph-grid"), folder = grid.querySelector(`.ph-cell[data-key="${CSS.escape("f:" + folderNow())}"]`);
    settle(folder ? folder.nextElementSibling : null, grid);
    setFolder(false);
    follow(drag.x, drag.y);                                      // the finger rests: what is under it now is the home's
  }
  function drop(cancelled) {
    const d = drag, all = now().all;
    clearTimeout(d.timer); cancelAnimationFrame(d.raf || 0);
    let next = null, into = null;
    if (!cancelled) {
      const box = d.hole.closest(".pf-box"), after = d.hole.nextElementSibling, before = after ? after.dataset.key : null;
      if (d.hot) {
        const target = d.hot.dataset.key; into = d.hot;
        next = target.startsWith("f:") ? put(all, d.key, { into: target.slice(2) }) : join(all, target, d.key, suggest(target, d.key));
      } else if (d.folder) next = moveFolder(all, d.key.slice(2), before);
      else if (!box || folderNow()) next = put(all, d.key, box ? { into: folderNow(), before } : { before });
    }
    const to = ((into || d.hole).querySelector(".lt-ic")).getBoundingClientRect(), ic = d.ghost.querySelector(".lt-ic").getBoundingClientRect();
    const tx = d.x - d.x0 + (to.left + to.width / 2) - (ic.left + ic.width / 2), ty = d.y - d.y0 + (to.top + to.height / 2) - (ic.top + ic.height / 2);
    let ended = false;
    const end = () => {
      if (ended) return; ended = true;
      drag = null;
      d.ghost.remove(); d.hole.classList.remove("he-hole"); if (d.hot) d.hot.classList.remove("he-hot");
      html.classList.remove("home-drag");
      if (next && JSON.stringify(next) !== JSON.stringify(all)) save(next);
      redraw();                                                  // and whatever was waiting for the hand
      if (into) buzz(10);
    };
    if (calm() || d.x === undefined) return end();
    d.ghost.classList.add("he-land");
    d.ghost.style.transform = `translate3d(${tx}px,${ty}px,0)${into ? " scale(.35)" : ""}`;
    if (into) d.ghost.style.opacity = "0";
    setTimeout(end, 200);
  }
  // two apps of one group name their folder; two of different ones are «תיקייה», and its name is written over
  function suggest(a, b) {
    const by = (k) => { const e = homeModel().kinds.find((x) => kindOf(x.tile) === k); return e ? groupOf(e.tile) : ""; };
    return by(a) && by(a) === by(b) ? groupName(by(a)) : "";
  }

  // a tap while arranging: «−» takes the app off, a folder opens, an app does nothing, and the empty home ends it
  document.addEventListener("click", (e) => {
    if (swallow) { swallow = false; e.preventDefault(); e.stopPropagation(); return; }
    if (!editing || !homeShown()) return;
    const minus = e.target.closest(".ph-off");
    if (minus) { e.preventDefault(); e.stopPropagation(); const c = minus.closest(".ph-cell"); return void remove(c.dataset.key, c.querySelector(".lt-nm").textContent); }
    if (e.target.closest(".ph-cell a.lt")) { e.preventDefault(); e.stopPropagation(); return; }
    if (!e.target.closest(".ph-cell,.pf,.he-bar,.he-snack,.modal-ov")) { e.preventDefault(); e.stopPropagation(); edit(false); }
  }, true);
  // the arrows move the tile that has the focus, for a hand that does not drag
  document.addEventListener("keydown", (e) => {
    if (!editing) return;
    if (e.key === "Escape" && !html.classList.contains("folder-on")) { e.preventDefault(); return void edit(false); }
    const cell = e.target.closest && e.target.closest(".ph-cell"), rtl = html.dir !== "ltr";
    const by = { ArrowLeft: rtl ? 1 : -1, ArrowRight: rtl ? -1 : 1, ArrowUp: -4, ArrowDown: 4 }[e.key];
    if (!cell || !by) return;
    e.preventDefault();
    const list = [...cell.parentElement.children], i = list.indexOf(cell), to = Math.max(0, Math.min(list.length - 1, i + by));
    if (to === i) return;
    const before = list[to + (to > i ? 1 : 0)], key = cell.dataset.key, bk = before ? before.dataset.key : null, box = cell.closest(".pf");
    act(key.startsWith("f:") ? moveFolder(now().all, key.slice(2), bk) : put(now().all, key, box ? { into: folderNow(), before: bk } : { before: bk }));
    const again = $1(`${box ? "#phoneFolder" : ".ph"} .ph-cell[data-key="${CSS.escape(key)}"] .lt`); if (again) again.focus({ preventScroll: true });
  });
  // a folder's name, written over in the open folder
  document.addEventListener("change", (e) => {
    if (!e.target.matches || !e.target.matches("input.pf-name")) return;
    const f = folderNow(); if (!f) return;
    save(rename(now().all, f, e.target.value));
    const n = nameOf(now().all.home.find((x) => x.f === f), t), tile = $1(`#content .pf-tile[data-folder="${CSS.escape(f)}"] .lt-nm`);
    e.target.value = n; if (tile) tile.textContent = n;
    const box = $1("#phoneFolder"); if (box) box.setAttribute("aria-label", n);
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.matches && e.target.matches("input.pf-name")) { e.preventDefault(); e.target.blur(); } });
  window.addEventListener("popstate", () => { const s = history.state; if (editing && !(s && (s.homeEdit || s.folder))) edit(false, true); });
  window.addEventListener("hashchange", () => { if (editing) edit(false, true); const s = $1(".he-snack"); if (s) s.remove(); });
  window.addEventListener("resize", () => { if (homeShown() && !drag) API.drawn(); });
})(typeof window !== "undefined" ? window : globalThis);
