// The tanks on the bar (msg 9469): what they say, where they stand, and that whoever joins stands there too. node tests/test_tanks.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "tanks-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href; let said = [];
const pen = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: t.length * parseFloat(o.font.split(" ")[1]) * 0.5 }) : k === "fillText" ? (t) => said.push(t) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
globalThis.document = { hidden: false, createElement: () => ({ width: 1, height: 1, getContext: () => pen, addEventListener() {} }) };
try {
  for (const f of ["kit", "tanks"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const THREE = await import(three), { materials } = await import(join(dir, "kit.mjs")), { Tanks, amount, full, lay, parted, share } = await import(join(dir, "tanks.mjs"));
  const T = (he) => he, G = 1024 ** 3, pc = (id, he, cores, mem, disk, more = []) => ({ id, he, en: he, s: "ok", app: "computers", holds: [{ k: "cpu", he: "ליבות", en: "Cores", unit: "core", of: cores[1], in: cores[0] }, { k: "memory", he: "זיכרון", en: "Memory", unit: "byte", of: mem[1] * G, in: mem[0] * G }, { k: "disk", he: "אחסון", en: "Storage", unit: "byte", of: disk[1] * G, in: disk[0] * G }, ...more] });
  const list = [pc("hp-laptop", "המחשב הלבן", [5.9, 6], [8.7, 11.7], [468, 475.7]), pc("portable-ubuntu", "הדל הישן", [2, 4], [7, 15], [205, 234], [{ k: "gpu", he: "כרטיס מסך", en: "Graphics", unit: "byte", of: 4 * G, in: 0.005 * G }]), pc("vps1", "השרת", [1, 2], [5.7, 7.8], [76, 98]),
    { id: "plan-claude-code", he: "Claude Max", en: "Claude Max", s: "look", holds: [{ k: "week", he: "השבוע", en: "This week", unit: "percent", of: 100, in: 5, left: true }, { k: "hours", he: "חמש שעות", en: "Five hours", unit: "percent", of: 100, in: 100, left: true }] },
    { id: "credit-deepseek-official", he: "DeepSeek", en: "DeepSeek", s: "look", holds: [{ k: "credit", he: "קרדיט", en: "Credit", unit: "usd", of: null, in: 0, left: true }] },
    { id: "credit-google-gemini", he: "Gemini", en: "Gemini", s: "quiet", holds: [{ k: "credit", he: "קרדיט", en: "Credit", unit: "percent", of: 100, in: null, left: true }] },
    { id: "local-models", he: "מודלים מקומיים", en: "Local models", s: "ok", holds: [{ k: "credit", he: "ללא הגבלה", en: "No limit", unit: "percent", of: null, in: null, left: true }] }];

  // ── what they say
  const [hp, , , claude, deep, gemini, home] = list;
  assert.deepEqual(amount(hp.holds[2], T), ["98%", "468 / 476 GB"]); assert.deepEqual(amount(hp.holds[0], T), ["98%", "5.9 / 6"]); assert.deepEqual(amount(claude.holds[0], T), ["5%", "נשאר"]);
  assert.deepEqual(amount(deep.holds[0], T), ["$0.00", "נשאר"]); assert.deepEqual(amount(gemini.holds[0], T), ["?", "לא מוסר"], "a provider that does not say is no number"); assert.deepEqual(amount(home.holds[0], T), ["∞", "ללא הגבלה"]);
  assert.ok(full(hp.holds[2]) && full(claude.holds[0]) && !full(claude.holds[1]) && !full(hp.holds[1]) && !full(gemini.holds[0]) && !full(home.holds[0]), "what is nearly gone is seen from afar, and what is not known is no alarm");
  assert.equal(share(gemini.holds[0]), null);

  // ── where they stand: all of it on the straight part, none in another, and a larger thing is a larger tank
  const rows = parted(list); assert.deepEqual(rows.back.map((g) => g.id), ["hp-laptop", "portable-ubuntu", "vps1"]);
  for (const many of [list, [...list, pc("macbook", "המקבוק", [2, 8], [9, 16], [200, 460]), ...[1, 2, 3, 4, 5].map((i) => ({ ...gemini, id: "credit-" + i }))]]) for (const [row, own] of Object.entries(parted(many))) {
    const all = lay(own, row).flatMap((g) => g.tanks).sort((a, b) => a.x - b.x); assert.ok(all.every((t) => Math.abs(t.x) + t.r + 0.018 <= 1.53), `${row}: on the bar`); for (let i = 1; i < all.length; i++) assert.ok(all[i].x - all[i - 1].x > all[i].r + all[i - 1].r + 0.02, `${row}: apart`);
  }
  const L = lay(rows.back, "back"), disk = (i) => L[i].tanks[2]; assert.ok(L[0].x > L[1].x && L[1].x > L[2].x, "right to left, as the page is read"); assert.ok(disk(0).h > disk(1).h && disk(1).h > disk(2).h && disk(0).r > disk(2).r);

  // ── built, moved, and built again only when the things themselves are others
  let dark = 0, asked = 0; const mats = materials(), t = new Tanks(mats, { T, HE: true, ROOT: "/x/", changed: () => dark++, fetch: async (u) => { asked++; assert.equal(u, "/x/api/tanks"); return { ok: true, json: async () => ({ ok: true, tanks: list, asking: false }) }; } }), cam = { position: new THREE.Vector3(-12, 1.6, -4) };
  t.tick(0.1, cam); await new Promise((r) => setTimeout(r, 5)); assert.equal(asked, 1); assert.equal(dark, 1); assert.equal(t.plates.length, 7);
  for (const w of ["המחשב הלבן", "98%", "468 / 476 GB", "Claude Max", "Gemini", "לא מוסר"]) assert.ok(said.includes(w), "it is written: " + w);
  for (let i = 0; i < 300; i++) t.tick(0.05, cam, false); const spot = (id) => t.spots.find((s) => s.id === id); assert.ok(Math.abs(spot("hp-laptop/disk").now - 468 / 475.7) < 1e-6, "the liquid came to where it is"); assert.ok(!spot("credit-google-gemini/credit"), "nothing is poured where nothing is known"); assert.equal(spot("local-models/credit").to, 1);
  assert.equal(asked, 1, "once in half a minute"); const less = structuredClone(list); less[0].holds[1].in = 3 * G; t.take(less); assert.equal(dark, 1, "another number moves the liquid alone"); assert.ok(spot("hp-laptop/memory").now > spot("hp-laptop/memory").to);
  t.take(less.slice(1)); assert.equal(dark, 2); assert.equal(t.plates.length, 6); t.take(less.map((g, i) => (i === 2 ? { ...g, s: "off", holds: [] } : g))); assert.ok(said.includes("לא עונה עכשיו")); t.take(list);
  const V = new THREE.Vector3(), box = new THREE.Box3().setFromObject(t.still); assert.ok(box.min.x > -7.5 && box.max.x < -6.35 && box.min.z > -5.75 && box.max.z < -2.55 && box.min.y >= 1.05, `on the bar's straight end, and nowhere else: ${JSON.stringify(box)}`);
  let n = 0, tri = 0; t.root.traverse((o) => { if (o.isMesh) { n++; tri += (o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position.count) / 3 * (o.isInstancedMesh ? o.count : 1); assert.ok([...o.geometry.attributes.position.array].every(Number.isFinite)); } }); assert.ok(n < 22 && tri < 40000, `${n} draws, ${tri} triangles`);

  // ── nothing stands before the words: whoever looks straight at a plate meets the plate
  t.root.updateMatrixWorld(true); for (const p of t.plates) { const c = p.getWorldPosition(new THREE.Vector3()), n = p.getWorldDirection(new THREE.Vector3()), met = new THREE.Raycaster(c.clone().addScaledVector(n, 0.05), n.clone().negate()).intersectObjects([t.still, p], true)[0]; assert.equal(met?.object, p, `the words of ${p.userData.id} are seen`); }

  // ── a touch: the one he meant, and where he then stands
  t.root.updateMatrixWorld(true); const from = new THREE.Vector3(-10, 1.62, -4.16 + L[0].x), hit = t.hit(new THREE.Ray(from, V.set(-6.91, 1.8, -4.16 + L[0].x).sub(from).normalize())); assert.equal(hit?.g.id, "hp-laptop"); const s = t.stand(hit); assert.ok(s.at[0] < -8 && Math.abs(s.at[1] - (-4.16 + L[0].x)) < 1e-6 && s.look[0] > s.at[0]); assert.equal(t.hit(new THREE.Ray(from, new THREE.Vector3(-1, 0, 0))), null);
  console.log(`tanks: ok (${t.spots.length} tanks, ${n} draws, ${Math.round(tri / 1000)}k triangles)`);
} finally { rmSync(dir, { recursive: true, force: true }); }
