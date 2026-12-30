/* mien.js — «עזריה בגוף» in the world (DGO-4582): what is said to Azaria and what he answers move his body here as they do in the
   chat. The reader and the movements ARE the chat's (static/body.js, body-moves.js, body-model.js, copies of apps/azaria/web/);
   this file only plays them on a body of three dimensions. The reader weighs 390 KB, so it comes when somebody first speaks to
   him, and what is read stays on this device. */

let coming = null, moves = null;
const one = (src) => new Promise((ok, no) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => no(new Error(src)); document.head.append(s); });
export function limbs(base) { return moves || (moves = one(base + "body-moves.js").then(() => one(base + "body.js")).catch((e) => { moves = null; throw e; })); }      // the movements alone: in the console's bubble the words were read already
export function bring(base) {                               // …and the reader; when one does not come he goes on talking with his hands
  return coming || (coming = limbs(base).then(() => one(base + "body-model.js")).catch((e) => { coming = null; throw e; }));
}

// what he says is moved to sentence by sentence; a long answer is not a play
export const sentences = (text, most = 6) => (String(text || "").replace(/```[\s\S]*?```/g, " ").replace(/[*_#`>|]/g, " ").match(/[^.!?…\n]+[.!?…]*/g) || []).map((s) => s.trim()).filter((s) => /\p{L}{2}/u.test(s)).slice(0, most);

const HANDS = { none: 1, listen: 1, show: 1 };              // while he speaks these are his hands talking (POSES.talk)
export class Mien {
  constructor(on) { this.on = on; this.turn = 0; this.quiet(); }
  quiet() { this.cur = null; this.line = []; this.answering = false; this.ms = 0; this.at = undefined; this.bpm = 72; this.want = 0.33; this.on(""); }
  read(role, text) {
    const B = globalThis.AzariaBody, r = B.run(globalThis.AzariaBodyModel, role, text);
    if (r.sure < 0.2) r.move = role === "u" ? "think" : "none"; return r;
  }
  // a person's words move him at once, and he goes on (his look is the chat's: `then`) until there is an answer
  hear(text) { const r = this.read("u", text); this.line = []; this.answering = false; this.go(r.move === "none" ? "think" : r.move, r.energy); return r; }
  // his answer: a movement for each sentence, then he is done
  answer(text) { const l = sentences(text).map((s) => this.read("a", s)); this.line = l.slice(); this.answering = true; this.next(); return l; }
  // talked to in the console's bubble (DGO-4648) his own page has read the words, and says the movement: a person's goes on until there is an answer, his own is done once
  show(role, r) { if (!Object.hasOwn(globalThis.AzariaMoves, r.move)) return; const weak = r.sure < 0.2; this.line = []; this.answering = role !== "u"; this.go(this.answering ? (weak ? "none" : r.move) : weak || r.move === "none" ? "think" : r.move, r.energy); }
  // …and what he does with no word of a movement: he hears, he works, or he is his own again
  does(how) { const was = this.how; this.how = how; if (how === "hears") { this.line = []; this.answering = false; this.go("listen", 0.2); } else if (how === "works") { if (!this.cur || was === "hears") this.go("think", 0.33); } else if (!this.answering) this.quiet(); }
  next() { const r = this.line.shift(); if (!r) return this.quiet(); this.go(r.move, r.energy); }
  go(id, energy) { this.want = energy; this.ms = 0; if (this.answering && HANDS[id]) { this.cur = { hands: 2600 }; this.on("body"); return; } this.cur = globalThis.AzariaBody.get(id); this.on("body"); }
  // t: seconds. → the chat's pose of this moment (null: his hands). A slow device draws three times a second, and he must still keep up with his words
  pose(t) {
    const B = globalThis.AzariaBody, dt = this.at === undefined ? 0 : Math.max(0, Math.min(0.5, t - this.at)); this.at = t; if (!this.cur) return null;
    const to = B.pulseOf(this.want), m = this.cur; this.bpm += (to - this.bpm) * (1 - Math.exp(-dt / (to > this.bpm ? 1.6 : 6)));
    this.ms += m.hands || m.own ? dt * 1000 : dt * m.beat * this.bpm / 60;
    if (this.ms >= (m.hands || Math.max(m.ms, 1500))) { if (this.answering) this.next(); else this.go(m.then[this.turn++ % m.then.length], this.want * 0.9 + 0.033); return this.cur && !this.cur.hands ? this.cur.first : null; }
    return m.hands ? null : B.at(m, Math.min(this.ms, m.ms));
  }
}
