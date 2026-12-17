// Where the app's window is — always somewhere a person can see it and take hold of it.
//
// WHY (the owner, 2026-12-03, at the HP: «החלון לא נפתח כמו שצריך … חייב להיות ברמה הכי גבוה של יישומי דסקטופ … הכל
// יציב ומושלם»). Measured that evening on the installed app: its window was a NORMAL window whose place was
// (-32000,-32000) — the point Windows keeps minimised windows at — in its smallest size; the taskbar showed the app
// running and pressing it showed nothing. The app had kept that place (offices.json bounds -25600,-25600 at 125%)
// and nothing in it ever asked whether a place is on a screen once the window existed. How the place was first
// spoiled is not proven (minimise, hide and show by the app keep it right — measured; a display change while
// minimised is the suspect). So the rule does not depend on the cause: a place is KEPT only while a person could
// reach the window there, a window is MADE only at such a place, and whenever the window is asked for — the tray,
// a second start of the app, a link — or the screens change, a window nobody can reach is brought back.
//
// Pure: screens are handed in as their work areas ({x, y, width, height}, as Electron's screen gives them). main.js
// is the only caller; tests in test/place.test.mjs.
'use strict';

// what must be on a screen for a person to find the window and move it: this much of its title bar's width, and its
// top edge inside the work area (a window whose top is above the screen, or below its last 40 px, cannot be dragged)
const REACH = { width: 120, top: 40 };

const isBox = (b) => !!b && [b.x, b.y, b.width, b.height].every(Number.isFinite) && b.width > 0 && b.height > 0;

/** Whether a person can see a window at `b` and take hold of its title bar on one of the work areas. */
function reachable(b, areas) {
  if (!isBox(b)) return false;
  return (areas || []).filter(isBox).some((a) => {
    const across = Math.min(b.x + b.width, a.x + a.width) - Math.max(b.x, a.x);
    return across >= Math.min(REACH.width, b.width) && b.y >= a.y - 8 && b.y <= a.y + a.height - REACH.top;
  });
}

/** `size` centred in the work area `a`, never larger than it. */
function centred(a, size) {
  const width = Math.min(size.width, a.width);
  const height = Math.min(size.height, a.height);
  return { x: Math.round(a.x + (a.width - width) / 2), y: Math.round(a.y + (a.height - height) / 2), width, height };
}

/**
 * The bounds a window opens at, or is brought back to: the kept ones while a person could reach it there — no larger
 * than the work area it is mostly on — else `size` centred in the primary work area.
 */
function place(kept, areas, primary, size) {
  const list = (areas || []).filter(isBox);
  const home = isBox(primary) ? primary : list[0];
  if (!home) return { ...size };                       // no screen told: the system places it
  if (!reachable(kept, list)) return centred(home, size);
  const on = list.map((a) => ({ a, seen: Math.max(0, Math.min(kept.x + kept.width, a.x + a.width) - Math.max(kept.x, a.x))
    * Math.max(0, Math.min(kept.y + kept.height, a.y + a.height) - Math.max(kept.y, a.y)) }))
    .sort((p, q) => q.seen - p.seen)[0].a;
  return { x: Math.round(kept.x), y: Math.round(kept.y), width: Math.min(Math.round(kept.width), on.width), height: Math.min(Math.round(kept.height), on.height) };
}

module.exports = { reachable, centred, place };
