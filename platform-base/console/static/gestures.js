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

  // The hand on a strip. `on(kind)` is told each swipe; a swipe's own click (the browser still sends one when the
  // finger lifts over a tab) is swallowed, so a swipe never also opens the tab it ended on.
  // The swallowing has a deadline, not a flag: a touch swipe may send no click at all, and a flag left up would eat the
  // next Enter on a tab, which comes with no pointerdown to clear it (the second reader).
  // A swipe up whose finger rested before it lifted is told as "hold" — a Pixel's swipe up and hold, the recents
  // (msg 2255); a swipe up that flies off is "up", the home.
  function strip(node, on) {
    let x0 = 0, y0 = 0, id = null, eatUntil = 0, lx = 0, ly = 0, still = 0;
    node.style.touchAction = "none";
    node.addEventListener("pointerdown", (e) => {
      id = e.pointerId; x0 = lx = e.clientX; y0 = ly = e.clientY; still = e.timeStamp; eatUntil = 0;
    });
    node.addEventListener("pointermove", (e) => {
      if (e.pointerId !== id || Math.abs(e.clientX - lx) + Math.abs(e.clientY - ly) <= 6) return;
      lx = e.clientX; ly = e.clientY; still = e.timeStamp;
    });
    node.addEventListener("pointerup", (e) => {
      if (e.pointerId !== id) return;
      id = null;
      let k = kind(e.clientX - x0, e.clientY - y0);
      if (k === "up" && e.timeStamp - still >= HOLD_MS) k = "hold";
      if (k) { eatUntil = e.timeStamp + 400; on(k); }
    });
    node.addEventListener("pointercancel", () => { id = null; });
    node.addEventListener("click", (e) => {
      if (e.timeStamp <= eatUntil) { eatUntil = 0; e.preventDefault(); e.stopPropagation(); }
    }, true);
  }

  window.BinaGestures = { step, kind, strip, WALK_MS, SWIPE_PX, TUCK_MS, HOLD_MS };
})(window);
