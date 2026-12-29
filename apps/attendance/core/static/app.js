/* נוכחות — the office's time clock. One page; its screen is its URL (path under the app's mount),
   its data from ./api/state (JSON). */
/* @bina-said:start */
// (in the office's language: the page's `L` from the bina-lang runtime when it has one, else the Hebrew — DGO-3313)
var binaSaid = (status) => ((L) => (!status ? L("אין תשובה מהשירות", "The service did not answer")
  : status < 300 ? L("התשובה אינה מה שהמסך ציפה לו — רענן את הדף", "The response wasn't what this page expected — refresh the page")
  : status === 401 ? L("הכניסה פגה — רענן את הדף", "Your sign-in expired — refresh the page")
  : status === 403 ? L("אין הרשאה לפעולה הזאת", "You don't have permission to do this")
  : status === 404 ? L("השירות לא מכיר את הבקשה הזאת", "The service doesn't recognize this request")
  : status > 501 && status < 505 ? L("השירות אינו זמין כרגע", "The service is not available right now")
  : status >= 500 ? L("השירות נתקל בשגיאה", "The service ran into an error")
  : L("הבקשה נדחתה", "The request was refused")))(
    (typeof window !== "undefined" && typeof window.L === "function") ? window.L : (he) => he);
// a request that could not even be sent answers like one that was refused, with status 0
var binaNoAnswer = () => ({ ok: false, status: 0, json: async () => ({}), text: async () => "" });
/* @bina-said:end */
const MOUNT = (() => { try { const p = new URL(document.baseURI || location.href).pathname; return p.endsWith("/") ? p : p.replace(/[^/]*$/, ""); } catch (e) { return "/"; } })();
const TABS = ["today", "journal", "calendar", "reports", "projects", "people"];
let S = null, R = { tab: "today", month: "", who: "me" }, fetchedAt = Date.now(), editing = null, confirming = 0, selDay = "", tick = null, msgT = null;

const esc = x => String(x == null ? "" : x).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = m => { m = Math.max(0, Math.round(m)); const h = Math.floor(m / 60), r = m % 60; return h ? (r ? h + ":" + String(r).padStart(2, "0") : h + ":00") : m + " דק׳"; };
const fmtD = d => { const p = (d || "").split("-"); return p.length === 3 ? p[2] + "." + p[1] + "." + p[0].slice(2) : d; };
const mins = (h, m) => (Number(h) || 0) * 60 + (Number(m) || 0);
function showMsg(t) { const el = document.getElementById("msg"); el.textContent = t; el.hidden = false; clearTimeout(msgT); msgT = setTimeout(() => { el.hidden = true; }, 2600); }
function projName(id) { const p = (S.projects || []).find(x => x.id === id); return p ? p.name : id; }
function personName(a) { if (a === "me") return "אני (" + (S.me.display || S.me.account) + ")"; if (a === "all") return "כל האנשים"; const p = (S.people || []).find(x => x.account === a); return p ? p.display : a; }

function parseRoute() {
  const tail = location.pathname.indexOf(MOUNT) === 0 ? location.pathname.slice(MOUNT.length) : "";
  const P = tail.split("/").filter(Boolean).map(decodeURIComponent);
  return { tab: TABS.includes(P[0]) ? P[0] : "today", month: /^\d{4}-\d{2}$/.test(P[1] || "") ? P[1] : "", who: P[2] || "me" };
}
function go(next) {
  R = Object.assign({}, R, next);
  const parts = [R.tab];
  if (R.month) parts.push(R.month);
  if (R.who && R.who !== "me") parts.push(R.who);
  const url = MOUNT + parts.map(encodeURIComponent).join("/");
  if (location.pathname !== url) history.pushState(null, "", url);
  render();
}

function scoped() {
  const who = R.who || "me";
  const acct = who === "all" ? null : (who === "me" ? S.me.account : who);
  return (S.entries || []).filter(e => acct === null || e.person === acct);
}
function myRunning() { return (S.running || []).filter(r => r.person === S.me.account); }
function elapsedOf(r) { return Math.max(0, Math.round(((Date.parse(S.now) - Date.parse(r.started_at)) + (Date.now() - fetchedAt)) / 1000)); }
const clockStr = sec => { const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60; return h + ":" + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0"); };

async function load() {
  const q = "view=all" + (R.month ? "&month=" + encodeURIComponent(R.month) : "");
  try {
    const r = await fetch("./api/state?" + q, { headers: { Accept: "application/json" } });
    const doc = await r.json();
    if (doc.error) throw new Error(doc.error);
    S = doc; fetchedAt = Date.now();
    R.month = S.month;
    if (!R.who) R.who = "me";
    if (R.who !== "me" && R.who !== "all" && !(S.people || []).some(p => p.account === R.who)) R.who = "me";
    render();
  } catch (e) { showMsg("לא נטען: " + e.message); }
}
async function api(method, path, body) {
  const r = await fetch("./" + path, { method, headers: { "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const doc = await r.json().catch(() => ({}));
  if (!r.ok || doc.error) throw new Error(doc.error || binaSaid(r.status));   // in words, never a status code (G77)
  return doc;
}

/* ── the frame around the tab: who, month, the tab's links ──────────────────────────────────────────── */
function drawChrome() {
  const who = document.getElementById("who");
  if (!who.dataset.done) {
    who.addEventListener("change", () => go({ who: who.value }));
    document.getElementById("month").addEventListener("change", e => { if (/^\d{4}-\d{2}$/.test(e.target.value)) go({ month: e.target.value }); });
    document.querySelectorAll("#tabs a").forEach(a => a.addEventListener("click", ev => { ev.preventDefault(); go({ tab: a.dataset.tab }); }));
    who.dataset.done = "1";
  }
  const opts = [["me", personName("me")]];
  if (S.me.admin) { opts.push(["all", "כל האנשים"]); (S.people || []).forEach(p => { if (p.account !== S.me.account) opts.push([p.account, p.display || p.account]); }); }
  who.innerHTML = opts.map(([v, t]) => `<option value="${esc(v)}"${v === R.who ? " selected" : ""}>${esc(t)}</option>`).join("");
  document.getElementById("month").value = R.month || "";
  document.querySelectorAll("#tabs a").forEach(a => a.classList.toggle("on", a.dataset.tab === R.tab));
}

function table(rows, cols, empty) {
  if (!rows.length) return `<p class="muted">${esc(empty || "אין רשומות")}</p>`;
  return `<table><thead><tr>${cols.map(c => `<th${c.num ? ' class="num"' : ""}>${esc(c.h)}</th>`).join("")}</tr></thead><tbody>` +
    rows.map(r => `<tr>${cols.map(c => `<td${c.num ? ' class="num"' : ""}>${c.f(r)}</td>`).join("")}</tr>`).join("") + `</tbody></table>`;
}
const paidBadge = p => p ? '<span class="badge paid">שולם</span>' : '<span class="badge open">לא שולם</span>';

/* ── היום: the timer, today's entries, add hours ────────────────────────────────────────────────────── */
function renderToday() {
  const day = S.today, list = scoped().filter(e => e.date === day), run = myRunning()[0];
  const projOpts = p => S.projects.map(x => `<option value="${esc(x.id)}"${x.id === p ? " selected" : ""}>${esc(x.name)}</option>`).join("");
  const timer = run
    ? `<div class="timer">
         <div><div class="muted">רץ עכשיו · ${esc(projName(run.project))}</div><div class="clock on" id="clock">${clockStr(elapsedOf(run))}</div></div>
         <button class="danger" id="t-stop">סיים</button>
       </div>`
    : `<div class="timer">
         <label>פרויקט <select id="t-proj">${projOpts("")}</select></label>
         <button class="primary" id="t-start">התחל</button>
       </div>`;
  const total = list.reduce((a, e) => a + e.minutes, 0);
  const rows = list.map(e => ({ e }));
  const html = `
  <section class="card"><h2>שעון</h2>${timer}</section>
  <section class="card">
    <h2>היום · ${esc(fmtD(day))} <span class="muted tot">· סה״כ <b>${fmt(total)}</b></span></h2>
    ${table(rows, [
      { h: "פרויקט", f: r => esc(projName(r.e.project)) },
      { h: "משך", num: true, f: r => fmt(r.e.minutes) },
      { h: "הערה", f: r => esc(r.e.note) },
      { h: "שולם", f: r => paidBadge(r.e.paid) },
      { h: "פעולה", f: r => `<button class="small" data-paid="${r.e.id}" data-val="${r.e.paid ? 0 : 1}">${r.e.paid ? "בטל שולם" : "סמן שולם"}</button> <button class="small" data-del="${r.e.id}">מחק</button>` },
    ], "אין שעות רשומות להיום")}
  </section>
  <section class="card"><h2>הוספת שעות</h2>
    <div class="row">
      <label>תאריך <input type="date" id="a-date" value="${esc(day)}"></label>
      <label>פרויקט <select id="a-proj">${projOpts("")}</select></label>
      <label>שעות <input type="number" id="a-h" min="0" max="24" value="0" style="width:70px"></label>
      <label>דקות <input type="number" id="a-m" min="0" max="59" step="5" value="0" style="width:70px"></label>
      <label>הערה <input type="text" id="a-note" placeholder="מה עבדת"></label>
      <label><input type="checkbox" id="a-paid"> שולם</label>
      <button class="primary" id="a-add">הוסף</button>
    </div>
    <p class="muted">"אתמול" — פשוט שנה את התאריך; אפשר להוסיף לכל יום.</p>
  </section>`;
  document.getElementById("view").innerHTML = html;
  if (run) { clearInterval(tick); tick = setInterval(() => { const el = document.getElementById("clock"); if (el) el.textContent = clockStr(elapsedOf(run)); }, 1000); } else clearInterval(tick);
  const tStart = document.getElementById("t-start");
  if (tStart) tStart.onclick = async () => {
    try { await api("POST", "api/timer", { action: "start", project: document.getElementById("t-proj").value }); await load(); }
    catch (e) { showMsg(e.message); }
  };
  const tStop = document.getElementById("t-stop");
  if (tStop) tStop.onclick = async () => {
    try { const r = await api("POST", "api/timer", { action: "stop" }); showMsg("נשמרו " + fmt(r.minutes)); await load(); }
    catch (e) { showMsg(e.message); }
  };
  const add = document.getElementById("a-add");
  if (add) add.onclick = async () => {
    const m = mins(document.getElementById("a-h").value, document.getElementById("a-m").value);
    if (m <= 0) return showMsg("סמן משך גדול מאפס");
    try {
      await api("POST", "api/entries", {
        person: S.me.account, project: document.getElementById("a-proj").value,
        date: document.getElementById("a-date").value, minutes: m,
        note: document.getElementById("a-note").value, paid: document.getElementById("a-paid").checked,
      });
      await load(); showMsg("נוספו " + fmt(m));
    } catch (e) { showMsg(e.message); }
  };
}

/* ── יומן: every entry of the month, editable ─────────────────────────────────────────────────────────── */
function entryRow(r) {
  if (editing === r.e.id) {
    const p = r.e;
    const h = Math.floor(p.minutes / 60), m = p.minutes % 60;
    return `<td colspan="7"><div class="row">
      <label>תאריך <input type="date" data-e="date" value="${esc(p.date)}"></label>
      <label>פרויקט <select data-e="project">${S.projects.map(x => `<option value="${esc(x.id)}"${x.id === p.project ? " selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
      <label>שעות <input type="number" data-e="h" min="0" max="24" value="${h}" style="width:70px"></label>
      <label>דקות <input type="number" data-e="m" min="0" max="59" step="5" value="${m}" style="width:70px"></label>
      <label>הערה <input type="text" data-e="note" value="${esc(p.note)}"></label>
      <label><input type="checkbox" data-e="paid"${p.paid ? " checked" : ""}> שולם</label>
      <button class="primary small" data-save="${p.id}">שמור</button> <button class="small" data-cancel="1">ביטול</button>
    </div></td>`;
  }
  const cells = [
    esc(fmtD(r.e.date)), esc(personName(r.e.person)), esc(projName(r.e.project)), fmt(r.e.minutes), esc(r.e.note),
    paidBadge(r.e.paid),
    `<button class="small" data-edit="${r.e.id}">עריכה</button> ${confirming === r.e.id ? `<button class="small danger" data-del="${r.e.id}">בטוח?</button>` : `<button class="small" data-del="${r.e.id}">מחק</button>`}`,
  ];
  const showWho = R.who === "all";
  const use = showWho ? cells : cells.filter((_, i) => i !== 1);
  const numAt = showWho ? 3 : 2;
  return use.map((c, i) => `<td${i === numAt ? ' class="num"' : ""}>${c}</td>`).join("");
}
function renderJournal() {
  const list = scoped().slice().sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : b.id - a.id));
  const showWho = R.who === "all";
  const head = ["תאריך"].concat(showWho ? ["מי"] : []).concat(["פרויקט", "משך", "הערה", "שולם", "פעולה"]);
  const total = list.reduce((a, e) => a + e.minutes, 0);
  const html = `<section class="card"><h2>יומן · ${esc(R.month)} <span class="muted tot">· סה״כ <b>${fmt(total)}</b></span></h2>` +
    (list.length
      ? `<table><thead><tr>${head.map((h, i) => `<th${i === (showWho ? 3 : 2) ? ' class="num"' : ""}>${esc(h)}</th>`).join("")}</tr></thead><tbody>` +
        list.map(e => `<tr>${entryRow({ e })}</tr>`).join("") + `</tbody></table>`
      : `<p class="muted">אין שעות בחודש הזה</p>`) + `</section>`;
  document.getElementById("view").innerHTML = html;
  wireRows();
}

function wireRows() {
  document.querySelectorAll("[data-edit]").forEach(b => b.onclick = () => { editing = Number(b.dataset.edit); confirming = 0; render(); });
  document.querySelectorAll("[data-cancel]").forEach(b => b.onclick = () => { editing = null; render(); });
  document.querySelectorAll("[data-save]").forEach(b => b.onclick = async () => {
    const tr = b.closest("tr"), g = sel => tr.querySelector(`[data-e="${sel}"]`);
    try {
      await api("POST", "api/entries", {
        id: Number(b.dataset.save), date: g("date").value, project: g("project").value,
        minutes: mins(g("h").value, g("m").value), note: g("note").value, paid: g("paid").checked,
      });
      editing = null; await load(); showMsg("נשמר");
    } catch (e) { showMsg(e.message); }
  });
  document.querySelectorAll("[data-del]").forEach(b => b.onclick = async () => {
    const id = Number(b.dataset.del);
    if (confirming !== id) { confirming = id; render(); return; }
    try { await api("DELETE", "api/entries/" + id); confirming = 0; await load(); showMsg("נמחק"); }
    catch (e) { showMsg(e.message); }
  });
  document.querySelectorAll("[data-paid]").forEach(b => b.onclick = async () => {
    try { await api("POST", "api/entries", { id: Number(b.dataset.paid), paid: b.dataset.val === "1" }); await load(); }
    catch (e) { showMsg(e.message); }
  });
}

/* ── לוח שנה: a month grid with the day's hours, click a day for its entries ──────────────────────────── */
function renderCalendar() {
  const [y, mo] = R.month.split("-").map(Number);
  const first = new Date(y, mo - 1, 1), days = new Date(y, mo, 0).getDate();
  const start = first.getDay(); // 0 = Sunday
  const byDay = {};
  scoped().forEach(e => { (byDay[e.date] = byDay[e.date] || []).push(e); });
  const names = ["א׳", "ב׳", "ג׳", "ד׳", "ה׳", "ו׳", "ש׳"];
  let cells = names.map(n => `<div class="hd">${n}</div>`).join("");
  for (let i = 0; i < start; i++) cells += `<div class="day empty"></div>`;
  for (let d = 1; d <= days; d++) {
    const date = `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const list = byDay[date] || [], tot = list.reduce((a, e) => a + e.minutes, 0);
    cells += `<div class="day${list.length ? " has" : ""}${selDay === date ? " sel" : ""}" data-day="${date}"><span class="n">${d}</span>${tot ? `<span class="h">${fmt(tot)}</span>` : ""}</div>`;
  }
  const dayList = selDay ? scoped().filter(e => e.date === selDay) : [];
  const html = `<section class="card"><h2>לוח שנה · ${esc(R.month)}</h2><div class="grid7">${cells}</div></section>` +
    (selDay ? `<section class="card"><h2>${esc(fmtD(selDay))}</h2>` + table(dayList.map(e => ({ e })), [
      { h: "פרויקט", f: r => esc(projName(r.e.project)) }, { h: "משך", num: true, f: r => fmt(r.e.minutes) },
      { h: "הערה", f: r => esc(r.e.note) }, { h: "שולם", f: r => paidBadge(r.e.paid) },
    ], "אין שעות ביום הזה") + `</section>` : "");
  document.getElementById("view").innerHTML = html;
  document.querySelectorAll("[data-day]").forEach(c => c.onclick = () => { selDay = selDay === c.dataset.day ? "" : c.dataset.day; render(); });
}

/* ── דוחות: per person and per project, and marking the month paid ─────────────────────────────────────── */
function renderReports() {
  const list = scoped();
  const byPerson = {};
  list.forEach(e => { const p = (byPerson[e.person] = byPerson[e.person] || { min: 0, paid: 0 }); p.min += e.minutes; if (e.paid) p.paid += e.minutes; });
  const people = Object.keys(byPerson).map(a => ({ a, ...byPerson[a] })).sort((x, y) => y.min - x.min);
  const byProj = {};
  list.forEach(e => { byProj[e.project] = (byProj[e.project] || 0) + e.minutes; });
  const projs = Object.keys(byProj).map(p => ({ p, min: byProj[p] })).sort((x, y) => y.min - x.min);
  const tot = list.reduce((a, e) => a + e.minutes, 0), paid = list.filter(e => e.paid).reduce((a, e) => a + e.minutes, 0);
  const html = `<section class="card"><h2>דוחות · ${esc(R.month)}</h2>
    <p class="tot">סה״כ <b>${fmt(tot)}</b> · שולם <b>${fmt(paid)}</b> · לא שולם <b>${fmt(tot - paid)}</b></p>
    <h2>לפי איש</h2>${table(people.map(x => ({ x })), [
      { h: "מי", f: r => esc(personName(r.x.a)) }, { h: "סה״כ", num: true, f: r => fmt(r.x.min) },
      { h: "שולם", num: true, f: r => fmt(r.x.paid) }, { h: "לא שולם", num: true, f: r => fmt(r.x.min - r.x.paid) },
    ], "אין שעות בחודש הזה")}
    <h2>לפי פרויקט</h2>${table(projs.map(x => ({ x })), [
      { h: "פרויקט", f: r => esc(projName(r.x.p)) }, { h: "שעות", num: true, f: r => fmt(r.x.min) },
    ], "אין שעות בחודש הזה")}
    ${S.me.admin ? `<div class="row"><button class="warn" id="paid-all">סמן את כל ${esc(R.month)} כשולם</button></div>` : ""}
  </section>`;
  document.getElementById("view").innerHTML = html;
  const b = document.getElementById("paid-all");
  if (b) b.onclick = async () => {
    try { const r = await api("POST", "api/paid", { month: R.month }); await load(); showMsg("סומנו " + r.changed + " רשומות כשולם"); }
    catch (e) { showMsg(e.message); }
  };
}

/* ── פרויקטים: the office's own list — an admin adds one and renames one ───────────────────────────────── */
function renderProjects() {
  const mine = S.me.admin;
  const rows = S.projects.map(p => !mine ? `<li>${esc(p.name)}</li>`
    : editing === p.id
      ? `<li class="row"><input type="text" maxlength="80" data-name="${esc(p.id)}" aria-label="שם הפרויקט" value="${esc(p.name)}">
           <button class="primary small" data-rename="${esc(p.id)}">שמור</button> <button class="small" data-cancel="1">ביטול</button></li>`
      : `<li class="row"><span class="grow">${esc(p.name)}</span><button class="small" data-pedit="${esc(p.id)}">שינוי שם</button></li>`).join("");
  document.getElementById("view").innerHTML = `<section class="card"><h2>פרויקטים</h2><ul class="list">${rows}</ul></section>` +
    (mine ? `<section class="card"><h2>פרויקט חדש</h2><form class="row" id="p-new">
      <label class="grow">שם <input type="text" maxlength="80" id="p-name" placeholder="לקוח, או עבודה פנימית"></label>
      <button class="primary">הוסף</button></form></section>` : "");
  const save = async (body, said) => { try { await api("POST", "api/projects", body); editing = null; await load(); showMsg(said); } catch (e) { showMsg(e.message); } };
  document.querySelectorAll("[data-pedit]").forEach(b => b.onclick = () => { editing = b.dataset.pedit; render(); });
  document.querySelectorAll("[data-rename]").forEach(b => b.onclick = () => save({ id: b.dataset.rename, name: document.querySelector(`[data-name="${b.dataset.rename}"]`).value }, "השם שונה"));
  const add = document.getElementById("p-new");
  if (add) add.onsubmit = ev => { ev.preventDefault(); save({ name: document.getElementById("p-name").value }, "הפרויקט נוסף"); };
}

/* ── אנשים: the office's people and accounts ──────────────────────────────────────────────────────────── */
function renderPeople() {
  const role = r => r === "admin" ? "הרשאות מלאות" : r === "agent" ? "עזריה" : "חבר";  // the office's agent is Azaria by name (msg 6296, DGO-3834)
  const state = s => ({ active: "פעיל", invited: "הוזמן", planned: "עוד לא בלשכה" }[s] || s || "");
  const html = `<section class="card"><h2>אנשי הלשכה</h2>` + table((S.people || []).map(p => ({ p })), [
    { h: "שם", f: r => esc(r.p.display || r.p.account) }, { h: "חשבון", f: r => `<span dir="ltr">${esc(r.p.account)}</span>` },
    { h: "הרשאות", f: r => esc(role(r.p.role)) }, { h: "מצב", f: r => esc(state(r.p.state)) },
    { h: "", f: r => `<button class="small" data-show="${esc(r.p.account)}">השעות</button>` },
  ], "אין אנשים") + `</section>`;
  document.getElementById("view").innerHTML = html;
  document.querySelectorAll("[data-show]").forEach(b => b.onclick = () => go({ tab: "journal", who: b.dataset.show }));
}

/* ── render ─────────────────────────────────────────────────────────────────────────────────────────── */
function render() {
  if (!S) return;
  drawChrome();
  clearInterval(tick);
  if (R.tab === "today") renderToday();
  else if (R.tab === "journal") renderJournal();
  else if (R.tab === "calendar") renderCalendar();
  else if (R.tab === "reports") renderReports();
  else if (R.tab === "projects") renderProjects();
  else renderPeople();
  wireRows();
}

window.addEventListener("popstate", () => { Object.assign(R, parseRoute()); load(); });
(function boot() {
  Object.assign(R, parseRoute());
  load();
})();
