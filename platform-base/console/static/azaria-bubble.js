/* azaria-bubble.js — the white bar of the phone's home is a conversation with Azaria (DGO-3816).
 *
 * The owner, msg 8183: «שהווידגט של עזריה שיהיה ממש חי שאפשר להקליד ולהתחיל שיחת בועה גם ווידאו והקלטה אמור להופיע
 * בתוך הבועה מבלי לעבור מסך אלא אם כן לוחצים על הסמל של עזריה ואז השיחה נפתחת במצב מלא ביישום עזריה … והבועה הלבנה
 * פשוט גודלת להכיל את השיחה שמתגלגלת וגם פה עזריה יהפוך להנפשה כשהוא עובד».
 *
 * So the bar is no longer a row of links to other screens. A press on its words opens the keyboard; what is written goes
 * to Azaria from here and his answer rolls inside the bar, which grows to hold it; the mic and the camera record inside
 * it. Only his mark leaves: it opens the same conversation in his app, in full.
 *
 * THE CONVERSATION IS HIS APP'S, not a second one drawn here: the bar holds that app's own page in its bubble form
 * (`?bubble=1`, apps/azaria/web/app.js HOST), so a message said here is in his app the moment it is said, and an answer
 * looks here as it looks there. What this file owns is the bar: the box, the recorder, how high it stands, and when.
 * They speak by postMessage, each to the other's own address only.
 *
 *   to the page    { op: "send", n, text } · { op: "take", rid, voice, video, shots, secs, peaks } · warm · stop · new · theme
 *   from the page  { op: "ready" } · { op: "state", id, title, working, taking, stuck, asks, height, said, seq } · sent · took · in · note
 *                  · body · act (`v` of «ready»: 2 it answers `act`; 3 it says what it heard in a short recording, `words`)
 *
 * An app that does not answer «ready» (another DGO's, older than this) is never shown in part: the words wait in the box
 * and his app opens as it always did. What he said is his until it is in: nothing here lets go of words or of a recording
 * that did not go — not a page that is slow, not a sign-in, not a home that is drawn again.
 *
 * AT A PRESS (DGO-4357, msg 8426: «עזריה בלחיצה … במקום סירי וגוגל»): the phone's assistant button opens this same bar,
 * alone, in the app's sheet (app.js ASSIST; packaging/android AssistActivity). `press` is that button: the bar opens and
 * listens at once, and a recording begun that way goes by itself when he stops speaking (`finished`) — nobody looks for
 * a send button after calling an assistant. The sheet around it is told two things and nothing else: what the hand
 * should feel (ctx.felt) and that the bar was put away (ctx.closed).
 * THE SHEET NEVER BECOMES HIS APP BY ITSELF (DGO-4506, msg 8855: «עזריה בלחיצה אמור לפתוח ווידגט צף על המסך ולהקשיב ולא
 * את כל היישום»): where the home's bar would give way to his tile, the sheet says what is wrong and offers to try again
 * (`cannot`; ctx.stays — a computer's window still gives way to his window). Only a press on his mark, or on «כניסה», leaves it. While he is heard the bar is a small card: his figure
 * with a hand at the ear, and one living line of the voice (`listening`).
 *
 * OVER A WORLD (DGO-4648, msg 9240: «שזה יתבסס על אותו קוד»): whoever meets him inside «סקיי סיטי» talks to him in this
 * same bubble, at the foot of the world (`over`; app.js WORLD), and one plain order to him there is done by the world.
 *
 * Pure but for what `mount` is handed (ctx), so test_azaria_bubble.mjs runs it without a browser.
 */
(function (root) {
  "use strict";

  const KEPT = "bina.bubble", BODY = "bina.bubble.body", WORDS = "bina.bubble.words", FLIP_SAID = "bina.bubble.flip";
  const RECENT_MS = 30 * 60000;          // a conversation this fresh goes on; after it, the bar opens a new one
  const FOLLOW_MS = 6 * 3600000;         // one he was still working on is followed this long after
  const READY_MS = 5000;                 // his page, loaded, has this long to say it knows the bubble
  const LOAD_MS = 30000;                 // …and this long to load at all, on a slow line
  const OLD_MS = 60000;                  // one that said nothing, twice, is taken for an app that knows no bubble this long
  const IDLE_MS = 10 * 60000;            // a closed bar at rest lets his page go
  const ECHO_MS = 800;                   // a sent word that is back in the box, whole, within this long is the keyboard's, not his
  const FLY_MS = 330;                    // the send arrow's flight out of its round (azaria-bubble.css hb-fly, its wait and its length)
  const MAX_SOUND = 5 * 60, MAX_VIDEO = 90;   // seconds; a video of 90 s stays under what a conversation takes (25 MB)
  const SOUND = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
  const VIDEO = ["video/webm;codecs=vp8,opus", "video/webm", "video/mp4"];
  // a recording begun by the assistant's button, hands free: this much speech is speech, this much quiet after it is
  // the end, and this long with no speech at all is nobody speaking; words heard by «היי עזריה» wait this long first
  const SPOKE_MS = 400, QUIET_MS = 1600, NONE_MS = 7000, WAKE_MS = 3000;
  // on the phone itself (DGO-4438) one plain thing — a song, a drive, an app — is done here and not in a conversation. A
  // breath this long is enough to ask whether that is what was said, so the answer is here by the time he has finished (QUIET_MS);
  // the asking itself ends nothing, and a sentence that only paused is never cut. No word back in ACT_MS is «no», and what he said goes to Azaria as ever.
  const BREATH_MS = 650, ACT_MS = 4500, WAKE_ACT_MS = 1000;
  // over a world (DGO-4648): how much of it the bubble may take, and the longest recording that may be an order to him there
  const WORLD_SHARE = 0.54, ORDER_S = 8;
  const HANDS = { music: ["play", "pause", "resume", "next", "previous", "open"], waze: ["go", "open"], maps: ["go", "open"], youtube: ["open"], chrome: ["open"], ramilevy: ["open"], sms: ["open"] };

  /* ── the rules, with nothing of the page in them ─────────────────────────────────────────── */
  // which conversation the bar goes on with when it opens: the last one, while it is fresh or he is still at work on it
  function resume(kept, agent, now) {
    if (!kept || kept.agent !== agent || !/^[\w-]{4,80}$/.test(kept.id || "")) return "";
    const age = now - (Number(kept.at) || 0);
    return age >= 0 && age < (kept.working ? FOLLOW_MS : RECENT_MS) ? kept.id : "";
  }
  // how high the conversation may stand: what is left of the visible screen above the keyboard, less the bar's own rows
  const roomFor = (visible, own) => Math.max(120, Math.round(visible - own));
  // how far the keyboard covers the page (0 where the browser shrank the page for it)
  const covered = (inner, vv) => (vv ? Math.max(0, Math.round(inner - vv.height - vv.offsetTop)) : 0);
  // the side his words are written from: their own language's from the first letter on, and until there is one the page's —
  // `dir="auto"` calls an empty box left-to-right, so its caret stood across the box from the hint (DGO-4466, msg 8775).
  // One number waits there too; more than one («054 123 4567», «+972…») is `auto`, or a Hebrew page would turn their order
  const sideOf = (words) => (!/\p{L}/u.test(words) && /^(\D*|\s*\d+([.,:/-]\d+)*[.,:/-]?\s*)$/.test(words) ? "" : "auto");
  // is what stands in the box the word that was just sent, put back by the keyboard? Typed again it comes letter by letter
  const echoed = (word, value, ms) => word.length > 1 && value === word && ms < ECHO_MS;
  const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  // `count` heights out of all that were heard, each the loudest of its part, scaled so that quiet speech still shows
  function peaks(levels, count) {
    if (!levels.length) return [];
    const n = Math.min(count, levels.length), out = [];
    for (let i = 0; i < n; i++) out.push(Math.max(...levels.slice(Math.floor(i * levels.length / n), Math.max(Math.floor(i * levels.length / n) + 1, Math.floor((i + 1) * levels.length / n)))));
    const top = Math.max(0.12, ...out);
    return out.map((v) => Math.round(Math.min(1, v / top) * 100) / 100);
  }
  // `n` of the pictures taken along a video, evenly: the first, the last, and between them
  function spread(list, n) {
    if (list.length <= n) return list.slice();
    return Array.from({ length: n }, (_, i) => list[Math.round(i * (list.length - 1) / (n - 1))]);
  }

  // Has he finished speaking? `levels` is the sound's height (0…1), one each `step` ms. → "send" once speech was heard
  // and then quiet, "none" when nobody spoke at all, "" while it goes on. Speech is what stands clear of the room's own
  // sound — twice the quietest tenth of what was heard, and never less than a whisper: a loud room is not speech (and
  // does not keep the recording open for ever), and soft speech in a quiet one is.
  function finished(levels, step) {
    if (!levels.length || !(step > 0)) return "";
    const { spoke, quiet } = spoken(levels, step);
    if (spoke < SPOKE_MS) return levels.length * step >= NONE_MS ? "none" : "";
    return quiet >= QUIET_MS ? "send" : "";
  }
  // speech was heard, and this moment is a breath after it
  function breath(levels, step) {
    if (!levels.length || !(step > 0)) return false;
    const { spoke, quiet } = spoken(levels, step);
    return spoke >= SPOKE_MS && quiet >= BREATH_MS;
  }
  // how much of it was speech, and how long it has been quiet since, in ms
  function spoken(levels, step) {
    const floor = levels.slice().sort((a, b) => a - b)[Math.floor(levels.length / 10)];
    const clear = Math.max(0.05, floor * 2);
    let spoke = 0, quiet = 0;
    for (const v of levels) { if (v > clear) { spoke += 1; quiet = 0; } else quiet += 1; }
    return { spoke: spoke * step, quiet: quiet * step };
  }
  // an act his page named, as this bar may do it: a song, a drive, an app opened — and nothing else, whatever was named
  function actOf(a) {
    if (!a || !Object.hasOwn(HANDS, a.app) || !HANDS[a.app].includes(a.act)) return null;
    const q = String(a.q || "").trim().slice(0, 200);
    return (a.act === "play" || a.act === "go") === !!q ? { app: a.app, act: a.act, q, say: a.say } : null;
  }

  /* ── the bar ─────────────────────────────────────────────────────────────────────────────── */
  let B = null;                          // the one bar of the page

  function mount(ctx) {
    const sig = JSON.stringify([ctx.agent && ctx.agent.id, ctx.sig]);
    // the home is drawn again whenever the DGO's list of apps changes: a bar somebody is writing in is not taken away
    if (B && B.sig === sig && B.bar.isConnected) { B.ctx = ctx; B.next = null; return B; }
    // another copy of him, or of the recorder, while this one is in his hands: it changes when he puts it down
    if (B && B.bar.isConnected && (B.open || busy(B))) { B.next = ctx; return B; }
    if (B) drop();
    const holder = document.createElement("div");
    holder.innerHTML = ctx.html;
    const bar = holder.firstElementChild;
    if (!bar) return null;
    document.body.appendChild(bar);
    const $ = (q) => bar.querySelector(q);
    B = { sig, ctx, bar, pill: $(".hb-pill"), box: $(".hb-box"), hint: $(".hb-hint"), stage: $(".hb-stage"), mark: $(".hb-mark"), note: $(".hb-note"),
          row: $(".hb-row"), send: $(".hb-send"), first: $(".hb-first"), hintWords: $(".hb-hint").textContent, still: $(".hb-mark").innerHTML,
          open: false, page: null, ready: false, wait: [], takes: [], unsaid: new Map(), n: 0, state: null, rec: null, height: 0, seen: 0,
          knows: 0, acts: new Map(), asked: new Set(), line: Promise.resolve(), over: null };
    try { const w = sessionStorage.getItem(WORDS); if (w) { B.box.value = w; sessionStorage.removeItem(WORDS); } } catch (e) { /* a private window */ }
    wire(B);
    drawWords(B);
    // he was at work when this page was last seen: the bar follows him from the start, so that his answer is on it
    const k = kept();
    if (k && k.working && resume(k, ctx.agent.id, Date.now())) (root.requestIdleCallback || ((f) => setTimeout(f, 800)))(() => { if (B && !B.page) bringPage(B); });
    return B;
  }
  function drop() {
    if (!B) return;
    B.next = null; keepWords(B);
    if (B.rec) endRec(B, false);
    if (B.open) setOpen(B, false);
    if (B.man) B.man.stop();
    clearTimeout(B.idle); clearTimeout(B.flying); B.watch && B.watch.disconnect();
    B.bar.remove(); B = null;
  }
  const kept = () => { try { return JSON.parse(localStorage.getItem(KEPT) || "null"); } catch (e) { return null; } };
  const keep = (v) => { try { localStorage.setItem(KEPT, JSON.stringify(v)); } catch (e) { /* a private window: this page remembers */ } };

  function wire(b) {
    const { box, bar } = b, on = (el, type, f, o) => el && el.addEventListener(type, f, o);
    // the bar's hand: closed, it is the home's own (up opens the apps); open, a pull down on its head puts it away
    if (b.ctx.strip) b.ctx.strip(b.row, (k) => { if (!b.open) b.ctx.gesture(k); });
    on(box, "pointerdown", (e) => { if (b.open) e.stopPropagation(); }, true);       // open, a drag in the box chooses words
    on(box, "focus", () => {
      if (b.ctx.stays && !b.ctx.can()) { box.blur(); return cannot(b); }
      if (!b.ctx.can()) { box.blur(); return b.ctx.full(""); }                       // his DGO does not answer: his tile says why
      if (tooOld(b)) { box.blur(); return b.ctx.full(""); }                              // …or his Azaria knows no bubble yet
      setOpen(b, true); bringPage(b);
    });
    on(box, "compositionupdate", (e) => { b.word = e.data || ""; });                 // the word the keyboard is still writing
    on(box, "compositionend", () => { b.word = ""; });
    on(box, "input", (e) => unecho(b, e));
    on(box, "input", () => drawWords(b));
    on(box, "input", () => written(b));
    on(box, "keydown", (e) => {
      // a computer's Enter sends; a phone's keyboard breaks the line, as in every chat on it, and the button sends
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) { e.preventDefault(); say(b); }
    });
    // the keyboard stays up while a button is pressed
    for (const x of bar.querySelectorAll("button,.hb-act")) on(x, "pointerdown", (e) => { if (document.activeElement === box) e.preventDefault(); });
    on(b.send, "click", () => say(b));
    on(bar.querySelector(".hb-ask"), "click", (e) => { e.preventDefault(); openFull(b); });
    for (const x of bar.querySelectorAll("[data-rec]")) on(x, "click", (e) => {
      if (b.ctx.stays && !b.ctx.can()) { e.preventDefault(); return cannot(b); }      // the sheet has no recorder's screen to go on to
      if (!canRecord() || !b.ctx.can() || tooOld(b)) return;                          // the link goes on to the recorder, as before
      e.preventDefault(); record(b, x.dataset.rec);
    });
    on(bar, "click", (e) => {
      const x = e.target.closest("[data-b]"); if (!x) return;
      const k = x.dataset.b;
      if (k === "close") setOpen(b, false);
      else if (k === "new") fresh(b);
      else if (k === "stop") tell(b, { op: "stop" });
      else if (k === "drop") endRec(b, false);
      else if (k === "done") endRec(b, true);
      else if (k === "enter") { keepWords(b); b.ctx.enter(); }
      else if (k === "again") again(b);
    });
    // a pull down on the head
    let y0 = null;
    on(b.pill, "touchstart", (e) => { y0 = b.open && !e.target.closest(".hb-box,.hb-cam") ? e.touches[0].clientY : null; }, { passive: true });   // the camera's picture is swiped, never pulled
    on(b.pill, "touchend", (e) => { if (y0 !== null && e.changedTouches[0].clientY - y0 > 56) setOpen(b, false); y0 = null; }, { passive: true });
    b.watch = root.MutationObserver ? new MutationObserver(() => theme(b)) : null;
    if (b.watch) b.watch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }
  // wired once for the page
  function listen() {
    root.addEventListener("message", (e) => {
      if (!B || !B.page || e.source !== B.page.contentWindow || e.origin !== B.from || !e.data || e.data.type !== "azaria:bubble") return;
      hear(B, e.data);
    });
    root.addEventListener("popstate", () => {
      if (!B || !B.open || (history.state && history.state.bubble)) return;
      // a back gesture while filming — a sideways swipe that began at the screen's edge — keeps what was filmed: it
      // waits, held, for him to send or drop it (DGO-4359, the reader)
      if (B.rec && B.rec.kind === "video" && B.rec.stream) { try { history.pushState({ bubble: 1 }, ""); } catch (e) { /* no states */ } hold(B, B.rec); return; }
      setOpen(B, false, true);
    });
    root.addEventListener("keydown", (e) => { if (e.key === "Escape" && B && B.open) { e.preventDefault(); if (B.rec) endRec(B, false); else setOpen(B, false); } });
    root.addEventListener("hashchange", () => { if (B && B.open) setOpen(B, false, true); });
    const vv = root.visualViewport;
    if (vv) for (const k of ["resize", "scroll"]) vv.addEventListener(k, () => { if (B && B.open) lay(B); });
    root.addEventListener("resize", () => { if (B && B.open) lay(B); });
  }

  /* ── open, close, and how high ───────────────────────────────────────────────────────────── */
  function setOpen(b, on, gone) {
    if (b.open === on) return;
    b.open = on;
    document.documentElement.classList.toggle("bubble-on", on);
    clearTimeout(b.idle);
    if (on) {
      b.scrim = document.createElement("div"); b.scrim.className = "hb-scrim";
      b.scrim.addEventListener("click", () => { if (!b.rec) setOpen(b, false); });
      b.bar.before(b.scrim);
      requestAnimationFrame(() => b.scrim && b.scrim.classList.add("on"));
      try { if (!(history.state && history.state.bubble)) history.pushState({ bubble: 1 }, ""); } catch (e) { /* a browser that keeps no states */ }
      if (b.state) b.seen = b.state.seq;
    } else {
      if (b.rec) endRec(b, false);
      if (b.over) off(b);
      b.box.blur();
      if (b.scrim) { b.scrim.remove(); b.scrim = null; }
      if (!gone && history.state && history.state.bubble) history.back();
      rest(b);
      if (b.next) setTimeout(() => { if (B === b && b.next && !b.open && !busy(b)) mount(b.next); }, 0);
      if (b.ctx.closed) b.ctx.closed();                // the assistant's sheet goes with its bar (DGO-4357)
    }
    b.stage.inert = !on;                               // closed, his page is a line high: nobody tabs into it
    drawState(b); drawWords(b); lay(b);
  }
  /* ── over a world (DGO-4648, msg 9240) ─────────────────────────────────────────────────────────
     Whoever goes up to Azaria inside «סקיי סיטי» talks to him in THIS bubble: the same bar, the same page of his, the same
     conversation. The world is a page the shell holds in a frame; the shell (app.js, WORLD) hands the bubble its side:
       box()        where the world is on the screen now, or null when it is not there any more
       told(m)      what he does, for his body there: { top } where the bubble begins, { state }, { body }. Never his words
       order(text)  a short line that asks nothing (mayOrder): is it one thing for him to do in the world — «צא החוצה»?
                    → what he says to it, or "" for a no
       closed(m)    the bubble was put away; `why: "off"` when his page did not come, with the words that waited
     The bubble stands at the foot of the world and takes half of it at most, so he is seen; nothing is veiled, and one
     goes on looking round. While something is recorded the world cannot put it away: only the person's own hand does. */
  function over(w) {
    const b = B;
    if (!b || !b.ctx.can() || tooOld(b) || !w.box()) return false;
    if (b.open) setOpen(b, false, true);
    b.over = w; b.told = {}; b.seat = "";
    document.documentElement.classList.add("over-world");
    setOpen(b, true); bringPage(b);
    b.eye = setInterval(() => follow(b), 100);
    return true;
  }
  function off(b, m) {
    const w = b.over; b.over = null; clearInterval(b.eye);
    document.documentElement.classList.remove("over-world");
    w.closed(m || {});
  }
  // a desk's window is dragged, a phone is turned, the world is left: the bubble goes where the world goes, and with it
  function follow(b) {
    const at = b.over.box();
    if (!at) return b.rec ? undefined : setOpen(b, false);      // another window came in front in mid-word: what is being said is not lost, he sends it or drops it first
    const seat = [at.left, at.top, at.width, at.height].map(Math.round).join(); if (seat !== b.seat) { b.seat = seat; lay(b); }
    const p = b.pill.getBoundingClientRect(), of = (v, from, all) => Math.round((v - from) / (all || 1) * 1000) / 1000;
    worldTold(b, "top", { top: of(p.top, at.top, at.height), left: of(p.left, at.left, at.width), right: of(p.right, at.left, at.width) });
  }
  // the world hears a thing once, when it changes
  function worldTold(b, op, m) { if (!b.over) return; const k = JSON.stringify(m); if (b.told[op] !== k) { b.told[op] = k; b.over.told({ op, ...m }); } }
  // → true: he does it there, and the bubble says so and stays
  async function worldDid(b, text) {
    const w = b.over; if (!w || !mayOrder(text)) return false;
    const said = await Promise.resolve(w.order(text)).catch(() => "");
    if (!said || B !== b) return !!said;
    note(b, String(said).slice(0, 200)); b.note.classList.add("done"); if (b.open) lay(b); feel(b, "sent");
    return true;
  }
  const feel = (b, kind) => { try { if (b.ctx.felt) b.ctx.felt(kind); } catch (e) { /* a sheet that feels nothing */ } };
  // said here and not in his conversation yet: words or a recording that a sheet closing now would take with it
  const unsent = (b) => !!(b.rec || b.sending || b.unsaid.size || b.takes.length || b.wait.some((m) => m.op === "send"));
  const busy = (b) => !!(b.rec || b.sending || b.unsaid.size || (b.state && (b.state.working || b.state.taking || b.state.stuck))) || b.wait.length > 0 || b.takes.length > 0;
  // a closed bar at rest lets his page go; one that is still waiting for something looks again later
  function rest(b) { clearTimeout(b.idle); b.idle = setTimeout(() => { if (B !== b || b.open || !b.page) return; if (busy(b)) rest(b); else letGo(b); }, IDLE_MS); }
  // his page, let go: the conversation is his app's and is there to go on with (and what the bar said of it still stands)
  function letGo(b) {
    clearTimeout(b.late);
    if (b.page) b.page.remove();
    if (b.sending) { b.takes.unshift(b.sending); b.sending = null; }
    b.unsaid.clear();
    if (b.state) b.state = { ...b.state, working: false, taking: false, stuck: false };
    Object.assign(b, { page: null, ready: false, height: 0 }); drawState(b); lay(b);
  }

  function lay(b) {
    const vv = root.visualViewport, seen = vv ? vv.height : root.innerHeight;
    b.bar.style.setProperty("--kb", `${b.open ? covered(root.innerHeight, vv) : 0}px`);
    const own = 28 + ["hb-head", "hb-row", "hb-note", "hb-hear", "hb-recbar"].reduce((n, c) => { const x = b.bar.querySelector(`.${c}`); return n + (x ? x.offsetHeight : 0); }, 0);
    const at = b.over && b.over.box();                 // over a world: at its foot, and never more than its lower half
    if (at) {
      const foot = Math.max(root.innerHeight - at.bottom, covered(root.innerHeight, vv));
      for (const [k, v] of [["--ow-l", `${at.left}px`], ["--ow-w", `${at.width}px`], ["--ow-b", `${foot}px`], ["--ow-s", foot > 0 ? "0px" : "env(safe-area-inset-bottom,0px)"]]) b.bar.style.setProperty(k, v);
    }
    const room = at ? roomFor((Math.min(at.bottom, vv ? vv.offsetTop + vv.height : at.bottom) - at.top) * WORLD_SHARE, own)
      : roomFor(seen - 56, own);                       // the day and the hour stay in sight above it
    const cam = b.rec && b.rec.kind === "video" && b.rec.stream ? Math.min(room, 360) : 0;
    const want = !b.open ? 0 : cam || Math.min(room, Math.max(b.height, b.first.hidden ? 0 : b.first.offsetHeight));
    if (b.page) b.page.style.height = `${room}px`;     // the page is as tall as it may ever be: only the window onto it moves
    b.stage.style.height = `${want}px`;
    b.pill.classList.toggle("grown", want > 0);
  }

  const tooOld = (b) => b.old > Date.now();

  /* ── his page ────────────────────────────────────────────────────────────────────────────── */
  async function bringPage(b) {
    if (b.page || b.coming) return;
    b.coming = true;
    const door = await b.ctx.door().catch(() => ({ why: "off" }));
    b.coming = false;
    if (B !== b || b.page) return;
    // (known within a moment of the press: a recording that has just begun stops here, before he has said much)
    if (door.why === "signin") { giveBack(b); if (b.rec) endRec(b, false); return note(b, b.ctx.t("צריך להיכנס לעזריה פעם אחת בטלפון הזה.", "Sign in to Azaria once on this phone."), { act: "enter", label: b.ctx.t("כניסה", "Sign in") }); }
    if (!door.url) return giveUp(b);
    const id = resume(kept(), b.ctx.agent.id, Date.now());
    const u = new URL(door.url, location.href);
    u.searchParams.set("bubble", "1"); if (b.ctx.press) u.searchParams.set("press", "1"); if (id) u.searchParams.set("s", id);
    const f = document.createElement("iframe");
    f.className = "hb-page"; f.title = b.ctx.t("השיחה עם עזריה", "The conversation with Azaria");
    f.allow = "autoplay *; clipboard-write *; fullscreen *";
    b.from = u.origin; b.page = f; b.ready = false;
    f.src = u.href;
    b.stage.appendChild(f);
    // A page that loaded and said nothing is an app older than the bubble — or, far more often, the card of a link that
    // was starting (DGO-4515): it is loaded once more before he is given up, and what it is taken for is not kept for long.
    let twice = false;
    const late = (ms, old) => {
      clearTimeout(b.late);
      b.late = setTimeout(() => {
        if (B !== b || b.page !== f || b.ready) return;
        if (old && !twice) { twice = true; root.aimFrame(f, u.href); return late(LOAD_MS, false); }   // (app.js: no step of its own, or «back» would go to the card)
        b.old = old && !b.ctx.stays ? Date.now() + OLD_MS : 0;
        giveUp(b);
      }, ms);
    };
    late(LOAD_MS, false);
    f.addEventListener("load", () => { if (b.page === f && !b.ready) late(READY_MS, true); });
    if (!b.open) rest(b);
    lay(b);
  }
  // what was said and has not reached him goes back into the box
  function giveBack(b) {
    const words = b.wait.filter((m) => m.op === "send").map((m) => m.text).join("\n");
    for (const m of b.wait) if (m.op === "send") b.unsaid.delete(m.n);
    b.wait = []; b.first.hidden = true; b.first.textContent = "";
    b.echo = null;                                                                  // what stands in the box now is his, the same word too
    if (words) b.box.value = [words, b.box.value].filter(Boolean).join("\n");
    keepWords(b); drawWords(b); lay(b);
  }
  // His page did not come. Nothing half-drawn and nothing lost: the words wait in the box and his app opens in full —
  // but never under a recording: one that is being said, or waits to go in, keeps him here, and he is told.
  function giveUp(b) {
    giveBack(b); letGo(b);
    if (b.rec || b.takes.length) {
      return note(b, b.ctx.t("עזריה לא נפתח כרגע. ההקלטה שמורה כאן.", "Azaria did not open just now. The recording is kept here."), { act: "again", label: b.ctx.t("לנסות שוב", "Try again") });
    }
    // over a world his app in full would take the world away: the world's own way to talk to him takes the words
    if (b.over) { const words = b.box.value.trim(); b.box.value = ""; keepWords(b); drawWords(b); off(b, { why: "off", words }); return setOpen(b, false); }
    if (b.ctx.stays) return void (b.open && cannot(b));
    if (b.open) openFull(b);
  }
  // what the sheet says in place of his app in full: why he is not here now, and the way to try again
  function cannot(b) {
    const t = b.ctx.t;
    setOpen(b, true);
    note(b, !b.ctx.can() ? t("המחשב של עזריה לא מחובר כרגע.", "Azaria's computer is not connected just now.")
      : b.box.value ? t("עזריה לא נפתח כרגע. מה שכתבת שמור כאן.", "Azaria did not open just now. What you wrote is kept here.") : t("עזריה לא נפתח כרגע.", "Azaria did not open just now."),
      { act: "again", label: t("לנסות שוב", "Try again") });
    lay(b); feel(b, "none");
  }
  // tried again: the list of apps is read anew first (his computer may be back), and a sheet with nothing kept in it listens
  async function again(b) {
    note(b, ""); b.old = 0;
    if (b.ctx.fresh) await Promise.resolve(b.ctx.fresh()).catch(() => {});
    if (B !== b || !b.open) return;
    if (b.ctx.stays && b.next) { b.ctx = b.next; b.next = null; }    // another copy of him answers now: this bar is his from here on
    if (b.ctx.stays && !b.ctx.can()) return cannot(b);
    bringPage(b);
    if (b.ctx.stays && !b.takes.length && !b.box.value) press({});
  }
  function post(b, m) { b.page.contentWindow.postMessage({ type: "azaria:bubble", ...m }, b.from); }
  function tell(b, m) { if (b.ready) post(b, m); else { b.wait.push(m); bringPage(b); } }
  function theme(b) { if (b.ready) post(b, { op: "theme", value: document.documentElement.getAttribute("data-theme") || "" }); }

  function hear(b, m) {
    if (m.op === "ready") {
      // (a page that came up anew never finished what it was handed: it goes again, under its own name — the door takes a name once)
      if (b.sending) { b.takes.unshift(b.sending); b.sending = null; }
      for (const n of [...b.unsaid.keys()]) if (!b.wait.some((x) => x.n === n)) b.unsaid.delete(n);   // (words handed to the page before it: nobody will say what became of them)
      b.ready = true; b.old = 0; b.knows = Number(m.v) || 1; clearTimeout(b.late); note(b, ""); b.page.classList.add("ready");
      theme(b);
      const w = b.wait; b.wait = []; for (const x of w) post(b, x);
      nextTake(b);
    } else if (m.op === "state") {
      const was = b.state; b.state = m; b.height = Math.max(0, Number(m.height) || 0);
      if (b.height > 0 && !b.first.hidden && !b.wait.length) { b.first.hidden = true; b.first.textContent = ""; }
      if (m.id) keep({ agent: b.ctx.agent.id, id: m.id, working: !!(m.working || m.taking), at: !was || was.id !== m.id || was.seq !== m.seq || m.working ? Date.now() : (kept() || {}).at || Date.now() });
      if (b.open) b.seen = m.seq;
      if (!m.taking) nextTake(b);
      drawState(b); lay(b);
    } else if (m.op === "sent") {
      const text = b.unsaid.get(m.n); b.unsaid.delete(m.n);
      if (!m.ok) b.echo = null;
      if (!m.ok && text) { b.first.hidden = true; b.box.value = [text, b.box.value].filter(Boolean).join("\n"); drawState(b); drawWords(b); lay(b); }   // it did not go: the words are his again
    } else if (m.op === "took") {
      if (m.ok === false && b.sending) b.takes.unshift(b.sending);
      b.sending = null;
    } else if (m.op === "in") {
      // a message whose answer was lost on the way is in after all: its words leave the box they came back to, untouched
      const x = String(m.text || ""), v = b.box.value;
      if (x && v === x) b.box.value = ""; else if (x && v.startsWith(`${x}\n`)) b.box.value = v.slice(x.length + 1);
      drawWords(b);
    } else if (m.op === "act") {
      const done = b.acts.get(m.n); if (done) done(typeof m.heard === "string" ? m.heard.trim() : actOf(m.act));
    } else if (m.op === "body") bodyTold(b, m);
    else if (m.op === "note") note(b, String(m.text || "").slice(0, 300));
    else if (m.op === "close") setOpen(b, false);
  }

  /* ── what is said ────────────────────────────────────────────────────────────────────────── */
  function say(b) {
    const text = b.box.value.trim();
    if (!text) return;
    b.echo = b.word ? { word: b.word, at: Date.now() } : null; b.word = "";
    b.box.value = ""; note(b, "");
    b.written = false; clearTimeout(b.reading);
    const n = ++b.n; b.unsaid.set(n, text);
    showFirst(b, text);
    feel(b, "sent");
    inTurn(b, async () => {
      const done = b.over ? await worldDid(b, text)
        : canAct(b) && b.ready && text.length <= 120 && await doAct(b, await askAct(b, { text }));
      if (B !== b) { if (!done) { try { sessionStorage.setItem(WORDS, text); } catch (e) { /* a private window */ } } return; }
      if (done) { b.unsaid.delete(n); b.first.hidden = true; } else { b.unsaid.set(n, text); tell(b, { op: "send", n, text }); }
      drawState(b); lay(b);
    });
    fly(b); drawState(b); drawWords(b); lay(b);
  }
  // A phone's keyboard may go on with the word it had not finished when that was sent, and write it into the empty box
  // again (DGO-4462: «היי» in his conversation, and underlined in the box). The box lets go of the keyboard and is empty
  function unecho(b, e) {
    const was = b.echo; b.echo = null;
    if (!was || !e.isComposing || !echoed(was.word, b.box.value, Date.now() - was.at)) return;
    const stay = b.ctx.can() && !tooOld(b);                                         // where a focus would open his app in full, there is none
    if (stay) b.box.blur();
    b.box.value = ""; b.word = "";
    if (stay) b.box.focus({ preventScroll: true });
    b.echo = was;                                                                  // until the time is up it may come again
  }
  // the arrow flies off, and only then do the microphone and the camera come back to its place (azaria-bubble.css .hb-send.go)
  function fly(b) {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    clearTimeout(b.flying);
    b.send.classList.remove("go"); void b.send.offsetWidth; b.send.classList.add("go");   // sent again in mid-flight: it flies again
    b.flying = setTimeout(() => { b.flying = 0; b.send.classList.remove("go"); if (B === b) drawWords(b); }, FLY_MS);
  }

  /* ── what the phone does by itself (DGO-4438) ────────────────────────────────────────────── */
  const canAct = (b) => !b.over && !!b.ctx.act && !(b.ready && b.knows < 2);     // …and his page is one that can say what an act is
  // over a world a short thing said aloud may be an order there; a page of his from before it cannot say what it heard
  const mayOrder = (text) => !!text && text.length <= 80 && !/[?\n]/.test(text) && text.split(/\s+/).length <= 7;     // what is longer, or asks, is told to nobody but him
  const canOrder = (b, secs) => !!b.over && b.ready && b.knows >= 3 && secs <= ORDER_S;
  // what is said goes in the order it was said: while one thing is being asked about, the next waits behind it. Where the
  // bar does nothing by itself there is nobody to wait for, and it goes at once, as ever
  function inTurn(b, f) {
    if (!b.ctx.act && !b.over) return void f();
    b.line = b.line.then(f).catch(() => {});
  }
  // → the act these words, or this sound, ask for; null when they ask for none, or nobody said in time
  async function askAct(b, m) {
    for (const until = Date.now() + ACT_MS; !b.ready && B === b && Date.now() < until;) await new Promise((r) => setTimeout(r, 60));
    if (B !== b || !b.ready || !(m.words || canAct(b))) return null;
    const n = ++b.n;
    return new Promise((r) => {
      const done = (v) => { clearTimeout(late); b.acts.delete(n); r(v); }, late = setTimeout(() => done(null), ACT_MS);
      b.acts.set(n, done);
      post(b, { op: "act", n, ...m });
    });
  }
  // done on the phone, and said in a line; the bar then steps aside for what it opened. → false: not done, for Azaria to do
  async function doAct(b, a) {
    if (!a || B !== b || !b.ctx.act) return false;
    const ok = await Promise.resolve(b.ctx.act(a)).catch(() => false);
    if (!ok) return false;
    if (B !== b) return true;
    // the phone has it and has not said how it went: told as it is, and not asked of Azaria too — that would be twice
    if (ok === "late") { note(b, b.ctx.t("הבקשה הגיעה לטלפון, והוא עוד לא ענה.", "The phone has the request, and has not answered yet.")); return true; }
    note(b, a.say ? b.ctx.t(String(a.say.he || ""), String(a.say.en || "")).slice(0, 200) : b.ctx.t("בוצע", "Done")); b.note.classList.add("done"); lay(b); feel(b, "sent");
    setTimeout(() => { if (B === b && !b.rec && !b.box.value && !b.takes.length) setOpen(b, false); }, 1200);
    return true;
  }
  // a breath in his speech: the sound so far is asked about, while the recording goes on; endRec takes the answer. He
  // spoke again: it was no whole sentence, the answer is dropped (meter) and the next breath asks anew
  function ask(b, r) {
    r.ask = (async () => {
      await new Promise((x) => { r.a.addEventListener("dataavailable", x, { once: true }); setTimeout(x, 400); try { r.a.requestData(); } catch (e) { x(); } });
      return askAct(b, { voice: soundOf(r) });
    })();
  }
  const soundOf = (r) => new Blob(r.voice, { type: (r.a.mimeType || "audio/webm").split(";")[0] });
  // the message is on the screen in the instant it is sent: until his page has drawn it, the bar shows it itself
  function showFirst(b, text) { if (b.height > 0) return; b.first.textContent = text; b.first.hidden = false; }
  function fresh(b) {
    keep(null); b.height = 0; b.state = null; b.seen = 0;
    inTurn(b, () => { if (b.page && b.ready) post(b, { op: "new" }); });
    drawState(b); lay(b); b.box.focus();
  }
  function openFull(b) {
    const id = (b.state && b.state.id) || resume(kept(), b.ctx.agent.id, Date.now());
    keepWords(b);
    const inBar = b.open; if (inBar) setOpen(b, false, true);
    b.ctx.full(id, inBar);
  }
  function keepWords(b) { try { if (b.box.value.trim()) sessionStorage.setItem(WORDS, b.box.value); else sessionStorage.removeItem(WORDS); } catch (e) { /* a private window */ } }

  function note(b, text, act) {
    clearTimeout(b.noted);
    b.note.textContent = text || ""; b.note.hidden = !text; b.note.classList.remove("done");
    if (act) {
      const x = document.createElement("button"); x.type = "button"; x.className = "hb-go"; x.dataset.b = act.act; x.textContent = act.label; b.note.appendChild(x);
    } else if (text) b.noted = setTimeout(() => note(b, ""), 6000);
    if (b.open) lay(b);
  }

  /* ── how it looks now ────────────────────────────────────────────────────────────────────── */
  function drawWords(b) {
    const send = !!b.box.value.trim() || !!b.flying;
    b.pill.classList.toggle("has-words", !!b.box.value);
    b.box.dir = sideOf(b.box.value);
    b.box.style.unicodeBidi = /\n\s*$/.test(b.box.value) ? "isolate" : "";   // each line has its own side, but a new one, still empty, would be left-to-right: it keeps the box's
    b.pill.classList.toggle("can-send", send);
    b.send.hidden = !send;
    b.box.style.height = "auto";
    b.box.style.height = `${b.open || b.box.value ? Math.min(132, Math.max(24, b.box.scrollHeight)) : 24}px`;
    if (b.open) lay(b);
  }
  function drawState(b) {
    const s = b.state, on = !!(s && (s.working || s.taking)), t = b.ctx.t;
    // said, and not in his conversation yet: his page is on its way, or a new conversation is being opened (10 s, measured)
    const going = !on && !!(b.page || b.coming) && (b.unsaid.size > 0 || !!b.sending || (!b.ready && b.takes.length > 0)), work = going || on;
    b.pill.classList.toggle("working", work);
    // his mark comes alive while he works, and is his mark again when he is done (lineman.js, his app's own figure)
    // …and while something is being written, when his body answers that too (DGO-4562)
    const here = work || (b.written && !!b.box.value.trim());
    if (here && !b.man && root.Lineman && !matchMedia("(prefers-reduced-motion: reduce)").matches) figure(b);
    else if (!here && b.man) leave(b);
    const ttl = b.bar.querySelector(".hb-ttl"); if (ttl) ttl.textContent = (s && s.title) || "";
    const stop = b.bar.querySelector('[data-b="stop"]'); if (stop) stop.hidden = !(s && s.working && !s.taking);
    // closed, the bar says where things stand: he is at work, he asks, or the first words of what he answered
    const fresh = !!(s && s.said && s.seq > b.seen && !b.open), stuck = !b.open && !!((s && s.stuck) || (!work && b.takes.length));
    b.hint.textContent = stuck ? t("הקלטה מחכה לשליחה", "A recording is waiting to be sent") : going ? t("בדרך לעזריה…", "On its way to Azaria…") : work ? t("עזריה עובד…", "Azaria is working…") : s && s.asks && !b.open ? t("עזריה שואל שאלה", "Azaria has a question")
      : fresh ? s.said : s && s.id && !b.open ? t("להמשיך את השיחה עם עזריה", "Go on with the conversation") : s && s.id ? t("כתבו תשובה", "Write a reply") : b.hintWords;
    b.pill.classList.toggle("news", fresh || stuck || !!(s && s.asks && !b.open));
    tellState(b, work);
  }
  // what he does now, for his body in the world: he hears, he works, or he is at rest
  function tellState(b, work) { worldTold(b, "state", { does: b.rec && !b.rec.held ? "hears" : work ? "works" : "" }); }

  /* ── his body (DGO-4562) ─────────────────────────────────────────────────────────────────────
     His own page reads what is written, said and done, and says how he moves (`op: "body"`); here he only moves. A page
     from before it says nothing of a body, and he has his ten loops in turn, as before. */
  const bodyCfg = (b) => { if (b.body === undefined) try { b.body = JSON.parse(localStorage.getItem(BODY) || "null"); } catch (e) { b.body = null; } return b.body && b.body.on && root.AzariaBody && root.AzariaMoves ? b.body : null; };
  function figure(b) {
    const cfg = bodyCfg(b), seat = document.createElement("span"); seat.className = "hb-man"; clearTimeout(b.leaving); b.mark.replaceChildren(seat);
    if (!cfg) { b.man = root.Lineman.mount(seat, {}); return; }
    b.man = root.AzariaBody.mount(seat, { base: cfg.base, span: cfg.span, use: cfg.use });
    if (b.read && Date.now() - b.read.at < 30000) b.man.turn("u", { ...b.read.r }); else b.man.move("think");
  }
  // he goes back to his mark by himself, and then the mark stands there
  function leave(b) {
    const m = b.man; b.man = null;
    if (!m.rest) { m.stop(); b.mark.innerHTML = b.still; return; }
    m.rest(); b.leaving = setTimeout(() => { m.stop(); if (!b.man) b.mark.innerHTML = b.still; }, 700);
  }
  function bodyTold(b, m) {
    if (m.cfg && typeof m.cfg === "object") {
      const was = bodyCfg(b); b.body = m.cfg;
      try { localStorage.setItem(BODY, JSON.stringify(m.cfg)); } catch (e) { /* a private window: this page remembers */ }
      if (b.man && !!was !== !!bodyCfg(b)) { b.man.stop(); b.man = null; b.mark.innerHTML = b.still; } else if (b.man && b.man.set) for (const k of ["base", "span", "use"]) b.man.set(k, m.cfg[k]);
    }
    if (m.r && root.AzariaMoves && Object.hasOwn(root.AzariaMoves, m.r.move)) {
      if (b.over) b.over.told({ op: "body", role: m.role === "u" ? "u" : "a", move: m.r.move, energy: Number(m.r.energy) || 0, sure: Number(m.r.sure) || 0 });
      b.read = { r: m.r, at: Date.now() };
      if (m.role === "u" && b.box.value.trim()) b.written = true;
      if (b.man && b.man.turn) b.man.turn(m.role, { ...m.r });
    }
    drawState(b);
  }
  // a word that ended, or a moment's pause, goes to his page to be read
  function written(b) {
    clearTimeout(b.reading);
    const text = b.box.value, cfg = bodyCfg(b);
    if (!text.trim()) { if (b.written) { b.written = false; drawState(b); } return; }
    if (!cfg || !cfg.typing || !b.ready) return;
    b.reading = setTimeout(() => { if (B === b && b.ready && b.box.value.trim()) post(b, { op: "typing", text: b.box.value.slice(0, 600) }); }, /\s$/.test(text) ? 30 : 220);
  }

  /* ── the recorder ────────────────────────────────────────────────────────────────────────── */
  const kindOf = (kinds) => kinds.find((m) => MediaRecorder.isTypeSupported(m)) || "";
  function canRecord() { return !!(root.navigator && navigator.mediaDevices && navigator.mediaDevices.getUserMedia && root.MediaRecorder); }

  /* ── the camera: the main one first, a swipe across the picture switches (DGO-4359, msg 8426) ── */
  // what is asked of a camera: the side asked for where there is one (a laptop's only camera answers «ideal»); a switch
  // asks for the other side exactly, so a device with one camera says so instead of reopening the same one
  const camAsk = (facing, exact) => ({ facingMode: exact ? { exact: facing } : { ideal: facing }, width: { ideal: 960 }, height: { ideal: 720 } });
  // the picture is a mirror only for the selfie camera: the main one shows the world as it is, its writing readable.
  // A phone names its camera's side; a camera that names none is a computer's, facing the person — a mirror too
  function mirror(r) {
    const tr = r.view && r.view.srcObject && r.view.srcObject.getVideoTracks()[0], said = tr && tr.getSettings ? tr.getSettings().facingMode : "";
    r.view.classList.toggle("selfie", (said || "user") === "user");
  }
  // the camera's first frame, so the film takes its size (a camera that never shows one is filmed as it is, after 3 s)
  const framed = (v) => new Promise((done) => {
    if (v.videoWidth) return done();
    const t = setTimeout(done, 3000);
    v.addEventListener("loadedmetadata", () => { clearTimeout(t); done(); }, { once: true });
  });
  // THE FILM IS DRAWN FROM WHAT THE PICTURE SHOWS. A recorder's tracks may not change while it records — a switch of
  // camera would end the film. So the camera feeds the picture, the picture is drawn on a canvas frame by frame, and the
  // canvas (with the sound) is what is filmed: a switch changes only what the picture shows. → that stream, or null where
  // a canvas cannot be filmed (the camera is then filmed itself, and no switch is offered).
  function painted(r) {
    const v = r.view, c = document.createElement("canvas");
    if (!c.captureStream || !v.videoWidth || !v.videoHeight) return null;
    c.width = v.videoWidth; c.height = v.videoHeight;
    const g = c.getContext("2d");
    let last = 0;
    const draw = (at) => {
      if (r.shut) return;
      r.drawing = requestAnimationFrame(draw);
      if (at - last < 30 || r.held || !v.videoWidth) return;      // ~30 frames a second; a held film keeps its last
      last = at;
      const k = Math.max(c.width / v.videoWidth, c.height / v.videoHeight), w = v.videoWidth * k, h = v.videoHeight * k;
      g.drawImage(v, (c.width - w) / 2, (c.height - h) / 2, w, h);  // covers the frame, whatever the other camera's shape
    };
    r.drawing = requestAnimationFrame(draw);
    r.paint = c.captureStream(30);
    return new MediaStream([...r.paint.getVideoTracks(), ...r.stream.getAudioTracks()]);
  }
  // a swipe across the picture, sideways, switches camera; said once, the first time a video starts on this device
  function swipeable(b, r) {
    let x0 = null, y0 = 0;
    r.view.addEventListener("pointerdown", (e) => { x0 = e.clientX; y0 = e.clientY; });
    r.view.addEventListener("pointercancel", () => { x0 = null; });
    r.view.addEventListener("pointerup", (e) => {
      if (x0 === null) return;
      const dx = e.clientX - x0, dy = e.clientY - y0;
      x0 = null;
      if (Math.abs(dx) >= 40 && Math.abs(dx) > 1.5 * Math.abs(dy)) flip(b, r);
    });
    try {
      if (!localStorage.getItem(FLIP_SAID)) { localStorage.setItem(FLIP_SAID, "1"); note(b, b.ctx.t("החלקה על התמונה מחליפה מצלמה.", "Swipe across the picture to switch camera.")); }
    } catch (e) { /* a private window */ }
  }
  // a phone opens one camera at a time: the one on is let go first, and taken back when the other does not open
  async function flip(b, r) {
    if (r.flipping || r.held || r.ending || b.rec !== r) return;
    r.flipping = true;
    const t = b.ctx.t, want = r.facing === "user" ? "environment" : "user";
    // the other side exactly; the one taken back as it was first asked (a camera that names no side is still found)
    const ask = (side, exact) => navigator.mediaDevices.getUserMedia({ audio: false, video: camAsk(side, exact) });
    const was = r.view.srcObject;
    was.getTracks().forEach((x) => { x.onended = null; x.stop(); r.stream.removeTrack(x); });
    let s = null, err = null;
    try { s = await ask(want, true); } catch (e) { err = e; }
    // a camera just let go may not be free yet on some phones: asked once more, a moment later (the reader)
    if (!s && err && (err.name === "NotReadableError" || err.name === "AbortError")) {
      await new Promise((x) => setTimeout(x, 300));
      try { s = await ask(want, true); err = null; } catch (e) { err = e; }
    }
    if (s) r.facing = want;
    else {
      note(b, err && (err.name === "OverconstrainedError" || err.name === "NotFoundError")
        ? t("אין במכשיר הזה מצלמה נוספת.", "There is no other camera on this device.")
        : t("המצלמה לא הוחלפה. אפשר להחליק שוב.", "The camera did not switch. You can swipe again."));
      if (b.rec === r && !r.ending && !r.held) { try { s = await ask(r.facing, false); } catch (e) { s = null; } }
    }
    r.flipping = false;
    if (!s) { if (b.rec === r) hold(b, r); return; }               // no camera came back: what was filmed is kept
    if (b.rec !== r || r.ending || r.held) { s.getTracks().forEach((x) => x.stop()); return; }
    s.getVideoTracks().forEach((x) => { x.onended = () => { if (b.rec === r) hold(b, r); }; });
    r.view.srcObject = s; mirror(r); r.view.play().catch(() => {});
  }

  // the assistant's button (DGO-4357): the bar opens and listens. `wake`: heard («היי עזריה»), not pressed — nobody may
  // be holding the phone, so what was said waits a moment, where it can be dropped, before it goes
  function press(o) {
    const b = B;
    if (!b) return false;
    if (b.ctx.stays && !b.ctx.can()) { cannot(b); return true; }
    if (!b.ctx.can() || tooOld(b)) { b.ctx.full(""); return true; }     // his DGO does not answer: his tile says why
    setOpen(b, true); bringPage(b);
    if (b.rec) return true;                                         // pressed again while it listens: it listens
    if (canRecord()) record(b, "audio", { wait: o && o.wake ? WAKE_MS : 0 }); else b.box.focus();
    return true;
  }

  async function record(b, kind, hands) {
    if (b.rec) return;
    const t = b.ctx.t, video = kind === "video";
    // the main camera first, never the selfie one (DGO-4359, msg 8426: «מצלמה קדמית בברירת מחדל לא סלפי והחלפה בהחלקה»)
    const r = b.rec = { kind, stream: null, levels: [], shots: [], voice: [], film: [], acc: 0, since: 0, facing: "environment", hands: hands || null };
    setOpen(b, true); b.box.blur(); note(b, "");
    tell(b, { op: "warm" });                                        // the words of what he is about to say are heard sooner
    try {
      r.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: video ? camAsk(r.facing, false) : false });
    } catch (e) {
      if (b.rec === r) b.rec = null;
      const n = e && e.name;
      drawRec(b); lay(b);
      return note(b, n === "NotAllowedError" || n === "SecurityError"
        ? (video ? t("אין גישה למצלמה או למיקרופון. מאשרים אותן בהגדרות האתר בדפדפן ולוחצים שוב.", "No access to the camera or the microphone. Allow them in the site's settings and press again.")
          : t("אין גישה למיקרופון. מאשרים אותו בהגדרות האתר בדפדפן ולוחצים שוב.", "No access to the microphone. Allow it in the site's settings and press again."))
        : n === "NotFoundError" || n === "OverconstrainedError" ? (video ? t("לא נמצאה מצלמה במכשיר הזה.", "No camera on this device.") : t("לא נמצא מיקרופון במכשיר הזה.", "No microphone on this device."))
          : t("ההקלטה לא התחילה. אפשר לנסות שוב.", "The recording did not start. You can try again."));
    }
    if (b.rec !== r) { r.stream.getTracks().forEach((x) => x.stop()); return; }     // put away while the browser was asking
    // the sound is recorded on its own, video or not: the sound is what is heard into words
    const sound = new MediaStream(r.stream.getAudioTracks()), am = kindOf(SOUND);
    r.a = new MediaRecorder(sound, { ...(am ? { mimeType: am } : {}), audioBitsPerSecond: 48000 });
    r.a.ondataavailable = (e) => { if (e.data && e.data.size) r.voice.push(e.data); };
    r.a.start(1000);
    if (video) {
      r.view = document.createElement("video"); r.view.className = "hb-cam"; r.view.muted = true; r.view.playsInline = true; r.view.autoplay = true;
      r.view.srcObject = new MediaStream(r.stream.getVideoTracks()); mirror(r); b.stage.appendChild(r.view); r.view.play().catch(() => {});
      await framed(r.view);
      if (b.rec !== r || r.ending || r.held) return;               // put away, or stopped, while the camera woke
      const vm = kindOf(VIDEO);
      r.v = new MediaRecorder(painted(r) || r.stream, { ...(vm ? { mimeType: vm } : {}), audioBitsPerSecond: 48000, videoBitsPerSecond: 1500000 });
      r.v.ondataavailable = (e) => { if (e.data && e.data.size) r.film.push(e.data); };
      r.v.start(1000);
      if (r.paint) swipeable(b, r);
    }
    r.since = performance.now();
    r.stream.getTracks().forEach((x) => { x.onended = () => { if (b.rec === r) hold(b, r); }; });   // the microphone was taken away: what was said is kept
    meter(b, r); drawRec(b); lay(b); feel(b, "listen");
    try { r.awake = navigator.wakeLock && await navigator.wakeLock.request("screen"); } catch (e) { /* not offered here */ }
  }
  const secsOf = (r) => (r.acc + (r.since ? performance.now() - r.since : 0)) / 1000;
  // the recorders end, each with all it heard, and the microphone and the camera are let go
  const shut = (r) => r.shut || (r.shut = Promise.all([r.a, r.v].filter((x) => x && x.state !== "inactive")
    .map((x) => new Promise((done) => { x.onstop = done; setTimeout(done, 3000); try { x.stop(); } catch (e) { done(); } })))
    .then(() => [...r.stream.getTracks(), ...(r.view && r.view.srcObject ? r.view.srcObject.getTracks() : []), ...(r.paint ? r.paint.getTracks() : [])]
      .forEach((x) => { x.onended = null; x.stop(); })));                // a camera switched to, and the canvas filmed, too
  // stopped by itself — its longest, or the microphone went: nothing more is recorded, no light stays on, and what was
  // said waits for him to send or drop it
  function hold(b, r) {
    if (r.held) return;
    r.held = true; r.acc = secsOf(r) * 1000; r.since = 0;
    if (r.view) r.view.pause();                                     // the last picture stays, not a black field
    shut(r); drawRec(b);
  }
  function meter(b, r) {
    try {
      const Ctx = root.AudioContext || root.webkitAudioContext;
      r.ctx = new Ctx(); r.an = r.ctx.createAnalyser(); r.an.fftSize = 1024;
      r.ctx.createMediaStreamSource(r.stream).connect(r.an);
    } catch (e) { r.an = null; }
    const buf = new Float32Array(1024), wave = b.bar.querySelector(".hb-wave"), time = b.bar.querySelector(".hb-time");
    const live = b.ctx.press && r.kind === "audio" ? listening(b, r) : null;
    let last = 0, shot = 0;
    const loop = (at) => {
      if (b.rec !== r) return;
      r.raf = requestAnimationFrame(loop);
      if (live) live(at);
      if (at - last < 70) return;
      const dt = last ? Math.min(250, at - last) : 70;              // a page that slept is not a long sample
      last = at;
      const s = secsOf(r);
      if (time) time.textContent = clock(s);
      if (r.held) return;
      if (r.an) { r.an.getFloatTimeDomainData(buf); let q = 0; for (const v of buf) q += v * v; r.levels.push(Math.min(1, Math.sqrt(q / buf.length) * 5)); r.span = (r.span || 0) + dt; }
      if (wave && !live) drawWave(wave, r.levels);
      if (r.view && s >= shot && r.view.videoWidth) { shot = s + 3; picture(r); }
      if (r.hands && !r.held && !r.auto && r.kind === "audio" && canAct(b)) {
        if (!breath(r.levels, r.span / r.levels.length)) r.ask = null; else if (!r.ask) ask(b, r);
      }
      const end = r.hands && !r.auto ? finished(r.levels, r.span / r.levels.length) : "";   // the samples' own pace, never the clock's
      if (end === "send" && r.hands.wait) {
        hold(b, r); note(b, b.ctx.t("נשלח לעזריה בעוד רגע. הפח מבטל.", "Going to Azaria in a moment. The bin cancels."));
        r.auto = setTimeout(() => endRec(b, true), r.hands.wait);
        // a song asked for by name waits less, and can still be dropped: it is undone by one word
        if (r.ask) { const at = Date.now(); r.ask.then((a) => { if (a && b.rec === r && !r.ending) { clearTimeout(r.auto); r.auto = setTimeout(() => endRec(b, true), Math.max(0, WAKE_ACT_MS - (Date.now() - at))); } }); }
      } else if (end === "send") { r.hands = null; endRec(b, true); }
      else if (end === "none") { r.hands = null; endRec(b, false); feel(b, "none"); note(b, b.ctx.t("לא נשמעו מילים. אפשר לכתוב, או ללחוץ על המיקרופון.", "No words were heard. Write, or press the microphone.")); }
      if (s >= (r.kind === "video" ? MAX_VIDEO : MAX_SOUND)) { hold(b, r); note(b, b.ctx.t("זה האורך המרבי. אפשר לשלוח.", "This is the longest it can be. You can send it.")); }
    };
    r.raf = requestAnimationFrame(loop);
  }
  // a picture of the video every three seconds: what a model sees of it
  function picture(r) {
    const w = Math.min(960, r.view.videoWidth), c = document.createElement("canvas");
    c.width = w; c.height = Math.round(w * r.view.videoHeight / r.view.videoWidth);
    try { c.getContext("2d").drawImage(r.view, 0, 0, c.width, c.height); c.toBlob((x) => { if (x) r.shots.push(x); }, "image/jpeg", 0.8); } catch (e) { /* no frame yet */ }
  }
  // At a press he is seen listening (DGO-4506): a hand at the ear, leaning in as the voice rises, and the voice itself as
  // one line, three soft waves that rise and settle — every frame, where the samples come 14 times a second. The light at
  // the foot of the screen (azaria-bubble.css .hb-glow) breathes with it, by --lvl. → what draws a frame; nothing moves for who asked for less motion
  function listening(b, r) {
    const c = b.bar.querySelector(".hb-wave"), seat = b.bar.querySelector(".hb-ear"), g = c && c.getContext("2d");
    if (!g) return null;
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches, ink = getComputedStyle(c).color;
    const WAVES = [[1.4, 0.5, 0.0019, 0.22], [2.2, 0.72, -0.0026, 0.42], [1.8, 1, 0.0034, 1]];   // how many, how high, how fast, how strong
    let lift = 0;
    return (at) => {
      const w = c.clientWidth, h = c.clientHeight, d = Math.min(3, root.devicePixelRatio || 1), now = r.held ? 0 : Math.min(1, (r.levels[r.levels.length - 1] || 0) * 1.7);
      if (!w) return;
      lift += (now - lift) * (now > lift ? 0.26 : 0.07);
      b.bar.style.setProperty("--lvl", lift.toFixed(3));
      if (seat && root.Lineman) man(seat, { lx: -0.3, rx: 0.34, sp: 7 + lift * 9, hd: 12 + (calm ? 0 : Math.sin(at / 640) * 3), la: -12, lf: -4, ra: 82, rf: 206 });
      if (c.width !== Math.round(w * d) || c.height !== Math.round(h * d)) { c.width = Math.round(w * d); c.height = Math.round(h * d); }
      g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h);
      g.strokeStyle = ink; g.lineWidth = 2.25; g.lineCap = g.lineJoin = "round";
      for (const [k, high, fast, alpha] of WAVES) {
        g.globalAlpha = alpha; g.beginPath();
        for (let x = 0; x <= w; x += 2) {
          const u = x / w, y = h / 2 + Math.sin(u * Math.PI * 2 * k + (calm ? 0 : at * fast)) * (1.2 + lift * (h / 2 - 3)) * high * Math.sin(Math.PI * u) ** 2;
          if (x) g.lineTo(x, y); else g.moveTo(x, y);
        }
        g.stroke();
      }
      g.globalAlpha = 1;
    };
  }
  // his figure in one pose of the bar's own (lineman.js draws the shapes; its loops are what he does while he works)
  function man(seat, pose) {
    const L = root.Lineman, sh = L.shapes({ pose: { x: 0, up: 0, ly: 0, ry: 0, lk: 1, rk: 1, ...pose }, k: 0 }, L.W);
    if (!seat.firstChild) seat.innerHTML = `<svg viewBox="${L.VIEW.join(" ")}" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="${L.W}" stroke-linecap="round" stroke-linejoin="round"/><rect fill="currentColor"/></svg>`;
    const [body, head] = seat.firstChild.children;
    body.setAttribute("d", sh.body); for (const n in sh.head) head.setAttribute(n, sh.head[n]);
  }
  function drawWave(c, levels) {
    const w = c.clientWidth, h = c.clientHeight, d = Math.min(2, root.devicePixelRatio || 1);
    if (!w) return;
    if (c.width !== Math.round(w * d) || c.height !== Math.round(h * d)) { c.width = Math.round(w * d); c.height = Math.round(h * d); }
    const g = c.getContext("2d"), bar = 3, step = 5, n = Math.floor(w / step), rtl = getComputedStyle(c).direction === "rtl";
    g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h); g.fillStyle = getComputedStyle(c).color;
    for (let i = 0; i < n; i++) {
      const v = levels[levels.length - 1 - i] || 0, bh = Math.max(3, v * h), x = rtl ? i * step : w - (i + 1) * step;   // the newest at the line's end, by the send button
      g.beginPath(); if (g.roundRect) g.roundRect(x, (h - bh) / 2, bar, bh, 1.5); else g.rect(x, (h - bh) / 2, bar, bh); g.fill();
    }
  }
  function drawRec(b) {
    const r = b.rec;
    b.pill.classList.toggle("recording", !!r); b.pill.classList.toggle("filming", !!r && r.kind === "video"); b.pill.classList.toggle("held", !!r && !!r.held);
    if (r) { const x = b.bar.querySelector(".hb-time"); if (x) x.textContent = clock(secsOf(r)); }
    if (b.over) drawState(b);
  }
  async function endRec(b, send) {
    const r = b.rec; if (!r || r.ending) return;
    if (!r.stream) { b.rec = null; drawRec(b); lay(b); return; }                     // still asking for the microphone
    r.ending = true; clearTimeout(r.auto);
    const secs = secsOf(r);
    if (send && r.view && !r.shots.length) { picture(r); await new Promise((x) => setTimeout(x, 120)); }
    cancelAnimationFrame(r.raf);
    await shut(r);
    try { if (r.ctx) r.ctx.close(); if (r.awake) r.awake.release(); } catch (e) { /* closed */ }
    if (r.view) { r.view.srcObject = null; r.view.remove(); }
    if (b.rec === r) b.rec = null;
    drawRec(b);
    if (send && r.voice.length && secs >= 0.6) {
      const take = { op: "take", rid: nameOf(), secs, peaks: peaks(r.levels, 34), voice: soundOf(r),
                     ...(r.film.length ? { video: new Blob(r.film, { type: (r.v.mimeType || "video/webm").split(";")[0] }), shots: spread(r.shots, 4) } : {}) };
      b.takes.push(take);
      // is it one plain thing? Asked already in the breath that ended it, or now; until then it waits its turn here, whole
      const there = r.kind === "audio" && canOrder(b, secs);
      if (r.kind === "audio" && (there || canAct(b))) {
        b.asked.add(take);
        inTurn(b, async () => {
          const done = there ? await worldDid(b, await askAct(b, { voice: take.voice, words: true })).catch(() => false)
            : await doAct(b, await (r.ask || askAct(b, { voice: take.voice }))).catch(() => false);
          b.asked.delete(take);
          if (done) { b.takes = b.takes.filter((x) => x !== take); b.first.hidden = true; }
          if (B !== b) return;
          nextTake(b); drawState(b); lay(b);
        });
      }
      showFirst(b, `${r.kind === "video" ? b.ctx.t("סרטון", "Video") : b.ctx.t("הקלטה", "Recording")} · ${clock(secs)}`);
      if (b.ready) nextTake(b); else bringPage(b);
      feel(b, "sent"); drawState(b);
    } else if (send) note(b, b.ctx.t("ההקלטה קצרה מדי. מדברים, ואז לוחצים על השליחה.", "That was too short. Speak, then press send."));
    lay(b);
  }
  const nameOf = () => (root.crypto && crypto.randomUUID ? crypto.randomUUID() : Array.from(crypto.getRandomValues(new Uint8Array(16)), (x) => x.toString(16).padStart(2, "0")).join(""));
  // one recording goes in at a time; the next waits here, whole, until the one before it was heard
  function nextTake(b) {
    if (!b.ready || b.sending || !b.takes.length || b.asked.has(b.takes[0]) || (b.state && (b.state.taking || b.state.stuck))) return;
    b.sending = b.takes.shift();
    post(b, b.sending);
  }

  /* ── what the bubble is made of ──────────────────────────────────────────────────────────── */
  // SEND (DGO-4441, msgs 8714, 8772): Azaria's standing line with two arms open from its head — an arrow up, as send is
  // in his own app, and the same in either direction of writing. How it opens and flies off: azaria-bubble.css .hb-send.
  const HB_SEND = '<svg class="ic-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" ' +
    'stroke-linejoin="round" aria-hidden="true"><path d="M12 4.4V19.8"/><path class="arm-r" d="M12 4.4V13"/><path class="arm-l" d="M12 4.4V13"/></svg>';
  // THE BAR IS LIVE (DGO-3816, msg 8183): his words are written in it, the conversation rolls inside it (.hb-stage) and the
  // bar grows to hold it, the mic and the camera record in it (.hb-recbar). Only his mark leaves, for the same conversation
  // in his app. The two links stay links: a browser that cannot record goes to the recorder.
  // One drawing for whoever holds the bubble (DGO-4648, msg 9240). It is handed names and addresses, already escaped:
  // `who`, `mark`, `open`/`tip` (his app), `rec` (the recorder: name, icon, audio, video; null = no mic and no camera),
  // `hears` (the assistant's sheet says that it listens), `glow` (…and its light), and the holder's `t` and `icon`.
  function html({ who, mark, open, tip, rec, hears, glow, t, icon }) {
    const voice = t(`הקלטה קולית ל${who}`, `Voice message to ${who}`), video = t(`סרטון ל${who}`, `Video to ${who}`);
    const btn = (cls, act, ic, name) => `<button type="button" class="${cls}" data-b="${act}" aria-label="${name}" title="${name}">${ic === "stop" ? '<i class="hb-sq" aria-hidden="true"></i>' : ic === "send" ? HB_SEND : icon(ic)}</button>`;
    return `<div class="hbar"><div class="hb-pill" role="group" aria-label="${t(`${who} מהמסך הראשי`, `${who} from the home screen`)}">` +
      `<div class="hb-head"><span class="hb-ttl" dir="auto"></span>${btn("hb-ic", "stop", "stop", t(`לעצור את ${who}`, `Stop ${who}`))}` +
      `${btn("hb-ic", "new", "plus", t("שיחה חדשה", "New conversation"))}${btn("hb-ic", "close", "chevron", t("סגירה", "Close"))}</div>` +
      `<div class="hb-stage"><div class="hb-first" dir="auto" hidden></div></div><div class="hb-note" role="status" hidden></div>` +
      `<div class="hb-row"><a class="hb-ask" href="${open}" title="${tip}" aria-label="${t(`פתיחת ${who} במסך מלא`, `Open ${who} in full`)}">` +
      `<span class="logo hb-mark" aria-hidden="true">${mark}</span></a>` +
      `<label class="hb-field"><span class="hb-hint">${t(`כתבו ל${who}, או דברו איתו`, `Write or talk to ${who}`)}</span>` +
      `<textarea class="hb-box" rows="1" enterkeyhint="enter" aria-label="${t(`הודעה ל${who}`, `A message to ${who}`)}"></textarea></label>` +
      (rec ? `<a class="hb-act" data-rec="audio" href="${rec.audio}" aria-label="${voice}" title="${rec.name}: ${voice}">${icon(rec.icon)}</a>` : "") +
      (rec ? `<a class="hb-act hb-vid" data-rec="video" href="${rec.video}" aria-label="${video}" title="${rec.name}: ${video}">${icon("video")}</a>` : "") +
      `<button type="button" class="hb-send" hidden aria-label="${t("שליחה", "Send")}" title="${t("שליחה", "Send")}">${HB_SEND}</button></div>` +
      (hears ? `<div class="hb-hear" role="status"><span class="hb-ear" aria-hidden="true"></span><b>${t("אני מקשיב", "I'm listening")}</b></div>` : "") +
      `<div class="hb-recbar">${btn("hb-ic hb-drop", "drop", "trash", t("מחיקת ההקלטה", "Discard the recording"))}<span class="hb-dot" aria-hidden="true"></span>` +
      `<span class="hb-time" dir="ltr">0:00</span><canvas class="hb-wave" aria-hidden="true"></canvas>${btn("hb-send", "done", "send", t(`שליחה ל${who}`, `Send to ${who}`))}</div>` +
      `</div>${glow ? '<i class="hb-glow" aria-hidden="true"></i>' : ""}</div>`;
  }

  root.BinaBubble = { html, mount, drop, press, over, can: () => !!B && B.ctx.can(), close: () => { if (B && B.open && !(B.over && B.rec)) setOpen(B, false); }, isOpen: () => !!(B && B.open), unsent: () => !!B && unsent(B), _rules: { resume, roomFor, covered, sideOf, echoed, clock, peaks, spread, camAsk, finished, breath, actOf, mayOrder } };
  if (root.addEventListener && root.document) listen();
})(typeof window !== "undefined" ? window : globalThis);
