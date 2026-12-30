// move.mjs — the workbench of a movement of «עזריה בגוף» (DGO-4562). The procedure: operatives/azaria.movement.md.
//
//   node move.mjs check                 every version that was sealed is still here as it was; which ones have no seal yet
//   node move.mjs seal                  seals the new versions (body/versions.json). It never changes a seal that is there
//   node move.mjs sheet <out.html> [<movement> …]    the frames of each version side by side, large and at the bar's own size
//   node move.mjs read "<words>" …      what the reader chooses for a sentence, how sure it is, and the word that moved him
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import vm from "node:vm";

const web = (f) => readFileSync(new URL(`../web/${f}`, import.meta.url), "utf8"), SEALS = new URL("./versions.json", import.meta.url);
export function load() { const w = { atob }; w.window = w; for (const f of ["lineman.js", "body-moves.js", "body-model.js", "body.js"]) vm.runInNewContext(web(f), w); return w; }
// what a version IS: how it moves. Its name may be put better; its movement may not
export const sealOf = (w, id, d) => createHash("sha256").update(JSON.stringify([w.AzariaBody.keysOf(d), d.beat || 0, d.own ? 1 : 0, d.dial || 0])).digest("hex").slice(0, 16);
// a way of his (AzariaWays) is all it says but its name and its day
export const sealOfWay = ({ v, he, en, on, ...does }) => createHash("sha256").update(JSON.stringify(does)).digest("hex").slice(0, 16);
export const seals = () => { try { return JSON.parse(readFileSync(SEALS, "utf8")); } catch { return {}; } };
export function compare(w, kept = seals()) {
  const now = {}; for (const [id, m] of Object.entries(w.AzariaMoves)) for (const d of m.versions) now[`${id}.${d.v}`] = sealOf(w, id, d);
  for (const [id, m] of Object.entries(w.AzariaWays)) for (const d of m.versions) now[`${id}.${d.v}`] = sealOfWay(d);
  return { now, gone: Object.keys(kept).filter((k) => !(k in now)), changed: Object.keys(kept).filter((k) => k in now && now[k] !== kept[k]), fresh: Object.keys(now).filter((k) => !(k in kept)) };
}

const [cmd, ...rest] = process.argv[1] && import.meta.url.endsWith(process.argv[1].split("/").pop()) ? process.argv.slice(2) : [];
if (cmd === "check" || cmd === "seal") {
  const w = load(), c = compare(w), bad = [...c.gone.map((k) => `${k} is gone: a version is never taken out`), ...c.changed.map((k) => `${k} is not what it was: put it back, and add the change as a new version`)];
  if (bad.length) { console.log(bad.join("\n")); process.exit(1); }
  if (cmd === "seal" && c.fresh.length) writeFileSync(SEALS, `${JSON.stringify(c.now, null, 1)}\n`);
  console.log(`${Object.keys(c.now).length} versions of ${Object.keys(w.AzariaMoves).length} movements and ${Object.keys(w.AzariaWays).length} of his ways, all as they were${c.fresh.length ? ` · ${cmd === "seal" ? "sealed now" : "with no seal yet"}: ${c.fresh.join(", ")}` : ""}`);
} else if (cmd === "read") {
  const w = load(); for (const t of rest) { const r = w.AzariaBody.run(w.AzariaBodyModel, "u", t); console.log(`${t} → ${r.move} · ${Math.round(100 * r.sure)}% · «${r.word}» · ${Math.round(w.AzariaBody.pulseOf(r.energy))} beats a minute`); }
} else if (cmd === "sheet") {
  const [out, ...only] = rest, tokens = "body{margin:0;background:#fff;color:#4c5d2e;font:12px sans-serif}.r{display:flex;align-items:center;border-bottom:1px solid #ddd}.r b{width:96px}.c{width:88px;height:88px}.s{width:34px;height:34px;margin:8px}svg{width:100%;height:100%;overflow:visible}";
  writeFileSync(out, `<!doctype html><meta charset="utf-8"><style>${tokens}</style><div id="x"></div><script>${web("lineman.js")}</script><script>${web("body-moves.js")}</script><script>${web("body.js")}</script><script>
const B=AzariaBody,V=AzariaMoves,N=9,only=${JSON.stringify(only)};x.innerHTML=Object.keys(V).filter(i=>!only.length||only.includes(i)).flatMap(i=>V[i].versions.map(d=>{const m=B.get(i,d.v);return '<div class="r"><b>'+i+' '+d.v+'</b>'+Array.from({length:N},(_,k)=>'<div class="c">'+B.still(i,d.v,k*m.ms/(N-1))+'</div>').join("")+'<div class="s">'+B.still(i,d.v)+'</div></div>'})).join("");</script>`);
  console.log(out);
} else if (cmd) { console.error("move.mjs check | seal | sheet <out.html> [<movement> …] | read \"<words>\" …"); process.exit(2); }
