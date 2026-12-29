/* «פגישות» — home.js: the centre of the office's meetings and the work they create (…/flow/). A new meeting under a
   name seen before it opens (the next room of each series one tap away, with its «הכנה»: what the meeting before it
   left open), what is on now, every meeting by day, what waits for a person to approve, and one search over
   everything that was ever said, decided or assigned. */
/* The name «פגישה חדשה» starts with (the owner, msg 2857: «ברירת מחדל פגישה חדשה צריך להיות על הבא בסדרה הראשון»).
   Pure, so node tests it (apps/meet/start/test_flow_client.mjs). `next`: the series' next rooms, the series met most
   recently first (the chips, left to right); `suggested`: the random name; `chosen`: the person typed in the field or
   picked a chip («שם חדש» included); `value`: what the field holds; `focused`: the person is in it. */
(function (root) {
  "use strict";
  function roomDefault(next, suggested, chosen, value, focused) {
    if (!chosen) return (next && next[0] && next[0].room) || suggested;
    return !String(value || "").trim() && !focused ? suggested : value;   // an empty field the person left: the name back
  }
  if (typeof module !== "undefined" && module.exports) module.exports = { roomDefault };
  if (root && root.MF) root.MF.roomDefault = roomDefault;
})(typeof window !== "undefined" ? window : globalThis);
(() => {
  "use strict";
  if (typeof window === "undefined") return;               // node reads roomDefault above (the test), never the page
  const MF = window.MF;

  MF.Home = function Home(app, where) {
    const { esc, ic, fmt, L } = MF;
    const timers = [];
    let dead = false, data = null, inbox = null, view = ["meetings", "tasks", "decisions"].includes(where.view) ? where.view : "meetings";
    // waitBy: what waits for approval, per meeting, from the inbox; inboxWhole: the inbox answered, and in full (all=1
    // stops at 2,000) — otherwise a row says the meeting index's own count (counts.proposed), as it did before
    let hue = MF.people({}), waitBy = {}, inboxWhole = false;
    document.title = L("פגישות", "Meetings");

    app.innerHTML = `<div class="pg mf-home">
      <header class="pg-head">
        <div><h1>${L("פגישות", "Meetings")}</h1><div class="pg-sub">${L("כל פגישה במקום אחד — מההקלטה, דרך כל מילה, ועד ההחלטות והמשימות", "Every meeting in one place — from the recording, through every word, to the decisions and tasks")}</div></div>
        <div class="pg-actions"><a class="btn ghost sm" href="${esc(MF.url("flow/?v=settings"))}" data-go title="${L("שפות התמלול וסדרן", "The transcription languages and their order")}">${ic("settings")}<span>${L("הגדרות", "Settings")}</span></a></div>
      </header>
      <form class="mf-newmeet" data-room-form novalidate>
        <label class="mf-newmeet-l" for="mf-room-name">${ic("video")}<b>${L("פגישה חדשה", "New meeting")}</b><span class="muted small">${L("בשם שרואים כאן — אפשר לשנות לפני הפתיחה", "Under the name shown here — change it before you open")}</span></label>
        <div class="mf-newmeet-row"><input id="mf-room-name" name="room" dir="ltr" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="go" aria-describedby="mf-room-err"><button class="btn" type="submit" title="${L("פתיחת הפגישה בשם הזה, כמארח, בחלון חדש", "Open the meeting under this name, as its host, in a new window")}">${ic("video")}<span>${L("פתיחה", "Open")}</span></button><button class="btn ghost" type="button" data-prep title="${L("הדף של הפגישה הזו לפני שהיא מתחילה: הקישור לאורחים, ומה שנשאר פתוח מהפגישה הקודמת בסדרה", "This meeting's page before it starts: the link for guests, and what the previous meeting of the series left open")}">${ic("calendar")}<span>${L("הכנה", "Prepare")}</span></button></div>
        <div class="mf-newmeet-pick" role="group" aria-label="${L("שם לפגישה", "A name for the meeting")}"></div>
        <output id="mf-room-err" class="mf-room-err" aria-live="polite"></output>
      </form>
      <label class="mf-bigsearch"><span class="mf-vh">${L("חיפוש בכל הפגישות", "Search all meetings")}</span>${ic("search")}<input type="search" placeholder="${L("חיפוש בכל הפגישות — מילה, שם, החלטה, משימה", "Search all meetings — a word, a name, a decision, a task")}" autocomplete="off" enterkeyhint="search" value="${esc(where.q)}"><output class="muted small" aria-live="polite"></output></label>
      <div class="mf-home-body"><div class="mf-loading" role="status"><span class="mf-spin"></span><span>${L("טוען…", "Loading…")}</span></div></div>
    </div>`;
    const body = app.querySelector(".mf-home-body"), input = app.querySelector(".mf-bigsearch input"), out = app.querySelector(".mf-bigsearch output");
    // «פגישה חדשה» (DGO-1632, the owner 2026-11-09: «הפגישה החדשה הוא ממציא לבד … זה מבלבל מאוד»): ONE way in, with
    // the name in the field before anything opens. The default is a name nobody guesses — the room's name is the
    // guests' key (server.py) — made ONCE, in the server's own shape (bina-<yymmdd>-<six letters>, new_room(), on the
    // office's date). The owner, msg 2857: the default is the next room of the series met most recently (exf107: the
    // series the centre reads) — the first chip, shown as chosen — while the person has not typed or picked; with no
    // series, that random name. «שם חדש» makes another random one; what the person typed or picked stays
    // (MF.roomDefault). «פתיחה»: the host's
    // door r/<room>, in a new window; «הכנה»: that meeting's own page before it starts (its guest link, what the
    // meeting before it left open). Jitsi refuses / ? & : " ' % # in a room's name.
    const roomForm = app.querySelector("[data-room-form]"), roomIn = roomForm.querySelector("input"), roomErr = roomForm.querySelector("output");
    const fresh = () => {
      const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem", year: "2-digit", month: "2-digit", day: "2-digit" }).format(new Date()).replace(/\D/g, "");
      const r = crypto.getRandomValues(new Uint32Array(6)), abc = "abcdefghijklmnopqrstuvwxyz";
      return `bina-${day}-` + Array.from(r, (x) => abc[x % 26]).join("");
    };
    let suggested = fresh(), picks = [], chosen = false;      // chosen: the person typed or picked — the field is theirs
    roomIn.value = suggested;
    roomIn.addEventListener("input", () => { chosen = true; pickDraw(); });
    roomForm.querySelector(".mf-newmeet-pick").addEventListener("click", (e) => {
      const b = e.target.closest("[data-name]"); if (!b) return;
      chosen = true;
      roomIn.value = b.dataset.name === "*" ? (suggested = fresh()) : b.dataset.name;
      roomIn.removeAttribute("aria-invalid"); roomErr.textContent = "";
      pickDraw();
    });
    function pickDraw() {
      const v = roomIn.value.trim().toLowerCase();
      roomForm.querySelector(".mf-newmeet-pick").innerHTML = (picks.length ? `<span class="muted small">${L("הבאה בסדרה:", "Next in the series:")}</span>${picks.map((x) => `<button type="button" class="mf-chip" data-name="${esc(x.room)}" aria-pressed="${x.room === v}" title="${esc(`${L("אחרי", "After")} ${x.last.title || x.last.room}`)}"><bdi dir="ltr">${esc(x.room)}</bdi>${x.open ? `<span class="n wait" title="${L("משימות פתוחות מהפגישה הקודמת", "Open tasks from the previous meeting")}">${MF.num(x.open)}</span>` : ""}</button>`).join("")}` : "")
        + `<button type="button" class="mf-chip quiet" data-name="*" title="${L("שם חדש שאיש לא ינחש", "A new name nobody will guess")}">${ic("plus")}${L("שם חדש", "New name")}</button>`;
    }
    // the series' next rooms, from the meetings: the chips, and the field's default until the person chooses (msg 2857)
    function suggest(next) {
      picks = next.slice(0, 4);
      roomIn.value = MF.roomDefault(picks, suggested, chosen, roomIn.value, document.activeElement === roomIn);
      pickDraw();
    }
    suggest([]);
    // the name as Jitsi takes it, or null with the reason said beside the field
    function roomName() {
      const name = roomIn.value.normalize("NFKC").trim().toLowerCase();
      const bad = !name ? L("כתבו שם לחדר", "Write a name for the room") : name.length > 200 || /[\/?&:"'%#\s]/.test(name) ? L("בלי רווחים ובלי / ? & : \" ' % #", "No spaces, and none of / ? & : \" ' % #") : "";
      roomErr.textContent = bad;
      if (bad) { roomIn.setAttribute("aria-invalid", "true"); roomIn.focus(); return null; }
      roomIn.removeAttribute("aria-invalid"); return name;
    }
    roomForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const name = roomName(); if (!name) return;
      // the name stays: «הכנה» now gives this room's guest link, and «שם חדש» starts another
      MF.openRoom(MF.url("r/" + encodeURIComponent(name)));     // EXU-58: here in the office's frame, else a window
    });
    // a meeting's page takes a narrower name than Jitsi (server.py FLOW_ROOM_RE): Latin letters, digits and . _ -
    roomForm.querySelector("[data-prep]").addEventListener("click", () => {
      const name = roomName(); if (!name) return;
      if (!/^[a-z0-9][a-z0-9._-]{0,62}$/.test(name)) { roomErr.textContent = L("לדף ההכנה: אותיות באנגלית, ספרות ו־. _ - בלבד, עד 63 תווים", "For the preparation page: only English letters, digits and . _ -, up to 63 characters"); roomIn.setAttribute("aria-invalid", "true"); return; }
      MF.go(MF.roomUrl(name));
    });


    async function load() {
      try {
        const [m, i] = await Promise.all([MF.api("flow/api/meetings"), MF.api("flow/api/inbox?all=1").catch(() => null)]);
        data = m || { meetings: [], live: [] }; inbox = (i && i.items) || [];
        inboxWhole = !!i && inbox.length < 2000;
      } catch (e) {
        body.innerHTML = `<div class="callout warn"><b>${L("הפגישות לא נטענו", "The meetings didn't load")}</b><p>${esc(e.message)}</p><button class="btn sm" type="button" data-retry>${L("לנסות שוב", "Try again")}</button></div>`;
        body.querySelector("[data-retry]").onclick = load; return;
      }
      if (dead) return;
      const names = {}; for (const m of data.meetings || []) for (const p of m.people || []) names[p] = names[p] || null;
      hue = MF.people(names);
      if (input.value.trim().length >= 2) search(); else render();
    }

    /* ---------- the centre ---------- */
    function render() {
      const ms = data.meetings || [], live = data.live || [];
      const byRoom = Object.fromEntries(ms.map((m) => [m.room, m]));
      // waiting = proposed, or edited and not yet approved (as the tabs and the server's counts_of read it)
      const waiting = inbox.filter((r) => r.state === "proposed" || r.state === "edited");
      waitBy = {}; for (const r of waiting) waitBy[r.room] = (waitBy[r.room] || 0) + 1;
      // what comes next in a series: the newest meeting of a series + 1, when the series has more than one meeting
      const series = {};
      for (const m of ms) if (m.n != null && m.series) (series[m.series] = series[m.series] || []).push(m);
      const next = Object.entries(series).filter(([, a]) => a.length > 1).map(([s, a]) => {
        const last = a.slice().sort((x, y) => y.n - x.n)[0];
        const room = s + (last.n + 1);
        if (byRoom[room] || live.some((l) => l.room === room)) return null;
        const open = inbox.filter((r) => r.room === last.room && r.kind === "task" && r.state !== "approved" && r.state !== "rejected").length;
        return { room, last, open };
      }).filter(Boolean).sort((a, b) => (+b.last.start_ts || 0) - (+a.last.start_ts || 0));
      suggest(next);
      const days = [];
      for (const m of ms) { const d = MF.day(m.start_ts || m.started, data.now); const g = days.find((x) => x.d === d); g ? g.rows.push(m) : days.push({ d, rows: [m] }); }
      const seg = [["meetings", L("פגישות", "Meetings"), ms.length], ["tasks", L("משימות", "Tasks"), inbox.filter((r) => r.kind === "task").length], ["decisions", L("החלטות", "Decisions"), inbox.filter((r) => r.kind === "decision").length]];
      body.innerHTML = `
        ${live.length ? `<section class="mf-home-sec"><h2 class="mf-h2"><i class="mf-pulse"></i>${L("עכשיו בשידור", "Live now")}</h2><div class="mf-cards live">${live.map((l) => `
          <article class="mf-card mf-livecard"><div class="mf-livecard-h">${MF.statePill("live")}<b dir="auto">${esc((byRoom[l.key || l.room] || {}).title || l.room)}</b></div>
            <p class="muted small">${l.since ? `${L("התחילה", "Started")} ${esc(MF.ago(l.since))}` : ""}${l.people ? ` · ${L(`${MF.num(l.people)} משתתפים`, MF.count(l.people, "participant"))}` : ""}${l.recording === "on" ? L(" · מוקלטת", " · recording") : ""}</p>
            ${(l.names || []).length ? `<div class="mf-people">${l.names.slice(0, 8).map((n) => MF.avatar(n, hue(n))).join("")}<span class="mf-people-n">${esc(l.names.slice(0, 3).join(", "))}</span></div>` : ""}
            <footer><a class="btn sm" href="${esc(MF.url("r/" + encodeURIComponent(l.room)))}" target="_blank" rel="noopener" data-call>${ic("video")}<span>${L("הצטרפות", "Join")}</span></a><a class="btn sm ghost" href="${esc(MF.roomUrl(l.key || l.room))}" data-go>${ic("eye")}<span>${L("צפייה חיה", "Watch live")}</span></a></footer></article>`).join("")}</div></section>` : ""}
        <section class="mf-home-sec">
          <div class="mf-seg mf-homeseg" role="tablist" aria-label="${L("תצוגה", "View")}">${seg.map(([k, h, n]) => `<button type="button" role="tab" data-view="${k}" aria-selected="${view === k}">${h}<span class="n">${MF.num(n)}</span></button>`).join("")}</div>
          <div class="mf-home-view"></div>
        </section>
        ${waiting.length && view === "meetings" ? `<section class="mf-home-sec mf-waitsec"><h2 class="mf-h2">${ic("inbox")}${L("ממתין לאישור", "Waiting for approval")}<span class="n wait">${MF.num(waiting.length)}</span></h2>
          <div class="mf-items mf-inbox">${waiting.slice(0, 3).map((r) => card(r, byRoom)).join("")}</div>
          ${waiting.length > 3 ? `<button class="btn sm ghost" type="button" data-view="${waiting.some((r) => r.kind === "task") ? "tasks" : "decisions"}">${L(`לכל ${MF.num(waiting.length)} הממתינים`, `All ${MF.num(waiting.length)} waiting`)}</button>` : ""}</section>` : ""}`;
      const v = body.querySelector(".mf-home-view");
      if (view === "meetings") v.innerHTML = days.length ? days.map((g) => `<div class="mf-day"><h3 class="mf-day-h">${esc(g.d)}</h3><div class="mf-rows">${g.rows.map(row).join("")}</div></div>`).join("")
        : `<div class="mf-empty big">${ic("video")}<p><b>${L("עוד אין פגישות.", "No meetings yet.")}</b> ${L("פגישה שמוקלטת מופיעה כאן מעצמה — בשידור בזמן שהיא מתקיימת, ואחריה עם ההקלטה והתמלול.", "A recorded meeting appears here by itself — live while it is on, and afterwards with its recording and transcript.")}</p><button class="btn" type="button" data-first title="${L("פתיחת הפגישה בשם שבכרטיס «פגישה חדשה», כמארח, בחלון חדש", "Open the meeting under the name in the New meeting card, as its host, in a new window")}">${ic("plus")}<span>${L("פגישה ראשונה", "First meeting")}</span></button></div>`;
      else work(v, view === "tasks" ? "task" : "decision", byRoom);
    }
    function row(m) {
      const c = m.counts || {};
      const st = MF.STATE[m.state] || {};
      return `<a class="mf-row" href="${esc(MF.roomUrl(m.room))}" data-go data-state="${esc(m.state)}">
        <span class="mf-row-time" dir="ltr">${esc(MF.clock(m.start_ts || m.started))}</span>
        <span class="mf-row-main"><b dir="auto">${esc(m.title || m.room)}</b>
          <span class="mf-row-meta">${m.length_min ? `<span>${esc(MF.fmtLen(m.length_min * 60))}</span>` : ""}${(m.people || []).length ? `<span class="mf-people sm">${m.people.slice(0, 4).map((p) => MF.avatar(p, hue(p))).join("")}<span class="mf-people-n">${esc(m.people.slice(0, 3).join(", "))}</span></span>` : ""}${(m.tags || []).filter((t) => t[1] === "bad").map((t) => `<span class="mf-tag" data-tone="bad">${esc(t[0])}</span>`).join("")}</span></span>
        <span class="mf-row-counts">${c.decisions ? `<span title="${L("החלטות", "Decisions")}">${ic("flag")}${MF.num(c.decisions)}</span>` : ""}${c.tasks ? `<span title="${L("משימות", "Tasks")}">${ic("task")}${MF.num(c.tasks)}</span>` : ""}${(inboxWhole ? waitBy[m.room] : c.proposed) ? `<span class="wait" title="${L("ממתינים לאישור", "Waiting for approval")}">${MF.num(inboxWhole ? waitBy[m.room] : c.proposed)} ${L("ממתינים", "waiting")}</span>` : ""}</span>
        <span class="mf-state" data-tone="${esc(st.tone || "muted")}" title="${esc(st.hint || "")}">${st.tone === "live" ? '<i class="mf-pulse"></i>' : ""}${esc(st.he || m.state)}</span>
        ${ic("chevronL", "mf-go")}
      </a>`;
    }
    function card(r, byRoom) {
      const meet = byRoom[r.room] || { room: r.room, title: r.title || r.room };
      const v = MF.itemView(r.kind, Object.assign({ id: r.id, who: r.owner }, r), 0, {});
      v.state = r.state === "edited" ? "proposed" : r.state || "proposed"; v.plane = r.plane || null;
      if (r.fields) { if (r.fields.text) v.text = r.fields.text; if (r.fields.owner) v.owner = r.fields.owner; if (r.fields.due) v.due = r.fields.due; v.edited = true; }
      return MF.itemCard(v, { meeting: meet, compact: true });
    }
    function work(v, kind, byRoom) {
      let f = MF.store.get("hw:" + kind, "proposed");
      const draw = () => {
        const rows = inbox.filter((r) => r.kind === kind);
        const n = (s) => rows.filter((r) => (s === "all" ? true : (r.state === "edited" ? "proposed" : r.state) === s)).length;
        const shown = rows.filter((r) => f === "all" || (r.state === "edited" ? "proposed" : r.state) === f);
        v.innerHTML = `<div class="mf-work-bar"><div class="mf-seg sm" role="tablist">${[["proposed", L("ממתין", "Waiting")], ["approved", L("אושרו", "Approved")], ["rejected", L("נדחו", "Rejected")], ["all", L("הכול", "All")]].map(([s, h]) => `<button type="button" role="tab" data-hf="${s}" aria-selected="${f === s}">${h}<span class="n">${MF.num(n(s))}</span></button>`).join("")}</div></div>
          <div class="mf-items">${shown.slice(0, 300).map((r) => card(r, byRoom)).join("") || `<div class="mf-empty">${ic(kind === "task" ? "task" : "flag")}<p>${rows.length ? L("אין פריטים במצב הזה.", "Nothing in this state.") : kind === "task" ? L("עוד אין משימות מפגישות.", "No tasks from meetings yet.") : L("עוד אין החלטות מפגישות.", "No decisions from meetings yet.")}</p></div>`}</div>`;
      };
      v.onclick = (e) => { const b = e.target.closest("[data-hf]"); if (b) { f = b.dataset.hf; MF.store.set("hw:" + kind, f); draw(); } };
      draw();
    }
    // approve / reject / edit from the centre: the same cards and the same server calls as inside a meeting
    MF.bindItems(body, (cardEl) => {
      const room = cardEl && cardEl.dataset.room;
      return {
        room, stage: null, people: [],
        find: (key) => { const [kind, id] = key.split(":"); const r = inbox.find((x) => x.room === room && x.kind === kind && String(x.id) === id); return r ? Object.assign(MF.itemView(kind, Object.assign({ id: r.id, who: r.owner }, r), 0, {}), { state: r.state === "edited" ? "proposed" : r.state }) : null; },
        store: (key, item) => { const [kind, id] = key.split(":"); const r = inbox.find((x) => x.room === room && x.kind === kind && String(x.id) === id); if (r && item) { r.state = item.state || r.state; if (item.plane) r.plane = item.plane; if (item.fields) r.fields = item.fields; } },
        changed: () => render(),
      };
    });
    // the empty centre's «פגישה ראשונה» is the card's own «פתיחה»: one way in, under the name the card shows
    body.addEventListener("click", (e) => { if (e.target.closest("[data-first]")) roomForm.requestSubmit(); });
    body.addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) { view = b.dataset.view; MF.setQuery("v", view === "meetings" ? "" : view); render(); body.querySelector(".mf-homeseg")?.scrollIntoView({ block: "start", behavior: "smooth" }); } });

    /* ---------- one search over every meeting ---------- */
    let qt = 0, ctl = null;
    async function search() {
      const q = input.value.trim();
      MF.setQuery("q", q);
      if (q.length < 2) { out.textContent = ""; if (data) render(); return; }
      if (ctl) ctl.abort(); ctl = new AbortController();
      out.textContent = L("מחפש…", "Searching…");
      let r;
      try { r = await MF.api("flow/api/search?q=" + encodeURIComponent(q), { signal: ctl.signal }); } catch (e) { if (e.name === "AbortError") return; out.textContent = e.message; return; }
      const hits = (r && r.hits) || [];
      out.textContent = hits.length ? L(`${MF.num(r.total || hits.length)} תוצאות`, MF.count(r.total || hits.length, "result")) : L("לא נמצא", "Nothing found");
      const groups = [];
      for (const h of hits) { const g = groups.find((x) => x.room === h.room); g ? g.hits.push(h) : groups.push({ room: h.room, title: h.title, hits: [h] }); }
      const KH = { line: L("נאמר", "Said"), decision: L("החלטה", "Decision"), task: L("משימה", "Task"), question: L("שאלה", "Question") };
      const words = MF.norm(q).split(/\s+/).filter(Boolean);
      const mark = (s) => { let h = esc(s); for (const w of words) { const n = MF.norm(h); if (n.length !== h.length) continue; let o = "", from = 0, at; while ((at = n.indexOf(w, from)) >= 0) { o += h.slice(from, at) + "<mark>" + h.slice(at, at + w.length) + "</mark>"; from = at + w.length; } h = o + h.slice(from); } return h; };
      body.innerHTML = groups.length ? groups.map((g) => `<section class="mf-home-sec mf-hits"><h2 class="mf-h2"><a href="${esc(MF.roomUrl(g.room))}" data-go>${esc(g.title || g.room)}</a><span class="n">${MF.num(g.hits.length)}</span></h2>
        <ol class="mf-hitlist">${g.hits.slice(0, 40).map((h) => `<li><a href="${esc(MF.roomUrl(h.room) + (h.kind === "line" ? "?q=" + encodeURIComponent(q) : "?v=" + h.kind) + "#t" + Math.floor(h.t || 0))}" data-go>
          <time dir="ltr">${fmt(h.t || 0)}</time><span class="mf-tag">${KH[h.kind] || h.kind}</span>${h.who ? `<b class="mf-who" data-hue="${esc(hue(h.who))}"><bdi>${esc(h.who)}</bdi></b>` : ""}<span class="mf-hit-tx"${MF.dirAttr(h.text)}>${mark(h.text)}</span></a></li>`).join("")}</ol>
        ${g.hits.length > 40 ? `<p class="muted small">${L(`ועוד ${MF.num(g.hits.length - 40)} בפגישה הזו — חפשו בתוכה.`, `And ${MF.num(g.hits.length - 40)} more in this meeting — search inside it.`)}</p>` : ""}</section>`).join("")
        : `<div class="mf-empty big">${ic("search")}<p>${L(`לא נמצא «${esc(q)}» באף פגישה.`, `No meeting has “${esc(q)}”.`)}</p></div>`;
    }
    input.addEventListener("input", () => { clearTimeout(qt); qt = setTimeout(search, 250); });
    input.addEventListener("keydown", (e) => { if (e.key === "Escape") { input.value = ""; search(); } });
    window.addEventListener("keydown", function slash(e) { if (dead) { window.removeEventListener("keydown", slash); return; } if ((e.key === "/" || e.code === "Slash") && !e.target.closest("input, textarea")) { e.preventDefault(); input.focus(); } });

    load();
    timers.push(setInterval(() => { if (!dead && !document.hidden && input.value.trim().length < 2) load(); }, 30000));
    return { destroy() { dead = true; for (const t of timers) clearInterval(t); if (ctl) ctl.abort(); } };
  };
  MF.start();
})();
