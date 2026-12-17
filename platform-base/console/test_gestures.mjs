#!/usr/bin/env node
/* test_gestures.mjs — the phone's bar moves like a Pixel's (DGO-1883, the owner's msg 918):
 *
 *     node platform-base/console/test_gestures.mjs
 *
 * The rule that matters: swipes in a row WALK back through the open apps in the order they had when the walk began.
 * The shell moves an app to the front of its list when it opens it (app.js openTouch), so a walk that re-read the list
 * after each swipe would only ever toggle between the last two apps (the second case below).
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const win = {};
new Function("window", fs.readFileSync(path.join(HERE, "static/gestures.js"), "utf8"))(win);
const { step, kind, WALK_MS, SWIPE_PX } = win.BinaGestures;

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) bad++;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `\n        got  ${JSON.stringify(got)}\n        want ${JSON.stringify(want)}`}`);
};

// the shell's list, most recent first, as openTouch keeps it
let open = ["mail", "drive", "plane", "bina"];
const touch = (id) => { open = [id, ...open.filter((x) => x !== id)]; };

// one swipe: the app before
let r = step(open, "mail", null, +1, 0);
check("one swipe goes to the app before", r && r.id, "drive");
touch(r.id);

// a second swipe soon after keeps walking the SAME order — not back to mail, which is now second in the list
r = step(open, "drive", r.walk, +1, 1000);
check("a quick second swipe walks on, not back", r && r.id, "plane");
touch(r.id);

// the other way walks back
r = step(open, "plane", r.walk, -1, 2000);
check("the other direction walks back", r && r.id, "drive");
touch(r.id);

// the end of the list: nothing that way
let w = step(["mail", "drive"], "drive", { snap: ["mail", "drive"], t: 0 }, +1, 100);
check("past the oldest app there is nothing", w, null);
check("before the newest there is nothing", step(["mail", "drive"], "mail", null, -1, 0), null);

// after a pause the walk starts again from the app in view, in the list's order now
r = step(open, "drive", { snap: ["mail", "drive", "plane", "bina"], t: 0 }, +1, WALK_MS + 3000);
check("after a pause a new walk starts from the list as it is", r && r.id, open[1]);

// from the home the first swipe opens the last app
check("from the home: the last app", step(["mail", "drive"], "", null, +1, 0).id, "mail");
check("from the home: nothing the other way", step(["mail", "drive"], "", null, -1, 0), null);
check("nothing open: nothing", step([], "", null, +1, 0), null);

// what a finger did
check("a tap is not a swipe", kind(10, 3), "");
check("to the right: the app before", kind(SWIPE_PX + 1, 5), "prev");
check("to the left: back toward the newer", kind(-(SWIPE_PX + 1), 5), "next");
check("up: the open apps (or the bar back)", kind(4, -SWIPE_PX), "up");
check("a slanted move is neither", kind(SWIPE_PX, SWIPE_PX), "");
check("down is nothing", kind(0, SWIPE_PX * 2), "");

// the handle's hand (msg 2255): a swipe up that flies off is the home, one whose finger rests before it lifts is the
// recents — a Pixel's swipe up and hold. Played on a stand-in for the strip's node, with the browser's own timestamps.
const { strip, HOLD_MS } = win.BinaGestures;
const play = (moves) => {
  const on = {}, said = [];
  strip({ style: {}, addEventListener: (t, f) => { on[t] = f; } }, (k) => said.push(k));
  const ev = ([t, x, y]) => ({ pointerId: 1, timeStamp: t, clientX: x, clientY: y });
  on.pointerdown(ev(moves[0]));
  moves.slice(1, -1).forEach((m) => on.pointermove(ev(m)));
  on.pointerup(ev(moves[moves.length - 1]));
  return said;
};
check("up and away: the home", play([[0, 200, 800], [60, 200, 700], [90, 200, 690]]), ["up"]);
check("up and held: the recents", play([[0, 200, 800], [60, 200, 700], [60 + HOLD_MS + 10, 201, 699]]), ["hold"]);
check("a tremor while held is still a rest", play([[0, 200, 800], [60, 200, 700], [200, 203, 702], [200 + HOLD_MS, 203, 702]]), ["hold"]);
check("a tap says nothing", play([[0, 200, 800], [300, 202, 798]]), []);
check("along it: the app before, however slow", play([[0, 100, 800], [50, 200, 800], [600, 200, 800]]), ["prev"]);

// THE APP FOLLOWS THE FINGER (DGO-1883; the approved simulation's bottom zone). Which way a drag goes is decided once,
// by its first 10 px; where the app stands is the simulation's numbers.
const { axis, pose } = win.BinaGestures;
check("a drag under 10 px goes nowhere yet", axis(6, -6), null);
check("along the handle: x", axis(14, -5), "x");
check("up: y", axis(3, -14), "y");
check("down from the handle is nothing", axis(2, 14), null);
const W = 390, H = 844;
check("along, an app that way: 0.9 of the finger, a little smaller", pose("x", 100, 0, W, H, true), { x: 90, y: 0, s: 0.95 });
check("along, nothing that way: a quarter of the finger (it springs back)", pose("x", -100, 0, W, H, false).x, -25);
check("along, however far: never under 94%", pose("x", 900, 0, W, H, true).s, 0.94);
check("up 55% of the screen: half its size, a third of the way up", pose("y", 0, -H * 0.55, W, H, false),
  { x: 0, y: -H * 0.55 * 0.35, s: 0.5 });
check("up past that: still half", pose("y", 0, -H, W, H, false).s, 0.5);
check("pulled down: neither moved nor bigger", pose("y", 0, 80, W, H, false), { x: 0, y: 0, s: 1 });

// the strip tells the follower where the finger is on every move, and how it ended BEFORE the gesture is acted on —
// so the app can fly on (or back) and the shell knows it already went
const follow = (moves) => {
  const on = {}, said = [];
  strip({ style: {}, addEventListener: (t, f) => { on[t] = f; } }, (k) => said.push(["on", k]),
    (dx, dy, end) => said.push(end === undefined ? ["at", dx, dy] : ["end", end]));
  const ev = ([t, x, y]) => ({ pointerId: 1, timeStamp: t, clientX: x, clientY: y });
  on.pointerdown(ev(moves[0]));
  moves.slice(1, -1).forEach((m) => on.pointermove(ev(m)));
  on.pointerup(ev(moves[moves.length - 1]));
  return said;
};
check("follow: each move, then the end, then the gesture",
  follow([[0, 100, 800], [30, 140, 800], [60, 200, 800], [90, 200, 800]]),
  [["at", 40, 0], ["at", 100, 0], ["end", "prev"], ["on", "prev"]]);
check("follow: a tap ends as nothing, and nothing is acted on", follow([[0, 100, 800], [200, 101, 799]]), [["end", ""]]);

// the strip takes the pointer only once the finger moves (the second reader): a strip with links in it — the desk's
// bar, the home's bar — must still get their clicks on a tap
const caught = (moves) => {
  const on = {}, took = [];
  strip({ style: {}, addEventListener: (t, f) => { on[t] = f; }, setPointerCapture: (id) => took.push(id) }, () => {});
  const ev = ([t, x, y]) => ({ pointerId: 7, timeStamp: t, clientX: x, clientY: y });
  on.pointerdown(ev(moves[0]));
  moves.slice(1, -1).forEach((m) => on.pointermove(ev(m)));
  on.pointerup(ev(moves[moves.length - 1]));
  return took;
};
check("a tap (a tremor of 3 px) never takes the pointer", caught([[0, 100, 800], [40, 102, 801], [80, 102, 801]]), []);
check("a move takes it, once", caught([[0, 100, 800], [30, 120, 800], [60, 160, 800], [90, 160, 800]]), [7]);

console.log(bad ? `\n${bad} FAILED` : "\nall passed");
process.exit(bad ? 1 : 0);
