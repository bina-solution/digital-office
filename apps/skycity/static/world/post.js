/* post.js — the console's desk at the entrance (DGO-4689, msg 9269): a desk of its own, and on its screen the real console, alive.

   Nothing is painted there. The console is a page, so it lies behind the picture of the world, bent to the four corners of the
   screen, and the screen is a hole in that picture: whoever walks before the desk hides it, as he would. It is opened with the
   sign-in of whoever looks, so it shows him what is his to see and nobody else's. Who stands at the desk has it under his hand:
   then it lies above the picture, and touches are its own. On a tall phone the screen turns on its arm to stand, and the console
   lays itself out as on a phone. It is brought when somebody comes near, and given back once he is far.
   The same screen stands on the apps' desks (apps.js): there it has no desk of its own, and is set down on the desk one goes to.

   And any desk of the house is a computer (DGO-4660): who sits down at a free one leans towards its screen, and the same page is
   there, as he left it. There is one page in the world and it goes with him: two consoles would be twice the load of a phone. On a
   tall phone it is on a slate that stands before the desk's screen, so that a letter there is a letter.

   The same screen stands in the air before him when he opens a conversation (DGO-4662): turned to him where he is, his picture does
   not move, and it is gone when he goes back or walks on.

   His own desk (start.js, DGO-4671) has two screens of its own (`pair`), of the shape of the picture he holds: there he does not stop
   before the screen but goes on into it, until the page is all there is (`deep`), and comes out the same way. */
import * as THREE from "three";
import { Heap, sign, css, canvas } from "./kit.js";

export const AT = [-11.3, 16], TURN = -0.42, W = 1.6, H = 1, MID = 1.62;                   // where it stands, whom it faces (the door), the screen and its middle
const NEAR = { touch: 4.5, mouse: 11 }, FAR = 26, GONE = 12, AWAY = 5.5, FACE = "Heebo, Assistant, system-ui, sans-serif";
export const BOARD = { w: 0.82, h: 0.46, y: 1.17, z: -0.2275 }, SLATE = { w: 0.38, h: 0.64, y: 1.107, z: -0.08 };      // the screen of a desk (hall.js), and the slate before it: from the desk's middle
const LEAN = 2.2, DIVE = 1.3, P = new THREE.Vector3(), AIR = { air: true };                                 // AIR: he sits at no desk, the screen is before him

// the bending of a page of w × h to four points of the picture (its corners from the left top, clockwise), as CSS says it
export function bend(w, h, [a, b, c, d]) {
  const dx1 = b[0] - c[0], dx2 = d[0] - c[0], dx3 = a[0] - b[0] + c[0] - d[0], dy1 = b[1] - c[1], dy2 = d[1] - c[1], dy3 = a[1] - b[1] + c[1] - d[1], D = dx1 * dy2 - dx2 * dy1;
  if (Math.abs(D) < 1e-6) return null; const g = (dx3 * dy2 - dx2 * dy3) / D, k = (dx1 * dy3 - dx3 * dy1) / D;
  const m = [(b[0] - a[0] + g * b[0]) / w, (b[1] - a[1] + g * b[1]) / w, 0, g / w, (d[0] - a[0] + k * d[0]) / h, (d[1] - a[1] + k * d[1]) / h, 0, k / h, 0, 0, 1, 0, a[0], a[1], 0, 1];
  return m.every(Number.isFinite) ? `matrix3d(${m.map((v) => +v.toFixed(9)).join(",")})` : null;
}
// how far one stands so that a screen of w × h fills his picture, with room for the buttons above and below
export function stand(w, h, fov, aspect) { const t = Math.tan(fov * Math.PI / 360); return Math.max(h / (2 * t * 0.76), w / (2 * t * aspect * 0.94)); }

// what a screen says while no page is on it; `say` writes it anew
export function face(w, h, one, two, T) {
  const [c, x] = canvas(w, h), k = w / 880, say = (one, two) => { x.fillStyle = css("black"); x.fillRect(0, 0, w, h); x.textAlign = "center"; x.textBaseline = "middle"; x.direction = T("rtl", "ltr"); x.fillStyle = css("paper"); let s = Math.round(Math.max(74 * k, 44)); do { x.font = `700 ${s}px ${FACE}`; s -= 4; } while (x.measureText(one).width > w * 0.9 && s > 24); x.fillText(one, w / 2, h * 0.445); x.fillStyle = css("lime"); x.font = `500 ${Math.round(Math.max(38 * k, 26))}px ${FACE}`; x.fillText(two, w / 2, h * 0.445 + Math.max(85 * k, 58)); t.needsUpdate = true; };
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; say(one, two); return Object.assign(new THREE.MeshBasicMaterial({ map: t, toneMapped: false }), { say });
}

export class Post {
  // Where this page is a guest (the owner's phone), its console stands in no frame of ours: a page there could have him touch what he does not see.
  // So a screen of it is a picture that says to touch it, and a touch opens the same thing in the console round the world, whose way back is here.
  static shut() { return false; }                                // whether that address may not stand in a frame here; main.js says
  static out(src) { if (!src || !Post.shut(src)) return false; window.top.location.href = src.replace("/?bare=1#", "/#"); return true; }
  constructor(mats, ground, { src, T, touch, calm, own = true, w = W, h: H1 = H, mid = MID, lift = 0, auto = true }) {
    const W = w, H = H1, MID = mid; Object.assign(this, { src, T, touch, calm, W, H, MID, lift, auto, at: AT, turn: TURN, y: 0, title: T("הקונסולה", "The console"), on: false, hand: false, tall: false, spin: 0, alive: false, frame: null, still: 0, quiet: 0, n: 0, was: "" }); const root = this.root = new THREE.Group(), h = new Heap(mats); root.position.set(AT[0], 0, AT[1]); root.rotation.y = TURN;
    if (own) { h.box("walnut", 0, 0.72, 0, 2.1, 0.055, 0.86); for (const s of [-0.86, 0.86]) { h.box("steel", s, 0.03, 0, 0.09, 0.69, 0.09); h.box("steel", s, 0, 0, 0.12, 0.035, 0.74); } h.box("steel", 0, 0.6, -0.1, 1.72, 0.06, 0.05);
    h.box("steel", 0, 0.775, -0.24, 0.52, 0.018, 0.3); h.box("steel", 0, 0.79, -0.26, 0.1, MID - 0.78, 0.05); h.box("black", 0, 0.776, 0.2, 0.46, 0.016, 0.15); h.box("black", 0.36, 0.776, 0.2, 0.065, 0.024, 0.105);      // a foot and its arm, keys, a mouse
    root.add(h.done()); ground.block(AT[0], AT[1], 2.1, 0.86, -1, 1.2, TURN); }
    const arm = this.arm = new THREE.Group(), body = new Heap(mats), R = 0.022; arm.position.set(0, MID, -0.18); body.box("black", 0, -H / 2 - R, -0.026, W + 2 * R, H + 2 * R, 0.04); body.box("steel", 0, -0.12, -0.056, 0.24, 0.24, 0.03); arm.add(body.done()); root.add(arm);
    const [c, x] = canvas(880, 550), t = this.face = new THREE.CanvasTexture(c); this.pen = x; this.say(this.title, src === null ? T("אין קונסולה בכתובת הזאת", "No console at this address") : T("נגיעה פותחת אותה", "Touch to open it")); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; this.dark = new THREE.MeshBasicMaterial({ map: t, toneMapped: false }); this.hole = new THREE.MeshBasicMaterial({ color: 0x000000, opacity: 0, transparent: false, blending: THREE.NoBlending, fog: false, toneMapped: false });
    this.glass = new THREE.Mesh(new THREE.PlaneGeometry(W, H), this.dark); this.glass.position.z = -0.0055 + 0.02; arm.add(this.glass);
    const name = own && sign([this.title], { w: 0.62, h: 0.13, px: 520, back: "olive", dir: T("rtl", "ltr") }); if (name) { name.position.set(0, 0.6, 0.436); root.add(name); }
    root.traverse((o) => { if (o.isMesh && o !== this.glass && o !== name) { o.castShadow = true; o.receiveShadow = true; } }); this.out = new THREE.Vector3(Math.sin(TURN), 0, Math.cos(TURN)); this.v = [0, 1, 2, 3].map(() => new THREE.Vector3());
    this.own = { glass: this.glass, dark: this.dark, w: W, h: H, out: this.out, x0: AT[0], z0: AT[1] }; this.page0 = src; this.seat = null; this.S = this.own; this.mats = mats; this.desk = null; this.leant = false; this.k = 0; this.sits = 0; this.deep = 0; this.into = this.went = this.goes = this.full = false; if (own) this.house(T);
  }
  // the desks' own: one screen and one slate, which go to the desk he sits at. They stand apart from the desk by the entrance, in the hall
  house(T) {
    const mats = this.mats, wait = T("נפתחת…", "Opening…"), name2 = T("הקונסולה", "The console"), one = (o, w, h) => { const g = new THREE.Group(), m = new THREE.Mesh(new THREE.PlaneGeometry(o.w, o.h), face(w, h, name2, wait, T)); m.position.set(0, o.y, o.z); g.add(m); g.visible = false; return { g, glass: m, dark: m.material, w: o.w, h: o.h, y: o.y, z: o.z, desk: true, x0: 0, z0: 0, d: null, mid: new THREE.Vector3(), out: new THREE.Vector3(0, 0, 1), q: new THREE.Quaternion() }; };
    this.board = one(BOARD, 880, 494); this.slate = one(SLATE, 480, 808); this.slate.tall = true; this.words = [name2, wait];
    const s = new Heap(mats); s.box("black", 0, SLATE.y - SLATE.h / 2 - 0.012, SLATE.z - 0.011, SLATE.w + 0.024, SLATE.h + 0.024, 0.018); this.slate.g.add(s.done()); const f = new Heap(mats); f.box("steel", 0, 0.756, SLATE.z - 0.03, 0.2, 0.012, 0.13); this.slate.g.add(this.foot = f.done()); const b = new Heap(mats); b.box("black", 0, BOARD.y, BOARD.z - 0.011, BOARD.w + 0.03, BOARD.h + 0.03, 0.018); this.board.g.add(this.back = b.done()); this.desks = new THREE.Group(); this.desks.add(this.board.g, this.slate.g);
  }
  // ── a desk of the house: he sits down at one (null: he got up), and a moment later leans towards its screen
  lend(d) {
    if (this.src === null || d === this.seat || (Post.shut(this.src) && !(d || this.desk || AIR).pair)) return; const back = this.seat === undefined; this.seat = d; if (!d && this.desk === AIR) return; if (this.desk && this.desk.pair) for (const S of this.desk.pair) S.rest(); this.desk = d; this.sits = back ? 9 : 0; if (!d) { this.lean(false); return; } this.leant = false; this.k = 0; if (this.page0 !== this.src) this.turn0(this.src, this.words[0]);
    for (const S of d.pair || [this.board, this.slate]) { this.set(S, d, S.mid0 || P.set(d.x, S.y, d.z + S.z), S.q0 || new THREE.Quaternion()); if (S.rest) S.rest(true); if (S === this.S) this.lit(S); } this.was = "-"; this.bring();
  }
  // a screen goes to its place: its middle and its turn
  set(S, d, mid, q) { S.d = d; S.mid.copy(mid); S.q.copy(q); S.out.set(0, 0, 1).applyQuaternion(q); S.x0 = mid.x; S.z0 = mid.z; S.g.quaternion.copy(q); S.g.position.set(0, -S.y, -S.z).applyQuaternion(q).add(mid); S.g.updateMatrixWorld(true); this.foot.visible = !!d; this.back.visible = !d; }
  // another page: the one there was is given back
  turn0(src, title) { this.leave(); this.page0 = src; this.title = title; for (const S of [this.board, this.slate]) S.dark.say(title, this.words[1]); }
  // ── a page of its own, before him wherever he is: in the air, and turned to him
  show(src, title, cam, at = cam.position) {
    if (this.src === null || Post.out(src)) return; this.lean(false); this.turn0(src, title); this.desk = AIR; for (const S of [this.board, this.slate]) this.set(S, null, P.set(0, 0, -stand(S.w, S.h, cam.fov, cam.aspect)).applyQuaternion(cam.quaternion).add(cam.position), cam.quaternion); this.k = 1; this.was = "-"; this.from0 = [at.x, at.z]; this.lean(true);
  }
  lean(yes) { this.leant = !!yes && !!this.desk; this.sits = 9; this.into = this.leant && !!this.desk.pair; this.went = false; if (this.leant) return this.bring(); this.under(false); if (this.desk === AIR) { this.desk = null; this.k = 0; this.seat = undefined; this.onto(this.own); this.turn0(this.src, this.words[0]); return; } if (this.frame && document.activeElement === this.frame) this.frame.blur(); }
  // which screen the page is on now
  onto(S) { if (this.S === S) return; this.S.glass.material = this.S.dark; if (this.S.g && !this.S.stays) this.S.g.visible = false; if (this.S.rest) this.S.rest(!!(this.desk && this.desk.pair)); this.S = S; this.was = "-"; if (S.g) S.g.visible = true; this.lit(S); }
  lit(S) { if (!S.rest) return; if (Post.shut(this.src)) S.rest(); else S.dark.say(...this.words); }      // one of his own two: it says that its page is coming, and the other is dark meanwhile
  // a screen of the shape of his picture: on his desk stands what he holds
  shape(S, aspect) { const wide = S.h * aspect; if (Math.abs(wide - S.w) < 1e-4) return; S.w = wide; S.glass.scale.x = wide / S.w0; S.body.scale.x = (wide + 2 * S.rim) / (S.w0 + 2 * S.rim); S.g.updateMatrixWorld(true); this.was = "-"; }
  // his eyes, on their way to the screen and back; the last word on where the picture is taken from
  lay(cam, dt, at = cam.position) {      // at: where he himself stands, whatever he is seen from
    const to = this.leant ? 1 : 0, S = this.S, slow = S.fit && !to ? 0.6 : 1; if (this.k !== to) this.k = this.calm ? to : to > this.k ? Math.min(to, this.k + dt * LEAN) : Math.max(to, this.k - dt * LEAN * slow); if (!this.k || !S.desk) { this.deep = 0; return; } const e = this.k * this.k * (3 - 2 * this.k);
    const all = this.into && S.fit && this.k === 1 && (this.alive || Post.shut(this.src)) ? 1 : 0; if (this.deep !== all) this.deep = this.calm ? all : all ? Math.min(1, this.deep + dt * DIVE) : Math.max(0, this.deep - dt * DIVE);      // on into the screen, once its page is there: from where all of it is seen, to where it is all he sees
    const off = stand(S.w, S.h, cam.fov, cam.aspect), D = this.deep * this.deep * (3 - 2 * this.deep); P.copy(S.out).multiplyScalar(off + (S.h / (2 * Math.tan(cam.fov * Math.PI / 360)) - off) * D).add(S.mid);
    if (this.desk === AIR ? Math.hypot(at.x - this.from0[0], at.z - this.from0[1]) > 0.7 : cam.position.distanceTo(P) > AWAY) { this.k = 0; if (this.desk === AIR) this.lean(false); return; }      // he walked on, or was taken elsewhere
    cam.position.lerp(P, e); cam.quaternion.slerp(S.q, e);
  }
  // what its glass says while no page is on it
  say(name, words, up = false) {      // up: the screen stands on its side, and what is written on it stands straight
    this.told = name + words + up; this.up = up; const x = this.pen; x.fillStyle = css("black"); x.fillRect(0, 0, 880, 550); x.save(); x.translate(440, 275); if (up) x.rotate(Math.PI / 2); x.textAlign = "center"; x.textBaseline = "middle"; x.direction = this.T("rtl", "ltr"); x.fillStyle = css("paper");
    let s = 74; do { x.font = `700 ${s}px ${FACE}`; s -= 4; } while (x.measureText(name).width > (up ? 490 : 800) && s > 24); x.fillText(name, 0, -30); x.fillStyle = css("lime"); x.font = `500 38px ${FACE}`; x.fillText(words, 0, 55); x.restore(); this.face.needsUpdate = true;
  }
  // set down on another desk: what stood on it is given back first
  move(at, turn, { y = 0, src, title, words }) { this.leave(); Object.assign(this, { at, turn, y, src, title, spin: 0, still: 0 }); this.out.set(Math.sin(turn), 0, Math.cos(turn)); this.page0 = src; this.own.x0 = at[0]; this.own.z0 = at[1]; this.root.position.set(at[0], y, at[1]); this.root.rotation.y = turn; this.arm.rotation.z = 0; this.arm.position.y = this.MID; this.root.updateMatrixWorld(true); this.say(title, words); }
  // where one stands before it, for the picture he has now: a tall one has the screen turned to stand
  place(cam, at = this.at, turn = this.turn, y = this.y) {
    const tall = cam.aspect < 0.85, [w, h] = tall ? [this.H, this.W] : [this.W, this.H], z = stand(w, h, cam.fov, cam.aspect) - 0.165;
    const out = { x: Math.sin(turn), z: Math.cos(turn) }, mid = this.MID + (tall ? this.lift : 0), low = y + Math.min(0, mid - 1.62); return { at: [at[0] + out.x * z, low, at[1] + out.z * z], look: [at[0] - out.x, y + mid, at[1] - out.z] };      // a low screen: he sits down to it, so his eyes are at its middle
  }
  // the page's own size: as many points as it takes on his picture when he stands before it, so that a letter there is a letter
  page(cam, high, tall, S = this.own) { const [w, h] = tall && !S.desk ? [S.h, S.w] : [S.w, S.h], least = S.desk && this.touch ? 720 : 1180, most = high * h / (2 * Math.tan(cam.fov * Math.PI / 360) * stand(w, h, cam.fov, cam.aspect)), wide = most * w / h, k = Math.max(1, (tall ? 340 : least) / wide); return [Math.round(wide * k), Math.round(most * k)]; }
  sit(yes) { if (this.on === yes) return; this.on = yes; if (yes) { this.lean(false); this.desk = null; this.k = 0; if (this.page0 !== this.src) this.turn0(this.src, this.words[0]); this.onto(this.own); this.bring(); } else { this.tall = false; this.under(false); if (this.frame && document.activeElement === this.frame) this.frame.blur(); } }
  under(hand) { if (this.hand !== hand) { this.hand = hand; document.body.classList.toggle("at-post", hand); if (this.frame) { this.frame.inert = !hand; this.frame.className = hand ? "held" : ""; } } }      // it lies above the picture only while somebody stands at the desk
  bring() {
    if (this.frame || this.src === null) return; if (Post.shut(this.page0)) { const s = this.T("נגיעה פותחת במסך מלא", "Touch to open it full screen"); if (this.told !== this.title + s + this.tall) this.say(this.title, s, this.tall); return; } const f = this.frame = document.createElement("iframe"); f.id = "post"; f.title = this.title; f.setAttribute("allow", "clipboard-write; fullscreen"); f.style.visibility = "hidden"; f.inert = !this.hand; f.className = this.hand ? "held" : "";
    f.onload = () => { setTimeout(() => { if (this.frame === f) this.alive = true; }, 700); }; f.src = this.page0; document.body.prepend(f);
  }
  leave() { if (!this.frame) return; this.frame.remove(); this.frame = null; this.alive = false; this.was = ""; this.S.glass.material = this.S.dark; }
  hit(ray) { const h = ray.intersectObject(this.glass, false)[0]; return h ? h.distance : 1e9; }
  mine(ray) { return !!this.desk && !this.leant && !!this.S.desk && ray.intersectObject(this.S.glass, false).length > 0; }      // the screen he sits before, touched: he leans back to it
  rests() { return this.hand && this.quiet > 20 && this.n % (this.full ? 60 : 4) > 0; }      // nothing moves but the page: the world behind it is drawn less often
  // every picture: brought or given back, turned on its arm, and the page bent to where its corners are now
  tick(dt, cam, w, h, here, free) {      // here: the hall is drawn and he is in it · free: he walks, and does not fly
    this.n++; const tall = this.hand && this.S.desk && w === this.wide ? !!this.S.tall : cam.aspect < 0.85; this.wide = w;      // the keys of a phone take half its height: the page he writes in stays where it is
    if (!here || !free) { this.k = this.deep = 0; if (this.leant) this.lean(false); } if (this.desk) { this.onto((this.desk.pair || [this.board, this.slate])[tall ? 1 : 0]); if (this.S.fit) this.shape(this.S, w / h); if (here && free && !this.busy && this.sits < 1 && (this.sits += dt) >= 1) this.lean(true); } this.under((this.on || (this.leant && this.k === 1)) && here && free);
    const goes = this.leant && !!this.S.fit; if (this.goes !== goes) { this.goes = goes; document.body.classList.toggle("in-page", goes); } const full = goes && this.deep === 1; if (this.full !== full) { this.full = full; document.body.classList.toggle("all-page", full); }
    if (this.full && !this.went && Post.shut(this.src)) { this.went = true; setTimeout(() => { if (this.went) this.lean(false); }, 1500); try { Post.out(this.src); } catch (e) { console.warn("console:", e.message); } }      // its console stands round this page: he is taken there, and the desk is as it was when he comes back. A browser that lets nobody be taken without a touch leaves him before the telephone, which says to touch it
    if ((this.on || this.up) && Post.shut(this.page0)) this.bring();     // no page will come: what is written there turns with the screen
    const to = this.tall ? 1 : 0; if (this.spin !== to) { const step = this.calm ? 1 : dt * 2.4; this.spin = to > this.spin ? Math.min(to, this.spin + step) : Math.max(to, this.spin - step); const k = this.spin; const e = k * k * (3 - 2 * k); this.arm.rotation.z = Math.PI / 2 * e; this.arm.position.y = this.MID + this.lift * e; this.arm.updateMatrixWorld(true); }
    const from = (S) => { const dx = cam.position.x - S.x0, dz = cam.position.z - S.z0, far = Math.hypot(dx, dz), off = S === this.own ? Math.abs(cam.position.y - this.y) : 0; return { far, off, before: here && off < 6 && dx * S.out.x + dz * S.out.z + (S.mid ? (cam.position.y - S.mid.y) * S.out.y : 0) > (S.fit ? 0.02 : 0.1), turned: -(dx * cam.matrixWorld.elements[8] + dz * cam.matrixWorld.elements[10]) / Math.max(0.1, far) }; };
    const O = from(this.own); if (this.auto && free && !this.desk && O.before && O.turned < -0.7 && O.far < NEAR[this.touch ? "touch" : "mouse"]) { this.still += dt; if (this.still > 1) { this.onto(this.own); this.bring(); } } else this.still = 0;
    if (this.S.desk && !this.desk && !this.k && (from(this.S).far > GONE || (this.S.d && this.S.d.who))) this.onto(this.own);      // he went off, or somebody else sat down there: the screen is his
    const { far, off, before } = from(this.S); if ((far > FAR || off > 40) && !this.on && !this.desk) this.leave();
    const f = this.frame; if (!f) return; let how = null; if (!this.hand && document.activeElement === f) f.blur();      // from afar it is a picture: the keys stay the walker's
    if (this.alive && before && far < FAR) {
      const S = this.S, k = !S.desk && this.spin > 0.5, a = S.w / 2, b = S.h / 2, C = k ? [[a, b], [a, -b], [-a, -b], [-a, b]].map(([p, q]) => [p, q]) : [[-a, b], [a, b], [a, -b], [-a, -b]]; let ok = true; S.glass.updateWorldMatrix(true, false);      // turned a quarter, its long side stands: the corner that is now left and top comes first
      const P = this.v.map((v, i) => { v.set(C[i][0], C[i][1], 0).applyMatrix4(S.glass.matrixWorld).applyMatrix4(cam.matrixWorldInverse); if (v.z > -cam.near) ok = false; v.applyMatrix4(cam.projectionMatrix); return [(v.x + 1) / 2 * w, (1 - v.y) / 2 * h]; });
      if (ok && P.some((p) => p[0] > 0) && P.some((p) => p[0] < w) && P.some((p) => p[1] > 0) && P.some((p) => p[1] < h)) {
        const [wide, high] = S.fit ? [w, h] : this.page(cam, h, S.desk ? !!S.tall : k, S); if (f.wide !== wide || f.high !== high) { Object.assign(f, { wide, high }); f.style.width = wide + "px"; f.style.height = high + "px"; } how = this.full && S.fit && this.k === 1 ? "none" : bend(wide, high, P);
      }
    }
    const seen = !!how && (this.S.desk || this.spin === 0 || this.spin === 1); this.S.glass.material = seen ? this.hole : this.S.dark; this.quiet = seen && how === this.was ? this.quiet + 1 : 0; if ((seen ? how : "") !== this.was) { this.was = seen ? how : ""; f.style.visibility = seen ? "visible" : "hidden"; if (seen) f.style.transform = how; }
  }
}
