/* body.js — «עזריה בגוף» (DGO-4562; the owner, msg 9054): Azaria's body language, chosen from the conversation, live.

   The loop: something happens in the conversation (a message is sent, a step starts, his answer comes) → Body.read(role,
   text) → {move, sure, energy, bpm, word} → the figure turns to that movement from wherever he is, on his pulse, and between two
   movements he is his mark for a moment, as he was from the first day (AzariaWays.between, a choice in the settings).

   THE MODEL is of the needle kind (Cactus Compute's 26M function caller): one text in, ONE choice out of a list, attention
   and nothing else, distilled from a big model (apps/azaria/body/teach.mjs, train.mjs). It is a thousandth of its size
   because the list is short, and it knows Hebrew. It runs here, in the page: no request, no text leaves the device.
     word → the mean of the vectors of its pieces (the word, its 3–5 letter pieces, the pair with the word before it), hashed
     each movement looks at the words with a question of its own: a = softmax(Q·w), says = Σ a·(V·w) + bias
   So it can also say WHICH word moved him (`word`).

   THE PULSE. A grown person's heart at rest beats 72 times a minute on average (CDC, National Health
   Statistics Reports 41, 2011: «plateaus in adulthood at a mean of 72 beats/min»), and he breathes about once in 4 beats. Every
   movement names how many ms of its own script are one beat; the script is played so that they last one beat of the pulse.
   The energy of the moment (0 deep calm … 1 alarm) moves the pulse between LOW and HIGH, and the pulse itself drifts there
   over a few beats, as a heart does.

   Needs lineman.js (the drawing), body-moves.js (the movements, in all their versions) and, to read, body-model.js (the
   weights: window.AzariaBodyModel). A page that is told what was read (`turn`: the console's bar) needs no weights. Both sides of the training use
   pieces() below, so what was learnt is what is read. */
(function (g) {
  "use strict";

  // ── reading ──────────────────────────────────────────────────────────────────────────────────
  // @i18n-ok: the five final letters, data the reader folds
  var FINAL = { "ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ" };
  function words(text) {
    var s = String(text || "").toLowerCase().normalize("NFC").replace(/[\u0591-\u05c7\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "")
      .replace(/https?:\/\/\S+|www\.\S+/g, " link ").replace(/['’`׳"״]/g, "").replace(/\d+[:.]\d\d\b/g, " 0:00 ").replace(/\d+%/g, " 0% ").replace(/\d+/g, " 0 ")
      .replace(/([^\d\s])\1{2,}/g, "$1$1$1");
    var m = s.match(/0:00|0%|[0-9]|[a-z]+|[\u05d0-\u05ea]+|[?!]|[^\sa-z0-9\u05d0-\u05ea?!.,;:()\[\]{}«»\-–—_/\\|*#@+=<>&^$~]/g) || [];
    // a long text: what he is asked stands at its beginning and at its end
    return m.length > 48 ? m.slice(0, 30).concat(m.slice(-18)) : m;
  }
  function hash(s, n) { for (var h = 2166136261, i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } h ^= h >>> 15; h = Math.imul(h, 2246822519); h ^= h >>> 13; return (h >>> 0) % n; }
  // each word → its pieces' places in the table. The first «word» is who speaks (u a person, w a step, a his answer)
  function pieces(role, text, n) {
    var w = words(text), out = [[hash("<" + role + ">", n)]], prev = "^";
    for (var i = 0; i < w.length; i++) {
      var x = w[i].replace(/[ךםןףץ]/g, function (c) { return FINAL[c]; }), p = [hash("w" + x, n), hash("b" + prev + " " + x, n)];
      if (x.length > 2) { var y = "<" + x + ">"; for (var k = 3; k <= 5; k++) for (var j = 0; j + k <= y.length; j++) p.push(hash("g" + y.substr(j, k), n)); }
      out.push(p); prev = x;
    }
    out.push([hash("w$", n), hash("b" + prev + " $", n)]);
    return { at: out, words: w };
  }

  // the table comes as text, 8 bits a number
  function open(m) {
    if (m.E) return m;
    var bin = typeof g.atob === "function" ? g.atob(m.table) : "", n = m.n * m.d, E = new Int8Array(n);
    for (var i = 0; i < n; i++) E[i] = bin.charCodeAt(i);
    // the text it came as is let go: what stays is a number of eight bits for each weight
    m.E = E; m.table = ""; m.kb = Math.round((n + 4 * (m.q.length + m.v.length + m.b.length + 2 * m.d)) / 1024); m.Q = Float32Array.from(m.q); m.V = Float32Array.from(m.v); m.B = Float32Array.from(m.b);
    m.eq = Float32Array.from(m.eq_); m.ev = Float32Array.from(m.ev_);
    return m;
  }
  // what it costs, counted as it goes: ms of this code, frames asked and frames drawn, readings
  var cost = { ms: 0, asked: 0, drawn: 0, reads: 0, readMs: 0, figures: 0 };
  function clockNow() { return g.performance ? g.performance.now() : 0; }
  function run(m, role, text) {
    var began = clockNow(), r = weigh(m, role, text);
    cost.reads++; cost.readMs = clockNow() - began; cost.ms += cost.readMs;
    return r;
  }
  function weigh(m, role, text) {
    open(m);
    var P = pieces(role, text, m.n), T = P.at.length, D = m.d, K = m.moves.length, W = new Float32Array(T * D), t, d, k, i;
    for (t = 0; t < T; t++) { var p = P.at[t]; for (i = 0; i < p.length; i++) for (d = 0; d < D; d++) W[t * D + d] += m.E[p[i] * D + d] * m.scale / p.length; }
    function look(Q, V, off, b) {           // one question over the words → what it says, and where it looked
      var a = new Float32Array(T), top = -1e9, z = 0, s = b;
      for (t = 0; t < T; t++) { var x = 0; for (d = 0; d < D; d++) x += Q[off + d] * W[t * D + d]; a[t] = x; if (x > top) top = x; }
      for (t = 0; t < T; t++) z += (a[t] = Math.exp(a[t] - top));
      for (t = 0; t < T; t++) { a[t] /= z; var y = 0; for (d = 0; d < D; d++) y += V[off + d] * W[t * D + d]; s += a[t] * y; a[t] *= y; }
      return { s: s, a: a };
    }
    var L = [], best = 0, sum = 0;
    for (k = 0; k < K; k++) { L.push(look(m.Q, m.V, k * D, m.B[k])); if (L[k].s > L[best].s) best = k; }
    var p_ = L.map(function (l) { var e = Math.exp(l.s - L[best].s); sum += e; return e; }).map(function (e) { return e / sum; });
    var e = look(m.eq, m.ev, 0, m.eb), w = -1;
    for (t = 1; t < T - 1; t++) if (w < 0 || L[best].a[t] > L[best].a[w]) w = t;
    return { move: m.moves[best], sure: p_[best], all: p_, energy: Math.max(0, Math.min(1, e.s)), word: w > 0 ? P.words[w - 1] : "" };
  }


  // ── moving ───────────────────────────────────────────────────────────────────────────────────
  // The movements, each in every version it ever had, are body-moves.js. Here they are played.
  var CH = ["x", "up", "sp", "hd", "la", "lf", "ra", "rf", "lx", "ly", "rx", "ry"];
  function reach(t) { return t * t * t * (10 - 15 * t + 6 * t * t); }   // how a person's hand goes to a place: the least jerk
  function io(t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }
  var EASE = { lin: function (t) { return t; }, io: io, o: function (t) { return 1 - Math.pow(1 - t, 3); }, i: function (t) { return t * t * t; } };
  function mix(a, b, u) { var p = {}; for (var i = 0; i < CH.length; i++) p[CH[i]] = a[CH[i]] + (b[CH[i]] - a[CH[i]]) * u; p.lk = a.lk + (b.lk - a.lk) * u; p.rk = a.rk + (b.rk - a.rk) * u; return p; }   // a knee that changes sides passes through the straight leg
  var ZERO = { x: 0, up: 0, sp: 0, hd: 0, la: 0, lf: 0, ra: 0, rf: 0, lx: 0, ly: 0, rx: 0, ry: 0, lk: 1, rk: 1 };

  // a version of a movement → its segments, from its first pose on: the way INTO the first pose is the engine's (from
  // wherever he is). `v`: the version asked for; none, or one that is not there, is the one the table moves by
  function versionOf(id, v) { var m = g.AzariaMoves[id] || g.AzariaWays[id], l = m.versions; return l.filter(function (x) { return x.v === +v; })[0] || l.filter(function (x) { return x.v === m.use; })[0]; }
  function keysOf(d) {
    var L = g.Lineman, keys = d.loop ? L.loop(d.loop).keys : d.keys.slice();
    return d.walk ? keys.concat([[260, "io", ZERO]], L.loop("pace").keys) : keys;
  }
  function script(id, d) {
    var keys = keysOf(d), segs = [], t = 0, prev = Object.assign({}, ZERO, keys[0][2]), first = Object.assign({}, prev);
    keys.slice(1).forEach(function (k) { var b = Object.assign({}, prev, k[2] || {}); segs.push({ t: t, d: k[0], e: EASE[k[1] || "io"], a: prev, b: b }); t += k[0]; prev = b; });
    return { id: id, v: d.v, segs: segs, ms: t, first: first, into: Math.max(230, Math.min(260, keys[0][0])), beat: d.beat || 640, own: d.own ? 1 : 0,
             then: g.AzariaMoves[id].then || [id], dial: d.dial || 0, face: d.face || 0 };
  }
  var made = {};
  function get(id, v) { if (!g.AzariaMoves[id]) id = "think"; var d = versionOf(id, v), k = id + "." + d.v; return made[k] || (made[k] = script(id, d)); }
  function at(m, ms) {
    if (!m.segs.length) return m.first;
    var i = m.segs.length - 1; while (i > 0 && m.segs[i].t > ms) i--;
    var q = m.segs[i], u = q.d ? q.e(Math.max(0, Math.min(1, (ms - q.t) / q.d))) : 1, p = mix(q.a, q.b, u); p.lk = q.b.lk; p.rk = q.b.rk; return p;
  }

  // the watch on his wrist, the one thing he owns: a ring round the raised forearm, and the arm is not drawn inside it (a
  // mask, so any ground shows through). Where the forearm is, is read off the drawn body → [x, y]
  var DIAL = 0.58, HOLE = 0.28, masks = 0;
  function wrist(body) { var n = body.match(/-?[\d.]+/g).map(Number); return [n[12] + (n[14] - n[12]) * 0.55, n[13] + (n[15] - n[13]) * 0.55]; }
  function ring(c, k) { function o(r) { return "M" + (c[0] - r) + " " + c[1] + "a" + r + " " + r + " 0 1 0 " + 2 * r + " 0a" + r + " " + r + " 0 1 0 " + -2 * r + " 0"; } return k ? o(DIAL * k) + o(HOLE * k) : ""; }
  function maskOf(id, c, k) { return '<mask id="' + id + '" maskUnits="userSpaceOnUse" x="-9" y="-9" width="24" height="24"><rect x="-9" y="-9" width="24" height="24" fill="#fff"/><circle cx="' + c[0] + '" cy="' + c[1] + '" r="' + HOLE * k + '" fill="#000"/></mask>'; }
  // one still picture of a movement, as a string
  function still(id, v, ms) {
    var L = g.Lineman, m = get(id, v), sh = L.shapes({ pose: at(m, ms == null ? m.face : ms), k: 0 }, L.W), h = sh.head, c = m.dial ? wrist(sh.body) : null, mk = "azb" + ++masks;
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="' + L.VIEW.join(" ") + '" class="lineman" aria-hidden="true">' + (c ? maskOf(mk, c, 1) : "") + '<path fill="none" stroke="currentColor"' + (c ? ' mask="url(#' + mk + ')"' : "") + ' stroke-width="' + L.W +
      '" stroke-linecap="round" stroke-linejoin="round" d="' + sh.body + '"/><rect fill="currentColor" x="' + h.x + '" y="' + h.y + '" width="1" height="1" rx="' + h.rx + '"/>' +
      (c ? '<path fill="currentColor" fill-rule="evenodd" d="' + ring(c, 1) + '"/>' : "") + "</svg>";
  }

  // the pulse of a moment: energy 0…1 → beats a minute. An ordinary calm request (a third) is the base itself
  var CALM = 72, LOW = 0.84, HIGH = 1.5;
  function pulseOf(energy, base, span) {
    var e = Math.max(0, Math.min(1, energy)), k = span == null ? 1 : span, f = e < 0.34 ? LOW + (1 - LOW) * e / 0.34 : 1 + (HIGH - 1) * Math.pow((e - 0.34) / 0.66, 1.25);
    return (base || CALM) * (1 + (f - 1) * k);
  }

  // mount(el, opts) — he stands in `el` as his mark until something happens. opts: model, base (his pulse at rest), span
  // (how far the context moves it: 0 not at all, 1), onread(reading), now() (a film's clock).
  //   hear(role, text) → what was read, and he is already moving     move(id, energy)     rest() — he is his mark again
  function mount(el, opts) {
    opts = opts || {};
    var L = g.Lineman, NS = "http://www.w3.org/2000/svg", mk = "azb" + ++masks, dialOn = false, node = document.createElementNS(NS, "svg"), raf = 0, alive = true;
    node.setAttribute("viewBox", L.VIEW.join(" ")); node.setAttribute("class", "lineman"); node.setAttribute("aria-hidden", "true"); node.setAttribute("focusable", "false");
    node.innerHTML = '<path fill="none" stroke="currentColor" stroke-width="' + L.W + '" stroke-linecap="round" stroke-linejoin="round"/><rect fill="currentColor"/><rect fill="currentColor"/><path fill="currentColor" fill-rule="evenodd"/>' + maskOf(mk, [0, 0], 0);
    el.textContent = ""; el.appendChild(node);
    var o = { base: opts.base || CALM, span: opts.span == null ? 1 : opts.span, use: opts.use || {} }, clock = opts.now || function () { return g.performance.now(); };
    var still = !opts.force && g.matchMedia && g.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var cur = null, from = { pose: ZERO, k: 1, dial: 0 }, st = from, t0 = 0, ms = 0, last = 0, phase = 0, bpm = o.base, want = 0.33, turn = 0, wait = null, via = null, stay = "", stayV = 0, SLIM = 170;
    cost.figures++;

    // only what an eye can see is drawn: a frame in which no line moved half a pixel of the screen is let go (a pose that is
    // held costs nothing but its arithmetic)
    var grid = 0, seen = "";
    function paint(s, whole) {
      var sh = L.shapes(s, L.W);
      if (!grid) grid = 2 * ((el.clientWidth || 34) / L.VIEW[2]) * (g.devicePixelRatio || 1);
      var key = sh.body.replace(/-?[\d.]+/g, function (v) { return Math.round(v * grid); }) + Math.round(sh.head.x * grid) + "," + Math.round(sh.head.y * grid) + "," + Math.round(s.k * 40) + (s.k === 1 ? "m" : "") + "," + Math.round(s.dial * 20);
      if (key === seen && !whole) return;
      seen = key; cost.drawn++;
      var b = node.childNodes[0], l = node.childNodes[1], h = node.childNodes[2], n;
      b.setAttribute("d", sh.body);
      if (sh.line) { for (n in sh.line) l.setAttribute(n, sh.line[n]); l.removeAttribute("display"); } else l.setAttribute("display", "none");
      for (n in sh.head) h.setAttribute(n, sh.head[n]);
      if (s.dial || dialOn) {
        var c = wrist(sh.body), o_ = node.childNodes[4].childNodes[1];
        node.childNodes[3].setAttribute("d", ring(c, s.dial)); o_.setAttribute("cx", c[0]); o_.setAttribute("cy", c[1]); o_.setAttribute("r", HOLE * s.dial);
        dialOn = s.dial > 0; if (dialOn) b.setAttribute("mask", "url(#" + mk + ")"); else b.removeAttribute("mask");
      }
    }
    // the way through his mark (AzariaWays.between), by the ms at which each part of it ends. null: straight to the next pose
    function passage(own) {
      var w = g.AzariaWays ? versionOf("between", o.use.between) : {}, k = own ? w.mark : w.quick; if (!k) return null;
      var back = st.pose.up < -0.9 ? k.low : k.back, thick = back + k.slim;
      return { back: back, thick: thick, held: thick + k.hold, out: thick + k.hold + k.lead, soon: thick + w.quick.hold };
    }
    // `own`: he goes on by himself; without it somebody spoke, and the way is the quick one
    function go(id, energy, v, own) {
      if (energy != null) want = energy;
      var next = id ? get(id, v || o.use[id]) : null, now = clock(), since = now - t0;
      if (via && next && since < via.thick) {                    // on his way to the mark: he goes on to it, and only what comes after it changes
        cur = next; ms = 0; wait = null; if (!own) via.held = via.out = via.soon;
        if (opts.onmove) opts.onmove(id); return;
      }
      // the mark stands between two poses: one he was in, and another. On his way out of the mark he turns at once
      var been = cur && !via && since >= cur.into && next && (own || next !== cur);
      from = st; via = been && !still ? passage(own) : null; cur = next; t0 = now; grid = 0; ms = 0; wait = null;
      if (still) { st = cur ? { pose: at(cur, cur.face), k: 0, dial: cur.dial } : { pose: ZERO, k: 1, dial: 0 }; paint(st); if (opts.onmove) opts.onmove(id || ""); return; }
      if (!raf) { last = t0; raf = g.requestAnimationFrame(frame); }
      if (opts.onmove) opts.onmove(id || "");
    }
    function frame() {
      if (!alive) return;
      var began = clockNow(); cost.asked++;
      step();
      cost.ms += clockNow() - began;
    }
    function step() {
      var now = clock(), dt = Math.max(0, Math.min(100, now - last)); last = now;
      // the pulse goes up within a few beats and comes down slowly, as a heart's does
      var to = pulseOf(cur ? want : 0.2, o.base, o.span); bpm += (to - bpm) * (1 - Math.exp(-dt / (to > bpm ? 1600 : 6000)));
      phase += dt * bpm / 60000;
      if (via && now - t0 >= via.out) { from = { pose: ZERO, k: via.out > via.held ? 0 : 1, dial: 0 }; t0 += via.out; via = null; }
      var since = now - t0, into = cur ? cur.into : 300;
      if (via) {                                                              // through his mark: folded, thick, a moment as it is, and thin again
        var legs = Object.assign({}, ZERO, { lk: from.pose.lk, rk: from.pose.rk }), f = Math.min(1, since / via.back);
        st = { pose: f < 1 ? mix(from.pose, legs, reach(f)) : ZERO, dial: from.dial * (1 - f),
               k: f < 1 ? 0 : since < via.thick ? io((since - via.back) / (via.thick - via.back)) : since < via.held ? 1 : 1 - io((since - via.held) / (via.out - via.held)) };
      } else if (since < into || (!cur && since < into + SLIM)) {                 // on his way: from where he is, at once
        if (cur) st = { pose: mix(from.pose, cur.first, reach(since / into)), k: from.k * (1 - io(Math.min(1, since / SLIM))), dial: from.dial + (cur.dial - from.dial) * reach(since / into) };
        else st = { pose: mix(from.pose, ZERO, reach(Math.min(1, since / into))), k: from.k + (1 - from.k) * io(Math.max(0, (since - into) / SLIM)), dial: from.dial * (1 - Math.min(1, since / into)) };
      } else if (!cur) { st = { pose: ZERO, k: 1, dial: 0 }; paint(st, true); raf = 0; return; }           // his mark: nothing runs
      else {
        ms += cur.own ? dt : dt * cur.beat * bpm / 60000;
        if (wait && (now - t0 > 2 * 60000 / bpm || ms >= cur.ms)) { var w = wait; go(w[0], w[1], 0, 1); }
        else if (ms >= cur.ms) { if (stay) go(stay, null, stayV, 1); else go(cur.then[turn++ % cur.then.length], want * 0.9 + 0.33 * 0.1, 0, 1); }
        else {
          var p = at(cur, ms), air = Math.sin(phase / 4 * 6.283185);        // one breath in four beats
          if (!cur.own) { p.up += 0.03 * air; p.la -= 1.4 * air; p.ra += 1.4 * air; }
          st = { pose: p, k: 0, dial: cur.dial };
        }
      }
      paint(st); raf = g.requestAnimationFrame(frame);
    }
    paint(st);
    return {
      el: node,
      hear: function (role, text) { var r = run(opts.model || g.AzariaBodyModel, role, text); this.turn(role, r); if (opts.onread) opts.onread(r); return r; },
      // a reading, made here or by another page of his, becomes a movement
      turn: function (role, r) {
        var id = r.move; stay = "";
        if (r.sure < 0.2) id = r.move = role === "u" ? "think" : cur ? cur.id : "none";       // not sure: a person sees him think, and at his own work he goes on as he was
        // a person is answered at once; a step of his own work lets the movement that is on finish two beats
        if (role === "u" || !cur || still) go(id, r.energy); else if (cur.id !== id) wait = [id, r.energy]; else { want = r.energy; wait = null; }
      },
      move: function (id, energy, v) { stay = ""; go(id, energy == null ? 0.33 : energy, v); },
      show: function (id, v) { stay = id; stayV = v; go(id, 0.33, v); },        // one version, again and again: the settings show it so
      rest: function () { stay = ""; go(null); },
      set: function (k, v) { o[k] = v; },
      pulse: function () { return { bpm: bpm, phase: phase }; },
      stop: function () { if (alive) cost.figures--; alive = false; g.cancelAnimationFrame(raf); }
    };
  }

  g.AzariaBody = { words: words, pieces: pieces, run: run, mount: mount, pulseOf: pulseOf, CALM: CALM, still: still, get: get, at: at, keysOf: keysOf, versionOf: versionOf,
                   cost: function () { var m = g.AzariaBodyModel; return Object.assign({ params: m ? m.params : 0, kb: (m && m.kb) || 0 }, cost); } };
})(typeof window !== "undefined" ? window : globalThis);
