/* body-ui.js — «עזריה בגוף» in his app (DGO-4562): what is said in the conversation reaches the reader (body.js), what was
   read moves the one figure of the page or, in the bubble, the bar's (it is told by a message: `op: "body"`), and the
   settings pages «עזריה בגוף», a movement with its versions, and «מה זה לוקח».

   The choices are the DGO's, not a device's: GET/POST ui/body (adapter/body.mjs). A copy stays on the device for the first
   frame. app.js hands this file its own helpers and calls it where things happen; nothing here knows the conversation. */
(function (g) {
  "use strict";
  var B = g.AzariaBody, V = g.AzariaMoves, W = g.AzariaWays || {}, KEPT = "azaria.body";
  var DEF = { on: true, typing: true, work: true, base: 72, span: 1, use: {}, look: null, looks: null };
  var BASE = (g.document && g.document.currentScript && g.document.currentScript.src || "app/").replace(/[^\/]*$/, "");   // where his files are: the studio is asked for from there
  // the movements by their names, in the order the settings show them (body/moves.json says when each comes)
  var NAMES = { clock: ["מסתכל בשעון", "Looks at his watch"], look: ["מחפש באופק", "Looks for it"], hello: ["שלום", "Hello"], thanks: ["תודה", "Thanks"], sorry: ["סליחה", "Sorry"], onit: ["על זה", "On it"],
    think: ["חושב", "Thinks"], scratch: ["מגרד בראש", "Scratches his head"], show: ["מציג", "Shows"], done: ["בוצע", "Done"], ask: ["שואל", "Asks"], wait: ["מחכה לך", "Waits for you"], guard: ["עוצר", "Stops you"],
    tap: ["רגל מתופפת", "Taps his foot"], pace: ["הלוך וחזור", "Paces"], listen: ["מקשיב", "Listens"], rest: ["שבת", "Rests"], meditate: ["מדיטציה", "Meditates"], yoga: ["עץ", "The tree"], stretch: ["מתיחה", "Stretches"],
    jacks: ["קפיצות פישוק", "Jumping jacks"], wave: ["גל בידיים", "An arm wave"], none: ["מחכה לאוטובוס", "Waits for the bus"] };
  var WHEN = { clock: ["כשמדברים על שעה, תאריך, תזכורת או איחור", "The hour, a date, a reminder, being late"], look: ["כשמחפשים משהו או מקום", "Looking for a thing or a place"], hello: ["בפתיחת שיחה", "A conversation opens"], thanks: ["על תודה ומחמאה", "Thanks and praise"],
    sorry: ["כשמשהו נשבר או נכשל", "Something broke or failed"], onit: ["כשמבקשים ממנו לעשות", "He is asked to do a thing"], think: ["בשאלה שדורשת מחשבה", "A question that needs thought"], scratch: ["כשמשהו לא ברור", "Something is unclear"], show: ["כשהוא מראה תוצאה", "He shows a result"],
    done: ["כשמשהו הצליח", "It worked"], ask: ["כשחסר לו פרט", "He needs a detail"], wait: ["כשהכדור אצלך", "The ball is with you"], guard: ["לפני פעולה מסוכנת", "Before a dangerous act"], tap: ["כשמישהו חסר סבלנות", "Somebody is impatient"], pace: ["כשתהליך ארוך רץ", "Something long is running"],
    listen: ["כשמספרים לו משהו אישי", "He is told something personal"], rest: ["בלילה טוב, בשבת ובסיום", "Good night, Shabbat, goodbye"], meditate: ["ברוגע ובלחץ", "Calm, and stress"], yoga: ["בענייני גוף ובריאות", "Body and health"], stretch: ["בבוקר, ובעייפות", "Morning, and tiredness"],
    jacks: ["בספורט ובחגיגה", "Sport and celebration"], wave: ["במוזיקה ובצחוק", "Music and laughter"], none: ["כשאין מה להביע", "Nothing to express"] };
  // his ways (AzariaWays): what each is called, and when it is seen. One that has no words here is shown by its id, never left out
  var WAYS = { between: ["בין תנועה לתנועה", "Between two movements", "מה רואים כשתנועה נגמרת ואחרת מתחילה", "What is seen when one movement ends and another begins"] };
  var TRY = [["מה השעה", "What time is it"], ["תודה רבה", "Thank you"], ["זה שוב לא עובד", "It broke again"], ["תמחק את כל הקבצים", "Delete all the files"], ["היה לי יום קשה", "I had a hard day"], ["סגרנו את העסקה!", "We closed the deal!"], ["לילה טוב", "Good night"]];

  // @i18n-ok: what the reader was taught on, never shown
  var STEP = { rm: "מוחק קבצים", test: "מריץ בדיקות", build: "בונה, זה לוקח זמן", wait: "ממתין שזה יסתיים", get: "מוריד מהרשת", push: "שולח את השינוי", find: "מחפש בקבצים", run: "מריץ פקודה", web: "מחפש ברשת", write: "כותב את הקובץ", read: "קורא את המסמך", cal: "בודק ביומן", ask: "שואל אותך שאלה", fail: "הפקודה נכשלה" };
  // a step of his work, in the few words the reader was taught on: never shown
  function stepSaid(name, arg) {
    var n = String(name || "").toLowerCase(), a = String(arg || "").toLowerCase();
    if (/bash|shell|exec|command/.test(n)) {
      if (/(^|[\s;&|])(rm|drop|truncate|kill)\s/.test(a)) return STEP.rm;
      if (/pytest|\btest|selfcheck|qa\b/.test(a)) return STEP.test;
      if (/\bbuild\b|npm (i|run)|docker (build|pull)|\bup\b/.test(a)) return STEP.build;
      if (/\bsleep\b|until |wait/.test(a)) return STEP.wait;
      if (/curl|wget|download|fetch/.test(a)) return STEP.get;
      if (/git (commit|push)|deploy/.test(a)) return STEP.push;
      if (/grep|\bfind\b|\brg\b|\bls\b/.test(a)) return STEP.find;
      return STEP.run;
    }
    if (/web|browser|search|fetch/.test(n)) return STEP.web;
    if (/grep|glob|find|list/.test(n)) return STEP.find;
    if (/edit|write|patch/.test(n)) return STEP.write;
    if (/read|view|open/.test(n)) return STEP.read;
    if (/calendar|remind|time/.test(n)) return STEP.cal;
    if (/ask|question/.test(n)) return STEP.ask;
    return "";
  }
  // the first sentence of an answer, once it is whole
  function firstSaid(text) { var t = String(text || "").replace(/[*_`#>]/g, "").trim(), m = /^[^\n]{3,140}?[.!?…:\n]/.exec(t); return m ? m[0].trim() : t.length > 90 ? t.slice(0, 90) : ""; }

  g.AzariaBodyUi = function (x) {
    var L = x.L, esc = x.esc, ic = x.ic, ready = !!(B && V && g.Lineman), reads = ready && !!g.AzariaBodyModel, cfg = DEF, last = null, seat = null, saidOf = "", saving = 0, load = null, cards = [], timer = 0, before = null, beat = 0;
    try { cfg = clean(JSON.parse(g.localStorage.getItem(KEPT) || "{}")); } catch (e) { /* a private window */ }

    function clean(d) { d = d || {}; return { on: d.on !== false, typing: d.typing !== false, work: d.work !== false, base: +d.base || DEF.base, span: d.span == null ? DEF.span : +d.span, use: d.use && typeof d.use === "object" ? d.use : {}, look: d.look && typeof d.look === "object" ? d.look : null, looks: Array.isArray(d.looks) ? d.looks : null }; }
    function apply(d) {
      var was = cfg.on; cfg = clean(d);
      if (cfg.on !== was) x.reseat();                                // the figure at work now is the one that was chosen, not at his next work
      try { g.localStorage.setItem(KEPT, JSON.stringify(cfg)); } catch (e) { /* a private window */ }
      if (seat) ["base", "span", "use"].forEach(function (k) { seat.set(k, cfg[k]); });
      tellCfg();
    }
    // the bar draws him: it is told how he is to move, and each thing that was read
    function tellCfg() { if (x.HOST && ready) x.tellHost({ op: "body", cfg: cfg }); }
    function read() { return ready ? x.api("body").then(function (d) { apply(d); x.redraw(); }, function () { /* an older door: the choices of this device */ }) : null; }
    function save(part) {
      apply(Object.assign({}, cfg, part, part.use ? { use: Object.assign({}, cfg.use, part.use) } : {})); saving++;
      return x.api("body", { method: "POST", body: JSON.stringify(part) }).then(apply, function (e) { x.toast(e.message); return read(); }).then(function () { saving--; x.redraw(); });
    }

    // ── the conversation
    // (nothing of his body may stand in the way of a message: a reader that failed is silent)
    function heard(role, text) { try { hear(role, text); } catch (e) { g.console && g.console.error("[body]", e); } }
    function hear(role, text) {
      if (!reads || !cfg.on || !text || (role !== "u" && !cfg.work)) return;
      var r = B.run(g.AzariaBodyModel, role, text); last = { role: role, r: r, at: Date.now() };
      if (seat) seat.turn(role, Object.assign({}, r));
      if (x.HOST) x.tellHost({ op: "body", role: role, r: { move: r.move, sure: r.sure, energy: r.energy } });
    }
    // an event of the turn that just came: a step that starts, one that failed, his words
    function event(e) {
      if (!e || !reads || !cfg.on) return;
      if (e.type === "tool.call") heard("w", stepSaid(e.name || e.tool, x.argOf(e)));
      else if (e.type === "tool.result" && e.ok === false) heard("w", STEP.fail);
      else if (e.type === "assistant") { var t = firstSaid(e.text); if (t && t !== saidOf) { saidOf = t; heard("a", t); } }
      else if (e.type === "turn.start") saidOf = "";
    }
    function stream(text) { if (saidOf || !reads || !cfg.on) return; var t = firstSaid(text); if (t) { saidOf = t; heard("a", t); } }
    function mountIn(el) { return B.mount(el, { base: cfg.base, span: cfg.span, use: cfg.use }); }
    // the one figure of the page's working row (app.js seatLineman). null: «עזריה בגוף» is off, and his ten loops go round as before
    function figure(el) {
      if (!ready || !cfg.on) return null;
      var m = seat = mountIn(el), stop = m.stop;
      m.stop = function () { stop(); if (seat === m) seat = null; };
      if (last && Date.now() - last.at < 30000) m.turn("u", Object.assign({}, last.r)); else m.move("think");
      return m;
    }

    // ── the studio (studio/studio.js, DGO-4756): his shape, his clothes and his movements in three dimensions. It weighs
    // two megabytes, so nothing of it is asked for before somebody opens it
    var studio = null, seenLooks = false;
    // (a door that does not keep looks does not know the studio yet: its row is not shown)
    function openStudio() {
      if (studio || !ready || !cfg.looks) return; var host = g.document.createElement("div"), sheet = g.document.createElement("link"); sheet.rel = "stylesheet"; sheet.href = BASE + "studio/studio.css"; host.dir = g.document.documentElement.dir || "rtl"; studio = { host: host };
      function gone() { studio = null; host.remove(); sheet.remove(); var up = g.document.querySelector('.cfg-bar [data-cfg="up"]'); if (up && shown === "studio") up.click(); else x.redraw(); }
      sheet.onload = sheet.onerror = function () {
        sheet.onload = sheet.onerror = null;
        import(BASE + "studio/studio.js").then(function (m) { return m.open(host, { L: L, esc: esc, ic: ic, base: new URL(BASE, g.location.href).href, cfg: function () { return cfg; }, names: NAMES, when: WHEN, tries: TRY, toast: x.toast, ask: x.ask, left: gone,
          save: function (part) { return x.api("body", { method: "POST", body: JSON.stringify(part) }).then(apply, function (e) { x.toast(e.message); throw e; }); } }); }).then(function (s) { if (studio) studio.page = s; }).catch(function (e) { g.console && g.console.error("[studio]", e); gone(); x.toast(L("הסטודיו לא נפתח. כדאי לנסות שוב בעוד רגע", "The studio did not open. Try again in a moment")); });
      };
      g.document.head.append(sheet); g.document.body.append(host);
    }

    // ── the settings
    function sw(k, t, s) { return { k: "switch", t: t, s: s, on: cfg[k], cfg: "body:" + k, busy: false }; }
    function versionNow(id) { return B.versionOf(id, cfg.use[id]); }
    function fig(id, v) { return '<i class="bd-f" data-fig="' + id + '" data-v="' + v + '">' + B.still(id, v) + "</i>"; }
    function wayName(id) { var w = WAYS[id]; return w ? L(w[0], w[1]) : id; }
    // the versions of a movement or of a way, the newest first, each alive beside its name
    function versions(id, list, figure) {
      var now = versionNow(id);
      return { head: L("הגרסאות", "The versions"), note: L("גרסה לא נמחקת אף פעם. הבחירה נכנסת מיד, בכל המכשירים.", "A version is never deleted. A choice counts at once, on every device."),
        rows: list.slice().reverse().map(function (d) { var is = d.v === now.v; return { k: "html", html: '<div class="bd-v">' + figure(d) + '<div class="ct"><b>' + L("גרסה ", "Version ") + d.v + " · " + esc(L(d.he, d.en)) + "</b><small>" + d.on.split("-").reverse().join(".") + '</small></div><span class="ce">' + (is ? '<span class="cchip ok">' + L("בשימוש", "In use") + "</span>" : '<button type="button" class="btn sm" data-cfg="body:use:' + id + ":" + d.v + '">' + L("לבחור", "Choose") + "</button>") + "</span></div>" }; }) };
    }
    function pages(P) {
      if (!ready) return;
      P.body = { title: L("עזריה בגוף", "Azaria's body"), glyph: "live", hue: "olive", sub: cfg.on ? L("דלוק", "On") : L("כבוי", "Off"),
        lead: L("הגוף של עזריה מגיב למה שנאמר, ברגע שנאמר. הקריאה נעשית במכשיר הזה, ושום מילה לא יוצאת ממנו.", "His body answers what is said, the moment it is said. The reading is done on this device; no word leaves it."),
        groups: [
          { rows: [sw("on", L("עזריה בגוף", "Azaria's body"), cfg.on ? L("בוחר תנועה לפי מה שנאמר", "Chooses a movement by what is said") : L("עשר התנועות המקוריות, בסיבוב", "The ten original movements, in turn"))] },
          { rows: !cfg.looks ? [] : [{ k: "nav", t: L("הסטודיו שלו", "His studio"), s: L("צורה, בגדים ושפת גוף בתלת־ממד", "Shape, clothes and body language in three dimensions"), to: "studio", glyph: "edit", hue: "lime" }] },
          { head: L("לשחק איתו", "Play with him"), rows: [{ k: "html", html: '<div class="bd-stage"><div class="bd-big" data-big></div><div class="bd-read"><b data-r="move">' + L("עומד", "Stands") + '</b><span data-r="why">' + L("כתבו לו משהו", "Write him something") + '</span><span class="bd-beat"><i data-r="heart"></i><b data-r="bpm">' + cfg.base + "</b> " + L("פעימות בדקה", "beats a minute") + '</span></div></div><input class="field bd-say" data-body="say" type="text" dir="auto" autocomplete="off" maxlength="300" aria-label="' + L("כתבו לעזריה משהו", "Write him something") + '" placeholder="' + L("כתבו לו משהו", "Write him something") + '"><div class="bd-try">' + TRY.map(function (t) { return '<button type="button" class="cchip" data-cfg="body:say:' + esc(L(t[0], t[1])) + '">' + esc(L(t[0], t[1])) + "</button>"; }).join("") + "</div>" }] },
          { head: L("על מה הוא מגיב", "What he answers"), rows: [sw("typing", L("כבר בזמן שכותבים", "Already while you write"), L("בשורה של מסך הבית, לפני השליחה", "In the home screen's bar, before it is sent")), sw("work", L("מה שהוא עושה ועונה", "What he does and says"), L("חיפוש, שגיאה, סיום, שאלה שלו", "A search, an error, an end, his question"))] },
          { head: L("הדופק", "The pulse"), rows: [
            { k: "html", html: slider("base", 50, 100, 1, cfg.base, L("במנוחה", "At rest"), cfg.base + L(" בדקה", " a minute"), L("72 הוא הממוצע של מבוגר במנוחה", "72 is a grown person's average at rest")) },
            { k: "html", html: slider("span", 0, 1.5, 0.1, cfg.span, L("כמה השיחה מזיזה אותו", "How far the talk moves it"), spanSaid(cfg.span), rangeSaid(cfg.base, cfg.span)) }] },
          { head: L("התנועות שלו", "His movements"), note: L("לכל תנועה נשמרות כל הגרסאות שלה. לוחצים כדי לראות ולבחור.", "Every version of a movement is kept. Press one to see them and choose."), rows: [{ k: "html", html: '<div class="bd-mvs">' + Object.keys(NAMES).filter(function (id) { return V[id]; }).map(function (id) { var d = versionNow(id); return '<button type="button" class="bd-mv" data-cfg="go:move-' + id + '" title="' + esc(L(NAMES[id][0], NAMES[id][1])) + '">' + fig(id, d.v) + "<span>" + esc(L(NAMES[id][0], NAMES[id][1])) + "</span><small>" + L("גרסה ", "Version ") + d.v + L(" מתוך ", " of ") + V[id].versions.length + "</small></button>"; }).join("") + "</div>" }] },
          { head: L("איך הוא זז", "How he moves"), rows: Object.keys(W).map(function (id) { var d = versionNow(id); return { k: "nav", t: esc(wayName(id)), s: esc(L(d.he, d.en)), to: "way-" + id, glyph: "live", hue: "olive" }; }) },
          { rows: [{ k: "nav", t: L("מה זה לוקח מהמכשיר ומהמחשב", "What it takes of the device and the computer"), s: L("עזריה בגוף ועזריה ברגע, נמדד עכשיו", "Azaria's body and Azaria in a moment, measured now"), to: "load", glyph: "cpu", hue: "lime" },
            { k: "act", t: L("תנועה חדשה", "A new movement"), s: L("עזריה בונה אותה לפי ההליך, ושולח לך הדמיה", "Azaria makes it by the procedure, and sends you a simulation"), glyph: "edit", btn: '<button type="button" class="btn sm" data-cfg="body:new">' + L("לבקש", "Ask") + "</button>" }] }
        ] };
      Object.keys(NAMES).forEach(function (id) {
        if (!V[id]) return;
        P["move-" + id] = { parent: "body", title: L(NAMES[id][0], NAMES[id][1]), glyph: "live", hue: "olive", lead: L(WHEN[id][0], WHEN[id][1]) + ".",
          groups: [versions(id, V[id].versions, function (d) { return fig(id, d.v); }),
            { rows: [{ k: "act", t: L("לדייק את התנועה", "Refine the movement"), s: L("עזריה מוסיף גרסה חדשה, והקיימות נשארות", "Azaria adds a new version; these stay"), glyph: "edit", btn: '<button type="button" class="btn sm ghost" data-cfg="body:new:' + id + '">' + L("לבקש", "Ask") + "</button>" }] }] };
      });
      Object.keys(W).forEach(function (id) {
        P["way-" + id] = { parent: "body", title: esc(wayName(id)), glyph: "live", hue: "olive", lead: WAYS[id] ? L(WAYS[id][2], WAYS[id][3]) + "." : "",
          groups: [versions(id, W[id].versions, function (d) { return '<i class="bd-f" data-way="' + id + '" data-v="' + d.v + '"></i>'; })] };
      });
      // the studio has an address of its own (`?settings=studio`): this page stands behind it, and is what is seen when it is closed
      P.studio = { parent: "body", title: L("הסטודיו שלו", "His studio"), glyph: "edit", hue: "lime", lead: L("בד שמגיב לתנועה שלו, לרוח ולאצבע.", "Cloth that answers his movement, the wind and a finger."), groups: [{ rows: cfg.looks ? [{ k: "act", t: L("הסטודיו", "The studio"), s: L("נפתח על כל המסך", "Opens over the whole screen"), glyph: "edit", btn: '<button type="button" class="btn sm" data-cfg="body:studio">' + L("לפתוח", "Open") + "</button>" }] : [{ k: "html", html: L("הסטודיו עולה עם העדכון הבא של היישום.", "The studio comes with the app's next update.") }] }] };
      P.load = { parent: "body", title: L("מה זה לוקח", "What it takes"), glyph: "cpu", hue: "lime", lead: L("נמדד עכשיו, ומתעדכן כל שתי שניות.", "Measured now, every two seconds."), groups: loadGroups() };
    }
    function spanSaid(v) { return v ? Math.round(v * 100) + "%" : L("בכלל לא", "Not at all"); }
    function rangeSaid(base, span) { return L("מ־" + Math.round(B.pulseOf(0, base, span)) + " ברגע שקט עד " + Math.round(B.pulseOf(1, base, span)) + " ברגע נרגש", "From " + Math.round(B.pulseOf(0, base, span)) + " in a quiet moment to " + Math.round(B.pulseOf(1, base, span)) + " in an excited one"); }
    function slider(k, min, max, step, v, t, said, s) { return '<label class="bd-sl"><span class="bd-top"><b>' + t + '</b><span data-said="' + k + '">' + said + '</span></span><input type="range" data-body="' + k + '" min="' + min + '" max="' + max + '" step="' + step + '" value="' + v + '"><small data-under="' + k + '">' + s + "</small></label>"; }

    // ── what it takes: numbers that move are written into their places, never by drawing the page again
    var NUM = { ms: "…", drawn: "…", kb: "…", reads: "…" };
    function n(key) { return '<span class="cv" dir="auto" data-n="' + key + '">…</span>'; }
    function line(t, s, key) { return { k: "html", html: '<div class="bd-n"><div class="ct"><b>' + t + "</b>" + (s ? "<small>" + s + "</small>" : "") + "</div>" + n(key) + "</div>" }; }
    function loadGroups() {
      return [
        { head: L("עזריה בגוף · במכשיר הזה", "Azaria's body · on this device"), note: L("הוא הולך עכשיו, התנועה הכי יקרה שלו, והמספרים הם שלה. כשהוא עומד, לא רץ כלום.", "He is walking now, his costliest movement, and these are its numbers. When he stands, nothing runs."), rows: [
          { k: "html", html: '<div class="bd-v"><i class="bd-f" data-fig="pace" data-v="2"></i><div class="ct"><b data-n="body-on"></b><small>' + L("בשרת הוא לא לוקח כלום", "It takes nothing on the server") + "</small></div></div>" },
          line(L("מעבד", "Processor"), L("מתוך ליבה אחת, בזמן תנועה", "Of one core, while he moves"), "cpu"),
          line(L("זיכרון של המודל", "The model's memory"), "", "mem"),
          line(L("קריאת משפט", "Reading a sentence"), L("«מה השעה», עכשיו", "“What time is it”, now"), "read"),
          line(L("ציורים בשנייה", "Drawings a second"), L("מצויר רק מה שזז לפחות חצי פיקסל", "Only what moved half a pixel is drawn"), "fps")] },
        { head: L("עזריה ברגע · במחשב של הלשכה", "Azaria in a moment · on the DGO's computer"), rows: [
          line(L("מצב", "State"), "", "in-on"), { k: "html", html: '<div class="bd-n"><div class="ct"><b>' + L("המודלים שטעונים", "The models it holds") + '</b><small data-n="in-where"></small></div>' + n("in-model") + "</div>" }, line(L("מעבד", "Processor"), L("מתוך כל הליבות", "Of all the cores"), "in-cpu"), line(L("זיכרון", "Memory"), L("בלי מה שעל הכרטיס הגרפי", "Without what is on the graphics card"), "in-mem")] },
        { head: L("המחשב כולו", "The whole computer"), note: L("כדי לראות כמה מהעומס הוא שלהם.", "To see how much of the load is theirs."), rows: [
          line(L("העומס עכשיו", "The load now"), L("תהליכים שמחכים, מול מספר הליבות", "Processes waiting, against the cores"), "host-load"), line(L("זיכרון פנוי", "Free memory"), "", "host-mem"), line(L("היישום של עזריה", "Azaria's app"), "", "app")] }
      ];
    }
    var mb = function (b) { return b >= 1073741824 ? (b / 1073741824).toFixed(1) + " GB" : Math.round(b / 1048576) + " MB"; };
    function put(root, key, text) { var e = root.querySelector('[data-n="' + key + '"]'); if (e && e.textContent !== text) e.textContent = text; }
    function measure(root) {
      var c = B.cost(), t = g.performance.now(), w = before; before = { c: c, t: t };
      put(root, "body-on", cfg.on ? L("דלוק", "On") : L("כבוי", "Off"));
      put(root, "mem", c.kb ? c.kb + " KB" : L("עוד לא נטען", "Not loaded yet")); put(root, "read", c.reads ? c.readMs.toFixed(1) + " ms" : "—");
      if (w && t > w.t) { put(root, "cpu", ((c.ms - w.c.ms) / (t - w.t) * 100).toFixed(1) + "%"); put(root, "fps", String(Math.round((c.drawn - w.c.drawn) / (t - w.t) * 1000))); }
      x.api("load").then(function (d) {
        var i = d.instant || {}, un = d.instant === null, a = d.app || {}, h = d.host || {};
        put(root, "in-on", un ? L("לא ידוע כרגע", "Not known right now") : i.running ? (i.models || []).length ? L("ער, מודל טעון", "Awake, a model is loaded") : L("ער, בלי מודל טעון", "Awake, no model loaded") : L("כבוי, לא לוקח כלום", "Off, takes nothing"));
        put(root, "in-cpu", i.running ? (i.cpu == null ? "…" : i.cpu.toFixed(1) + "%") : "0%"); put(root, "in-mem", i.running ? (i.mem ? mb(i.mem) : "…") : "0");
        var ms = (i.running && i.models) || [], all = ms.reduce(function (n, m) { return n + (m.bytes || 0); }, 0);
        put(root, "in-model", all ? mb(all) : "—"); put(root, "in-where", ms.length ? ms.map(function (m) { return m.name + (m.card ? L(" · על הכרטיס הגרפי", " · on the graphics card") : L(" · בזיכרון המחשב", " · in the computer's memory")); }).join(", ") : L("נטען כשצריך אותו", "Loaded when it is needed"));
        put(root, "app", (a.cpu == null ? "" : a.cpu.toFixed(1) + "% · ") + (a.mem ? mb(a.mem) : "—"));
        put(root, "host-load", h.load == null ? "—" : h.load.toFixed(1) + " / " + h.cores); put(root, "host-mem", h.free ? mb(h.free) + " / " + mb(h.total) : "—");
      }, function () { ["in-on", "in-cpu", "in-mem", "in-model", "app", "host-load", "host-mem"].forEach(function (k) { put(root, k, "—"); }); });
    }

    // the page was drawn: its figures come alive, and its fields are wired. The figures of the page before it are let go
    // (`words`: what stands in the play box, `pulling`: a slider in his hand — neither is taken from him by a page drawn again)
    var big = null, words = "", pulling = false, shown = "";
    function held() { return pulling; }
    function drawn(root, page) {
      var was = shown; shown = page || ""; if (page === "studio" && (was !== "studio" || !seenLooks)) { seenLooks = !!cfg.looks; openStudio(); }
      pulling = false; if (page !== "body") words = "";
      cards.forEach(function (c) { c.stop(); }); cards = []; clearInterval(timer); g.cancelAnimationFrame(beat); big = null; before = null;
      if (!ready || !root || !page) return;
      var one = page.indexOf("move-") === 0 || page === "load";
      root.querySelectorAll("[data-fig]").forEach(function (e) { if (!one) return; var m = mountIn(e); m.show(e.dataset.fig, +e.dataset.v); cards.push(m); });
      // a way is seen between movements: he goes from one to another, each time by the version beside him
      root.querySelectorAll("[data-way]").forEach(function (e) { var use = Object.assign({}, cfg.use); use[e.dataset.way] = +e.dataset.v; var m = B.mount(e, { base: cfg.base, span: cfg.span, use: use }); m.move("done"); cards.push(m); });
      if (page === "load") { if (reads && cfg.on) B.run(g.AzariaBodyModel, "u", L("מה השעה", "What time is it")); measure(root); timer = setInterval(function () { if (!document.hidden) measure(root); }, 2000); }
      if (page !== "body") return;
      var at = root.querySelector("[data-big]"); if (!at) return;
      big = B.mount(at, { base: cfg.base, span: cfg.span, use: cfg.use, onmove: function (id) { tell("move", id ? L(NAMES[id][0], NAMES[id][1]) : L("עומד", "Stands")); } }); cards.push(big);
      function tell(k, t) { var e = root.querySelector('[data-r="' + k + '"]'); if (e) e.textContent = t; }
      (function tick() { if (!big) return; var p = big.pulse(), f = p.phase % 1; tell("bpm", String(Math.round(p.bpm))); var h = root.querySelector('[data-r="heart"]'); if (h) h.style.setProperty("--h", Math.max(0, 1 - f * 3).toFixed(2)); beat = g.requestAnimationFrame(tick); })();
      var box = root.querySelector(".bd-say"), wait = 0;
      box.value = words; if (words) say(words);
      box.addEventListener("input", function () { words = box.value; clearTimeout(wait); wait = setTimeout(function () { say(box.value); }, /\s$/.test(box.value) ? 30 : 220); });
      root.querySelectorAll("input[type=range][data-body]").forEach(function (s) {
        var k = s.dataset.body;
        s.addEventListener("input", function () { var v = +s.value, c = Object.assign({}, cfg); c[k] = v; big.set(k, v); root.querySelector('[data-said="' + k + '"]').textContent = k === "base" ? v + L(" בדקה", " a minute") : spanSaid(v); root.querySelector('[data-under="span"]').textContent = rangeSaid(c.base, c.span); });
        s.addEventListener("pointerdown", function () { pulling = true; });
        ["pointerup", "pointercancel", "blur"].forEach(function (e) { s.addEventListener(e, function () { if (pulling) { pulling = false; setTimeout(x.redraw, 0); } }); });
        s.addEventListener("change", function () { var p = {}; p[k] = +s.value; save(p); });
      });
    }
    function say(text) {
      if (!big) return;
      if (!String(text).trim()) { big.rest(); return; }
      if (reads) big.hear("u", text);
      var e = big && document.querySelector('.cfg [data-r="why"]'); if (e) e.textContent = L("קרא: ", "Read: ") + "«" + (text.length > 42 ? text.slice(0, 40) + "…" : text) + "»";
    }
    // a press in the settings: `body:<what>`. true when it was ours
    function act(v) {
      if (v.indexOf("body:") !== 0) return false;
      var p = v.split(":");
      if (p[1] === "studio") openStudio();
      else if (p[1] === "say") say(v.slice(9));
      else if (p[1] === "use") { var use = {}; use[p[2]] = +p[3]; save({ use: use }); }
      else if (p[1] === "new") x.ask(p[2] ? L("עזריה בגוף: לדייק את התנועה «" + NAMES[p[2]][0] + "», לפי ההליך, כגרסה חדשה. מה לשנות: ", "Azaria's body: refine the movement “" + NAMES[p[2]][1] + "”, by the procedure, as a new version. What to change: ") : L("עזריה בגוף: תנועה חדשה, לפי ההליך. מה הוא עושה, ועל אילו מילים: ", "Azaria's body: a new movement, by the procedure. What he does, and on which words: "));
      else if (p[1] in { on: 1, typing: 1, work: 1 }) { var d = {}; d[p[1]] = !cfg[p[1]]; save(d); }
      return true;
    }
    return { ready: ready, reads: reads, cfg: function () { return cfg; }, read: read, heard: heard, event: event, stream: stream, figure: figure, pages: pages, drawn: drawn, act: act, tellCfg: tellCfg, held: held, studio: openStudio, inStudio: function () { return studio && studio.page; } };
  };
  g.AzariaBodyUi.stepSaid = stepSaid; g.AzariaBodyUi.firstSaid = firstSaid; g.AzariaBodyUi.NAMES = NAMES; g.AzariaBodyUi.WHEN = WHEN;
})(typeof window !== "undefined" ? window : globalThis);
