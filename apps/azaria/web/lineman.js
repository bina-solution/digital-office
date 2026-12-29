/* lineman.js — Azaria's line man (DGO-4096; the owner's msgs 7588, 7591). Loaded by index.html before app.js, which
   seats ONE figure in whichever working row is drawn now (app.js, seatLineman); the simulation
   (digital-office/sim/build-azaria-lineman-mock.py) inlines this same file, so what he approves is what runs.

   Azaria's mark is ONE standing line, 1 u × 6 u with ends of 0.27 u (digital-office/brand/logo-2026-12/logo.py,
   azaria_svg). While he works, that line becomes a figure of the barest shapes — a dot and five lines, like a
   match — does one small thing, and becomes the line again.

   The rule the owner asked for: every loop starts and ends on the SAME frame, the mark itself, so any loop may
   follow any other with no jump. It holds by construction, not by care: a loop names only its poses, and the
   engine adds the opening before them and the closing after them.

     the mark ──slim──▶ a match (the dot on a thin line) ──▶ the loop's poses ──▶ the match ──thicken──▶ the mark

   The slim line IS the figure standing with its arms and legs together: the same pixels, so the hand-over from
   the one rectangle to the skeleton cannot be seen.

   Units: u, the mark's width. The mark stands at x −0.5…0.5, y 0…6; the ground is y = 6.
   Angles: degrees. A limb at 0 hangs straight down, +90 points to the screen's right, ±180 up.
*/
(function (g) {
  "use strict";

  var CAP = 0.27, TALL = 6;                       // the mark: its ends, its height (× its width)
  // the proportions of the match man he sent (msg 7591): legs 38% of him, a hand that hangs just below the hip
  var HIP = 3.5, SPINE = 2.5, SHOULDER = 2.1, ARM = 1.15, HEAD = 0.5;
  var W0 = 0.46;                                  // the figure's stroke, × the mark's width
  var VIEW = [-3.75, -1.2, 7.5, 7.5];             // room for raised arms, a jump, a walk; the mark is 80% of it
  var HOLD = 260, SLIM = 210, BACK = 300;         // ms: the mark at rest, slimming/thickening, the way back to the match
  var RAD = Math.PI / 180;

  // A pose. x/up: the hip (up < 0 is lower; −2.27 sits on the ground). sp: the spine's lean. hd: the head's tilt on
  // the spine. la/lf, ra/rf: upper arm and forearm, left and right. lx/ly, rx/ry: each foot's place on the ground
  // and its height above it — the knees follow (lk/rk: +1 bends to the right, −1 to the left).
  var ZERO = { x: 0, up: 0, sp: 0, hd: 0, la: 0, lf: 0, ra: 0, rf: 0, lx: 0, ly: 0, rx: 0, ry: 0, lk: 1, rk: 1 };
  var CH = ["x", "up", "sp", "hd", "la", "lf", "ra", "rf", "lx", "ly", "rx", "ry"];

  var EASE = {
    lin: function (t) { return t; },
    io: function (t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; },
    o: function (t) { return 1 - Math.pow(1 - t, 3); },
    i: function (t) { return t * t * t; }
  };

  // ── the ten loops ────────────────────────────────────────────────────────────────────────────────────────────
  // A key: [ms to reach it, easing, {the channels that change}]. A channel a key does not name keeps its value.
  // [ms] alone holds. No loop names the mark, the opening or the closing: those are the engine's.
  function rep(n, keys) { var out = []; for (var i = 0; i < n; i++) out = out.concat(keys); return out; }

  // a walk along the ground: the planted foot stays where it is while the hip passes over it
  function walk(stops) {
    var keys = [], x = 0, STEP = 0.75, MS = 220, next = "r";
    stops.forEach(function (to) {
      var dir = to > x ? 1 : -1, n = Math.max(1, Math.round(Math.abs(to - x) / STEP)), l = (to - x) / n;
      var feet = { l: x, r: x }, hip = x;
      for (var i = 0; i < n; i++) {
        // at each contact the feet stand one step apart and the hip is between them: the legs are a «Λ»
        var f = next, fwd = f === "r" ? "l" : "r", land = x + l * (i + 1), to_hip = x + l * (i + 0.5);
        var sw = dir * 30, mid = {}, end = {};
        mid.x = (hip + to_hip) / 2; mid.up = 0.02; mid[f + "x"] = (feet[f] + land) / 2; mid[f + "y"] = 0.34;
        mid.lk = mid.rk = dir; mid.sp = dir * 4;
        mid[fwd + "a"] = sw * 0.2; mid[fwd + "f"] = sw * 0.2 + dir * 10; mid[f + "a"] = -sw * 0.2; mid[f + "f"] = -sw * 0.2 + dir * 8;
        end.x = to_hip; end.up = -0.1; end[f + "x"] = land; end[f + "y"] = 0;
        // the arm across from the stepping leg swings forward
        end[fwd + "a"] = sw; end[fwd + "f"] = sw + dir * 14; end[f + "a"] = -sw; end[f + "f"] = -sw + dir * 10;
        keys.push([MS / 2, "lin", mid], [MS / 2, "lin", end]);
        feet[f] = land; hip = to_hip; next = fwd;
      }
      // the rear foot comes beside the front one: he stands, then turns
      var m = { x: (hip + to) / 2 }, c = { x: to, up: 0, sp: 0, la: 0, lf: 0, ra: 0, rf: 0 };
      m[next + "x"] = (feet[next] + to) / 2; m[next + "y"] = 0.24; c[next + "x"] = to; c[next + "y"] = 0;
      keys.push([MS / 2, "lin", m], [MS / 2, "o", c], [150]);
      x = to;
    });
    return keys;
  }

  var LOOPS = [
    { id: "bus", keys: [                                   // waiting at the bus stop
      [280, "io", { lx: -0.42, rx: 0.42, la: -10, lf: -5, ra: 10, rf: 5 }],
      [380],
      // is it coming? he leans out and shades his eyes
      [440, "io", { sp: 17, hd: 12, x: -0.12, ra: 100, rf: 215, la: -18, lf: -12 }],
      [260, "io", { sp: 21, hd: 15 }], [260, "io", { sp: 17, hd: 12 }], [300],
      // no. the watch
      [400, "io", { sp: 0, hd: -14, x: 0, ra: 10, rf: 5, la: -40, lf: 100 }],
      [620],
      [260, "io", { hd: 0, la: -10, lf: -5 }],
      [240]
    ] },
    { id: "tap", keys: [                                   // hands on the hips, a foot that taps
      [300, "io", { lx: -0.34, rx: 0.62, la: -56, lf: 40, ra: 56, rf: -40, hd: 5, sp: -2 }],
      [200]
    ].concat(rep(5, [[105, "o", { ry: 0.34 }], [95, "i", { ry: 0 }]]), [[260],
    ], rep(4, [[105, "o", { ry: 0.34 }], [95, "i", { ry: 0 }]]), [[200]]) },
    // the tree: a foot on the knee, the arms open as branches. Raised arms stay 50° off the head, on every loop:
    // steeper, and at this stroke the arms and the head are one lump (seen on the first proof)
    { id: "yoga", keys: [
      [340, "io", { la: -90, lf: -90, ra: 90, rf: 90 }],
      [460, "io", { rx: 0.14, ry: 1.2, rk: 1, x: -0.05 }],
      [480, "io", { la: -130, lf: -130, ra: 130, rf: 130 }],
      [520, "io", { sp: -2.5 }], [640, "io", { sp: 2.5 }], [520, "io", { sp: 0 }],
      [300],
      [420, "io", { la: -90, lf: -90, ra: 90, rf: 90, rx: 0, ry: 0, x: 0 }]
    ] },
    // seen from the front, and OPEN: the legs are one flat base and the arms are held wide with the palms up, so there is
    // air between every line (arms closed on the body are a blot at this size: DGO-4338). He tries to meditate, and it
    // works: he rises off the floor, looks down, drops, and takes the pose again as if nothing happened. It stands in
    // the place of «hugging his knees» (DGO-4337; the owner, msg 8937)
    { id: "meditate", back: 460, keys: [
      // down through a plié: the feet stay, the knees open to the sides
      [340, "io", { up: -1.0, rk: -1, la: -24, lf: -30, ra: 24, rf: 30 }],
      [420, "io", { up: -2.0, la: -50, lf: -112, ra: 50, rf: 112 }],
      [160],
      // a breath: the chest rises and the hands with it
      [480, "io", { up: -1.9, la: -58, lf: -122, ra: 58, rf: 122 }], [480, "io", { up: -2.0, la: -50, lf: -112, ra: 50, rf: 112 }],
      // …and he rises
      [760, "io", { up: -0.8, ly: 1.2, ry: 1.2 }],
      [200],
      // he looks down
      [220, "io", { hd: 22, sp: 4 }], [150],
      // the arms fly up, and he drops
      [220, "io", { la: -128, lf: -150, ra: 128, rf: 150, hd: 0, sp: 0 }], [60],
      [180, "i", { up: -2.0, ly: 0, ry: 0 }],
      [130, "o", { up: -2.1, la: -70, lf: -40, ra: 70, rf: 40, hd: 8 }],
      // as if nothing happened
      [360, "io", { up: -2.0, la: -50, lf: -112, ra: 50, rf: 112, hd: 0 }],
      [240],
      [360, "io", { up: -1.0, la: -24, lf: -30, ra: 24, rf: 30 }]
    ] },
    { id: "scratch", keys: [                               // scratching his head
      [300, "io", { lx: -0.3, rx: 0.3, la: -9, lf: -4, hd: -10, ra: 105, rf: 211 }],
      [160]
    ].concat(rep(4, [[110, "io", { rf: 196, hd: -6 }], [110, "io", { rf: 211, hd: -10 }]]), [[300, "io", { hd: 8 }], [200],
    ], rep(3, [[110, "io", { rf: 196, hd: 11 }], [110, "io", { rf: 211, hd: 8 }]]), [[220]]) },
    { id: "wave", keys: [                                  // a wave that runs through the arms
      [320, "io", { la: -90, lf: -90, ra: 90, rf: 90, lx: -0.3, rx: 0.3 }],
      [160],
      // the bump travels: hand, elbow, shoulders, elbow, hand
      [150, "io", { lf: -128 }],
      [150, "io", { la: -113, lf: -78 }],
      [150, "io", { la: -90, lf: -90, up: 0.14, hd: -5 }],
      [150, "io", { ra: 113, rf: 78, hd: 5 }],
      [150, "io", { ra: 90, rf: 128, up: 0, hd: 0 }],
      [150, "io", { rf: 90 }],
      [120],
      // and back
      [150, "io", { rf: 128 }],
      [150, "io", { ra: 113, rf: 78 }],
      [150, "io", { ra: 90, rf: 90, up: 0.14, hd: 5 }],
      [150, "io", { la: -113, lf: -78, hd: -5 }],
      [150, "io", { la: -90, lf: -128, up: 0, hd: 0 }],
      [150, "io", { lf: -90 }],
      [160]
    ] },
    { id: "stretch", keys: [
      // up on his toes, then a bend to each side: a hand on the hip, the other arm over the head
      [440, "io", { la: -132, lf: -138, ra: 132, rf: 138, up: 0.13, lx: -0.2, rx: 0.2 }],
      [260],
      [480, "io", { sp: -18, hd: -5, up: 0, la: -55, lf: 35, ra: 150, rf: 215 }],
      [300],
      [660, "io", { sp: 18, hd: 5, ra: 55, rf: -35, la: -150, lf: -215 }],
      [300],
      [380, "io", { sp: 0, hd: 0, la: -132, lf: -138, ra: 132, rf: 138 }]
    ] },
    { id: "jacks", keys: [[160, "io", { up: -0.14, la: -12, ra: 12 }]].concat(rep(3, [
      [170, "o", { up: 0.42, ly: 0.36, ry: 0.36, lx: -0.5, rx: 0.5, la: -100, lf: -108, ra: 100, rf: 108 }],
      [130, "i", { up: -0.24, ly: 0, ry: 0, lx: -0.95, rx: 0.95, la: -130, lf: -136, ra: 130, rf: 136 }],
      [170, "o", { up: 0.42, ly: 0.36, ry: 0.36, lx: -0.5, rx: 0.5, la: -100, lf: -108, ra: 100, rf: 108 }],
      [130, "i", { up: -0.1, ly: 0, ry: 0, lx: -0.1, rx: 0.1, la: -14, lf: -8, ra: 14, rf: 8 }]
    ]), [[140]]) },
    { id: "pace", keys: walk([1.5, -1.5, 0]) },            // pacing to and fro
    { id: "think", keys: [                                 // a hand on the chin — and then he has it
      [340, "io", { lx: -0.3, rx: 0.34, sp: 4, hd: 10, la: -52, lf: 38, ra: 35, rf: 193 }],
      [300],
      [460, "io", { hd: 17 }], [460, "io", { hd: 9 }], [460, "io", { hd: 17 }], [360, "io", { hd: 10 }],
      // he has it
      [240, "o", { hd: -4, sp: 0, ra: 152, rf: 176, up: 0.16 }],
      [180, "i", { up: 0 }],
      [420]
    ] }
  ];

  // ── the engine ───────────────────────────────────────────────────────────────────────────────────────────────
  function timeline(loop) {
    var segs = [], prev = Object.assign({}, ZERO), t = 0;
    function add(d, e, a, b, k0, k1) { segs.push({ t: t, d: d, e: EASE[e || "io"], a: a, b: b, k0: k0, k1: k1 }); t += d; }
    add(HOLD, "lin", ZERO, ZERO, 1, 1);
    add(SLIM, "io", ZERO, ZERO, 1, 0);
    loop.keys.forEach(function (k) {
      var b = Object.assign({}, prev, k[2] || {});
      add(k[0], k[1], prev, b, 0, 0); prev = b;
    });
    var z = Object.assign({}, ZERO, { lk: prev.lk, rk: prev.rk });   // the knees keep their side on the way back
    add(loop.back || BACK, "io", prev, z, 0, 0);
    add(SLIM, "io", z, z, 0, 1);
    return { segs: segs, ms: t };
  }
  LOOPS.forEach(function (l) { l.tl = timeline(l); l.ms = l.tl.ms; });

  // where he is at `ms` of a loop: the pose, and k — 1 the mark, 0 the figure
  function at(loop, ms) {
    var s = loop.tl.segs, i = s.length - 1;
    ms = Math.max(0, Math.min(loop.tl.ms, ms));
    while (i > 0 && s[i].t > ms) i--;
    var q = s[i], u = q.d ? q.e(Math.min(1, (ms - q.t) / q.d)) : 1, p = {};
    for (var c = 0; c < CH.length; c++) p[CH[c]] = q.a[CH[c]] + (q.b[CH[c]] - q.a[CH[c]]) * u;
    p.lk = q.b.lk; p.rk = q.b.rk;
    return { pose: p, k: q.k0 + (q.k1 - q.k0) * u };
  }

  function r3(v) { return Math.round(v * 1000) / 1000; }

  // the skeleton's points for a pose, at stroke w
  function solve(p, w) {
    var foot = TALL - w / 2, leg = (foot - HIP) / 2, drop = leg / ((TALL - W0 / 2 - HIP) / 2);
    var hip = [p.x, HIP - (p.up < 0 ? p.up * drop : p.up)];
    var sx = Math.sin(p.sp * RAD), sy = -Math.cos(p.sp * RAD), hh = (p.sp + p.hd) * RAD;
    var neck = [hip[0] + SPINE * sx, hip[1] + SPINE * sy], sh = [hip[0] + SHOULDER * sx, hip[1] + SHOULDER * sy];
    var head = [neck[0] + HEAD * Math.sin(hh), neck[1] - HEAD * Math.cos(hh)];
    function arm(a, f) {
      var e = [sh[0] + ARM * Math.sin(a * RAD), sh[1] + ARM * Math.cos(a * RAD)];
      return [e, [e[0] + ARM * Math.sin(f * RAD), e[1] + ARM * Math.cos(f * RAD)]];
    }
    function legTo(fx, fy, side) {
      var F = [fx, foot - fy], vx = F[0] - hip[0], vy = F[1] - hip[1], d = Math.hypot(vx, vy) || 1e-6;
      if (d >= 2 * leg) { var s = 2 * leg / d; return [[hip[0] + vx * s / 2, hip[1] + vy * s / 2], [hip[0] + vx * s, hip[1] + vy * s]]; }
      var h = Math.sqrt(Math.max(0, leg * leg - d * d / 4));
      return [[hip[0] + vx / 2 + side * h * vy / d, hip[1] + vy / 2 - side * h * vx / d], F];
    }
    return { hip: hip, neck: neck, sh: sh, head: head, la: arm(p.la, p.lf), ra: arm(p.ra, p.rf),
             ll: legTo(p.lx, p.ly, p.lk), rl: legTo(p.rx, p.ry, p.rk) };
  }

  function P(pt) { return r3(pt[0]) + " " + r3(pt[1]); }

  // the three shapes of a frame: the skeleton's path, the line (only while k > 0) and the head
  function shapes(state, w) {
    var j = solve(state.pose, w), k = state.k, ww = w + (1 - w) * k;
    return {
      body: "M" + P(j.hip) + "L" + P(j.neck) +
            "M" + P(j.sh) + "L" + P(j.la[0]) + "L" + P(j.la[1]) + "M" + P(j.sh) + "L" + P(j.ra[0]) + "L" + P(j.ra[1]) +
            "M" + P(j.hip) + "L" + P(j.ll[0]) + "L" + P(j.ll[1]) + "M" + P(j.hip) + "L" + P(j.rl[0]) + "L" + P(j.rl[1]),
      line: k > 0 ? { x: r3(-ww / 2), y: 0, width: r3(ww), height: TALL, rx: r3(w / 2 + (CAP - w / 2) * k) } : null,
      head: { x: r3(j.head[0] - 0.5), y: r3(j.head[1] - 0.5), width: 1, height: 1, rx: r3(0.5 - (0.5 - CAP) * k) }
    };
  }

  var NS = "http://www.w3.org/2000/svg";
  function svg(w) {
    var s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", VIEW.join(" ")); s.setAttribute("class", "lineman");
    s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false");
    s.innerHTML = '<path class="lm-b" fill="none" stroke="currentColor" stroke-width="' + w +
      '" stroke-linecap="round" stroke-linejoin="round"/><rect class="lm-l" fill="currentColor"/><rect class="lm-h" fill="currentColor"/>';
    return s;
  }
  function paint(el, sh) {
    var b = el.childNodes[0], l = el.childNodes[1], h = el.childNodes[2], n;
    b.setAttribute("d", sh.body);
    if (sh.line) { for (n in sh.line) l.setAttribute(n, sh.line[n]); l.removeAttribute("display"); }
    else l.setAttribute("display", "none");
    for (n in sh.head) h.setAttribute(n, sh.head[n]);
  }

  // one static frame as a string — the poses of a contact sheet, a favicon, a test
  function still(loop, ms, w) {
    w = w || W0;
    var sh = shapes(at(loop, ms), w), l = sh.line, h = sh.head;
    return '<svg xmlns="' + NS + '" viewBox="' + VIEW.join(" ") + '" class="lineman" aria-hidden="true">' +
      '<path fill="none" stroke="currentColor" stroke-width="' + w + '" stroke-linecap="round" stroke-linejoin="round" d="' + sh.body + '"/>' +
      (l ? '<rect fill="currentColor" x="' + l.x + '" y="0" width="' + l.width + '" height="' + TALL + '" rx="' + l.rx + '"/>' : "") +
      '<rect fill="currentColor" x="' + h.x + '" y="' + h.y + '" width="1" height="1" rx="' + h.rx + '"/></svg>';
  }

  // mount(el, opts) — he lives in `el` until stop(). opts: only (a loop's id: that one, again and again),
  // w (the stroke), speed, onloop(loop). With no `only`, the loops come in a shuffled round: all ten before one
  // returns, and never the same one twice in a row.
  function mount(el, opts) {
    opts = opts || {};
    var o = { w: opts.w || W0, speed: opts.speed || 1, only: opts.only || "", onloop: opts.onloop || null };
    var node = svg(o.w), cur = null, t0 = 0, raf = 0, alive = true;
    // The round of loops. A page that seats one figure after another — a working row goes when the answer's words
    // come and returns with the next step, and each return is a new figure — hands them all ONE round (opts.round,
    // any object it keeps), so the next figure goes on where the last one stopped: all ten before one returns, and
    // never the loop that was on the screen a moment ago. Without one, a figure keeps its own.
    var round = opts.round || {};
    if (!round.bag) round.bag = [];
    if (!round.last) round.last = "";
    el.textContent = ""; el.appendChild(node);
    function pick() {
      if (o.only) return LOOPS.filter(function (l) { return l.id === o.only; })[0] || LOOPS[0];
      if (!round.bag.length) {
        var bag = LOOPS.slice();
        for (var i = bag.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), x = bag[i]; bag[i] = bag[j]; bag[j] = x; }
        if (bag[bag.length - 1].id === round.last && bag.length > 1) bag.unshift(bag.pop());
        round.bag = bag;
      }
      return round.bag.pop();
    }
    function start(now) { cur = pick(); round.last = cur.id; t0 = now; if (o.onloop) o.onloop(cur); }
    function frame(now) {
      if (!alive) return;
      if (!cur) start(now);
      var ms = (now - t0) * o.speed;
      if (ms >= cur.ms) { start(now); ms = 0; }       // a loop ends on the mark and the next begins on it: no jump
      paint(node, shapes(at(cur, ms), o.w));
      raf = g.requestAnimationFrame(frame);
    }
    var still_ = g.matchMedia && g.matchMedia("(prefers-reduced-motion: reduce)").matches && !opts.force;
    if (still_) paint(node, shapes(at(LOOPS[0], 0), o.w));   // the mark, standing
    else raf = g.requestAnimationFrame(frame);
    return {
      el: node,
      set: function (k, v) { o[k] = v; if (k === "w") node.childNodes[0].setAttribute("stroke-width", v); if (k === "only") { round.bag = []; cur = null; } },
      seek: function (loop, ms) { paint(node, shapes(at(loop, ms), o.w)); },   // a frame by hand: stop() first
      stop: function () { alive = false; g.cancelAnimationFrame(raf); }
    };
  }

  g.Lineman = { LOOPS: LOOPS, VIEW: VIEW, W: W0, at: at, shapes: shapes, still: still, mount: mount,
                loop: function (id) { return LOOPS.filter(function (l) { return l.id === id; })[0]; } };
})(typeof window !== "undefined" ? window : globalThis);
