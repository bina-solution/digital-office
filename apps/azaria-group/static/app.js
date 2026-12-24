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
    "shabbat": ["סיכום השבת", "מה קרה, אילו קבצים השתנו, אילו פעולות נעשו וכל התובנות — יוצא עם צאת השבת"],
  };
  const EVERY_SAID = { 1: " · כל יום", 7: " · פעם בשבוע", 14: " · פעם בשבועיים" };
  // the app's root, whatever the console mounts it under (/a/azaria-group/…): the path without a trailing tab
  const parts = location.pathname.replace(/\/+$/, "").split("/");
  if (TABS.includes(parts[parts.length - 1])) parts.pop();
  const ROOT = parts.join("/") + "/";
  let settings = null;
  let lastFeed = [];
  let lastModels = [];               // api/status → models: the names the group's «/» menu routes now (msg 5050)
  let lastReports = null;            // api/status → reports (drawReportsLast)
  let lastUpdates = null;            // api/status → updates (drawUpdates: the next message, the last one, each kind's line)
  let redo = false;                  // «להחליף טוקן» opened the field again over a step that is done
  let setupTimer = 0;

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
  // the stamps are UTC («…Z»): shown in the viewer's own time, in the office's hour form (DGO-3313: a Hebrew
  // office read «05:14 PM» in a browser whose own locale is English — the office's language settles the form)
  const OFFICE_LOCALE = (document.documentElement.getAttribute("lang") || "he").slice(0, 2) === "en" ? "en-US" : "he-IL";
  const hhmm = (iso) => { const d = new Date(iso || ""); return isNaN(d) ? "" : d.toLocaleTimeString(OFFICE_LOCALE, { hour: "2-digit", minute: "2-digit" }); };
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
  // «מי עונה בקבוצה» as a list (msg 5050, 2026-12-15: «בחירה מתוך רשימה ולהופיע מה שמוגדר עכשיו»): the names the
  // relay's own «/» menu routes now (api/status → models), plus the value set now when the relay has not written its
  // list yet, plus «עזריה עצמה» (off). The note above says, in words, which of them answers now.
  function drawModelChoices(az) {
    const sel = $("#model-in");
    const cur = az.model || "";
    const name = (v) => v === "off" ? "עזריה עצמה, על מודל ברירת המחדל שלה" : "/" + v;
    const rows = lastModels.map((m) => ({ v: m.v, label: name(m.v) + (m.d ? " — " + m.d : "") }));
    if (!rows.some((r) => r.v === "off")) rows.push({ v: "off", label: "עזריה עצמה, על מודל ברירת המחדל שלה" });
    if (cur && !rows.some((r) => r.v === cur)) rows.unshift({ v: cur, label: name(cur) + " (מוגדר עכשיו)" });
    if (!rows.some((r) => r.v === "")) rows.push({ v: "", label: "ברירת המחדל (opus)" });
    sel.innerHTML = rows.map((r) => `<option value="${esc(r.v)}">${esc(r.label)}</option>`).join("");
    sel.value = cur === "off" ? "off" : (cur || "");
    const where = cur === "off" ? "עזריה עצמה, על מודל ברירת המחדל שלה" : "המודל: /" + (cur || "opus") + " (ברירת המחדל)";
    $("#model-note").textContent = where + " · כמו «הגדר מודל <שם>» בקבוצה — הדלת נגזרת ממנו";
    drawEffort(az);
    drawProviders(az);
  }
  // «המאמץ של שיחה חדשה» (DGO-3976): azaria.effort, the setting «הגדר מאמץ <רמה>» writes in the group; nothing chosen is
  // Extra. Under it, one tap gives the model and the effort set here to every session that runs now (api/apply; the
  // relay does it one session after another, and api/status → apply says what became of it).
  function drawEffort(az) {
    const cur = az.effort || "xhigh";
    $$("#effort-seg button").forEach((b) => b.classList.toggle("on", b.dataset.v === cur));
    $("#effort-note").textContent = "כל שיחה חדשה בלשכה מתחילה בו" + (az.effort ? "" : " (ברירת המחדל)") + " · כמו «הגדר מאמץ <רמה>» בקבוצה";
  }
  function drawApply(st) {
    const ask = st && st.asked, last = st && st.last, some = last && !last.error && ((last.changed || []).length || last.same || (last.failed || []).length);
    $("#apply-btn").disabled = !!ask;
    $("#apply-note").textContent = ask ? "מחליף אותן אחת אחרי השנייה…"
      : last && last.error ? "הפעם האחרונה לא הצליחה: הנתב של Claude לא ענה. אפשר לנסות שוב"
      : some ? `בשעה ${hhmm(last.at)}: ${(last.changed || []).length} הוחלפו, ${last.same || 0} כבר היו כך` + ((last.failed || []).length ? ` · לא הוחלפו: ${last.failed.join(", ")}` : "")
      : last ? `בשעה ${hhmm(last.at)} לא רצה אף שיחה של Claude`
      : "המודל והמאמץ שכאן, גם בשיחות של Claude שכבר רצות";
  }
  async function applyNow() {
    $("#apply-btn").disabled = true;
    try { drawApply({ asked: (await api("api/apply", {})).ask }); }
    catch (e) { toast("לא נשלח: " + e.message); $("#apply-btn").disabled = false; return; }
    for (let i = 0; i < 400; i++) {                       // as long as the ask is kept (efforts.APPLY_TTL_S)
      await new Promise((r) => setTimeout(r, 4500));
      const st = await api("api/status").then((s) => s.apply, () => null);     // a look that failed: the next one says
      if (st) drawApply(st);
      if (st && !st.asked) return;
    }
  }
  // «ספק לכל מודל» (DGO-3908): azaria.providers — the provider «היי <מודל>» goes to when none is said; the same
  // setting «הגדר ספק <מודל> <ספק>» writes in the group. "" deletes one row; the server merges the rest.
  function drawProviders(az) {
    const rows = Object.entries(az.providers || {});
    $("#prov-rows").innerHTML = rows.length ? rows.map(([m, p]) =>
      `<div class="row"><div class="grow" dir="ltr">${esc(m)} → ${esc(p)}</div>` +
      `<button class="btn" type="button" data-prov-del="${esc(m)}">מחק</button></div>`).join("")
      : `<div class="row"><div class="grow muted">אין — כל מודל הולך לספק ברירת המחדל שלו</div></div>`;
  }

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
    // one setting for who answers (DGO-3338): the same as «הגדר מודל <שם>» in the group; the door follows it.
    // The list, not a typed word (msg 5050): the relay's own «/» menu names, with the value set now shown in it.
    drawModelChoices(az);
    const byBot = settings.group.source === "bot";
    $("#src-note").textContent = byBot ? "הבוט של הלשכה שומע את הקבוצה בעצמו — בלי החשבון של הבעלים"
      : "החשבון של הבעלים בטלגרם שומע את הקבוצה (יישום טלגרם)";
    $("#bot-row").hidden = $("#priv-row").hidden = !byBot;
    if (document.activeElement && document.activeElement.matches("#reports input, #g-form input, #upd-window, #model-form select, #prov-form input")) return;  // never over an edit in progress
    drawUpdates();
    $("#g-title-in").value = settings.group.title || "";
    $("#g-id-in").value = settings.group.chat_id || "";
    $("#reports").innerHTML = settings.reports.map((r) => {
      const [name, about] = REPORTS[r.id] || [r.id, ""];
      // the search report names what it follows: the phrases, the office's own sites (settings → search)
      const s = r.id === "search" && settings.search ? settings.search : null;
      const what = s && (s.phrases || []).length ? `${about} · «${s.phrases.join("», «")}» · ${(s.sites || []).join(", ")}`
        : about;
      // its cadence (DGO-3298): every N days, counted from the day it last went out — the Shabbat's summary has its own
      const every = r.every ? `<div class="muted">תדירות: כל <input class="num" type="number" min="1" max="365" step="1" ` +
        `inputmode="numeric" value="${esc(r.every)}" data-every="${esc(r.id)}" aria-label="כל כמה ימים"> ימים` +
        `${esc(EVERY_SAID[r.every] || "")}</div>` : "";
      return `<div class="row"><div class="grow"><b>${esc(name)}</b><div class="muted">${esc(what)}</div>${every}` +
        `<div class="muted" data-last="${esc(r.id)}"></div></div>` +
        `<input class="time" type="time" value="${esc(r.at)}" data-rep="${esc(r.id)}" aria-label="שעה">` +
        `<button class="sw ${r.on ? "on" : ""}" data-rep="${esc(r.id)}" aria-label="${esc(name)}"></button></div>`;
    }).join("");
    drawReportsLast();
  }
  // the item updates (relay/updates.py, DGO-3317): a switch per kind, and under each the line the group last read of it
  const UPDATE_KINDS = [
    ["created", "נפתחה משימה", "המספר ושורה על מה היא"],
    ["status", "שינוי סטטוס", "בתהליך · הושלמה · בוטלה · נלקחה לעבודה"],
    ["comment", "תגובה", "המשפט הראשון שלה, במילים של מי שכתב"],
    ["files", "צילומים וקבצים", "כמה צורפו"],
    ["edits", "עריכה, תוויות וקישורים", "כבוי מראש: בדרך כלל רעש"],
  ];
  function drawUpdates() {
    const u = settings && settings.updates;
    $("#upd-card").hidden = !u;
    if (!u) return;
    const ex = (lastUpdates && lastUpdates.examples) || {};
    const row = (path, on, name, about, example) =>
      `<div class="row"><div class="grow"><b>${esc(name)}</b><div class="muted">${esc(about)}</div>` +
      (example ? `<div class="upd-ex" dir="rtl"><bdi>${esc(example)}</bdi></div>` : "") + `</div>` +
      `<button class="sw ${on ? "on" : ""}" data-set="${esc(path)}" aria-label="${esc(name)}"></button></div>`;
    $("#upd-kinds").innerHTML = UPDATE_KINDS.map(([id, name, about]) =>
      row("updates.kinds." + id, (u.kinds || {})[id], name, about, ex[id])).join("") +
      row("updates.photos", u.photos, "הצילומים בתוך ההודעה", "עד 10, כאלבום אחד · גם צילום שנשמר כקובץ, לפי התוכן שלו", "");
    $("#upd-window").value = u.window;
    drawUpdatesState();
  }
  // what the next message holds and what the last one did — its hours in this phone's own clock
  function drawUpdatesState() {
    const s = lastUpdates || {};
    const hm = (t) => new Date(t * 1000).toLocaleTimeString(OFFICE_LOCALE, { hour: "2-digit", minute: "2-digit" });
    const count = (n, one, many) => (n === 1 ? one : `${n} ${many}`);
    const bits = [];
    if (s.next) bits.push(`ההודעה הבאה: ${count(s.next.events, "אירוע אחד", "אירועים")} על ` +
      `${count(s.next.items, "משימה אחת", "משימות")} · יוצאת ב-<bdi dir="ltr">${esc(hm(s.next.close))}</bdi>`);
    if (s.last) bits.push(`בפעם האחרונה: ${esc(s.last.result || "")} · ${s.last.lines || 0} שורות` +
      (s.last.photos ? `, ${s.last.photos} צילומים` : "") + ` · <bdi dir="ltr">${esc(hm(s.last.t))}</bdi>`);
    $("#upd-state").innerHTML = bits.join("<br>");
  }
  // what each report did last, and the clock its hours are read in (relay/reports.py, through api/status) — so nobody
  // guesses whether «08:00» is the office's hour or the machine's
  function drawReportsLast() {
    const rs = lastReports || {};
    const every = {};
    ((settings && settings.reports) || []).forEach((r) => { every[r.id] = r.on ? r.every || 1 : 1; });   // off: no «next»
    $$("#reports [data-last]").forEach((el) => {
      const s = rs[el.dataset.last];
      // the day and the hour are ONE left-to-right run: two runs in a Hebrew line swap places (measured: «07:30 25.11»)
      const when = s && s.day ? ` · <bdi dir="ltr">${esc(`${s.day.slice(8, 10)}.${s.day.slice(5, 7)} ${s.at || ""}`)}</bdi>` : "";
      // once in N days: the day it goes out next is the day it last went out plus N — `went`, or in a record from
      // before it was kept the day of a try that sent (relay/reports.py, went_of)
      let next = "";
      const n = every[el.dataset.last];
      const went = s && (s.went || (/^(נשלח$|אולי נשלח)/.test(s.result || "") ? s.day : ""));
      if (went && n > 1) {
        const d = new Date(went + "T00:00:00Z");
        if (!isNaN(d)) {
          d.setUTCDate(d.getUTCDate() + n);
          const iso = d.toISOString();
          next = ` · הבא: <bdi dir="ltr">${esc(`${iso.slice(8, 10)}.${iso.slice(5, 7)}`)}</bdi>`;
        }
      }
      el.innerHTML = s ? `בפעם האחרונה: ${esc(s.result || "")}${when}${next}` : "";
    });
    $("#rep-zone").innerHTML = rs.zone ? `השעות לפי השעון של הלשכה: <bdi dir="ltr">${esc(rs.zone)}</bdi>` : "";
  }

  // ── «גרסה חדשה» (DGO-3510, msg 4989): the version this DGO is on, the public one, what it changes, the office's choice.
  // Every word from the office's language (api/release → lang, the registry's locale.json; DGO-3486, msg 4834: «הכל נגזר
  // מהשפה של הלשכה») — this table, never a fixed sentence. The buttons RECORD the choice (server/release.py); the office's
  // follow applies it (scripts/follow.sh release_gate, DGO-3510 step 5b), and «לעדכן בלי לשאול» (release.auto) is read
  // there too — so the switch is drawn only where follow reads it: never on an office of the release line.
  const RW = {
    he: {
      newVer: "גרסה חדשה", ver: "הגרסה של הלשכה", waits: "ממתינה לאישור שלך", upToDate: "מעודכנת", line: "קו הפיתוח",
      on: (v) => `הלשכה על ${v}`,
      published: (v, d) => `${v} פורסמה ברפו הציבורי${d ? " ב-" + d : ""}`,
      files: (n, raw) => (raw === 1 ? "קובץ אחד" : `${n} קבצים`),
      changes: "מה משתנה", changesTitle: (v) => `הגרסה ${v} ברפו הציבורי: מה נכנס בה`, publicLink: "הגרסה הציבורית",
      core: (a, b) => `ליבה ${a} ← ${b}`,
      coreSub: (f, n, names, rf, rn) => `${rf === 1 ? "קובץ ליבה אחד" : f + " קבצי ליבה"} · ` +
        `${rn === 1 ? "רכיב בסיס אחד" : n + " רכיבי בסיס"}${names ? ": " + names : ""}`,
      more: (n) => `ועוד ${n}`, always: "תמיד מתעדכנת עם הגרסה",
      apps: (n, raw) => (raw === 1 ? "יישום אחד מתעדכן" : `${n} יישומים מתעדכנים`), noApps: "אף יישום לא משתנה בגרסה הזו",
      partial: (from, mine) => `הרשימה היא מ-${from}, והלשכה על ${mine}: עם הגרסאות שבאמצע משתנה יותר, ולכן רק «עדכן הכל»`,
      appsSub: "יישום שלא תסמן נשאר כמו שהוא, עד הגרסה הבאה", gone: (names) => `יוסרו: ${names}`, all: "כולם",
      showAll: (n) => `הצג את כל ${n}`, fewer: "הצג פחות",
      noList: "רשימת השינויים של הגרסה עוד לא צורפה", badList: "רשימת השינויים של הגרסה לא נקראה",
      noListSub: "אפשר לעדכן הכל; בחירת יישומים תהיה אפשרית כשהרשימה תצורף לגרסה",
      badListSub: "הרשימה צורפה לגרסה ואינה רשימה שלה; בינתיים אפשר לעדכן הכל",
      listDown: "רשימת השינויים של הגרסה לא ירדה", listDownSub: "מנסה שוב בעוד שתי דקות; בינתיים אפשר לעדכן הכל",
      goAll: "עדכן הכל", goChosen: (n) => `עדכן את הנבחרים (${n})`, later: "אחר כך",
      allTitle: (v) => `לרשום שהלשכה תתעדכן ל-${v}: הליבה וכל היישומים`,
      chosenTitle: "לרשום שהלשכה תתעדכן: הליבה והיישומים המסומנים בלבד", laterTitle: "לרשום שהגרסה תחכה",
      recorded: (when, by, what) => `נרשם${when ? " ב-" + when : ""}${by ? " (" + by + ")" : ""}: ${what}.`,
      didAll: "עדכן הכל — הליבה וכל היישומים", didChosen: (names) => `עדכן את הנבחרים — הליבה, ${names}`,
      didLater: "אחר כך",
      applies: "הלשכה מתעדכנת לבד במחזור העדכון הבא שלה (כל 30 דקות). אם משהו נכשל, היא חוזרת אחורה ואומרת זאת בקבוצה.",
      staysLater: (v) => `הלשכה נשארת על ${v} עד שתבחר אחרת.`,
      tookPart: (v, names) => `נלקחו מ-${v} הליבה ו${names}. שאר היישומים נשארים כמו שהם עד הגרסה הבאה, או עד «עדכן הכל».`,
      autoName: "לעדכן בלי לשאול", autoSub: "גרסה ציבורית חדשה נלקחת לבד, כמו תיקון. כבוי: היא מחכה לבחירה כאן",
      stays: (v) => `עד שתבחר כאן, הלשכה נשארת על ${v}.`,
      latestIs: (v, d) => `${v} היא הגרסה האחרונה ברפו הציבורי${d ? " · פורסמה ב-" + d : ""}`,
      onLine: (n, pub, raw) => `${raw === 1 ? "שינוי אחד מאז" : n ? n + " שינויים מאז" : ""}${n && pub ? " · " : ""}` +
        `${pub ? "הגרסה הציבורית: " + pub : ""}` +
        " · לשכה על קו הפיתוח מתעדכנת מהקו, לא מגרסאות ציבוריות — מכאן הן יוצאות",
      next: (v) => `הגרסה הבאה ${v} מחכה לפרסום`, nextLine: "הגרסה הבאה של הקו",
      nextSub: "בבקשת האישור: מה משתנה, לאן זה עולה, השערים — ושם מאשרים",
      request: "בקשת האישור", requestTitle: "לפתוח את בקשת האישור לפרסום הגרסה",
      unknown: "הגרסה של הלשכה עוד לא ידועה", unknownSub: "היא נכתבת בכל תזוזה של הקוד ובכל הפעלה של הלשכה",
      noTag: (c) => `בקוד של הלשכה (${c}) אין תג גרסה`,
      latest: (v) => `הגרסה האחרונה ברפו הציבורי: ${v}`,
      none: "עוד לא פורסמה גרסה ציבורית",
      unreadable: "הרפו הציבורי לא ענה, ולכן לא ידוע אם יש גרסה חדשה",
      stale: (at, detail, read) => `הרפו הציבורי לא ענה${at ? " ב-" + at : ""}${detail ? " (" + detail + ")" : ""} — ` +
        `מוצג מה שנקרא${read ? " ב-" + read : ""}.`,
      retry: (at, detail) => `נבדק${at ? " ב-" + at : ""}${detail ? ": " + detail : ""} · בדיקה נוספת בעוד שתי דקות.`,
      toast: { all: "נרשם: עדכן הכל", chosen: "נרשם: עדכן את הנבחרים", later: "נרשם: אחר כך" }, notSaved: "לא נרשם: ",
    },
    en: {
      newVer: "New version", ver: "This DGO's version", waits: "Waiting for your approval", upToDate: "Up to date",
      line: "The release line",
      on: (v) => `This DGO is on ${v}`,
      published: (v, d) => `${v} was published in the public repository${d ? " on " + d : ""}`,
      files: (n, raw) => (raw === 1 ? "1 file" : `${n} files`),
      changes: "What changes", changesTitle: (v) => `Version ${v} in the public repository: what is in it`,
      publicLink: "The public version",
      core: (a, b) => `Core ${a} → ${b}`,
      coreSub: (f, n, names, rf, rn) => `${rf === 1 ? "1 core file" : f + " core files"} · ` +
        `${rn === 1 ? "1 base part" : n + " base parts"}${names ? ": " + names : ""}`,
      more: (n) => `and ${n} more`, always: "Always updates with the version",
      apps: (n, raw) => (raw === 1 ? "1 app updates" : `${n} apps update`), noApps: "No app changes in this version",
      partial: (from, mine) => `The list is from ${from}, and this DGO is on ${mine}: the versions between change more, so only «update all»`,
      appsSub: "An app you leave unmarked stays as it is, until the next version", gone: (names) => `Removed: ${names}`,
      all: "All", showAll: (n) => `Show all ${n}`, fewer: "Show fewer",
      noList: "The version's list of changes is not attached yet", badList: "The version's list of changes could not be read",
      noListSub: "You can update all; choosing apps becomes possible once the list is attached to the version",
      badListSub: "A list is attached to the version and it is not this version's; meanwhile you can update all",
      listDown: "The version's list of changes did not download", listDownSub: "Trying again in two minutes; meanwhile you can update all",
      goAll: "Update all", goChosen: (n) => `Update the chosen (${n})`, later: "Later",
      allTitle: (v) => `Record that this DGO updates to ${v}: the core and every app`,
      chosenTitle: "Record that this DGO updates: the core and the marked apps only", laterTitle: "Record that the version waits",
      recorded: (when, by, what) => `Recorded${when ? " " + when : ""}${by ? " (" + by + ")" : ""}: ${what}.`,
      didAll: "update all — the core and every app", didChosen: (names) => `update the chosen — the core, ${names}`,
      didLater: "later",
      applies: "This DGO updates by itself at its next update cycle (every 30 minutes). If anything fails, it goes back and says so in the group.",
      staysLater: (v) => `This DGO stays on ${v} until you choose otherwise.`,
      tookPart: (v, names) => `The core and ${names} of ${v} are in. The other apps stay as they are until the next version, or «Update all».`,
      autoName: "Update without asking", autoSub: "A new public version is taken by itself, as a fix is. Off: it waits for a choice here",
      stays: (v) => `Until you choose here, this DGO stays on ${v}.`,
      latestIs: (v, d) => `${v} is the latest in the public repository${d ? " · published " + d : ""}`,
      onLine: (n, pub, raw) => `${raw === 1 ? "1 change since" : n ? n + " changes since" : ""}${n && pub ? " · " : ""}` +
        `${pub ? "the public version: " + pub : ""}` +
        " · a DGO on the release line updates from the line, not from public versions — they go out from here",
      next: (v) => `The next version, ${v}, waits to be published`, nextLine: "The line's next version",
      nextSub: "In the release request: what changes, where it goes, the gates — and the approval",
      request: "Release request", requestTitle: "Open the request to publish the version",
      unknown: "This DGO's version is not known yet", unknownSub: "It is written at every move of the code and every start",
      noTag: (c) => `This DGO's code (${c}) carries no version tag`,
      latest: (v) => `The latest in the public repository: ${v}`,
      none: "No public version has been published yet",
      unreadable: "The public repository did not answer, so whether a new version exists is not known",
      stale: (at, detail, read) => `The public repository did not answer${at ? " at " + at : ""}${detail ? " (" + detail + ")" : ""}` +
        ` — showing what was read${read ? " at " + read : ""}.`,
      retry: (at, detail) => `Checked${at ? " at " + at : ""}${detail ? ": " + detail : ""} · checking again in two minutes.`,
      toast: { all: "Recorded: update all", chosen: "Recorded: update the chosen", later: "Recorded: later" },
      notSaved: "Not recorded: ",
    },
  };
  const VER_SHOWN = 8;
  let rel = null, relSeen = "", relAsk = 0;        // api/release, its answer as last drawn, and which read is the last
  const vsel = { key: "", chosen: new Set(), more: false, busy: false };
  const relEn = () => !!rel && rel.lang === "en";
  const relW = () => RW[relEn() ? "en" : "he"];
  const relLocale = () => (relEn() ? "en-US" : "he-IL");
  const vnum = (n) => Number(n || 0).toLocaleString(relLocale());
  const vtok = (s) => `<bdi dir="ltr">${esc(s)}</bdi>`;           // a version, an id, an engine's words: never flipped
  const vday = (iso) => { const d = new Date(iso || ""); return isNaN(d) ? "" : d.toLocaleDateString(relLocale(), { day: "numeric", month: "numeric", year: "numeric" }); };
  const vwhen = (t) => { const d = new Date((t || 0) * 1000); return !t || isNaN(d) ? "" : d.toLocaleString(relLocale(), { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" }); };
  const vname = (a) => { const t = a.title || {}, n = relEn() ? t.en || t.he : t.he || t.en; return n ? esc(n) : vtok(a.id); };
  const vrow = (main, sub, side) => `<div class="row"><div class="grow">${main}${sub ? `<div class="muted">${sub}</div>` : ""}</div>${side || ""}</div>`;
  const vchip = (cls, t) => `<span class="chip${cls ? " " + cls : ""}">${esc(t)}</span>`;
  const vapps = () => ((rel && rel.manifest_state === "ok" && rel.manifest && rel.manifest.apps) || []).filter((a) => !a.removed);
  // the release-request page is a sibling app of THIS office (api/release → page, `/#/m/bs-group/…`), opened in the
  // console this screen is framed in. Its tile there is read from the frame's OWN address, never the console's (its
  // desktop names the window in focus): through the console's proxy `/a/azaria-group/` (this office's console) or
  // `/a/azaria-group.<office>/`; on a host of its own under the console's — `azaria-group.<office>.<console host>`, the
  // console's origin being the frame's ancestor — `azaria-group.<office>`. The sibling then is `bs-group[.<office>]`.
  // Not framed (opened on its own host), or framed by an unknown page: no console to open it in, so no link.
  function siblingHref(page) {
    if (window.top === window) return "";
    let id = (location.pathname.match(/^\/a\/([^/]+)\//) || [])[1] || "", base = "";
    if (!id) {
      const anc = location.ancestorOrigins;
      let top = anc && anc.length ? anc[anc.length - 1] : "", topHost = "";
      try { top = top || new URL(document.referrer).origin; topHost = new URL(top).hostname; } catch (e) { return ""; }
      const m = location.hostname.match(/^azaria-group\.([^.]+)\.(.+)$/);
      if (!m || m[2] !== topHost) return "";
      id = "azaria-group." + m[1]; base = top;
    }
    if (id !== "azaria-group" && id.indexOf("azaria-group.") !== 0) return "";
    return base + page.replace(/^\/#\/m\/([^/?]+)/, (_, a) => `/#/m/${a}${id.slice("azaria-group".length)}`);
  }

  function drawRelease() {
    const card = $("#ver-card");
    card.hidden = !rel;
    if (!rel) return;
    // the list is shown when it was read («partial»: from a version before this DGO's — shown, never chosen from)
    const W = relW(), r = rel, m = r.mine, L = r.latest;
    const man = r.manifest_state === "ok" || r.manifest_state === "partial" ? r.manifest : null;
    const partial = r.manifest_state === "partial";
    card.dir = relEn() ? "ltr" : "rtl"; card.lang = relEn() ? "en" : "he";
    const apps = vapps(), lock = vsel.busy ? " disabled" : "";
    // a new version (or its list arriving) starts with every app marked — or with what the office chose before
    const key = L ? `${L.version}|${apps.length}` : "";
    if (key !== vsel.key) {
      const c = r.choice || {};
      vsel.key = key; vsel.more = false;
      vsel.chosen = new Set(c.choice === "chosen" ? c.apps || [] : apps.map((a) => a.id));
    }
    const pub = L && /^https:\/\//.test(L.url || "") ? (label) => `<a class="btn ghost" href="${esc(L.url)}" ` +
      `target="_blank" rel="noopener" title="${esc(W.changesTitle(L.version))}">${esc(label)}</a>` : () => "";
    const mineB = m && m.version ? `<b>${W.on(vtok(m.version))}</b>` : `<b>${esc(W.unknown)}</b>`;
    let h = esc(W.ver), b = "";
    if (r.state === "waiting") {
      h = `${esc(W.newVer)} ${vtok(L.version)} ${vchip("warn", W.waits)}`;
      b += vrow(mineB, W.published(vtok(L.version), vday(L.at)) + (man ? " · " + esc(W.files(vnum(man.files), man.files)) : ""),
        pub(W.changes));
      if (man) {
        const base = man.base || [];
        const names = base.slice(0, 4).map(vname).join(", ") + (base.length > 4 ? " " + esc(W.more(vnum(base.length - 4))) : "");
        const cf = (man.core || {}).files;
        b += vrow(`<b>${W.core(vtok(m.version), vtok(L.version))}</b>`,
          // a list from a version before this DGO's counts less than what changes here: the reason, not its numbers
          partial ? W.partial(vtok(man.from), vtok(m.version)) : W.coreSub(vnum(cf), vnum(base.length), names, cf, base.length),
          vchip("", W.always));
        const listed = (man.apps || []).filter((a) => !a.removed), gone = (man.apps || []).filter((a) => a.removed);
        const all = apps.length > 0 && apps.every((a) => vsel.chosen.has(a.id));
        b += vrow(`<b>${esc(listed.length ? W.apps(vnum(listed.length), listed.length) : W.noApps)}</b>`,
          (!partial && listed.length ? esc(W.appsSub) : "") +
          (gone.length ? (!partial && listed.length ? " · " : "") + W.gone(gone.map(vname).join(", ")) : ""),
          apps.length ? `<label class="muted"><input type="checkbox" id="ver-all"${all ? " checked" : ""}${lock}> ${esc(W.all)}</label>` : "");
        // the marks only where they can be chosen from (apps = the list of an «ok» manifest)
        b += `<div class="ver-apps">` + (vsel.more ? listed : listed.slice(0, VER_SHOWN)).map((a) => `<label class="ver-app">` +
          (partial ? "" : `<input type="checkbox" data-verapp="${esc(a.id)}"${vsel.chosen.has(a.id) ? " checked" : ""}${lock}>`) +
          `<span class="nm" title="${esc(a.id)}">${vname(a)}</span><span class="muted">${esc(W.files(vnum(a.files), a.files))}</span></label>`).join("") + `</div>`;
        if (listed.length > VER_SHOWN) b += `<button class="link" type="button" id="ver-more">${esc(vsel.more ? W.fewer : W.showAll(vnum(listed.length)))}</button>`;
      } else {
        const [what, why] = r.manifest_state === "unreachable" ? [W.listDown, W.listDownSub]
          : r.manifest_state === "unreadable" ? [W.badList, W.badListSub] : [W.noList, W.noListSub];
        b += vrow(`<b>${esc(what)}</b>`, esc(why), "");
      }
      const n = apps.filter((a) => vsel.chosen.has(a.id)).length, all = apps.length > 0 && n === apps.length;
      b += `<div class="row ver-act">` +
        `<button class="btn" type="button" data-ver="all" title="${esc(W.allTitle(L.version))}"${lock}>${esc(W.goAll)}</button>` +
        (apps.length ? `<button class="btn ghost" type="button" data-ver="chosen" title="${esc(W.chosenTitle)}"` +
          `${vsel.busy || all || !n ? " disabled" : ""}>${esc(W.goChosen(vnum(n)))}</button>` : "") +
        `<button class="btn ghost" type="button" data-ver="later" title="${esc(W.laterTitle)}"${lock}>${esc(W.later)}</button></div>`;
      const c = r.choice || {}, byId = {};
      apps.forEach((a) => { byId[a.id] = a; });
      // taken in part already (follow, DGO-3510 step 5b): its apps by name, as the list names them
      const part = r.part && r.part.version === L.version ? r.part : null;
      const took = part ? (part.apps || []).map((id) => (byId[id] ? vname(byId[id]) : vtok(id))).join(", ") : "";
      if (c.choice) {
        const picked = (c.apps || []).map((id) => (byId[id] ? vname(byId[id]) : vtok(id)));
        const what = c.choice === "all" ? esc(W.didAll)
          : c.choice === "chosen" ? W.didChosen(picked.slice(0, 3).join(", ") + (picked.length > 3 ? " " + esc(W.more(vnum(picked.length - 3))) : ""))
          : esc(W.didLater);
        // what follows the record: taken in part already (version.json's «part»), the version waits, or follow applies it
        const after = part ? W.tookPart(vtok(L.version), took) : c.choice === "later" ? W.staysLater(vtok(m.version)) : esc(W.applies);
        b += `<p class="muted">${W.recorded(esc(vwhen(c.at)), c.by ? vtok(c.by) : "", what)} ${after}</p>`;
      } else {
        b += `<p class="muted">${part ? W.tookPart(vtok(L.version), took) : W.stays(vtok(m.version))}</p>`;
      }
    } else if (r.state === "current") {
      h = `${esc(W.ver)} ${vchip("ok", W.upToDate)}`;
      b += vrow(mineB, W.latestIs(vtok(L.version), vday(L.at)), pub(W.publicLink));
    } else if (r.state === "line") {
      h = `${esc(W.ver)} ${vchip("info", W.line)}`;
      b += vrow(m && m.version ? mineB : `<b>${esc(W.unknown)}</b>`,
        // «since» is since its tag: with none, the count would be every commit, and nothing it is «since»
        W.onLine(m && m.version && m.ahead ? vnum(m.ahead) : "", L ? vtok(L.version) : "", m && m.version ? m.ahead : 0),
        pub(W.publicLink));
      const href = r.page ? siblingHref(r.page) : "";
      if (r.next || href) {
        b += vrow(`<b>${r.next ? W.next(vtok(r.next)) : esc(W.nextLine)}</b>`, esc(W.nextSub), href ? `<a class="btn" ` +
          `href="${esc(href)}" target="_top" title="${esc(W.requestTitle)}">${esc(W.request)}</a>` : "");
      }
    } else if (r.state === "unknown") {
      b += vrow(mineB, m ? W.noTag(vtok(String(m.commit || "").slice(0, 9))) : esc(W.unknownSub), "");
      if (L) b += vrow(`<b>${W.latest(vtok(L.version))}</b>`, esc(vday(L.at)), pub(W.publicLink));
    } else if (r.state === "none") {
      b += vrow(m ? mineB : `<b>${esc(W.none)}</b>`, m ? esc(W.none) : "", "");
    } else {
      b += vrow(m ? mineB : `<b>${esc(W.unreadable)}</b>`, m ? esc(W.unreadable) : "", "");
      b += `<p class="muted">${W.retry(esc(vwhen(r.checked)), r.detail ? vtok(r.detail) : "")}</p>`;
    }
    // «לעדכן בלי לשאול» (release.auto): only where follow reads it — an office on the public release, never the line's
    if (r.state !== "line") {
      const on = !!(settings && get(settings, "release.auto"));
      b += vrow(`<b>${esc(W.autoName)}</b>`, esc(W.autoSub),
        `<button class="sw${on ? " on" : ""}" type="button" data-set="release.auto" aria-label="${esc(W.autoName)}"></button>`);
    }
    if (r.error === "unreachable" && r.state !== "unreadable") {
      b += `<p class="muted">${W.stale(esc(vwhen(r.checked)), r.detail ? vtok(r.detail) : "", esc(vwhen(r.read)))}</p>`;
    }
    card.innerHTML = `<h2>${h}</h2>${b}`;
  }
  // a mark changes the marks, «כולם» and the count on «עדכן את הנבחרים» — never the whole card: the keyboard's place stays
  function syncMarks() {
    const card = $("#ver-card"), apps = vapps();
    const n = apps.filter((a) => vsel.chosen.has(a.id)).length, all = apps.length > 0 && n === apps.length;
    $$("input[data-verapp]", card).forEach((i) => { i.checked = vsel.chosen.has(i.dataset.verapp); });
    const box = $("#ver-all", card);
    if (box) box.checked = all;
    const go = $("[data-ver=chosen]", card);
    if (go) { go.textContent = relW().goChosen(vnum(n)); go.disabled = vsel.busy || all || !n; }
  }
  async function loadRelease() {
    if (vsel.busy) return;
    const ask = ++relAsk;
    let doc;
    try { doc = await api("api/release"); } catch (e) { return; }       // a server without the card: it stays hidden
    if (ask !== relAsk || vsel.busy) return;    // a choice (or a newer read) came meanwhile: this answer is older
    const seen = JSON.stringify(doc);
    if (seen === relSeen) return;               // the same answer: the marks and an open list stay as they are
    relSeen = seen; rel = doc; drawRelease();
  }
  document.addEventListener("click", async (ev) => {
    const t = ev.target.closest("#ver-card button, #ver-card input");
    if (!t || !rel) return;
    if (t.id === "ver-more") { vsel.more = !vsel.more; return drawRelease(); }
    if (t.id === "ver-all") { vsel.chosen = new Set(t.checked ? vapps().map((a) => a.id) : []); return syncMarks(); }
    if (t.dataset.verapp) { vsel.chosen[t.checked ? "add" : "delete"](t.dataset.verapp); return syncMarks(); }
    const choice = t.dataset.ver;
    if (!choice || vsel.busy) return;
    const W = relW();
    vsel.busy = true; relAsk++; drawRelease();
    try {
      const apps = choice === "chosen" ? vapps().map((a) => a.id).filter((id) => vsel.chosen.has(id)) : [];
      const res = await api("api/release/choice", { version: rel.latest.version, choice, apps });
      rel.choice = res.choice; relSeen = "";
      toast(W.toast[choice]);
    } catch (e) { toast(W.notSaved + e.message); }
    finally { vsel.busy = false; drawRelease(); }
  });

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
    // a value that is not a whole number travels as typed: the service refuses it in words (server.py, check)
    const num = ev.target.closest("input.num[data-every]");
    if (num) save({ reports: [{ id: num.dataset.every, every: /^\d+$/.test(num.value) ? Number(num.value) : num.value }] },
      "התדירות נשמרה: כל " + num.value + " ימים");
    const win = ev.target.closest("#upd-window");
    if (win) save({ updates: { window: /^\d+$/.test(win.value) ? Number(win.value) : win.value } },
      "נשמר: לכל היותר הודעה אחת כל " + win.value + " דקות");
  });
  $("#apply-btn").addEventListener("click", applyNow);
  $("#model-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const m = $("#model-in").value.trim();
    save({ azaria: { model: m } }, "המודל נשמר: " + (m === "off" ? "עזריה עצמה" : m ? "/" + m : "ברירת המחדל (opus)"));
    document.activeElement && document.activeElement.blur();
  });
  $("#prov-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const m = $("#prov-model").value.trim().toLowerCase(), p = $("#prov-name").value.trim().toLowerCase();
    if (!m || !p) return toast("מודל וספק, למשל opus ו-claude-platform");
    save({ azaria: { providers: { [m]: p } } }, "נשמר: " + m + " → " + p);
    $("#prov-model").value = $("#prov-name").value = "";
    document.activeElement && document.activeElement.blur();
  });
  $("#prov-rows").addEventListener("click", (ev) => {
    const del = ev.target.closest("[data-prov-del]");
    if (del) save({ azaria: { providers: { [del.dataset.provDel]: "" } } }, "נמחק: " + del.dataset.provDel);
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
    // a step of the setup still open is what the office waits for — said as that, never «לא עובד» with nothing to do;
    // and the seconds after the group is chosen are «מתחבר», not «לא עובד» (the owner's photo, msg 2959)
    const setup = !!(st.setup && st.setup.needed);
    h.className = "chip " + (setup ? "warn" : ["ok", "warn", "bad"][st.code]);
    h.textContent = setup ? (st.setup.connecting ? "● מתחבר…" : "● צריך הגדרה")
      : ["● עובד", "● משהו מחכה", "● לא עובד"][st.code];
    const g = st.group || {};
    $("#gname").textContent = g.title || "הקבוצה";
    // the platform and the account Azaria speaks through, said first (msg 2184: «שיהיה ברור באיזה פלטפורמה הוא משתמש
    // (כרגע טלגרם) ואיזה חשבון (כרגע בוט עזריה בטלגרם)»): the bot by its @name as Telegram gave it, else the account
    const byBot = settings && settings.group && settings.group.source === "bot";
    const via = st.bot && st.bot.bot ? "דרך הבוט ‎@" + st.bot.bot : byBot ? "דרך הבוט של הלשכה" : "דרך החשבון של הלשכה";
    $("#gsub").textContent = (settings && settings.provider === "whatsapp" ? "וואטסאפ" : "טלגרם") + " · " + via;
    $("#gsub").title = st.relay && st.relay.session ? "עזריה בשיחה" : "אין שיחה";
    $("#g-title").textContent = g.title || "—";
    $("#g-id").textContent = g.chat_id || "—";
    $("#g-note").textContent = g.chat_id ? "הקבוצה שהמאזין מקשיב לה" : "עוד לא נבחרה קבוצה";
    const d = (st.relay && st.relay.desk) || {};
    $("#s-open").textContent = d.open != null ? d.open : "–";
    $("#s-unans").textContent = d.unanswered != null ? d.unanswered : "–";
    $("#s-over").textContent = d.overdue != null ? d.overdue : "–";
    $("#s-ren").textContent = st.relay ? (st.relay.renewals || []).length : "–";
    // nothing to count before the relay listens, nor in the minutes before its first count (it counts the desk every
    // 10 min — measured on the live page after a restart: three «–»): one sentence instead of «–» (msg 2959)
    const listening = !!(st.relay && !st.idle), live = listening && !!st.relay.desk;
    $("#s-stats").hidden = !live;
    $("#s-wait").hidden = live;
    // Azaria is masculine, always (the owner, msg 1865; relay/DESK.md)
    $("#s-wait").textContent = listening ? "עזריה מקשיב — הבקשות והתשובות נספרות כל 10 דקות, המספרים יופיעו עוד רגע."
      : "הספירה של הבקשות והתשובות מתחילה כשעזריה מקשיב בקבוצה.";
    // the screen's words when the grader gives them (`he`, msg 2253: his screen read the CLI's English, a session id
    // and a door's raw HTTP answer); an older grader's English otherwise
    const heb = Array.isArray(st.lines_he) && st.lines_he.length > 0;
    const ptext = (p) => (heb && p.he) || p.text;
    const probs = (st.problems || []).map((p) => `<li class="p${p.level}">${esc(ptext(p))}</li>`);
    // the grader's lines without its problems (drawn above, in their own colour): a problem's line ends with its text
    const told = (st.problems || []).map(ptext);
    $("#s-lines").innerHTML = probs.join("") + ((heb ? st.lines_he : st.lines) || []).filter((l) => !told.some((t) => l.endsWith(t))).slice(0, 3)
      .map((l) => `<li>${esc(l)}</li>`).join("");
    drawBot(st.bot, settings && settings.group.source === "bot", st.setup);
    lastReports = st.reports || null;
    drawReportsLast();
    lastUpdates = st.updates || null;
    if (document.activeElement === $("#upd-window")) drawUpdatesState(); else drawUpdates();
    const r = st.relay || {};
    // the session by what it is, not by its id (msg 2253): the id stays one hover away, for whoever needs it
    $("#sess").textContent = r.session ? (String(r.session).startsWith("pending-") ? "נפתחת עכשיו" : "פעילה") : "—";
    $("#sess").title = r.session || "";
    const last = (r.renewals || []).slice(-1)[0];
    $("#sess-note").textContent = r.session ? (r.kept ? "נפתחה בהחלפה" : "השיחה שהמאזין קיבל") +
      (last ? ` · ההחלפה האחרונה ${hhmm(last.at)}` : "") : "המאזין לא כתב מצב";
  }
  // the office's bot, where it hears the group (relay/botsource.py): who it is, how it sits there, the chats it is in
  function drawBot(b, byBot, setup) {
    const chip = (el, cls, text) => { el.className = "chip " + cls; el.textContent = text; };
    $("#bot-chats-card").hidden = !(byBot && b && (b.chats || []).length);
    // no token, or one Telegram refuses (api/status → setup): the row says what is missing, and its field is right
    // under it — never «מחכה» for a token that had nowhere to go (msg 2915)
    const noToken = !!(setup && setup.steps && !setup.steps.token);
    $("#tok-form-2").hidden = !(byBot && noToken);
    $("#test-row").hidden = !(byBot && setup && setup.steps && setup.steps.token);
    if (!byBot) return;
    if (noToken) {
      // no bot known yet: nothing was given — the field is right here (not «the card at the top»); a bot known and
      // refused: Telegram's refusal
      $("#bot-note").textContent = setup.bot && setup.error ? setup.error : "אין ללשכה טוקן של בוט — מדביקים אותו כאן";
      chip($("#bot-chip"), "bad", "חסר טוקן");
      $("#priv").textContent = "נקרא אחרי שהטוקן נשמר"; chip($("#priv-chip"), "", "–");
      return;
    }
    if (!b) {
      $("#bot-note").textContent = setup && setup.bot ? `הטוקן של @${setup.bot} שמור ב«סודות» — הבוט נקרא תוך דקה`
        : "המאזין עוד לא קרא את הבוט";
      chip($("#bot-chip"), "warn", "מחכה"); $("#priv").textContent = "לא ידוע"; chip($("#priv-chip"), "", "–");
      return;
    }
    const member = { administrator: "מנהל בקבוצה", creator: "מנהל בקבוצה", member: "חבר בקבוצה",
      left: "לא בקבוצה", kicked: "הוצא מהקבוצה" }[b.member] || "";
    $("#bot-note").textContent = b.error ? b.error : "מ«סודות» — הטוקן לא מוצג ולא עובר כאן";
    if (b.error && setup && setup.error) $("#bot-note").textContent = setup.error;   // the reader's refusal, in Hebrew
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
  // «להפעיל את עזריה בקבוצה» (DGO-2790): the steps as the office has them now (api/status → setup) — a done one says
  // what it has, the first open one is open, the ones after it wait. The token goes from its field straight to the
  // vault (api/bot-token) and is never drawn back. Once Azaria listens, a card this page saw open says so, with the
  // test, until it is closed (msg 2959: «נראה שעבד בסוף» — it should SAY it works).
  let sawSetup = false, closedSetup = false;
  function drawSetup(s) {
    const card = $("#setup");
    const all = !!(s && !s.needed && s.steps && s.steps.listening);
    if (s && s.needed) sawSetup = true;
    // «להחליף טוקן» lives in this card, and an office that was set up BEFORE this page load never saw it open (msg
    // 2769: «מקום ברור להכניס טוקן של בוט»): a complete setup shows the card shut, so the way to a new bot token is
    // always reachable — not only for a person who happened to watch it while something was missing.
    card.hidden = !(s && s.needed) && !(all && !closedSetup);
    if (card.hidden) return;
    card.classList.toggle("all-done", all);
    $("#st-title").textContent = all ? "✓ עזריה מקשיב בקבוצה" : "להפעיל את עזריה בקבוצה";
    $("#st-close").hidden = !all;
    $("#st-intro").hidden = all;
    $("#st-test").hidden = !s.steps.token;
    const title = esc(s.title || s.chosen || "");
    $("#st-listen-done").innerHTML = `בקבוצה «${title}» — כותבים בה «עזריה, …» והוא עונה`;
    $("#st-listen-note").textContent = s.connecting
      ? (s.waits_for || "מתחבר…") + " · בפעם הראשונה זה לוקח עד כמה דקות"
      : "מתחיל מעצמו אחרי שהקבוצה נבחרה.";
    const order = ["token", "in_group", "group", "listening"];
    const now = order.find((k) => !s.steps[k]);
    order.forEach((k) => {
      const li = $(`#setup li[data-step="${k}"]`);
      li.classList.toggle("done", !!s.steps[k]);
      li.classList.toggle("now", k === now);
      li.classList.toggle("later", !s.steps[k] && k !== now);
      li.classList.toggle("redo", k === "token" && redo);
    });
    const bot = s.bot ? `<bdi dir="ltr">@${esc(s.bot)}</bdi>` : "הבוט";
    $("#st-error").hidden = !(s.error && s.bot);    // no token yet: step 1 itself says it; a token refused: said here
    $("#st-error").textContent = s.error || "";
    $("#st-token-done").innerHTML = `${bot} — הטוקן שמור ב«סודות» · ` +
      `<button type="button" class="link" id="st-redo">${redo ? "סגור" : "להחליף טוקן"}</button>`;
    $("#st-tgapp").hidden = !s.account;
    const n = (s.chats || []).length;                 // a count of one is said as one
    $("#st-in-done").innerHTML = s.chosen ? `${bot} בקבוצה` : n === 1 ? `${bot} בקבוצה אחת` : `${bot} ב-${n} קבוצות`;
    const add = $("#st-add");
    add.hidden = !s.bot;
    if (s.bot) add.href = "https://t.me/" + encodeURIComponent(s.bot) + "?startgroup=true";
    const g = (settings && settings.group) || {};
    $("#st-group-done").innerHTML = `נבחרה: <b>${esc(g.title || s.chosen)}</b>`;
    const role = { administrator: "מנהל בקבוצה", creator: "מנהל בקבוצה", member: "חבר — כדאי למנות למנהל" };
    const chats = s.chats || [];
    // the bot in ONE group: the relay chooses it by itself (run.choose_the_only_group); in more, the owner chooses
    $("#st-pick-note").textContent = chats.length > 1 ? "הבוט בכמה קבוצות — בחרו את זו שעזריה יענה בה:"
      : chats.length ? "הבוט בקבוצה אחת — היא נבחרת מעצמה תוך רגע, או לוחצים «בחר»:"
      : s.steps.token ? "כשהבוט נוסף לקבוצה היא נבחרת מעצמה, תוך דקה."
        : "אחרי שלבים 1 ו-2 הקבוצה נבחרת מעצמה.";
    $("#st-chats").innerHTML = chats.map((c) =>
      `<div class="row"><div class="grow"><b>${esc(c.title || c.id)}</b><div class="muted">${esc(role[c.status] || "")}` +
      ` <bdi dir="ltr">${esc(c.id)}</bdi></div></div>` +
      `<button class="btn" data-setup-pick="${esc(c.id)}" data-title="${esc(c.title)}">בחר</button></div>`).join("");
  }
  document.addEventListener("click", (ev) => {
    if (!ev.target.closest("#st-close")) return;
    closedSetup = true;
    $("#setup").hidden = true;
  });
  // «בדוק את החיבור»: each link of the chain, ✓ / ⚠ / ✗ in his words (api/test sends one message to the group)
  document.addEventListener("click", async (ev) => {
    const b = ev.target.closest("button[data-test]");
    if (!b) return;
    const out = $("#" + b.dataset.test), was = b.textContent;
    b.disabled = true; b.textContent = "בודק…";
    out.hidden = false; out.innerHTML = '<li class="wait">בודק כל חוליה…</li>';
    try {
      const r = await api("api/test", {});
      out.innerHTML = (r.checks || []).map((c) => `<li class="c${Number(c.level) || 0}">${esc(c.he)}</li>`).join("");
      toast(r.ok ? "החיבור תקין ✓" : "יש מה לתקן — הפירוט ברשימה");
    } catch (e) { out.innerHTML = `<li class="c2">${esc("הבדיקה לא הושלמה: " + e.message)}</li>`; }
    finally { b.disabled = false; b.textContent = was; }
  });
  document.addEventListener("click", (ev) => {
    // a group the bot found is heard through the bot: the choice says so too (the source may still be the default)
    const p = ev.target.closest("button[data-setup-pick]");
    if (p) save({ group: { chat_id: p.dataset.setupPick, title: p.dataset.title || "", source: "bot" } },
      "הקבוצה נשמרה: " + (p.dataset.title || p.dataset.setupPick));
  });
  document.addEventListener("click", (ev) => {
    if (!ev.target.closest("#st-redo")) return;
    redo = !redo;
    $('#setup li[data-step="token"]').classList.toggle("redo", redo);
    ev.target.textContent = redo ? "סגור" : "להחליף טוקן";
    if (redo) $("#tok-in").focus();
  });
  // the card's field and «הגדרה»'s: one way in
  $$("form.tok").forEach((form) => form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const field = $("input", form), token = field.value.trim(), btn = $("button", form);
    field.value = "";                     // never kept on the screen, whatever the answer
    if (!token) return toast("מדביקים כאן את הטוקן ש-BotFather שלח");
    btn.disabled = true;
    try {
      const r = await api("api/bot-token", { token });
      redo = false;
      toast("נשמר ב«סודות»: @" + r.bot + (r.note ? " · " + r.note : ""));
      load();
    } catch (e) { toast("לא נשמר: " + e.message); }
    finally { btn.disabled = false; }
  }));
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
    loadRelease();                               // its own request: a slow GitHub never holds the rest of the screen
    try {
      settings = await api("api/settings"); drawSettings(); drawPeople(lastFeed);   // shown even when the rest fails
      const [st, fd, dk] = await Promise.all([api("api/status"), api("api/feed?n=40"), api("api/desk")]);
      lastFeed = fd.messages || [];
      drawStatus(st); drawSetup(st.setup); drawFeed(lastFeed); drawDesk(dk.open || []); drawPeople(lastFeed);
      lastModels = st.models || []; drawSettings();      // the «מי עונה בקבוצה» list, from the relay's own menu
      drawApply(st.apply);
      // while a step is open the relay looks at the bot every 20 s: a group the bot was just added to shows in seconds
      clearTimeout(setupTimer);
      if (st.setup && st.setup.needed) setupTimer = setTimeout(load, 10000);
    } catch (e) { toast("השירות לא ענה: " + e.message); }
  }
  show(location.pathname.replace(/\/+$/, "").split("/").pop(), false);
  load();
  setInterval(load, 30000);
})();
