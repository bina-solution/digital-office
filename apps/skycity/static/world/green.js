/* green.js — what grows in Sky City: oaks with a crown of leaves, and a lawn that has blades. Each kind is one instanced
   draw; the wind is in the shader, so a still picture (reduced motion) is simply a clock that does not move. */
import * as THREE from "three";
import { col, chance, canvas, css } from "./kit.js";

function leaves(seed) {                                     // a spray of leaves on nothing, to be cut out
  const S = 256, r = chance(seed), [c, x] = canvas(S, S); x.lineCap = "round"; x.strokeStyle = css("bark"); x.lineWidth = 2;
  const twig = [...Array(9)].map((_, i) => [i / 9 * 6.28 + r() * 0.5, 62 + r() * 48]); for (const [a, l] of twig) { x.beginPath(); x.moveTo(S / 2, S / 2); x.lineTo(S / 2 + Math.cos(a) * l, S / 2 + Math.sin(a) * l); x.stroke(); }
  for (let i = 0; i < 190; i++) { const [a, l] = twig[i % 9], d = l * (0.2 + r() * 0.95), t = a + (r() - 0.5) * 0.9, k = 0.62 + r() * 0.75; x.save(); x.translate(S / 2 + Math.cos(t) * d, S / 2 + Math.sin(t) * d); x.rotate(t + (r() - 0.5) * 2); x.fillStyle = css(r() < 0.6 ? "leaf" : "leafDark", k); x.beginPath(); x.ellipse(0, 0, 11 + r() * 6, 4 + r() * 2.6, 0, 0, 7); x.fill(); x.restore(); }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4; return t;
}
const sway = (m, time, how) => { m.onBeforeCompile = (s) => { s.uniforms.now = time; s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nuniform float now;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvec2 wat = instanceMatrix[3].xz; " + how); }; return m; };

export function oaks(list, mats, time, full) {
  const root = new THREE.Group(), kinds = 3, q = new THREE.Quaternion(), Y = new THREE.Vector3(0, 1, 0), M = new THREE.Matrix4();
  for (let k = 0; k < kinds; k++) {
    const r = chance(60 + k), wood = [], add = (a, b, r1, r2) => { const A = new THREE.Vector3(...a), B = new THREE.Vector3(...b), L = A.distanceTo(B), g = new THREE.CylinderGeometry(r2, r1, L, 7, 1, true).toNonIndexed(); g.applyMatrix4(M.compose(A.clone().lerp(B, 0.5), q.setFromUnitVectors(Y, B.clone().sub(A).normalize()), new THREE.Vector3(1, 1, 1))); wood.push(g); };
    const fork = [0.1 * k, 2.1, -0.08], lobes = [[0, 4.9, 0, 1.75]]; add([0, -0.1, 0], [0.04, 1, 0], 0.27, 0.19); add([0.04, 1, 0], fork, 0.19, 0.16);
    for (let i = 0; i < 6; i++) { const a = i / 6 * 6.28 + r() * 0.6 + k, d = 1.35 + r() * 0.75, y = 3.5 + r() * 1.35, at = [Math.cos(a) * d, y, Math.sin(a) * d]; lobes.push([...at, 1.05 + r() * 0.5]); const mid = [at[0] * 0.5 + (r() - 0.5) * 0.3, 2.1 + (y - 2.1) * 0.42, at[2] * 0.5 + (r() - 0.5) * 0.3]; add(fork, mid, 0.1, 0.07); add(mid, at, 0.07, 0.025); } add(fork, [0, 4.7, 0], 0.12, 0.04);
    const p = [], n = [], u = [], c = [], many = full ? 360 : 230, U = new THREE.Vector3(), W = new THREE.Vector3(), O = new THREE.Vector3(), V = new THREE.Vector3(), K = col([255, 255, 255]);
    for (let i = 0; i < many; i++) {
      const [lx, ly, lz, lr] = lobes[i % lobes.length], a = r() * 6.28, h = r() * 1.75 - 0.75, f = Math.sqrt(Math.max(0, 1 - h * h)), out = lr * (0.72 + r() * 0.36); O.set(lx + Math.cos(a) * f * out, ly + h * out * 0.82, lz + Math.sin(a) * f * out);
      U.set(r() - 0.5, (r() - 0.5) * 0.9, r() - 0.5).normalize(); W.set(r() - 0.5, r() - 0.5, r() - 0.5).cross(U).normalize(); const s = 0.62 + r() * 0.34, light = 0.52 + 0.5 * Math.min(1, Math.max(0, (O.y - 2.6) / 3.4)) + (r() - 0.5) * 0.16, N = [O.x * 0.8, (O.y - 3.7) * 0.9 + 0.7, O.z * 0.8], L = Math.hypot(...N) || 1;
      for (const [e, g] of [[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]]) { V.copy(O).addScaledVector(U, e * s).addScaledVector(W, g * s); p.push(V.x, V.y, V.z); n.push(N[0] / L, N[1] / L, N[2] / L); u.push((e + 1) / 2, (g + 1) / 2); c.push(K.r * light, K.g * light, K.b * light * 0.94); }
    }
    const crown = new THREE.BufferGeometry(); for (const [name, a, w] of [["position", p, 3], ["normal", n, 3], ["uv", u, 2], ["color", c, 3]]) crown.setAttribute(name, new THREE.Float32BufferAttribute(a, w));
    const trunk = new THREE.BufferGeometry(); for (const [name, w] of [["position", 3], ["normal", 3]]) trunk.setAttribute(name, new THREE.Float32BufferAttribute(wood.flatMap((g) => [...g.attributes[name].array]), w));
    const mine = list.filter((_, i) => i % kinds === k); if (!mine.length) continue;
    const leaf = sway(new THREE.MeshStandardMaterial({ map: leaves(80 + k), alphaTest: 0.42, side: THREE.DoubleSide, vertexColors: true, roughness: 0.85 }), time, "float up = max(0.0, position.y - 2.0) * 0.02; transformed.x += sin(now * 1.1 + wat.x + position.z * 0.8) * up; transformed.z += cos(now * 0.9 + wat.y + position.x * 0.9) * up;");
    leaf.customProgramCacheKey = () => "leaf";
    // a leaf lets light through: its back is never black
    const wind = leaf.onBeforeCompile; leaf.onBeforeCompile = (s) => { wind(s); s.fragmentShader = s.fragmentShader.replace("#include <normal_fragment_begin>", "vec3 normal = normalize(vNormal); vec3 nonPerturbedNormal = normal;").replace("#include <emissivemap_fragment>", "#include <emissivemap_fragment>\ntotalEmissiveRadiance += diffuseColor.rgb * 0.1;"); };
    for (const [g, m] of [[crown, leaf], [trunk, mats.bark]]) { const o = new THREE.InstancedMesh(g, m, mine.length); mine.forEach(([x, z, s], i) => o.setMatrixAt(i, M.compose(new THREE.Vector3(x, 0, z), q.setFromAxisAngle(Y, x * 1.7 + z), new THREE.Vector3(s, s * (0.94 + 0.12 * ((i * 0.37) % 1)), s)))); o.castShadow = true; o.receiveShadow = m !== leaf; o.computeBoundingSphere(); root.add(o); }
  }
  return root;
}

export function lawn(many, free, time) {                    // tufts of blades, more of them near the ways people walk
  const r = chance(91), p = [], n = [], c = [], G = col("grass"), D = col("leafDark");
  for (let i = 0; i < 13; i++) { const a = r() * 6.28, d = Math.sqrt(r()) * 0.34, x = Math.cos(a) * d, z = Math.sin(a) * d, t = r() * 6.28, h = 0.07 + r() * 0.13, w = 0.009, lean = 0.05 + r() * 0.07; p.push(x - Math.cos(t) * w, -0.06, z - Math.sin(t) * w, x + Math.cos(t) * w, -0.06, z + Math.sin(t) * w, x + Math.sin(t) * lean, h, z - Math.cos(t) * lean); n.push(0, 1, 0, 0, 1, 0, 0, 1, 0); const k = 0.9 + r() * 0.45; c.push(D.r, D.g, D.b, D.r, D.g, D.b, G.r * k, G.g * k, G.b * k); }
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(n, 3)); g.setAttribute("color", new THREE.Float32BufferAttribute(c, 3));
  const at = []; for (let i = 0; at.length < many && i < many * 12; i++) { const x = -62 + r() * 124, z = 27.6 + r() * 50; if (free(x, z)) at.push([x, z, 0.8 + r() * 0.7, r() * 6.28]); }
  const blade = sway(new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide, roughness: 0.9 }), time, "transformed.x += sin(now * 1.6 + wat.x * 0.7 + wat.y * 0.4) * max(0.0, position.y) * 0.22;"); blade.customProgramCacheKey = () => "blade";
  const o = new THREE.InstancedMesh(g, blade, at.length), M = new THREE.Matrix4(), q = new THREE.Quaternion(), Y = new THREE.Vector3(0, 1, 0);
  at.forEach(([x, z, s, t], i) => o.setMatrixAt(i, M.compose(new THREE.Vector3(x, 0, z), q.setFromAxisAngle(Y, t), new THREE.Vector3(s, s, s)))); o.receiveShadow = true; o.computeBoundingSphere(); return o;
}
