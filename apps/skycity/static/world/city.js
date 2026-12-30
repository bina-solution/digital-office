/* city.js — Sky City around the building: the island in the clouds, Cloud Boulevard and its free plots, the sky, and
   under it all the real Tel Aviv (the city's own survey and OpenStreetMap: tools/bake_city.py), always at the same place below. */
import * as THREE from "three";
import { Heap, sign, col, chance, canvas } from "./kit.js";
import { oaks, lawn } from "./green.js";
import { BOWL, LOOKOUT } from "./hall.js";

export const BELOW = -620, ROAD = 50, SOIL = 5.2;                                           // how far down the city is with no floors under it (tower.js) · the earth and the slab together
export const SUN = new THREE.Vector3(-0.52, 0.42, 0.74).normalize();                       // late afternoon, from the sea

export function sky() {                                                                    // one dome: the light's colour by height and by the sun
  const m = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false, uniforms: { sun: { value: SUN }, top: { value: col([54, 112, 178]) }, mid: { value: col([158, 196, 222]) }, low: { value: col([250, 222, 186]) }, deep: { value: col([176, 196, 206]) } },
    vertexShader: "varying vec3 d; void main(){ d = normalize(position); vec4 p = projectionMatrix * mat4(mat3(modelViewMatrix)) * vec4(position, 1.0); gl_Position = p.xyww; }",
    fragmentShader: `uniform vec3 sun, top, mid, low, deep; varying vec3 d;
      void main(){ vec3 n = normalize(d); float s = max(dot(n, sun), 0.0), h = n.y;
        vec3 c = mix(low, mid, smoothstep(-0.02, 0.2, h)); c = mix(c, top, smoothstep(0.12, 0.75, h)); c = mix(c, deep, smoothstep(0.0, -0.25, h));
        c += vec3(1.0, 0.72, 0.42) * (pow(s, 6.0) * 0.22 + pow(s, 60.0) * 0.5) + vec3(1.0, 0.93, 0.8) * smoothstep(0.9994, 0.9998, s) * 14.0;
        gl_FragColor = vec4(c, 1.0);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`
  });
  const s = new THREE.Mesh(new THREE.SphereGeometry(1, 32, 24), m); s.scale.setScalar(5000); s.renderOrder = -10; s.frustumCulled = false; return s;
}

const RIM = (() => { const r = chance(5), k = [...Array(7)].map(() => [r() * 6.28, 0.018 + r() * 0.03]); return [...Array(96)].map((_, i) => { const a = i / 96 * Math.PI * 2, w = 1 + k.reduce((s, [p, m], j) => s + Math.sin(a * (j + 2) + p) * m, 0); return [2 + Math.cos(a) * 142 * w, 12 + Math.sin(a) * 74 * w]; }); })();
const PLOTS = [[52, 2, ROAD + 21], [22, 4, ROAD + 21], [-62, 6, ROAD + 20], [82, 8, ROAD + 16], [78, 3, ROAD - 21], [-82, 5, ROAD - 19]], built = (x, z) => PLOTS.some(([px, , pz]) => (z > ROAD) === (pz > ROAD) && Math.abs(x - px) < (Math.abs(z - pz) < 8.6 ? 11.5 : 6.4));      // where a house, or the path to its door, stands
export const onIsland = (x, z) => ((x - 2) / 137) ** 2 + ((z - 12) / 70) ** 2 < 1;

// the ground of the island, and none over the round hall: there one goes down its own steps
const sunk = (x, z) => { let c = false; for (let i = 0, j = BOWL.length - 1; i < BOWL.length; j = i++) { const [a, b] = BOWL[i], [p, q] = BOWL[j]; if ((b > z) !== (q > z) && x < (p - a) * (z - b) / (q - b) + a) c = !c; } return c; };
export const lawnAt = (x, z) => (onIsland(x, z) && !sunk(x, z) ? 0 : null);

export function city(mats, ground, words, { time, level }) {
  const h = new Heap(mats), root = new THREE.Group(), r = chance(9);
  ground.floor(lawnAt);

  // ── the island: a lawn, a few metres of earth under it, and the slab that carries them (msg 9269); under the slab hang the apps' floors (tower.js)
  h.flat("grass", RIM, -0.06, true, [BOWL]); const edge = [...RIM, RIM[0]].reverse(), wide = RIM.map(([x, z]) => [2 + (x - 2) * 1.006, 12 + (z - 12) * 1.012]), rim = [...wide, wide[0]].reverse();
  h.sheet("rock", edge, 1.1 - SOIL, -0.05); h.sheet("concrete", rim, -SOIL, 1.2 - SOIL); h.flat("concrete", wide, 1.2 - SOIL, true, [RIM.slice().reverse()]); h.flat("concrete", wide, -SOIL, false);

  // ── Cloud Boulevard ────────────────────────────────────────────────────────
  const L0 = -104, L1 = 112;
  h.box("road", (L0 + L1) / 2, -0.12, ROAD, L1 - L0, 0.14, 9); for (const s of [-1, 1]) { h.box("paving", (L0 + L1) / 2, -0.1, ROAD + s * 7.2, L1 - L0, 0.2, 5); h.box("concrete", (L0 + L1) / 2, -0.1, ROAD + s * 4.62, L1 - L0, 0.24, 0.22); }
  for (let x = L0 + 4; x < L1; x += 6) h.box("paper", x, 0.021, ROAD, 2.4, 0.004, 0.13); for (let i = 0; i < 9; i++) h.box("paper", -14.8 + (i - 4) * 0.02, 0.022, ROAD - 3.9 + i * 0.98, 3.4, 0.004, 0.5);
  const ways = [[-14.8, 34.2, 9, 22.6], [-28, 64, 5, 17]], apron = [[-31, 22.4], [18.7, 24.3], [18.7, 27.6], [-31, 27.6]]; for (const [x, z, w, d] of ways) h.box("paving", x, -0.08, z, w, 0.13, d); h.flat("paving", apron, 0.02);
  const grove = [], tree = (x, z, s) => { if (built(x, z)) return; grove.push([x, z, s]); ground.block(x, z, 0.3, 0.3, -1, 3); };
  for (let x = L0 + 6; x < L1 - 2; x += 11.5) for (const s of [-1, 1]) if (!(s < 0 && Math.abs(x + 14.8) < 9)) tree(x, ROAD + s * 8.6, 0.95 + r() * 0.4);
  for (let i = 0; i < 26; i++) { const a = i * 2.4, x = 50 + Math.cos(a) * (13 + r() * 8), z = 15 + Math.sin(a) * (14 + r() * 8); if (x > 58 && onIsland(x, z) && z < 38) tree(x, z, 0.8 + r() * 0.6); } for (const [x, z] of [[-42, 24], [-50, 31], [-37, 31], [24, 36], [33, 38]]) tree(x, z, 1.1);
  for (let x = L0 + 11.7; x < L1; x += 23) for (const s of [-1, 1]) { const z = ROAD + s * 5.5; h.tube("steel", [x, 0, z], [x, 4.6, z], 0.055, 8); h.beam("steel", [x, 4.6, z], [x, 4.72, z - s * 1.3], 0.07, 0.07); h.box("glow", x, 4.6, z - s * 1.1, 0.16, 0.04, 0.5); ground.block(x, z, 0.2, 0.2, -1, 4); }
  for (const x of [-34, 6, 30]) { h.box("timber", x, 0.42, ROAD - 8.2, 2, 0.06, 0.5); for (const e of [-0.8, 0.8]) h.box("steel", x + e, 0, ROAD - 8.2, 0.08, 0.42, 0.44); }
  for (let i = 0; i < 150; i++) { const x = 38 + r() * 26, z = -4 + r() * 42, d = Math.hypot((x - 50) / 8.6, (z - 17) / 12); if (d > 1 && d < 1.5) { const k = (1 + (d - 1) * 0.14) / d, u = 50 + (x - 50) * k, v = 17 + (z - 17) * k; for (let j = 0; j < 3; j++) h.beam("leaf", [u, 0, v], [u + r() * 0.5 - 0.25, 0.5 + r() * 0.5, v + r() * 0.5 - 0.25], 0.05, 0.02); } }      // reeds, at the water's edge: round them people sit (terrace.js)

  // ── the plots: an outline of light and a number while one is free; a neighbour's house once he is there (street.js) ──
  const plots = new Map(), line = new THREE.LineBasicMaterial({ color: col("lime"), transparent: true, opacity: 0.85 }), veil = new THREE.MeshBasicMaterial({ color: col("lime"), transparent: true, opacity: 0.05, depthWrite: false });
  PLOTS.forEach(([x, n, z], i) => {
    if (!onIsland(x, z)) return; const w = 20, d = 17, y = 7 + (i % 3) * 3.5, g = new THREE.BoxGeometry(w, y, d), e = new THREE.LineSegments(new THREE.EdgesGeometry(g), line), v = new THREE.Mesh(g, veil), free = new THREE.Group(); e.position.set(x, y / 2, z); v.position.copy(e.position);
    const face = z > ROAD ? Math.PI : 0, s = sign([String(n), words.free], { w: 2.4, h: 1.5, back: "olive" }), post = new THREE.Mesh(new THREE.BoxGeometry(0.09, 1, 0.06), mats.steel); s.position.set(x, 1.7, z + (z > ROAD ? -1 : 1) * (d / 2 + 0.6)); s.rotation.y = face; post.position.set(x, 0.5, s.position.z + (z > ROAD ? 0.06 : -0.06)); free.add(e, v, s, post); root.add(free); plots.set(n, { x, z, face, free });
  });
  const st = sign([words.boulevard], { w: 2.6, h: 0.42, back: "olive" }); for (const [x, z, t] of [[-21.4, ROAD - 5.4, 0]]) { st.position.set(x, 2.9, z); st.rotation.y = t; h.tube("steel", [x, 0, z - 0.05], [x, 3.15, z - 0.05], 0.045, 8); root.add(st); }
  // the lookout: a deck out over the edge, a glass rail round it and glass in its floor
  const { x: LX, from: LZ, to: LE, w: LW } = LOOKOUT, a = LX - LW / 2, b = LX + LW / 2, PANE = [LX - 2.6, LX + 2.6, LE - 6.6, LE - 0.9];
  for (const [x, z, w, d] of [[LX, (LZ + PANE[2]) / 2, LW, PANE[2] - LZ], [(a + PANE[0]) / 2, (PANE[2] + LE) / 2, PANE[0] - a, LE - PANE[2]], [(b + PANE[1]) / 2, (PANE[2] + LE) / 2, b - PANE[1], LE - PANE[2]], [LX, (PANE[3] + LE) / 2, PANE[1] - PANE[0], LE - PANE[3]]]) h.box("paving", x, -0.14, z, w, 0.16, d);
  h.box("glass", LX, -0.02, (PANE[2] + PANE[3]) / 2, PANE[1] - PANE[0], 0.03, PANE[3] - PANE[2]); for (const x of [PANE[0], LX, PANE[1]]) h.box("steel", x, -0.2, (PANE[2] + PANE[3]) / 2, 0.07, 0.2, PANE[3] - PANE[2]); for (const z of [PANE[2], (PANE[2] + PANE[3]) / 2, PANE[3]]) h.box("steel", LX, -0.2, z, PANE[1] - PANE[0], 0.2, 0.07);
  for (const x of [a + 0.2, b - 0.2]) h.beam("steel", [x, -0.4, LZ], [x, -0.4, LE], 0.3, 0.5); for (const x of [a + 0.2, b - 0.2]) h.beam("steel", [x, -0.5, LE - 5], [x, -4.7, LE - 12], 0.3, 0.3);
  const side = [[a, 80], [a, LE], [b, LE], [b, 80]]; for (let i = 0; i < 3; i++) { const [p, q] = [side[i], side[i + 1]], L = Math.hypot(q[0] - p[0], q[1] - p[1]), n = Math.round(L / 1.8); for (let j = 0; j <= n; j++) h.box("steel", p[0] + (q[0] - p[0]) * j / n, 0, p[1] + (q[1] - p[1]) * j / n, 0.05, 1.12, 0.05); h.sheet("glass", [p, q], 0.05, 1.06); h.beam("birch", [p[0], 1.14, p[1]], [q[0], 1.14, q[1]], 0.09, 0.05); ground.wall(p, q, -1, 2); }
  ground.floor((x, z) => (x > a && x < b && z > LZ && z < LE ? 0.02 : null));

  const near = h.done(); near.traverse((o) => { if (o.name === "rock" || o.name === "road") o.castShadow = false; }); root.add(near, oaks(grove, mats, time, level > 1));
  // the lawn: wherever nothing was laid on it
  const laid = [[-200, 200, 40.2, 59.8], [-19.5, -10.1, 20, 46], [-31.2, 19, 20, 27.8], [-30.7, -25.3, 55, 73], [LX - LW / 2 - 0.2, LX + LW / 2 + 0.2, LZ, 99], [18, 63, -46.5, 36.4], ...[...plots.values()].map(({ x, z }) => [x - 9.7, x + 9.7, z - (z > ROAD ? 12.4 : 6.9), z + (z > ROAD ? 6.9 : 12.4)])], paved = (x, z) => laid.some(([x0, x1, z0, z1]) => x > x0 && x < x1 && z > z0 && z < z1), bare = (x, z) => onIsland(x, z) && !paved(x, z);
  if (level) root.add(lawn(level > 1 ? 16000 : 8000, bare, time));
  return { root, plots, laid: paved, plan: { road: [L0, L1, 4.5, 9.7], ways, apron, grove } };      // the plan: what the map draws of it (chart.js)
}

export async function telAviv(bring, most) {                                                 // every building of the city, the largest first, one draw
  const [bin, pic] = await Promise.all([bring("baked/city.bin"), bring("baked/ground.webp").then(async (b) => { const u = URL.createObjectURL(new Blob([b], { type: "image/webp" })); try { return await new THREE.TextureLoader().loadAsync(u); } finally { URL.revokeObjectURL(u); } })]);
  const d = new Int16Array(bin), n = Math.min(most, d.length / 6), root = new THREE.Group(), g = new THREE.BoxGeometry(1, 1, 1); g.translate(0, 0.5, 0); { const ix = [...g.index.array]; ix.splice(18, 6); g.setIndex(ix); }   // nobody sees a floor from below
  pic.colorSpace = THREE.SRGBColorSpace; pic.anisotropy = 8;
  const m = new THREE.MeshLambertMaterial({ color: 0xffffff }), mesh = new THREE.InstancedMesh(g, m, n), M = new THREE.Matrix4(), q = new THREE.Quaternion(), up = new THREE.Vector3(0, 1, 0), c = new THREE.Color(), r = chance(3);
  m.onBeforeCompile = (s) => {                                                              // floors and windows, drawn by height: no picture
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nvarying vec3 vAt; varying float vTop;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvAt = vec3(position.x * length(instanceMatrix[0].xyz), position.y * length(instanceMatrix[1].xyz), position.z * length(instanceMatrix[2].xyz)); vTop = normal.y;");
    s.fragmentShader = s.fragmentShader.replace("#include <common>", "#include <common>\nvarying vec3 vAt; varying float vTop;").replace("#include <color_fragment>", "#include <color_fragment>\nif (vTop < 0.5) { float f = smoothstep(0.35, 0.5, fract(vAt.y / 3.2)) * smoothstep(0.3, 0.5, abs(fract((vAt.x + vAt.z) / 3.6) - 0.5) + 0.18); diffuseColor.rgb *= 1.0 - 0.34 * mix(f, 0.5, smoothstep(0.2, 0.7, fwidth(vAt.y / 3.2) + fwidth((vAt.x + vAt.z) / 3.6))); }");
  };
  for (let i = 0; i < n; i++) {
    const [x, z, w, e, t, a] = d.subarray(i * 6, i * 6 + 6); M.compose(new THREE.Vector3(x / 5, 0, z / 5), q.setFromAxisAngle(up, -a / 10000), new THREE.Vector3(w / 5, t / 5, e / 5)); mesh.setMatrixAt(i, M);
    const k = 0.78 + r() * 0.24, warm = r(); mesh.setColorAt(i, t > 300 ? c.setRGB(0.55 * k, 0.63 * k, 0.7 * k) : c.setRGB(0.93 * k, (0.89 - warm * 0.05) * k, (0.82 - warm * 0.12) * k));
  }
  // sea, land and the map lie one on another from half a kilometre up: they are painted in that order, never compared by depth
  const under = (g, m, order) => { m.depthWrite = false; m.depthTest = false; const o = new THREE.Mesh(g, m); o.rotation.x = -Math.PI / 2; o.renderOrder = order; o.frustumCulled = false; return o; }, coast = [[-60, -3600], [3800, -16000], [24000, -16000], [24000, 16000], [-7000, 16000], [-3350, 3600]];
  mesh.frustumCulled = false; const sea = under(new THREE.PlaneGeometry(44000, 34000), new THREE.MeshLambertMaterial({ color: col([38, 92, 118]) }), -9), land = under(new THREE.ShapeGeometry(new THREE.Shape(coast.map(([x, z]) => new THREE.Vector2(x, -z)))), new THREE.MeshLambertMaterial({ color: col([188, 178, 160]) }), -8), floor = under(new THREE.PlaneGeometry(7200, 7200), new THREE.MeshLambertMaterial({ map: pic }), -7);
  root.add(sea, land, floor, mesh); root.position.y = BELOW; return root;
}

export function clouds(many) {                                                              // soft pictures that always face you: a sea of them round the island
  const [c, x] = canvas(256, 256), r = chance(12);
  for (let i = 0; i < 46; i++) { const a = r() * 6.28, l = r() ** 0.8 * 74, px = 128 + Math.cos(a) * l, py = 138 + Math.sin(a) * l * 0.55, R = 26 + r() * 40, g = x.createRadialGradient(px, py, 0, px, py, R); g.addColorStop(0, "white"); g.addColorStop(1, "transparent"); x.globalAlpha = 0.13; x.fillStyle = g; x.fillRect(0, 0, 256, 256); }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  const at = []; const put = (px, py, pz, s) => { const t = r() * 6.28; if (!(pz > 60 && pz < 1000 && Math.abs(px + 130) < 460 && py < 0)) at.push([px, py, pz, s, t]); };      // none between the lookout and the city
  for (let i = 0; i < many; i++) { const a = r() * 6.28, k = 1.12 + r() * 0.5; put(2 + Math.cos(a) * 146 * k, -14 - r() * 34, 12 + Math.sin(a) * 80 * k, 50 + r() * 60); }
  for (let i = 0; i < many * 1.6; i++) { const a = r() * 6.28, k = 320 + r() * 1700; put(Math.cos(a) * k, -110 - r() * 90, Math.sin(a) * k, 180 + r() * 260); }
  for (let i = 0; i < many * 0.3; i++) { const a = r() * 6.28, k = 700 + r() * 1400; put(Math.cos(a) * k, 160 + r() * 260, Math.sin(a) * k, 240 + r() * 240); }
  const g = new THREE.InstancedBufferGeometry(), q = new THREE.PlaneGeometry(1, 1); g.index = q.index; g.attributes.position = q.attributes.position; g.attributes.uv = q.attributes.uv; g.setAttribute("spot", new THREE.InstancedBufferAttribute(new Float32Array(at.flat()), 5)); g.instanceCount = at.length;
  // five floats do not fit one attribute: the place and the size in one, the turn in another
  g.deleteAttribute("spot"); g.setAttribute("spot", new THREE.InstancedBufferAttribute(new Float32Array(at.flatMap((v) => v.slice(0, 4))), 4)); g.setAttribute("turn", new THREE.InstancedBufferAttribute(new Float32Array(at.map((v) => v[4])), 1));
  const m = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, uniforms: { map: { value: t }, time: { value: 0 }, lit: { value: col("cloud", 1.05) }, dim: { value: col([172, 182, 200]) } },
    vertexShader: "attribute vec4 spot; attribute float turn; uniform float time; varying vec2 u; varying float hi, fade; void main(){ u = uv; vec3 w = spot.xyz + vec3(sin(time * 0.02 + turn) * 9.0, sin(time * 0.05 + turn) * 1.5, cos(time * 0.016 + turn) * 9.0); vec4 v = viewMatrix * vec4(w, 1.0); float s = sin(turn) * 0.35, c = cos(turn) > 0.0 ? 1.0 : -1.0; vec2 p = position.xy * vec2(c * 1.5, 0.86); p += vec2(-p.y, p.x) * s * 0.3; v.xy += p * spot.w; hi = uv.y; fade = smoothstep(6.0, 60.0, -v.z) * (1.0 - smoothstep(1700.0, 2500.0, -v.z)); gl_Position = projectionMatrix * v; }",
    fragmentShader: "uniform sampler2D map; uniform vec3 lit, dim; varying vec2 u; varying float hi, fade; void main(){ float a = texture2D(map, u).a; if (a < 0.01) discard; gl_FragColor = vec4(mix(dim, lit, smoothstep(0.25, 0.7, hi + a * 0.25)), min(1.0, a * 1.15) * fade);\n#include <tonemapping_fragment>\n#include <colorspace_fragment>\n}"
  });
  const o = new THREE.Mesh(g, m); o.frustumCulled = false; o.renderOrder = 3; return o;
}
