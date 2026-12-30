// media.js — the films of the page, played by this machine from what the DGO's browser was given (page/media.js).
//
// A player there and a player here: this one goes where that one is. What cannot be played here stays a picture.
window.dgoMedia = ({ node, swap, base, tab, say, quiet, pictured }) => {
  const Source = window.ManagedMediaSource || window.MediaSource;
  const PROBE = { mp4: { avc1: "avc1.4d401f", hvc1: "hvc1.1.6.L93.B0", vp9: "vp09.00.31.08", av1: "av01.0.05M.08", aac: "mp4a.40.2", opus: "opus", flac: "flac", mp3: "mp4a.69" }, webm: { vp9: "vp9", vp8: "vp8", av1: "av01.0.05M.08", opus: "opus", vorbis: "vorbis" }, mpeg: { mp3: "" } };
  const can = Source ? Object.entries(PROBE).flatMap(([box, all]) => Object.entries(all).filter(([, c]) => { try { return Source.isTypeSupported(c ? `video/${box}; codecs="${c}"` : `audio/${box}`); } catch { return false; } }).map(([f]) => `${box}:${f}`)).concat(["opus", "vorbis", "flac"].filter((c) => document.createElement("audio").canPlayType(`audio/ogg; codecs="${c}"`)).map((c) => `ogg:${c}`)).join(" ") : "";

  const states = new Map();          // a player's name there → what it is doing, and what plays it here
  const plays = new WeakMap();       // an element here → the player there it stands for now
  const made = new WeakSet();        // the elements that are this file's own, and go when it is done with them
  const loose = document.createElement("div"); loose.hidden = true; document.body.append(loose);
  let muted = false;                 // this browser lets nothing be heard before a touch
  const touched = () => { if (!muted) return; muted = false; quiet(false); for (const s of states.values()) if (s.el && s.hushed) { s.hushed = false; s.el.muted = Boolean(s.muted); if (!s.paused) s.el.play().catch(() => {}); } };

  // ── the pieces, into a player here ──
  function pour(s, el, url) {
    const ms = new Source(), bufs = [], stop = new AbortController();
    const mine = URL.createObjectURL(ms);
    el.disableRemotePlayback = true;                 // an iPhone gives a film in pieces to nobody who may send it elsewhere
    el.src = mine;
    const free = (b) => (b.updating ? new Promise((r) => b.addEventListener("updateend", r, { once: true })) : null);
    const cut = async (b, a, z) => { if (z > a) { b.remove(a, z); await free(b); } };
    async function one([, what, ...a], body) {
      if (ms.readyState === "closed") throw new Error("closed");
      if (what === "add") { bufs[a[0]] = ms.addSourceBuffer(a[1]); return; }
      if (what === "long") { if (Number.isFinite(a[0]) && a[0] > 0 && ms.readyState === "open") { for (const b of bufs) await free(b); try { ms.duration = a[0]; } catch { /* shorter than what is here */ } } return; }
      if (what === "end") { for (const b of bufs) await free(b); if (ms.readyState === "open") ms.endOfStream(); return; }
      const b = bufs[a[0]]; if (!b) return;
      await free(b);
      if (what === "stop") { if (ms.readyState === "open") b.abort(); }
      else if (what === "type") b.changeType(a[1]);
      else if (what === "cut") await cut(b, Math.max(0, a[1] ?? 0), a[2] ?? Infinity);
      else if (what === "put") {
        const [offset, from, to, mode] = a[1] || [];
        if (mode && b.mode !== mode) b.mode = mode;
        if (mode !== "sequence" && b.timestampOffset !== offset) b.timestampOffset = offset;
        if (b.appendWindowStart !== from || b.appendWindowEnd !== (to ?? Infinity)) { b.appendWindowStart = 0; b.appendWindowEnd = to ?? Infinity; b.appendWindowStart = from || 0; }
        for (let hungry = 0; ;) {
          try { b.appendBuffer(body); break; } catch (e) {
            // a player that is stopped, or has what to play, may be full for as long as it likes
            if (e.name !== "QuotaExceededError" || stop.signal.aborted || (hungry += !el.paused && el.readyState < 3) > 20) throw e;
            // full: what was seen goes, and if that is not enough the rest of it waits. Where the page is elsewhere, all of it goes
            if (lacks(s)) await cut(b, 0, Infinity); else if (b.buffered.length && b.buffered.start(0) < el.currentTime - 6) await cut(b, 0, el.currentTime - 5); else await new Promise((r) => setTimeout(r, 1000));
          }
        }
        await free(b);
      }
    }
    (async () => {
      if (ms.readyState !== "open") await new Promise((r) => ms.addEventListener("sourceopen", r, { once: true }));
      URL.revokeObjectURL(mine);
      let n = 0;
      for (let missed = 0; !stop.signal.aborted;) {
        let u;
        try {
          const r = await fetch(new URL(`m?t=${tab()}&n=${n}&u=${encodeURIComponent(url)}`, base), { signal: stop.signal });
          if (r.status === 410 && n) { missed = 9; throw new Error("it is kept no more"); }
          if (!r.ok) throw new Error(`the film: ${r.status}`);
          u = new Uint8Array(await r.arrayBuffer()); missed = 0;
        } catch (e) { if (stop.signal.aborted) return; if (++missed > 6) throw e; await new Promise((r) => setTimeout(r, 500 * missed)); continue; }
        const dv = new DataView(u.buffer);
        for (let i = 0; i < u.length;) {
          const h = dv.getUint32(i, true), b = dv.getUint32(i + 4, true); i += 8;
          const head = JSON.parse(new TextDecoder().decode(u.subarray(i, i + h))); i += h;
          await one(head, u.subarray(i, i + b)); i += b;
          n = head[0] + 1;
          if (stop.signal.aborted) return;
        }
      }
    })().catch((e) => { if (!stop.signal.aborted) lost(s, e); });
    return () => stop.abort();
  }

  // It does not play here: the page's place is a picture again. Once more is tried, for a line that broke.
  function lost(s, e) {
    console.warn("[dgo-browser] a film:", e && e.message);
    s.tries = (s.tries || 0) + 1; drop(s); s.wait = performance.now() + 3000; owned();
  }
  // `stay`: the same element is for the next film of the same player (what a touch let be heard is heard on)
  function drop(s, stay) {
    veil(s, false);
    if (s.stop) s.stop(); s.stop = null;
    if (s.el) { const el = s.el; s.el = null; el.pause(); el.removeAttribute("src"); try { el.load(); } catch { /* it goes with its frame */ } if (made.has(el) && !stay) el.remove(); }
    s.src = ""; s.seekAt = s.lack = s.gone = 0;
  }
  // The page is where nothing was kept from: the player's place shows the picture that is drawn there, not what it stopped at.
  function veil(s, on) {
    const el = s.el;
    if (!el || made.has(el) || Boolean(s.veiled) === on) return;
    s.veiled = on;
    if (on) { el.style.setProperty("object-position", "-99999px 0", "important"); el.style.setProperty("background", `url("${el.poster}") 0 0 / 100% 100% no-repeat`, "important"); }
    else for (const p of ["object-position", "background"]) el.style.removeProperty(p);
  }
  function drawn(el, url) { el.poster = url; if (plays.get(el)?.veiled && plays.get(el).el === el) el.style.setProperty("background-image", `url("${url}")`, "important"); }
  // The page was built again under a film that plays (someone else came, or the line was slow): the same player goes into
  // its new place, and nothing is fetched twice.
  function move(s, el) {
    const old = s.el; veil(s, false);
    const ours = /^(src|crossorigin|disableremoteplayback)$/;
    for (const { name } of [...old.attributes]) if (!ours.test(name)) old.removeAttribute(name);
    for (const { name, value } of el.attributes) if (!ours.test(name)) old.setAttribute(name, value);
    old.replaceChildren(...el.childNodes); el.replaceWith(old); swap(s.id, old); s.gone = 0; s.moved = performance.now();
    return old;
  }
  const lacks = (s) => Boolean(s.lack) && performance.now() - s.lack > 3000;      // the page is where nothing was kept from: a picture shows it
  let told = "";
  function owned() {
    const on = [...states.values()].filter((s) => s.el && s.el.readyState > 1 && !lacks(s)), ids = on.filter((s) => !s.in && s.id > 0).map((s) => s.id);
    const under = [...new Set(on.filter((s) => s.in && !s.paused).map((s) => s.in))], t = `${ids}|${under}`;
    if (t !== told) { told = t; say({ k: "own", ids, under }); }
  }

  // ── where it plays: the page's own element, a place in a frame of another site, or nowhere to be seen ──
  function place(s) {
    if (s.in) {
      const f = node(s.in), d = f && f.contentDocument;
      if (!d || !d.body || !d.body.firstElementChild) return null;
      let v = s.el && s.el.isConnected && s.el.ownerDocument === d ? s.el : null;
      if (!v) { v = d.createElement(s.video ? "video" : "audio"); v.setAttribute("playsinline", ""); made.add(v); d.body.append(v); }
      const [x, y, w, h] = s.box, behind = getComputedStyle(document.documentElement).getPropertyValue("--media");     // a frame of another site has no palette of ours
      v.style.cssText = `position:absolute;left:${x}px;top:${y}px;width:${w}px;height:${h}px;background:${behind};pointer-events:none;object-fit:contain`;
      return v;
    }
    if (s.id > 0) { const el = node(s.id); if (el && /^(VIDEO|AUDIO)$/.test(el.tagName)) return el; if (!pictured()) return null; }
    if (s.el && made.has(s.el) && s.el.parentNode === loose) return s.el;
    const a = document.createElement("audio"); made.add(a); loose.append(a); return a;
  }
  function settle() {
    for (const [key, s] of states) {
      // a player that plays is told of every few seconds, and after a new line every one is: who is not has gone with its frame
      const quietFor = performance.now() - s.told;
      if ((!s.paused && quietFor > 15000) || (s.old && performance.now() - s.old > 10000)) { drop(s); states.delete(key); continue; }
      const want = s.ct + (s.paused ? 0 : (performance.now() - s.at) / 1000 * s.rate);
      if ((s.paused && !s.src && s.ct === 0) || !s.film || s.tries > 2 || performance.now() < (s.wait || 0)) continue;      // never begun there: nothing is fetched here
      let el = place(s);
      // its new place is told of a moment after the page is built again
      if (!el) { if (s.el && !s.el.isConnected && performance.now() - (s.gone ||= performance.now()) > 5000) drop(s); continue; }
      if (s.el && el !== s.el && s.src === s.film && !made.has(el) && !made.has(s.el) && el.tagName === s.el.tagName) el = move(s, el);
      if (s.el !== el || s.src !== s.film) {
        const pieces = s.film.startsWith("blob:") && !s.film.startsWith("blob:whole-");
        if (pieces ? !Source : !/^(https?|blob):/.test(s.film)) continue;
        if (s.el) drop(s, s.el === el);
        s.el = el; s.src = s.film; s.seen = -1; s.since = performance.now();
        plays.set(el, s);
        if (pieces) s.stop = pour(s, el, s.film); else el.src = new URL(`m?t=${tab()}&k=${encodeURIComponent(s.key)}&u=${encodeURIComponent(s.film)}`, base).href;
      }
      // said each time: a page that is built again takes them off, and the same one is never there twice
      for (const e of ["play", "pause", "seeking", "error"]) el.addEventListener(e, did);
      for (const [k, v] of [["playsInline", true], ["preload", "auto"], ["controls", Boolean(s.controls) && !lacks(s)], ["loop", Boolean(s.loop)]]) if (el[k] !== v) el[k] = v;
      // the one here begins later by what the way takes: it walks a little faster until it is where that one is
      const late = want - el.currentTime;
      if (s.paused || Math.abs(late) < 0.2) s.pace = 1; else if (el.readyState > 2 && Math.abs(late) > 0.7) s.pace = late > 0 ? 1.08 : 0.94;
      const rate = s.rate * (s.pace || 1); if (Math.abs(el.playbackRate - rate) > 0.001) el.playbackRate = rate;
      const sound = `${s.volume}|${s.muted}`; if (s.sound !== sound || !s.heard) { s.sound = sound; s.heard = true; el.volume = s.volume; if (!s.hushed) el.muted = Boolean(s.muted); }
      if (s.in) el.style.visibility = s.paused || lacks(s) ? "hidden" : "visible";      // that player's buttons are in the picture under it
      if (el.readyState < 1 || (el.seeking && performance.now() - (s.seekAt || 0) < 8000)) continue;        // a jump that is on its way is not asked for again
      if (!s.paused && el.readyState > 2 && performance.now() - s.since > 20000) s.tries = 0;
      // it is there as soon as what it needs is here; a little behind is not a reason to jump, a jump there is
      const off = Math.abs(want - el.currentTime), here = [...Array(el.buffered.length).keys()].some((i) => want >= el.buffered.start(i) - 0.1 && want <= el.buffered.end(i));
      const far = (s.seen !== s.jumps && s.seen >= 0) || off > (s.paused ? 0.25 : s.seen < 0 ? 3 : 4);
      if (far && off > 0.05 && (here || !s.stop)) { s.own = s.seekAt = performance.now(); el.currentTime = want; }
      s.lack = far && !here && s.stop ? s.lack || performance.now() : 0;
      veil(s, lacks(s));
      if (lacks(s)) { if (!el.paused) { s.auto = "pause"; el.pause(); } continue; }
      if (!far || here || !s.stop) s.seen = s.jumps;
      if (s.paused !== el.paused && !(el.ended && !s.paused)) {
        s.auto = s.paused ? "pause" : "play";
        if (s.paused) el.pause();
        else el.play().catch((e) => { if (e.name !== "NotAllowedError" || s.el !== el) return; s.hushed = muted = true; el.muted = true; quiet(true); el.play().catch(() => {}); });
      }
    }
    owned();
  }
  function did(e) {
    const el = e.currentTarget, s = plays.get(el); if (!s) return;
    if (e.type !== "error") hand(s, el, e.type); else if (s.el === el && el.error) lost(s, el.error);
  }
  // A press on this machine's own buttons (a player that shows them) is the page's player's too.
  function hand(s, el, what) {
    if (what === s.auto) { s.auto = ""; return; }                 // `settle` did it, not a hand
    if (s.el !== el || !s.controls || !el.isConnected || el.ended || performance.now() - (s.moved || -1e9) < 500) return;
    if (what === "seeking") {
      if (performance.now() - (s.own || -1e9) < 700 || (s.loop && el.currentTime < 1)) return;      // it only began again
      s.ct = el.currentTime; s.at = s.hand = performance.now(); clearTimeout(s.later); s.later = setTimeout(() => say({ k: "media", key: s.key, do: "seek", v: el.currentTime }), 150); }
    else if ((what === "pause") !== Boolean(s.paused)) { s.paused = what === "pause"; s.ct = el.currentTime; s.at = s.hand = performance.now(); say({ k: "media", key: s.key, do: what }); }
  }

  // a new line: the server knows nothing yet of what plays here
  const back = () => { told = ""; for (const s of states.values()) s.old = performance.now(); owned(); };
  setInterval(settle, 250);
  addEventListener("pointerup", touched, true);
  return {
    can, touched, back, playing: () => [...states.values()].some((s) => s.el && !s.el.paused), owns: (el) => [...states.values()].some((s) => s.el === el && s.controls && !lacks(s)), drawn,
    // [name, time, id, video?, address, paused, rate, volume, muted, controls, jumps, loop, place]
    heard(m) {
      if (m.new) { for (const s of states.values()) drop(s); states.clear(); muted = false; quiet(false); }
      for (const l of m.l) {
        const [key, ct, id, video, film, paused, rate, volume, quietly, controls, jumps, loop, box] = l;
        let s = states.get(key);
        if (!film) { if (s && l.length === 2) { drop(s); states.delete(key); } else if (s) s.film = ""; continue; }
        if (!s) { states.set(key, s = { key }); if (states.size > 40) { const [k, o] = states.entries().next().value; drop(o); states.delete(k); } }
        s.told = performance.now(); s.old = 0;
        if (s.film !== film) s.tries = 0;
        // what was pressed here a moment ago is on its way there, and this may have been said before it came
        const mine = performance.now() - (s.hand || -1e9) < 1500 && Boolean(paused) !== s.paused ? { paused: s.paused, ct: s.ct, at: s.at } : null;
        Object.assign(s, { ct: +ct || 0, id: +id, video, film: String(film), paused: Boolean(paused), rate: Math.min(4, Math.max(0.25, +rate || 1)), volume: Math.min(1, Math.max(0, +volume || 0)), muted: quietly, controls, jumps, loop, box: (box || []).map(Number), in: m.in || 0, at: performance.now() }, mine);
      }
      settle();
    },
  };
};
