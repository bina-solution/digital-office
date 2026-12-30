/* settings-app.js — «הגדרות», the office's one Settings app (DGO-2686, the owner's msg 2170).
 *
 * «יישום הגדרות מאורגן של מערכת ההפעלה (במקום הגדרות מסוף) — במצב פיקסל בסגנון אנדרואיד ובמצב דסקטופ בסגנון מק».
 * ONE model of the office's settings — six sections — drawn two ways from it: Android's Settings on the phone (a list
 * with its search, grouped rows, a page per section), macOS System Settings in a desk window (a side bar and a pane).
 * A desk window too narrow for a side bar (under 640px) is drawn the phone's way. The approved simulation, sent on
 * 12-05: digital-office/sim/settings-app-mock.src.html — the rows, the order and the words are its.
 *
 * NO SECOND COPY OF ANY STATE. Every number and value here is read when the page is drawn, from what owns it: the
 * secrets (connections), the control plane (app-management: the apps, the language), the computers app (the herd),
 * entities, the versions screen (any-concurrency: the follow and its last cycle), and the shell's own tiles and
 * person. Every switch writes THERE: the theme is the quick settings' `do-theme`, the desk's switches are the desk's
 * own `setPref`, the language is the control plane's POST, the power card is power-settings.js on the machine
 * service. What another app owns and edits — a secret, a member, an app's install — is a row that OPENS that app.
 * Never a secret's value: a connection is its title and its state.
 *
 * Mounted by app.js openModule (the `settings` view): BinaSettings.render(el, rest, ctx). The address is the screen:
 * `#/m/settings/<page>`, `#/m/settings/search?q=…`.
 */
(function () {
  "use strict";

  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // the DGO's language (shell-lang.js): the Hebrew where it is used, its English beside it
  const say = (he, en) => (window.t ? window.t(he, en) : he);
  // a counted thing: «מחשב אחד», «3 מחשבים»; "1 computer", "3 computers"
  const many = (n, he1, he, en1, en) => say(n === 1 ? he1 : `${n} ${he}`, `${n} ${n === 1 ? en1 : en}`);
  const nameOf = m => (window.modName ? window.modName(m) : m.name);
  const descOf = m => (window.modDesc ? window.modDesc(m) : m.desc) || "";
  const groupWord = g => (window.groupName ? window.groupName(g) : g);
  // a failure is said in the office's words (bina-said, app.js), never as the engine's text
  const said = st => (typeof binaSaid === "function" ? binaSaid(st) : say("אין תשובה מהשירות", "No answer from the service"));
  const ask = q => (typeof binaAsk === "function" ? binaAsk(q) : Promise.resolve(false));
  const tell = (text, kind) => { if (typeof binaTell === "function") binaTell(text, kind); };

  // ── what is read, and from whom ───────────────────────────────────────────────────────────────────────────────
  // `ms` is how long a reader waits. The versions screen reads git at every office's tip: under load its first
  // answer took more than a minute on the HP (2026-12-10), so its section is drawn at once and filled when it lands.
  const SRC = {
    conns: { url: "/api/connections", ms: 20000 },
    apps: { url: "/a/app-management/api/apps", ms: 20000 },
    herd: { url: "/a/computers/api/herd", ms: 20000, app: "computers" },
    ents: { url: "/a/entities/api/entities", ms: 20000, app: "entities" },
    lang: { url: "/api/language", ms: 15000 },
    office: { url: "/api/office", ms: 15000, no: b => b.installed === null },      // the control plane did not answer the console
    ver: { url: "/api/version", ms: 15000 },
    vers: { url: "/a/any-concurrency/api/versions", ms: 120000, app: "concurrency", no: b => b.ok === false || !(Array.isArray(b.offices) && b.offices.some(o => o && o.here)) },
  };
  const FRESH_MS = 60000;
  const D = {};             // name → {st: "wait" | "ok" | "err", body, said, at}; `body` is the last GOOD answer, whatever came after it

  function load(name, force) {
    const cur = D[name];
    if (cur && (cur.st === "wait" || (!force && Date.now() - cur.at < FRESH_MS))) return;
    const s = SRC[name];
    D[name] = { st: "wait", body: cur && cur.body, at: Date.now() };   // the last answer stays drawn while asked again
    const ac = typeof AbortController === "function" ? new AbortController() : null;
    const timer = setTimeout(() => { if (ac) ac.abort(); }, s.ms);
    fetch(s.url, { signal: ac ? ac.signal : undefined, headers: { Accept: "application/json" } })
      .then(r => r.json().then(b => [r, b], () => [r, null]))
      .then(([r, b]) => {
        const good = r.ok && b && typeof b === "object" && !(s.no && s.no(b));
        D[name] = good ? { st: "ok", body: b, at: Date.now() }
          : { st: "err", body: cur && cur.body, said: said(r.ok ? (b && typeof b === "object" ? 503 : 200) : r.status), at: Date.now() };
        // the versions screen answers its last reading at once and reads again behind it: that reading is asked for too
        if (good && name === "vers" && b.refreshing === true && again < 20) { again++; setTimeout(() => { if (S.el && S.el.isConnected && S.el.querySelector(".st")) load("vers", true); }, 4000); }
        else if (name === "vers") again = 0;
      })
      .catch(() => { D[name] = { st: "err", body: cur && cur.body, said: said(0), at: Date.now() }; })
      .then(() => { clearTimeout(timer); paint(); });
  }
  let again = 0;
  const waits = name => !!(D[name] && D[name].st === "wait");
  const got = name => (D[name] && D[name].body) || null;
  const failed = name => (D[name] && D[name].st === "err" ? D[name].said : "");

  // ── the words the engines do not have in Hebrew ──────────────────────────────────────────────────────────────
  // connections names its four built-in groups in English (connections/app.py GROUPS); the rest are Hebrew already
  const GROUP_HE = () => ({ "Infra & Edge": say("תשתית וכניסה", "Infrastructure and sign-in"), "n8n (automation core)": say("אוטומציות (n8n)", "Automations (n8n)"),
    "Apps & Data": say("יישומים ונתונים", "Apps and data"), "Custom (user-added)": say("שהוספו ידנית", "Added by hand") });
  // a connection's state: healthy and unset are the two it has; anything else is a fault, said as one
  const connState = st => ({ healthy: ["ok", say("פעיל", "Active")], unset: ["wait", say("בלי מפתח", "No key")], missing: ["wait", say("לא הוגדר", "Not set up")],
    needs_action: ["bad", say("צריך פעולה", "Needs you")], degraded: ["bad", say("פועל חלקית", "Works in part")] }[st] || ["bad", say("לא תקין", "Faulty")]);
  const NO_KEY = ["unset", "missing"];
  // the follow's last cycle (scripts/follow.sh LAST_RESULT), said of an update
  const resultOf = st => ({ took: say("הותקן", "updated"), current: say("הכול מעודכן, אין חדש", "up to date, nothing new"), skipped: say("דילג", "skipped"), waiting: say("ממתין", "waiting"),
    blocked: say("נחסם", "blocked"), failed: say("נכשל", "failed"), held: say("הושהה", "on hold") }[st] || st);
  const RESULT_STOPPED = ["blocked", "failed", "held"];
  // `do-theme`, as the quick settings write it: "" lets the device decide
  const THEMES = () => [["light", say("בהיר", "Light")], ["midnight", say("כהה", "Dark")], ["", say("לפי המכשיר", "As the device")]];
  // the colours a DGO may choose for itself (reconcile.py OFFICE_HUES), painted by the palette's [data-office-hue] rules —
  // which name the record's `muted` by the mark's own word, grey
  const DGO_HUES = () => [["olive", say("זית", "Olive")], ["lime", say("צהוב", "Yellow")], ["sky", say("תכלת", "Sky")], ["plum", say("שזיף", "Plum")], ["violet", say("סגול", "Violet")], ["muted", say("אפור", "Grey")],
    ["teal", say("טורקיז", "Teal")], ["sea", say("ים", "Sea")], ["forest", say("יער", "Forest")], ["sage", say("מרווה", "Sage")], ["sand", say("חול", "Sand")], ["honey", say("דבש", "Honey")], ["terracotta", say("טרקוטה", "Terracotta")], ["clay", say("חימר", "Clay")], ["coral", say("אלמוג", "Coral")], ["rose", say("ורד", "Rose")], ["lavender", say("לבנדר", "Lavender")], ["slate", say("צפחה", "Slate")]];
  const HUES = ["olive", "lime", "sky", "plum", "mark", "violet", "grey", "plain", "soft"];
  // words a person types for a setting that the rows spell otherwise
  const SAME = { "גוגל": "google", "גיט": "git", "קלוד": "claude", "טלגרם": "telegram", "ג׳ימייל": "gmail", "גימייל": "gmail",
    "dark": "כהה", "light": "בהיר", "sleep": "שינה", "wifi": "רשת" };

  const when = s => {
    if (!s) return "";
    const d = new Date(String(s).replace(" UTC", "Z").replace(" ", "T"));
    return isNaN(d) ? String(s) : d.toLocaleString(say("he-IL", "en-IL"), { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  };

  // The desk this page is a window of — the one whose switches the «שולחן העבודה» rows turn. Only a desk window has
  // them: the desk's switches are kept per browser, and a phone's browser never shows a desk.
  function desk() {
    try {
      const p = window.parent !== window ? window.parent.BinaDesktop : null;
      if (p && p.isOn && p.isOn() && p.wm) return p;
    } catch (e) { /* another origin frames this page */ }
    return null;
  }

  // ── THE MODEL: six sections and their pages, built from what was read ──────────────────────────────────────
  function model(ctx) {
    const P = {};
    const mods = ctx.modules || [];
    const page = (id, o) => (P[id] = Object.assign({ id, groups: [] }, o));
    const own = id => mods.find(m => m && m.id === id && !m.remote);
    // a row that opens the app that owns the setting — or says that app does not run here
    const opens = (t, s, glyph, id, rest, extra) => {
      const m = own(id);
      return Object.assign({ k: "open", t, s, glyph, app: m ? nameOf(m) : "", href: m ? "#/m/" + id + (rest || "") : "",
        off: m ? "" : notHere }, extra || {});
    };
    // a reading whose app does not run here is not a failure and is not awaited
    const absent = name => !!(SRC[name].app && !own(SRC[name].app));
    const notHere = say("לא פועל בלשכה הזאת", "Not running in this DGO");
    const why = (name, waiting) => (absent(name) ? notHere : failed(name) || waiting || say("טוען…", "Loading…"));
    const waitRow = (name, t) => (absent(name) ? { k: "value", t, v: notHere, s: "" } : failed(name) ? { k: "value", t, v: say("לא נקרא", "Not read"), s: failed(name), bad: true }
      : { k: "value", t, v: say("טוען…", "Loading…"), s: "" });

    // ── חשבונות וישויות ──
    const me = ctx.me || {};
    const name = me.name || say("אורח", "Guest");
    const admin = (me.groups || []).some(g => g === "admins" || g === "authentik-admins");
    const ents = got("ents");
    const entN = ents && Array.isArray(ents.entities) ? ents.entities.length : null;
    let sign = "";
    try { sign = ctx.signout ? new URL(ctx.signout).origin : ""; } catch (e) { sign = ""; }
    const out = ctx.signout
      ? { k: "open", t: say("יציאה", "Sign out"), s: say("מהלשכה, בכל היישומים — הכניסה הבאה תבקש סיסמה", "Of the DGO, in every app. The next sign-in asks for a password"), glyph: "logout", top: true, app: say("יציאה", "Sign out"),
          href: ctx.signout + (ctx.signout.includes("?") ? "&" : "?") + "rd=" + encodeURIComponent(location.origin + "/"), kw: "התנתקות" }
      : { k: "value", t: say("יציאה", "Sign out"), v: ctx.signout === null ? say("בודק…", "Checking…") : say("אין התנתקות מכאן", "No sign-out from here"), s: "", kw: "התנתקות" };
    const acc = own("accounts");
    page("accounts", {
      title: say("חשבונות וישויות", "Accounts and entities"), glyph: "users", hue: "olive", hero: "person",
      sub: ["\u2068" + name + "\u2069", entN != null ? many(entN, "ישות אחת", "ישויות", "entity", "entities") : ""].filter(Boolean).join(" · "),
      lead: say("מי נכנס ללשכה, ומי העסק — במקום אחד.", "Who enters the DGO, and what the business is, in one place."),
      person: { name, initial: name.trim().charAt(0) || "?", role: admin ? say("מנהל/ת הלשכה", "DGO admin") : say("חבר/ת הלשכה", "DGO member"), email: me.email || "" },
      groups: [
        { head: say("החשבון שלך", "Your account"), rows: [
          // the accounts app (DGO-2632): who enters the office — until its tile is compiled here, the row says so
          opens(say("חשבונות", "Accounts"), acc ? descOf(acc) : say("מי נכנס ללשכה: שם המשתמש, הישות שהוא, ההרשאות ודרכי הכניסה", "Who enters the DGO: the user name, the entity, the permissions and the ways to sign in"), "users", "accounts", "",
            { kw: "משתמשים הרשאות כניסה" }),
          sign ? { k: "open", t: say("שם, דוא״ל וסיסמה", "Name, email and password"), s: say("בדף החשבון שבשער הכניסה של הלשכה", "On the account page of the DGO's sign-in"), glyph: "settings", top: true,
            app: say("הגדרות החשבון", "Account settings"), href: sign + "/account", kw: "סיסמה פרופיל אימייל" } : null,
          out,
        ] },
        { head: say("הלשכה", "The DGO"), rows: [
          own("members") && opens(say("חברי הלשכה", "DGO members"), say("מי כאן, מה התפקיד פותח, ומה מחכה", "Who is here, what a role opens, and what waits"), "building", "members", "", { kw: "משתמשים הרשאות" }),
          admin && sign ? { k: "open", t: say("כל החברים", "All members"), s: say("בשער הכניסה — למנהלי הלשכה", "In the sign-in app, for the DGO's admins"), glyph: "shield", top: true,
            app: say("שער הכניסה", "Sign-in"), href: sign + "/members", kw: "authentik sso קבוצות" } : null,
          opens(say("אבטחה", "Security"), say("מי ניגש ולאן פונים", "Who gets in, and what calls out"), "shield", "security", "", { kw: "גישה" }),
        ] },
        { head: say("העסק", "The business"), rows: [
          opens(say("זהות העסק", "Business identity"), say("שם, ח״פ, מי חותם, לוגו, צבעים ובנק", "Name, company number, who signs, logo, colours and bank"), "palette", "digital-assets", "", { kw: "לוגו מותג חפ בנק" }),
          entN != null ? opens(say("ישויות", "Entities"), entN + say(" לקוחות, ספקים, חברות ואנשי קשר", " customers, suppliers, companies and contacts"), "book", "entities", "", { kw: "לקוחות ספקים אנשי קשר", end: String(entN) })
            : Object.assign(waitRow("ents", say("ישויות", "Entities")), { glyph: "book" }),
        ] },
      ],
    });

    // ── חיבורים ומפתחות ──
    const cj = got("conns");
    const rows = cj && Array.isArray(cj.connections) ? cj.connections : null;
    const cgroups = [];
    (rows || []).forEach(r => {
      const g = String(r.group || "");
      let e = cgroups.find(x => x.key === g);
      if (!e) cgroups.push(e = { key: g, name: GROUP_HE()[g] || g, rows: [] });
      e.rows.push(r);
    });
    const okOf = list => list.filter(r => r.status === "healthy").length;
    const okLine = (ok, all) => ok === all ? (all === 1 ? say("פעיל", "Active") : say(`כל ה-${all} פעילים`, `All ${all} active`))
      : ok === 0 ? (all === 1 ? say("עוד לא חובר", "Not connected yet") : say(`${all}, ואף אחד עוד לא חובר`, `${all}, none connected yet`)) : say(`${ok} מתוך ${all} פעילים`, `${ok} of ${all} active`);
    const cOk = rows ? okOf(rows) : 0, cNo = rows ? rows.filter(r => NO_KEY.includes(r.status)).length : 0, cBad = rows ? rows.length - cOk - cNo : 0;
    page("connections", {
      title: say("חיבורים ומפתחות", "Connections and keys"), glyph: "key", hue: "lime", hero: rows ? "meter" : "",
      sub: rows ? [many(rows.length, "חיבור אחד", "חיבורים", "connection", "connections"), many(cOk, "אחד פעיל", "פעילים", "active", "active"), cNo ? many(cNo, "אחד בלי מפתח", "בלי מפתח", "with no key", "with no key") : "", cBad ? many(cBad, "אחד דורש טיפול", "דורשים טיפול", "needs a hand", "need a hand") : ""].filter(Boolean).join(" · ") : why("conns"),
      lead: say("כל מפתח, סיסמה וחשבון שהלשכה עובדת איתם. ערך של סוד לא מוצג כאן לעולם.", "Every key, password and account the DGO works with. A secret's value is never shown here."),
      meter: rows ? { all: rows.length, ok: cOk, no: cNo, bad: cBad } : null,
      groups: [
        // what still waits for a key comes first
        { head: say("לפי תחום", "By area"), rows: rows ? cgroups.map((g, i) => {
          const ok = okOf(g.rows);
          return { k: "nav", t: g.name, ltr: !GROUP_HE()[g.key] && !/[א-ת]/.test(g.name), s: okLine(ok, g.rows.length), to: "conn-" + i,
            glyph: "key", hue: ok === g.rows.length ? "olive" : ok ? "soft" : "lime", end: `${ok}/${g.rows.length}`,
            missing: g.rows.length - ok, all: g.rows.length };
        }).sort((a, b) => b.missing - a.missing || b.all - a.all) : [waitRow("conns", say("החיבורים של הלשכה", "The DGO's connections"))] },
        { head: say("הוספה", "Add"), rows: [
          opens(say("הדבקת סוד חדש", "Paste a new secret"), say("קישור חד-פעמי: פותחים, מדביקים, שומרים — והלשכה ממשיכה לבד", "A one-time link: open, paste, save, and the DGO goes on by itself"), "plus", "connections", "",
            { kw: "סיסמה מפתח api טוקן" }),
        ] },
        { head: say("חשבונות שהלשכה פועלת בהם", "Accounts the DGO works in"), rows: [
          opens(say("חשבונות Git", "Git accounts"), say("המאגרים שהלשכה פועלת בהם, והצהרת המראות", "The repositories the DGO works in, and the declared mirrors"), "copy", "git-accounts", "", { kw: "github גיט" }),
          opens(say("חיבור יישומי AI", "Connect AI apps"), say("קלוד וכל סוכן — יישומים, משימות וקבצים, ופעולות באישור", "Claude and any other: apps, tasks and files, and actions you approve"), "server", "mcp", "", { kw: "mcp קלוד claude סוכן" }),
        ] },
      ],
    });
    cgroups.forEach((g, i) => {
      const ok = okOf(g.rows);
      page("conn-" + i, {
        title: g.name, parent: "connections", glyph: "key", hue: "lime", lead: okLine(ok, g.rows.length) + ".",
        groups: [{ rows: g.rows.map(r => {
          const st = connState(r.status);
          // a title the secrets app has in Hebrew is a sentence; one it has only in English is its name, kept LTR
          return { k: "state", t: say(r.title_he || r.title || r.id, r.title || r.title_he || r.id), ltr: !r.title_he, state: st[0], said: st[1],
            href: own("connections") ? "#/m/connections/" + encodeURIComponent(r.pillar || "") : "", kw: r.id };
        }) }],
      });
    });

    // ── יישומים ──
    const mine = mods.filter(m => m && !m.remote && !m.view);
    const far = mods.filter(m => m && m.remote);
    const groupOf = typeof ctx.groupOf === "function" ? ctx.groupOf : (m => m.group || "");
    const byGroup = (ctx.groups || []).map(g => [g, mine.filter(m => groupOf(m) === g)]).filter(([, l]) => l.length);
    const am = got("apps");
    const counts = am && am.counts;
    page("apps", {
      title: say("יישומים", "Apps"), glyph: "grid", hue: "sky",
      sub: say(`${mine.length} בלשכה הזאת · ${far.length === 1 ? "אחד" : far.length} מהלשכות המקושרות`, `${mine.length} in this DGO · ${far.length} from linked DGOs`),
      lead: far.length ? say(`${mine.length === 1 ? "יישום אחד רץ" : `${mine.length} יישומים רצים`} בלשכה הזאת, ועוד ${far.length === 1 ? "אחד מגיע" : `${far.length} מגיעים`} מהלשכות המקושרות.`, `${mine.length} apps run in this DGO, and ${far.length} more come from linked DGOs.`) : say("היישומים שרצים בלשכה הזאת.", "The apps that run in this DGO."),
      groups: [
        { head: say("לפי הקבוצות של מסך הבית", "By the home screen's groups"), rows: byGroup.map(([g, l], i) => ({
          k: "nav", t: groupWord(g), to: "apps-" + i, glyph: "grid", hue: "sky", end: String(l.length),
          s: l.slice(0, 3).map(nameOf).join(", ") + (l.length > 3 ? say(` ועוד ${l.length - 3}`, ` and ${l.length - 3} more`) : ""),
        })) },
        { head: say("כללי", "General"), rows: [
          opens(say("התקנה והסרה", "Install and remove"), counts ? say(`${counts.running} פועלים מתוך ${counts.total} · פתיחה, הפעלה, כיבוי, התקנה והסרה`, `${counts.running} of ${counts.total} running · open, start, stop, install and remove`)
            : say("פתיחה, הפעלה, כיבוי, התקנה והסרה של כל יישום", "Open, start, stop, install and remove any app"), "grid", "apps", "", { kw: "התקנה הסרה כיבוי הפעלה" }),
          opens(say("התראות", "Notifications"), say("מרכז ההתראות של הלשכה", "The DGO's notification centre"), "bell", "alerts", "", { kw: "הודעות" }),
        ] },
      ],
    });
    byGroup.forEach(([g, l], i) => page("apps-" + i, {
      title: groupWord(g), parent: "apps", glyph: "grid", hue: "sky", lead: many(l.length, "יישום אחד בקבוצה הזאת, בלשכה הזאת.", "יישומים בקבוצה הזאת, בלשכה הזאת.", "app of this group, in this DGO.", "apps of this group, in this DGO."),
      groups: [{ rows: l.map(m => ({ k: "open", t: nameOf(m), s: descOf(m), glyph: m.icon || "app", hue: "soft",
        href: "#/m/" + m.id, app: say("פתיחה", "Open") })) }],
    }));

    // ── מחשבים ורשת ──
    const hj = got("herd");
    const comps = hj && Array.isArray(hj.computers) ? hj.computers : null;
    // whose computer each linked office is: the business's own herd, or a client's (the link's `herd`, app.js ownHerd)
    const linkOf = {};
    far.forEach(m => { const r = m.remote; if (r && typeof r === "object" && r.office && !linkOf[r.office]) linkOf[r.office] = r; });
    const compRow = c => {
      const r = linkOf[c.office] || {};
      const mark = r.mark || {};
      const label = (r.label && say(r.label.he || r.label.en, r.label.en || r.label.he)) || c.label || c.office;
      const reads = [c.gives && c.gives.machine ? say("מדדים", "measures") : "", c.gives && c.gives.security ? say("אבטחה", "Security") : ""].filter(Boolean);
      return c.local
        ? { k: "open", t: say("המחשב הזה", "This computer"), s: say("הלשכה הזאת רצה עליו", "This DGO runs on it"), glyph: "monitor", hue: "mark", href: own("computers") ? "#/m/computers" : "", app: say("מחשבים", "Computers"),
            title: c.office, kw: c.office }
        : { k: "open", t: label, s: reads.length ? say("נקראים מכאן: ", "Read from here: ") + reads.join(say(" ו", " and ")) : say("מקושרת", "Linked"), glyph: mark.animal || "network",
            hue: mark.color || "soft", href: own("computers") ? "#/m/computers" : "", app: say("מחשבים", "Computers"), kw: c.office };
    };
    const herd = comps ? comps.filter(c => c.local || (linkOf[c.office] && linkOf[c.office].herd === true)) : null;
    const clients = comps ? comps.filter(c => !c.local && !(linkOf[c.office] && linkOf[c.office].herd === true)) : null;
    page("computers", {
      title: say("מחשבים ורשת", "Computers and network"), glyph: "monitor", hue: "mark",
      sub: comps ? [many(herd.length, "מחשב אחד", "מחשבים", "computer", "computers"), clients.length ? many(clients.length, "לשכת לקוח אחת", "לשכות לקוחות", "client's DGO", "clients' DGOs") : "", say("חשמל ושינה", "power and sleep")].filter(Boolean).join(" · ") : why("herd"),
      lead: say("המחשבים שהלשכה רצה עליהם, הלשכות שהיא מחוברת אליהן, ומה קורה כשמחשב הולך לישון.", "The computers the DGO runs on, the DGOs it is linked to, and what happens when a computer goes to sleep."),
      groups: [
        { head: say("המחשבים של העסק", "The business's computers"), rows: herd ? herd.map(compRow) : [waitRow("herd", say("המחשבים", "The computers"))] },
        clients && clients.length ? { head: say("לשכות של לקוחות", "Clients' DGOs"), note: say("כל לקוח הוא לשכה משלו — מקושרת מכאן.", "Each client is a DGO of its own, linked from here."), rows: clients.map(compRow) } : null,
        { head: say("המחשב הזה", "This computer"), rows: [
          { k: "nav", t: say("חשמל ושינה", "Power and sleep"), s: say("מה הלשכה עושה כשהמסך ננעל או כשהמכסה נסגר", "What the DGO does when the screen locks or the lid closes"), glyph: "clock", hue: "mark", to: "power", kw: "שינה סוללה מכסה" },
          opens(say("מדדי המחשב", "The computer's measures"), say("מעבד, זיכרון, דיסק ו-Docker", "Processor, memory, disk and Docker"), "activity", "computers", "", { kw: "זיכרון דיסק מעבד" }),
        ] },
        { head: say("רשת", "Network"), rows: [
          opens(say("לשכות מקושרות", "Linked DGOs"), say("לשכות נוספות, קישורים ויישומים שמונחים עליהן", "More DGOs, their links, and the apps placed on them"), "network", "dgo-extend", "", { kw: "קישור הרחבה" }),
          opens(say("נתיבי גישה", "Addresses"), say("הכתובות של הלשכה — פתיחה, סגירה ומצב", "The DGO's addresses: open, close and state"), "link", "office-routes", "", { kw: "כתובת דומיין" }),
        ] },
      ],
    });
    page("power", {
      title: say("חשמל ושינה", "Power and sleep"), parent: "computers", glyph: "clock", hue: "mark",
      lead: say("המחשב הזה מריץ את הלשכה. כשהוא ישן — כל היישומים והסוכנים עוצרים עד שהוא מתעורר.", "This computer runs the DGO. While it sleeps, every app and every task stops until it wakes."),
      groups: [{ rows: [{ k: "power", t: say("חשמל ושינה", "Power and sleep"), kw: "שינה סוללה מכסה חשמל" }] }],
    });

    // ── מראה ──
    const theme = ctx.theme ? ctx.theme.get() : "";
    const lj = got("lang"), oj = got("office");
    const langs = lj && Array.isArray(lj.available) ? lj.available : null;
    const langOf = code => (langs || []).find(l => l.code === code);
    const langName = lj ? ((langOf(lj.active) || {}).label || lj.active) : "";
    const host = desk();
    const prefs = host ? host.wm.prefs() : null;
    const sw = (key, t, s, on, set) => ({ k: "switch", key, t, s, on: !!on, set });
    page("appearance", {
      title: say("מראה", "Appearance"), glyph: "palette", hue: "violet",
      sub: [(THEMES().find(x => x[0] === theme) || THEMES()[2])[1], langName, host ? say("שולחן העבודה", "The desktop") : ""].filter(Boolean).join(" · "),
      lead: say("צבעי הלשכה, השפה שלה, ואיך שולחן העבודה מתנהג במחשב.", "The DGO's colours and language, and how the desktop behaves on a computer."),
      groups: [
        { head: say("ערכת צבעים", "Theme"), rows: [{ k: "theme", t: say("ערכת צבעים", "Theme"), value: theme, kw: "כהה בהיר לילה צבעים" }] },
        { head: say("שפה", "Language"), rows: [langs
          ? { k: "choice", key: "language", page: "language", t: say("שפת הלשכה", "The DGO's language"), s: say("אחת לכל הלשכה — המסכים, הסוכנים וההודעות", "One for the whole DGO: the screens, Azaria and the messages"),
              value: lj.active, options: langs.map(l => [l.code, l.label || l.code]), kw: "language אנגלית עברית",
              set: code => setLanguage(code, lj) }
          : waitRow("lang", say("שפת הלשכה", "The DGO's language"))] },
        { head: say("צבע הלשכה", "The DGO's colour"), note: say("הצבע שמסמן את הלשכה הזאת: במסגרות של מסך הבית, ובלשכות שמקושרות אליה.",
            "The colour that marks this DGO: in the home screen's rings, and in the DGOs linked to it."),
          rows: [oj ? { k: "hues", t: say("צבע הלשכה", "The DGO's colour"), value: String((oj.office || {}).hue || ""), kw: "צבע לשכה color colour" }
            : waitRow("office", say("צבע הלשכה", "The DGO's colour"))] },
        { head: say("מסך הבית", "Home screen"), rows: [
          sw("rings", say("מסגרת בצבע המחשב", "A ring in the computer's colour"),
            say("סביב כל יישום, בצבע המחשב שהוא רץ עליו. יישום שרץ על כמה מחשבים מקבל טבעת מחולקת.",
              "Around every app, in the colour of the computer it runs on. An app on several computers gets a divided ring."),
            ctx.rings && ctx.rings.get(), v => ctx.rings && ctx.rings.set(v)),
        ] },
        host ? { head: say("שולחן העבודה", "The desktop"), note: say("במחשב כל יישום נפתח בחלון משלו; חלון שנגרר אל אחד הצדדים מתכווץ ונשאר חי.", "On a computer every app opens in its own window; a window dragged to a side shrinks and stays live."), rows: [
          sw("grid", say("רקע רשת מתיחה", "Stretch-grid background"), say("הרשת נדחסת בצדדים באותה עקומה שמכווצת את החלונות", "The grid tightens at the sides along the curve that shrinks the windows"), prefs.bg === "grid",
            v => host.setPref("bg", v ? "grid" : "wallpaper")),
          sw("pill", say("תפריט עליון ממורכז", "Centred top menu"), say("התפריט נמשך אל אזור המיקוד", "The menu follows the focus area"), prefs.pill, v => host.setPref("pill", v)),
          sw("rails", say("מסילות אור בזמן גרירה", "Light rails while dragging"), "", prefs.rails, v => host.setPref("rails", v)),
          sw("morph", say("כיפוף חלונות בצדדים", "Bend windows at the sides"), say("ניסוי: הטקסט בחלון המכופף קשה לקריאה", "An experiment: text in a bent window is hard to read"),
            prefs.morph, v => host.setPref("morph", v)),
          sw("history", say("היסטוריית עבודה", "Work history"), say("נשמרת בדפדפן הזה בלבד ל-30 יום, בלי תוכן: זמן, גלילה ומספר פעולות", "Kept in this browser only, for 30 days, with no content: time, scrolling and the number of actions"),
            prefs.history !== false, v => host.setPref("history", v)),
          { k: "choice", key: "live", t: say("חלונות פעילים בו-זמנית", "Windows live at once"), s: say("חלונות ותיקים יותר נכנסים למנוחה עד שנוגעים בהם", "Older windows rest until they are touched"),
            value: String(prefs.live), options: [6, 10, 14, 20].map(n => [String(n), String(n)]), set: v => host.setPref("live", Number(v)) },
          { k: "act", t: say("איפוס סידור החלונות", "Reset the window layout"), s: say("כל החלונות נסגרים, והחלון הזה נפתח שוב", "Every window closes, and this one opens again"), glyph: "refresh", label: say("איפוס…", "Reset…"),
            run: () => resetDesk(host) },
        ] } : null,
        { head: say("תצוגה", "Layout"), rows: [{ k: "value", t: say("פיקסל או שולחן עבודה", "Phone or desktop"), v: say("לפי רוחב המסך", "By the screen's width"),
          s: say("בטלפון — המסך של פיקסל; ממסך ברוחב 1024 ומעלה — שולחן העבודה", "On a phone, the phone's home; from 1024 wide, the desktop") }] },
      ],
    });
    if (langs) page("language", {
      title: say("שפת הלשכה", "The DGO's language"), parent: "appearance", glyph: "palette", hue: "violet",
      lead: say("אחת לכל הלשכה — המסכים, הסוכנים וההודעות.", "One for the whole DGO: the screens, Azaria and the messages."),
      groups: [{ rows: langs.map(l => ({ k: "radio", t: l.label || l.code, s: l.label_en && l.label_en !== l.label ? l.label_en : "",
        on: l.code === lj.active, run: () => { if (l.code !== lj.active) setLanguage(l.code, lj); } })) }],
    });

    // ── עדכונים וגיבוי ──
    const vj = got("ver");
    const V = got("vers");
    const here = V && Array.isArray(V.offices) ? V.offices.find(o => o.here) : null;
    const fs = (V && V.follow_state) || {};
    const behind = here ? here.behind : -1;
    const stopped = RESULT_STOPPED.includes(fs.last_result);
    page("updates", {
      title: say("עדכונים וגיבוי", "Updates and backup"), glyph: "refresh", hue: "grey", hero: "update",
      badge: behind > 0 ? 1 : 0,
      sub: V ? [vj && vj.version && vj.version !== "dev" ? vj.version : "", V.follow ? say("עוקבת אחרי ", "Follows ") + V.follow : "",
        behind > 0 ? say("עדכון ממתין", "an update waits") : behind === 0 ? say("מעודכנת", "up to date") : ""].filter(Boolean).join(" · ") : why("vers", say("בודק אם יש עדכון…", "Checking for an update…")),
      upd: { st: absent("vers") ? "none" : waits("vers") && (!V || S.asked) ? "wait" : failed("vers") ? "err" : V ? "ok" : "wait", said: failed("vers"), follow: V && V.follow, behind,
        batches: here ? here.batches_behind : -1, result: fs.last_result || "", at: fs.last_at || "", detail: fs.last_detail || "", stopped },
      groups: [
        { head: say("איך הלשכה מתעדכנת", "How the DGO updates"), rows: V ? [
          { k: "value", t: say("עוקבת אחרי", "Follows"), v: V.follow || say("לא עוקבת", "Follows nothing"), ltr: !!V.follow, s: say("הלשכה לוקחת לבד כל מנה שעברה את הבדיקות", "The DGO takes by itself every batch that passed its checks") },
          { k: "value", t: say("הענף של הלשכה", "The DGO's branch"), v: V.here || "—", ltr: true },
          { k: "value", t: say("הסבב האחרון", "The last round"), v: fs.last_result ? resultOf(fs.last_result) : say("עוד לא רץ", "Has not run yet"),
            s: when(fs.last_at), bad: stopped, title: fs.last_detail || "", kw: "סבב עדכון" },
          opens(say("גרסאות", "Versions"), say("איזו מנה כל לשכה מחזיקה, ומה הקו פרסם", "Which batch each DGO holds, and what the line published"), "copy", "concurrency", "/versions", { kw: "מנות גרסה קו" }),
        ] : [waitRow("vers", say("המעקב אחרי הגרסה", "Following the version"))] },
        { head: say("גיבוי", "Backup"), rows: [opens(say("גיבוי ושחזור", "Backup and restore"), say("סיכום הנתונים, גיבוי ושחזור", "The data at a glance, backup and restore"), "database", "data-management", "", { kw: "שחזור גיבוי" })] },
        { head: say("אודות הלשכה", "About the DGO"), rows: [
          { k: "value", t: say("הלשכה", "The DGO"), v: (here && here.name) || "—", s: here && here.holds ? say("מחזיקה את ", "Holds ") + here.holds : "" },
          { k: "value", t: say("גרסה", "Version"), v: vj ? (vj.version === "dev" ? say("פיתוח (בלי מספר)", "Development (no number)") : vj.version) : failed("ver") || say("טוען…", "Loading…"), ltr: !!(vj && vj.version !== "dev") },
          { k: "value", t: say("כתובת", "Address"), v: location.host, ltr: true },
        ] },
      ],
    });

    // drop the rows a section does not have here, and give each row its id
    Object.values(P).forEach(p => {
      p.groups = p.groups.filter(Boolean).map(g => Object.assign(g, { rows: g.rows.filter(Boolean) })).filter(g => g.rows.length);
      p.groups.forEach((g, gi) => g.rows.forEach((r, ri) => (r.rid = `${p.id}.${gi}.${ri}`)));
    });
    return P;
  }
  const ORDER = [["accounts", "connections"], ["apps", "computers"], ["appearance", "updates"]];
  // the Mac keeps the account above its list, as its own row, and lists the rest
  const DESK_ORDER = [["connections", "apps", "computers"], ["appearance", "updates"]];
  const SECTIONS = ORDER.flat();

  // ── the writes this app makes itself ─────────────────────────────────────────────────────────────────────────
  // The office's language is the control plane's (app.py /api/language → app-management → reconcile.py lang and the
  // render). It changes every screen and agent, so it is asked first, with the facts, and the question stays up — busy —
  // until the plane answers: its own worst case is 210 s, the same the console's door waits.
  function setLanguage(code, lj) {
    const from = (lj.available || []).find(l => l.code === lj.active) || {};
    const to = (lj.available || []).find(l => l.code === code) || {};
    const toHe = (/^[א-ת]/.test(to.label || "") ? "" : "־") + (to.label || code);
    ask({
      title: say(`להעביר את הלשכה ל${toHe}?`, `Switch the DGO to ${to.label_en || to.label || code}?`),
      body: say("השפה אחת לכל הלשכה — כל המסכים, הסוכנים וההודעות עוברים אליה. הלשכה נבנית מחדש בשפה החדשה, וזה לוקח עד כמה דקות.", "One language for the whole DGO: every screen, Azaria and the messages move to it. The DGO is built again in the new language, which takes up to a few minutes."),
      facts: [[say("עכשיו", "Now"), from.label || lj.active], [say("אחרי", "After"), to.label || code]],
      ok: say("העברה", "Switch"),
      run: async () => {
        const r = await fetch("/api/language", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lang: code }) })
          .catch(() => null);
        if (!r || !r.ok) throw new Error(said(r ? r.status : 0));
      },
    }).then(done => {
      if (!done) return;
      tell(say(`הלשכה עברה ל${toHe}`, `The DGO now speaks ${to.label_en || to.label || code}`), "ok");
      // the whole shell is drawn in a language: it is loaded again, the desk around this window too
      setTimeout(() => { try { (window.top || window).location.reload(); } catch (e) { location.reload(); } }, 1200);
    });
  }
  // The DGO's colour is one field of its record, and the control plane is its one writer (app-management PUT /api/office);
  // the row shows the choice at once and the record's own answer after it.
  let hueTurn = Promise.resolve(), hueLast = 0;            // one write at a time, and the last press is the one that stands
  function setHue(hue) {
    const was = got("office");
    if (!was || String((was.office || {}).hue || "") === hue) return;
    const mine = ++hueLast;
    const put = record => { D.office = { st: "ok", body: Object.assign({}, was, { office: record }), at: Date.now() }; };
    put(Object.assign({}, was.office, { hue }));
    draw("");
    hueTurn = hueTurn.then(async () => {
      if (mine !== hueLast) return;
      const r = await fetch("/a/app-management/api/office", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ hue }) }).catch(() => null);
      const b = r && r.ok ? await r.json().catch(() => null) : null;
      if (mine !== hueLast) return;
      if (r && r.ok) { if (b && b.office) put(b.office); if (S.ctx.rings) S.ctx.rings.own(hue); }
      else { delete D.office; load("office"); tell(said(r ? r.status : 0), "bad"); }      // refused: what stands is read again
      draw("");
    });
  }
  function resetDesk(host) {
    const n = host.wm.wins().length;
    ask({ title: say("לאפס את סידור החלונות?", "Reset the window layout?"), body: say("כל החלונות שעל שולחן העבודה נסגרים, וההגדרות נפתחות שוב במקומן.", "Every window on the desktop closes, and Settings opens again in its place."),
      facts: [[say("חלונות פתוחים", "Open windows"), String(n)]], ok: say("איפוס", "Reset"), danger: true })
      .then(yes => { if (yes) host.reset(); });
  }

  // ── search: every row of every page, by its words ───────────────────────────────────────────────────────────
  const norm = s => String(s || "").toLowerCase().replace(/[֑-ׇ]/g, "").replace(/["״׳']/g, "");
  function search(P, q) {
    const words = norm(q).split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    const has = (hay, w) => hay.includes(w) || !!(SAME[w] && hay.includes(SAME[w]));
    const out = [];
    Object.values(P).forEach(p => p.groups.forEach(g => g.rows.forEach(r => {
      const hay = norm([r.t, r.s, r.v, r.kw, r.app, g.head, p.title].join(" "));
      if (words.every(w => has(hay, w))) out.push({ p, r });
    })));
    SECTIONS.forEach(id => { const p = P[id]; if (words.every(w => has(norm(p.title + " " + p.sub), w))) out.unshift({ p, r: null }); });
    return out.slice(0, 40);
  }
  const sectionOf = (P, id) => { let p = P[id]; while (p && p.parent) p = P[p.parent]; return p; };
  const crumb = (P, p) => { const s = sectionOf(P, p.id); return s === p ? p.title : `${s.title} › ${p.title}`; };
  const depth = (P, id) => (id === "home" ? 0 : id === "search" ? 1 : P[id] && P[id].parent ? 2 : 1);

  // ── the state of the one mounted view ────────────────────────────────────────────────────────────────────────
  const S = { el: null, ctx: null, P: null, cur: "", q: "", lastDesk: "accounts", mac: false, flash: "", trail: [], want: "", swap: false, asked: false, prev: "" };

  // Pixel at a phone's width — and in a desk window too narrow for a side bar; Mac in a desk window.
  const inDesk = () => document.documentElement.classList.contains("in-desk");
  const isMac = () => inDesk() && window.innerWidth >= 640;

  function parse(rest) {
    let r = String(rest || "").replace(/^\/+/, "");
    let q = "";
    const qi = r.indexOf("?");
    if (qi >= 0) {
      const m = /(?:^|&)q=([^&]*)/.exec(r.slice(qi + 1));
      try { q = m ? decodeURIComponent(m[1].replace(/\+/g, " ")) : ""; } catch (e) { q = m ? m[1] : ""; }
      r = r.slice(0, qi);
    }
    try { r = decodeURIComponent(r.split("/")[0]); } catch (e) { r = r.split("/")[0]; }
    return { page: r, q };
  }
  const hashOf = (page, q) => "#/m/settings" + (page && page !== "home" ? "/" + encodeURIComponent(page) : "") +
    (page === "search" && q ? "?q=" + encodeURIComponent(q) : "");

  // A step is the shell's own navigation — the address, which route() turns back into render() — so the phone's back,
  // a reload and a copied link all land where the person is. In a desk window it REPLACES the address: every frame of the
  // desk shares the page's one back list, and a step left there would take another window's place in it.
  function go(page, replace) {
    const h = hashOf(page, S.q);
    if (location.hash === h) return;
    if (replace || inDesk()) { S.swap = true; location.replace(h); } else location.hash = h;
  }
  // `S.trail` is the pages of this visit, kept by render(): it follows the phone's own back too, so the arrow is never a
  // step behind it — and with nothing under this page the arrow goes to the page's parent, never out of the app.
  function back() {
    const p = S.P[S.cur];
    if (!inDesk() && S.trail.length > 1) return history.back();
    go(S.cur === "search" ? (S.mac ? S.lastDesk : "home") : (p && p.parent) || "home", true);
  }

  // ── PIXEL — Android's Settings ───────────────────────────────────────────────────────────────────────────────
  const G = (name, cls) => {
    const svg = S.ctx && S.ctx.icon ? S.ctx.icon(name) : "";
    return cls ? svg.replace('class="ic-svg"', `class="ic-svg ${cls}"`) : svg;
  };
  const IC = (glyph, hue) => `<span class="st-ic" ${HUES.includes(hue) ? `data-hue="${hue}"` : DGO_HUES().some(h => h[0] === hue) ? `data-office-hue="${hue}"` : `data-hue="soft"`}>${G(glyph)}</span>`;
  const n = x => `<span class="num">${esc(x)}</span>`;
  const chip = r => r.k === "state" ? `<span class="st-chip ${r.state}">${esc(r.said)}</span>` : "";
  const tx = (t, ltr) => ltr ? `<span class="ltr">${esc(t)}</span>` : esc(t);

  const select = r => `<select class="st-msel" data-rid="${r.rid}" aria-label="${esc(r.t)}">${r.options.map(o => `<option value="${esc(o[0])}"${String(r.value) === String(o[0]) ? " selected" : ""}>${esc(o[1])}</option>`).join("")}</select>`;
  function pxRow(r) {
    const lead = r.glyph ? IC(r.glyph, r.hue) : "";
    let end = "";
    if (r.k === "switch") end = `<span class="st-sw${r.on ? " on" : ""}" aria-hidden="true"></span>`;
    else if (r.k === "radio") end = `<span class="st-radio${r.on ? " on" : ""}" aria-hidden="true"></span>`;
    else if (r.k === "state") end = chip(r);
    else if (r.k === "open") end = (r.off ? `<span class="st-chip off">${esc(r.off)}</span>` : (r.chip ? `<span class="st-chip here">${esc(r.chip)}</span>` : "")) +
      (r.href ? G(r.top ? "external" : "chevron", r.top ? "" : "rot-fwd") : "");
    else if (r.end) end = n(r.end);
    const sub = r.k === "value" ? `<span class="st-s${r.bad ? " bad" : ""}">${tx(r.v, r.ltr)}</span>` + (r.s ? `<span class="st-s wrap">${esc(r.s)}</span>` : "")
      : r.k === "choice" ? `<span class="st-s">${esc((r.options.find(o => o[0] === r.value) || [, r.value])[1])}</span>` + (r.s ? `<span class="st-s wrap">${esc(r.s)}</span>` : "")
      : r.s ? `<span class="st-s wrap">${esc(r.s)}</span>` : "";
    const inner = `${lead}<span class="st-tx"><span class="st-t">${tx(r.t, r.ltr)}</span>${sub}</span>` + (end ? `<span class="st-end">${end}</span>` : "");
    const title = r.title ? ` title="${esc(r.title)}"` : "";
    if ((r.k === "open" || r.k === "state") && r.href) {
      return `<a class="st-row" data-rid="${r.rid}" href="${esc(r.href)}"${r.top ? ' target="_top"' : ""}${title}>${inner}</a>`;
    }
    if (r.k === "switch") return `<button class="st-row" type="button" role="switch" aria-checked="${r.on}" data-rid="${r.rid}">${inner}</button>`;
    if (r.k === "radio") return `<button class="st-row" type="button" role="radio" aria-checked="${!!r.on}" data-rid="${r.rid}">${inner}</button>`;
    if (r.k === "nav") return `<button class="st-row" type="button" data-to="${esc(r.to)}">${inner}</button>`;
    if (r.k === "choice" && r.page) return `<button class="st-row" type="button" data-to="${esc(r.page)}" data-rid="${r.rid}">${inner}</button>`;
    if (r.k === "choice") return `<div class="st-row">${inner}<span class="st-end">${select(r)}</span></div>`;
    if (r.k === "act") return `<button class="st-row" type="button" data-rid="${r.rid}" title="${esc(r.s || r.t)}">${inner}</button>`;
    return `<div class="st-row${r.off ? " off" : ""}" data-rid="${r.rid}"${title}>${inner}</div>`;
  }
  function themes(value) {
    const lines = "<i></i><i></i><i></i><i></i>";
    const pic = v => v === "light" ? `<span class="l">${lines}</span>` : v === "midnight" ? `<span class="d">${lines}</span>`
      : `<span class="l">${lines}</span><span class="d auto">${lines}</span>`;
    return `<div class="st-themes" role="radiogroup" aria-label="${say("ערכת צבעים", "Theme")}">` + THEMES().map(([v, label]) =>
      `<button type="button" role="radio" data-theme-pick="${v}" aria-checked="${value === v}"><span class="st-thumb">${pic(v)}</span><span>${label}</span></button>`).join("") + `</div>`;
  }
  function hues(value) {
    return `<div class="st-hues" role="radiogroup" aria-label="${say("צבע הלשכה", "The DGO's colour")}">` + DGO_HUES().map(([v, label]) =>
      `<button type="button" role="radio" data-hue-pick="${v}" data-office-hue="${v === "muted" ? "grey" : v}" aria-checked="${value === v}" aria-label="${label}" title="${label}">${G("check")}</button>`).join("") + `</div>`;
  }
  function groupsOf(p, drawRow, boxClass, headClass, noteClass) {
    return p.groups.map(g => (g.head ? `<div class="${headClass}">${esc(g.head)}</div>` : "") +
      (g.note ? `<div class="${noteClass}">${esc(g.note)}</div>` : "") +
      (g.rows[0].k === "theme" ? themes(g.rows[0].value)
        : g.rows[0].k === "hues" ? hues(g.rows[0].value)
        : g.rows[0].k === "power" ? `<div class="st-power" data-power></div>`
        : `<div class="${boxClass}">${g.rows.map(drawRow).join("")}</div>`)).join("");
  }
  function hero(p, mac) {
    if (p.hero === "person") {
      const w = p.person;
      return mac
        ? `<div class="st-head"><span class="st-av big">${esc(w.initial)}</span><h3>${esc(w.name)}</h3><p>${esc(w.role)} · ${say("נכנס/ת דרך הכניסה האחת של הלשכה", "Signed in through the DGO's one sign-in")}</p></div>`
        : `<div class="st-hero person"><span class="st-av big" title="${esc(w.email)}">${esc(w.initial)}</span><div class="big">${esc(w.name)}</div><div class="sub">${esc(w.role)} · ${say("נכנס/ת דרך הכניסה האחת של הלשכה", "Signed in through the DGO's one sign-in")}</div></div>`;
    }
    if (p.hero === "meter" && p.meter) {
      const m = p.meter;
      const body = `<div class="st-meter" role="img" aria-label="${say(`${m.ok} פעילים מתוך ${m.all}`, `${m.ok} active of ${m.all}`)}"><i style="flex:${m.ok}"></i><b style="flex:${m.all - m.ok}"></b></div>` +
        `<div class="st-legend"><span>${n(m.ok)} ${say("פעילים", "active")}</span><span>${n(m.no)} ${say("בלי מפתח", "with no key")}</span>${m.bad ? `<span>${n(m.bad)} ${say("דורשים טיפול", "need a hand")}</span>` : ""}</div>`;
      return mac ? `<div class="st-head">${IC(p.glyph, p.hue)}<h3>${n(m.all)} ${say("חיבורים", "connections")}</h3><p>${esc(p.lead)}</p>${body}</div>`
        : `<div class="st-hero"><div class="big">${n(m.all)} ${say("חיבורים", "connections")}</div>${body}</div>`;
    }
    if (p.hero === "update") {
      const u = p.upd;
      let title, line, why = "", ring = "refresh", tone = "";
      if (u.st === "wait") { title = say("בודק אם יש עדכון…", "Checking for an update…"); line = say("קורא את הקו ואת הסבב האחרון.", "Reading the line and the last round."); tone = "spin"; }
      else if (u.st === "none") { title = say("המעקב לא פועל בלשכה הזאת", "Following does not run in this DGO"); line = say("הוא של היישום «כל מקביל».", "It belongs to the app any-concurrency."); }
      else if (u.st === "err") { title = say("המעקב לא נקרא", "The follow was not read"); line = u.said; tone = "bad"; }
      else if (u.behind > 0) {
        title = say("יש עדכון שממתין", "An update waits");
        line = say(`${u.follow || "הקו"} מקדים את הלשכה ${u.behind === 1 ? "בשינוי אחד" : `ב-${u.behind} שינויים`}`, `${u.follow || "The line"} is ${u.behind} ${u.behind === 1 ? "change" : "changes"} ahead of the DGO`) + (u.batches > 1 ? say(` (${u.batches} מנות).`, ` (${u.batches} batches).`) : ".");
      } else if (u.behind === 0) { title = say("הלשכה מעודכנת", "The DGO is up to date"); line = say(`מחזיקה את מה ש${u.follow || say("הקו", "the line")} פרסם.`, `It holds what ${u.follow || "the line"} published.`); ring = "check"; tone = "ok"; }
      else { title = say("הלשכה מחוץ לקו", "The DGO is off the line"); line = say("הענף של הלשכה לא נמצא על הקו שהיא עוקבת אחריו.", "The DGO's branch is not on the line it follows."); tone = "bad"; }
      if (u.st === "ok" && u.stopped) {
        why = `${G("alert")}<span title="${esc(u.detail)}">${say("הסבב האחרון", "The last round")}${u.at ? ", " + esc(when(u.at)) : ""}: ${esc(resultOf(u.result))}.</span>`;
      }
      const btn = `<button type="button" class="${mac ? "st-mbtn pri" : "st-pill-btn"}" data-check title="${say("קורא שוב את הקו ואת הסבב האחרון", "Read the line and the last round again")}"${u.st === "wait" ? " disabled" : ""}>${u.st === "wait" ? say("בודק…", "Checking…") : say("לבדוק עכשיו", "Check now")}</button>`;
      return mac
        ? `<div class="st-head">${IC(ring, "grey")}<h3>${esc(title)}</h3><p>${esc(line)}</p>${why ? `<div class="st-why">${why}</div>` : ""}${btn}</div>`
        : `<div class="st-hero upd ${tone}"><div class="st-ring">${G(ring)}</div><div class="big">${esc(title)}</div><div class="sub">${esc(line)}</div>` +
          (why ? `<div class="st-why">${why}</div>` : "") + btn + `</div>`;
    }
    return "";
  }
  function tip(P) {
    const u = P.updates.upd;
    if (u.st !== "ok" || !u.stopped || S.tipGone) return "";
    return `<div class="st-tip"><div class="t">${G("alert")}${say("העדכון האחרון", "The last update:")} ${esc(resultOf(u.result))}</div>` +
      `<p>${say(`הסבב${u.at ? " של " + esc(when(u.at)) : ""} עצר`, `The round${u.at ? " of " + esc(when(u.at)) : ""} stopped`)}${u.behind > 0 ? say(`, ו־${esc(u.follow || "הקו")} מקדים את הלשכה ${u.behind === 1 ? "בשינוי אחד" : `ב-${u.behind} שינויים`}`, `, and ${esc(u.follow || "the line")} is ${u.behind} ${u.behind === 1 ? "change" : "changes"} ahead`) : ""}.</p>` +
      `<div class="acts"><button type="button" data-tip-later>${say("לא עכשיו", "Not now")}</button><button type="button" data-to="updates">${say("פרטים", "Details")}</button></div></div>`;
  }
  function pxPage(P, id) {
    const me = P.accounts.person;
    if (id === "home") {
      const list = ORDER.map(grp => `<div class="st-group">${grp.map(sid => {
        const p = P[sid];
        return `<button class="st-row" type="button" data-to="${sid}">${IC(p.glyph, p.hue)}<span class="st-tx"><span class="st-t">${esc(p.title)}</span><span class="st-s">${esc(p.sub)}</span></span>` +
          (p.badge ? `<span class="st-end"><span class="st-badge num">${p.badge}</span></span>` : "") + `</button>`;
      }).join("")}</div>`).join("");
      return `<h1 class="st-h1">${say("הגדרות", "Settings")}</h1><div class="st-search"><button type="button" class="st-sfield" data-to="search">${G("search")}<span>${say("חיפוש בהגדרות", "Search settings")}</span></button>` +
        `<button type="button" class="st-av" data-to="accounts" title="${esc(me.name)} · ${say("חשבונות וישויות", "Accounts and entities")}">${esc(me.initial)}</button></div>` + tip(P) + list;
    }
    if (id === "search") {
      return `<div class="st-bar"><button type="button" class="st-back" data-back aria-label="${say("חזרה", "Back")}">${G("back")}</button>` +
        `<input class="st-q" id="st-q" value="${esc(S.q)}" placeholder="${say("חיפוש בהגדרות", "Search settings")}" autocomplete="off" enterkeyhint="search" aria-label="${say("חיפוש בהגדרות", "Search settings")}"></div>` +
        `<div class="st-results">${pxResults(P)}</div>`;
    }
    const p = P[id];
    // the set's «back» is drawn pointing right: in Hebrew that IS back, so it is not mirrored
    return `<div class="st-bar"><button type="button" class="st-back" data-back aria-label="${say("חזרה", "Back")}">${G("back")}</button><span class="st-bt">${esc(p.title)}</span></div>` +
      `<h1 class="st-title">${esc(p.title)}</h1>` + (p.lead && p.hero !== "person" && p.hero !== "meter" ? `<p class="st-lead">${esc(p.lead)}</p>` : "") +
      hero(p, false) + groupsOf(p, pxRow, "st-group", "st-gh", "st-gnote");
  }
  function pxResults(P) {
    if (!S.q.trim()) return `<p class="st-foot">${say("אפשר לחפש כל הגדרה: «כהה», «גוגל», «שינה», «סיסמה»…", "Any setting can be searched: “dark”, “google”, “sleep”, “password”…")}</p>`;
    const res = search(P, S.q);
    if (!res.length) return `<p class="st-foot">${say("אין הגדרה כזאת.", "There is no such setting.")}</p>`;
    return `<div class="st-group">${res.map(({ p, r }) => {
      const s = sectionOf(P, p.id);
      return r ? `<button class="st-row" type="button" data-jump="${p.id}" data-flash="${r.rid}">${IC(s.glyph, s.hue)}<span class="st-tx"><span class="st-t">${tx(r.t, r.ltr)}</span><span class="st-s">${esc(crumb(P, p))}</span></span></button>`
        : `<button class="st-row" type="button" data-jump="${p.id}">${IC(p.glyph, p.hue)}<span class="st-tx"><span class="st-t">${esc(p.title)}</span><span class="st-s">${esc(p.sub)}</span></span></button>`;
    }).join("")}</div>`;
  }

  // ── MAC — System Settings ────────────────────────────────────────────────────────────────────────────────────
  function macRow(r) {
    const lead = r.glyph ? IC(r.glyph, r.hue) : "";
    const t = `<span class="tx"><span class="t">${tx(r.t, r.ltr)}</span>${r.s ? `<span class="s">${esc(r.s)}</span>` : ""}</span>`;
    let end = "", tag = "div", attrs = "";
    if (r.k === "switch") { tag = "button"; attrs = ` type="button" role="switch" aria-checked="${r.on}"`; end = `<span class="st-msw${r.on ? " on" : ""}" aria-hidden="true"></span>`; }
    else if (r.k === "radio") { tag = "button"; attrs = ` type="button" role="radio" aria-checked="${!!r.on}"`; end = `<span class="st-radio${r.on ? " on" : ""}" aria-hidden="true"></span>`; }
    else if (r.k === "state") { end = chip(r); if (r.href) { tag = "a"; attrs = ` href="${esc(r.href)}"`; } }
    else if (r.k === "value") end = `<span class="val${r.ltr ? " ltr" : ""}${r.bad ? " bad" : ""}">${esc(r.v)}</span>`;
    else if (r.k === "choice") end = select(r);
    else if (r.k === "act") end = `<button type="button" class="st-mbtn" data-rid="${r.rid}" title="${esc(r.s || r.t)}">${esc(r.label || r.t)}</button>`;
    else if (r.k === "open") {
      end = (r.off ? `<span class="st-chip off">${esc(r.off)}</span>` : (r.chip ? `<span class="st-chip here">${esc(r.chip)}</span>` : "") + (r.app ? `<span class="val">${esc(r.app)}</span>` : "")) +
        (r.href ? G(r.top ? "external" : "chevron", r.top ? "" : "rot-fwd") : "");
      if (r.href) { tag = "a"; attrs = ` href="${esc(r.href)}"${r.top ? ' target="_top"' : ""}`; }
    } else if (r.k === "nav") { tag = "button"; attrs = ` type="button" data-to="${esc(r.to)}"`; end = (r.end ? `<span class="val num">${esc(r.end)}</span>` : "") + G("chevron", "rot-fwd"); }
    const title = r.title ? ` title="${esc(r.title)}"` : "";
    const rid = r.k === "choice" || r.k === "act" ? "" : ` data-rid="${r.rid}"`;
    return `<${tag} class="st-mrow${r.off ? " off" : ""}"${rid}${attrs}${title}>${lead}${t}<span class="end">${end}</span></${tag}>`;
  }
  function macPane(P, id) {
    if (id === "search") {
      const res = search(P, S.q);
      if (!res.length) return `<div class="st-empty">${say(`אין תוצאות ל«${esc(S.q)}»`, `No results for “${esc(S.q)}”`)}</div>`;
      const by = new Map();
      res.forEach(x => { const s = sectionOf(P, x.p.id); if (!by.has(s)) by.set(s, []); by.get(s).push(x); });
      return [...by].map(([s, xs]) => `<div class="st-mgh">${esc(s.title)}</div><div class="st-box">${xs.map(({ p, r }) =>
        `<button type="button" class="st-mrow" data-jump="${p.id}"${r ? ` data-flash="${r.rid}"` : ""}>${IC(s.glyph, s.hue)}<span class="tx"><span class="t">${r ? tx(r.t, r.ltr) : esc(p.title)}</span><span class="s">${esc(r ? crumb(P, p) : p.sub)}</span></span></button>`).join("")}</div>`).join("");
    }
    const p = P[id];
    const head = p.hero ? hero(p, true) : p.parent ? "" : `<div class="st-head">${IC(p.glyph, p.hue)}<h3>${esc(p.title)}</h3><p>${esc(p.lead || "")}</p></div>`;
    return head + (p.parent && p.lead ? `<p class="st-mgnote first">${esc(p.lead)}</p>` : "") +
      groupsOf(p, macRow, "st-box", "st-mgh", "st-mgnote");
  }
  function macSide(P, sec) {
    const me = P.accounts.person;
    const item = sid => {
      const p = P[sid];
      return `<button type="button" class="st-item${sec === p ? " on" : ""}" data-to="${sid}"${sec === p ? ' aria-current="page"' : ""}>${IC(p.glyph, p.hue)}<span>${esc(p.title)}</span>` +
        (p.badge ? `<span class="st-badge num">${p.badge}</span>` : "") + `</button>`;
    };
    return `<aside class="st-side"><label class="st-msearch">${G("search")}<input id="st-mq" placeholder="${say("חיפוש", "Search")}" value="${esc(S.cur === "search" ? S.q : "")}" autocomplete="off" aria-label="${say("חיפוש בהגדרות", "Search settings")}"></label>` +
      `<button type="button" class="st-acct${sec === P.accounts ? " on" : ""}" data-to="accounts"><span class="st-av">${esc(me.initial)}</span><span class="who"><b>${esc(me.name)}</b><small>${say("חשבונות וישויות", "Accounts and entities")}</small></span></button>` +
      `<nav class="st-nav" aria-label="${say("הגדרות", "Settings")}">${DESK_ORDER.map(grp => `<div class="st-ng">${grp.map(item).join("")}</div>`).join("")}</nav>` +
      `<div class="st-sfoot"><span class="ltr">${esc(location.host)}</span></div></aside>`;
  }

  // ── drawing ──────────────────────────────────────────────────────────────────────────────────────────────────
  function draw(dir) {
    const root = S.el;
    if (!root) return;
    const P = S.P = model(S.ctx);
    const kept = focusKey(root);
    S.cur = S.want;
    // A page made of an answer («connections › Communication», the languages) is not there until it lands: it is awaited,
    // and only one that is truly not (a group gone) gives way to the section it would be in.
    if (S.cur !== "home" && S.cur !== "search" && !P[S.cur]) {
      const under = S.cur.startsWith("conn-") ? "connections" : S.cur === "language" ? "appearance" : "";
      const src = { connections: "conns", appearance: "lang" }[under];
      if (src && waits(src) && !got(src)) P[S.cur] = { id: S.cur, parent: under, title: P[under].title, sub: "", lead: say("טוען…", "Loading…"), glyph: P[under].glyph, hue: P[under].hue, groups: [] };
      else S.cur = S.want = under || (S.mac ? S.lastDesk : "home");
    }
    if (S.mac && !P[S.lastDesk]) S.lastDesk = "accounts";
    if (S.mac && S.cur === "home") S.cur = S.lastDesk;
    // What scrolls: the pane in a desk window; on the phone the shell's content itself (#content), which keeps its
    // offset across a redraw — so a new page is put at its top, and a refresh of the same page stays where it was.
    const old = root.querySelector(".st-pane");
    const keep = S.prev === S.cur && !dir ? (S.mac ? (old ? old.scrollTop : 0) : root.scrollTop) : 0;
    if (S.mac) {
      const sec = S.cur === "search" ? null : sectionOf(P, S.cur);
      if (sec) S.lastDesk = S.cur;
      const p = P[S.cur];
      const canBack = S.cur === "search" || (p && p.parent);
      root.innerHTML = `<div class="st mac" dir="${say("rtl", "ltr")}">${macSide(P, sec)}<section class="st-main">` +
        `<div class="st-tool"><button type="button" data-back ${canBack ? "" : "disabled"} aria-label="${say("אחורה", "Back")}" title="${say("אחורה", "Back")}">${G("chevron", "rot-back")}</button>` +
        `<h2>${esc(S.cur === "search" ? say("תוצאות חיפוש", "Search results") : p.title)}</h2></div>` +
        `<div class="st-pane st-scroll"><div class="st-in">${macPane(P, S.cur)}</div></div></section></div>`;
    } else {
      root.innerHTML = `<div class="st px" dir="${say("rtl", "ltr")}"><div class="st-page st-scroll${dir ? " in-" + dir : ""}">${pxPage(P, S.cur)}</div></div>`;
    }
    if (S.mac) root.querySelector(".st-pane").scrollTop = keep;
    else { root.scrollTop = keep; scrolled(); }
    powerCard();
    wireSearch();
    refocus(root, kept);
    if (S.flash) {
      const r = root.querySelector(`[data-rid="${S.flash}"]`);
      if (r) { r.scrollIntoView({ block: "center" }); r.classList.add("flash"); }
      S.flash = "";
    }
    S.prev = S.cur;
  }
  function powerCard() {
    const power = S.el.querySelector("[data-power]");
    if (power && window.BinaPower) window.BinaPower.render(power);
  }
  // A redraw replaces every element: the one that had the keyboard is found again by what it is, so the focus — and what a
  // screen reader says of a switch just turned — stays where the person is.
  const KEYS = ["data-rid", "data-to", "data-theme-pick", "data-hue-pick", "data-check", "data-back", "data-jump"];
  function focusKey(root) {
    const a = document.activeElement;
    if (!a || !root.contains(a)) return null;
    const k = KEYS.find(x => a.hasAttribute(x));
    return k ? [k, a.getAttribute(k)] : null;
  }
  function refocus(root, key) {
    if (!key) return;
    const e = [...root.querySelectorAll(`[${key[0]}]`)].find(x => x.getAttribute(key[0]) === key[1]);
    if (e && !root.contains(document.activeElement)) e.focus({ preventScroll: true });
  }
  // Android's bar: the page's title moves up into it once the big one has scrolled away
  function scrolled() {
    const pg = S.el && S.el.querySelector(".st.px .st-page");
    if (pg) pg.classList.toggle("scrolled", S.el.scrollTop > 48);
  }
  function wireSearch() {
    const root = S.el;
    const q = root.querySelector("#st-q");
    if (q) {
      q.addEventListener("input", () => {
        S.q = q.value;
        history.replaceState(history.state, "", hashOf("search", S.q));
        root.querySelector(".st-results").innerHTML = pxResults(S.P);
      });
      setTimeout(() => { if (document.activeElement !== q) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); } }, 60);
    }
    const mq = root.querySelector("#st-mq");
    if (mq) {
      mq.addEventListener("input", () => {
        S.q = mq.value;
        // each keystroke redraws the pane and the bar above it; the side bar and the field stay as they are
        S.cur = S.want = S.q.trim() ? "search" : S.lastDesk;
        history.replaceState(history.state, "", hashOf(S.cur, S.q));
        const main = root.querySelector(".st-main");
        const p = S.P[S.cur];
        main.querySelector("h2").textContent = S.cur === "search" ? say("תוצאות חיפוש", "Search results") : p.title;
        const b = main.querySelector("[data-back]"); b.disabled = !(S.cur === "search" || (p && p.parent));
        main.querySelector(".st-in").innerHTML = macPane(S.P, S.cur);
        powerCard();
        root.querySelectorAll(".st-item,.st-acct").forEach(x => x.classList.toggle("on", S.cur !== "search" && x.dataset.to === S.cur));
      });
      if (S.cur === "search" && document.activeElement !== mq) { mq.focus(); mq.setSelectionRange(mq.value.length, mq.value.length); }
    }
  }
  // An answer landed: the page is drawn again from it. While a person types only the results are, under the field; an open
  // list of choices is left alone until it is closed; and the power page's card reads and polls its own service, and would
  // start again from nothing.
  function paint() {
    if (!S.el || !S.el.isConnected || !S.el.querySelector(".st")) return;
    const a = document.activeElement;
    if (a && (a.id === "st-q" || a.id === "st-mq")) {
      S.P = model(S.ctx);
      const res = S.cur === "search" && S.el.querySelector(a.id === "st-q" ? ".st-results" : ".st-in");
      if (res) res.innerHTML = a.id === "st-q" ? pxResults(S.P) : macPane(S.P, "search");
      return;
    }
    if (a && a.tagName === "SELECT" && S.el.contains(a)) { a.addEventListener("blur", () => setTimeout(paint, 0), { once: true }); return; }
    if (S.cur === "power") return;
    draw("");
  }

  // ── what a press does ────────────────────────────────────────────────────────────────────────────────────────
  function rowOf(rid) {
    for (const p of Object.values(S.P || {})) for (const g of p.groups) for (const r of g.rows) if (r.rid === rid) return r;
    return null;
  }
  function onClick(e) {
    if (!S.el || !S.el.querySelector(".st")) return;
    const t = e.target.closest("[data-to],[data-back],[data-jump],[data-theme-pick],[data-hue-pick],[data-check],[data-tip-later],button[data-rid]");
    if (!t || !S.el.contains(t)) return;
    if (t.hasAttribute("data-back")) return back();
    if (t.hasAttribute("data-tip-later")) { S.tipGone = true; return draw(""); }
    if (t.hasAttribute("data-check")) { S.asked = true; again = 0; load("vers", true); load("ver", true); return draw(""); }
    if (t.hasAttribute("data-theme-pick")) {
      if (S.ctx.theme) S.ctx.theme.set(t.getAttribute("data-theme-pick"));
      return draw("");
    }
    if (t.hasAttribute("data-hue-pick")) return setHue(t.getAttribute("data-hue-pick"));
    if (t.hasAttribute("data-jump")) {
      S.flash = t.getAttribute("data-flash") || "";
      return go(t.getAttribute("data-jump"));
    }
    // On the desk a section is a place in the side bar, not a step: switching between them replaces the address (a
    // desk window's frame shares the page's one back list) — a page under a section is a step, as on the phone.
    if (t.dataset.to) return go(t.dataset.to, S.mac && SECTIONS.includes(t.dataset.to));
    const r = rowOf(t.dataset.rid);
    if (!r) return;
    if (r.k === "switch") { r.set(!r.on); return draw(""); }
    if (r.k === "radio" || r.k === "act") return r.run();
  }
  function onChange(e) {
    const s = e.target.closest("select[data-rid]");
    if (!s || !S.el.contains(s)) return;
    const r = rowOf(s.dataset.rid);
    if (!r || r.k !== "choice") return;
    if (r.key === "language") { const pick = s.value; s.value = r.value; return r.set(pick); }   // asked first; the select shows what IS
    r.set(s.value);
    s.blur();
    draw("");
  }

  let wiredResize = false;
  function render(el, rest, ctx) {
    const first = S.el !== el || !el.querySelector(".st");
    if (S.el !== el) {
      el.addEventListener("click", onClick);
      el.addEventListener("change", onChange);
      el.addEventListener("scroll", scrolled, { passive: true });
    }
    S.el = el; S.ctx = ctx || {};
    S.mac = isMac();
    const { page, q } = parse(rest);
    const was = S.cur;
    S.cur = S.want = page || "home";
    if (page === "search") S.q = q;
    if (first) S.trail = [S.cur];
    else if (S.swap) S.trail[S.trail.length - 1] = S.cur;
    else if (S.trail.length > 1 && S.trail[S.trail.length - 2] === S.cur) S.trail.pop();       // back: the arrow's or the phone's
    else if (S.trail[S.trail.length - 1] !== S.cur) S.trail.push(S.cur);
    S.asked = S.swap = false;
    const here = id => (S.ctx.modules || []).some(m => m && m.id === id && !m.remote);
    Object.keys(SRC).forEach(k => { if (!SRC[k].app || here(SRC[k].app)) load(k, false); });
    if (!wiredResize) {
      wiredResize = true;
      // a desk window dragged narrower than a side bar becomes the phone's list, and back
      window.addEventListener("resize", () => { if (S.el && S.el.querySelector(".st") && isMac() !== S.mac) { S.mac = isMac(); draw(""); } });
    }
    const P = S.P || model(S.ctx);
    const dir = first || S.mac || was === S.cur ? "" : depth(P, S.cur) >= depth(P, was) ? "fwd" : "back";
    draw(dir);
  }

  window.BinaSettings = { render, _model: model, _search: search, _parse: parse, _data: D };
})();
