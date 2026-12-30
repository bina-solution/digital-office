/* azaria.js — Azaria in the body. He is the same man as in the chat (lineman.js: a dot and five lines, and his ten loops),
   stood up in three dimensions: he walks, sits, types, reads, thinks and talks, by what his session is doing.

   A pose here is a set of points in his own space — metres, his feet at 0, his face to +z. The bars between the points
   are one instanced draw for all of them, whoever they are. */
import * as THREE from "three";
import { col } from "./kit.js";
import { doorAt } from "./hall.js";

const S = 1.74 / 6, LEG = 0.4, SHIN = 0.42, ARM = 0.31, SP = 0.7, SH = 0.6, R = 0.062, HEAD = 0.15, HIP = LEG + SHIN + 0.05, RAD = Math.PI / 180;
const BARS = [["hip", "neck"], ["sh", "le"], ["le", "lh"], ["sh", "re"], ["re", "rh"], ["hip", "lk"], ["lk", "lf"], ["hip", "rk"], ["rk", "rf"]], BALLS = ["neck", "le", "lh", "re", "rh", "hip", "lk", "lf", "rk", "rf", "sh"];

const v = (x, y, z) => [x, y, z], mix = (a, b, t) => a.map((n, i) => n + (b[i] - n) * t);
export function bend(a, b, l1, l2, pole) {                         // the joint between a and b, toward the pole; b comes nearer when it is too far
  let d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], L = Math.hypot(...d) || 1e-6; const most = (l1 + l2) * 0.999; if (L > most) { b = a.map((n, i) => n + d[i] / L * most); d = d.map((n) => n / L * most); L = most; }
  const u = d.map((n) => n / L), t = (l1 * l1 - l2 * l2 + L * L) / (2 * L), h = Math.sqrt(Math.max(0, l1 * l1 - t * t)), k = pole[0] * u[0] + pole[1] * u[1] + pole[2] * u[2], p = pole.map((n, i) => n - u[i] * k), P = Math.hypot(...p) || 1;
  return [a.map((n, i) => n + u[i] * t + p[i] / P * h), b];
}
export function build({ hip, lean = 0, side = 0, nod = 0, tilt = 0, lh, rh, lf, rf, knee = [0, 0.1, 1], elbowL = [-0.7, -0.7, -0.2], elbowR = [0.7, -0.7, -0.2] }) {
  const up = [Math.sin(side), Math.cos(side) * Math.cos(lean), Math.sin(lean)], on = (n) => hip.map((x, i) => x + up[i] * n), neck = on(SP), sh = on(SH), o = { hip, neck, sh };
  o.head = [neck[0] + Math.sin(side + tilt) * HEAD, neck[1] + Math.cos(lean + nod) * HEAD * 1.02, neck[2] + Math.sin(lean + nod) * HEAD];
  [o.le, o.lh] = bend(sh, lh, ARM, ARM, elbowL); [o.re, o.rh] = bend(sh, rh, ARM, ARM, elbowR); [o.lk, o.lf] = bend(hip, lf, LEG, SHIN, [knee[0] - 0.18, knee[1], knee[2]]); [o.rk, o.rf] = bend(hip, rf, LEG, SHIN, [knee[0] + 0.18, knee[1], knee[2]]); return o;
}

// ── what he can be doing ─────────────────────────────────────────────────────
// a pose of the chat's figure, drawn from the front, on this body
function front(p) {
  const hip = v(-p.x * S, HIP + p.up * S * (p.up < 0 ? 0.82 : 1), 0), a = (p.sp) * RAD, up = [-Math.sin(a), Math.cos(a)], sh = [hip[0] + up[0] * SH, hip[1] + up[1] * SH, 0], neck = [hip[0] + up[0] * SP, hip[1] + up[1] * SP, 0], hh = (p.sp + p.hd) * RAD, limb = (f, d, l) => [f[0] - Math.sin(d * RAD) * l, f[1] - Math.cos(d * RAD) * l, f[2] + 0.02];
  const o2 = { hip, neck, sh, head: [neck[0] - Math.sin(hh) * HEAD, neck[1] + Math.cos(hh) * HEAD, 0.02] }; o2.le = limb(sh, p.la, ARM); o2.lh = limb(o2.le, p.lf, ARM); o2.re = limb(sh, p.ra, ARM); o2.rh = limb(o2.re, p.rf, ARM);
  [o2.lk, o2.lf] = bend(hip, v(-p.lx * S, 0.06 + p.ly * S, 0), LEG, SHIN, [-p.lk, 0, 0.6]); [o2.rk, o2.rf] = bend(hip, v(-p.rx * S, 0.06 + p.ry * S, 0), LEG, SHIN, [-p.rk, 0, 0.6]); return o2;
}
export const POSES = {
  walk(t, o) {                                              // t: metres walked; a foot that stands does not slide
    const step = 0.66, u = t / step, leg = (k) => { const f = ((u + k) % 2 + 2) % 2; return f < 1 ? v(0, 0.06, step * (0.5 - f)) : v(0, 0.06 + Math.sin((f - 1) * Math.PI) * 0.13, step * ((f - 1) - 0.5)); }, a = leg(0), b = leg(1), sw = Math.cos(u * Math.PI), y = HIP - 0.035 + Math.abs(Math.sin(u * Math.PI)) * 0.03;
    a[0] = -0.075; b[0] = 0.075; const s = y + SH; return build({ hip: v(0, y, 0), lean: 0.07, nod: -0.05, side: Math.sin(u * Math.PI) * 0.02, lf: a, rf: b, lh: v(-0.2, s - 0.5 + Math.max(0, -sw) * 0.06, 0.09 - sw * 0.27), rh: v(0.2, s - 0.5 + Math.max(0, sw) * 0.06, 0.09 + sw * 0.27), elbowL: [-0.3, -0.2, -1], elbowR: [0.3, -0.2, -1] });
  },
  type(t, o) {                                              // at the desk: the keys, and now and then a look at the screen
    const q = Math.sin(t * 0.37 + o.seed) > 0.55, a = q ? 0 : Math.max(0, Math.sin(t * 11 + o.seed)) * 0.035, b = q ? 0 : Math.max(0, Math.sin(t * 13.7 + o.seed * 2)) * 0.035;
    return build({ hip: v(0, 0.53, 0), lean: 0.13 + Math.sin(t * 0.8 + o.seed) * 0.015, nod: q ? -0.12 : 0.16 + Math.sin(t * 0.6) * 0.05, lh: v(-0.13 + Math.sin(t * 2.1) * 0.03, 0.83 + a, 0.55), rh: v(0.13 + Math.sin(t * 1.7) * 0.03, 0.83 + b, 0.55), lf: v(-0.13, 0.06, 0.3), rf: v(0.13, 0.06, 0.36) });
  },
  think(t, o) { return build({ hip: v(0, 0.53, 0), lean: 0.1, nod: 0.12 + Math.sin(t * 0.9 + o.seed) * 0.07, tilt: Math.sin(t * 0.45 + o.seed) * 0.16, lh: v(-0.05, 0.84, 0.34), rh: v(0.07, 1.2 + Math.sin(t * 0.9 + o.seed) * 0.02, 0.22), lf: v(-0.13, 0.06, 0.3), rf: v(0.16, 0.06, 0.38), elbowR: [0.5, -1, 0.2] }); },
  read(t, o) { const turn = Math.max(0, Math.sin(t * 0.7 + o.seed) - 0.86) * 3; return build({ hip: v(0, 0.53, 0), lean: 0.05, nod: 0.3 + Math.sin(t * 0.5) * 0.05, tilt: Math.sin(t * 0.8 + o.seed) * 0.06, lh: v(-0.17, 0.98, 0.36), rh: v(0.17 - turn * 0.3, 0.98 + turn * 0.1, 0.36), lf: v(-0.13, 0.06, 0.3), rf: v(0.13, 0.06, 0.34) }); },
  rest(t, o) { const b = Math.sin(t * 0.8 + o.seed) * 0.02; return build({ hip: v(0, 0.52, 0), lean: -0.12 + b, nod: 0.2 + b, tilt: 0.1 * Math.sin(o.seed), lh: v(-0.16, 0.63, 0.28), rh: v(0.16, 0.63, 0.28), lf: v(-0.13, 0.06, 0.32), rf: v(0.13, 0.06, 0.32) }); },
  talk(t, o) {                                              // on his feet, his hands say it with him
    const g = Math.sin(t * 2.3 + o.seed), k = Math.sin(t * 1.3 + o.seed * 2), big = 0.5 + 0.5 * Math.sin(t * 0.7); return build({ hip: v(Math.sin(t * 0.6) * 0.03, HIP - 0.01, 0), lean: 0.04 + g * 0.015, nod: 0.04 + Math.sin(t * 3.1) * 0.05, tilt: k * 0.09, side: k * 0.03, lh: v(-0.3 - big * 0.1, HIP + 0.24 + g * 0.09, 0.27), rh: v(0.3 + big * 0.12, HIP + 0.3 - g * 0.13 + big * 0.1, 0.3), lf: v(-0.12, 0.06, 0.02), rf: v(0.12, 0.06, -0.02) });
  },
  hop(u) {                                                  // over the counter, 0…1 of the way: down, up with his knees drawn in, and down again
    const up = Math.sin(Math.max(0, Math.min(1, u)) * Math.PI), y = HIP - 0.1 + up * 0.1, f = 0.06 + up * 0.46;
    return build({ hip: v(0, y, 0), lean: 0.16 - up * 0.1, lf: v(-0.13, f, 0.16 * up), rf: v(0.13, f * 0.86, 0.3 * up), lh: v(-0.3 - up * 0.2, y + 0.28 + up * 0.62, 0.1), rh: v(0.3 + up * 0.2, y + 0.28 + up * 0.5, 0.14) });
  },
  stand(t, o) { const s = Math.sin(t * 0.55 + o.seed); return build({ hip: v(s * 0.035, HIP - 0.012, 0), lean: 0.01, side: -s * 0.02, nod: 0.02, tilt: Math.sin(t * 0.31 + o.seed) * 0.1, lh: v(-0.19 + s * 0.02, HIP + 0.02, 0.05), rh: v(0.19 + s * 0.02, HIP + 0.02, 0.05), lf: v(-0.1, 0.06, 0), rf: v(0.1, 0.06, 0.02) }); },
  look(t, o) {                                               // on his way with the telephone in his hand: he reads, and now and then looks where he goes
    const w = POSES.walk(t, o), up = Math.sin(t * 0.9 + o.seed) > 0.62 ? 0.02 : 0.2; [w.re, w.rh] = bend(w.sh, v(0.1, HIP + 0.4, 0.34), ARM, ARM, [0.7, -0.7, -0.1]); w.head = [w.neck[0], w.neck[1] + Math.cos(up) * HEAD, w.neck[2] + 0.02 + Math.sin(up) * HEAD]; return w;
  },
  phone(t, o) {                                              // on the sofa with it: a thumb goes over the glass; `show`: he holds it out to whoever stands before him
    const k = o.show || 0, turns = Math.max(0, Math.sin(t * 0.7 + o.seed)) ** 6, at = mix(v(0.07, 0.97, 0.36), v(0.17, 1.06, 0.45), k); return build({ hip: v(0, 0.5, 0), lean: -0.1 + k * 0.08 + Math.sin(t * 0.8 + o.seed) * 0.012, nod: 0.36 - k * 0.34, tilt: Math.sin(t * 0.31 + o.seed) * 0.05, rh: at, lh: mix(v(-0.02 + turns * 0.03, 0.93 + turns * 0.06, 0.37), v(-0.17, 0.6, 0.3), k), lf: v(-0.14, 0.06, 0.44), rf: v(0.13, 0.06, 0.4) });
  },
  lap(t, o) {                                               // a small computer on his knees (terrace.js): his hands are on it, and now and then he looks up
    const up = Math.sin(t * 0.31 + o.seed) > 0.8, a = up ? 0 : Math.max(0, Math.sin(t * 10 + o.seed)) * 0.02, b = up ? 0 : Math.max(0, Math.sin(t * 12.3 + o.seed * 2)) * 0.02;
    return build({ hip: v(0, 0.53, 0), lean: 0.09 + Math.sin(t * 0.8 + o.seed) * 0.012, nod: up ? -0.02 : 0.34, tilt: Math.sin(t * 0.27 + o.seed) * 0.05, lh: v(-0.09, 0.7 + a, 0.29), rh: v(0.09, 0.7 + b, 0.29), lf: v(-0.12, 0.06, 0.36), rf: v(0.12, 0.06, 0.4), knee: [0, 0.6, 1] });
  },
  loop(t, o) {                                              // the ten loops of the chat, seen from the front as they were drawn
    const L = globalThis.Lineman, l = o.loop || (o.loop = L.LOOPS[Math.floor(o.seed * 97) % L.LOOPS.length]), ms = (t * 1000 + o.seed * 900) % (l.ms + 1400), p = L.at(l, Math.min(ms, l.ms)).pose; return front(p);
  },
  body(t, o) { const p = o.mien && o.mien.pose(t); return p ? front(p) : POSES.talk(t, o); }     // «עזריה בגוף»: by what is said (mien.js)
};
const KEYS = ["hip", "neck", "sh", "head", "le", "lh", "re", "rh", "lk", "lf", "rk", "rf"];

// how far along a hop he is (0…1), and how high it holds him now; one that began in the air goes on from there
function leap(a, p, left) { if (!p.long) { p.long = left || 1e-3; p.was = a.lift || 0; } const u = Math.max(0, Math.min(1, 1 - left / p.long)); a.lift = p.was * (1 - u) + Math.sin(u * Math.PI) * p.hop * Math.min(1, p.long / 2.6); return u; }

export class Crew {                                         // all who move: two draws for the bodies, one for what they stand on
  constructor(most) {                                       // a robot is told from a person by his head: a box
    this.most = most; this.all = []; this.root = new THREE.Group(); const skin = () => new THREE.MeshStandardMaterial({ color: col("body"), roughness: 0.42 });
    this.bars = new THREE.InstancedMesh(new THREE.CylinderGeometry(1, 1, 1, 10, 1, true), skin(), most * BARS.length); this.balls = new THREE.InstancedMesh(new THREE.SphereGeometry(1, 14, 10), skin(), most * (BALLS.length + 1));
    const shade = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, vertexShader: "varying vec2 u; void main(){ u = uv - 0.5; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0); }", fragmentShader: "varying vec2 u; void main(){ gl_FragColor = vec4(0.03, 0.02, 0.015, 0.5 * smoothstep(0.5, 0.05, length(u))); }" });
    this.under = new THREE.InstancedMesh(new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), shade, most); this.under.renderOrder = 1;
    this.cubes = new THREE.InstancedMesh(new THREE.BoxGeometry(1.7, 1.5, 1.6), skin(), 24); this.cubes.setColorAt(0, col("sky"));
    for (const m of [this.bars, this.balls, this.under, this.cubes]) { m.instanceMatrix.setUsage(THREE.DynamicDrawUsage); m.count = 0; m.frustumCulled = false; this.root.add(m); } this.bars.castShadow = this.balls.castShadow = false;
    this.c = { sky: col("sky"), body: col("body"), olive: col("olive", 1.1), lime: col("lime") };
    this.bars.setColorAt(0, this.c.body); this.balls.setColorAt(0, this.c.body);
  }
  add(o) { const a = { seed: Math.random() * 6.28, x: 0, y: 0, z: 0, turn: 0, pose: "stand", went: 0, t0: 0, path: null, speed: 1.25, tint: "body", ...o }; this.all.push(a); return a; }
  small() {                                                 // the same people once more, wherever it is put: the same numbers, not a second count of them
    const g = new THREE.Group(), all = [this.bars, this.balls, this.under, this.cubes].map((m) => { const o = new THREE.InstancedMesh(m.geometry, m.material, m.instanceMatrix.count); o.instanceMatrix = m.instanceMatrix; o.instanceColor = m.instanceColor; o.frustumCulled = false; o.renderOrder = m.renderOrder; g.add(o); return [o, m]; });
    return { root: g, sync: () => all.forEach(([o, m], i) => { o.count = this.here ? this.here[i] : 0; o.instanceColor = m.instanceColor; }) };
  }
  drop(a) { const i = this.all.indexOf(a); if (i >= 0) this.all.splice(i, 1); }
  send(a, path, then) { a.path = path.map((p) => (Array.isArray(p) ? { x: p[0], z: p[1], y: p[2] ?? a.y } : p)); a.then = then || null; }
  tick(now, dt, eye) {
    const A = new THREE.Vector3(), B = new THREE.Vector3(), D = new THREE.Vector3(), Y = new THREE.Vector3(0, 1, 0), q = new THREE.Quaternion(), m = new THREE.Matrix4(), s = new THREE.Vector3(); let bi = 0, si = 0, ui = 0, ci = 0, cut = null;
    for (const a of this.all.slice().sort((p, q) => !!p.apart - !!q.apart)) {              // he who stands apart (at a person's home) is drawn last: a small copy of the hall is drawn without him
      if (a.path) {                                         // on his way: point to point, turning as he goes
        const p = a.path[0], dx = p.x - a.x, dz = p.z - a.z, L = Math.hypot(dx, dz), go = Math.min(L, (p.hop ? 2.7 : a.speed) * dt); a.leap = p.hop ? leap(a, p, L - go) : undefined; if (!a.hold) { if (L > 1e-3) { const want = Math.atan2(dx, dz); let d = ((want - a.turn + Math.PI) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2) - Math.PI; a.turn += d * Math.min(1, dt * 7); const k = go / L; a.x += dx * k; a.z += dz * k; a.y += ((p.y ?? a.y) - a.y) * k; a.went += go; } if (L - go < 0.02) { a.path.shift(); if (!a.path.length) { a.path = null; const f = a.then; a.then = null; a.t0 = now; if (f) f(a); } } }
      }
      const moving = a.path && !a.hold; if (!a.path || !a.path[0].hop) a.lift = Math.max(0, (a.lift || 0) - dt * 5); if (!moving && a.face !== undefined) { const d = ((a.face - a.turn + Math.PI) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2) - Math.PI; a.turn += d * Math.min(1, dt * 6); }
      const f = moving ? a.leap !== undefined ? POSES.hop(a.leap) : (a.s ? POSES.look(a.went, a) : POSES.walk(a.went, a)) : POSES[a.pose](now + a.seed, a), k = Math.min(1, dt * (a.quick || (moving ? 16 : 9)));
      if (!a.now) a.now = f; else for (const n of KEYS) a.now[n] = mix(a.now[n], f[n], k);                   // from one thing to the next with no jump
      if (Math.hypot(a.x - eye.x, a.z - eye.z) > 160 || ui >= this.most) continue;          // not drawn; he still walks where he goes
      const c = Math.cos(a.turn), w = Math.sin(a.turn), P = {}; for (const n of KEYS) { const [x, y, z] = a.now[n]; P[n] = [a.x + x * c + z * w, a.y + (a.lift || 0) + y, a.z - x * w + z * c]; } a.top = P.head[1] + HEAD; a.head = P.head; a.hand = P.rh;
      if (a.apart && !cut) cut = [bi, si, ui, ci]; const tint = this.c[a.tint] || this.c.body;
      for (const [i, j] of BARS) { A.set(...P[i]); B.set(...P[j]); D.subVectors(B, A); const L = D.length() || 1e-4; m.compose(A.lerp(B, 0.5), q.setFromUnitVectors(Y, D.divideScalar(L)), s.set(R, L, R)); this.bars.setMatrixAt(bi, m); this.bars.setColorAt(bi++, tint); }
      q.identity(); for (const n of BALLS) { m.compose(A.set(...P[n]), q, s.setScalar(R * (n[1] === "h" || n[1] === "f" ? 1.08 : 1))); this.balls.setMatrixAt(si, m); this.balls.setColorAt(si++, tint); }
      if (a.robot && ci < 24) { m.compose(A.set(...P.head), new THREE.Quaternion().setFromAxisAngle(Y, a.turn), s.setScalar(HEAD * 0.9)); this.cubes.setMatrixAt(ci, m); this.cubes.setColorAt(ci++, tint); } else { m.compose(A.set(...P.head), q, s.setScalar(HEAD)); this.balls.setMatrixAt(si, m); this.balls.setColorAt(si++, tint); }
      m.compose(A.set(a.x, a.y + 0.022, a.z), q, a.air ? s.setScalar(0) : s.set(0.95, 1, 0.95)); this.under.setMatrixAt(ui++, m);
    }
    this.here = cut || [bi, si, ui, ci]; for (const [o, n] of [[this.bars, bi], [this.balls, si], [this.under, ui], [this.cubes, ci]]) { o.count = n; o.instanceMatrix.needsUpdate = true; if (o.instanceColor) o.instanceColor.needsUpdate = true; }
  }
}

// ── those who rest: hundreds and thousands of them, each a few triangles, breathing in the shader ──
export function figure(p, t, robot = false) {                // one of them, held in a pose
  const f = POSES[p](t, { seed: t }), pos = [], nor = [], push = (g, m) => { g = g.toNonIndexed(); g.applyMatrix4(m); pos.push(...g.attributes.position.array); nor.push(...g.attributes.normal.array); }, Y = new THREE.Vector3(0, 1, 0);
  for (const [i, j] of BARS) { const a = new THREE.Vector3(...f[i]), b = new THREE.Vector3(...f[j]), d = b.clone().sub(a), L = d.length(); push(new THREE.CylinderGeometry(R, R, L + R, 5, 1, true), new THREE.Matrix4().compose(a.lerp(b, 0.5), new THREE.Quaternion().setFromUnitVectors(Y, d.divideScalar(L)), new THREE.Vector3(1, 1, 1))); }
  push(robot ? new THREE.BoxGeometry(1.53 * HEAD, 1.35 * HEAD, 1.44 * HEAD) : new THREE.SphereGeometry(HEAD, 9, 7), new THREE.Matrix4().makeTranslation(...f.head)); const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3)); return g;
}
export function crowd(seats, count, time) {
  const root = new THREE.Group(), n = Math.min(count, seats.length); if (!n) return root;
  const shapes = [["rest", 0.4], ["rest", 2.1], ["think", 1.2], ["read", 3]].map(([p, t]) => figure(p, t)), mat = new THREE.MeshStandardMaterial({ color: col("body"), roughness: 0.55 });
  mat.onBeforeCompile = (s) => { s.uniforms.now = time; s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nuniform float now;").replace("#include <begin_vertex>", "#include <begin_vertex>\nfloat ph = fract(sin(dot(instanceMatrix[3].xz, vec2(12.9898, 78.233))) * 43758.5453) * 6.28; float up = smoothstep(0.55, 1.35, position.y); transformed.z += sin(now * 0.8 + ph) * 0.022 * up; transformed.x += sin(now * 0.43 + ph * 2.0) * 0.03 * up;"); };
  const bins = new Map(); for (let i = 0; i < n; i++) { const s = seats[i], key = `${(i * 7 + s.row) % 4}|${Math.floor((s.a + 1.2) / 0.62)}`; (bins.get(key) || bins.set(key, []).get(key)).push(i); }
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), Y = new THREE.Vector3(0, 1, 0), one = new THREE.Vector3(1, 1, 1), c = new THREE.Color();
  for (const [key, list] of bins) {
    const o = new THREE.InstancedMesh(shapes[+key[0]], mat, list.length); list.forEach((i, j) => { const s = seats[i]; m.compose(new THREE.Vector3(s.x, s.y, s.z), q.setFromAxisAngle(Y, s.turn), one); o.setMatrixAt(j, m); const k = 1 - 0.42 * (i / n); o.setColorAt(j, c.copy(col("body", k))); });
    o.userData.who = list; o.computeBoundingSphere(); root.add(o);
  }
  return root;
}

// ── the ways through the building: a small net of points, and the shortest way over it. A desk's row has a point every
//    few metres: the one nearest to any desk is in its own row, and nobody walks through the desks before him ──
const NET = { d1: doorAt(0, 1.7), d1i: doorAt(0, -0.8), d2: doorAt(1, 1.7), d2i: doorAt(1, -0.8), x: [-15.2, -1], w0: [-9.4, 6.7], w1: [-9.4, 11.1], w2: [-9.4, 15.7], w3: [-9.4, 19.28], r0: [16.2, 6.7], r1: [16.2, 11.1], r2: [16.2, 15.7], r3: [16.2, 19.28], a1: [-3, 11.1], a2: [-3, 15.7], a3: [-3, 19.28], b1: [3.4, 11.1], b2: [3.4, 15.7], b3: [3.4, 19.28], c1: [9.8, 11.1], c2: [9.8, 15.7], c3: [9.8, 19.28], bar: [-3.6, 5.6], bar2: [2.6, 5.6], g: [-16.8, 12], e: [-14.8, 20], o: [-14.8, 27], p1: [20.6, 0], p2: [21.4, -9.4], p3: [28, -8.5], p4: [57, -8.5], p5: [28, -12.7], p6: [57, -12.7], t: [22.4, 10], t2: [25, 10.4], st: [-14.8, 42], k1: [18.3, 26.3], k2: [24, 22.8], k3: [26.6, 15], k4: [26.4, 7.2], k5: [36.6, 25.6] };
const EDGES = "d1i-d1 d2i-d2 d1-x x-w0 d2-g x-g g-w1 g-w2 g-e e-w3 e-o w0-w1 w1-w2 w2-w3 r0-r1 r1-r2 r2-r3 w0-bar bar-bar2 bar2-r0 w1-a1 a1-b1 b1-c1 c1-r1 w2-a2 a2-b2 b2-c2 c2-r2 w3-a3 a3-b3 b3-c3 c3-r3 r0-p1 p1-p2 p2-p3 p3-p4 p2-p5 p5-p6 r1-t t-t2 st-o o-k1 k1-k2 k2-k3 k3-t2 t2-k4 k2-k5".split(" ").map((e) => e.split("-"));
export function way(from, to) {
  const near = (p) => Object.keys(NET).reduce((b, k) => (Math.hypot(NET[k][0] - p[0], NET[k][1] - p[1]) < Math.hypot(NET[b][0] - p[0], NET[b][1] - p[1]) ? k : b)), len = (a, b) => Math.hypot(NET[a][0] - NET[b][0], NET[a][1] - NET[b][1]), s = typeof from === "string" ? from : near(from), e = typeof to === "string" ? to : near(to), D = { [s]: 0 }, P = {}, open = new Set([s]);
  while (open.size) { const u = [...open].reduce((a, b) => (D[a] < D[b] ? a : b)); open.delete(u); if (u === e) break; for (const [a, b] of EDGES) { const w = a === u ? b : b === u ? a : null; if (!w) continue; const d = D[u] + len(u, w); if (d < (D[w] ?? 1e9)) { D[w] = d; P[w] = u; open.add(w); } } }
  const out = [e]; while (out[0] !== s && P[out[0]]) out.unshift(P[out[0]]); return out.map((k) => NET[k].slice());
}
export const spot = (k) => NET[k];
// his place behind the counter, and the two before it. The counter is crossed over its top, between two lamps, and only there
export const BAR = [-0.4, 2.42], FRONT = [[-1.75, 5.3], [1.4, 5.3]];
export function desk(from, to) {
  const over = [{ x: to[0], z: to[1], y: 0, hop: 1.15 }], f = to === BAR ? FRONT[0] : to; if (Math.hypot(from[0] - BAR[0], from[1] - BAR[1]) < 3.6) return over;
  return [...way(from, f), f, ...(to === BAR ? over : [])];
}
