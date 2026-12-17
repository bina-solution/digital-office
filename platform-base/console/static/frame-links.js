/* frame-links.js — a link INSIDE an embedded app that names the CONSOLE is the shell's to open.
 *
 * WHAT WAS MEASURED (2026-10-12, DGO-501/ui2-060). The office's own task tool hands the owner
 * `http://console.<host>/#/m/project-pln/bina/projects/<id>/issues/<id>`, and it arrives inside an
 * app's frame — the chat, a document, a notification. An `<a>` in that frame is SAME-ORIGIN (every
 * embedded app is proxied under `/a/<id>/` on this very host), so the browser's default action
 * navigated the FRAME: the chat window turned into the console, and the desk never moved. Measured
 * on the live office: the frame went from `/a/bina/` to `/#/m/project-pln/…` with the desktop
 * unchanged. The owner asked for the opposite, in these words: «הכל באותו דסקטופ כשרק הקישור משתנה
 * בלי שנוצר דף חדש בכרום».
 *
 * WHY ONE PLACE. The shell already knows how to move itself — setting the top-level hash is what a
 * copied link does, and route() turns it into a window (desktop) or the content frame (classic). So
 * the fix is not "every app learns to ask the shell"; it is "the frame stops eating the click", and
 * that belongs where the frames are loaded: here, for every app, once.
 *
 * WHAT IS A CONSOLE LINK, EXACTLY — the console's own origin, pathname `/`, and a `#/…` fragment.
 * An app's own links live under `/a/<id>/` and are never touched; an external site, a download and
 * a link that asks for its own tab (ctrl/⌘/middle-click) stay the browser's.
 *
 * The half that can be held without a browser is `isConsoleLink` and `wantsOwnTab`
 * (platform-base/console/test_frame_links.mjs); the live half is a console driven on a deep link
 * (scripts/ui-coverage/desktop-links.py).
 */
(function () {
  "use strict";

  function isConsoleLink(href, origin) {
    if (typeof href !== "string" || !href) return false;
    let u;
    try { u = new URL(href, origin); } catch (e) { return false; }
    if (String(u.origin) !== String(origin)) return false;
    // the console is served at its ROOT — which is the mount point when this shell is framed by
    // another office's console (`window.DGO_MOUNT`, mount.js), and "/" otherwise.
    var root = (window.DGO_MOUNT || "") + "/";
    if (u.pathname !== root && u.pathname !== "") return false;
    return /^#\/[^#]*$/.test(u.hash || "");
  }

  // A LINK THAT SENDS THE WHOLE WINDOW TO ANOTHER APP (DGO-3149). `<a href="/a/browser42/" target="_top">` in an app's
  // frame puts that app's bare page where the console was: the desk and its windows gone, and in the Digital Office
  // app — no address bar, no back button — no way back at all. The owner pressed Internic's «תצוגת הדפדפן» and was
  // left there. Five apps link to another app that way (telegram's account, computers, connections, meetings, social
  // networks). Such a link — target _top or _parent, to `/a/<alias>/<tail>` on this console — is the shell's to open,
  // as that app's own screen: `#/m/<alias><tail>`, which route() opens as a window on the desk or in the frame. A link
  // that carries a #fragment of its own is left as it was (two fragments do not make one address), and so is an app's
  // link to ITSELF (`from`: the frame's own path) — its sign-in or sign-out, a page that will not be framed.
  function appRouteOf(href, target, origin, from) {
    if (!/^_(top|parent)$/i.test(String(target || ""))) return "";
    let u;
    try { u = new URL(href, origin); } catch (e) { return ""; }
    if (String(u.origin) !== String(origin) || u.hash) return "";
    const base = (window.DGO_MOUNT || "") + "/a/";
    if (u.pathname.indexOf(base) !== 0) return "";
    const m = /^([a-z0-9][a-z0-9._-]*)(\/[^#]*)?$/i.exec(u.pathname.slice(base.length));
    if (!m) return "";
    const own = String(from || "");
    if (own === base + m[1] || own.indexOf(base + m[1] + "/") === 0) return "";
    const tail = m[2] && m[2] !== "/" ? m[2].replace(/\/$/, "") : "";
    return "#/m/" + m[1] + tail + u.search;
  }

  // THE OFFICE'S ONE LINK, `/go/<ref>` (links.py, DGO-1433), in an app's frame (DGO-3149). An app's ref —
  // `/go/<tile>[/<route>]`: `browser42`, `bina-claude.hp-laptop` — is the shell's route `#/m/<tile>[/<route>]`, the same
  // 302 the console's /go/ answers, opened in place as a console link is: followed, the frame would load the console
  // inside itself, and through _top the whole office would load again. A work item's key, in any case, and a meeting
  // (`/go/DGO-1433`, `/go/dgo-1433`, `/go/meet/<room>`) are the server's to resolve, and a link that asks for a new tab
  // keeps it. links.py takes a name shaped like a key for the tile of that name when there is one (`sms-019`): so does
  // this, by `isTile`.
  function goRouteOf(href, target, origin, isTile) {
    if (!/^(|_self|_top|_parent)$/i.test(String(target || ""))) return "";
    let u;
    try { u = new URL(href, origin); } catch (e) { return ""; }
    if (String(u.origin) !== String(origin) || u.hash) return "";
    const base = (window.DGO_MOUNT || "") + "/go/";
    if (u.pathname.indexOf(base) !== 0) return "";
    const m = /^([a-z0-9][a-z0-9._-]*)(\/[^#]*)?$/.exec(u.pathname.slice(base.length));
    if (!m || m[1] === "meet") return "";
    if (/^[a-z][a-z0-9]{1,9}-[0-9]{1,7}$/.test(m[1]) && !(typeof isTile === "function" && isTile(m[1]))) return "";
    const tail = m[2] && m[2] !== "/" ? m[2].replace(/\/$/, "") : "";
    return "#/m/" + m[1] + tail + u.search;
  }

  // A person who holds ctrl/⌘/shift, or clicks with the middle button, asked for their own tab —
  // and that is a request the shell does not overrule.
  function wantsOwnTab(e) {
    return !!(e && (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || (e.button || 0) > 0));
  }

  function attach(win, open) {
    // `win` is a frame's window. Cross-origin frames cannot be read at all — the try/catch IS the
    // rule: an app on its own host (Plane, the forge) is not ours to intercept, and its own
    // navigation is not this bug.
    let doc;
    try { doc = win && win.document; } catch (e) { return false; }
    if (!doc || doc.__binaFrameLinks) return false;
    doc.__binaFrameLinks = true;
    doc.addEventListener("click", function (e) {
      const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
      if (!a) return;
      let to = isConsoleLink(a.href, location.origin) ? a.href : "";
      if (!to) {
        // a.href: resolved against the app's own page; its target, or the page's `<base target>` when it names none
        const b = a.getAttribute("target") ? null : doc.querySelector("base[target]");
        const tgt = a.getAttribute("target") || (b && b.getAttribute("target")) || "";
        const from = doc.location ? doc.location.pathname : "";
        // the shell's tiles (app.js `MODULES`, a binding of the page's, not of window)
        const isTile = id => typeof MODULES !== "undefined" && Array.isArray(MODULES) && MODULES.some(x => x && x.id === id);
        const r = appRouteOf(a.href, tgt, location.origin, from) || goRouteOf(a.href, tgt, location.origin, isTile);
        if (r) to = location.origin + (window.DGO_MOUNT || "") + "/" + r;
      }
      if (!to) return;
      if (wantsOwnTab(e)) return;
      e.preventDefault();
      open(to);
    });
    return true;
  }

  // Every frame the shell or the desktop loads — the capture phase catches an iframe's load, which
  // does not bubble, and every load re-attaches because a navigation replaces the document.
  function watch(open) {
    const one = (f) => { try { if (f && f.contentWindow) attach(f.contentWindow, open); } catch (e) { /* cross-origin */ } };
    document.addEventListener("load", (e) => {
      if (e.target && e.target.tagName === "IFRAME") one(e.target);
    }, true);
    document.querySelectorAll("iframe").forEach(one);
  }

  window.BinaFrameLinks = { isConsoleLink, appRouteOf, goRouteOf, wantsOwnTab, attach, watch };
})();
