/* azaria-group — «עזריה בקבוצה» (DGO-2504). The screen of the office's group: it reads the service's API and writes the
   office's choices back through it; the tab is part of the address (the console mirrors it, G83). */
(function () {
  "use strict";
  const $ = (s, r) => (r || document).querySelector(s), $$ = (s, r) => [...(r || document).querySelectorAll(s)];
  const TABS = ["feed", "azaria", "access", "reports", "setup"];
  const REPORTS = {
    "door-daily": ["החשבון היומי של הדלת", "כמה נכנסו, כמה נחסמו, מאיפה"],
    "board-news": ["חדשות הלוח", "משימות חדשות, שינויים, שהושלמו · סיכום יומי"],
    "herd": ["דוח העדר", "עומס, זיכרון ודיסק של כל מחשבי הלשכה"],
    "desk": ["שולחן הבקשות", "מה פתוח, מה הובטח ועבר, מה הושלם"],
    "search": ["מעקב מקום ראשון בחיפוש", "המקום של האתרים שלנו בגוגל על כל ביטוי שבמעקב · היעד: מקום 1"],
  };
  // the app's root, whatever the console mounts it under (/a/azaria-group/…): the path without a trailing tab
  const parts = location.pathname.replace(/\/+$/, "").split("/");
  if (TABS.includes(parts[parts.length - 1])) parts.pop();
  const ROOT = parts.join("/") + "/";
  let settings = null;
  let lastFeed = [];
  let lastReports = null;            // api/status → reports (drawReportsLast)

  function toast(t) {
    const e = $("#toast"); e.textContent = t; e.classList.add("show");
    clearTimeout(e._t); e._t = setTimeout(() => e.classList.remove("show"), 2200);
  }
  async function api(path, body) {
    const r = await fetch(ROOT + path, body === undefined ? { cache: "no-store" } :
      { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    const doc = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(doc.detail || "השירות לא ענה");
    return doc;
  }
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  // the stamps are UTC («…Z»): shown in the viewer's own time
  const hhmm = (iso) => { const d = new Date(iso || ""); return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); };
  const get = (obj, path) => path.split(".").reduce((o, k) => (o || {})[k], obj);

  // ── tabs: the address is the state ──
  function show(tab, push) {
    if (!TABS.includes(tab)) tab = "feed";
    $$("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.t === tab));
    // the bar scrolls on a narrow screen: the open tab is brought into it (measured at 380×260 and 390: «הגדרה» opened by
    // its address sat 123 px outside the bar, and nothing on the screen said which tab was open)
    const on = $("#tabs button.on");
    if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest", inline: "nearest" });
    $$("section[data-p]").forEach((s) => { s.hidden = s.dataset.p !== tab; });
    const want = ROOT + (tab === "feed" ? "" : tab);
    if (location.pathname !== want) history[push ? "pushState" : "replaceState"](null, "", want);
  }
  $$("#tabs button").forEach((b) => b.addEventListener("click", () => show(b.dataset.t, true)));
  addEventListener("popstate", () => show(location.pathname.replace(/\/+$/, "").split("/").pop(), false));

  // ── the office's choices ──
  function drawSettings() {
    if (!settings) return;
    $$(".sw[data-set]").forEach((b) => b.classList.toggle("on", !!get(settings, b.dataset.set)));
    $$(".seg[data-set]").forEach((g) => {
      const v = get(settings, g.dataset.set);
      $$("button", g).forEach((b) => b.classList.toggle("on", b.dataset.v === v));
    });
    const az = settings.azaria;
    $("#mode-note").textContent = az.mode === "all" ? "על כל הודעה בקבוצה (הבוט צריך להיות מנהל בקבוצה)"
      : "רק «עזריה …», @הבוט, /ask או תגובה להודעה שלו";
    $("#door-note").textContent = az.door === "claude" ? "ישירות ל-Claude Desktop של הלשכה, בלי יישום עזריה"
      : "דרך יישום עזריה, עם המנוע שנבחר בו כברירת מחדל — כך זה יעבוד בהמשך מול כל ספק";
    const byBot = settings.group.source === "bot";
    $("#src-note").textContent = byBot ? "הבוט של הלשכה שומע את הקבוצה בעצמו — בלי החשבון של הבעלים"
      : "החשבון של הבעלים בטלגרם שומע את הקבוצה (יישום טלגרם)";
    $("#bot-row").hidden = $("#priv-row").hidden = !byBot;
    if (document.activeElement && document.activeElement.matches("#reports input, #g-form input")) return;  // never over an edit in progress
    $("#g-title-in").value = settings.group.title || "";
    $("#g-id-in").value = settings.group.chat_id || "";
    $("#reports").innerHTML = settings.reports.map((r) => {
      const [name, about] = REPORTS[r.id] || [r.id, ""];
      // the search report names what it follows: the phrases, the office's own sites (settings → search)
      const s = r.id === "search" && settings.search ? settings.search : null;
      const what = s && (s.phrases || []).length ? `${about} · «${s.phrases.join("», «")}» · ${(s.sites || []).join(", ")}`
        : about;
      return `<div class="row"><div class="grow"><b>${esc(name)}</b><div class="muted">${esc(what)}</div>` +
        `<div class="muted" data-last="${esc(r.id)}"></div></div>` +
        `<input class="time" type="time" value="${esc(r.at)}" data-rep="${esc(r.id)}" aria-label="שעה">` +
        `<button class="sw ${r.on ? "on" : ""}" data-rep="${esc(r.id)}" aria-label="${esc(name)}"></button></div>`;
    }).join("");
    drawReportsLast();
  }
  // what each report did last, and the clock its hours are read in (relay/reports.py, through api/status) — so nobody
  // guesses whether «08:00» is the office's hour or the machine's
  function drawReportsLast() {
    const rs = lastReports || {};
    $$("#reports [data-last]").forEach((el) => {
      const s = rs[el.dataset.last];
      // the day and the hour are ONE left-to-right run: two runs in a Hebrew line swap places (measured: «07:30 25.11»)
      const when = s && s.day ? ` · <bdi dir="ltr">${esc(`${s.day.slice(8, 10)}.${s.day.slice(5, 7)} ${s.at || ""}`)}</bdi>` : "";
      el.innerHTML = s ? `בפעם האחרונה: ${esc(s.result || "")}${when}` : "";
    });
    $("#rep-zone").innerHTML = rs.zone ? `השעות לפי השעון של הלשכה: <bdi dir="ltr">${esc(rs.zone)}</bdi>` : "";
  }
  function nested(path, value) {
    const keys = path.split("."), out = {};
    let o = out;
    keys.slice(0, -1).forEach((k) => { o = o[k] = {}; });
    o[keys[keys.length - 1]] = value;
    return out;
  }
  async function save(change, said) {
    // the people card too: it is the settings' list beside the feed's speakers (measured: «הוסף» saved, the card did not move)
    try { settings = await api("api/settings", change); drawSettings(); drawPeople(lastFeed); toast(said); }
    catch (e) { toast("לא נשמר: " + e.message); }
  }
  document.addEventListener("click", (ev) => {
    const sw = ev.target.closest(".sw[data-set]");
    if (sw) return save(nested(sw.dataset.set, !sw.classList.contains("on")), sw.getAttribute("aria-label") + (sw.classList.contains("on") ? " — כבוי" : " — דלוק"));
    const seg = ev.target.closest(".seg[data-set] button");
    if (seg) return save(nested(seg.parentElement.dataset.set, seg.dataset.v), seg.textContent + " — נבחר");
    const rep = ev.target.closest(".sw[data-rep]");
    if (rep) return save({ reports: [{ id: rep.dataset.rep, on: !rep.classList.contains("on") }] }, rep.getAttribute("aria-label") + (rep.classList.contains("on") ? " — כבוי" : " — דלוק"));
  });
  document.addEventListener("change", (ev) => {
    const t = ev.target.closest("input.time[data-rep]");
    if (t) save({ reports: [{ id: t.dataset.rep, at: t.value }] }, "השעה נשמרה: " + t.value);
  });
  $("#g-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    save({ group: { title: $("#g-title-in").value.trim(), chat_id: $("#g-id-in").value.trim() } }, "הקבוצה נשמרה");
    document.activeElement && document.activeElement.blur();
  });

  // ── what the group is doing ──
  function drawStatus(st) {
    $("#enforce").hidden = !!st.enforced;
    const h = $("#health");
    h.className = "chip " + ["ok", "warn", "bad"][st.code];
    h.textContent = ["● עובד", "● משהו מחכה", "● לא עובד"][st.code];
    const g = st.group || {};
    $("#gname").textContent = g.title || "הקבוצה";
    $("#gsub").textContent = (settings && settings.provider === "whatsapp" ? "וואטסאפ" : "טלגרם") +
      (st.relay && st.relay.session ? " · עזריה בשיחה" : " · אין שיחה");
    $("#g-title").textContent = g.title || "—";
    $("#g-id").textContent = g.chat_id || "—";
    $("#g-note").textContent = g.chat_id ? "הקבוצה שהמאזין מקשיב לה" : "עוד לא נבחרה קבוצה";
    const d = (st.relay && st.relay.desk) || {};
    $("#s-open").textContent = d.open != null ? d.open : "–";
    $("#s-unans").textContent = d.unanswered != null ? d.unanswered : "–";
    $("#s-over").textContent = d.overdue != null ? d.overdue : "–";
    $("#s-ren").textContent = st.relay ? (st.relay.renewals || []).length : "–";
    // the screen's words when the grader gives them (`he`, msg 2253: his screen read the CLI's English, a session id
    // and a door's raw HTTP answer); an older grader's English otherwise
    const heb = Array.isArray(st.lines_he) && st.lines_he.length > 0;
    const ptext = (p) => (heb && p.he) || p.text;
    const probs = (st.problems || []).map((p) => `<li class="p${p.level}">${esc(ptext(p))}</li>`);
    // the grader's lines without its problems (drawn above, in their own colour): a problem's line ends with its text
    const told = (st.problems || []).map(ptext);
    $("#s-lines").innerHTML = probs.join("") + ((heb ? st.lines_he : st.lines) || []).filter((l) => !told.some((t) => l.endsWith(t))).slice(0, 3)
      .map((l) => `<li>${esc(l)}</li>`).join("");
    drawBot(st.bot, settings && settings.group.source === "bot");
    lastReports = st.reports || null;
    drawReportsLast();
    const r = st.relay || {};
    // the session by what it is, not by its id (msg 2253): the id stays one hover away, for whoever needs it
    $("#sess").textContent = r.session ? (String(r.session).startsWith("pending-") ? "נפתחת עכשיו" : "פעילה") : "—";
    $("#sess").title = r.session || "";
    const last = (r.renewals || []).slice(-1)[0];
    $("#sess-note").textContent = r.session ? (r.kept ? "נפתחה בהחלפה" : "השיחה שהמאזין קיבל") +
      (last ? ` · ההחלפה האחרונה ${hhmm(last.at)}` : "") : "המאזין לא כתב מצב";
  }
  // the office's bot, where it hears the group (relay/botsource.py): who it is, how it sits there, the chats it is in
  function drawBot(b, byBot) {
    const chip = (el, cls, text) => { el.className = "chip " + cls; el.textContent = text; };
    $("#bot-chats-card").hidden = !(byBot && b && (b.chats || []).length);
    if (!byBot) return;
    if (!b) {
      $("#bot-note").textContent = "המאזין עוד לא קרא את הבוט";
      chip($("#bot-chip"), "warn", "מחכה"); $("#priv").textContent = "לא ידוע"; chip($("#priv-chip"), "", "–");
      return;
    }
    const member = { administrator: "מנהל בקבוצה", creator: "מנהל בקבוצה", member: "חבר בקבוצה",
      left: "לא בקבוצה", kicked: "הוצא מהקבוצה" }[b.member] || "";
    $("#bot-note").textContent = b.error ? b.error : "מ«סודות» — הטוקן לא מוצג ולא עובר כאן";
    const bc = $("#bot-chip");
    bc.className = "chip " + (b.error || ["left", "kicked"].includes(b.member) ? "bad" : "ok");
    // the @handle in its own direction: in a Hebrew line «@name» came out «name@» (measured on the photo)
    bc.innerHTML = (b.bot ? `<bdi dir="ltr">@${esc(b.bot)}</bdi>` : "בלי בוט") + (member ? " · " + esc(member) : "");
    if (b.reads_all === true) { $("#priv").textContent = "כבוי — הבוט מקבל כל הודעה"; chip($("#priv-chip"), "ok", "תקין"); }
    else if (b.reads_all === false) {
      $("#priv").innerHTML = 'פועל — הבוט מקבל רק פניות אליו, תגובות ופקודות. כדי שיקבל כל הודעה: מנהל בקבוצה, או ' +
        '<bdi dir="ltr">/setprivacy</bdi> אצל <bdi dir="ltr">@BotFather</bdi>';
      chip($("#priv-chip"), "warn", "רק פניות");
    } else { $("#priv").textContent = "לא ידוע"; chip($("#priv-chip"), "", "–"); }
    const chosen = String((settings && settings.group.chat_id) || "");
    $("#bot-chats").innerHTML = (b.chats || []).map((c) =>
      `<div class="row"><div class="grow"><b>${esc(c.title || c.id)}</b><div class="muted" dir="ltr">${esc(c.id)}</div></div>` +
      (String(c.id) === chosen ? '<span class="chip ok">הקבוצה של הלשכה</span>'
        : `<button class="btn" data-pick="${esc(c.id)}" data-title="${esc(c.title)}">בחר</button>`) + "</div>").join("");
  }
  document.addEventListener("click", (ev) => {
    const p = ev.target.closest("button[data-pick]");
    if (p) save({ group: { chat_id: p.dataset.pick, title: p.dataset.title || "" } }, "הקבוצה נשמרה: " + (p.dataset.title || p.dataset.pick));
  });
  // «ניהול גישה» (azg-401): who may command besides the owner's own account — by Telegram id, offered from who spoke
  function drawPeople(msgs) {
    if (!settings) return;
    const people = settings.access.people || [];
    const ids = new Set(people.map((p) => p.split(" ")[0]));
    $("#people").innerHTML = people.length ? people.map((p) => {
      const [id, ...name] = p.split(" ");
      return `<div class="row"><div class="grow"><b>${esc(name.join(" ") || id)}</b><div class="muted" dir="ltr">${esc(id)}</div></div>` +
        `<button class="btn" data-unperson="${esc(id)}">הסר</button></div>`;
    }).join("") : `<div class="muted">${settings.group.source === "bot"
      ? "עוד אין — בלשכה שנשמעת דרך הבוט אף אחד לא פוקד עד שמוסיפים כאן" : "עוד אין — רק החשבון של הבעלים פוקד"}</div>`;
    const seen = new Map();
    (msgs || []).forEach((m) => { if (m.sender_id && !m.bot && !ids.has(m.sender_id)) seen.set(m.sender_id, m.sender); });
    $("#speakers-card").hidden = !seen.size;
    $("#speakers").innerHTML = [...seen].map(([id, name]) =>
      `<div class="row"><div class="grow"><b>${esc(name || id)}</b><div class="muted" dir="ltr">${esc(id)}</div></div>` +
      `<button class="btn" data-person="${esc(id)}" data-name="${esc(name)}">הוסף</button></div>`).join("");
  }
  // by ID, on the list as it is NOW (read again just before): never a position in a list a refresh replaced, never a
  // stale list that would bring back a person removed elsewhere (the second reader)
  async function people_now() {
    try { return ((await api("api/settings")).access || {}).people || []; }
    catch (e) { return (settings.access.people || []); }
  }
  document.addEventListener("click", async (ev) => {
    const add = ev.target.closest("button[data-person]");
    if (add) {
      const id = add.dataset.person, name = (add.dataset.name || "").slice(0, 60);
      const now = (await people_now()).filter((p) => p.split(" ")[0] !== id);
      return save({ access: { people: [...now, (id + " " + name).trim()] } }, "נוסף: " + (name || id));
    }
    const rm = ev.target.closest("button[data-unperson]");
    if (rm) {
      const id = rm.dataset.unperson;
      const now = (await people_now()).filter((p) => p.split(" ")[0] !== id);
      return save({ access: { people: now } }, "הוסר: " + id);
    }
  });
  function drawFeed(msgs) {
    const box = $("#feed");
    box.innerHTML = msgs.length ? msgs.map((m) =>
      `<div class="msg ${m.bot ? "" : "me"}"><div class="b"><div class="who">${esc(m.sender)} · ${esc(m.msg)}</div>${esc(m.text)}` +
      `<div class="t">${esc(hhmm(m.at))}${m.answered ? " · ✓ נענתה" : ""}</div></div></div>`).join("")
      : '<div class="muted">אין הודעות זכורות לקבוצה הזו</div>';
    box.scrollTop = box.scrollHeight;
  }
  function drawDesk(open) {
    $("#desk").innerHTML = open.length ? open.map((d) =>
      `<div class="row"><div class="grow"><b>${esc(d.msg)}</b> · ${esc(d.state === "working" ? "בעבודה" : "התקבלה")} ${esc((d.items || []).join(", "))}` +
      `<div class="muted">${esc(d.text)}</div>${d.promise ? `<div class="muted">הובטח: ${esc(d.promise)}</div>` : ""}</div></div>`).join("")
      : '<div class="muted">אין בקשה פתוחה</div>';
  }
  async function load() {
    try {
      settings = await api("api/settings"); drawSettings(); drawPeople(lastFeed);   // shown even when the rest fails
      const [st, fd, dk] = await Promise.all([api("api/status"), api("api/feed?n=40"), api("api/desk")]);
      lastFeed = fd.messages || [];
      drawStatus(st); drawFeed(lastFeed); drawDesk(dk.open || []); drawPeople(lastFeed);
    } catch (e) { toast("השירות לא ענה: " + e.message); }
  }
  show(location.pathname.replace(/\/+$/, "").split("/").pop(), false);
  load();
  setInterval(load, 30000);
})();
