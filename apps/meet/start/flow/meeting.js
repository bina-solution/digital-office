/* «פגישות» — meeting.js: ONE address for a meeting's whole life (…/flow/<room>/). Before it starts: what is left
   open from the meeting before it, and the way in. While it runs: what is being said, as it is said, and a button to
   mark a moment. The moment it ends: its recording, and a status line that says what is being done to it, how far it
   is and when it ends. After processing: every word, who said it, what was decided and who does what — each on the
   one time axis, each a click from its moment.
   The layout (DGO-1325, the owner 2026-11-03: «עיצוב הרבה יותר אסוף ומקצועי … לחשוב מחדש על כל הארגון של הממשק»):
   a one-row header, the status line (status.js) under it, then two panes — the screen with its transport and axis,
   and the parts of the meeting in five tabs. On a wide screen the panes stand side by side with a divider that
   drags; on a phone the second is a bottom sheet (sheet.js) over the screen, with three snaps. */
(() => {
  "use strict";
  const MF = window.MF, L = MF.L;
  // five tabs fit a phone's 390 px; «עבודה» and «עוד» hold more than one view, chosen under the tab bar
  const GROUPS = [
    ["tr", L("תמלול", "Transcript"), ["tr"]],
    ["ov", L("סקירה", "Overview"), ["ov"]],
    ["work", L("עבודה", "Work"), ["decision", "task", "question"]],
    ["sc", L("מסכים", "Screens"), ["sc"]],
    ["more", L("עוד", "More"), ["tl", "files", "hist"]],
  ];
  const VIEW = { tr: L("תמלול", "Transcript"), ov: L("סקירה", "Overview"), decision: L("החלטות", "Decisions"), task: L("משימות", "Tasks"), question: L("שאלות", "Questions"), sc: L("מסכים", "Screens"), tl: L("ציר זמן", "Timeline"), files: L("קבצים", "Files"), hist: L("יומן", "Log") };
  const ALL_VIEWS = Object.keys(VIEW);
  const groupOf = (k) => (GROUPS.find((g) => g[2].includes(k)) || GROUPS[0]);
  const SIDE_MIN = 320, SIDE_MAX = 720;

  MF.Meeting = function Meeting(app, where0) {
    let where = where0;
    const { esc, ic, fmt } = MF;
    const room = where.room;
    // the page's address is the meeting's: «<room>~<day>» for a later day of a room used again (DGO-3853); Jitsi's
    // room is the room before the «~»
    const callRoom = room.split("~")[0];
    const api = (p) => `flow/${encodeURIComponent(room)}/${p}`;
    const offs = [], timers = [];
    const on = (el, ev, fn, o) => { el.addEventListener(ev, fn, o); offs.push(() => el.removeEventListener(ev, fn, o)); };
    let info = null, M = null, stage = null, tr = null, lists = {}, files = null, items = {}, edits = {}, uploads = [], dead = false;
    let versions = {}, whoEdits = {}, screens = null, sheet = null, view = "tr", stepsOpen = false;
    let hue = MF.people({});
    const isPhone = () => window.matchMedia("(max-width: 899px)").matches;
    document.title = `${room} · ${L("פגישות", "Meetings")}`;

    app.innerHTML = `<div class="mf-mtg" data-state="loading"><header class="mf-mh"><a class="mf-back" href="${esc(MF.url("flow/"))}" data-go title="${L("כל הפגישות", "All meetings")}">${ic("chevronR")}<span>${L("פגישות", "Meetings")}</span></a><div class="mf-mh-t"><h1><bdi>${esc(room)}</bdi></h1></div></header><div class="mf-loading" role="status"><span class="mf-spin"></span><span>${L("טוען את הפגישה…", "Loading the meeting…")}</span></div></div>`;

    /* ---------- loading ---------- */
    async function load() {
      try { info = await MF.api(api("meeting.json")); }
      catch (e) { return fail(e); }
      if (dead) return;
      document.title = `${info.title || room} · ${L("פגישות", "Meetings")}`;
      if (info.state === "before") return renderBefore();
      if (info.state === "live") return renderLive();
      if (!info.data) return renderNoData();
      try { await loadData(); } catch (e) { return fail(e); }
      if (dead) return;
      renderFull();
    }
    async function loadData() {
      const [m, ed, it] = await Promise.all([
        MF.loadData(info.data),
        MF.api(api("edits")).catch(() => ({ edits: [] })),
        MF.api(api("items")).catch(() => ({ items: {} })),
      ]);
      M = m; items = (it && it.items) || {};
      // a voice nobody named carries the transcriber's label, «דובר 1»: on an English page, «Speaker 1»
      const voice = (w) => (typeof w === "string" ? w.replace(/^דובר (\d+)$/, (all, n) => L(all, `Speaker ${n}`)) : w);   /* @i18n-ok */
      for (const x of (M.turns || []).concat(M.tail || [])) x.who = voice(x.who);
      if (M.people) M.people = M.people.map(voice);
      if (M.colors) M.colors = Object.fromEntries(Object.entries(M.colors).map(([w, c]) => [voice(w), c]));
      edits = {}; versions = {}; whoEdits = {};
      for (const e of (ed && ed.edits) || []) {
        if (e.kind === "line") { edits[e.target] = e; (versions[e.target] = versions[e.target] || []).push(e); }
        else if (e.kind === "speaker" && e.after) whoEdits[e.target] = { ...e, before: voice(e.before), after: voice(e.after) };
      }
      for (const [k, e] of Object.entries(edits)) if (e.after === e.before) delete edits[k];
      // a corrected speaker is the line's speaker everywhere: the transcript, the axis, who talked how much
      for (const x of (M.turns || []).concat(M.tail || [])) { const w = whoEdits[x.id]; if (w && w.after !== x.who) { x.whoWas = x.who; x.who = w.after; } }
      if (!Array.isArray(M.moments)) M.moments = MF.moments ? MF.moments(M.turns) : [];
      try { const u = await MF.api(api("uploads")); uploads = (u && u.uploads) || []; } catch (e) { uploads = []; }
      hue = MF.people(M.colors);
    }
    function fail(e) {
      if (dead) return;
      const box = app.querySelector(".mf-loading") || app.querySelector(".mf-mtg");
      const html = `<div class="mf-fail callout warn"><b>${esc(e.code === 404 ? L("הפגישה לא נמצאה", "The meeting was not found") : L("הפגישה לא נטענה", "The meeting didn't load"))}</b><p>${esc(e.message || "")}</p><p><a class="btn sm ghost" href="${esc(MF.url("flow/"))}" data-go>${L("חזרה לפגישות", "Back to meetings")}</a> <button class="btn sm" type="button" data-retry>${L("לנסות שוב", "Try again")}</button></p></div>`;
      if (box.classList.contains("mf-loading")) box.outerHTML = html; else box.insertAdjacentHTML("beforeend", html);
      app.querySelector("[data-retry]").onclick = () => MF.render();
    }

    /* ---------- the header (one row) and the status line (the same for every state) ---------- */
    function head(extraActs) {
      const st = info.state, people = info.people || [];
      const when = info.started_ts ? `${MF.day(info.started_ts)} · ${MF.clock(info.started_ts)}` : "";
      const len = info.started_ts && info.ended_ts ? MF.fmtLen(info.ended_ts - info.started_ts) : "";
      const hostUrl = MF.url("r/" + encodeURIComponent(callRoom));
      const join = st === "before" || st === "live" ? `<a class="btn" href="${esc(hostUrl)}" target="_blank" rel="noopener" data-call title="${L("פתיחת הפגישה בחלון חדש", "Open the meeting in a new window")}">${ic("video")}<span>${st === "live" ? L("הצטרפות לפגישה", "Join the meeting") : L("התחלת הפגישה", "Start the meeting")}</span></a>` : "";
      const title = info.title || room;
      return `<header class="mf-mh">
        <a class="mf-back" href="${esc(MF.url("flow/"))}" data-go title="${L("כל הפגישות", "All meetings")}" aria-label="${L("כל הפגישות", "All meetings")}">${ic("chevronR")}<span>${L("פגישות", "Meetings")}</span></a>
        <div class="mf-mh-t"><h1 title="${esc(title)}">${esc(title)}</h1>
          <div class="mf-mh-meta">${when ? `<span>${esc(when)}</span>` : ""}${len ? `<span>${esc(len)}</span>` : ""}${people.length ? `<span class="mf-people">${people.slice(0, 6).map((p) => MF.avatar(p, hue(p))).join("")}<span class="mf-people-n">${esc(people.slice(0, 3).join(", "))}${people.length > 3 ? ` +${people.length - 3}` : ""}</span></span>` : ""}</div></div>
        <div class="mf-mh-acts">${join}${extraActs || ""}<button class="btn ghost" type="button" data-share title="${L("להעתיק את הקישור לפגישה", "Copy the link to the meeting")}" aria-label="${L("שיתוף", "Share")}">${ic("share")}<span>${L("שיתוף", "Share")}</span></button></div>
      </header>
      <div class="mf-statusbox">${statusHtml()}</div>`;
    }
    const TONE_IC = { spin: '<span class="mf-spin sm"></span>', live: '<i class="mf-pulse"></i>', check: "check", alert: "alert", clock: "clock", user: "user" };
    function statusHtml() {
      const s = MF.status(info, Date.now() / 1000);
      const icn = TONE_IC[s.icon] || "clock";
      return `<button class="mf-status" type="button" data-tone="${esc(s.tone)}" aria-expanded="${stepsOpen}" aria-controls="mf-steps" title="${L("מה קורה עכשיו לפגישה — לחיצה מציגה את כל השלבים", "What is happening to the meeting now — tap to see every step")}">
          <span class="mf-status-ic" aria-hidden="true">${icn.startsWith("<") ? icn : ic(icn)}</span>
          <span class="mf-status-t">${esc(s.text)}${s.sub ? `<span class="mf-status-sub"> · ${esc(s.sub)}</span>` : ""}</span>
          ${s.num ? `<b class="mf-status-n">${esc(s.num)}</b>` : ""}${ic("chevronD", "mf-status-caret")}
          ${s.pct != null ? `<i class="mf-status-bar" style="--p:${s.pct}%" aria-hidden="true"></i>` : ""}
        </button>
        <div class="mf-steps" id="mf-steps" role="region" aria-label="${L("שלבי העיבוד", "The processing steps")}"${stepsOpen ? "" : " hidden"}>${stepsHtml(s.steps)}</div>`;
    }
    function stepsHtml(steps) {
      const now = Date.now() / 1000;
      return `<ol class="mf-stages">${steps.map((x) => {
        const extra = [x.detail, x.state === "running" && x.eta ? `${L("צפוי", "expected")} ~${MF.atClock(x.eta, now)}` : "", x.state === "waiting" && x.eta ? `${L("צפוי להסתיים", "expected to finish")} ~${MF.atClock(x.eta, now)}` : ""].filter(Boolean).join(" · ");
        return `<li data-st="${esc(x.state)}"><i aria-hidden="true">${x.state === "done" ? ic("tick") : x.state === "running" ? '<span class="mf-spin sm"></span>' : x.state === "failed" ? ic("x") : ""}</i>
          <div><b>${esc(x.he)}</b><span class="mf-stage-w">${esc(x.word)}</span>${extra ? `<span class="mf-stage-d">${esc(extra)}</span>` : ""}${x.why && x.state !== "done" ? `<span class="mf-stage-why">${esc(x.why)}</span>` : ""}
          ${x.state === "running" && x.pct != null ? `<span class="mf-bar"><i style="--p:${Math.max(0, Math.min(100, x.pct))}%"></i></span>` : ""}</div></li>`;
      }).join("")}</ol>`;
    }
    function bindHead(root) {
      const sh = root.querySelector("[data-share]");
      if (sh) sh.onclick = () => MF.copy(location.origin + MF.roomUrl(room) + (stage && stage.t > 1 ? "#t" + Math.floor(stage.t) : ""), stage && stage.t > 1 ? L(`הקישור הועתק — נפתח ב-${fmt(stage.t)}`, `Link copied — it opens at ${fmt(stage.t)}`) : L("הקישור לפגישה הועתק", "The link to the meeting is copied"));
      bindStatus(root);
      on(document, "click", (e) => { if (stepsOpen && !(e.target.closest && e.target.closest(".mf-statusbox"))) toggleSteps(false); });
    }
    function bindStatus(root) {
      const b = root.querySelector(".mf-status"); if (!b) return;
      b.onclick = () => toggleSteps(!stepsOpen);
    }
    function toggleSteps(v) {
      stepsOpen = !!v;
      const b = app.querySelector(".mf-status"), p = app.querySelector(".mf-steps");
      if (b) b.setAttribute("aria-expanded", stepsOpen);
      if (p) p.hidden = !stepsOpen;
    }
    // the status line again, from a fresh meeting.json (every 15 s); the steps stay open if they were — and every
    // sentence that says why there is no line yet and when it comes (data-why: the transcript pane, the cards)
    function paintStatus() {
      const box = app.querySelector(".mf-statusbox"); if (!box) return;
      const s = MF.status(info, Date.now() / 1000);
      box.innerHTML = statusHtml(); bindStatus(box);
      const mini = app.querySelector(".mf-mini-s"); if (mini) mini.textContent = s.text;
      const hist = app.querySelector('[data-pane="hist"] .mf-stages'); if (hist) hist.outerHTML = stepsHtml(s.steps);
      for (const el of app.querySelectorAll("[data-why]")) el.textContent = el.dataset.why === "title" ? s.empty.title : s.empty.body;
    }

    /* ---------- BEFORE: the way in, and what the meeting before it left open ---------- */
    async function renderBefore() {
      let prevRows = [], prevMeet = null;
      if (info.prev) {
        try {
          const [inb, ms] = await Promise.all([MF.api("flow/api/inbox?all=1"), MF.api("flow/api/meetings")]);
          prevRows = ((inb && inb.items) || []).filter((r) => r.room === info.prev.room && r.state !== "rejected");
          prevMeet = ((ms && ms.meetings) || []).find((m) => m.room === info.prev.room) || null;
        } catch (e) { /* the prep is a help, not a condition */ }
      }
      if (dead) return;
      const guest = info.meet_url || (MF.cfg.meet ? MF.cfg.meet.replace(/\/$/, "") + "/" + encodeURIComponent(callRoom) : "");
      const openTasks = prevRows.filter((r) => r.kind === "task" && r.state !== "approved");
      const sentTasks = prevRows.filter((r) => r.kind === "task" && r.state === "approved");
      const decs = prevRows.filter((r) => r.kind === "decision");
      const docs = (prevMeet && prevMeet.docs) || [];
      app.innerHTML = `<div class="mf-mtg" data-state="before">${head()}
        <div class="mf-before">
          <section class="mf-card mf-door">
            <div class="mf-door-ic">${ic("video")}</div>
            <h2>${L("הפגישה עוד לא התחילה", "The meeting hasn't started yet")}</h2>
            <p class="muted">${L("כשהיא תתחיל, הדף הזה יראה אותה בשידור — כל מה שנאמר, ברגע שנאמר — ואחרי שתסתיים, את ההקלטה, התמלול, ההחלטות והמשימות. הכתובת לא משתנה.", "Once it starts, this page shows it live — everything said, as it is said — and after it ends, the recording, the transcript, the decisions and the tasks. The address stays the same.")}</p>
            <div class="mf-door-acts"><a class="btn" href="${esc(MF.url("r/" + encodeURIComponent(callRoom)))}" target="_blank" rel="noopener" data-call>${ic("video")}<span>${L("התחלת הפגישה", "Start the meeting")}</span></a>${guest ? `<button class="btn ghost" type="button" data-guest="${esc(guest)}">${ic("link")}<span>${L("קישור לאורחים", "Link for guests")}</span></button>` : ""}</div>
            <p class="muted small mf-watching"><span class="mf-pulse idle"></span>${L("הדף בודק כל כמה שניות אם הפגישה התחילה", "This page checks every few seconds whether the meeting has started")}</p>
          </section>
          ${info.prev ? `<section class="mf-card mf-prep">
            <header class="mf-sec-h"><h2>${L("הכנה — מה נשאר פתוח מ", "Prepare — what is still open from ")}<a href="${esc(MF.roomUrl(info.prev.room))}" data-go>${esc(info.prev.title || info.prev.room)}</a></h2></header>
            ${docs.length ? `<div class="mf-prep-docs">${docs.map((d) => { const href = Array.isArray(d) ? d[1] : d.href, title = Array.isArray(d) ? d[0] : d.title; return `<a class="mf-file mf-doc" href="${esc(MF.roomUrl(info.prev.room, href))}" target="_blank" rel="noopener"><span class="mf-file-ic">${ic("file-text")}</span><div class="mf-file-b"><b dir="auto">${esc(title)}</b><span class="muted small">${L("מסמך מהפגישה הקודמת", "A document from the previous meeting")}</span></div>${ic("external", "mf-go")}</a>`; }).join("")}</div>` : ""}
            <div class="mf-kpis">${[[L("משימות פתוחות", "Open tasks"), openTasks.length, "warn"], [L("נשלחו ל-Plane", "Sent to Plane"), sentTasks.length, "ok"], [L("החלטות", "Decisions"), decs.length, ""]].map(([k, n, tone]) => `<div class="mf-kpi" data-tone="${tone}"><b>${MF.num(n)}</b><span>${k}</span></div>`).join("")}</div>
            ${openTasks.length ? `<h3 class="mf-h3">${L("משימות שעוד לא אושרו", "Tasks not approved yet")}</h3><div class="mf-items">${openTasks.slice(0, 12).map((r, i) => MF.itemCard(MF.itemView("task", Object.assign({ id: r.id, who: r.owner }, r), i, {}), { meeting: info.prev, readOnly: true, compact: true })).join("")}</div>${openTasks.length > 12 ? `<p><a class="btn sm ghost" href="${esc(MF.roomUrl(info.prev.room) + "?v=task")}" data-go>${L(`לכל ${MF.num(openTasks.length)} המשימות`, `All ${MF.num(openTasks.length)} tasks`)}</a></p>` : ""}` : ""}
          </section>` : ""}
        </div></div>`;
      bindHead(app);
      const g = app.querySelector("[data-guest]"); if (g) g.onclick = () => MF.copy(g.dataset.guest, L("הקישור לאורחים הועתק", "The link for guests is copied"));
      poll(10000, async () => { const n = await MF.api(api("meeting.json")); if (n.state !== "before") MF.render(); });
    }

    /* ---------- a meeting that ended with nothing to show yet (not recorded, or its recording not closed) ---------- */
    function renderNoData() {
      const s = MF.status(info, Date.now() / 1000);
      app.innerHTML = `<div class="mf-mtg" data-state="${esc(info.state)}">${head()}
        <div class="mf-before"><section class="mf-card mf-door"><div class="mf-door-ic">${ic("clock")}</div><h2 data-why="title">${esc(s.empty.title)}</h2><p class="muted" data-why="body">${esc(s.empty.body)}</p></section></div></div>`;
      bindHead(app);
      poll(15000, async () => { const n = await MF.api(api("meeting.json")); if (n.data || n.state !== info.state) MF.render(); else { info = n; paintStatus(); } });
    }

    /* ---------- LIVE: what is being said, as it is said ---------- */
    function renderLive() {
      app.innerHTML = `<div class="mf-mtg" data-state="live">${head()}
        <div class="mf-body mf-live">
          <section class="mf-stagecol">
            <div class="mf-card mf-onair">
              <div class="mf-onair-h"><span class="mf-state" data-tone="live"><i class="mf-pulse"></i>${L("בשידור", "Live")}</span><time class="mf-elapsed" dir="ltr">0:00</time><span class="mf-rec muted small"></span></div>
              <div class="mf-bigcap" aria-live="polite"><p class="muted" data-why="body">${esc(MF.status(info).empty.body)}</p></div>
              <div class="mf-present"></div>
            </div>
            <div class="mf-card mf-markbar">
              <h3>${L("לסמן את הרגע", "Mark the moment")}</h3>
              <div class="mf-marks-acts">${Object.entries(MF.MARK).map(([k, h]) => `<button class="btn ghost" type="button" data-mark="${k}">${ic(k === "decision" ? "flag" : k === "task" ? "task" : k === "question" ? "help" : "star")}<span>${h}</span></button>`).join("")}</div>
              <p class="muted small">${L("סימון נשמר עם הרגע שבו נלחץ, ומופיע בציר הזמן של הפגישה אחרי שתסתיים.", "A mark is kept with the moment it was pressed, and appears on the meeting's timeline after it ends.")}</p>
              <div class="mf-marklist"></div>
            </div>
          </section>
          <aside class="mf-side"><div class="mf-pane on mf-livelist" aria-live="off"><div class="mf-empty">${ic("mic")}<p data-why="body">${esc(MF.status(info).empty.body)}</p></div></div></aside>
        </div></div>`;
      bindHead(app);
      const list = app.querySelector(".mf-livelist"), big = app.querySelector(".mf-bigcap"), present = app.querySelector(".mf-present");
      const el = app.querySelector(".mf-elapsed"), rec = app.querySelector(".mf-rec"), marklist = app.querySelector(".mf-marklist");
      let started = info.started_ts || Date.now() / 1000, stick = true, shown = 0;
      list.addEventListener("scroll", () => { stick = list.scrollTop + list.clientHeight > list.scrollHeight - 40; }, { passive: true });
      const tickClock = () => { el.textContent = fmt(Date.now() / 1000 - started); };
      timers.push(setInterval(tickClock, 1000)); tickClock();
      async function marks() {
        try { const r = await MF.api(api("items")); items = (r && r.items) || {}; } catch (e) { return; }
        const ms = MF.itemsOf("mark", { meeting: {} }, items);
        marklist.innerHTML = ms.length ? `<ol class="mf-mlist">${ms.slice(-8).reverse().map((v) => `<li><time dir="ltr">${fmt(v.t)}</time><b>${esc(MF.MARK[v.label] || L("סימון", "Mark"))}</b>${v.by ? `<span class="muted small">${esc(v.by.name || v.by.username)}</span>` : ""}</li>`).join("")}</ol>` : "";
      }
      app.querySelector(".mf-marks-acts").addEventListener("click", async (e) => {
        const b = e.target.closest("[data-mark]"); if (!b) return;
        const t = Math.max(0, Date.now() / 1000 - started);
        b.disabled = true;
        try {
          const r = await MF.api(api("items"), { method: "POST", body: { kind: "mark", id: null, action: "add", fields: { t, label: b.dataset.mark } } });
          MF.tell(L(`סומן: ${MF.MARK[b.dataset.mark]} ב-${fmt(t)}`, `Marked: ${MF.MARK[b.dataset.mark]} at ${fmt(t)}`), "ok");
          if (r && r.item) await marks();
        } catch (err) { MF.tell(err.message, "bad"); }
        finally { b.disabled = false; }
      });
      async function pull() {
        let d;
        try { d = await MF.api(api("live.json")); } catch (e) { rec.textContent = L("אין חיבור לכתוביות", "No connection to the captions"); return; }
        if (dead) return;
        if (d && d.flow) { MF.tell(L("הפגישה הסתיימה — עוברים להקלטה ולתמלול", "The meeting ended — going to the recording and the transcript"), "ok"); MF.render(); return; }
        if (d.started) started = +d.started;
        const now = d.now || {};
        rec.textContent = now.recording === "on" ? L("מוקלטת", "Recording") : now.recording ? `${L("הקלטה:", "Recording:")} ${now.recording}` : "";
        const names = now.names || d.people || [];
        const quiet = new Set(d.uncaptioned || []);
        present.innerHTML = names.length ? `<span class="muted small">${L("בפגישה עכשיו", "In the meeting now")}</span>${names.map((n) => `<span class="mf-chip static${quiet.has(n) ? " quiet" : ""}" title="${quiet.has(n) ? L("הקול שלו לא נכנס לכתוביות — רק להקלטה", "Their voice is not in the captions — only in the recording") : L("בכתוביות", "In the captions")}">${MF.avatar(n, hue(n))}<bdi>${esc(n)}</bdi>${quiet.has(n) ? ic("mute") : ""}</span>`).join("")}` : "";
        const segs = (d.segments || []).slice().sort((a, b) => a.t - b.t);
        if (segs.length && segs.length !== shown) {
          shown = segs.length;
          list.innerHTML = segs.map((s) => `<div class="mf-line${s.final ? "" : " interim"}" style="--c:var(--${hue(s.name)})"><span class="mf-t static"><time dir="ltr">${fmt(s.t - started)}</time></span><div class="mf-line-b"><div class="mf-line-h"><b class="mf-who" data-hue="${esc(hue(s.name))}"><bdi>${esc(s.name || "?")}</bdi></b></div><p class="mf-tx"${MF.dirAttr(s.text)}>${esc(s.text)}</p></div></div>`).join("");
          if (stick) list.scrollTop = list.scrollHeight;
          const last = segs.slice(-2);
          big.innerHTML = last.map((s) => `<p${MF.dirAttr(s.text)}><b data-hue="${esc(hue(s.name))}"><bdi>${esc(s.name || "?")}</bdi></b> ${esc(s.text)}</p>`).join("");
        }
      }
      async function again() {
        try { const n = await MF.api(api("meeting.json")); if (dead) return; if (n.state !== "live") { MF.render(); return; } info = n; paintStatus(); } catch (e) { /* the next round */ }
      }
      pull(); marks();
      poll(4000, pull); poll(20000, marks); poll(15000, again);
    }

    /* ---------- AFTER: the whole meeting on one axis ---------- */
    function countOf(kind) { return MF.itemsOf(kind, M, items); }
    function badgeOf(k) {
      if (k === "sc") return M && (M.moments || []).length ? `<span class="n" title="${L("רגעים שבהם הצביעו על המסך", "Moments someone pointed at the screen")}">${MF.num(M.moments.length)}</span>` : "";
      if (!["decision", "task", "question"].includes(k)) return "";
      const all = countOf(k), wait = all.filter((v) => v.state === "proposed").length;
      return all.length ? `<span class="n${wait ? " wait" : ""}" title="${wait ? L(`${wait} ממתינים לאישור`, `${wait} waiting for approval`) : L("הכול טופל", "All handled")}">${MF.num(all.length)}</span>` : "";
    }
    function groupBadge(g) {
      if (g === "sc") return badgeOf("sc");
      if (g !== "work") return "";
      const all = ["decision", "task", "question"].flatMap((k) => countOf(k)), wait = all.filter((v) => v.state === "proposed").length;
      if (!all.length) return "";
      return wait ? `<span class="n wait" title="${wait} ${L("ממתינים לאישור", "waiting for approval")}">${MF.num(wait)}</span>` : `<span class="n" title="${L("הכול טופל", "All handled")}">${MF.num(all.length)}</span>`;
    }
    function renderFull() {
      const st = info.state;
      const extraAudio = uploads.filter((u) => u.done && (u.kind === "audio" || u.kind === "video") && u.offset != null).map((u) => ({ id: "up-" + u.name, label: u.label || u.name, short: u.label || u.name.replace(/\.[^.]+$/, ""), src: "uploads/" + encodeURIComponent(u.name), offset: +u.offset, duration: +u.duration || 0 }));
      app.innerHTML = `<div class="mf-mtg" data-state="${esc(st)}">${head(`<button class="btn ghost" type="button" data-upload title="${L("הקלטה נוספת, טקסט או מסמך", "Another recording, text or a document")}" aria-label="${L("הוספת קובץ", "Add a file")}">${ic("upload")}<span>${L("הוספת קובץ", "Add a file")}</span></button>`)}
        <div class="mf-body">
          <section class="mf-stagecol"><div class="mf-player"></div><div class="mf-mini-t"><b>${esc(info.title || room)}</b><span class="mf-mini-s">${esc(MF.status(info).text)}</span></div><div class="mf-transportbox"></div><div class="mf-scrubbox"></div></section>
          <div class="mf-divide" role="separator" aria-orientation="vertical" aria-label="${L("רוחב הלוח", "The panel's width")}" tabindex="0" title="${L("גרירה (או החיצים) משנה את רוחב הלוח", "Drag (or use the arrows) to change the panel's width")}"></div>
          <aside class="mf-side">
            <button class="mf-grab" type="button" role="slider" aria-label="${L("גובה הלוח — גרירה, לחיצה או החיצים", "The panel's height — drag, tap or use the arrows")}" aria-valuemin="0" aria-valuemax="2"><i></i></button>
            <nav class="mf-tabs" role="tablist" aria-label="${L("חלקי הפגישה", "The meeting's parts")}">${GROUPS.map(([g, h]) => `<button type="button" role="tab" data-group="${g}" aria-selected="false"><span>${h}</span>${groupBadge(g)}</button>`).join("")}</nav>
            <div class="mf-subnav" hidden></div>
            <div class="mf-panes">${ALL_VIEWS.map((k) => `<div class="mf-pane" id="mf-p-${k}" role="tabpanel" data-pane="${k}"></div>`).join("")}</div>
          </aside>
          <section class="mf-tlbox" aria-label="${L("ציר הזמן", "The timeline")}"><div class="mf-tl-resize" role="separator" aria-orientation="horizontal" title="${L("גרירה משנה את גובה ציר הזמן", "Drag to change the timeline's height")}"></div><div class="mf-tlmount"></div></section>
        </div>
        <div class="mf-modal"></div>
      </div>`;
      bindHead(app);
      const root = app.querySelector(".mf-mtg");
      const tlMount = app.querySelector(".mf-tlmount");
      stage = MF.Stage(M, {
        root, host: app, player: app.querySelector(".mf-player"), transport: app.querySelector(".mf-transportbox"), timeline: tlMount,
        scrub: app.querySelector(".mf-scrubbox"),
      }, {
        base: MF.roomUrl(room), hue, textOf: (x) => (edits[x.id] ? edits[x.id].after : x.text), extraAudio,
        stateOf: (k, x) => { const kind = { decision: "decision", task: "task", question: "question" }[k]; if (!kind) return ""; const arr = { decision: M.decisions, task: M.tasks, question: M.questions }[kind]; const i = arr.indexOf(x); const s = items[`${kind}:${MF.itemId(kind, x, i)}`]; return (s && s.state) || "proposed"; },
        marks: MF.itemsOf("mark", M, items).map((v) => ({ t: v.t, label: v.label, text: MF.MARK[v.label] || "" })),
        onPick: (k, x) => pick(k, x),
      });
      offs.push(() => stage && stage.destroy());
      const ctx = { M, room, title: info.title, stage, hue, items, state: st, people: [...new Set((M.turns || []).map((x) => x.who).filter(Boolean))],
        store: (key, v) => { items[key] = Object.assign({}, items[key] || {}, v || {}); },
        changed: () => { refreshWork(); stage.rebuild(); } };
      tr = MF.Transcript(app.querySelector('[data-pane="tr"]'), { M, stage, room, hue, edits, versions,
        people: (info.people || []).concat(M.people || []),
        empty: MF.status(info, Date.now() / 1000).empty,
        onEdit: () => { stage.rebuild(); renderHistory(); },
        onSpeaker: () => { stage.rebuild(); renderOverview(); renderHistory(); },
        onExport: () => { showTab("files", true); setTimeout(() => { const x = app.querySelector(".mf-export"); if (x) { x.scrollIntoView({ block: "center", behavior: "smooth" }); const a = x.querySelector("a"); if (a) a.focus({ preventScroll: true }); } }, 60); },
        onTaskFrom: (x, text) => { showTab("task", true); lists.task.addTask({ text, t: x.s, owner: x.who }); } });
      offs.push(() => tr && tr.destroy());
      for (const k of ["decision", "task", "question"]) lists[k] = MF.WorkList(app.querySelector(`[data-pane="${k}"]`), Object.assign({}, ctx, { kind: k }));
      renderOverview(); renderHistory();
      files = MF.Files(app.querySelector('[data-pane="files"]'), { M, room, stage, openDoc, onChange: async () => { try { const u = await MF.api(api("uploads")); uploads = (u && u.uploads) || []; } catch (e) { /* */ } if (screens) screens.refresh(); } });
      if (MF.Screens) {
        screens = MF.Screens(app.querySelector('[data-pane="sc"]'), { M, room, stage, uploads: () => uploads,
          onSeek: () => { if (isPhone() && sheet && sheet.snap === "full") sheet.set("half", "tap"); },
          onSaved: async () => { try { const u = await MF.api(api("uploads")); uploads = (u && u.uploads) || []; } catch (e) { /* */ } if (files) files.reload(); renderHistory(); } });
        offs.push(() => screens && screens.destroy());
      }
      // the second pane: a bottom sheet on a phone, a pane beside the screen with a divider on a wide one
      const side = app.querySelector(".mf-side");
      sheet = MF.Sheet(side, { box: root, key: "sheet", handles: [side.querySelector(".mf-grab"), side.querySelector(".mf-tabs")], heights: sheetHeights,
        onSnap: (s) => { if (stage) setTimeout(() => stage.relayout(), 240); side.querySelector(".mf-grab").setAttribute("aria-label", s === "full" ? L("הקטנת הלוח", "Make the panel smaller") : L("הגדלת הלוח", "Make the panel larger")); } });
      offs.push(() => sheet && sheet.destroy());
      divider();
      placeTimeline();
      on(window, "resize", placeTimeline);
      app.querySelector(".mf-tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-group]"); if (b) showGroup(b.dataset.group); });
      app.querySelector(".mf-subnav").addEventListener("click", (e) => { const b = e.target.closest("[data-view]"); if (b) showTab(b.dataset.view, true); });
      app.querySelector("[data-upload]").onclick = () => { showTab("files", true); setTimeout(() => app.querySelector(".mf-drop input")?.click(), 50); };
      resizeTl();
      const want = where.view && ALL_VIEWS.includes(where.view) ? where.view : MF.store.get("tab", "tr");
      showTab(want === "tl" && !isPhone() ? "tr" : ALL_VIEWS.includes(want) ? want : "tr");
      if (where.t != null) { stage.zoomTo(4); stage.seek(where.t); } else stage.seek(0, { hash: false });
      if (where.q) tr.setQuery(where.q);
      keys();
      on(window, "hashchange", () => { const w = MF.where(); if (w.t != null) stage.seek(w.t); });
      poll(15000, refresh);
    }
    // the sheet's three heights on a phone: the tab bar alone; half (the screen whole above it when it fits); all but
    // the 56-px mini-player
    function sheetHeights(H) {
      const top = (app.querySelector(".mf-mh")?.offsetHeight || 44) + (app.querySelector(".mf-statusbox")?.offsetHeight || 44);
      const w = app.querySelector(".mf-mtg")?.clientWidth || 390;
      const natural = top + (w - 24) * 9 / 16 + 8 + 48 + 26;
      const half = Math.round(Math.max(H * 0.45, Math.min(H - natural, H * 0.62)));
      return { peek: 68, half, full: Math.max(half, H - 56) };
    }
    function divider() {
      const d = app.querySelector(".mf-divide"), body = app.querySelector(".mf-body"); if (!d) return;
      const set = (w) => { w = Math.round(Math.max(SIDE_MIN, Math.min(SIDE_MAX, w, (body.clientWidth || 1200) - 360))); body.style.setProperty("--side-w", w + "px"); return w; };
      const saved = MF.store.get("sideW", 0); if (saved) set(saved);
      const width = () => app.querySelector(".mf-side").getBoundingClientRect().width;
      d.addEventListener("pointerdown", (e) => {
        if (isPhone()) return;
        d.setPointerCapture(e.pointerId); d.classList.add("on");
        const x0 = e.clientX, w0 = width();
        // the side pane is the far one (the left, in a right-to-left page): the divider moves with its edge
        const dir = getComputedStyle(body).direction === "rtl" ? 1 : -1;
        d.onpointermove = (ev) => set(w0 + dir * (ev.clientX - x0));
        d.onpointerup = () => { d.onpointermove = null; d.classList.remove("on"); MF.store.set("sideW", Math.round(width())); if (stage) stage.relayout(); };
      });
      d.addEventListener("keydown", (e) => {
        const step = e.shiftKey ? 80 : 20, rtl = getComputedStyle(body).direction === "rtl";
        if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
        e.preventDefault();
        // the divider moves the way the arrow points: in a right-to-left page the pane is on its left, so → widens it
        const grow = (e.key === "ArrowRight") === rtl;
        MF.store.set("sideW", set(width() + (grow ? step : -step))); if (stage) stage.relayout();
      });
    }
    function placeTimeline() {
      const box = app.querySelector(".mf-tlbox"), pane = app.querySelector('[data-pane="tl"]'), mount = app.querySelector(".mf-tlmount");
      if (!box || !mount) return;
      const target = isPhone() ? pane : box;
      if (mount.parentElement !== target) { target.appendChild(mount); if (stage) setTimeout(() => stage.relayout(), 0); }
      if (sheet) sheet.activate(isPhone());
      if (!isPhone() && view === "tl") showTab("files");
      else subnav();
    }
    function resizeTl() {
      const h = app.querySelector(".mf-tl-resize"), box = app.querySelector(".mf-tlbox"); if (!h) return;
      const saved = MF.store.get("tlH", 0); if (saved) box.style.setProperty("--tlh", saved + "px");
      h.addEventListener("pointerdown", (e) => {
        h.setPointerCapture(e.pointerId);
        const y0 = e.clientY, h0 = box.getBoundingClientRect().height;
        h.onpointermove = (ev) => { const v = Math.max(140, Math.min(window.innerHeight * 0.7, h0 - (ev.clientY - y0))); box.style.setProperty("--tlh", v + "px"); };
        h.onpointerup = () => { h.onpointermove = null; MF.store.set("tlH", Math.round(box.getBoundingClientRect().height)); stage && stage.relayout(); };
      });
    }
    // a group's views under the tab bar (only for «עבודה» and «עוד»); the axis is a view of its own only on a phone
    function viewsOf(g) { return groupOf(g)[2].filter((k) => k !== "tl" || isPhone()); }
    function subnav() {
      const nav = app.querySelector(".mf-subnav"); if (!nav) return;
      const g = groupOf(view)[0], ks = GROUPS.find((x) => x[0] === g)[2].filter((k) => k !== "tl" || isPhone());
      nav.hidden = ks.length < 2;
      nav.innerHTML = ks.length < 2 ? "" : `<div class="mf-seg" role="tablist" aria-label="${esc(groupOf(view)[1])}">${ks.map((k) => `<button type="button" role="tab" data-view="${k}" aria-selected="${k === view}">${VIEW[k]}${badgeOf(k)}</button>`).join("")}</div>`;
    }
    function showGroup(g) {
      const gs = GROUPS.find((x) => x[0] === g); if (!gs) return;
      const ks = gs[2].filter((k) => k !== "tl" || isPhone());
      const last = MF.store.get("sub:" + g, ks[0]);
      showTab(ks.includes(last) ? last : ks[0], true);
      if (isPhone() && sheet && sheet.snap === "peek") sheet.set("half", "tap");
    }
    function showTab(k, user) {
      if (!ALL_VIEWS.includes(k)) k = "tr";
      view = k;
      const g = groupOf(k)[0];
      for (const b of app.querySelectorAll(".mf-tabs [data-group]")) b.setAttribute("aria-selected", b.dataset.group === g);
      for (const p of app.querySelectorAll(".mf-pane")) p.classList.toggle("on", p.dataset.pane === k);
      subnav();
      if (user) { MF.store.set("tab", k); MF.store.set("sub:" + g, k); MF.setQuery("v", k === "tr" ? "" : k); }
      if (k === "tl" && stage) setTimeout(() => stage.relayout(), 0);
    }
    function refreshWork() {
      for (const k of Object.keys(lists)) lists[k].render();
      for (const b of app.querySelectorAll(".mf-tabs [data-group]")) { const n = b.querySelector(".n"); const nb = groupBadge(b.dataset.group); if (n) n.outerHTML = nb || ""; else if (nb) b.insertAdjacentHTML("beforeend", nb); }
      subnav(); renderOverview(); renderHistory();
    }
    // every 15 s: the meeting as the server says it now — the status line moves, and when its data changed (the
    // transcript landed, the full processing came) the page takes it in without a reload, keeping the moment played
    let refreshing = false;
    async function refresh() {
      if (refreshing) return;
      refreshing = true;
      try {
        const n = await MF.api(api("meeting.json"));
        if (dead) return;
        const was = info;
        info = n;
        if (n.state === "live" || n.state === "before") { MF.render(); return; }
        if (n.rev && was.rev && n.rev !== was.rev && n.data) {
          const keep = { t: stage ? stage.t : 0, playing: stage ? stage.playing : false, view, lines: (M.turns || []).length };
          try { await loadData(); } catch (e) { info = was; return; }      // not taken: the next round asks again
          if (dead) return;
          where = Object.assign(MF.where(), { t: null });                     // the address as it is now, not at load
          for (const f of offs.splice(0)) f();
          for (const t of timers.splice(0)) clearInterval(t);
          renderFull();
          stage.seek(keep.t, { hash: false }); if (keep.playing) stage.play();
          showTab(keep.view);
          const lines = (M.turns || []).length;
          MF.tell(n.state !== was.state ? `${L("הפגישה עודכנה:", "The meeting was updated:")} ${MF.status(n).text}` : lines > keep.lines ? L(`התמלול הגיע — ${MF.num(lines)} שורות`, `The transcript arrived — ${MF.count(lines, "line")}`) : L("הפגישה עודכנה", "The meeting was updated"), "ok");
          return;
        }
        paintStatus();
      } catch (e) { /* the next round */ }
      finally { refreshing = false; }
    }
    function pick(k, x) {
      if (["decision", "task", "question"].includes(k)) {
        showTab(k, true);
        if (isPhone() && sheet && sheet.snap === "peek") sheet.set("half", "tap");
        const arr = { decision: M.decisions, task: M.tasks, question: M.questions }[k];
        const key = `${k}:${MF.itemId(k, x, arr.indexOf(x))}`;
        const card = app.querySelector(`.mf-pane.on .mf-item[data-key="${CSS.escape(key)}"]`);
        if (card) { card.scrollIntoView({ block: "center", behavior: "smooth" }); card.classList.add("flash"); setTimeout(() => card.classList.remove("flash"), 1600); }
      } else if (k === "frame" || k === "screen" || k === "parallel") {
        const f = k === "frame" ? x.f : (x.frames || [])[0];
        const head = k === "parallel" ? `${x.who || ""} · ${x.label}` : k === "screen" ? x.label : `${L("המסך ב-", "The screen at ")}${fmt(x.t)}`;
        modal(head, `${f ? `<img class="mf-frame" src="${esc(MF.roomUrl(room, "frames/f/" + f))}" alt="">` : ""}${k !== "frame" && x.detail ? `<p dir="auto">${esc(x.detail)}</p>` : ""}<p class="muted small">${fmt(x.s ?? x.t)}${x.e > (x.s ?? x.t) ? "–" + fmt(x.e) : ""}</p>`);
      } else if (k === "topic") {
        showTab("ov", true);
        const n = app.querySelector(`.mf-topic[data-s="${x.s}"]`); if (n) { n.open = true; n.scrollIntoView({ block: "center", behavior: "smooth" }); }
      } else if (k === "turn" && !isPhone()) showTab("tr");
    }
    // a picture, a detail or a document over the meeting: the platform's one sheet (bina-sheet.js, DGO-3875). A document
    // scrolls inside its own frame, so its sheet has one height: a drag down closes it, never leaves half a page
    function modal(title, html, doc = false) {
      const box = app.querySelector(".mf-modal");
      box.innerHTML = `<div class="bs-scrim"><section class="bs" role="dialog" aria-modal="true" aria-labelledby="mf-modal-t" data-bs-open="full"${doc ? ' data-bs-detents=""' : ""}>
        <header class="bs-head"><span class="bs-ic">${ic(doc ? "file-text" : "monitor")}</span><h2 class="bs-title" id="mf-modal-t">${esc(title || "")}</h2><button class="bs-x" type="button" data-bs-close aria-label="${L("סגירה", "Close")}">${ic("x")}</button></header>
        <div class="bs-body mf-modal-c">${html}</div></section></div>`;
      window.binaSheet.mount(box.firstElementChild, { onClose: closeModal });
    }
    function closeModal() {
      const box = app.querySelector(".mf-modal");
      if (!box || !box.firstElementChild) return false;
      window.binaSheet.close(box);
      return true;
    }
    function openDoc(href) {
      modal(L("מסמך", "Document"), `<iframe class="mf-docframe" src="${esc(MF.roomUrl(room, href))}" title="${L("מסמך", "Document")}"></iframe>`, true);
      const f = app.querySelector(".mf-docframe");
      f.addEventListener("load", () => {
        try {
          const d = f.contentDocument; f.closest(".bs").querySelector(".bs-title").textContent = d.title || L("מסמך", "Document");
          d.addEventListener("click", (e) => {
            const a = e.target.closest("a[href]"); if (!a) return;
            const m = a.getAttribute("href").match(/#t=?(\d+(?:\.\d+)?)/);
            if (m) { e.preventDefault(); stage.seek(+m[1]); if (isPhone()) closeModal(); MF.tell(`${L("קופצים ל-", "Jumping to ")}${fmt(+m[1])}`, "ok", { ms: 1500 }); }
          });
        } catch (e) { /* another origin: its links stay its own */ }
      });
    }

    /* ---------- the overview: the meeting in one screen ---------- */
    function renderOverview() {
      const p = app.querySelector('[data-pane="ov"]'); if (!p) return;
      const turns = stage.turns, words = turns.reduce((n, x) => n + String(x.text || "").split(/\s+/).filter(Boolean).length, 0);
      const people = [...new Set(turns.map((x) => x.who).filter(Boolean))];
      const talk = people.map((w) => [w, turns.filter((x) => x.who === w).reduce((n, x) => n + Math.max(0, x.e - x.s), 0)]).sort((a, b) => b[1] - a[1]);
      const tot = talk.reduce((n, x) => n + x[1], 0) || 1;
      const k = (kind) => countOf(kind);
      const marks = MF.itemsOf("mark", M, items);
      // what the server says of the data; a meeting stored in Hebrew keeps its Hebrew facts off an English page
      // (its own labels, build_flow.py and server.py, are said in English over what is not Hebrew: a summary)
      const FACT = { "סיכום": "Summary", "מודל התמלול": "Transcription model", "מה יש כאן": "What is here", "הכתוביות": "The captions" };   /* @i18n-ok */
      const facts = (M.meeting.facts || []).map(([a, b]) => [MF.plain(a, FACT[a]), MF.plain(b)]).filter(([a, b]) => a && b);
      const kp = [[L("משך", "Length"), MF.fmtLen(M.meeting.duration)], [L("שורות", "Lines"), MF.num(turns.length)], [L("מילים", "Words"), MF.num(words)], [L("החלטות", "Decisions"), MF.num(k("decision").length)], [L("משימות", "Tasks"), MF.num(k("task").length)], [L("שאלות", "Questions"), MF.num(k("question").length)]];
      const sec = (title, n, body, open) => `<details class="mf-sec mf-fold"${open ? " open" : ""}><summary><h3>${title}</h3>${n != null ? `<span class="n">${MF.num(n)}</span>` : ""}${MF.ic("chevronD", "mf-caret")}</summary>${body}</details>`;
      p.innerHTML = `
        <div class="mf-strip">${kp.map(([a, b]) => `<div><span>${a}</span><b>${b}</b></div>`).join("")}</div>
        ${people.length && !(people.length === 1 && people[0] === "?") ? `<section class="mf-sec"><h3>${L("מי דיבר כמה", "Who spoke how much")}</h3><div class="mf-talk">${talk.map(([w, s]) => `<div class="mf-talk-row"><span class="mf-talk-who">${MF.avatar(w, hue(w))}<bdi>${esc(w)}</bdi></span><span class="mf-talk-bar"><i style="--p:${(s / tot) * 100}%;--c:var(--${hue(w)})"></i></span><span class="mf-talk-n" dir="ltr">${Math.round((s / tot) * 100)}%</span></div>`).join("")}</div></section>` : ""}
        ${(M.meeting.docs || []).length ? `<section class="mf-sec"><h3>${L("מסמכים", "Documents")}</h3>${M.meeting.docs.map((d) => `<button class="mf-file mf-doc" type="button" data-doc="${esc(d.href)}"><span class="mf-file-ic">${ic("file-text")}</span><div class="mf-file-b"><b dir="auto">${esc(d.title)}</b></div>${ic("chevronL", "mf-go")}</button>`).join("")}</section>` : ""}
        ${(M.topics || []).length ? sec(L("נושאים לפי הסדר", "Topics in order"),M.topics.length, `<div class="mf-topics">${M.topics.map((x) => `<details class="mf-topic" data-s="${x.s}"><summary><button class="mf-t" type="button" data-seek="${x.s}"><time dir="ltr">${fmt(x.s)}</time></button><b${MF.dirAttr(x.title)}>${esc(x.title)}</b></summary><div class="mf-topic-b"${MF.dirAttr(x.body)}>${esc(x.body || "")}</div></details>`).join("")}</div>`, true) : (info.state === "first" ? `<div class="mf-empty">${ic("layers")}<p>${L("הנושאים, ההחלטות והמשימות יופיעו כאן אחרי העיבוד המלא («קדימה»).", "The topics, decisions and tasks appear here after full processing.")}</p></div>` : "")}
        ${marks.length ? sec(L("רגעים שסומנו", "Marked moments"),marks.length, `<ol class="mf-mlist">${marks.map((v) => `<li><button class="mf-t" type="button" data-seek="${v.t}"><time dir="ltr">${fmt(v.t)}</time></button><b>${esc(MF.MARK[v.label] || L("סימון", "Mark"))}</b>${v.text ? `<span dir="auto">${esc(v.text)}</span>` : ""}${v.by ? `<span class="muted small">${esc(v.by.name || v.by.username)}</span>` : ""}</li>`).join("")}</ol>`, true) : ""}
        ${(M.likes || []).length ? sec(L("מה אהבו ומה דחו", "What was liked and what was rejected"),M.likes.length, `<ul class="mf-plain">${M.likes.map((x) => `<li><button class="mf-t" type="button" data-seek="${x.t}"><time dir="ltr">${fmt(x.t)}</time></button><span class="mf-tag" data-tone="${x.kind === "rejected" ? "bad" : "ok"}">${x.kind === "rejected" ? L("נדחה", "Rejected") : L("אהבו", "Liked")}</span><span${MF.dirAttr(x.text)}>${esc(x.text)}</span></li>`).join("")}</ul>`) : ""}
        ${(M.insights || []).length ? sec(L("תובנות", "Insights"),M.insights.length, `<ul class="mf-plain">${M.insights.map((x) => `<li><button class="mf-t" type="button" data-seek="${x.t}"><time dir="ltr">${fmt(x.t)}</time></button>${x.kind ? `<span class="mf-tag">${esc(x.kind)}</span>` : ""}<span${MF.dirAttr(x.text)}>${esc(x.text)}</span></li>`).join("")}</ul>`) : ""}
        ${facts.length ? sec(L("על הנתונים", "About the data"), null, `<dl class="mf-facts col">${facts.map(([a, b]) => `<div><dt>${esc(a)}</dt><dd dir="auto">${esc(b)}</dd></div>`).join("")}</dl>`) : ""}`;
      p.onclick = (e) => {
        const s = e.target.closest("[data-seek]"); if (s) { e.preventDefault(); stage.seek(+s.dataset.seek); return; }
        const d = e.target.closest("[data-doc]"); if (d) openDoc(d.dataset.doc);
      };
    }

    /* ---------- the meeting's lifetime: its steps, and what people did to it ---------- */
    function renderHistory() {
      const p = app.querySelector('[data-pane="hist"]'); if (!p) return;
      const ev = [];
      const tOf = (id) => (stage.turns.find((x) => x.id === id) || {}).s;
      for (const vs of Object.values(versions)) for (const e of vs) ev.push({ at: e.at, who: e.by, what: L("תיקן שורה", "corrected a line"), detail: e.after, t: tOf(e.target) });
      for (const e of Object.values(whoEdits)) ev.push({ at: e.at, who: e.by, what: L("תיקן דובר", "corrected a speaker"), detail: `${e.before || "?"} ${L("←", "→")} ${e.after}`, t: tOf(e.target) });
      for (const [k, v] of Object.entries(items)) if (v.at) ev.push({ at: v.at, who: v.by, what: L(`${({ approved: "אישר", rejected: "דחה", edited: "ערך", proposed: "פתח מחדש" })[v.state] || "הוסיף"} ${(MF.KIND[k.split(":")[0]] || {}).he || ""}`,
        `${({ approved: "approved", rejected: "rejected", edited: "edited", proposed: "reopened" })[v.state] || "added"} · ${((MF.KIND[k.split(":")[0]] || {}).he || "").toLowerCase()}`), detail: (v.fields && v.fields.text) || k.split(":")[1], t: v.fields && v.fields.t != null ? +v.fields.t : null, plane: v.plane });
      for (const u of uploads) if (u.at) ev.push({ at: u.at, who: u.by, what: L("הוסיף קובץ", "added a file"), detail: u.label || u.name });
      ev.sort((a, b) => b.at - a.at);
      p.innerHTML = `
        <section class="mf-sec"><h3>${L("שלבי העיבוד", "The processing steps")}</h3>${stepsHtml(MF.status(info).steps)}</section>
        <section class="mf-sec"><h3>${L("מה נעשה בפגישה הזו", "What was done in this meeting")}</h3>${ev.length ? `<ol class="mf-activity">${ev.slice(0, 200).map((x) => `<li><span class="muted small">${esc(MF.ago(x.at))}</span><b><bdi>${esc(MF.byName(x.who) || L("מישהו", "Someone"))}</bdi> ${esc(x.what)}</b>${x.t != null ? `<button class="mf-t" type="button" data-seek="${x.t}"><time dir="ltr">${fmt(x.t)}</time></button>` : ""}<span class="mf-act-d" dir="auto">${esc(String(x.detail || "").slice(0, 160))}</span>${x.plane && x.plane.url ? `<a href="${esc(x.plane.url)}" target="_blank" rel="noopener">${esc(x.plane.key || "Plane")}</a>` : ""}</li>`).join("")}</ol>` : `<p class="muted small">${L("עוד אף אחד לא תיקן, אישר או הוסיף כאן דבר.", "Nobody has corrected, approved or added anything here yet.")}</p>`}</section>`;
      p.onclick = (e) => { const s = e.target.closest("[data-seek]"); if (s) stage.seek(+s.dataset.seek); };
    }

    /* ---------- the keyboard ---------- */
    function keys() {
      on(window, "keydown", (e) => {
        // a field, a dialog and the confirmation keep their own Esc (cancel an edit, clear a search)
        if (e.target.closest && e.target.closest("input, textarea, select, [contenteditable], .bask, .bs, dialog")) return;
        if (e.key === "Escape") {
          if (e.defaultPrevented) return;          // the sheet took it
          if (closeModal()) return;
          if (stepsOpen) { toggleSteps(false); return; }
          if (sheet && sheet.escape()) return;
        }
        if (!stage || e.ctrlKey || e.metaKey || e.altKey) return;
        // by the key's place, not its letter: K / L / J / F are the same keys on a Hebrew keyboard (ל / ך / ח / כ)
        if (e.code === "Space" || e.code === "KeyK") { e.preventDefault(); stage.toggle(); }
        else if (e.target.closest && e.target.closest(".mf-divide, .mf-grab")) return;
        else if (e.key === "ArrowRight") { e.preventDefault(); stage.seek(stage.t + (e.shiftKey ? 30 : 5)); }
        else if (e.key === "ArrowLeft") { e.preventDefault(); stage.seek(stage.t - (e.shiftKey ? 30 : 5)); }
        else if (e.code === "KeyL") stage.seek(stage.t + 10);
        else if (e.code === "KeyJ") stage.seek(stage.t - 10);
        else if (e.key === "+" || e.key === "=") stage.zoomIn();
        else if (e.key === "-") stage.zoomOut();
        else if (e.code === "KeyF") stage.setFollow(!stage.follow);
        else if (e.key === "/" || e.code === "Slash") { e.preventDefault(); showTab("tr"); tr.focusSearch(); }
      });
    }
    function poll(ms, f) { timers.push(setInterval(() => { if (dead || document.hidden) return; const p = f(); if (p && p.catch) p.catch(() => {}); }, ms)); }

    load();
    return {
      destroy() { dead = true; for (const t of timers) clearInterval(t); for (const f of offs) f(); },
      // Back inside the meeting: the sheet leaves full; the page is not drawn again. A tab is never a step of history
      // (it replaces the address), so the tab stays the one picked and the address is written to say it again.
      popstate() {
        const w = MF.where();
        if (dead || w.room !== room || !stage) return false;
        if (sheet) sheet.onPop();
        MF.setQuery("v", view === "tr" ? "" : view);
        return true;
      },
    };
  };
})();
