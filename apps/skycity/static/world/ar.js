/* ar.js — the DGO in a real place: on a table, on a shelf, or as large as life round whoever holds the phone (msg 9039).

   The building is never made small: the visitor is made large. The camera stands in a rig that is K times the size of a
   person, so the same world, its people and their live steps are what is seen — one world, no second model of it. */
import * as THREE from "three";

export const SIZES = [300, 150, 60, 1];                     // one metre of the room is this many of the world: a shelf, a table, a floor, life size

export async function able() { try { return !!navigator.xr && await navigator.xr.isSessionSupported("immersive-ar"); } catch { return false; } }   // a frame that was not allowed says no

export class Room {
  constructor({ gl, scene, cam, onStart, onEnd, onPlaced }) {
    Object.assign(this, { gl, scene, cam, onStart, onEnd, onPlaced, size: 1, placed: false, on: false, hit: new THREE.Vector3(), yaw: 0 });
    this.rig = new THREE.Group(); const ring = new THREE.Mesh(new THREE.RingGeometry(0.09, 0.115, 40).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: "white", side: THREE.DoubleSide, depthTest: false })); ring.renderOrder = 9; ring.visible = false; this.ring = ring; this.rig.add(ring);
  }
  async enter(overlay, more = {}) {
    const s = await navigator.xr.requestSession("immersive-ar", { requiredFeatures: ["hit-test"], optionalFeatures: ["dom-overlay"], domOverlay: { root: overlay }, ...more }); this.session = s;
    this.was = { near: this.cam.near, far: this.cam.far }; this.cam.near = 0.03; this.cam.far = 80; this.placed = false; this.on = true; this.size = 1;
    s.addEventListener("end", () => { this.on = false; this.hits = null; this.gl.xr.enabled = false; this.ring.visible = false; this.scene.add(this.cam); this.scene.remove(this.rig); this.rig.scale.setScalar(1); this.rig.position.set(0, 0, 0); this.rig.rotation.set(0, 0, 0); Object.assign(this.cam, this.was); this.cam.scale.set(1, 1, 1); if (this.over) this.over(); this.onEnd(); });
    s.addEventListener("select", () => this.place()); overlay.addEventListener("beforexrselect", (e) => { if (e.target.closest("button")) e.preventDefault(); });
    this.scene.add(this.rig); this.rig.add(this.cam); this.gl.xr.enabled = true; this.gl.xr.setReferenceSpaceType("local"); await this.gl.xr.setSession(s); this.onStart();
    this.hits = await s.requestHitTestSource({ space: await s.requestReferenceSpace("viewer") });
  }
  leave() { if (this.session) this.session.end().catch(() => {}); }
  tick(frame) {                                             // where the phone sees a surface, the ring lies on it
    if (!this.on || !frame || !this.hits) return; const r = frame.getHitTestResults(this.hits)[0], space = this.gl.xr.getReferenceSpace(), p = r && r.getPose(space); this.seen = !!p; this.ring.visible = !!p && !this.placed; if (!p) return;
    const { x, y, z } = p.transform.position; this.found = new THREE.Vector3(x, y, z); this.ring.position.copy(this.found);
    const eye = frame.getViewerPose(space); if (eye) { const e = eye.transform.position; this.eyeAt = [e.x, e.y, e.z]; this.facing = Math.atan2(e.x - x, e.z - z); }
  }
  place() { if (!this.found || !this.seen) return; this.hit.copy(this.found); this.yaw = this.facing || 0; this.placed = true; this.set(); this.onPlaced(true); }
  resize(by) { this.size = Math.max(0, Math.min(SIZES.length - 1, this.size + by)); this.set(); return this.size; }
  set() {                                                   // the spot of the world that lies on the spot of the room, its front to whoever looks
    if (!this.placed) return; const K = SIZES[this.size], spot = K === 1 ? [-6, 0, 12] : [-6, K > 100 ? -0.4 : 0, 6]; this.rig.scale.setScalar(K); this.rig.rotation.set(0, -this.yaw, 0);
    this.rig.position.set(...spot).sub(this.hit.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), -this.yaw).multiplyScalar(K)); this.rig.updateMatrixWorld(true);
  }
}
