/* body-moves.js — every movement of «עזריה בגוף», in every version it ever had (DGO-4562).

   THE RULE (the owner, msg 9091): «לעולם אל תסיר הנפשה קיימת חייב לאפשר גרסאות וככה אני תמיד אוכל לחזור אחורה לכל אחת
   מהגרסאות». So this table only grows. A movement is changed by adding a version at the end of its list; a version that is
   here is never edited and never taken out. body/versions.json holds a seal of each, and adapter/test_body.mjs fails when
   one is gone or is not what it was. `use` is the version he moves by until another is chosen in the settings.

   A version: v (its number, for ever) · he/en (its name) · on (the day it was made) · keys, as in lineman.js: [ms, easing,
   {channels}], or loop: one of lineman.js's own, whole · beat: how many ms of the script are one heartbeat · own: 1 plays it
   at the tempo it was written in, with no pulse and no breath · dial: 1 draws the watch · face: the ms that says it in one
   still picture. `then`: what he goes on to when nothing new was said. How one is made: operatives/azaria.movement.md */
(function (g) {
  "use strict";
  var STAND = { x: 0, up: 0, sp: 0, hd: 0, la: -10, lf: -5, ra: 10, rf: 5, lx: -0.3, ly: 0, rx: 0.3, ry: 0 };
  function on(o) { return Object.assign({}, STAND, o); }
  function rep(n, keys) { var out = []; for (var i = 0; i < n; i++) out = out.concat(keys); return out; }
  // the ten loops as they were from the first day, and the same loop played on his pulse
  function loop(id, beat, face) { return [{ v: 1, he: "המקורית", en: "The original", on: "2026-12-23", loop: id, own: 1, face: face }, { v: 2, he: "לפי הדופק", en: "On his pulse", on: "2026-12-28", loop: id, beat: beat, face: face }]; }
  // a pose of his character sheet, held; and what it became when he moves in it
  function sheet(pose, moving) { return [{ v: 1, he: "התנוחה מדף הדמות", en: "The pose of the character sheet", on: "2026-12-26", beat: 640, keys: [[300, "o", on(pose)], [2600]] }, Object.assign({ v: 2, he: "בתנועה", en: "Moving", on: "2026-12-28" }, moving)]; }
  var LOOK = on({ sp: 14, hd: 10, x: -0.1, ra: 100, rf: 215, la: -18, lf: -12, lx: -0.42, rx: 0.42 });
  var WATCH = on({ la: -56, lf: 40, ra: 52, rf: 104, hd: 32, sp: 4 });

  var T = {
    clock: { use: 1, then: ["clock", "think"], versions: [
      { v: 1, he: "כמו בתחנת האוטובוס", en: "As at the bus stop", on: "2026-12-23", own: 1, face: 100,
        keys: [[400, "io", on({ lx: -0.42, rx: 0.42, hd: -14, la: -40, lf: 100 })], [620], [260, "io", { hd: 0, la: -10 }], [240]] },
      { v: 2, he: "שעון על היד", en: "A watch on the wrist", on: "2026-12-28", beat: 640, dial: 1,
        // a hand on the hip, the wrist comes up, and he bends his head to the watch; looks up, and at it again
        keys: [[260, "o", WATCH], [800], [240, "io", { rf: 114, ra: 58, hd: 36 }], [240, "io", { rf: 104, ra: 52, hd: 32 }], [700],
          [300, "io", { hd: -8, sp: 0, ra: 44, rf: 92 }], [520], [280, "io", { hd: 32, sp: 4, ra: 52, rf: 104 }], [900]] }
    ] },
    look: { use: 2, versions: [
      { v: 1, he: "כמו בתחנת האוטובוס", en: "As at the bus stop", on: "2026-12-23", own: 1,
        keys: [[440, "io", on({ sp: 17, hd: 12, x: -0.12, ra: 100, rf: 215, la: -18, lf: -12, lx: -0.42, rx: 0.42 })], [260, "io", { sp: 21, hd: 15 }], [260, "io", { sp: 17, hd: 12 }], [300], [400, "io", STAND], [240]] },
      { v: 2, he: "לשני הצדדים", en: "To both sides", on: "2026-12-28", beat: 600,
        keys: [[300, "o", LOOK], [300, "io", { sp: 20, hd: 14 }], [300, "io", { sp: 15, hd: 11 }], [500],
          [420, "io", { sp: -14, hd: -10, x: 0.1, la: -100, lf: -215, ra: 18, rf: 12 }], [300, "io", { sp: -20, hd: -14 }], [300, "io", { sp: -15, hd: -11 }], [500]] }
    ] },
    hello: { use: 2, then: ["listen"], versions: sheet({ ra: 112, rf: 152, hd: -6, la: -14, lf: -6 },
      { beat: 560, keys: [[240, "o", on({ ra: 122, rf: 168, hd: -6, la: -14, lf: -6 })]].concat(rep(3, [[280, "io", { rf: 128 }], [280, "io", { rf: 172 }]]), [[420]]) }) },
    thanks: { use: 2, then: ["listen"], versions: sheet({ sp: 30, hd: 4, ra: 10, rf: -62, la: -34, lf: -22, lx: -0.2, rx: 0.2 },
      { beat: 760, keys: [[420, "io", on({ sp: 30, hd: 4, ra: 10, rf: -62, la: -34, lf: -22, lx: -0.2, rx: 0.2 })], [620], [520, "io", { sp: 0, hd: -3, ra: 30, rf: 172, la: -12, lf: -6 }], [700]] }) },
    sorry: { use: 2, then: ["onit", "think"], versions: sheet({ lx: -0.16, rx: 0.16, sp: 12, hd: 28, la: 24, lf: 8, ra: 30, rf: 14 },
      { beat: 760, keys: [[420, "io", on({ lx: -0.16, rx: 0.16, sp: 12, hd: 28, la: 24, lf: 8, ra: 30, rf: 14 })], [900], [360, "io", { hd: 34, sp: 14 }], [360, "io", { hd: 26, sp: 11 }], [360, "io", { hd: 33, sp: 14 }], [900]] }) },
    onit: { use: 2, then: ["think", "onit"], versions: sheet({ x: 0.1, lx: -0.75, rx: 0.8, sp: 9, la: 34, lf: 62, ra: -36, rf: -14, up: -0.1 },
      { he: "יוצא לדרך", en: "Sets off", beat: 330, walk: 1, keys: [[240, "o", on({ x: 0.05, lx: -0.75, rx: 0.8, sp: 9, la: 34, lf: 62, ra: -36, rf: -14, up: -0.1 })], [240]] }) },
    think: { use: 2, then: ["think", "scratch"], versions: loop("think", 640, 400) },
    scratch: { use: 2, then: ["think"], versions: loop("scratch", 440, 200) },
    show: { use: 2, versions: sheet({ ra: 96, rf: 84, la: -54, lf: 38, hd: 7, sp: -3 },
      { beat: 640, keys: [[280, "o", on({ ra: 96, rf: 84, la: -54, lf: 38, hd: 7, sp: -3 })], [700], [300, "io", { ra: 104, rf: 108, hd: 12 }], [300, "io", { ra: 96, rf: 84, hd: 5 }], [900]] }) },
    done: { use: 2, then: ["show", "stretch"], versions: sheet({ up: 0.34, lx: -0.42, rx: 0.42, ly: 0.3, ry: 0.3, la: -128, lf: -134, ra: 128, rf: 134 },
      { beat: 560, face: 700, keys: [[150, "io", on({ up: -0.3, la: -30, lf: -20, ra: 30, rf: 20 })], [230, "o", { up: 0.5, ly: 0.42, ry: 0.42, lx: -0.42, rx: 0.42, la: -128, lf: -134, ra: 128, rf: 134 }], [180, "i", { up: -0.12, ly: 0, ry: 0 }],
        [160, "io", { up: 0 }], [760], [300, "io", { la: -122, lf: -146, ra: 122, rf: 146 }], [300, "io", { la: -130, lf: -134, ra: 130, rf: 134 }], [360]] }) },
    ask: { use: 2, then: ["ask", "wait"], versions: sheet({ la: -44, lf: -112, ra: 44, rf: 112, hd: 12 },
      { beat: 640, keys: [[280, "o", on({ la: -44, lf: -112, ra: 44, rf: 112, hd: 12 })], [560], [260, "io", { up: 0.08, la: -52, lf: -122, ra: 52, rf: 122, hd: 16 }], [260, "io", { up: 0, la: -44, lf: -112, ra: 44, rf: 112, hd: -9 }], [800]] }) },
    wait: { use: 2, versions: sheet({ lx: -0.34, rx: 0.62, la: -56, lf: 40, ra: 56, rf: -40, hd: 5, sp: -2 },
      { beat: 640, keys: [[300, "o", on({ lx: -0.34, rx: 0.62, la: -56, lf: 40, ra: 56, rf: -40, hd: 5, sp: -2 })], [1000], [420, "io", { hd: -10, x: -0.08 }], [800], [420, "io", { hd: 8, x: 0.06 }], [500]] }) },
    guard: { use: 2, versions: sheet({ la: -96, lf: -180, ra: 18, rf: 8, sp: -3, lx: -0.4, rx: 0.36 },
      { beat: 700, keys: [[200, "o", on({ la: -92, lf: -172, ra: 18, rf: 8, sp: -4, lx: -0.44, rx: 0.4 })], [1100], [200, "io", { la: -98, lf: -166, sp: -6 }], [260, "io", { la: -92, lf: -172, sp: -4 }], [1000]] }) },
    tap: { use: 2, then: ["tap", "clock"], versions: loop("tap", 400, 105) },
    pace: { use: 2, then: ["pace", "clock"], versions: loop("pace", 330, 160) },
    listen: { use: 2, versions: sheet({ sp: 5, hd: 15, ra: 82, rf: 178, la: -16, lf: -10 },
      { beat: 700, keys: [[320, "o", on({ sp: 7, hd: 15, ra: 82, rf: 178, la: -16, lf: -10 })], [900], [420, "io", { hd: 20, sp: 9 }], [420, "io", { hd: 14, sp: 6 }], [900], [320, "io", { hd: 21 }], [320, "io", { hd: 15 }], [500]] }) },
    rest: { use: 2, versions: [
      // one of the first ten loops, taken out of lineman.js on 2026-12-28 when «מדיטציה» came in its place (DGO-4337); it is back, as a version
      { v: 1, he: "חיבוק ברכיים, המקורית", en: "Hugging his knees, the original", on: "2026-12-23", own: 1, face: 1000, keys: [
        [360, "io", on({ up: -1.15, x: -0.38, lx: 0.45, rx: 0.45, sp: 14, la: 50, lf: 58, ra: 50, rf: 58 })], [400, "io", { up: -2.27, x: -0.75, lx: 0.75, rx: 0.75, sp: 20, hd: 24, la: 55, lf: -15, ra: 55, rf: -15 }], [300],
        [520, "io", { sp: 27, hd: 34 }], [520, "io", { sp: 19, hd: 22 }], [520, "io", { sp: 27, hd: 34 }], [520, "io", { sp: 20, hd: 24 }], [380, "io", { up: -1.15, x: -0.38, lx: 0.45, rx: 0.45, sp: 16, hd: 0, la: 50, lf: 58, ra: 50, rf: 58 }]] },
      { v: 2, he: "יושב ונושם", en: "Sits and breathes", on: "2026-12-28", beat: 900, face: 700, keys: [
        [360, "io", { up: -1.0, x: -0.4, lx: 0.4, rx: 0.4, sp: 14, hd: 10, la: 30, lf: 0, ra: 30, rf: 0 }], [360, "io", { up: -2.27, x: -0.75, lx: 0.75, rx: 0.75, sp: 20, hd: 24, la: 55, lf: -15, ra: 55, rf: -15 }],
        [900], [900, "io", { sp: 17, hd: 20 }], [900, "io", { sp: 20, hd: 25 }], [900, "io", { sp: 17, hd: 20 }], [900, "io", { sp: 20, hd: 25 }]] }
    ] },
    meditate: { use: 2, versions: loop("meditate", 700, 1200) },
    yoga: { use: 2, versions: loop("yoga", 620, 1300) },
    stretch: { use: 2, then: ["onit", "think"], versions: loop("stretch", 640, 1200) },
    jacks: { use: 2, then: ["jacks", "wave"], versions: loop("jacks", 600, 420) },
    wave: { use: 2, versions: loop("wave", 450, 500) },
    none: { use: 2, then: ["none", "think"], versions: loop("bus", 640, 1300) }
  };

  // HIS WAYS: what he does that is no movement of its own, by the same rule (DGO-4562; the owner, msg 9488: «איך תמיד דברים כאלה
  // ניתנים להגדרה … כדי לא לאבד שום דבר שכבר קיים»). A way that is replaced stays here as a version, sealed as a movement is, and is a
  // choice in the settings and at the door by being in this table: neither of them names it.
  //   between: from one movement to the next. `mark`: he is his mark in between, as every loop of lineman.js opens and closes
  //   on it (ms: back to the match, `low` from the floor, slim ↔ thick, the mark at rest, thin again before he moves). `quick`:
  //   the same when a person has just spoken: he folds at once, and is only a moment on the mark
  var WAYS = {
    between: { use: 1, versions: [
      { v: 1, he: "דרך הסמל", en: "Through his mark", on: "2026-12-23", mark: { back: 300, low: 460, slim: 210, hold: 260, lead: 210 }, quick: { back: 240, low: 280, slim: 130, hold: 60, lead: 0 } },
      { v: 2, he: "ישר מתנוחה לתנוחה", en: "Straight from pose to pose", on: "2026-12-28" }
    ] }
  };

  g.AzariaMoves = T; g.AzariaWays = WAYS;
})(typeof window !== "undefined" ? window : globalThis);
