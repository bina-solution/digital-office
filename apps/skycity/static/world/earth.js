/* earth.js — the whole Earth under the country, and the sky around it (msg 9269).

   The globe, its tiles and the way fingers turn it are NASA's (3d-tiles-renderer, Apache-2.0: ../vendor/earth-tiles.min.js); the
   picture and the heights come from this DGO (earth.py). Here: the light, the air, the night, the stars, the Moon, the names and
   the flight. From afar the Sun stands where it stands now; near the ground it is day wherever one looks. country.js opens it
   when the land is left upwards, and takes the land back when somebody comes down over it. */
import * as THREE from "three";
import { TilesRenderer, GlobeControls, TerrariumMeshPlugin, XYZTilesOverlay, TilesFadePlugin } from "../vendor/earth-tiles.min.js";

const RAD = Math.PI / 180, R = 6378137, FLAT = 0.996647, MOON = 1737400, mix = (a, b, t) => a + (b - a) * t, soft = (a, b, x) => { const t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

// ── where the Sun and the Moon stand, to a tenth of a degree: degrees of right ascension and declination, and metres ──
export function heavens(ms) {
  const d = ms / 864e5 + 2440587.5 - 2451545, T = d / 36525, s = (a) => Math.sin(a * RAD), c = (a) => Math.cos(a * RAD), e = 23.4393 - 3.563e-7 * d;
  const at = (lon, lat, far) => { const x = c(lat) * c(lon), y = c(lat) * s(lon) * c(e) - s(lat) * s(e), z = c(lat) * s(lon) * s(e) + s(lat) * c(e); return { ra: (Math.atan2(y, x) / RAD + 360) % 360, dec: Math.asin(z) / RAD, far }; };
  const g = 357.529 + 0.98560028 * d, sun = at(280.459 + 0.98564736 * d + 1.915 * s(g) + 0.02 * s(2 * g), 0, 1.496e11);
  const L = 218.316 + 481267.8813 * T, M = 134.963 + 477198.8676 * T, D = 297.85 + 445267.1115 * T, F = 93.272 + 483202.0175 * T;
  const moon = at(L + 6.289 * s(M) + 1.274 * s(2 * D - M) + 0.658 * s(2 * D) + 0.214 * s(2 * M) - 0.186 * s(g) - 0.114 * s(2 * F), 5.128 * s(F) + 0.281 * s(M + F) + 0.278 * s(M - F) + 0.173 * s(2 * D - F), 385000560 - 20905355 * c(M) - 3699111 * c(2 * D - M) - 2955968 * c(2 * D));
  return { sun, moon, turn: (280.46061837 + 360.98564736629 * d) % 360 };       // turn: how far Greenwich has turned under the stars
}
// the Earth's own axes to the screen's: north is up
const world = (x, y, z, v = new THREE.Vector3()) => v.set(x, z, -y);
const star = (ra, dec, turn, v) => world(Math.cos(dec * RAD) * Math.cos((ra - turn) * RAD), Math.cos(dec * RAD) * Math.sin((ra - turn) * RAD), Math.sin(dec * RAD), v);

// ── the air, and the lights of the towns on the dark side: one pass over the picture, by the ray of each point ──
const AIR = `
  precision highp float; uniform vec3 eye, sun; uniform mat4 rays; uniform sampler2D night; uniform float lamps, blur, glare, thin; varying vec2 at; out vec4 paint;
  const float TOP = 1.0157, H = 0.00133, HM = 0.00022; const vec3 BR = vec3(37.0, 86.0, 211.0); const float BM = 20.0;
  vec2 ball(vec3 o, vec3 d, float r) { float b = dot(o, d), c = dot(o, o) - r * r, h = b * b - c; if (h < 0.0) return vec2(1e9, -1e9); h = sqrt(h); return vec2(-b - h, -b + h); }
  float through(float mu) { float a = degrees(acos(clamp(mu, -0.05, 1.0))); return min(9.0, 1.0 / (max(mu, 0.0) + 0.15 * pow(93.885 - a, -1.253))); }      // how much air a slanted ray crosses, Kasten
  void main() {
    vec4 far = rays * vec4(at, 1.0, 1.0); vec3 d = normalize(far.xyz / far.w), o = eye; d = normalize(d * vec3(1.0, ${(1 / FLAT).toFixed(6)}, 1.0));
    float near = max(0.0, -dot(o, d) - 1.6); o += d * near;                                       // from very far: counted from beside the Earth, where a float still holds a kilometre
    vec2 a = ball(o, d, TOP), g = ball(o, d, 1.0); if (a.y < 0.0 || a.x > a.y) discard;
    bool hit = g.x < 1e8 && g.x > 0.0; float t0 = max(0.0, a.x), t1 = hit ? g.x : a.y; vec3 sumR = vec3(0.0), sumM = vec3(0.0); float much = hit ? mix(thin, 1.0, smoothstep(0.012, 0.13, t1 - t0)) : 1.0; float odR = 0.0, odM = 0.0;
    const int N = 14; float was = 0.0, again = mix(0.3, 1.0, lamps);                                                              // much: the picture of the ground was taken through air already, so only a long way to it adds more; again: under the air its light is scattered more than once, and the sky stays blue down to the horizon
    for (int i = 0; i < N; i++) {
      float s = float(i + 1) / float(N), k = hit ? 1.0 - (1.0 - s) * (1.0 - s) : s, mid = mix(t0, t1, (was + k) * 0.5), step = (t1 - t0) * (k - was); was = k;
      vec3 p = o + d * mid; float r = length(p), h = max(0.0, r - 1.0), dR = exp(-h / H) * step * much, dM = exp(-h / HM) * step * much, mu = dot(p / r, sun); odR += dR; odM += dM;
      float up = through(mu), lit = smoothstep(-0.16, 0.06, mu); vec3 T = exp(-BR * (odR * again + exp(-h / H) * H * up) - BM * 1.1 * (odM * again + exp(-h / HM) * HM * up)) * lit; sumR += T * dR; sumM += T * dM;
    }
    float c = dot(d, sun), pR = 0.0597 * (1.0 + c * c), pM = 0.119 * 0.4224 * (1.0 + c * c) / pow(1.5776 - 1.52 * c, 1.5);
    vec3 air = (sumR * BR * pR + sumM * BM * pM) * glare; vec3 left = exp(-BR * odR - BM * 1.1 * odM); float keep = dot(left, vec3(0.3, 0.5, 0.2));
    vec3 under = vec3(0.0); if (hit) under += 0.22 * keep * smoothstep(-0.1, 0.25, dot(normalize(o + d * g.x), sun));      // what the air is added to is light, not the numbers of a screen
    if (hit && lamps > 0.0) {
      vec3 p = o + d * g.x; float dark = smoothstep(0.02, -0.14, dot(normalize(p), sun)); vec2 uv = vec2(atan(-p.z, p.x) / 6.2831853 + 0.5, asin(clamp(p.y, -1.0, 1.0)) / 3.1415927 + 0.5);
      float l = textureLod(night, uv, blur).r; air += vec3(1.0, 0.74, 0.42) * pow(l, 1.6) * 1.9 * dark * lamps * keep;
    }
    air = 1.0 - exp(-air); paint = vec4(pow(under + air, vec3(1.0 / 2.2)) - pow(under, vec3(1.0 / 2.2)), pow(keep, 1.0 / 2.2));
  }`;

// ── the ground's own colour: a satellite's picture burns white over a desert and black over a sea, so there the colour is NASA's of that place, and the detail stays the picture's ──
const HUE = ["varying vec3 vGround; uniform sampler2D ground; uniform float afar; vec2 spot(vec3 p) { vec3 n = normalize(p); return vec2(atan(-n.z, n.x) / 6.2831853 + 0.5, asin(clamp(n.y, -1.0, 1.0)) / 3.1415927 + 0.5); }\n",
  `{ vec3 c = diffuseColor.rgb, wide = textureLod(ground, spot(vGround), 0.0).rgb; const vec3 eyes = vec3(0.2126, 0.7152, 0.0722); float l = dot(c, eyes); if (l > 0.5) { vec4 sum = vec4(wide, 1.0) * max(0.002, wide.r - wide.b - 0.03); for (int i = 0; i < 4; i++) { vec3 by = textureLod(ground, spot(vGround) + vec2(i < 2 ? 0.0017 : -0.0017, i % 2 == 0 ? 0.0034 : -0.0034), 0.0).rgb; sum += vec4(by, 1.0) * max(0.0, by.r - by.b - 0.03); } wide = sum.rgb / sum.a; } float w = dot(wide, eyes);
    float sand = smoothstep(0.5, 0.85, l) * smoothstep(0.17, 0.34, w) * smoothstep(1.15, 1.45, wide.r / (wide.b + 0.01)), sea = afar * (1.0 - smoothstep(0.02, 0.07, l)) * smoothstep(0.75, 1.05, c.b / (c.g + 0.003)); vec3 blue = mix(vec3(0.045, 0.12, 0.29), wide, smoothstep(1.4, 2.6, wide.b / (wide.r + 0.01)));
    diffuseColor.rgb = mix(mix(c, wide * (0.2 + 0.8 * l), sand), blue * 0.9 + c * 0.3, sea); }`];

export async function earth({ gl, root, at, view, T, HE, level, calm, down, home }) {
  const $ = (id) => document.getElementById(id), cam = new THREE.PerspectiveCamera(46, 1, 1, 1e8), scene = new THREE.Scene(), tiles = new TilesRenderer(), day = gl.toneMapping;
  const picture = new XYZTilesOverlay({ url: `${root}earth/photo/{z}/{x}/{y}.webp`, levels: 14, tileDimension: 512 });
  tiles.registerPlugin(new TerrariumMeshPlugin({ url: `${root}earth/high/{z}/{x}/{y}.webp`, tileDimension: 512, maxZoom: 12, overlay: picture, applyOverlayTexture: true })); tiles.registerPlugin(new TilesFadePlugin({ fadeDuration: 220 }));
  tiles.group.rotation.x = -Math.PI / 2; tiles.group.updateMatrixWorld(true); scene.add(tiles.group); tiles.errorTarget = [2.4, 1.7, 1.2][level]; tiles.lruCache.maxBytesSize = [120, 220, 420][level] * 1e6; tiles.lruCache.minBytesSize = tiles.lruCache.maxBytesSize * 0.7; tiles.setCamera(cam);

  const controls = new GlobeControls(tiles.group, cam, null); controls.setEllipsoid(tiles.ellipsoid, tiles.group); controls.enableDamping = !calm; controls.minDistance = 1500; controls.cameraRadius = 900; controls.maxAltitude = 0.44 * Math.PI;
  controls._getMaxPerspectiveDistance = () => R * 130;                                          // twice as far as the Moon: the library stops where the Earth is half the screen
  const lamp = new THREE.DirectionalLight(0xffffff, 3.3), fill = new THREE.AmbientLight(0xffffff, 0.5); scene.add(lamp, lamp.target, fill);

  // ── the sky: every star an eye can see, the Sun and the Moon, in thousands of kilometres; it is drawn first and all else over it ──
  const sky = new THREE.Scene(), eye = new THREE.PerspectiveCamera(46, 1, 0.5, 4e5), load = new THREE.TextureLoader(), pic = (n) => load.loadAsync(at + "baked/" + n).then((t) => { t.colorSpace = THREE.SRGBColorSpace; return t; });
  const dots = new THREE.Points(new THREE.BufferGeometry(), new THREE.ShaderMaterial({ transparent: true, depthTest: false, depthWrite: false, uniforms: { dpr: { value: 1 }, dim: { value: 1 } },
    vertexShader: "attribute vec4 look; varying vec4 c; uniform float dpr; void main(){ c = look; vec4 p = projectionMatrix * mat4(mat3(viewMatrix * modelMatrix)) * vec4(position, 1.0); gl_Position = p.xyww; gl_PointSize = clamp(5.4 - look.a * 0.72, 1.3, 7.0) * dpr; }",
    fragmentShader: "varying vec4 c; uniform float dim; void main(){ float r = length(gl_PointCoord - 0.5) * 2.0, a = smoothstep(1.0, 0.1, r); gl_FragColor = vec4(c.rgb, a * clamp(1.25 - c.a * 0.16, 0.22, 1.0) * dim); }" })); dots.frustumCulled = false; sky.add(dots);
  const moon = new THREE.Mesh(new THREE.SphereGeometry(MOON / 1e6, 48, 32), new THREE.MeshLambertMaterial({ color: 0xffffff })), moonlight = new THREE.DirectionalLight(0xffffff, 3.4), glow = new THREE.Sprite(new THREE.SpriteMaterial({ depthTest: false, depthWrite: false, transparent: true, blending: THREE.AdditiveBlending })); sky.add(moon, moonlight, moonlight.target, glow);
  { const c = document.createElement("canvas"); c.width = c.height = 128; const x = c.getContext("2d"), g = x.createImageData(128, 128), stops = [[0, 1], [0.09, 1], [0.13, 0.42], [0.4, 0.1], [1, 0]]; g.data.fill(255);
    for (let i = 0; i < 16384; i++) { const r = Math.min(1, Math.hypot(i % 128 - 63.5, (i >> 7) - 63.5) / 64), j = Math.max(1, stops.findIndex((e) => e[0] >= r)), [r0, k0] = stops[j - 1], [r1, k1] = stops[j]; g.data[i * 4 + 3] = 255 * (k0 + (k1 - k0) * (r - r0) / (r1 - r0)); }
    x.putImageData(g, 0, 0); glow.material.color.setRGB(1, 0.965, 0.886); glow.material.map = new THREE.CanvasTexture(c); glow.scale.setScalar(16000); }

  const air = new THREE.Mesh(new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3)), new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, depthTest: false, depthWrite: false, transparent: true, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.SrcAlphaFactor, blendEquation: THREE.AddEquation,
    uniforms: { eye: { value: new THREE.Vector3() }, sun: { value: new THREE.Vector3(1, 0, 0) }, rays: { value: new THREE.Matrix4() }, night: { value: null }, lamps: { value: 0 }, glare: { value: 8 }, thin: { value: 0.2 }, blur: { value: 0 } }, vertexShader: "varying vec2 at; void main(){ at = position.xy; gl_Position = vec4(position.xy, 0.0, 1.0); }", fragmentShader: AIR })); air.frustumCulled = false; const airs = new THREE.Scene(); airs.add(air); const u = air.material.uniforms;

  let names = { lands: [], towns: [] }, w = 1, h = 1, on = false, fly = null, spans = [], shown = [], was = 0, frameNo = 0, clock = 0, now = heavens(Date.now()), bad = 0; const sun = new THREE.Vector3(), use = new THREE.Vector3(), V = new THREE.Vector3(), W = new THREE.Vector3(), ray = new THREE.Raycaster();
  const ready = Promise.all([fetch(at + "baked/earth-names.json").then((r) => r.json()).then((n) => { names = n; let of = null; try { of = new Intl.DisplayNames([HE ? "he" : "en"], { type: "region" }); } catch { /* the map's own names */ } for (const p of n.lands) if (of && p[5]) p[0] = p[1] = of.of(p[5]); for (const p of [...n.lands, ...n.towns]) p.v = spot(p[2], p[3], 0, new THREE.Vector3()); }),
    fetch(at + "baked/stars.bin").then((r) => r.arrayBuffer()).then((b) => {
      const n = b.byteLength / 6, d = new DataView(b), pos = new Float32Array(n * 3), look = new Float32Array(n * 4), c = new THREE.Color();
      for (let i = 0; i < n; i++) { star(d.getUint16(i * 6, true) / 65535 * 360, d.getInt16(i * 6 + 2, true) / 32767 * 90, 0, V); V.toArray(pos, i * 3); const bv = d.getUint8(i * 6 + 5) / 100 - 0.4, k = soft(-0.3, 1.6, bv); c.setRGB(mix(0.72, 1, soft(-0.3, 0.6, bv)), mix(0.82, 0.8, k), mix(1, 0.56, k)); look.set([c.r, c.g, c.b, d.getUint8(i * 6 + 4) / 30 - 1.6], i * 4); }
      dots.geometry.setAttribute("position", new THREE.BufferAttribute(pos, 3)); dots.geometry.setAttribute("look", new THREE.BufferAttribute(look, 4));
    }), pic("moon.webp").then((t) => { moon.material.map = t; moon.material.needsUpdate = true; }), pic("day.webp").then((t) => { t.wrapS = THREE.RepeatWrapping; ground.value = t; base.material.map = t; base.material.needsUpdate = true; }), pic("night.webp").then((t) => { t.wrapS = THREE.RepeatWrapping; t.colorSpace = THREE.NoColorSpace; t.format = THREE.RedFormat; u.night.value = t; })].map((p) => p.catch((e) => console.warn("earth:", e.message))));
  // the whole Earth in one small picture lies under the tiles, so there is an Earth from the first moment and never a hole in it
  const afar = { value: 1 }, ground = { value: new THREE.DataTexture(new Uint8Array([40, 60, 90, 255]), 1, 1) }, base = new THREE.Mesh(new THREE.SphereGeometry(R * 0.998, 128, 64), new THREE.MeshLambertMaterial()); ground.value.colorSpace = THREE.SRGBColorSpace; ground.value.needsUpdate = true; base.scale.y = FLAT; base.updateMatrixWorld(); scene.add(base);
  tiles.addEventListener("load-model", ({ scene: s }) => s.traverse((o) => { const m = o.material; if (!m || m.userData.hue) return; m.userData.hue = true; const first = m.onBeforeCompile; m.onBeforeCompile = (k, r) => { first.call(m, k, r); k.uniforms.ground = ground; k.uniforms.afar = afar; k.vertexShader = "varying vec3 vGround;\n" + k.vertexShader.replace("#include <begin_vertex>", "#include <begin_vertex>\nvGround = (modelMatrix * vec4(position, 1.0)).xyz;"); k.fragmentShader = HUE[0] + k.fragmentShader.replace("#include <map_fragment>", "#include <map_fragment>\n" + HUE[1]); }; m.needsUpdate = true; }));
  // the library asks once for a tile and calls it done: what failed is asked for again, later and later, and it is said meanwhile
  let again = 0, tries = 0; tiles.addEventListener("load-error", () => { bad = performance.now(); if (!again && tries < 7) again = setTimeout(() => { again = 0; if (on) tiles.resetFailedTiles(); }, 4000 * 2 ** tries++); });

  // ── where: a point of the ground, and how the eye stands to it ──
  function spot(lon, lat, high, v) { return tiles.ellipsoid.getCartographicToPosition(lat * RAD, lon * RAD, high, v).applyMatrix4(tiles.group.matrixWorld); }
  const lonlat = (p) => { const c = {}; tiles.ellipsoid.getPositionToCartographic(V.copy(p).applyMatrix4(tiles.group.matrixWorldInverse || tiles.group.matrixWorld.clone().invert()), c); return [c.lon / RAD, c.lat / RAD]; };
  function axes(lon, lat) { const a = lon * RAD, b = lat * RAD; return { up: world(Math.cos(b) * Math.cos(a), Math.cos(b) * Math.sin(a), Math.sin(b)), north: world(-Math.sin(b) * Math.cos(a), -Math.sin(b) * Math.sin(a), Math.cos(b)), east: world(-Math.sin(a), Math.cos(a), 0) }; }
  function stand({ lon, lat, dist, yaw = 0, tip = 1.45 }) {
    const { up, north, east } = axes(lon, lat), p = spot(lon, lat, 0, new THREE.Vector3()), c = Math.cos(tip) * dist; cam.position.copy(p).addScaledVector(up, Math.sin(tip) * dist).addScaledVector(east, c * Math.sin(yaw)).addScaledVector(north, -c * Math.cos(yaw));
    cam.up.copy(north).multiplyScalar(Math.cos(yaw)).addScaledVector(east, -Math.sin(yaw)).addScaledVector(up, 0.02); cam.lookAt(p); cam.up.set(0, 1, 0); cam.updateMatrixWorld();
  }
  function where() {
    ray.setFromCamera(new THREE.Vector2(0, 0), cam); const r = ray.ray.clone().applyMatrix4(tiles.group.matrixWorld.clone().invert()), hit = tiles.ellipsoid.intersectRay(r, new THREE.Vector3()), p = (hit || r.origin.clone()).applyMatrix4(tiles.group.matrixWorld), [lon, lat] = lonlat(p), { up, north, east } = axes(lon, lat), d = ray.ray.direction, tip = hit ? Math.asin(Math.max(-1, Math.min(1, -d.dot(up)))) : Math.PI / 2;
    W.setFromMatrixColumn(cam.matrixWorld, 1); const head = tip > 1.2 ? W : d; return { lon, lat, hit: !!hit, dist: hit ? cam.position.distanceTo(p) : cam.position.length() - R, yaw: Math.atan2(-head.dot(east), head.dot(north)), tip };
  }
  const high = () => { const l = cam.position.length(), y = cam.position.y / l; return l - R / Math.sqrt(1 - y * y + y * y / (FLAT * FLAT)); };      // over the ground of that latitude: at the pole it is 21 km nearer the middle

  // ── a flight: up until both ends are seen, along the shortest way, and down ──
  function goTo({ lon, lat, dist, yaw = 0, tip = 1.35 }, secs) {
    held(); const a = where(), A = axes(a.lon, a.lat).up, B = axes(lon, lat).up, wide = A.angleTo(B), l0 = Math.log(a.dist), l1 = Math.log(dist), peak = Math.log(Math.max(1, Math.min(1.5e7, wide * R * 1.15))), rise = Math.max(0, peak - (l0 + l1) / 2), turn = Math.atan2(Math.sin(yaw - a.yaw), Math.cos(yaw - a.yaw)), axis = new THREE.Vector3().crossVectors(A, B).normalize();
    return new Promise((done) => { fly = { t: 0, over: dist > 560000 || !home(lon, lat), for: calm ? 0.01 : secs ?? Math.min(6, 1.4 + Math.abs(l1 - l0) * 0.35 + rise * 0.55), done, step(k) { const s = k * k * k * (k * (k * 6 - 15) + 10), p = A.clone(); if (wide > 1e-7) p.applyAxisAngle(axis, wide * s); const la = Math.asin(Math.max(-1, Math.min(1, p.y))) / RAD, lo = Math.atan2(-p.z, p.x) / RAD, up = 4 * s * (1 - s); stand({ lon: s >= 1 ? lon : lo, lat: s >= 1 ? lat : la, dist: Math.exp(mix(l0, l1, s) + rise * up), yaw: a.yaw + turn * s, tip: mix(mix(a.tip, tip, s), 1.5, up * Math.min(1, rise)) }); } }; });
  }
  // looking almost straight down there is hardly a «forward», and every zoom of the library's turned the compass a little: whatever
  // was not turned by the hand stays as it was, as north stays up in an atlas. On the way out to space north comes up by itself
  function keepNorth(a) {
    if (!a || a.tip < 1.05 || Math.abs(a.lat) > 75 || controls.state === 2) return; const b = where(), want = b.dist > 2e6 && b.dist > a.dist ? a.yaw * (a.dist / b.dist) ** 2 : a.yaw, turn = Math.atan2(Math.sin(want - b.yaw), Math.cos(want - b.yaw)); if (!b.hit || b.tip < 1.05 || Math.abs(turn) < 1e-4) return;
    const { up } = axes(b.lon, b.lat), p = spot(b.lon, b.lat, 0, new THREE.Vector3()), q = new THREE.Quaternion().setFromAxisAngle(up, turn); cam.position.sub(p).applyQuaternion(q).add(p); cam.quaternion.premultiply(q); cam.updateMatrixWorld();
  }
  const fresh = () => { controls.zoomPointSet = controls.zoomDirectionSet = false; };          // moved by a flight, not by the hand: the point it was nearing is not here any more
  function held() { if (fly) { const f = fly; fly = null; f.done(); } }

  // ── what is asked of it by the fingers: they are the controls' own, and a flight stops for them ──
  const keys = (e) => { const k = { ArrowUp: [0, 1], ArrowDown: [0, -1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key], a = where(); if (k) { const s = Math.min(12, a.dist / R * 12), c = Math.cos(a.yaw), n = Math.sin(a.yaw); goTo({ ...a, lat: Math.max(-84, Math.min(84, a.lat + (k[1] * c + k[0] * n) * s)), lon: a.lon + (k[0] * c - k[1] * n) * s / Math.max(0.2, Math.cos(a.lat * RAD)) }, 0.35); } else if (e.key === "+" || e.key === "=") goTo({ ...a, dist: Math.max(1600, a.dist * 0.6) }, 0.35); else if (e.key === "-") goTo({ ...a, dist: Math.min(R * 60, a.dist * 1.6) }, 0.35); else return; e.preventDefault(); };
  const stop = () => held();

  // ── the names: the larger first, none on another, none from behind the Earth ──
  function label(box) {
    if (!spans.length) for (let i = 0; i < 22; i++) { const e = document.createElement("span"); e.className = "globe"; e.hidden = true; box.append(e); spans.push(e); }
    const up = high(), most = level ? 22 : 14, taken = [], limb = R * R / Math.max(R, cam.position.length()); let k = 0;
    const put = (v, text, kind, p) => { if (v.dot(W.copy(cam.position).normalize()) < limb + 2e4 * Math.min(1, up / 1e6)) return; V.copy(v).project(cam); if (V.z > 1 || Math.abs(V.x) > 0.97 || V.y > 0.78 || V.y < -0.76) return; const wide = text.length * 4.2 + 8, x = Math.max(wide, Math.min(w - wide, (V.x + 1) / 2 * w)), y = (1 - V.y) / 2 * h; if (taken.some((t) => Math.abs(t[0] - x) < t[2] + wide && Math.abs(t[1] - y) < 22)) return; taken.push([x, y, wide, p, kind]); const e = spans[k++]; if (e.textContent !== text) e.textContent = text; e.className = "globe " + kind; e.style.transform = `translate(-50%,-50%) translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`; e.hidden = false; };
    if (up < 4e7) { const wide = Math.log2(3e7 / Math.max(1e4, up)); if (up > 9e5) for (const p of names.lands) { if (k >= most) break; if (p[4] <= wide + 1.6) put(p.v, HE ? p[0] : p[1], "land", p); } if (up < 9e6) for (const p of names.towns) { if (k >= most) break; if (p[4] <= wide * 1.5 - 1.4) put(p.v, HE ? p[0] : p[1], "town", p); } }
    else { put(new THREE.Vector3(0, 0, 0).copy(cam.position).normalize().multiplyScalar(R), T("כדור הארץ", "The Earth"), "land"); }
    V.copy(moon.position).project(eye); if (up > 2e6 && V.z < 1 && Math.abs(V.x) < 0.94 && Math.abs(V.y) < 0.78 && k < spans.length && !shaded(moon.position)) { const e = spans[k++]; e.textContent = T("הירח", "The Moon"); e.className = "globe land"; e.style.transform = `translate(-50%,40%) translate(${((V.x + 1) / 2 * w).toFixed(1)}px,${((1 - V.y) / 2 * h).toFixed(1)}px)`; e.hidden = false; }
    for (; k < spans.length; k++) spans[k].hidden = true; shown = taken;
  }
  function named(x, y) { const t = shown.find((t) => t[3] && Math.abs(t[0] - x) < t[2] / 2 + 14 && Math.abs(t[1] - y) < 22); return t && { lon: t[3][2], lat: t[3][3], dist: t[4] === "land" ? 2600000 : t[3][4] < 3 ? 60000 : 30000 }; }      // a touch on a name goes there
  const shaded = (p) => { W.copy(p).sub(eye.position).normalize(); const b = -eye.position.dot(W); return b > 0 && eye.position.lengthSq() - b * b < (R / 1e6) ** 2; };      // the Earth stands before it

  function light() {
    if (performance.now() - clock > 20000) { clock = performance.now(); now = heavens(Date.now()); }
    star(now.sun.ra, now.sun.dec, now.turn, sun); const real = soft(2.2e6, 7e6, high()); W.copy(cam.position).normalize(); V.setFromMatrixColumn(cam.matrixWorld, 0); W.addScaledVector(V, -0.45).normalize(); use.copy(W).lerp(sun, real).normalize(); if (!(use.lengthSq() > 0.5)) use.copy(sun);
    lamp.position.copy(use).multiplyScalar(R * 3); lamp.intensity = mix(2.5, 3.6, real); fill.intensity = mix(0.7, 0.05, real); u.thin.value = mix(0.16, 0.5, real); afar.value = soft(1e5, 5e5, high()) * (1 - soft(1.1e6, 2.4e6, high())); u.sun.value.copy(use); u.lamps.value = real; u.blur.value = Math.max(0, Math.log2(high() / 9e6));
    dots.rotation.y = -now.turn * RAD; dots.material.uniforms.dim.value = soft(3e4, 3e5, high()); eye.position.copy(cam.position).divideScalar(1e6); eye.quaternion.copy(cam.quaternion); star(now.moon.ra, now.moon.dec, now.turn, moon.position).multiplyScalar(now.moon.far / 1e6); moon.lookAt(0, 0, 0); moon.rotateY(-Math.PI / 2); moonlight.position.copy(moon.position).add(V.copy(sun).multiplyScalar(500)); moonlight.target.position.copy(moon.position); moonlight.target.updateMatrixWorld();
    glow.position.copy(eye.position).addScaledVector(sun, 149600); glow.visible = high() > 5e4;
  }
  function draw() {
    const auto = gl.autoClear, tone = gl.toneMapping; gl.toneMapping = THREE.NoToneMapping; gl.autoClear = false; gl.setClearColor(0x000000, 1); gl.clear(); gl.render(sky, eye); gl.clearDepth(); gl.render(scene, cam);
    u.eye.value.copy(cam.position).divideScalar(R); u.eye.value.y /= FLAT; W.setFromMatrixPosition(cam.matrixWorld); u.rays.value.makeRotationFromQuaternion(cam.quaternion).multiply(cam.projectionMatrixInverse); gl.render(airs, cam); gl.autoClear = auto; gl.toneMapping = tone;
  }

  // the last picture of where one was, laid over the first ones here and gone in half a second: one place, not two screens
  function ghost() { if (calm) return; const c = document.createElement("canvas"), s = gl.domElement; c.width = s.width >> 1; c.height = s.height >> 1; c.getContext("2d").drawImage(s, 0, 0, c.width, c.height); c.className = "ghost"; view.before(c); c.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 700, easing: "ease-in", fill: "forwards" }).onfinish = () => c.remove(); setTimeout(() => c.remove(), 2000); }

  // the first tiles are brought while the land is still on the screen: true once the Earth can be shown from there
  function warm(from) { if (on) return true; stand(from); tiles.setResolutionFromRenderer(cam, gl); tiles.update(); return tiles.visibleTiles.size > 0 && !busy(); }
  const busy = () => tiles.stats.queued + tiles.stats.downloading + tiles.stats.parsing;

  const me = {
    cam, tiles, controls, where, goTo, held, names: () => names, ready, sun: () => sun.clone(), ghost,
    get on() { return on; }, get flying() { return !!fly; },
    // fingers: those that are on the glass now, so a pinch that began over the land goes on over the Earth
    enter(from, fingers = []) { if (on) return; on = true; tries = 0; fly = null; stand(from); fresh(); was = high(); controls.attach(view); controls.enabled = true; for (const [id, f] of fingers) view.dispatchEvent(new PointerEvent("pointerdown", { pointerId: id, clientX: f.x, clientY: f.y, pointerType: f.kind || "touch", isPrimary: false, buttons: 1, button: 0, bubbles: false })); view.addEventListener("pointerdown", stop); view.addEventListener("wheel", stop, { passive: true }); view.addEventListener("keydown", keys); },
    leave() { if (!on) return; on = false; held(); controls.resetState(); controls.detach(); view.removeEventListener("pointerdown", stop); view.removeEventListener("wheel", stop); view.removeEventListener("keydown", keys); for (const e of spans) e.hidden = true; },
    size(a, b) { w = a; h = b; for (const c of [cam, eye]) { c.aspect = a / b; c.fov = a < b ? 46 : 38; c.updateProjectionMatrix(); } dots.material.uniforms.dpr.value = gl.getPixelRatio(); },
    frame(dt) {
      frameNo++; if (fly) { const f = fly; f.t += dt; f.step(Math.min(1, f.t / f.for)); controls.adjustCamera(cam); fresh(); if (f.t >= f.for && fly === f) { fly = null; f.done(); } } else { const a = where(); controls.update(Math.max(0.001, dt)); cam.updateMatrixWorld(); keepNorth(a); }
      cam.updateMatrixWorld(); tiles.setResolutionFromRenderer(cam, gl); tiles.update(); light(); draw(); const up = high(), falls = up < was - Math.abs(was) * 0.0005; was = up; if (up < 560000 && falls && !(fly && fly.over)) down(where(), falls);
    },
    // it was left a while ago: its tiles and pictures are given back to a phone that needs them for the city (country.js brings another)
    free() { clearTimeout(again); me.leave(); tiles.dispose(); controls.dispose(); for (const s of [scene, sky, airs]) s.traverse((o) => { if (o.geometry) o.geometry.dispose(); const m = o.material; if (m) { if (m.map) m.map.dispose(); m.dispose(); } }); ground.value.dispose(); if (u.night.value) u.night.value.dispose(); for (const e of spans) e.remove(); },
    label, named, busy, warm, lost: () => performance.now() - bad < 4000, day,
  };
  controls.enabled = false; await ready; return me;
}
