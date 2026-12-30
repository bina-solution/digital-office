/* cloth.js — what makes the cloth move, behind one door with two engines (the studio of «עזריה בגוף», DGO-4756).

   Neural: NeDO, the Neural Deformable Optimizer (Zhou, Zhou, Cao, Macklin, Chen; 6 December 2026), a learned solver of cloth, in
   the browser's own graphics card through nedo-web-sim (Apache-2.0). It holds layers one over the other with nothing passing
   through. It needs WebGPU.
   Light: position-based dynamics on the processor, for a machine with no WebGPU. It folds and blows; a garment is kept off the
   one under it, and does not meet its own folds.

   Both answer to: add(garment, fabric, mesh) → a worn thing · drop(it) · fabric(it, f) · bars(list, moved) · air(x, z, strength) ·
   grab(it, vertex, at) → { to(p), end() } · step(dt, bones) · points(it) → where its points are now · reset() · dispose() */

const mat = (f) => ({ density: f.phys.density, triKe: f.phys.stretch, triKa: f.phys.stretch * 2, edgeKe: f.phys.bend, friction: f.phys.rub, clothFriction: f.phys.rub, dampingRate: f.phys.calm, strainDamping: 0.0004 + f.phys.density * 0.004 });
// the wind on every point: it comes in swells, and each part of the cloth is in another of them. → newtons, into `out`
function blow(out, pos, nor, area, t, w) {
  for (let i = 0; i < area.length; i++) { const a = i * 3, x = pos[a], y = pos[a + 1], z = pos[a + 2], swell = 0.55 + 0.45 * Math.sin(1.9 * t + 9 * x + 5 * z + 3 * y) * Math.sin(0.83 * t - 6 * z + 2 * x) + 0.25 * Math.sin(5.3 * t + 13 * y - 4 * x), p = w[2] * swell * area[i]; let k = 1; if (nor) { const d = nor[a] * w[0] + nor[a + 2] * w[1]; k = 0.25 + 0.95 * Math.abs(d); } out[a] = w[0] * p * k; out[a + 1] = p * 0.16 * k; out[a + 2] = w[1] * p * k; }
}
const PRESSURE = 9;                                          // N/m2 when the wind is at its strongest here; half the wind is a quarter of the press

export class Neural {
  constructor(lib, world, renderer) { this.lib = lib; this.world = world; this.renderer = renderer; this.group = lib.createThreeSyncGroup({ renderer, world }); this.worn = []; this.rods = []; this.wind = [0, 0, 0]; this.t = 0; this.name = "neural"; }
  static async make(lib, renderer, base) {
    const device = lib.getWebGPUDevice(renderer); if (!device) return null;
    const f16 = device.features.has("shader-f16"), weights = await fetch(new URL(`../vendor/nedo.${f16 ? "fp16" : "fp32"}.nedw`, base)).then((r) => { if (!r.ok) throw new Error(`nedo weights: ${r.status}`); return r.arrayBuffer(); });
    const world = await lib.createWorld({ device, weights, precision: f16 ? "auto" : "fp32", fixedDt: 1 / 180, solverIterations: 4, maxSubsteps: 4, overloadPolicy: "slowdown", kinematicInterpolation: true, contact: { refreshMode: "dat-exact", analyticSurfaceContact: true, bodyContactRadius: 0.008, queryRadius: 0.014, restExclusionRadius: 0.016 }, preloadPipelines: ["cloth", "selfContact", "skinning", "analyticSurface"] });
    world.addCollider({ type: "plane", normal: [0, 1, 0], offset: 0, friction: 0.8, label: "floor" }); return new Neural(lib, world, renderer);
  }
  bars(list, moved, jump) {                                  // list: [a, b, r] as he was cut; moved: [middle, quaternion] of each now
    if (list) { for (const c of this.rods) this.world.removeCollider(c); this.rods = list.map(([a, b, r]) => this.world.addCollider({ type: "capsule", a, b, radius: r, friction: 0.4 })); }
    if (moved) this.rods.forEach((c, i) => c.setTransform(moved[i][0], moved[i][1], jump ? { teleport: true } : undefined));
  }
  add(g, f, mesh, layer) {
    const body = this.world.addCloth({ positions: g.positions, initialPositions: g.worn || g.positions, triangles: g.triangles, material: mat(f), pinnedVertices: g.pins.length ? g.pins : undefined, preserveRestCurvature: !g.worn, label: `worn-${layer}` });
    const bind = this.lib.createThreeBinding({ renderer: this.renderer, world: this.world, body, mesh, renderToSim: g.toSim }); this.group.add(bind);
    const it = { g, body, bind, read: body.createReadbackStream({ includeNormals: true }), pos: (g.worn || g.positions).slice(), nor: new Float32Array(g.positions.length), force: new Float32Array(g.positions.length) }; this.worn.push(it); return it;
  }
  drop(it) { this.group.remove(it.bind); it.read.dispose(); it.bind.dispose(); this.world.removeBody(it.body); this.worn.splice(this.worn.indexOf(it), 1); }
  fabric(it, f) { it.body.setMaterial(mat(f)); it.body.wake(); }
  hold(it, at, jump) { if (it.g.pins.length) it.body.setPinTargets(it.g.pins, at, jump ? { teleport: true } : undefined); }
  air(x, z, s) { this.wind = [x, z, s * s * PRESSURE]; }
  grab(it, v, at) { const h = it.body.grab(v, at, { stiffness: 150, radius: 0.045, maxForce: Math.max(1.4, it.body.material.triKe * 0.2), damping: 0.4 }); return { to: (p) => h.setTarget(p), end: () => h.release() }; }
  step(dt) {
    this.t += dt; const blows = this.wind[2] > 0.02;
    for (const it of this.worn) { it.read.consumeLatest(it.pos, undefined, it.nor); it.read.scheduleReadback(); if (blows) { blow(it.force, it.pos, it.nor, it.g.area, this.t, this.wind); it.body.setExternalForces(it.force); it.blown = true; } else if (it.blown) { it.body.clearForces(); it.blown = false; } }
    this.group.advanceAndSync(dt);
  }
  points(it) { return it.pos; }
  reset() { for (const it of this.worn) it.body.reset((it.g.worn || it.g.positions).slice()); }
  dispose() { for (const it of this.worn.slice()) this.drop(it); this.group.dispose(); this.world.dispose(); }
}

export class Light {
  constructor() { this.worn = []; this.list = []; this.wind = [0, 0, 0]; this.t = 0; this.name = "light"; }
  bars(list, moved, jump) { if (list) this.list = list.map(([a, b, r]) => ({ a: a.slice(), b: b.slice(), r, half: [(b[0] - a[0]) / 2, (b[1] - a[1]) / 2, (b[2] - a[2]) / 2], A: a.slice(), B: b.slice() })); if (moved) this.list.forEach((c, i) => { const [m, q] = moved[i], h = turn(q, c.half); if (!jump) { c.A = c.a; c.B = c.b; } c.a = [m[0] - h[0], m[1] - h[1], m[2] - h[2]]; c.b = [m[0] + h[0], m[1] + h[1], m[2] + h[2]]; if (jump) { c.A = c.a; c.B = c.b; } }); }
  add(g, f, mesh, layer) {
    const n = g.positions.length / 3, rest = g.positions, E = new Map(), T = g.triangles, key = (a, b) => (a < b ? a * n + b : b * n + a); for (let t = 0; t < T.length; t += 3) for (let e = 0; e < 3; e++) { const a = T[t + e], b = T[t + (e + 1) % 3], c = T[t + (e + 2) % 3], k = key(a, b); E.has(k) ? E.get(k).push(c) : E.set(k, [a, b, c]); }
    const far = (a, b) => Math.hypot(rest[a * 3] - rest[b * 3], rest[a * 3 + 1] - rest[b * 3 + 1], rest[a * 3 + 2] - rest[b * 3 + 2]), ties = [], folds = []; for (const [a, b, c, d] of E.values()) { ties.push(a, b, far(a, b)); if (d !== undefined && c !== d) folds.push(c, d, far(c, d)); }
    const it = { g, mesh, n, pos: Float32Array.from(g.worn || rest), was: Float32Array.from(g.worn || rest), nor: new Float32Array(n * 3), force: new Float32Array(n * 3), w: new Float32Array(n), ties: Float32Array.from(ties), folds: Float32Array.from(folds), pinned: new Uint8Array(n), hand: null, h: 0, to: null, from: null, lift: 0.01 + layer * 0.007 }; g.pins.forEach((i) => { it.pinned[i] = 1; }); this.fabric(it, f); this.worn.push(it); this.draw(it); return it;
  }
  drop(it) { this.worn.splice(this.worn.indexOf(it), 1); }
  fabric(it, f) { it.f = f; for (let i = 0; i < it.n; i++) it.w[i] = it.pinned[i] ? 0 : 1; it.bend = Math.min(0.6, 0.04 + f.phys.bend * 160); it.calm = 0.35 + f.phys.calm * 2.2; it.rub = f.phys.rub; it.mass = f.phys.density; }
  hold(it, at, jump) { it.g.pins.forEach((v, k) => { for (let c = 0; c < 3; c++) { it.pos[v * 3 + c] = at[k * 3 + c]; if (jump) it.was[v * 3 + c] = at[k * 3 + c]; } }); }
  air(x, z, s) { this.wind = [x, z, s * s * PRESSURE]; }
  grab(it, v, at) { const near = [], p = it.pos; for (let i = 0; i < it.n; i++) { const d = Math.hypot(p[i * 3] - p[v * 3], p[i * 3 + 1] - p[v * 3 + 1], p[i * 3 + 2] - p[v * 3 + 2]); if (d < 0.05) near.push([i, 1 - d / 0.05, p[i * 3] - at[0], p[i * 3 + 1] - at[1], p[i * 3 + 2] - at[2]]); } const h = it.hand = { near, at: at.slice() }; return { to: (q) => { h.at = q.slice(); }, end: () => { if (it.hand === h) it.hand = null; } }; }
  step(dt, bones) {                                          // the whole of the time that passed, in as many parts as there are: the cloth is never behind him
    const steps = Math.max(1, Math.min(7, Math.ceil(dt * 240 - 0.01))), H = dt / steps; this.t += dt;
    for (const it of this.worn) {
      if (this.wind[2] > 0.02) blow(it.force, it.pos, it.nor, it.g.area, this.t, this.wind); else it.force.fill(0);
      this.under(it); if (bones) this.carried(it, bones);
      for (let s = 0; s < steps; s++) this.sub(it, H, (s + 1) / steps); this.draw(it);
    }
  }
  sub(it, h, along) {
    const { pos: p, was, w, n, g } = it, damp = Math.exp(-it.calm * h) * Math.min(2, h / (it.h || h)), most = 0.035; it.h = h;
    for (let i = 0; i < n; i++) { if (!w[i]) { was[i * 3] = p[i * 3]; was[i * 3 + 1] = p[i * 3 + 1]; was[i * 3 + 2] = p[i * 3 + 2]; continue; } const m = 1 / Math.max(1e-5, g.area[i] * it.mass); for (let c = 0; c < 3; c++) { const k = i * 3 + c, v = Math.max(-most, Math.min(most, (p[k] - was[k]) * damp)); was[k] = p[k]; p[k] += v + (it.force[k] * m + (c === 1 ? -9.81 : 0)) * h * h; } }
    if (it.hand) for (const [i, k, x, y, z] of it.hand.near) if (w[i]) { p[i * 3] += (it.hand.at[0] + x - p[i * 3]) * k * 0.25; p[i * 3 + 1] += (it.hand.at[1] + y - p[i * 3 + 1]) * k * 0.25; p[i * 3 + 2] += (it.hand.at[2] + z - p[i * 3 + 2]) * k * 0.25; }
    const tie = (L, stiff) => { for (let e = 0; e < L.length; e += 3) { const a = L[e] * 3, b = L[e + 1] * 3, wa = w[L[e]], wb = w[L[e + 1]], s = wa + wb; if (!s) continue; const x = p[b] - p[a], y = p[b + 1] - p[a + 1], z = p[b + 2] - p[a + 2], d = Math.sqrt(x * x + y * y + z * z) || 1e-6, k = (d - L[e + 2]) / d / s * stiff; p[a] += x * k * wa; p[a + 1] += y * k * wa; p[a + 2] += z * k * wa; p[b] -= x * k * wb; p[b + 1] -= y * k * wb; p[b + 2] -= z * k * wb; } };
    tie(it.folds, it.bend); tie(it.ties, 1); tie(it.ties, 0.9);
    for (const c of this.list) {                             // out of every bar of him, and dragged along by it as much as the cloth rubs
      const ax = c.A[0] + (c.a[0] - c.A[0]) * along, ay = c.A[1] + (c.a[1] - c.A[1]) * along, az = c.A[2] + (c.a[2] - c.A[2]) * along, dx = c.B[0] + (c.b[0] - c.B[0]) * along - ax, dy = c.B[1] + (c.b[1] - c.B[1]) * along - ay, dz = c.B[2] + (c.b[2] - c.B[2]) * along - az, q = 1 / (dx * dx + dy * dy + dz * dz || 1e-9), R = c.r + it.lift, mx = ax + dx / 2, my = ay + dy / 2, mz = az + dz / 2, far2 = (R + Math.sqrt(1 / q) / 2) ** 2;
      for (let i = 0; i < n; i++) { if (!w[i]) continue; const k = i * 3, X = p[k] - mx, Y = p[k + 1] - my, Z = p[k + 2] - mz; if (X * X + Y * Y + Z * Z > far2) continue; const u = p[k] - ax, v = p[k + 1] - ay, o = p[k + 2] - az; let t = (u * dx + v * dy + o * dz) * q; t = t < 0 ? 0 : t > 1 ? 1 : t; const ex = u - dx * t, ey = v - dy * t, ez = o - dz * t, d2 = ex * ex + ey * ey + ez * ez; if (d2 >= R * R) continue; const d = Math.sqrt(d2) || 1e-6, push = (R - d) / d; p[k] += ex * push; p[k + 1] += ey * push; p[k + 2] += ez * push; const f = it.rub * 0.6; for (let a = 0; a < 3; a++) was[k + a] += (p[k + a] - was[k + a]) * f; }
    }
    // no further from him than the cut lets it: an arm that goes up fast takes its sleeve with it
    if (it.to) { const M = g.leash.most, T = it.to, O = it.from; for (let i = 0; i < n; i++) { const L = M[i]; if (L > 1 || !w[i]) continue; const k = i * 3, x = O[k] + (T[k] - O[k]) * along, y = O[k + 1] + (T[k + 1] - O[k + 1]) * along, z = O[k + 2] + (T[k + 2] - O[k + 2]) * along, u = p[k] - x, v = p[k + 1] - y, o = p[k + 2] - z, d = Math.sqrt(u * u + v * v + o * o); if (d <= L) continue; const s = L / d - 1; p[k] += u * s; p[k + 1] += v * s; p[k + 2] += o * s; for (let a = 0; a < 3; a++) was[k + a] += (p[k + a] - was[k + a]) * 0.5; } }
    // off the garment under it: from the point of it that is nearest, along the way it looks
    if (it.low) for (let i = 0; i < n; i++) { const o = it.low[i]; if (!o || !w[i]) continue; const k = i * 3, j = it.near[i] * 3, P = o.pos, N = o.nor, d = (p[k] - P[j]) * N[j] + (p[k + 1] - P[j + 1]) * N[j + 1] + (p[k + 2] - P[j + 2]) * N[j + 2]; if (d >= 0.009) continue; const go = Math.min(0.02, 0.009 - d); for (let a = 0; a < 3; a++) { p[k + a] += N[j + a] * go; was[k + a] += (p[k + a] - was[k + a]) * 0.3; } }
    for (let i = 0; i < n; i++) if (p[i * 3 + 1] < 0.004) { p[i * 3 + 1] = 0.004; was[i * 3] = p[i * 3]; was[i * 3 + 2] = p[i * 3 + 2]; }
  }
  // where his bones alone would carry every point of it
  carried(it, B) {
    const S = it.g.leash; if (!S || it.g.worn) return; const R = it.g.positions, had = !!it.to; it.from ||= new Float32Array(R.length); it.to ||= new Float32Array(R.length); if (had) it.from.set(it.to); const T = it.to;
    for (let i = 0; i < it.n; i++) { if (S.most[i] > 1) continue; const k = i * 3, x = R[k], y = R[k + 1], z = R[k + 2]; let a = 0, b = 0, c = 0; for (let j = i * 4; j < i * 4 + 4; j++) { const s = S.w[j]; if (s < 0.004) continue; const { R: m, t } = B[S.i[j]]; a += s * (m[0] * x + m[1] * y + m[2] * z + t[0]); b += s * (m[3] * x + m[4] * y + m[5] * z + t[1]); c += s * (m[6] * x + m[7] * y + m[8] * z + t[2]); } T[k] = a; T[k + 1] = b; T[k + 2] = c; }
    if (!had) it.from.set(T);
  }
  // which point of the garments under it is the nearest to each of its own (4 cm at the most), once for every drawing
  under(it) {
    const at = this.worn.indexOf(it), S = 0.04, key = (x, y, z) => ((x + 512) * 1024 + y + 512) * 1024 + z + 512, G = new Map(); if (!at) { it.low = null; return; } it.low ||= new Array(it.n); it.near ||= new Uint32Array(it.n); it.low.fill(null);
    for (const o of this.worn.slice(0, at)) for (let j = 0; j < o.n; j++) { const k = key(Math.floor(o.pos[j * 3] / S), Math.floor(o.pos[j * 3 + 1] / S), Math.floor(o.pos[j * 3 + 2] / S)), c = G.get(k); if (c) c.push(o, j); else G.set(k, [o, j]); }
    const p = it.pos; for (let i = 0; i < it.n; i++) {
      const x = p[i * 3], y = p[i * 3 + 1], z = p[i * 3 + 2], cx = Math.floor(x / S), cy = Math.floor(y / S), cz = Math.floor(z / S); let best = S * S;
      for (let a = -1; a < 2; a++) for (let b = -1; b < 2; b++) for (let c = -1; c < 2; c++) { const L = G.get(key(cx + a, cy + b, cz + c)); if (L) for (let e = 0; e < L.length; e += 2) { const o = L[e], j = L[e + 1] * 3, u = o.pos[j] - x, v = o.pos[j + 1] - y, w = o.pos[j + 2] - z, d = u * u + v * v + w * w; if (d < best) { best = d; it.low[i] = o; it.near[i] = L[e + 1]; } } }
    }
  }
  draw(it) {
    const { pos: p, nor: N, g, mesh } = it, T = g.triangles; N.fill(0); for (let t = 0; t < T.length; t += 3) { const a = T[t] * 3, b = T[t + 1] * 3, c = T[t + 2] * 3, ux = p[b] - p[a], uy = p[b + 1] - p[a + 1], uz = p[b + 2] - p[a + 2], vx = p[c] - p[a], vy = p[c + 1] - p[a + 1], vz = p[c + 2] - p[a + 2], x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx; for (const k of [a, b, c]) { N[k] += x; N[k + 1] += y; N[k + 2] += z; } }
    for (let i = 0; i < N.length; i += 3) { const l = Math.sqrt(N[i] * N[i] + N[i + 1] * N[i + 1] + N[i + 2] * N[i + 2]) || 1; N[i] /= l; N[i + 1] /= l; N[i + 2] /= l; }
    if (!mesh) return; const P = mesh.geometry.attributes.position, Q = mesh.geometry.attributes.normal, S = g.toSim; for (let i = 0; i < S.length; i++) { const s = S[i] * 3, d = i * 3; P.array[d] = p[s]; P.array[d + 1] = p[s + 1]; P.array[d + 2] = p[s + 2]; Q.array[d] = N[s]; Q.array[d + 1] = N[s + 1]; Q.array[d + 2] = N[s + 2]; } P.needsUpdate = Q.needsUpdate = true;
  }
  points(it) { return it.pos; }
  reset() { for (const it of this.worn) { it.pos.set(it.g.worn || it.g.positions); it.was.set(it.pos); it.to = null; this.draw(it); } }
  dispose() { this.worn = []; }
}
function turn(q, v) { const [x, y, z, w] = q, a = 2 * (y * v[2] - z * v[1]), b = 2 * (z * v[0] - x * v[2]), c = 2 * (x * v[1] - y * v[0]); return [v[0] + w * a + y * c - z * b, v[1] + w * b + z * a - x * c, v[2] + w * c + x * b - y * a]; }
