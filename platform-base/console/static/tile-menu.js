/* A LONG PRESS ON AN APP'S TILE (the owner, msg 9377, DGO-4754: «צריך אפשרות ללחוץ לחיצה ארוכה על היישומים בקונסולה
   ואפשרות שם להעביר יישום למחשב אחר»). Held for half a second — or a right click, or the keyboard's menu key — a tile
   of the home, the drawer, a folder or an office's page offers what can be done with it: open it, or move it to
   another computer. The press that opened the menu never opens the app too.

   MOVING IS NOT WRITTEN HERE. The apps screen owns it (app-management: the offices that can take the app, the room
   each one measures, the data, the progress), so «העברה» opens that screen with the question already asked
   (`?app=<id>&do=move`). And an app is moved from the office it RUNS on, never over a link — app-management refuses
   that by design — so for another computer's tile it is that computer's own console that opens (`remote.console`,
   from the herd's file). A computer with no console on the internet is said, not offered.

   ON THE PHONE'S HOME the menu also arranges it (home-layout.js, msg 9475): its rows are that file's, and a finger that
   moves after the hold takes the tile instead — the menu closes and the tile is in the hand. While the home is being
   arranged a tile moves at a touch, so nothing is held for a menu then.

   Loaded before home-layout.js and app.js, whose names (MODULES, remoteInfo, modName…) are read only when a person presses. */
(function (root) {
  "use strict";
  const HOLD_MS = 500, SLOP = 10;

  // what a tile offers: pure, so test_tile_menu.mjs runs it without a browser. The app is named by its TILE's id at the
  // office it runs on — what /api/modules knows; the apps screen finds the app by its own id or by its tile's.
  function moveOf(m, modules) {
    const q = (id) => `?app=${encodeURIComponent(id)}&do=move`;
    const r = m && m.remote && typeof m.remote === "object" ? m.remote : null;
    if (r) return r.console ? { href: `https://${r.console}/go/apps${q(r.module_id || String(m.id).split(".")[0])}` }
      : r.herd === true ? { why: "no-console" } : {};      // a client's office, or a guest's: theirs to run
    if (!m || m.id === "apps" || !modules.some((x) => x.id === "apps" && !x.remote)) return {};   // no apps screen for this person
    return { href: `#/m/apps/${q(m.id)}` };
  }

  // one finger, held in its place: `fire` once, and nothing after it moved, lifted or a second finger came
  function hold({ fire, later, cancel }) {
    let at = null, timer = 0;
    const stop = () => { if (timer) cancel(timer); timer = 0; at = null; };
    return {
      down(x, y, arg) { stop(); at = { x, y }; timer = later(() => { timer = 0; at = null; fire(arg); }, HOLD_MS); },
      move(x, y) { if (at && Math.hypot(x - at.x, y - at.y) > SLOP) stop(); },
      stop,
    };
  }

  root.TILE_MENU = { moveOf, hold, HOLD_MS, SLOP };
  if (typeof document === "undefined") return;

  /* global MODULES, remoteInfo, officeName, modName, mIcon, esc, t */
  const TILE = "a.lt[data-hid]";
  let eat = false, open = null;

  function close(back) {
    if (!open) return;
    const { el, from } = open;
    open = null;
    el.remove();
    if (back && from.isConnected) from.focus({ preventScroll: true });
  }

  function show(tile) {
    const m = MODULES.find((x) => x.id === tile.dataset.hid);
    if (!m || open) return;
    const r = remoteInfo(m), move = moveOf(m, MODULES);
    const where = r ? officeName(r) : t("הלשכה הזאת", "This DGO");
    const rows = root.HOME_LAYOUT && HOME_LAYOUT.menuRows ? HOME_LAYOUT.menuRows(tile) : [];
    const el = document.createElement("div");
    el.className = "modal-ov tile-menu";
    el.innerHTML = `<div class="tm-box" role="menu" tabindex="-1" aria-label="${esc(modName(m))}">` +
      `<div class="tm-head"><span class="tm-ic">${mIcon(m.icon)}</span><span class="tm-tx"><b dir="auto">${esc(modName(m))}</b><small dir="auto">${esc(where)}</small></span></div>` +
      `<a class="tm-act" role="menuitem" href="#/m/${esc(m.id)}">${mIcon("external")}<span>${t("פתיחה", "Open")}</span></a>` +
      (move.href ? `<a class="tm-act" role="menuitem" data-move href="${esc(move.href)}">${mIcon("server")}<span>${t("העברה למחשב אחר", "Move to another computer")}` +
          (r ? `<small>${t(`נפתח בקונסולה של ${esc(where)}`, `Opens in the console of ${esc(where)}`)}</small>` : "") + `</span></a>`
        : move.why ? `<p class="tm-why">${t(`העברה של היישום הזה נעשית מהקונסולה של ${esc(where)}, ואין לה כתובת באינטרנט.`,
            `This app is moved from the console of ${esc(where)}, which has no address on the internet.`)}</p>` : "") +
      rows.map((x, i) => `<button type="button" class="tm-act" role="menuitem" data-row="${i}">${mIcon(x.icon)}<span>${esc(x.text)}${x.small ? `<small>${esc(x.small)}</small>` : ""}</span></button>`).join("") +
      `</div>`;
    el.addEventListener("click", (e) => {
      const a = e.target.closest(".tm-act");
      if (a && a.dataset.row) { close(false); rows[a.dataset.row].go(); return; }
      if (a) { if (!e.ctrlKey && !e.metaKey && !e.shiftKey) close(false); return; }      // its own link does the rest
      if (e.target === el) close(true);
    });
    el.addEventListener("keydown", (e) => {
      const acts = [...el.querySelectorAll(".tm-act")], i = acts.indexOf(document.activeElement);
      const back = e.key === "ArrowUp" || (e.key === "Tab" && e.shiftKey);
      if (e.key === "Escape") { e.stopPropagation(); close(true); }
      else if (back || e.key === "ArrowDown" || e.key === "Tab") { e.preventDefault(); acts[back ? (i > 0 ? i : acts.length) - 1 : (i + 1) % acts.length].focus(); }
    });
    document.body.appendChild(el);
    open = { el, from: tile };
    el.querySelector(".tm-box").focus({ preventScroll: true });      // the menu itself: no row is marked before a key asks
  }

  root.TILE_MENU.close = close;
  const arranging = () => !!(root.HOME_LAYOUT && HOME_LAYOUT.editing && HOME_LAYOUT.editing());

  const press = hold({
    later: (f, ms) => setTimeout(f, ms), cancel: clearTimeout,
    fire(tile) { if (!tile.isConnected || arranging()) return; eat = true; if (root.HOME_LAYOUT && HOME_LAYOUT.arm) HOME_LAYOUT.arm(tile); if (navigator.vibrate) try { navigator.vibrate(12); } catch (e) { /* not allowed */ } show(tile); },
  });
  document.addEventListener("pointerdown", (e) => {
    eat = false;
    const tile = e.pointerType !== "mouse" && e.isPrimary ? e.target.closest(TILE) : null;
    if (tile) press.down(e.clientX, e.clientY, tile); else press.stop();
  }, { passive: true });
  document.addEventListener("pointermove", (e) => press.move(e.clientX, e.clientY), { passive: true });
  for (const ev of ["pointerup", "pointercancel"]) document.addEventListener(ev, press.stop, { passive: true });
  document.addEventListener("scroll", press.stop, { passive: true, capture: true });
  // the browser's own menu of a link would stand over ours: a right click, the menu key, and Android's own long press
  document.addEventListener("contextmenu", (e) => {
    const tile = e.target.closest && e.target.closest(TILE);
    if (!tile && !(open && open.el.contains(e.target))) return;
    e.preventDefault();
    press.stop();
    if (!tile || arranging()) return;
    // Android's own long press can come before ours: the finger is still down, so a move takes the tile then too
    if (e.pointerType && e.pointerType !== "mouse") { eat = true; if (root.HOME_LAYOUT && HOME_LAYOUT.arm) HOME_LAYOUT.arm(tile); }
    show(tile);
  });
  // the finger lifting off the tile it held is a click on it: that one click is ours, before the shell hears it
  document.addEventListener("click", (e) => { if (!eat) return; eat = false; e.preventDefault(); e.stopPropagation(); }, true);
  window.addEventListener("hashchange", () => close(false));
})(typeof window !== "undefined" ? window : globalThis);
