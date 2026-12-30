/* «עדכונים» (DGO-3844 step 3b, DGO-4559): what runs here, what the public repository offers and what it changes, the ONE
   choice about the newest release, what was installed, and the settings — the door's own answer (GET ./api/updates),
   the choice and the settings written through it (POST ./api/updates/choice, ./api/updates/settings). Every word in the
   DGO's language (bina-lang.js `L`). Relative URLs only, resolved against the document's base like ./app.js: under the
   console this page lives at /a/<alias>/ (at any depth the console frames it), on the door's own address at /. */
"use strict";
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
(function () {
  const API = "api/updates";
  const STALE_S = 3 * 3600, AHEAD_S = 300;            // the door's own rule (updates.py STALE_S / AHEAD_S)
  const L = window.L || ((he) => he);
  const en = () => L("he", "en") === "en";
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const tok = (s) => `<span class="mono">${esc(s)}</span>`;            // an identifier (a branch's name)
  const ver = (s) => `<span class="num">${esc(s)}</span>`;             // a version: a number, tabular, left to right
  const TABS = ["status", "changes", "history", "settings"];
  const S = { doc: null, facts: null, choice: null, error: null, busy: "", picked: new Set(), of: null, tab: "status" };
  // what a request that failed is called (binaSaid): the door's own sentence never reaches this one
  const failed = (e) => e instanceof SyntaxError ? binaSaid(200) : binaSaid(e && e.status);

  /* ---- words: every engine sentence the door can answer goes through here; the original sits in the title ---- */
  const choiceName = (c) => ({ all: L("הכול", "Everything"), chosen: L("יישומים נבחרים", "Chosen apps"), later: L("אחר כך", "Later") }[c] || c);
  const channelName = (c) => ({ stable: L("יציב", "Stable"), preview: L("תצוגה מקדימה", "Preview") }[c] || c);
  const REFUSED = [
    [/has not read the public repository yet/, "המאגר הציבורי עוד לא נקרא, ולכן הבחירה לא נרשמה", "The public repository was not read yet, so the choice was not recorded"],
    [/over \d+ hours ago/, "הבדיקה האחרונה ישנה מדי, ולכן הבחירה לא נרשמה", "The last check is too old, so the choice was not recorded"],
    [/ahead of this clock/, "הבדיקה האחרונה מתוארכת קדימה משעון הלשכה, ולכן הבחירה לא נרשמה", "The last check is dated ahead of this DGO's clock, so the choice was not recorded"],
    [/was not read at the last check/, "המאגר הציבורי לא נקרא בבדיקה האחרונה, ולכן הבחירה לא נרשמה", "The public repository was not read at the last check, so the choice was not recorded"],
    [/lists no release yet/, "המאגר הציבורי עוד לא מפרסם גרסה", "The public repository has no version yet"],
    [/^the newest release is/, "יש גרסה חדשה יותר. רעננו ובחרו שוב", "There is a newer version. Refresh and choose again"],
    [/what runs here was not read/, "לא נקרא מה רץ כאן, ולכן הבחירה לא נרשמה", "What runs here was not read, so the choice was not recorded"],
    [/is not newer than/, "הגרסה הזאת לא חדשה ממה שרץ כאן", "This version is not newer than what runs here"],
    [/is a patch of .*«later» is never read/, "זה תיקון: הוא מותקן לבד, ו«אחר כך» לא חל עליו", "This is a fix: it installs by itself, and «Later» does not apply to it"],
    [/is a patch of .*runs here whole/, "זה תיקון: הוא מותקן כולו, לא ביישומים נבחרים", "This is a fix: it installs whole, not app by app"],
    [/names its apps/, "בחרו לפחות יישום אחד", "Choose at least one app"],
    [/only «all» can be chosen/, "לגרסה הזאת אפשר לבחור רק «הכול»: לא נקרא מה היא משנה ביישומים", "Only «Everything» can be chosen for this version: what it changes in the apps was not read"],
    [/does not change/, "אחד היישומים שנבחרו לא משתנה בגרסה הזאת", "One of the chosen apps does not change in this version"],
    [/follows .* \(DGO_FOLLOW\)/, "הלשכה הזאת לא מתעדכנת מהגרסאות הציבוריות, ולכן אין כאן בחירה", "This DGO does not update from the public versions, so there is no choice here"],
    [/could not be written/, "השמירה לא הצליחה בדיסק של «עדכונים»", "It could not be saved on the Updates disk"],
    [/could not be decided here/, "לא הצלחנו להחליט, והבחירה לא נרשמה", "It could not be decided, and the choice was not recorded"],
    [/public repository did not answer/, "המאגר הציבורי לא ענה", "The public repository did not answer"],
    [/is offered, and fetching it failed/, "יש גרסה חדשה, וההורדה שלה מהמאגר נכשלה", "There is a new version, and downloading it failed"],
    [/^git( [a-z-]+)? (did not answer|failed)/, "לא התקבלה תשובה בזמן, ולכן לא נקרא מה רץ כאן", "No answer came in time, so what runs here was not read"],
    [/did not answer whether/, "לא התקבלה תשובה בזמן, ולכן לא נקרא מה הגרסה משנה", "No answer came in time, so what the version changes was not read"],
    [/is not known here/, "הגרסה עוד לא ירדה ללשכה. הבדיקה הבאה תוריד אותה", "The version was not downloaded yet. The next check downloads it"],
    [/is not a known release/, "מה שרץ כאן אינו גרסה ציבורית מוכרת, ולכן אין ממה להשוות", "What runs here is not a known public version, so there is nothing to compare from"],
    [/could not compare/, "ההשוואה בין הגרסאות לא הצליחה", "Comparing the versions failed"],
  ];
  const words = (raw) => { for (const [re, he, e] of REFUSED) if (re.test(raw || "")) return L(he, e); return ""; };
  const said = (raw) => { const t = words(raw); return t ? `<span title="${esc(raw)}">${esc(t)}</span>` : `<span class="raw mono">${esc(raw)}</span>`; };

  /* ---- versions, as follow and the engine order them (vX.Y.Z; an rc before its release) ---- */
  const parts = (v) => { const m = /^v?(\d+)\.(\d+)\.(\d+)/.exec(v || ""); return m ? m.slice(1, 4).map(Number) : null; };
  const newer = (a, b) => { const x = parts(a), y = parts(b); if (!x || !y) return false; for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] > y[i]; return false; };
  const patchOf = (a, b) => { const x = parts(a), y = parts(b); return !!x && !!y && x[0] === y[0] && x[1] === y[1]; };
  const bare = (v) => String(v || "").replace(/^v/, "");

  /* ---- time ---- */
  /* Hebrew counts its own one and two («שעה», «שעתיים»): ICU's Hebrew writes «לפני שעתיים (2)» (measured on Chromium),
     so the words are ours. The unit is chosen AFTER rounding: 59.6 minutes is «לפני שעה», never «לפני 60 דקות» */
  // @i18n-ok: each row carries its English unit too
  const UNITS = [[60, 60, "דקה", "שתי דקות", "דקות", "minute"], [3600, 24, "שעה", "שעתיים", "שעות", "hour"], [86400, Infinity, "יום", "יומיים", "ימים", "day"]];
  const ago = (iso) => {
    const t = Date.parse(iso || ""); if (!t) return "";
    const s = (Date.now() - t) / 1000, a = Math.abs(s), past = s >= 0;
    if (Math.round(a / 60) < 1) return past ? L("לפני רגע", "just now") : L("בעוד רגע", "in a moment");
    for (const [n, upto, one, two, many, e] of UNITS) {
      const k = Math.round(a / n);
      if (k < upto) {
        const w = `${k} ${e}${k === 1 ? "" : "s"}`;
        return L(`${past ? "לפני" : "בעוד"} ${k === 1 ? one : k === 2 ? two : `${k} ${many}`}`, past ? `${w} ago` : `in ${w}`);
      }
    }
    return "";
  };
  const day = (iso) => { const t = Date.parse(iso || ""); return t ? new Date(t).toLocaleString(en() ? "en-GB" : "he-IL", { dateStyle: "medium", timeStyle: "short" }) : ""; };
  const age = (f) => { const t = Date.parse((f && f.checked_at) || ""); return t ? (Date.now() - t) / 1000 : null; };
  const nfiles = (n) => L(+n === 1 ? "קובץ אחד" : `${n} קבצים`, +n === 1 ? "1 file" : `${n} files`);

  /* ---- the door ---- */
  async function load(quiet) {
    try {
      const r = await fetch(API, { headers: { Accept: "application/json" }, cache: "no-store" });
      if (!r.ok) throw Object.assign(new Error(binaSaid(r.status)), { status: r.status });
      const doc = await r.json();
      S.doc = doc; S.facts = doc.facts || {}; S.choice = doc.choice || {}; S.error = null;
      // the marks begin as the choice recorded for this version has them; from then on they are the person's
      if (S.facts.release && S.of !== S.facts.release) {
        const c = S.choice, mine = c.choice === "chosen" && `v${bare(c.version)}` === S.facts.release;
        S.of = S.facts.release; S.picked = new Set(mine ? c.apps || [] : []);
      }
      // a pick the newest version no longer changes (a new release came while the page was open) is dropped
      const m = S.facts.manifest, live = new Set(m ? m.apps.filter((a) => !a.removed).map((a) => a.id) : []);
      for (const id of [...S.picked]) if (!live.has(id)) S.picked.delete(id);
    } catch (e) {
      S.error = { text: failed(e), raw: String((e && e.message) || e) };
      if (S.facts && !quiet) toast(L(`הרענון לא הצליח: ${S.error.text}`, `The refresh failed: ${S.error.text}`), S.error.raw, true);
    }
    render();
  }
  async function post(what, body) {
    const r = await fetch(`${API}/${what}`, {
      method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(body),
    });
    return [r, await r.json().catch(() => ({}))];
  }

  async function choose(kind, apps, tag) {
    S.busy = kind; render();
    try {
      const [r, doc] = await post("choice", { version: tag, choice: kind, apps: apps || [] });
      if (!r.ok || !doc.choice) toast(words(doc.error) || L("הבחירה לא נרשמה", "The choice was not recorded"), doc.error || binaSaid(r.status), true);
      else {
        S.choice = doc.choice;
        toast(kind === "later" ? L(`נרשם: ${bare(tag)} תחכה`, `Recorded: ${bare(tag)} waits`)
          : L(`נרשם. ${bare(tag)} תותקן בעדכון הבא של הלשכה`, `Recorded. ${bare(tag)} installs at this DGO's next update`));
      }
    } catch (e) {
      toast(L("«עדכונים» לא ענה, וייתכן שהבחירה לא נרשמה. המסך יראה מה נרשם", "Updates did not answer, and the choice may not be recorded. The screen will show what is"), String(e), true);
    }
    S.busy = ""; await load(true);
  }

  async function setting(key, value) {
    S.busy = "set:" + key; render();
    try {
      const [r, doc] = await post("settings", { [key]: value });
      if (!r.ok || !doc.settings) toast(words(doc.error) || L("ההגדרה לא נשמרה", "The setting was not saved"), doc.error || binaSaid(r.status), true);
      else { S.doc.settings = doc.settings; toast(L("נשמר", "Saved")); }
    } catch (e) { toast(L("«עדכונים» לא ענה, וההגדרה לא נשמרה", "Updates did not answer, and the setting was not saved"), String(e), true); }
    S.busy = ""; await load(true);
  }

  // every choice is confirmed, «אחר כך» too: the version recorded is the one this dialog showed, never a later load's
  function ask(kind) {
    const f = S.facts, m = f.manifest, tag = f.release, apps = kind === "chosen" ? [...S.picked] : [], v = bare(tag);
    const listed = m ? m.apps.filter((a) => !a.removed) : [];
    const unread = L("לא נקרא", "Not read");
    const cells = [
      [L("גרסה", "Version"), ver(v)], [L("רצה כאן", "Runs here"), f.running ? ver(bare(f.running)) : L("לא ידוע", "Not known")],
      [L("קבצים", "Files"), m ? ver(m.files) : unread],
      [L("יישומים", "Apps"), kind === "chosen" ? L(`${ver(apps.length)} מתוך ${ver(listed.length)}`, `${ver(apps.length)} of ${ver(listed.length)}`) : m ? ver(listed.length) : unread],
    ];
    $("#ask-title").textContent = kind === "chosen" ? L(`לעדכן יישומים נבחרים ל־${v}?`, `Update the chosen apps to ${v}?`)
      : kind === "later" ? L(`להישאר בינתיים בלי ${v}?`, `Stay without ${v} for now?`) : L(`לעדכן את הלשכה כולה ל־${v}?`, `Update the whole DGO to ${v}?`);
    $("#ask-facts").innerHTML = cells.map(([k, x]) => `<div><span class="k">${k}</span><span class="v">${x}</span></div>`).join("");
    const safe = L("ההתקנה מתחילה תוך חצי שעה, עם גיבוי. אם משהו לא עולה תקין, הלשכה חוזרת לבד לגרסה הקודמת.",
      "It starts within half an hour, with a backup. If something does not come up well, this DGO goes back to its version by itself.");
    $("#ask-note").textContent = kind === "chosen"
      ? L(`יעודכנו: ${apps.map(title).join(", ")}. השאר נשארים כמו שהם. `, `These update: ${apps.map(title).join(", ")}. The others stay as they are. `) + safe
      : kind === "later" ? L("שום דבר לא מותקן. אפשר לבחור אחרת בכל רגע, ותיקונים ממשיכים להיות מותקנים לבד.", "Nothing is installed. You can choose otherwise at any time, and fixes keep installing by themselves.")
      : safe;
    $("#ask-yes").textContent = kind === "later" ? L("להישאר", "Stay") : L("עדכן", "Update");
    const d = $("#ask");
    d.onclose = () => { if (d.returnValue === "yes") choose(kind, apps, tag); };
    d.returnValue = ""; d.showModal(); $("#ask-yes").focus();
  }

  // an app's title as its app.json writes it: {"he", "en"} (or a plain string in an older manifest) — its id otherwise
  const named = (a) => { const t = a && a.title; return (t && typeof t === "object" ? L(t.he || t.en, t.en || t.he) : t) || (a && a.id) || ""; };
  const title = (id) => { const m = S.facts && S.facts.manifest; return named(m && [...m.apps, ...m.base].find((x) => x.id === id)) || id; };

  /* the release-request page is a sibling app of THIS DGO (bs-group): this frame's own tile says how the console names
     this DGO's apps — /a/updates/ here, /a/updates.<office>/ from another DGO's console. Not framed: no link */
  function sibling(page) {
    const m = /^\/a\/updates((?:\.[^/]+)?)\//.exec(location.pathname);
    return page && m && window.top !== window ? page.replace(/^(\/#\/m\/[^/?]+)/, (x) => x + m[1]) : "";
  }

  /* ---- the screen ---- */
  const strip = (cells) => `<div class="facts">${cells.map(([k, v]) => `<div><span class="k">${k}</span><span class="v">${v}</span></div>`).join("")}</div>`;
  function facts4(f) {
    const run = f.running ? ver(bare(f.running)) + (f.in_part ? ` <span class="pill warn" title="${L("חלק מהיישומים על גרסה אחרת", "Some apps are on another version")}">${L("בחלקה", "In part")}</span>` : "") : L("לא נקרא", "Not read");
    const rel = f.release ? ver(bare(f.release)) + (f.published_at ? `<span class="meta">${esc(day(f.published_at))}</span>` : "") : L("אין עדיין", "None yet");
    const chk = f.checked_at ? `<span title="${esc(day(f.checked_at))}">${esc(ago(f.checked_at))}</span>` : L("עוד לא", "Not yet");
    return strip([[L("רצה כאן", "Runs here"), run], [L("הגרסה האחרונה", "The latest version"), rel], [L("נבדק", "Checked"), chk], [L("ערוץ", "Channel"), esc(channelName(f.channel || "stable"))]]);
  }
  const card = (cls, k, h, body) => `<section class="card upd ${cls}"><div class="k">${k}</div><h2>${h}</h2>${body}</section>`;

  function hero(f) {
    // the door refuses every choice while the last check did not reach the public repository: the buttons say so
    const shut = f.error ? L("אפשר לבחור כשהבדיקה תגיע שוב למאגר הציבורי", "You can choose once the check reaches the public repository again") : "";
    const btn = (kind, label, cls) => `<button class="btn sm ${cls}" type="button" data-choose="${kind}"${shut ? ` title="${esc(shut)}"` : ""}${S.busy || shut ? " disabled" : ""}>${S.busy === kind ? '<span class="spin" aria-hidden="true"></span>' : ""}${label}</button>`;
    if (!f.schema) return card("wait", L("עוד לא נבדק", "Not checked yet"), L("המאגר הציבורי עוד לא נקרא", "The public repository was not read yet"),
      `<p>${L("הבדיקה רצה לבד כל חצי שעה, והתשובה תופיע כאן.", "The check runs by itself every half hour, and its answer appears here.")}</p>`);
    const a = age(f);
    if (a != null && a < -AHEAD_S) return card("wait", L("השעון לא מתאים", "The clock does not match"), L("הבדיקה האחרונה מתוארכת קדימה משעון הלשכה", "The last check is dated ahead of this DGO's clock"),
      `<p>${L("עד שהשעון יתוקן לא נרשמת כאן בחירה.", "Until the clock is right, no choice is recorded here.")}</p>${facts4(f)}`);
    if (a != null && a > STALE_S) return card("wait", L("הנתונים ישנים", "The answer is old"), L(`הבדיקה האחרונה הייתה ${esc(ago(f.checked_at))}`, `The last check was ${esc(ago(f.checked_at))}`),
      `<p>${L("העדכון של הלשכה לא רץ מאז. עד שיחזור לא נרשמת כאן בחירה.", "This DGO's update has not run since. Until it does, no choice is recorded here.")}</p>${facts4(f)}`);
    if (f.unread) return card("bad", L("לא נקרא", "Not read"), L("לא נקרא מה רץ כאן", "What runs here was not read"), `<p>${said(f.unread)}</p>${facts4(f)}`);
    if (f.error && !f.release) return card("bad", L("המאגר לא ענה", "No answer"), L("המאגר הציבורי לא נקרא", "The public repository was not read"), `<p>${said(f.error)}</p>${facts4(f)}`);
    const out = f.error ? `<p class="callout warn" title="${esc(f.error)}">${L(`הבדיקה האחרונה לא הגיעה למאגר הציבורי. מוצג מה שנקרא ${esc(ago(f.ok_at))}.`, `The last check did not reach the public repository. This is what was read ${esc(ago(f.ok_at))}.`)}</p>` : "";
    const rc = f.channel === "preview" && f.newest && f.newest !== f.release ? `<p class="meta">${L(`בתצוגה המקדימה: ${ver(bare(f.newest))}. היא מוצגת בלבד, ומותקנת רק גרסה רשמית.`, `In the preview: ${ver(bare(f.newest))}. It is only shown; an official version is what installs.`)}</p>` : "";
    const hold = f.hold ? `<p class="callout warn">${L(`העדכונים של הלשכה מושהים, ושום דבר לא מותקן עד שההשהיה תוסר: <bdi>${esc(f.hold)}</bdi>`, `This DGO's updates are on hold, and nothing installs until the hold ends: <bdi>${esc(f.hold)}</bdi>`)}</p>` : "";
    const fell = f.failed && f.failed.version === f.release && f.release !== f.running ? `<p class="callout bad">${L(`ההתקנה של ${ver(bare(f.failed.version))} נכשלה${f.failed.at ? " " + esc(ago(f.failed.at)) : ""}, והלשכה חזרה לגרסה הקודמת. היא תנוסה שוב פעם אחת, ואחר כך תחכה לגרסה חדשה יותר או לבחירה.`,
      `Installing ${ver(bare(f.failed.version))} failed${f.failed.at ? " " + esc(ago(f.failed.at)) : ""}, and this DGO went back to its version. It is tried once more, then it waits for a newer version or a choice.`)}</p>` : "";
    const notes = hold + fell + out + rc;
    if (f.follow !== "main") {
      const href = sibling(S.doc && S.doc.page);
      return card("line", L("קו הפיתוח", "The development line"), f.running ? L(`הלשכה על ${ver(bare(f.running))} ומה שאחריה`, `This DGO is on ${ver(bare(f.running))} and what came after it`) : L("הלשכה על קו הפיתוח", "This DGO is on the development line"),
        `<p>${L("היא לוקחת כל שינוי שהוכח אצלנו, בלי לחכות לגרסה ציבורית, ולכן אין כאן מה לבחור. מכאן הגרסאות יוצאות ללשכות של הלקוחות.", "It takes every change we proved, without waiting for a public version, so there is nothing to choose here. From here the versions go out to the clients' DGOs.")}</p>${notes}
        ${href ? `<div class="acts"><a class="btn sm" href="${esc(href)}" target="_top">${L("בקשת הפרסום של הגרסה הבאה", "The next version's release request")}</a></div>` : ""}${facts4(f)}`);
    }
    if (!f.release) return card("", L("אין גרסה", "No version"), L("המאגר הציבורי עוד לא מפרסם גרסה", "The public repository has no version yet"), notes + facts4(f));
    const v = ver(bare(f.release));
    // HEAD holds no public release (a DGO with its own line under it): nothing to compare, the whole version or later
    if (!f.running) return card("avail", L("לא ידוע מה רץ כאן", "What runs here is not known"), L(`גרסה ${v} זמינה`, `Version ${v} is available`),
      `<p>${L("מה שרץ כאן אינו גרסה ציבורית מוכרת. אפשר להעביר את הלשכה כולה לגרסה, או להשאיר כמו שהיא.", "What runs here is not a known public version. You can move the whole DGO to the version, or leave it as it is.")}</p>${notes}
      <div class="acts">${btn("all", L("עדכן הכול", "Update all"), "")}${btn("later", L("אחר כך", "Later"), "ghost")}</div>${facts4(f)}`);
    if (!newer(f.release, f.running)) return card("ok", L("מעודכנת", "Up to date"), L(`הלשכה על הגרסה האחרונה, ${ver(bare(f.running))}`, `This DGO is on the latest version, ${ver(bare(f.running))}`), notes + facts4(f));
    const see = `<a class="btn sm ghost" href="#changes">${L("מה משתנה", "What changes")}</a>`;
    if (patchOf(f.release, f.running)) return card("move", L("תיקון", "A fix"), f.hold ? L(`התיקון ${v} מחכה לסוף ההשהיה`, `The fix ${v} waits for the hold to end`) : L(`התיקון ${v} יותקן לבד`, `The fix ${v} installs by itself`),
      `<p>${L("תיקון לא מחכה לבחירה. הוא מותקן בעדכון הבא של הלשכה, עם גיבוי, ואם משהו לא עולה תקין היא חוזרת לבד.", "A fix does not wait for a choice. It installs at this DGO's next update, with a backup, and if something does not come up well it goes back by itself.")}</p>${notes}<div class="acts">${see}</div>${facts4(f)}`);
    const c = S.choice && bare(S.choice.version) === bare(f.release) ? S.choice : null;
    const m = f.manifest, can = !!m && m.apps.some((x) => !x.removed), auto = !!(S.doc && S.doc.settings && S.doc.settings.auto);
    const chosen = c ? `<p class="choice"><span class="pill ${c.choice === "later" ? "muted" : "ok"}">${esc(choiceName(c.choice))}</span>
      <span>${L("נבחר", "Chosen")}${Number.isFinite(+c.at) && +c.at > 0 ? ` ${esc(ago(new Date(c.at * 1000).toISOString()))}` : ""}${c.by ? ` · <bdi>${esc(c.by)}</bdi>` : ""}${c.apps && c.apps.length ? ` · ${esc(c.apps.map(title).join(", "))}` : ""}${c.choice === "later" ? "" : L(" · יותקן בעדכון הבא", " · installs at the next update")}</span></p>`
      : `<p>${auto ? L("היא תותקן לבד בעדכון הבא: «לעדכן בלי לשאול» פועל.", "It installs by itself at the next update: «Update without asking» is on.") : L("היא מחכה לבחירה שלך. תיקונים מותקנים לבד.", "It waits for your choice. Fixes install by themselves.")}</p>`;
    const why = m ? "" : `<p class="meta" title="${esc(f.manifest_error || "")}">${L("לא נקרא מה הגרסה משנה ביישומים, ולכן אפשר לבחור רק «הכול».", "What the version changes in the apps was not read, so only «Everything» can be chosen.")}</p>`;
    return card("avail", L("יש גרסה חדשה", "A new version"), L(`גרסה ${v} זמינה`, `Version ${v} is available`),
      `${chosen}${why}${notes}<div class="acts">${btn("all", L("עדכן הכול", "Update all"), "")}${can ? btn("chosen", L("בחר יישומים", "Choose apps"), "ghost") : ""}${btn("later", L("אחר כך", "Later"), "ghost")}</div>${facts4(f)}`);
  }

  function changes(f) {
    const line = f.follow !== "main", m = line ? f.brings : f.manifest;
    const head = `<h2>${L("מה משתנה", "What changes")}</h2>`;
    if (!f.schema) return `<section class="card">${head}<p class="muted">${L("המאגר הציבורי עוד לא נקרא.", "The public repository was not read yet.")}</p></section>`;
    if (!m) return `<section class="card">${head}<p class="muted">${!line && f.release && newer(f.release, f.running) ? L(`לא נקרא מה ${ver(bare(f.release))} משנה`, `What ${ver(bare(f.release))} changes was not read`) : L("אין גרסה חדשה מזו שרצה כאן.", "There is no version newer than the one that runs here.")}</p>${f.manifest_error ? `<p class="meta">${said(f.manifest_error)}</p>` : ""}</section>`;
    const pick = !line && !patchOf(f.release, f.running);
    const row = (a, box) => `<label class="app${a.removed ? " gone" : ""}">${box && !a.removed ? `<input type="checkbox" data-pick="${esc(a.id)}"${S.picked.has(a.id) ? " checked" : ""}>` : ""}
      <span class="t" title="${esc(a.id)}">${esc(named(a))}</span>${a.removed ? `<span class="pill bad">${L("מוסר", "Removed")}</span>` : ""}<span class="n">${esc(nfiles(a.files))}</span></label>`;
    const base = m.base.length ? `<h3>${L("הבסיס של כל לשכה", "The base of every DGO")}</h3><div class="apps">${m.base.map((a) => row(a, false)).join("")}</div>` : "";
    const n = S.picked.size;
    return `<section class="card"><h2>${line ? L(`מה הביאה ${ver(m.version)}, הגרסה הציבורית האחרונה`, `What ${ver(m.version)}, the latest public version, brought`) : L(`מה ${ver(m.version)} משנה מול ${ver(m.from)}`, `What ${ver(m.version)} changes from ${ver(m.from)}`)}</h2>
      ${strip([[L("קבצים", "Files"), ver(m.files)], [L("ליבה", "Core"), ver(m.core.files)], [L("רכיבי בסיס", "Base parts"), ver(m.base.length)], [L("יישומים", "Apps"), ver(m.apps.length)]])}
      ${pick ? `<div class="acts"><button class="btn sm" type="button" data-choose="chosen" title="${esc(f.error ? L("אפשר לבחור כשהבדיקה תגיע שוב למאגר הציבורי", "You can choose once the check reaches the public repository again") : L("הליבה והבסיס מתעדכנים יחד עם היישומים שנבחרו", "The core and the base update with the chosen apps"))}"${n && !S.busy && !f.error ? "" : " disabled"}>${n ? L(n === 1 ? "עדכן יישום נבחר אחד" : `עדכן ${n} יישומים נבחרים`, n === 1 ? "Update 1 chosen app" : `Update ${n} chosen apps`) : L("סמנו יישומים לעדכון", "Mark the apps to update")}</button></div>` : line ? "" : `<p class="meta" style="margin-top:10px">${L("תיקון מותקן כולו, לבד.", "A fix installs whole, by itself.")}</p>`}
      <h3>${L("יישומים", "Apps")}</h3>${m.apps.length ? `<div class="apps">${m.apps.map((a) => row(a, pick)).join("")}</div>` : `<p class="muted">${L("אף יישום לא משתנה.", "No app changes.")}</p>`}${base}</section>`;
  }

  function history(f) {
    const inst = [...(f.installs || [])].reverse(), rel = f.releases || [];
    const rows = (list, fn, none) => (list.length ? `<div class="rows">${list.map(fn).join("")}</div>` : `<p class="muted">${none}</p>`);
    return `<section class="card"><h2>${L("מה הותקן כאן", "What was installed here")}</h2>
      ${rows(inst, (r) => `<div><b>${ver(bare(r.version))}</b>${r.part ? `<span class="pill warn">${L("בחלקה", "In part")}</span>` : ""}<span class="muted">${r.from ? (newer(r.from, r.version) ? L(`חזרה מ־${ver(bare(r.from))}`, `Back from ${ver(bare(r.from))}`) : bare(r.from) === bare(r.version) ? L("שאר היישומים הושלמו", "The other apps came in") : L(`מ־${ver(bare(r.from))}`, `From ${ver(bare(r.from))}`)) : L("הרישום הראשון", "The first record")}</span><span class="n">${esc(day(r.at))}</span></div>`,
        L("הרישום מתחיל בבדיקה הבאה.", "The record starts at the next check."))}</section>
      <section class="card"><h2>${L("הגרסאות הציבוריות", "The public versions")}</h2>
      ${rows(rel, (r) => `<div><b>${ver(bare(r.version))}</b>${f.running && bare(r.version) === bare(f.running) ? `<span class="pill ok">${L("רצה כאן", "Runs here")}</span>` : ""}<span class="n">${esc(day(r.at))}</span></div>`,
        L("עוד לא נקראה גרסה.", "No version was read yet."))}</section>`;
  }

  function settings(f) {
    const s = (S.doc && S.doc.settings) || {}, line = !!f.schema && f.follow !== "main";
    const sw = (key, name, about, off) => `<div class="set"><div><b>${name}</b><span class="muted">${about}</span></div>
      <button class="sw${s[key] ? " on" : ""}" type="button" role="switch" aria-checked="${!!s[key]}" aria-label="${esc(name)}" data-set="${key}"${off || S.busy ? " disabled" : ""}></button></div>`;
    return `<section class="card"><h2>${L("איך הלשכה מתעדכנת", "How this DGO updates")}</h2>
      ${line ? "" : sw("auto", L("לעדכן בלי לשאול", "Update without asking"), L("גרסה חדשה מותקנת לבד, כמו תיקון. כבוי: היא מחכה לבחירה", "A new version installs by itself, as a fix does. Off: it waits for a choice"))}
      ${sw("tell", L("לספר בקבוצה על גרסה חדשה", "Tell the group about a new version"), L("עזריה בקבוצה כותב שיצאה גרסה, מה היא משנה וקישור לכאן, וממשיך כשהיא מותקנת", "Azaria in the group writes that a version is out, what it changes and a link here, and follows up once it is installed"))}
      <div class="set"><div><b>${L("ערוץ", "Channel")}</b><span class="muted">${L("תצוגה מקדימה מראה גם גרסאות לפני פרסום. מותקנת רק גרסה רשמית", "Preview also shows versions before they are published. Only an official version installs")}</span></div>
        <select data-set="channel" aria-label="${L("ערוץ", "Channel")}"${S.busy ? " disabled" : ""}>${["stable", "preview"].map((c) => `<option value="${c}"${s.channel === c ? " selected" : ""}>${esc(channelName(c))}</option>`).join("")}</select></div></section>
      <section class="card"><h2>${L("תמיד כך", "Always so")}</h2><p class="muted">${L("המאגר הציבורי נבדק כל חצי שעה. לפני כל התקנה נעשה גיבוי, ואם משהו לא עולה תקין הלשכה חוזרת לבד לגרסה הקודמת ואומרת זאת בקבוצה.", "The public repository is checked every half hour. A backup is made before every install, and if something does not come up well this DGO goes back to its version by itself and says so in the group.")}</p></section>`;
  }

  function render() {
    document.querySelectorAll("#tabs a").forEach((a) => { a.classList.toggle("on", a.dataset.tab === S.tab); if (a.dataset.tab === S.tab) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    const v = $("#view");
    if (S.error && !S.facts) { v.innerHTML = card("bad", L("אין תשובה", "No answer"), L("«עדכונים» לא ענה", "Updates did not answer"), `<p title="${esc(S.error.raw)}">${esc(S.error.text)}.</p><div class="acts"><button class="btn sm" type="button" id="again">${L("לנסות שוב", "Try again")}</button></div>`); return; }
    if (!S.facts) { v.innerHTML = `<section class="card"><p class="muted">${L("טוען…", "Loading…")}</p></section>`; return; }
    // a refresh that failed keeps what was read, and says so above it
    const late = S.error ? `<p class="callout warn" title="${esc(S.error.raw)}">${L(`הרענון האחרון לא הצליח (${esc(S.error.text)}). מוצג מה שנקרא קודם.`, `The last refresh failed (${esc(S.error.text)}). This is what was read before.`)}</p>` : "";
    v.innerHTML = late + ({ changes, history, settings }[S.tab] || hero)(S.facts);
  }

  let tt = 0;
  function toast(text, raw, bad) {
    const m = $("#msg"); m.textContent = text; m.title = raw || ""; m.className = "msg" + (bad ? " bad" : ""); m.hidden = false;
    clearTimeout(tt); tt = setTimeout(() => { m.hidden = true; }, bad ? 9000 : 5000);
  }

  function route() { const t = (location.hash || "#status").slice(1); S.tab = TABS.includes(t) ? t : "status"; render(); }

  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-choose]");
    if (b && !b.disabled) {
      const kind = b.dataset.choose;
      if (kind === "chosen" && S.tab !== "changes") { location.hash = "#changes"; return; }
      ask(kind);
      return;
    }
    const s = e.target.closest("button[data-set]");
    if (s && !s.disabled) { setting(s.dataset.set, !s.classList.contains("on")); return; }
    if (e.target.closest("#again") || e.target.closest("#reload")) load();
  });
  document.addEventListener("change", (e) => {
    const s = e.target.closest("select[data-set]");
    if (s) { setting(s.dataset.set, s.value); return; }
    const c = e.target.closest("[data-pick]"); if (!c) return;
    if (c.checked) S.picked.add(c.dataset.pick); else S.picked.delete(c.dataset.pick);
    const id = c.dataset.pick;
    render();
    const again = document.querySelector(`[data-pick="${CSS.escape(id)}"]`);      // the keyboard's place stays
    if (again) again.focus({ preventScroll: true });
  });
  window.addEventListener("hashchange", route);
  if (window.BinaLang) window.BinaLang.onChange(render);
  route(); load();
  setInterval(() => { if (!document.hidden && !S.busy && !$("#ask").open) load(true); }, 60000);
})();
