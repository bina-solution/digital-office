/* gestures.js — the phone's bar moves like a Pixel's: a swipe along it goes to the app before, a swipe up opens the
 * open apps, and inside an app the bar tucks away to a thin handle that brings it back (DGO-1883).
 *
 * The owner, 2026-11-12 (msg 918): «מצב מובייל … כמו כל הניווט של אנדרואיד עם ניווט תחתון שגם נעלם לפעמים, והחלקה
 * ימינה שמאלה למעבר בין אפלקציות פתוחות בתכלס כמו מערכת הפעלה של פיקסל». The shell already kept the open apps
 * (app.js OPEN, most recent first) and the sheet that shows them («פתוחים»); what was missing was the hand.
 *
 * WHERE THE HAND IS. An app is a frame, and a frame's touches never reach this page — so, as on Android, the gestures
 * live on the system's own strip: the bar, and the handle that stands in for it when it is tucked. Nothing inside an
 * app is taken from it (its own horizontal swipes, its own scroll).
 *
 * THE WALK. Android's quick switch: one swipe goes to the app before; swipes that follow within WALK_MS keep walking
 * the SAME order (taken at the first swipe — opening an app reorders the list, and a walk that re-read it would only
 * ever toggle between two), and the other direction walks back. After a pause the next swipe starts again from the
 * app in view. `step` is that rule and nothing else — no DOM — so test_gestures.mjs reads it on its own.
 */
(function (window) {
  const WALK_MS = 2500;     // swipes closer than this are one walk
  const SWIPE_PX = 44;      // a move shorter than this is a tap
  const TUCK_MS = 5000;     // an app left alone this long tucks the bar away
  const HOLD_MS = 240;      // a swipe up whose finger rests this long before it lifts is «up and hold»: Pixel's recents

  // `open`: the open apps' ids, most recent first · `cur`: the app in view ("" the home) · `walk`: the walk so far, or
  // null · `dir`: +1 the app before (a swipe to the right, as on Android), -1 back toward the newer.
  // → {id, walk}: the app to open and the walk to keep, or null when there is nothing that way.
  function step(open, cur, walk, dir, now) {
    // a walk goes on from wherever the person IS in it (a tap on «פתוחים» mid-walk is a place in it too); from the
    // home, or after a pause, a new one is taken — at -1 from the home, so the first swipe opens open[0]
    const snap = walk && now - walk.t <= WALK_MS && (walk.snap.includes(cur) || !cur) ? walk.snap : open.slice();
    const at = snap.indexOf(cur) + (dir > 0 ? 1 : -1);
    if (at < 0 || at >= snap.length) return null;
    return { id: snap[at], walk: { snap, t: now } };
  }

  // What a finger did, from where it went down to where it came up: "next" / "prev" along the strip, "up", or "" (a tap,
  // or a move too slanted to be either — it stays a tap's business).
  function kind(dx, dy) {
    const ax = Math.abs(dx), ay = Math.abs(dy);
    if (ax >= SWIPE_PX && ax > 1.5 * ay) return dx > 0 ? "prev" : "next";
    if (-dy >= SWIPE_PX * 0.75 && ay > 1.5 * ax) return "up";
    return "";
  }

  // Which way a drag on the handle is going, once it is going somewhere: "x" along it, "y" up, null not yet (or down,
  // which is nothing here). Decided once per drag, by the first 10 px, as the simulation's `drag` does.
  function axis(dx, dy) {
    if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return null;
    return Math.abs(dx) > Math.abs(dy) ? "x" : dy < 0 ? "y" : null;
  }

  // Where the app stands while a finger drags the handle — the approved simulation's numbers (pixel-mode-mock.src.html,
  // the bottom zone's `move`): along it the app follows at 0.9 of the finger and gives up to 6% of its size, or a
  // quarter of the way when no app is that way (it springs back); up, it rises at a third of the finger and shrinks
  // toward half as the finger nears 55% of the screen's height. → {x, y, s}: px, px and the scale.
  function pose(ax, dx, dy, w, h, can) {
    if (ax === "x") return { x: dx * (can ? 0.9 : 0.25), y: 0, s: 1 - Math.min(0.06, Math.abs(dx) / 2000) };
    if (ax === "y") {
      const g = Math.min(1, Math.max(0, -dy / (h * 0.55)));
      return { x: dx * 0.3, y: Math.min(0, dy) * 0.35, s: 1 - 0.5 * g };
    }
    return { x: 0, y: 0, s: 1 };
  }

  // The hand on a strip. `on(kind)` is told each swipe; a swipe's own click (the browser still sends one when the
  // finger lifts over a tab) is swallowed, so a swipe never also opens the tab it ended on.
  // The swallowing has a deadline, not a flag: a touch swipe may send no click at all, and a flag left up would eat the
  // next Enter on a tab, which comes with no pointerdown to clear it (the second reader).
  // A swipe up whose finger rested before it lifted is told as "hold" — a Pixel's swipe up and hold, the recents
  // (msg 2255); a swipe up that flies off is "up", the home.
  // `follow(dx, dy, end)`, when given, is told where the finger is on every move (`end` undefined), and once when it
  // lifts, with what that was (`end` the kind, "" a tap or a slant) — before `on`, so what follows the finger knows the
  // way it is going (DGO-1883: the app moves under the finger, as the approved simulation's). Once the finger moves,
  // the strip holds the pointer: one that leaves it over an app's frame is still its own until it lifts. Not before —
  // a tap is a tap's, and a strip with links in it (the desk's bar, the home's bar) keeps their clicks.
  function strip(node, on, follow) {
    let x0 = 0, y0 = 0, id = null, eatUntil = 0, lx = 0, ly = 0, still = 0, held = false;
    node.style.touchAction = "none";
    node.addEventListener("pointerdown", (e) => {
      id = e.pointerId; x0 = lx = e.clientX; y0 = ly = e.clientY; still = e.timeStamp; eatUntil = 0; held = false;
    });
    node.addEventListener("pointermove", (e) => {
      if (e.pointerId !== id) return;
      if (!held && Math.abs(e.clientX - x0) + Math.abs(e.clientY - y0) > 6) {
        held = true;
        try { node.setPointerCapture(id); } catch (err) { /* a pointer the browser no longer has */ }
      }
      if (follow) follow(e.clientX - x0, e.clientY - y0);
      if (Math.abs(e.clientX - lx) + Math.abs(e.clientY - ly) <= 6) return;
      lx = e.clientX; ly = e.clientY; still = e.timeStamp;
    });
    node.addEventListener("pointerup", (e) => {
      if (e.pointerId !== id) return;
      id = null;
      let k = kind(e.clientX - x0, e.clientY - y0);
      if (k === "up" && e.timeStamp - still >= HOLD_MS) k = "hold";
      if (follow) follow(e.clientX - x0, e.clientY - y0, k);
      if (k) { eatUntil = e.timeStamp + 400; on(k); }
    });
    node.addEventListener("pointercancel", (e) => {
      if (e.pointerId !== id) return;
      id = null;
      if (follow) follow(0, 0, "");
    });
    node.addEventListener("click", (e) => {
      if (e.timeStamp <= eatUntil) { eatUntil = 0; e.preventDefault(); e.stopPropagation(); }
    }, true);
  }

  window.BinaGestures = { step, kind, axis, pose, strip, WALK_MS, SWIPE_PX, TUCK_MS, HOLD_MS };
})(window);
