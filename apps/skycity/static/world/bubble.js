/* bubble.js — whoever goes up to Azaria here talks to him in «עזריה בבועה», the console's own (DGO-4648, msg 9240: «שזה יתבסס על
   אותו קוד … אני יכול להקליד לו, לפתוח מצלמה, ולפתוח מיקרופון ממש, בדיוק כמו הווידג'ט»). This page stands in a frame of the
   console, so nothing of the bubble is drawn here: the world asks for it, the console opens it over this frame
   (platform-base/console/static/app.js WORLD), and tells the world what he does, for his body.

     asked   hello · open · close · did { n, say }
     told    can { on } · opened · no · closed { why, words } · top { top, left, right } · state { does } · body { role, move, energy, sure } · do { n, text }

   What he answers never comes here, nor what is asked of him; only a short line that asks nothing, since it may be an order
   to him («צא החוצה»), and the world answers with what he says to it. While somebody is being recorded the world does not
   put the bubble away: it waits until that was sent. A page that stands alone, or in a console from before this, has the card it always had. */

// the page that holds this one: by the browser's word, or the console this address is of
export function holder(l, base, from) {
  const a = l.ancestorOrigins; if (a && a.length) return a[0]; if (base !== null) return base || l.origin;
  try { return new URL(from).origin; } catch { return ""; }
}

const part = (v) => Math.max(0, Math.min(1, Number(v) || 0)), WAIT = 2500, REST = 60e3;
export class Bubble {
  // on: can() · closed(why, words) · state(does) · body(role, r) · order(text) → what he says to it, or ""
  constructor(on, to, up = window.parent, here = window) {
    Object.assign(this, { on, to, up, can: false, open: false, hears: false, after: false, at: null, rest: 0, late: 0 }); if (!to || up === here) { this.to = ""; return; }
    here.addEventListener("message", (e) => { if (e.source === up && e.origin === to && e.data && e.data.type === "bina:azaria") this.hear(e.data); });
    here.addEventListener("pagehide", () => this.leave(true)); this.hello();
  }
  say(m) { if (this.to) this.up.postMessage({ type: "bina:azaria", ...m }, this.to); }
  hello() { if (Date.now() >= this.rest) this.say({ op: "hello" }); }
  // → true: he is talked to in the bubble. false: there is none, and the card here does it
  meet() {
    if (!this.can) { this.hello(); return false; } this.after = false;
    if (!this.open && !this.late) { this.say({ op: "open" }); this.late = setTimeout(() => this.gone("off", ""), WAIT); } return true;
  }
  leave(now) { if (this.hears && !now) { this.after = true; return; } const was = this.open || this.late; this.shut(); if (was) this.say({ op: "close" }); }
  shut() { clearTimeout(this.late); this.late = 0; this.open = this.hears = this.after = false; this.at = null; }
  gone(why, words) { this.shut(); if (why === "off") { this.can = false; this.rest = Date.now() + REST; } this.on.closed(why, words); }
  // where it is on this page, in its own pixels
  box(w, h) { return this.open && this.at ? { top: this.at.top * h, left: this.at.left * w, right: this.at.right * w } : null; }
  hear(m) {
    if (m.op === "can") { this.can = !!m.on; if (this.can) this.on.can(); }
    else if (m.op === "opened") { if (!this.late) return void this.say({ op: "close" }); clearTimeout(this.late); this.late = 0; this.open = true; }      // he was left before it came
    else if (m.op === "no") { if (this.late) this.gone("off", ""); }
    else if (m.op === "closed") { if (this.open || this.late) this.gone(m.why === "off" ? "off" : "", String(m.words || "").slice(0, 2000)); }
    else if (m.op === "do") this.say({ op: "did", n: m.n, say: this.open ? String(this.on.order(String(m.text || "").slice(0, 200)) || "") : "" });
    else if (!this.open && !this.late) return;               // (what he does is told as it opens, a moment before «opened»)
    else if (m.op === "top") this.at = { top: part(m.top), left: part(m.left), right: part(m.right) };
    else if (m.op === "state") { this.hears = m.does === "hears"; this.on.state(this.hears || m.does === "works" ? m.does : ""); if (this.after && !this.hears) this.leave(); }
    else if (m.op === "body") this.on.body(m.role === "u" ? "u" : "a", { move: String(m.move || ""), energy: part(m.energy), sure: part(m.sure) });
  }
}

// ── an order to him in the world: one plain thing, said to him as one says it to a person who stands there. Whatever is not plain is null, and
// goes to him as words do: «צא החוצה ותגיד לי מה יש שם» is a talk, not an order ──
const AROUND = /^(?:(?:היי|הי|אהלן|שלום|hey|hi|ok|okay|אוקיי|טוב|יאללה)\s+|(?:עזריה|azaria)\s+|(?:בבקשה|please|אתה יכול|תוכל|can you|could you)\s+)/i, AFTER = /\s+(?:בבקשה|תודה|עכשיו|רגע|אחי|עזריה|please|now|azaria)$/i;
const ORDERS = [
  ["out", /^(?:(?:צא|תצא|לצאת|לך|תלך|ללכת|בוא|רוץ|תרוץ)\s+(?:ה?חוצה|לחוץ|ל?רחוב)|(?:בוא\s+)?(?:נצא|נלך)\s+(?:ה?חוצה|לחוץ|לרחוב)|(?:go|walk|step|come)\s+(?:out|outside))$/i],
  ["here", /^(?:(?:בוא|תבוא|לבוא|גש|תיגש|תתקרב|התקרב)(?:\s+(?:אליי?|אלי|לכאן|לפה|הנה|איתי|אחריי?|קרוב))?|(?:לך|תלך)\s+(?:איתי|אחריי?)|come(?:\s+(?:here|to me|with me|closer))?|follow me)$/i],
  ["back", /^(?:(?:חזור|תחזור|לחזור|לך|תלך)\s+(?:ל?(?:ה?דלפק|ה?קבלה|ה?מקום|ה?עמדה)(?:\s+שלך)?|למקומך|חזרה|פנימה)|(?:חזור|תחזור|היכנס|תיכנס|כנס)\s+(?:פנימה|חזרה)|היכנס|תיכנס|go\s+(?:back|inside|in)(?:\s+to\s+(?:the\s+)?(?:desk|reception|counter))?|come\s+(?:back|in|inside))$/i],
  ["stay", /^(?:(?:עצור|תעצור|חכה|תחכה|תישאר|הישאר|עמוד|תעמוד)(?:\s+(?:כאן|פה|שם|במקום|רגע))?|(?:stop|wait|stay)(?:\s+(?:here|there))?)$/i],
  ["tour", /^(?:(?:קח|תיקח)\s+אותי\s+לסיור|(?:תעשה|עשה|תן)\s+(?:לי\s+)?(?:את\s+ה)?סיור|(?:בוא\s+)?נ(?:צא|עשה)\s+ל?סיור|תראה\s+לי\s+את\s+ה(?:מקום|לשכה|עיר|בניין)|show me around|give me a tour)$/i],
];
const TO = /^(?:(?:לך|תלך|גש|תיגש|עבור|תעבור|צא|תצא|(?:בוא\s+)?נלך|(?:בוא\s+)?נצא)\s+(?:אל\s+ה?|ל)-?|(?:go|walk)\s+to\s+(?:the\s+)?)(.+)$/i;
const PLACE = [["terrace", /^ה?מרפסת$|^terrace$/i], ["work", /^(?:(?:חלל|אזור)\s+ה?עבודה|ה?שולחנות|work area|desks)$/i], ["group", /^(?:שולחן\s+ה?קבוצה|group table)$/i], ["rest", /^(?:(?:חלל|אולם|אזור)\s+ה?מנוחה|rest(?:ing)? hall)$/i]];
/** @returns {{ do: string, to?: string } | null} */
export function orderOf(text) {
  let t = String(text || ""); if (t.length > 80 || /[?\n]/.test(t.trim())) return null; t = t.replace(/["״“”„,.!…]/g, " ").replace(/\s+/g, " ").trim();
  for (let was = ""; was !== t;) { was = t; t = t.replace(AROUND, "").replace(AFTER, "").trim(); }
  for (const [name, re] of ORDERS) if (re.test(t)) return { do: name };
  if (/^(?:חזור|תחזור)$/.test(t)) return { do: "back", bare: true };      // …to one who is away from his desk; to one who stands at it these are words («say it again»)
  const m = TO.exec(t), p = m && PLACE.find(([, re]) => re.test(m[1].trim())); return p ? { do: "to", to: p[0] } : null;
}
