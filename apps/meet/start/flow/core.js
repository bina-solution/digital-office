/* «פגישות» — core.js: the app's root and its server calls, Hebrew formatting, glyphs, the direction of a piece of
   text, people's colours, and the router (the centre at …/flow/, a meeting at …/flow/<room>/). Every other file
   hangs its part on window.MF. */
(() => {
  "use strict";
  const MF = (window.MF = window.MF || {});
  // the DGO's language: bina-lang.js (in the page's head) sets window.L; the page is one language, from its first draw
  const L = (MF.L = window.L || ((he) => he));
  const LOC = (MF.LOC = L("he-IL", "en-US"));
  const readCfg = () => { try { MF.cfg = JSON.parse((document.body && document.body.dataset.config) || "{}") || {}; } catch (e) { MF.cfg = {}; } };
  readCfg();
  // the app's root from the address: «/a/meet/» inside the console, «/» on the app's own host. The console gives
  // the page a <base> of its own; nothing here leans on it — every address is written from this root.
  MF.root = window.MF_ROOT || location.pathname.replace(/flow(\/.*)?$/, "");
  MF.url = (p) => MF.root + String(p || "").replace(/^\/+/, "");
  MF.roomUrl = (room, rest) => MF.url("flow/" + encodeURIComponent(room) + "/" + (rest || ""));
  // EXU-58: a room opens HERE only when the office's shell says this frame is its one frame ({dgo: "shell", frame:
  // true} — platform-base/console/static/app.js tellCallFrame); the shell then keeps the call when its person goes to
  // another app. A desktop window, a tab or a phone's browser are never told: there a room keeps a window of its own,
  // as before. The shell hears {dgo: "meet", call: true} just before the room. (The shell's half is EXU-58's console
  // part, carried with the console: until a shell says it, nothing changes here.)
  MF.inOffice = false;
  MF.tellOffice = (call) => {
    if (!MF.inOffice) return;
    try { window.parent.postMessage({ dgo: "meet", call: !!call }, "*"); } catch (e) { /* no office to tell */ }
  };
  window.addEventListener("message", (e) => {
    const d = e.data;
    if (window.parent === window || e.source !== window.parent || !d || d.dgo !== "shell" || !d.frame) return;
    MF.inOffice = true;
    MF.tellOffice(false);                     // the lobby is up: no call in this frame
  });
  MF.openRoom = (url) => {
    if (!MF.inOffice) return void window.open(url, "_blank", "noopener");
    MF.tellOffice(true);
    window.location.href = url;
  };
  // a link to a room (data-call; its own target=_blank stays for everywhere else): a plain click, in the shell's frame,
  // opens the room here — a ctrl/cmd/shift click, or a middle one, keeps the browser's own way
  document.addEventListener("click", (e) => {
    const a = e.target && e.target.closest ? e.target.closest("a[data-call]") : null;
    if (!a || !MF.inOffice || e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    MF.openRoom(a.href);
  }, true);

  /* ---------- text ---------- */
  MF.esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // a clock on the meeting's own axis: 0:12:34 (an hour or more) or 12:34
  MF.fmt = (t, long) => {
    t = Math.max(0, Math.floor(+t || 0));
    const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
    return h || long ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
  };
  MF.fmtLen = (sec) => {
    const m = Math.round((+sec || 0) / 60);
    if (m < 60) return L(`${m} דק׳`, `${m} min`);
    const h = Math.floor(m / 60), r = m % 60;
    return r ? L(`${h}:${String(r).padStart(2, "0")} שע׳`, `${h} h ${r} min`) : L(`${h} שע׳`, `${h} h`);
  };
  const OFFICE_TZ = "Asia/Jerusalem";          // the zone the recorder writes in, on every DGO (docker-compose.yml TZ)
  // the zone the page SHOWS: the recorder's in Hebrew, the reader's own in English (an American reads their own clock)
  const TZ = (MF.TZ = L(OFFICE_TZ, Intl.DateTimeFormat().resolvedOptions().timeZone || OFFICE_TZ));
  const dayKey = (d) => new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
  // «2026-10-28 08:28» (the office's local time, as the recorder writes it) or epoch seconds
  MF.toDate = (v) => {
    if (v == null || v === "") return null;
    if (typeof v === "number") return new Date(v * 1000);
    const m = String(v).match(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)/);
    if (!m) return null;
    // the string is the office's wall clock: find the instant whose office time it is
    const guess = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
    const off = (d) => { const p = new Intl.DateTimeFormat("en-US", { timeZone: OFFICE_TZ, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).formatToParts(d);
      const g = (k) => +p.find((x) => x.type === k).value; return Date.UTC(g("year"), g("month") - 1, g("day"), g("hour"), g("minute")) - d.getTime(); };
    return new Date(guess - off(new Date(guess)));
  };
  MF.day = (v, now) => {
    const d = MF.toDate(v); if (!d) return "";
    const today = dayKey(now ? new Date(now * 1000) : new Date()), k = dayKey(d);
    const y = new Date((now ? now * 1000 : Date.now()) - 86400000);
    if (k === today) return L("היום", "Today");
    if (k === dayKey(y)) return L("אתמול", "Yesterday");
    return new Intl.DateTimeFormat(LOC, { timeZone: TZ, weekday: "long", day: "numeric", month: "long" }).format(d);
  };
  MF.dayShort = (v) => { const d = MF.toDate(v); return d ? new Intl.DateTimeFormat(LOC, { timeZone: TZ, day: "numeric", month: "short" }).format(d) : ""; };
  MF.clock = (v) => { const d = MF.toDate(v); return d ? new Intl.DateTimeFormat(LOC, { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d) : ""; };
  MF.ago = (sec) => {
    const s = Math.max(0, Date.now() / 1000 - (+sec || 0));
    if (s < 60) return L("עכשיו", "just now");
    if (s < 3600) return L(`לפני ${Math.round(s / 60)} דק׳`, `${Math.round(s / 60)} min ago`);
    if (s < 86400) return L(`לפני ${Math.round(s / 3600)} שע׳`, `${Math.round(s / 3600)} h ago`);
    return L(`לפני ${Math.round(s / 86400)} ימים`, `${MF.count(Math.round(s / 86400), "day")} ago`);
  };
  MF.num = (n) => new Intl.NumberFormat(LOC).format(+n || 0);
  // English counts: «1 day», «3 days» (an irregular plural is given)
  MF.count = (n, one, many) => `${MF.num(n)} ${+n === 1 ? one : many || one + "s"}`;
  // a sentence the server or a stored meeting wrote: an English page never shows it in Hebrew, it says `en` instead. An
  // English sentence that names a person or a room in Hebrew is English (the same rule in status.js, which has no MF):
  // it has more Latin letters, or two English words before its first Hebrew one.
  MF.plain = (s, en) => {
    s = String(s == null ? "" : s);
    const he = (s.match(/[֐-׿]/g) || []).length;
    return LOC === "he-IL" || !he || (s.match(/[A-Za-z]/g) || []).length > he || /^[^֐-׿]*?[A-Za-z]+[^A-Za-z֐-׿]+[A-Za-z]+/.test(s) ? s : en || "";
  };

  // who did it: a person's own name; the meeting itself (server.py MEETING) and «קדימה» (cli.py) are said in the page's words
  const OWN = { meeting: L("הפגישה", "The meeting"), kadima: L("«קדימה»", "Go-ahead") };
  MF.byName = (by) => (by ? OWN[by.username] || by.name || by.username || "" : "");

  // Which way a piece of text runs, by its letters (not by its first one: «Zoom עובד» starts Latin and is Hebrew)
  MF.dirOf = (s) => {
    const t = String(s || "").slice(0, 240);
    const he = (t.match(/[֐-׿]/g) || []).length, la = (t.match(/[A-Za-z]/g) || []).length;
    if (!he && !la) return L("rtl", "ltr");                  // no letter says otherwise: the page's own way
    return (la > 3 || !he) && la > he * 1.5 ? (la > 3 ? "ltr" : L("rtl", "ltr")) : "rtl";
  };
  // the attributes of a block of content: its own direction, when it is not the page's; a long English paragraph in a
  // Hebrew page reads from the left
  MF.dirAttr = (s) => {
    const d = MF.dirOf(s);
    return d === L("rtl", "ltr") ? "" : ` dir="${d}"${d === "ltr" && String(s || "").length > 160 ? " data-long" : ""}`;
  };
  // search: case, niqqud and final letters do not matter
  MF.norm = (s) => String(s || "").toLowerCase().replace(/[֑-ׇ]/g, "")
    .replace(/[ךםןףץ]/g, (c) => ({ "ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ" }[c]));

  /* ---------- people ---------- */
  const HUES = ["sky", "lime", "plum", "olive"];
  MF.people = (colors) => {
    const map = Object.assign({}, colors || {});
    const used = new Set(Object.values(map));
    return (who) => {
      who = String(who || "?");
      if (!map[who]) { const free = HUES.find((h) => !used.has(h)) || HUES[Object.keys(map).length % HUES.length]; map[who] = free; used.add(free); }
      return map[who];
    };
  };
  MF.initial = (who) => { const s = String(who || "?").trim(); return (s.match(/[\p{L}\p{N}]/u) || ["?"])[0].toUpperCase(); };
  MF.avatar = (who, hue) => `<span class="mf-av" data-hue="${MF.esc(hue)}" title="${MF.esc(who)}" aria-hidden="true">${MF.esc(MF.initial(who))}</span>`;

  /* ---------- glyphs: the office's set (bina-icons.js), and the media/work ones it has no name for (Feather) ---------- */
  MF.ICONS = {
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
    pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    search: '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
    upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    edit: '<path d="M17 3a2.83 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"/>',
    users: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
    flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/>',
    bookmark: '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
    task: '<polyline points="9 11 12 14 22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
    done: '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
    share: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/>',
    volume: '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07"/>',
    mute: '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/>',
    back10: '<polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>',
    fwd10: '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    expand: '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/>',
    video: '<polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/>',
    headphones: '<path d="M3 18v-6a9 9 0 0 1 18 0v6"/><path d="M21 19a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3zM3 19a2 2 0 0 0 2 2h1a2 2 0 0 0 2-2v-3a2 2 0 0 0-2-2H3z"/>',
    list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
    eye: '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
    send: '<line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>',
    help: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    radio: '<circle cx="12" cy="12" r="2"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49m-8.48-.01a6 6 0 0 1 0-8.49m11.31-2.82a10 10 0 0 1 0 14.14m-14.14 0a10 10 0 0 1 0-14.14"/>',
    target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
    chevronL: '<polyline points="15 18 9 12 15 6"/>',
    chevronR: '<polyline points="9 18 15 12 9 6"/>',
    chevronD: '<polyline points="6 9 12 15 18 9"/>',
    arrowR: '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
    zoomIn: '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><line x1="11" y1="8" x2="11" y2="14"/><line x1="8" y1="11" x2="14" y2="11"/>',
    zoomOut: '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><line x1="8" y1="11" x2="14" y2="11"/>',
    star: '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
    type: '<polyline points="4 7 4 4 20 4 20 7"/><line x1="9" y1="20" x2="15" y2="20"/><line x1="12" y1="4" x2="12" y2="20"/>',
    film: '<rect x="2" y="2" width="20" height="20" rx="2.18"/><line x1="7" y1="2" x2="7" y2="22"/><line x1="17" y1="2" x2="17" y2="22"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="2" y1="7" x2="7" y2="7"/><line x1="2" y1="17" x2="7" y2="17"/><line x1="17" y1="17" x2="22" y2="17"/><line x1="17" y1="7" x2="22" y2="7"/>',
  };
  // drawn for a page read from the right (chevronL is «onward»): an English page turns them round
  const TURNED = L({}, { chevronL: "chevronR", chevronR: "chevronL" });
  MF.ic = (name, cls) => {
    name = TURNED[name] || name;
    const p = MF.ICONS[name] || (window.BINA_ICONS || {})[name] || (window.BINA_ICONS || {}).app || "";
    return `<svg class="ic${cls ? " " + cls : ""}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">${p}</svg>`;
  };

  /* ---------- the server ---------- */
  class MFError extends Error { constructor(code, he, doc) { super(he); this.code = code; this.doc = doc; } }
  MF.Error = MFError;
  MF.errorHe = (code, doc) => {
    const e = (doc && (doc.error || doc.detail)) || "";
    if (code === "net") return L("אין חיבור לשרת הפגישות — בדקו את הרשת ונסו שוב", "No connection to the meetings server — check your network and try again");
    if (code === 401) return L("צריך להיות מחוברים ללשכה כדי לשנות פגישה", "Sign in to the DGO to change a meeting");
    if (code === 403) return L("השרת סירב לבקשה", "The server refused the request");
    if (code === 404) return L("לא נמצא", "Not found");
    if (code === 409) return L("הקובץ השתנה בינתיים — ממשיכים מהנקודה שהשרת שמר", "The file changed meanwhile — continuing from the point the server kept");
    if (code === 413) return L("הקובץ גדול מדי לשרת הזה", "The file is too large for this server");
    if (code === 502 && e === "plane") return L("Plane לא ענה — המשימה לא נשלחה, אפשר לנסות שוב", "Plane didn't answer — the task was not sent, you can try again");
    if (code === 503 && e === "no store") return L("האחסון של הפגישות עוד לא הוגדר בשרת — אי אפשר לשמור", "The meetings' storage is not set up on the server yet — nothing can be saved");
    if (code === 503) return L("השירות לא זמין כרגע", "The service is not available right now");
    return L(`השרת ענה בשגיאה (${code})`, `The server answered with an error (${code})`);
  };
  MF.api = async (path, opt = {}) => {
    const init = { method: opt.method || "GET", headers: { Accept: "application/json" }, credentials: "same-origin", cache: "no-store" };
    if (opt.body !== undefined) { init.body = JSON.stringify(opt.body); init.headers["Content-Type"] = "application/json"; }
    if (init.method !== "GET") init.headers["X-Meet-Flow"] = "1";
    if (opt.signal) init.signal = opt.signal;
    let r;
    try { r = await fetch(MF.url(path), init); } catch (e) { if (e && e.name === "AbortError") throw e; throw new MFError("net", MF.errorHe("net")); }
    const txt = await r.text();
    let doc = null;
    try { doc = txt ? JSON.parse(txt) : null; } catch (e) { doc = null; }
    if (!r.ok) throw new MFError(r.status, MF.errorHe(r.status, doc), doc);
    return doc;
  };
  // a meeting's full data (data.js sets window.MEETING): read as a script, once per address
  MF.loadData = (src) => new Promise((ok, bad) => {
    delete window.MEETING;
    const s = document.createElement("script");
    s.src = MF.url(src) + (src.includes("?") ? "&" : "?") + "at=" + Date.now();
    s.onload = () => { const M = window.MEETING; s.remove(); M ? ok(M) : bad(new MFError(404, L("הנתונים של הפגישה ריקים", "The meeting's data is empty"))); };
    s.onerror = () => { s.remove(); bad(new MFError(404, L("הנתונים של הפגישה לא נטענו", "The meeting's data didn't load"))); };
    document.head.appendChild(s);
  });
  MF.tell = (text, kind, o) => (window.binaTell ? window.binaTell(text, kind || "ok", o) : console.log(text));
  MF.ask = (o) => (window.binaAsk ? window.binaAsk(o) : Promise.resolve(window.confirm(o.title)));
  MF.copy = async (text, said) => {
    try { await navigator.clipboard.writeText(text); MF.tell(said || L("הקישור הועתק", "Link copied"), "ok"); }
    catch (e) { MF.ask({ title: L("הקישור", "The link"), body: L("העתיקו מכאן:", "Copy it from here:"), input: { label: L("קישור", "Link"), value: text }, ok: L("סגירה", "Close") }); }
  };
  MF.store = {
    get(k, d) { try { const v = localStorage.getItem("mf:" + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem("mf:" + k, JSON.stringify(v)); } catch (e) { /* private window */ } },
  };

  /* ---------- the names of states, in the page's language (`he` is the shown word's key, from before English) ---------- */
  MF.STATE = {
    before: { he: L("לפני הפגישה", "Before the meeting"), tone: "muted", hint: L("הפגישה עוד לא התחילה", "The meeting hasn't started yet") },
    live: { he: L("בשידור", "Live"), tone: "live", hint: L("הפגישה מתקיימת עכשיו", "The meeting is on now") },
    first: { he: L("עיבוד ראשון", "First pass"), tone: "run", hint: L("ההקלטה והכתוביות החיות, לפני העיבוד המלא", "The recording and the live captions, before full processing") },
    ready: { he: L("מעובדת", "Processed"), tone: "ok", hint: L("התמלול, הנושאים, ההחלטות והמשימות מוכנים", "The transcript, topics, decisions and tasks are ready") },
    reviewed: { he: L("נבדקה", "Reviewed"), tone: "ok", hint: L("אדם עבר על התמלול", "A person went over the transcript") },
  };
  MF.STAGE = {
    record: L("הקלטה", "Recording"), captions: L("כתוביות חיות", "Live captions"), first: L("עיבוד ראשון", "First pass"), best: L("תמלול מלא", "Full transcript"),
    speakers: L("זיהוי דוברים", "Speaker identification"), summary: L("נושאים · החלטות · משימות", "Topics · decisions · tasks"), review: L("בדיקה של אדם", "Human review"),
  };
  MF.STAGE_STATE = { done: L("הושלם", "Done"), running: L("רץ עכשיו", "Running now"), waiting: L("ממתין", "Waiting"), off: L("לא פעיל", "Off"), failed: L("נכשל", "Failed") };
  MF.statePill = (state) => {
    const s = MF.STATE[state] || { he: state, tone: "muted" };
    return `<span class="mf-state" data-tone="${s.tone}" title="${MF.esc(s.hint || "")}">${s.tone === "live" ? '<i class="mf-pulse" aria-hidden="true"></i>' : ""}${MF.esc(s.he)}</span>`;
  };

  /* ---------- the router ---------- */
  MF.where = () => {
    const rest = location.pathname.slice(MF.root.length);
    const m = rest.match(/^flow\/([^/]+)\/?/);
    const q = new URLSearchParams(location.search);
    const h = location.hash.match(/^#t=?(\d+(?:\.\d+)?)/);
    return { room: m ? decodeURIComponent(m[1]).toLowerCase() : null, view: q.get("v") || "", q: q.get("q") || "", t: h ? +h[1] : null };
  };
  // the address of the page as it is, with one thing changed (the page's own path: a <base> must not move it)
  MF.setQuery = (k, v, replace = true) => {
    const q = new URLSearchParams(location.search);
    if (v == null || v === "") q.delete(k); else q.set(k, v);
    const s = q.toString();
    const href = location.pathname + (s ? "?" + s : "") + location.hash;
    // a replaced entry keeps its state (the sheet marks the step it made with it: sheet.js); a new one starts empty
    try { history[replace ? "replaceState" : "pushState"](replace ? history.state : null, "", href); } catch (e) { /* a sandboxed page */ }
  };
  MF.setHash = (h) => { try { history.replaceState(history.state, "", location.pathname + location.search + (h ? "#" + h : "")); } catch (e) { /* */ } };
  let current = null;
  MF.go = (href, opt = {}) => {
    try { history[opt.replace ? "replaceState" : "pushState"](null, "", href); } catch (e) { location.href = href; return; }
    MF.render();
  };
  MF.render = () => {
    const w = MF.where(), app = document.getElementById("app");
    if (current && current.destroy) { try { current.destroy(); } catch (e) { console.error(e); } }
    current = null;
    window.scrollTo(0, 0);
    app.className = "mf " + (w.room ? "mf-is-meeting" : w.view === "settings" ? "mf-is-home mf-is-settings" : "mf-is-home");
    // …/flow/?v=settings: the meetings' settings (settings.js); a room is never «settings», its page is …/flow/<room>/
    current = w.room ? MF.Meeting(app, w) : w.view === "settings" && MF.Settings ? MF.Settings(app, w) : MF.Home(app, w);
  };
  // links inside the app move without reloading it (a click with a modifier still opens a new tab)
  document.addEventListener("click", (e) => {
    const a = e.target.closest && e.target.closest("a[data-go]");
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    MF.go(a.getAttribute("href"));
  });
  // Back inside one view (a meeting's sheet, its tab) is that view's to take; anything else draws the page again
  window.addEventListener("popstate", () => { if (current && current.popstate && current.popstate()) return; MF.render(); });
  // the page is drawn once the document is parsed (the scripts may run before the body exists) and its styles are in
  MF.start = () => {
    if (!(MF.Home && MF.Meeting)) return;
    const dom = document.readyState === "loading" ? new Promise((ok) => document.addEventListener("DOMContentLoaded", ok, { once: true })) : Promise.resolve();
    Promise.all([dom, window.MF_STYLES || Promise.resolve()]).then(() => { readCfg(); MF.render(); });
  };
})();
