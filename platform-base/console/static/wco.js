/* wco.js — the office in a desktop window whose own bar IS the window's title bar (DGO-3149).
 *
 * The owner, 2026-12-10, of the Digital Office app's window: «הפס הזה למעלה נראה ממש גרוע … ברוב האפליקציות דסקטופ
 * שאני רואה זה בלי הקו הזה, תראה איך זה בקלוד». Claude, Teams, VS Code, Edge draw no title bar of the system's: the
 * system's window buttons stand over the top of the app's own page, and the app's own bar is where the window is held,
 * moved, snapped and double-clicked to maximise. That is the standard — Window Controls Overlay (a PWA's
 * `display_override`, Electron's `titleBarOverlay`) — and it tells the page where the buttons are:
 * `navigator.windowControlsOverlay` (visible, getTitlebarAreaRect, geometrychange) and `env(titlebar-area-*)`.
 *
 * While the buttons are over this page, <html> has the class `wco` and three numbers:
 *   --wco-h   the title bar's height (the buttons' own)
 *   --wco-l   the room the buttons take at the window's left edge (0 when they stand at the right)
 *   --wco-r   the room they take at its right edge
 * and every bar of the shell (the desk's, the classic topbar) keeps clear of them and is the window's handle
 * (`app-region: drag`, its buttons `no-drag`) — desktop.css and style.css say how. `BinaWco.rect()` hands the same
 * numbers to a script (desktop.js applyBarGeom), and `BinaWco.on(fn)` calls fn whenever they change.
 *
 * The buttons' ink is the bar's (the desk's sky ink, the classic bar's ink, dark or light): told to the Digital
 * Office app through its bridge (dgoDesktop.setCaption, version 2+), the one program that can recolour them.
 * Anywhere else — a browser tab, a phone, an older app — `wco` is never set and nothing here changes anything.
 */
(function () {
  "use strict";
  // the buttons stand over the window's own page, never over a console framed inside it (another office's, through a
  // DGO Extend link, in this one's desk): a framed console keeps its bar where it is
  let top = true;
  try { top = window.top === window; } catch (e) { top = false; }
  const o = top ? navigator.windowControlsOverlay : null;
  const root = document.documentElement;
  const subs = [];
  let rect = null, told = "";

  function hex(c) {
    const m = /rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/.exec(c || "");
    if (!m) return "";
    return "#" + [m[1], m[2], m[3]].map(n => Number(n).toString(16).padStart(2, "0")).join("");
  }
  // the ink of the bar the buttons stand on: the desk's when it is up, else the classic topbar's
  function inkNow() {
    const b = document.querySelector(".dk .dk-bar") || document.querySelector(".topbar");
    return b ? hex(getComputedStyle(b).color) : "";
  }
  function tellInk() {
    const d = window.dgoDesktop;
    if (!rect || !d || !(d.version >= 2) || typeof d.setCaption !== "function") return;
    const ink = inkNow();
    if (!ink || ink === told) return;
    told = ink;
    try { d.setCaption({ symbol: ink }); } catch (e) { /* an app that cannot: its own default ink */ }
  }

  function apply() {
    const on = !!(o && o.visible);
    root.classList.toggle("wco", on);
    if (!on) {
      rect = null;
      ["--wco-h", "--wco-l", "--wco-r"].forEach(p => root.style.removeProperty(p));
    } else {
      // the rectangle is the page's own, beside the app's rail of offices too (measured, DGO-3149: a page 1242 wide
      // beside the rail is told x 0, width 1105 — the buttons' 137 at its right)
      const r = o.getTitlebarAreaRect();
      const W = root.clientWidth || window.innerWidth;
      rect = { height: Math.round(r.height), left: Math.max(0, Math.round(r.x)), right: Math.max(0, Math.round(W - (r.x + r.width))) };
      root.style.setProperty("--wco-h", rect.height + "px");
      root.style.setProperty("--wco-l", rect.left + "px");
      root.style.setProperty("--wco-r", rect.right + "px");
    }
    subs.forEach(fn => { try { fn(rect); } catch (e) { console.error("[wco]", e); } });
    tellInk();
  }

  window.BinaWco = {
    rect: () => rect,
    on: fn => { if (typeof fn === "function" && !subs.includes(fn)) subs.push(fn); },
    // the shell calls this when what is under the buttons changes (the desk came or went, the theme turned)
    ink: () => { told = ""; tellInk(); },
  };
  if (o) o.addEventListener("geometrychange", apply);
  // the page's width changed alone — the app's rail of offices came or went beside it: measured again
  if (o) window.addEventListener("resize", apply);
  // the theme turns the bar's ink: the buttons follow
  if (window.matchMedia) {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    if (mq.addEventListener) mq.addEventListener("change", () => setTimeout(() => window.BinaWco.ink(), 50));
  }
  apply();
  // the bars are drawn after this script: their ink is read once they are there
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => setTimeout(tellInk, 0));
  window.addEventListener("load", () => window.BinaWco.ink());
})();
