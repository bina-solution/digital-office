// page/media.js — what a page plays is handed on as it came: no picture of it is taken and nothing is coded again.
//
// It runs before agent.js, in the page and in the frames inside it (server.mjs wraps both). A player gives the browser its film in pieces
// (MediaSource); each piece goes out by the same channel as the page, and the viewer's own machine plays it. A film
// with an address of its own is named, and the server fetches it for the viewer (`film.mjs`).
// Out goes ["m", film, what, …] for a piece, and ["p", [state, …]] for what every player is doing.
const MEDIA = (() => {
  if (!globalThis.HTMLMediaElement) return;
  // In a frame of another site the way out comes a moment after the page (browser.mjs, `#attached`): what is said until then waits.
  let out = globalThis[BIND], way = out, waiting = [], size = 0;
  const text = JSON.stringify, now = performance.now.bind(performance), soon = globalThis.setTimeout.bind(globalThis);
  if (!out) Object.defineProperty(globalThis, BIND, { set(f) { if (!way && typeof f === "function") way = f; } });
  // it works only once the browser is done giving it, and a timer set from there never comes: what waited goes with the next word
  const flow = () => { if (out || !way) return; out = way; for (const l of waiting) out(l); waiting = null; };
  const say = (...a) => { try { flow(); const l = text(a); if (out) out(l); else if ((size += l.length) < 4e7) waiting.push(l); } catch { /* the channel closed with its page */ } };
  const name = () => Math.random().toString(36).slice(2, 12);

  // ── what may be played: what the DGO's browser AND the viewer's can ──
  const FAMILY = [[/^avc[13]/, "avc1"], [/^(hev1|hvc1)/, "hvc1"], [/^vp0?9/, "vp9"], [/^vp0?8/, "vp8"], [/^av01/, "av1"], [/^mp4a\.(69|6b)/i, "mp3"], [/^mp4a/, "aac"], [/^opus/i, "opus"], [/^vorbis/, "vorbis"], [/^flac/i, "flac"], [/^mp3/, "mp3"]];
  const suits = (type) => {
    const can = globalThis[CAN];
    if (!Array.isArray(can) || typeof type !== "string") return true;
    const box = (/^\s*(?:video|audio)\/([\w-]+)/i.exec(type) || [])[1];
    const list = ((/codecs\s*=\s*"?([^";]+)/i.exec(type) || [])[1] || "").split(",").map((c) => c.trim()).filter(Boolean);
    return !box || !can.some((c) => c.startsWith(`${box.toLowerCase()}:`)) && !/^(mp4|webm|ogg|mpeg)$/i.test(box) || list.every((c) => { const f = FAMILY.find(([r]) => r.test(c)); return can.includes(`${box.toLowerCase()}:${f ? f[1] : c}`); });
  };
  // A function of the page's own is stood before by one that does the same and tells of it. A Proxy keeps its name, its
  // length and its «[native code]»: a page that looks sees what it always saw.
  const run = Reflect.apply;
  const over = (on, key, apply) => {
    const d = on && Object.getOwnPropertyDescriptor(on, key);
    if (d && typeof d.value === "function") Object.defineProperty(on, key, { ...d, value: new Proxy(d.value, { apply }) });
    else if (d && d.set) Object.defineProperty(on, key, { ...d, set: new Proxy(d.set, { apply }) });
  };
  const after = (on, key, tell) => over(on, key, (own, self, a) => { const r = run(own, self, a); try { tell(self, a, r); } catch { /* the page has what it asked for all the same */ } return r; });

  const Source = globalThis.MediaSource, Buffer = globalThis.SourceBuffer;
  over(HTMLMediaElement.prototype, "canPlayType", (own, self, a) => (suits(a[0]) ? run(own, self, a) : ""));
  if (Source) {
    over(Source, "isTypeSupported", (own, self, a) => run(own, self, a) && suits(a[0]));
    // a film made in a worker would not pass here: the page is told to make it itself, as in a browser without that
    try { delete Source.canConstructInDedicatedWorker; delete Source.prototype.handle; } catch { /* then it is a picture */ }
  }
  if (globalThis.MediaCapabilities) over(MediaCapabilities.prototype, "decodingInfo", (own, self, a) => {
    const [c] = a, r = run(own, self, a);
    return suits(c?.video?.contentType) && suits(c?.audio?.contentType) ? r : r.then((r) => ({ ...r, supported: false, smooth: false, powerEfficient: false }));
  });

  // ── the pieces ──
  const films = new WeakMap(), buffers = new WeakMap(), whole = new Map(), given = new Map();
  const film = (ms) => { let f = films.get(ms); if (!f) films.set(ms, f = { id: name(), n: 0 }); return f; };
  const bytes = (d) => (ArrayBuffer.isView(d) ? new Uint8Array(d.buffer, d.byteOffset, d.byteLength) : new Uint8Array(d));
  const base = Uint8Array.prototype.toBase64;
  if (Source && Buffer && base) {
    after(URL, "createObjectURL", (_, [o], url) => {
      if (o instanceof Source) { say("m", film(o).id, "url", url); return; }
      // a voice note, a film the page has whole: it goes out only if it is played
      if (o instanceof Blob && o.size < 16e6 && /^$|^(audio|video)\//.test(o.type)) { whole.set(url, o); if (whole.size > 20) whole.delete(whole.keys().next().value); }
    });
    after(Source.prototype, "addSourceBuffer", (ms, [type], sb) => { const f = film(ms); buffers.set(sb, [f.id, f.n]); say("m", f.id, "add", f.n++, String(type)); });
    after(Source.prototype, "duration", (ms, [v]) => say("m", film(ms).id, "long", v));
    after(Source.prototype, "endOfStream", (ms) => say("m", film(ms).id, "end"));
    const tell = (what, some) => (sb, a) => { const b = buffers.get(sb); if (b) say("m", b[0], what, b[1], ...some(sb, a)); };
    // where the piece goes is read before it is taken: in «sequence» mode taking it moves the place
    over(Buffer.prototype, "appendBuffer", (own, self, a) => {
      let b, at; try { b = buffers.get(self); at = b && [self.timestampOffset, self.appendWindowStart, self.appendWindowEnd, self.mode]; } catch { /* the browser says what is wrong with it */ }
      const r = run(own, self, a);
      if (b) try { say("m", b[0], "put", b[1], at, base.call(bytes(a[0]))); } catch { /* the page's film goes on */ }
      return r;
    });
    after(Buffer.prototype, "remove", tell("cut", (_, [a, z]) => [a, z]));
    after(Buffer.prototype, "abort", tell("stop", () => []));
    after(Buffer.prototype, "changeType", tell("type", (_, [type]) => [String(type)]));
  }

  // The name a film is told by: its address, or one made for what the page holds whole, which goes out once.
  const told = (src) => {
    if (/^https?:/.test(src)) return src.slice(0, 4000);
    if (!whole.has(src) && !src.startsWith("data:")) return src.slice(0, 300);
    let as = given.get(src);
    if (!as) {
      const id = name(); given.set(src, as = `blob:whole-${id}`); if (given.size > 20) given.delete(given.keys().next().value);
      (async () => {
        const o = whole.get(src), data = o ? null : /^data:((?:audio|video)\/[^;,]*)[^,]*;base64,(.*)$/is.exec(src);
        if (o) say("m", id, "url", as), say("m", id, "file", o.type || "", null, base.call(new Uint8Array(await o.arrayBuffer())));
        else if (data && data[2].length < 2e7) say("m", id, "url", as), say("m", id, "file", data[1], null, data[2]);
      })().catch(() => {});
    }
    return as;
  };

  // ── what every player is doing ──
  let above = window.top === window; if (!above) try { above = window.top[HANDLE].media; } catch { /* another site's page is around this one */ }
  const players = new Map(), known = new WeakMap(), me = name();
  let count = 0;
  const meet = (el) => {
    if (known.has(el)) return;
    const p = { key: me + ++count, el: new WeakRef(el), said: "", at: 0, ct: 0, jumps: 0 };
    known.set(el, p); players.set(p.key, p);
    for (const e of ["play", "pause", "ended", "volumechange", "ratechange", "loadedmetadata", "emptied"]) el.addEventListener(e, due);
    el.addEventListener("seeking", () => { p.jumps++; due(); });
  };
  after(HTMLMediaElement.prototype, "play", (el) => { meet(el); due(); });      // `new Audio()` is on no page, and it is heard
  const num = (el) => { try { return window.top[HANDLE].id(el); } catch { return -1; } };
  let waits = false;
  function due() { if (waits) return; waits = true; soon(() => { waits = false; look(); }, 30); }
  function look() {
    for (const el of document.querySelectorAll("video,audio")) meet(el);
    const list = [];
    for (const [key, p] of players) {
      const el = p.el.deref();
      if (!el) { players.delete(key); if (p.said) list.push([key, 0]); continue; }
      const id = el.isConnected ? num(el) : -1, src = el.srcObject ? "" : told(el.currentSrc || "");
      if (!src && !p.said) continue;
      const r = above || !el.isConnected ? { left: 0, top: 0, width: 0, height: 0 } : el.getBoundingClientRect();      // its place matters only inside another site's frame
      const said = text([id, el.tagName === "VIDEO" ? 1 : 0, src, el.paused || el.ended ? 1 : 0, el.playbackRate, el.volume, el.muted ? 1 : 0, el.controls ? 1 : 0, p.jumps, el.loop ? 1 : 0, [r.left, r.top, r.width, r.height].map(Math.round)]);
      // the time goes by itself; it is told when it is not where it should be by now, and every few seconds
      const t = now(), should = p.ct + (el.paused ? 0 : (t - p.at) / 1000 * el.playbackRate);
      if (said === p.said && (el.paused ? el.currentTime === p.ct : Math.abs(el.currentTime - should) < 0.4 && t - p.at < 4000)) continue;
      Object.assign(p, { said, at: t, ct: el.currentTime });
      list.push([key, el.currentTime, ...JSON.parse(said)]);
    }
    if (list.length) say("p", list);
  }
  globalThis.setInterval(() => { flow(); look(); }, 300);
  // from the viewer: its own controls, or a page that has only just come to be seen
  const kin = [];                    // the players of this site's own frames inside this one
  const act = (key, what, v) => {
    const el = players.get(key)?.el.deref(); if (!el) return void kin.forEach((k) => k.act(key, what, v));
    if (what === "play") el.play().catch(() => {}); else if (what === "pause") el.pause(); else if (what === "seek" && Number.isFinite(v)) el.currentTime = v;
  };
  const media = { act, kin, get open() { return Boolean(way); }, again() { for (const p of players.values()) p.said = p.said && " "; look(); for (const k of kin) k.again(); } };
  if (above && above !== true) { above.kin.push(media); globalThis.addEventListener("pagehide", () => { above.kin.splice(above.kin.indexOf(media), 1); }); globalThis.addEventListener("pageshow", (e) => { if (e.persisted) above.kin.push(media); }); } else if (!above) Object.defineProperty(globalThis, HANDLE, { value: { media }, enumerable: false });
  return media;
})();
