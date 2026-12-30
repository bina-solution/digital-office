/* tailor.js — cuts the body and the clothes beside the page and not in it, so a slider never stops his movement (cut.js). */
import { measure, body, garment, easeOf, fingered } from "./cut.js";
import { hands } from "./hands.js";

let palms = null;                                             // the hands of the last shape: another shirt does not change them
export function tailor({ shape, wear, cell }) {
  const m = measure(shape), t0 = performance.now(), key = JSON.stringify([m.shape, cell]); if (!palms || palms.key !== key) palms = { key, cut: fingered(m) ? hands(m, cell > 0.026 ? 0.0044 : 0.0036) : null };
  const out = { body: body(m, cell > 0.026 ? 0.023 : 0.019), hands: palms.cut, worn: {}, failed: [] }; let under = 0;
  // from the inside out, as he puts them on: each is cut over the one before it
  for (const [slot, w] of Object.entries(wear || {})) if (w && w.cut) try { out.worn[slot] = garment(m, { ...w, under }, cell); under = Math.max(under, easeOf(w, under)); } catch (e) { out.failed.push([slot, String(e && e.message || e)]); }
  out.ms = Math.round(performance.now() - t0); return out;
}
if (typeof WorkerGlobalScope !== "undefined" && self instanceof WorkerGlobalScope) self.onmessage = (e) => { let out; try { out = tailor(e.data.order); } catch (err) { out = { error: String(err && err.message || err) }; } self.postMessage({ id: e.data.id, out }); };
