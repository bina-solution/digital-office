/* sound.js — what is heard in the world (DGO-4581), made on the phone, no file is brought. Off until a person asks for it, and
   true like the rest: keys are heard beside whoever types now, the café murmurs as loud as there are guests in it, a step sounds
   like what is under the foot, and the wind blows where the island ends. */
export class Sound {
  constructor(a) { this.a = a; this.on = false; this.walked = 0; this.at = null; this.next = 0; }        // a: made inside the touch that asked for it, or a telephone keeps it silent
  start() {
    if (!this.out) {
      const a = this.a, out = this.out = a.createGain(), last = a.createDynamicsCompressor(); out.connect(last); last.connect(a.destination); out.gain.value = 0;
      const n = a.sampleRate * 4, b = this.noise = a.createBuffer(1, n, a.sampleRate), d = b.getChannelData(0); let k = 0; for (let i = 0; i < n; i++) { const w = Math.random() * 2 - 1; k = 0.985 * k + 0.015 * w; d[i] = w * 0.5 + k * 3; }
      for (let i = 0; i < 4000; i++) d[i] = d[i] * (i / 4000) + d[n - 4000 + i] * (1 - i / 4000);        // the loop ends 4000 before the end, and the beginning goes on from there: no click
      this.wind = this.bed("bandpass", 420, 0.7); this.air = this.bed("lowpass", 240, 0.4); this.talk = this.bed("bandpass", 520, 1.4); this.talk2 = this.bed("bandpass", 1150, 2.2);
    }
    this.a.resume(); this.on = true; this.out.gain.setTargetAtTime(2.4, this.a.currentTime, 0.4);
  }
  stop() { this.on = false; if (this.a) { this.out.gain.setTargetAtTime(0, this.a.currentTime, 0.15); setTimeout(() => { if (!this.on) this.a.suspend(); }, 900); } }
  hush(quiet) { if (this.a && this.on) quiet ? this.a.suspend() : this.a.resume(); }                     // the page is not looked at
  bed(type, f, q) { const s = this.a.createBufferSource(), k = this.a.createBiquadFilter(), g = this.a.createGain(); s.buffer = this.noise; s.loop = true; s.loopEnd = (this.noise.length - 4000) / this.a.sampleRate; k.type = type; k.frequency.value = f; k.Q.value = q; g.gain.value = 0; s.connect(k).connect(g).connect(this.out); s.start(0, Math.random() * 3); return { k, g }; }
  hit(f, q, long, loud, pan = 0, type = "bandpass") {        // one short knock of noise
    const a = this.a, t = a.currentTime, s = a.createBufferSource(), k = a.createBiquadFilter(), g = a.createGain(), p = a.createStereoPanner ? a.createStereoPanner() : null; s.buffer = this.noise; k.type = type; k.frequency.value = f; k.Q.value = q;
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(loud, t + 0.004); g.gain.exponentialRampToValueAtTime(0.0001, t + long); s.connect(k).connect(g); if (p) { p.pan.value = Math.max(-0.9, Math.min(0.9, pan)); g.connect(p).connect(this.out); } else g.connect(this.out); s.start(t, Math.random() * 3.5, long + 0.05);
  }
  step(under) {
    const r = 0.88 + Math.random() * 0.24;
    if (under === "grass") { this.hit(1900 * r, 0.6, 0.16, 0.3); this.hit(420 * r, 0.7, 0.12, 0.4); }
    else if (under === "stone") { this.hit(1500 * r, 0.9, 0.06, 0.6); this.hit(260 * r, 1, 0.13, 1.3, 0, "lowpass"); }
    else { this.hit(900 * r, 1.1, 0.07, 0.6); this.hit(220 * r, 1, 0.17, 1.6, 0, "lowpass"); }                        // a sealed floor, in a high room
  }
  // me: where I stand · eye: which way I look · under, inside: of the place · typists: [[x, z], …] · guests: how many sit in the café, and where it is
  tick(me, eye, { walks, under, inside, typists, guests, cafe, edge }) {
    if (!this.on || this.a.state !== "running") return; const t = this.a.currentTime, set = (b, v, s = 0.6) => b.g.gain.setTargetAtTime(v, t, s);
    if (this.at && walks) { const d = Math.hypot(me.x - this.at.x, me.z - this.at.z); if (d < 2) { this.walked += d; if (this.walked > 0.78) { this.walked = 0; this.step(under); } } } this.at = { x: me.x, z: me.z };
    const gust = 0.7 + 0.3 * Math.sin(t * 0.37) * Math.sin(t * 0.13 + 2); set(this.wind, inside ? 0.01 : (0.08 + 0.5 * edge) * gust); this.wind.k.frequency.setTargetAtTime(300 + 380 * edge * gust, t, 0.8); set(this.air, inside ? 0.05 : 0.02);
    const near = guests ? Math.min(1, 9 / Math.max(3, Math.hypot(me.x - cafe[0], me.z - cafe[1]))) * Math.min(1, 0.25 + guests / 12) : 0, sway = 0.75 + 0.25 * Math.sin(t * 1.7) * Math.sin(t * 2.9); set(this.talk, 0.32 * near * sway, 0.2); set(this.talk2, 0.2 * near * (1.5 - sway), 0.2);
    if (t > this.next && typists.length) {
      let who = null, by = 11; for (const p of typists) { const d = Math.hypot(p[0] - me.x, p[1] - me.z); if (d < by && Math.random() < 0.75) { by = d; who = p; } }
      if (who) { const a = Math.atan2(who[0] - me.x, who[1] - me.z) - eye; this.hit(2600 + Math.random() * 1500, 2.4, 0.03, 0.55 / Math.max(1.2, by * 0.7), Math.sin(a) * 0.8); }
      this.next = t + (Math.random() < 0.12 ? 0.5 + Math.random() : 0.07 + Math.random() * 0.13);
    }
  }
}
