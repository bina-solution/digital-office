// «קלוד קוד»'s screen (DGO-4336): connect a Claude account through Claude Code's own sign-in, see that it works, try it.
// The sign-in itself is Anthropic's page; this screen only passes the code the person copied from it to the CLI.
"use strict";
const $ = (s) => document.querySelector(s);
const main = $("#main");
const H = { "content-type": "application/json", "x-requested-with": "claude-code" };
let state = null, view = "", timer = null, poll = null, busy = false, tryLive = null;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clock = (iso) => new Date(iso).toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit" });
const day = (iso) => new Date(iso).toLocaleDateString("he-IL", { day: "numeric", month: "numeric", year: "numeric" });
function daysLeft(iso) {
  const d = Math.ceil((Date.parse(iso) - Date.now()) / 86400000);
  return d === 1 ? "מחר" : d <= 0 ? "היום" : `בעוד ${d} ימים`;
}
const secs = (ms) => (ms / 1000).toFixed(1).replace(/\.0$/, "") + " ש׳";
const PLAN = { max: "Max", pro: "Pro", team: "Team", enterprise: "Enterprise" };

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

async function api(path, body) {
  const r = await fetch(path, body === undefined ? { headers: { "x-requested-with": "claude-code" } } : { method: "POST", headers: H, body: JSON.stringify(body) })
    .catch(binaNoAnswer);
  let j = {};
  try { j = await r.json(); } catch { /* not JSON */ }
  if (!r.ok) { const e = new Error(j.error || binaSaid(r.status)); e.code = j.code; throw e; }
  return j;
}

async function load(fresh, quiet) {
  const was = state && state.login && state.login.logged_in;
  try { state = await api("api/state" + (fresh ? "?fresh=1" : "")); }
  catch (e) { return quiet ? undefined : render("error", { why: e.message }); }
  if (busy) return;
  if (quiet && view === "connected" && was === state.login.logged_in) return;   // nothing a person would see changed
  if (state.login.logged_in) return render("connected");
  if (state.pending) return render("step");
  render("closed");
}

function render(name, opts = {}) {
  view = name;
  clearInterval(timer); timer = null;
  screens[name](opts);
}

const screens = {
  error({ why }) {
    main.innerHTML = `<div class="banner bad"><b>✕</b><div><b>המסך לא קיבל תשובה מהיישום.</b> ${esc(why)}<br><button class="link" id="again">נסה שוב</button></div></div>`;
    $("#again").onclick = () => load(true);
  },
  closed() {
    const why = state.login.known ? "" : `<div class="banner warn"><b>!</b><div>Claude Code לא ענה כשנשאל אם הוא מחובר. אפשר בכל זאת לנסות להתחבר.</div></div>`;
    main.innerHTML = `${why}
      <div class="card">
        <span class="chip off"><span class="dot"></span>עוד לא מחובר</span>
        <h2 style="margin-top:10px">חבר את חשבון Claude שלך</h2>
        <p class="muted" style="margin:0 0 14px">עזריה יעבוד דרך Claude Code על המנוי שלך — בלי מסך מרוחק, בלי טרמינל ובלי פקודות. הכניסה עצמה נעשית בדף של claude.ai, אצל Anthropic.</p>
        <button class="btn" id="go">חבר את חשבון Claude</button>
        <p class="muted center" style="margin:10px 0 0">כ-20 שניות · אישור אחד ב-claude.ai · הדבקה אחת כאן</p>
      </div>
      <div class="card">
        <div class="row"><span>מה זה</span><b>Claude Code הרשמי של Anthropic</b></div>
        <div class="row"><span>ההבדל מ«קלוד דסקטופ»</span><b>בלי מסך — עובד מתוכנה, עם קבלות</b></div>
        <div class="row"><span>מי משתמש בחשבון</span><b>רק בעל החשבון</b></div>
      </div>`;
    $("#go").onclick = connect;
  },
  preparing() {
    main.innerHTML = `<div class="card"><div class="wait"><div class="spin"></div><b>מכין את הכניסה…</b></div><p class="muted" style="margin:8px 0 0">Claude Code פותח כניסה מאובטחת אצל Anthropic.</p></div>`;
  },
  step(opts = {}) {
    const p = state.pending;
    main.innerHTML = `
      ${opts.bad ? `<div class="banner bad"><b>✕</b><div><b>הקוד לא התקבל.</b> ${esc(opts.bad)}</div></div>` : ""}
      <div class="card">
        <h2>שני צעדים קטנים</h2>
        <div class="steps">
          <div class="step" id="s1"><div class="num">1</div><div style="flex:1">
            <b>אשר ב-claude.ai</b><div class="muted">אם אתה כבר מחובר שם — לחיצה אחת על Authorize, והדף יציג קוד.</div>
            <a class="btn small" id="open" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer" style="margin-top:8px">פתח את claude.ai ↗</a></div></div>
          <div class="step"><div class="num">2</div><div style="flex:1">
            <b>הדבק כאן את הקוד שמופיע שם</b>
            <div class="paste"><input id="code" placeholder="הקוד שמופיע שם" autocomplete="off" autocapitalize="off" spellcheck="false"><button class="btn small ghost" id="paste">הדבק</button></div>
            <div class="muted" id="left" style="margin-top:6px"></div></div></div>
        </div>
        <button class="btn" id="connect" style="margin-top:14px" disabled>התחבר</button>
      </div>
      <div class="foot"><span class="muted">הקוד עובר ישר ל-Claude Code שרץ בלשכה. הלשכה לא רואה את הסיסמה שלך ולא שומרת את הקוד.</span><button class="link" id="cancel">ביטול</button></div>`;
    const ends = Date.now() + (p.expires_in || 300) * 1000;
    const tick = () => {
      const s = Math.max(0, Math.round((ends - Date.now()) / 1000));
      const e = $("#left"); if (e) e.textContent = `הכניסה מחכה לקוד עוד ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
      if (s <= 0) { clearInterval(timer); api("api/connect/cancel", {}).finally(() => { state.pending = null; render("closed"); }); }
    };
    tick(); timer = setInterval(tick, 1000);
    $("#open").onclick = () => $("#s1").classList.add("done");
    const code = $("#code"), go = $("#connect");
    code.oninput = () => { go.disabled = !code.value.trim(); };
    code.onkeydown = (e) => { if (e.key === "Enter" && code.value.trim()) submit(code.value); };
    $("#paste").onclick = async () => {
      try { code.value = (await navigator.clipboard.readText()).trim(); } catch { code.focus(); code.placeholder = "לחיצה ארוכה כאן ← הדבק"; }
      go.disabled = !code.value.trim();
    };
    go.onclick = () => submit(code.value);
    $("#cancel").onclick = async () => { await api("api/connect/cancel", {}).catch(() => {}); state.pending = null; render("closed"); };
  },
  connecting() {
    main.innerHTML = `<div class="card"><div class="wait"><div class="spin"></div><b>מתחבר לחשבון…</b></div><p class="muted" style="margin:8px 0 0">Claude Code מחליף את הקוד בחיבור ושומר אותו אצלו, בלשכה.</p></div>`;
  },
  connected(opts = {}) {
    const l = state.login, n = state.turns || {};
    const plan = l.plan ? (PLAN[String(l.plan).toLowerCase()] || l.plan) : "";
    const banners = [];
    if (opts.fresh) banners.push(`<div class="banner info"><b>✓</b><div><b>מחובר.</b> עכשיו אפשר לבחור ב«קלוד קוד» כספק בעזריה.</div></div>`);
    if (l.expires_at && Date.parse(l.expires_at) - Date.now() < 7 * 86400000) {
      banners.push(`<div class="banner warn"><b>ⓘ</b><div><b>החיבור נגמר ${daysLeft(l.expires_at)} (${day(l.expires_at)}).</b> חידוש לוקח כ-20 שניות, אותם שני צעדים. <button class="btn small" id="renew" style="margin-top:8px">חדש עכשיו</button></div></div>`);
    }
    const five = state.limits && state.limits.five_hour;
    if (five && five.status === "rejected" && five.resets_at) {
      banners.push(`<div class="banner warn"><b>⏸</b><div><b>הגעת למגבלת 5 השעות של המנוי.</b> הסשנים נעצרו במקום וימשיכו לבד ב-${clock(five.resets_at)}. לא עוברים לחשבון אחר בלי שתבקש.</div></div>`);
    }
    main.innerHTML = `${banners.join("")}
      <div class="card">
        <span class="chip ok"><span class="dot"></span>מחובר</span>
        <h2 style="margin-top:10px">עזריה יכול לעבוד דרך Claude Code</h2>
        ${l.email ? `<div class="row"><span>החשבון</span><b dir="ltr">${esc(l.email)}</b></div>` : ""}
        <div class="row"><span>המנוי</span><b>${plan ? `Claude ${esc(plan)}` : "המנוי שלך"}</b></div>
        ${l.expires_at ? `<div class="row"><span>החיבור בתוקף עד</span><b>${day(l.expires_at)} · תזכורת שבוע לפני</b></div>` : ""}
        <div class="row"><span>גרסת Claude Code</span><b dir="ltr">${esc(state.version || "—")}</b></div>
        <div class="row"><span>תורות שרצים עכשיו</span><b>${n.running || 0} מתוך ${state.max_turns || "∞"} · התורות שלך לא מחכים</b></div>
        ${five && five.utilization != null ? `<div class="row"><span>מגבלת 5 שעות (מהתשובה האחרונה)</span><b>${Math.round(five.utilization * 100)}%${five.resets_at ? ` · מתאפס ${clock(five.resets_at)}` : ""}</b></div>` : ""}
      </div>
      <div class="card">
        <b>בחירה בעזריה</b>
        <p class="muted" style="margin:6px 0 0">בעזריה, בבורר הספקים, מופיע עכשיו «קלוד קוד» לצד «קלוד דסקטופ». שני הספקים נשארים; כל שיחה רצה בספק שנבחר לה.</p>
      </div>
      <div class="card">
        <div class="foot"><b>נסה עכשיו</b><span class="rcpt">נספר במנוי</span></div>
        <div class="tryrow"><input id="tryText" value="שלום" maxlength="400"><button class="btn small" id="try">שלח</button></div>
        <div class="chat" id="chat"></div>
      </div>
      <div class="foot"><span class="muted">רק בעל החשבון מחבר אותו. החיבור נשמר אצל Claude Code, לא בלשכה.</span><button class="link" id="out">נתק</button></div>`;
    const renew = $("#renew"); if (renew) renew.onclick = connect;
    $("#try").onclick = () => tryIt($("#tryText").value);
    $("#tryText").onkeydown = (e) => { if (e.key === "Enter") tryIt($("#tryText").value); };
    $("#out").onclick = disconnect;
  },
};

async function connect() {
  busy = true; render("preparing");
  try { const r = await api("api/connect", {}); state.pending = r.pending; busy = false; render("step"); }
  catch (e) { busy = false; state.pending = null; render("closed"); main.insertAdjacentHTML("afterbegin", `<div class="banner bad"><b>✕</b><div><b>הכניסה לא נפתחה.</b> ${esc(e.message)}</div></div>`); }
}

async function submit(code) {
  const c = String(code || "").trim();
  if (!c) return;
  busy = true; render("connecting");
  try {
    const r = await api("api/connect/code", { code: c });
    busy = false;
    if (r.ok) { state.login = r.login; state.pending = null; await load(true); return render("connected", { fresh: true }); }
    // the CLI's own words, once more: a refused code ends that sign-in, so a new one is opened at once
    const said = (r.said || "").split(" | ").filter((x) => /couldn|error|invalid|expired|wasn't|denied/i.test(x)).pop() || "";
    state.pending = null;
    await connect();
    if (view === "step") render("step", { bad: `${said ? `Claude Code ענה: «${said}». ` : ""}פתחתי כניסה חדשה: אשר שוב ב-claude.ai והדבק את הקוד החדש.` });
  } catch (e) {
    busy = false;
    if (e.code === "bad-code") { render("step", { bad: "זה לא נראה כמו הקוד של claude.ai — העתק את כולו, בלי רווחים." }); return; }
    if (e.code === "no-login") { state.pending = null; await connect(); if (view === "step") render("step", { bad: "הכניסה הקודמת נסגרה. פתחתי חדשה." }); return; }
    render("closed"); main.insertAdjacentHTML("afterbegin", `<div class="banner bad"><b>✕</b><div>${esc(e.message)}</div></div>`);
  }
}

// asked in the page, with what it means, never the browser's own dialog (G77)
function disconnect() {
  const foot = $("#out").parentElement;
  foot.outerHTML = `<div class="banner warn" id="ask"><b>?</b><div><b>לנתק את Claude Code מחשבון Claude?</b> עזריה לא ישלח לכאן עד שיתחברו מחדש, באותם שני צעדים.
    <div class="foot" style="margin-top:8px;justify-content:flex-start"><button class="btn small" id="yes">כן, נתק</button><button class="btn small ghost" id="no">ביטול</button></div></div></div>`;
  $("#no").onclick = () => render("connected");
  $("#yes").onclick = reallyDisconnect;
}
async function reallyDisconnect() {
  busy = true;
  try { await api("api/disconnect", {}); } catch { /* the state below says */ }
  busy = false;
  load(true);
}

// one message, with its receipts: taken by Claude Code, the first words, the end — each measured here
async function tryIt(text) {
  const t = String(text || "").trim();
  if (!t || tryLive) return;
  const chat = $("#chat"), btn = $("#try");
  btn.disabled = true;
  chat.innerHTML = `<div class="msg me">${esc(t)}<div class="rcpt" id="r1">שולח…</div></div><div class="msg ai" id="ai"></div><div class="rcpt" id="r2"></div>`;
  const t0 = performance.now();
  let id;
  try { id = (await api("api/try", { text: t })).id; }
  catch (e) { $("#r1").textContent = `✕ ${e.message}`; btn.disabled = false; return; }
  $("#r1").textContent = `✓ התקבל ב-Claude Code · ${secs(performance.now() - t0)}`;
  const es = new EventSource(`api/try/${id}/events`);
  tryLive = es;
  let first = 0, said = "";
  const ai = $("#ai"), r2 = $("#r2");
  const done = (line) => { r2.textContent = (first ? `מילים ראשונות אחרי ${secs(first)} · ` : "") + line; es.close(); tryLive = null; btn.disabled = false; };
  es.addEventListener("delta", (m) => {
    const e = JSON.parse(m.data);
    if (e.kind !== "text") return;
    if (!first) first = performance.now() - t0;
    said += e.text; ai.textContent = said;
  });
  es.addEventListener("assistant", (m) => { const e = JSON.parse(m.data); if (!said) { said = e.text; ai.textContent = said; if (!first) first = performance.now() - t0; } });
  es.addEventListener("error", (m) => { if (!m.data) return; const e = JSON.parse(m.data); ai.textContent = e.message || e.code; });
  es.addEventListener("turn.end", (m) => {
    const e = JSON.parse(m.data);
    done(e.ok ? `✓ הסתיים · ${secs(performance.now() - t0)}` : `✕ ${e.error || e.reason}`);
    if (e.reason === "signed-out") load(true);
  });
  es.onerror = () => { if (es.readyState === EventSource.CLOSED && tryLive) done("✕ החיבור לזרם נקטע"); };
}

load(false);
// while nobody is in the middle of something, the state is read again (a sign-in from another device, an expiry)
poll = setInterval(() => { if (!busy && view !== "step" && view !== "connecting" && !tryLive && !document.hidden) load(false, true); }, 30000);
