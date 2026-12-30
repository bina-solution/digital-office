// The streets of any other place, without a screen: a tile as OpenMapTiles packs it is read into what the country's tiles are, and the heights' picture into heights. node tests/test_there.mjs [a tile.pbf …]
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "there-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href; process.on("exit", () => rmSync(dir, { recursive: true, force: true }));
for (const f of ["kit", "land", "dwelling", "there"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
const { town, heights, layers, There } = await import(join(dir, "there.mjs")), { blocks, chart, xz } = await import(join(dir, "land.mjs"));

// ── a maker of tiles, small: the format as its specification says it ──
const num = (v) => { const o = []; do { o.push((v % 128) | (v > 127 ? 128 : 0)); v = Math.floor(v / 128); } while (v > 0); return o; }, part = (n, body) => [...num(n * 8 + 2), ...num(body.length), ...body], zig = (v) => num(v < 0 ? -v * 2 - 1 : v * 2), str = (s) => [...new TextEncoder().encode(s)];
const real = (v) => [...new Uint8Array(new Float32Array([v]).buffer)], value = (v) => (typeof v === "string" ? part(1, str(v)) : typeof v === "boolean" ? [7 * 8, v ? 1 : 0] : Number.isInteger(v) ? [5 * 8, ...num(v)] : [2 * 8 + 5, ...real(v)]);
const lines = (kind, rings) => { let x = 0, y = 0; const o = []; for (const r of rings) { r.forEach(([a, b], i) => { if (i === 0) o.push(...num(1 * 8 + 1)); if (i === 1) o.push(...num((r.length - 1) * 8 + 2)); o.push(...zig(a - x), ...zig(b - y)); x = a; y = b; }); if (kind === 3) o.push(...num(1 * 8 + 7)); } return o; };
const layer = (name, feats) => { const keys = [], vals = [], id = (l, v) => { let i = l.indexOf(v); if (i < 0) i = l.push(v) - 1; return i; }, body = feats.map(([kind, tags, rings]) => part(2, [...part(2, Object.entries(tags).flatMap(([k, v]) => [...num(id(keys, k)), ...num(id(vals, v))])), 3 * 8, kind, ...part(4, lines(kind, rings))])); return part(3, [15 * 8, 2, ...part(1, str(name)), ...body.flat(), ...keys.flatMap((k) => part(3, str(k))), ...vals.flatMap((v) => part(4, value(v))), ...num(5 * 8), ...num(4096)]); };
const box = (x, y, w, h = w) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]], back = (r) => [...r].reverse();

const buf = new Uint8Array([
  ...layer("building", [[3, { render_height: 120 }, [box(1000, 1000, 40)]], [3, { render_height: 24.5 }, [box(2000, 2000, 60), back(box(2020, 2020, 20))]], [3, { render_height: 5 }, [box(3000, 3000, 20)]], [3, { render_height: 30, hide_3d: true }, [box(3500, 3500, 20)]], [3, { render_height: 0 }, [box(3600, 3600, 20)]],
    [3, { render_height: 9 }, [box(-20, 500, 30)]], [3, { render_height: 9 }, [box(-10, 700, 30)]], [3, { render_height: 40 }, [box(-64, 1500, 164, 50)]], [3, { render_height: 12 }, [box(200, 200, 30), box(300, 300, 30)]]]),
  ...layer("transportation", [[2, { class: "motorway" }, [[[0, 0], [4096, 4096]]]], [2, { class: "minor" }, [[[0, 100], [50, 100]], [[60, 100], [90, 120]]]], [2, { class: "primary", brunnel: "tunnel" }, [[[0, 9], [9, 9]]]], [2, { class: "rail" }, [[[0, 5], [9, 5]]]], [2, { class: "path", subclass: "pedestrian" }, [[[5, 5], [9, 5]]]]]),
  ...layer("water", [[3, { class: "ocean" }, [box(0, 0, 4096), back(box(1000, 1000, 500))]]]), ...layer("landcover", [[3, { class: "grass" }, [box(10, 10, 300)]], [3, { class: "ice" }, [box(10, 10, 300)]]]), ...layer("landuse", [[3, { class: "residential" }, [box(0, 0, 2000)]]]),
  ...layer("place", [[1, { class: "suburb", name: "Lower Manhattan", "name:he": "מנהטן תחתית", rank: 1 }, [[[2048, 2048]]]], [1, { class: "country", name: "USA" }, [[[1, 1]]]]]), ...layer("poi", [[1, { class: "shop" }, [[[1, 1]]]]])]).buffer;
const L = layers(buf, ["building", "place"]); assert.deepEqual(Object.keys(L), ["building", "place"], "a layer nobody asked for was read"); assert.equal(L.building[0].tags.render_height, 120); assert.ok(Math.abs(L.building[1].tags.render_height - 24.5) < 1e-6); assert.equal(L.building[3].tags.hide_3d, true);

const wide = 1870, t = town(buf, wide), hs = [...t.built.head], sizes = [...t.built.many];
assert.equal(t.built.n, 7, "houses: " + hs); assert.ok(hs.includes(1200) && hs.includes(245) && !hs.includes(300) && !hs.includes(0), "a house that is another's outline, or under the ground, stands"); assert.equal(hs.filter((h) => h < 0).length, 1, "a height nobody wrote is said to be known"); assert.ok(sizes.includes(4 + 4 + 2), "the court of a house was built over");
assert.equal(hs.filter((h) => h === 90).length, 1, "a house on the edge is drawn by two tiles, or by none"); assert.equal(hs.filter((h) => h === 120).length, 2, "one row of the map with two houses");
{ let p = 0; for (let i = 0; i < t.built.n; i++) { if (hs[i] === 400) for (let j = 0; j < sizes[i]; j++) assert.ok(t.built.pts[(p + j) * 2] >= 0, "a long house goes over the edge into its neighbour's tile"); p += sizes[i]; } }
assert.deepEqual([...t.roads.head].sort(), [0, 5, 5, 6], "a tunnel, or a railway, is a road"); assert.deepEqual([...t.land.head], [5, 3, 0], "homes first, then the green, and the water over them"); assert.equal(t.land.many[2], 10, "an island is under the water");
assert.deepEqual(t.names.map((n) => n.he), ["מנהטן תחתית"]); assert.throws(() => town(buf.slice(0, 200), wide), /cut short/);
const { g } = blocks(t.built, wide, () => 0); let y = 0; for (let i = 1; i < g.attributes.position.count * 3; i += 3) y = Math.max(y, g.attributes.position.array[i]); assert.equal(Math.round(y), 120); assert.ok(g.index.count > 0 && [...g.index.array].every((i) => i < g.attributes.position.count));

// ── the heights: a slope read out of the picture is that slope, and two neighbours meet at their edge ──
const picture = (f) => { const p = new Uint8ClampedArray(512 * 512 * 4); for (let j = 0; j < 512; j++) for (let i = 0; i < 512; i++) { const v = f(i + 0.5, j + 0.5) + 32768, o = (j * 512 + i) * 4; p[o] = v >> 8; p[o + 1] = v & 255; p[o + 2] = (v % 1) * 256; p[o + 3] = 255; } return p; };
const f = (x, z) => 4100 + x * 0.5 - z * 0.25, a = heights(picture(f)), b = heights(picture((x, z) => f(x + 512, z))), q = heights(picture(f), 256, 0, 256);
for (const [i, j] of [[0, 0], [64, 0], [32, 64], [64, 64]]) assert.ok(Math.abs(a[j * 65 + i] / 10 - f(i * 8, j * 8)) < 0.1, `the height at ${i},${j}`); for (let j = 0; j < 65; j++) assert.ok(Math.abs(a[j * 65 + 64] - b[j * 65]) < 0.2, "a step between two tiles"); assert.ok(Math.abs(q[64] - a[64]) < 0.2 && Math.abs(q[0] - a[32]) < 0.2, "a quarter of a picture is not where it should be");

// ── the map round a point: a metre there is a metre, and back ──
for (const p of [[-74.006, 40.71], [151.21, -33.87], [24.94, 60.17]]) { const m = chart(p), [x, z] = m.xz(p[0], p[1] + 0.01); assert.ok(Math.abs(x) < 1e-6 && Math.abs(z + 1113) < 8, `a hundredth of a degree north: ${z}`); m.lonlat(...m.xz(p[0] + 0.1, p[1] - 0.1)).forEach((v, i) => assert.ok(Math.abs(v - [p[0] + 0.1, p[1] - 0.1][i]) < 1e-9)); } assert.ok(Math.abs(xz(34.7785, 32.0775)[0]) < 1e-6, "the country's own map moved");
const gl = { domElement: { width: 390, height: 844 }, render() {}, capabilities: { getMaxAnisotropy: () => 1 } }, there = new There({ gl, root: "/", level: 0, T: (v) => v, N: String, calm: true }, -74.006, 40.71); there.size(390, 844); assert.equal(there.home.kept, null); there.at = { x: 60000, z: 0 }; there.keep(); assert.ok(there.edge && there.at.x < 45000); there.at = { x: 500, z: 500 }; there.keep(); assert.ok(!there.edge); there.lean = 0.5; there.dist = 9000; there.zoom(0.5); assert.ok(there.lean < 0.35 && there.dist === 4500);

for (const file of process.argv.slice(2)) { let raw = readFileSync(file); if (raw[0] === 31) raw = gunzipSync(raw); const from = performance.now(), r = town(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength), wide), ms = performance.now() - from, s = blocks(r.built, wide, () => 0); console.log(file.split("/").pop(), "houses", r.built.n, "known", [...r.built.head].filter((h) => h > 0).length, "highest", Math.max(...r.built.head) / 10, "roads", r.roads.n, "land", r.land.n, "triangles", s.g.index.count / 3, "names", r.names.slice(0, 4).map((n) => n.he).join(", "), Math.round(ms) + " ms"); }
console.log("there: ok");
