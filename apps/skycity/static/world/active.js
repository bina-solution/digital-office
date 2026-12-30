/* active.js — who is at an app now, over its desk (DGO-4678, the owner in dgo103: «כל מי שפתוח על מסמכים כרגע», «אם סוכן … בעשר דקות האחרונות»).

   The server says who (active.py, `active` of GET /api/world): a person who has the app open, and the agent who did something in it in the
   last ten minutes. A plate stands over that desk and nowhere else, in the hall and on the app's own floor: its light is lime while it is now.
   What this person himself has open is said by his page with its question (`said`): the app on the desk he sits at, and what the console
   he looks from has open (it answers `bina:tiles` with `open` too; an older one says nothing). Only which app, never what he does in it. */
import * as THREE from "three";
import { plate } from "./stations.js";
import { W, H, MID } from "./apps.js";

export const NOW = 60, WITHIN = 600, MOST = 24;                       // seconds that are «now» · how long one is said to be at it (active.py) · plates at once
const name = (r, T, N) => (r.you ? T("אני", "Me") : r.who || (r.n > 1 ? T(`עזריה ב־${N(r.n)} שיחות`, `Azaria in ${N(r.n)} conversations`) : T("עזריה", "Azaria")));
const ago = (s, T, N) => { const m = Math.max(1, Math.round(s / 60)); return s < NOW ? T("עכשיו", "now") : m === 1 ? T("לפני דקה", "a minute ago") : T(`לפני ${N(m)} דק׳`, `${N(m)} min ago`); };

/* rows: [{who, ago, you} | {n, ago}], the nearest first → the plate's word: two of them, and how many more */
export function words(rows, T, N) {
  const say = (t, n) => rows.slice(0, 2).map((r) => `${name(r, t, n)} · ${ago(r.ago, t, n)}`).join("  ") + (rows.length > 2 ? "  " + t(`ועוד ${n(rows.length - 2)}`, `and ${n(rows.length - 2)} more`) : "");
  return { s: rows[0].ago < NOW ? "ok" : "quiet", he: say((he) => he, N), en: say((_he, en) => en, N) };
}

export class Signs {
  constructor(apps, { T, N, into, clock = () => Date.now() }) { Object.assign(this, { apps, T, N, into, clock, now: {}, of: new Map(), was: new Map(), floor: new Map(), hall: null }); }
  line(desks) { const rows = desks.flatMap((d) => this.now[d.id] || []); if (!rows.length) return ""; const w = words(rows.sort((a, b) => a.ago - b.ago), this.T, this.N); return this.T(w.he, w.en); }      // the same in the lift's list, for a floor

  take(active) { this.now = active || {}; this.draw(); }
  // the desks may be others than a moment ago (a floor was entered, the herd changed): a plate goes with the very desk it stands over
  draw() {
    const on = [...this.apps.desks, ...this.apps.laid.filter((d) => !d.small)].filter((d) => this.now[d.id]).slice(0, MOST), keep = new Set(on);
    for (const [d, o] of this.of) if (!keep.has(d)) { this.of.delete(d); o.removeFromParent(); const m = o.children[0]; m.geometry.dispose(); m.material.map.dispose(); m.material.dispose(); }
    for (const d of on) {
      const now = words(this.now[d.id], this.T, this.N), said = JSON.stringify(now); let o = this.of.get(d);
      if (!o) {
        const top = d.box ? d.box.to : MID + H / 2; o = new THREE.Group(); o.position.set(d.x, top, d.z); o.rotation.y = d.turn || 0; o.add(plate({ w: d.size ? d.size.w : W, h: -0.06, d: d.size ? 0.2 : -0.4 }, { T: this.T, now })); o.said = said; this.of.set(d, o); this.into(d).add(o);
      } else if (o.said !== said) { o.said = said; o.children[0].again(now); }
    }
  }
  tick() {                                                                        // every picture: what is cheap to ask
    const a = this.apps; let same = this.hall === a.desks; for (const [p, l] of a.placed) if (this.floor.get(p) !== l) { this.floor.set(p, l); same = false; } if (!same) { this.hall = a.desks; this.draw(); }
    for (const [d, o] of this.of) o.visible = !(a.on && d === a.at);               // he looks at that very screen, and on a telephone it stands up as high as the plate
  }

  // ── what he has open himself ──
  opened(id, secs = 0) { const t = this.clock() - secs * 1000; if (t > (this.was.get(id) || 0)) this.was.set(id, t); }
  heard(open) { for (const o of open.slice(0, 8)) { const [tile, secs] = Array.isArray(o) ? o : []; if (typeof secs !== "number" || !(secs >= 0 && secs <= WITHIN)) continue; const d = this.apps.desks.find((q) => this.apps.tile(q) === tile); if (d) this.opened(d.id, secs); } }      // the console's own name of the app → the herd's
  said() {                                                                        // → «at=…» of his next question, or nothing. A desk with no page on it (its computer is off) is no app he has open
    const a = this.apps; if (a.on && a.at && a.live.frame) this.opened(a.at.id); const now = this.clock(), out = [];
    for (const [id, t] of [...this.was].sort((p, q) => q[1] - p[1])) { const s = Math.max(0, Math.round((now - t) / 1000)); if (s > WITHIN) this.was.delete(id); else if (out.length < 6) out.push(encodeURIComponent(id) + "~" + s); }
    return out.length ? "at=" + out.join(",") : "";
  }
}
