/* «הטלפון» — the screen of apps/phone (DGO-3686): the device, its screen, a message or a call, and the log.
 *
 * Embedded under the console at /a/phone/: every address is relative (api/…), read off where the page is.
 * What reaches a person — a message, a call — is confirmed with its facts first (to whom, what), never sent
 * by one tap. A refusal is said in the owner's words with its cause: what he has not allowed names which,
 * and where he allows it (the phone's own «הטלפון» screen, dgo://phone).
 */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var api = function (path) { return "api/" + path; };

  // every name the engine speaks, in the office's words — the key stays in the title
  var NET = { wifi: "Wi-Fi", cellular: "סלולרי", ethernet: "כבל", other: "רשת אחרת", none: "אין רשת" };
  var OP = {
    "sms.send": "שליחת SMS", "sms.list": "קריאת הודעות", call: "חיוג", "call.end": "ניתוק", calls: "יומן שיחות",
    apps: "רשימת היישומים", "app.open": "פתיחת יישום", screen: "צילום מסך", "screen.read": "קריאת המסך",
    tap: "הקשה", swipe: "גלילה", type: "הקלדה", key: "מקש", give: "מי שולט בטלפון",
    // what Azaria at a press asks of the phone (DGO-4374) — the log names the act, never the name, the place or the words
    "contacts.find": "חיפוש איש קשר", location: "מיקום הטלפון", remind: "תזכורת", reminders: "רשימת התזכורות",
    "reminder.cancel": "ביטול תזכורת", navigate: "פתיחת ניווט", "app.ask": "בקשה מיישום", tile: "יישום ללשכות"
  };
  var CODE = {
    permission: "הבעלים לא אישר", rate: "יותר מדי בדקה", bridge: "היישום לא רץ בטלפון",
    unsupported: "האנדרואיד הזה לא יכול", input: "בקשה שגויה", failed: "נכשל",
    pending: "ממתין לאישור הרשת", busy: "הטלפון היה עסוק", asked: "התבקש, בלי תשובה",
    declined: "לא אושר בטלפון"
  };
  // not failures: what happened is not known yet, and the row says so in its own colour
  var UNSURE = {pending: true, asked: true};
  var GIVES = [["sms", "הודעות SMS"], ["calls", "שיחות"], ["control", "שליטה בטלפון"],
    ["contacts", "אנשי קשר"], ["location", "מיקום"], ["reminders", "תזכורות"]];

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function ltr(text, mono) { return el("span", "ltr" + (mono ? " mono" : ""), text); }
  function note(where, kind, text) {
    where.textContent = "";
    if (text) where.appendChild(el("div", "note" + (kind ? " " + kind : ""), text));
  }
  function when(iso) {
    var d = new Date(iso);
    if (isNaN(d)) return "";
    var p = function (n) { return (n < 10 ? "0" : "") + n; };
    return p(d.getDate()) + "." + p(d.getMonth() + 1) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
  }

  // one ask of the office: its JSON, or a sentence that names the cause
  function ask(path, body) {
    var opt = { headers: { Accept: "application/json" }, credentials: "same-origin" };
    if (body !== undefined) {
      opt.method = "POST";
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(body);
    }
    return fetch(api(path), opt).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (r.ok) return j;
        var e = new Error(j.error || ("הלשכה ענתה " + r.status));
        e.code = j.code || "";
        e.needs = j.needs || "";
        throw e;
      });
    }, function () {
      throw new Error("הלשכה שבטלפון לא ענתה. בדקו שהיישום פתוח ושיש קישור אליו.");
    });
  }
  function busy(btn, on) {
    btn.disabled = on;
    if (on) { btn.dataset.say = btn.textContent; btn.textContent = "רגע…"; }
    else if (btn.dataset.say) { btn.textContent = btn.dataset.say; }
  }

  // ── the phone's own «הטלפון» screen ────────────────────────────────────────────────────────────
  // dgo://phone is PhoneActivity in the Android app; the app's WebView hands a dgo:// address to the phone
  // (OfficeActivity.open). On the owner's phone the link did nothing (msg 6121, DGO-3805), while his app HAS the
  // screen: the refusal on that same page, «מדליקים אותה במסך «הטלפון» שבמכשיר (הגדרות ← נגישות)», is Phone.java's,
  // which came with PhoneActivity in one commit (cd8d8205b). This page runs inside the console's frame, and the one
  // difference from the office's dgo:// links that do open from that frame (platform-base/app-management/core/serve.go,
  // dgo://status) is target="_top": the TOP frame goes to the address. On a phone only — on a computer the link
  // has nowhere to go, and Firefox would put its error page over the whole console.
  // When the screen still does not open, the page says so where the link is, with the way that needs no link
  // (Android's own accessibility settings), instead of a tap that does nothing. «Opened» is this frame losing
  // the focus the tap gave it, or the page being hidden; on a slow phone that can come late, so a note already
  // shown is taken back when it does. The device card is drawn again every 15 s: the note is drawn with it
  // for a minute (notOpenedUntil), so it stays long enough to be read.
  var ANDROID = /Android/.test(navigator.userAgent);
  var NOT_OPENED = "מסך «הטלפון» לא נפתח. אפשר להגיע לאותו מקום בלי הקישור: בהגדרות של אנדרואיד ← נגישות ← " +
    "«שליטה בטלפון» (לפעמים תחת «יישומים שהורדו»). ההודעות והשיחות: הגדרות ← יישומים ← DGO ← הרשאות.";
  var notOpenedUntil = 0;
  // Android 13+ greys the switch of an accessibility service in an app installed outside Play («הגדרה מוגבלת»)
  // until the owner allows it on the app's own settings page; nothing on the switch says where.
  var RESTRICTED = "המתג של «שליטה בטלפון» אפור ונכתב «הגדרה מוגבלת»? אנדרואיד חוסם כך יישום שלא הותקן מ-Play: " +
    "לחיצה ארוכה על הסמל של DGO ← «פרטי היישום» ← ⋮ למעלה ← «אישור הגדרות מוגבלות», ואז חוזרים למתג.";
  function notOpenedNote(where) {
    if (Date.now() < notOpenedUntil && !where.querySelector(".note.not-opened")) where.appendChild(el("div", "note bad not-opened", NOT_OPENED));
  }
  function phoneScreenLink() {
    if (!ANDROID) return el("span", "", "מסך «הטלפון» שבטלפון עצמו, ביישום DGO");
    var link = el("a", "", "מסך «הטלפון» במכשיר");
    link.href = "dgo://phone";
    link.target = "_top";
    link.addEventListener("click", function () {
      // (Not the top window's blur: a tap inside this frame moves the focus into it, which blurs the top by itself.)
      var left = false, over = null;
      var stop = function () {
        clearTimeout(over);
        window.removeEventListener("blur", gone);
        window.removeEventListener("pagehide", gone);
        document.removeEventListener("visibilitychange", gone);
      };
      var gone = function () {
        left = true;
        stop();
        notOpenedUntil = 0;
        var shown = document.querySelector(".note.not-opened");
        if (shown) shown.remove();
      };
      window.addEventListener("blur", gone);
      window.addEventListener("pagehide", gone);
      document.addEventListener("visibilitychange", gone);
      setTimeout(function () {
        if (left || document.visibilityState === "hidden") return;
        notOpenedUntil = Date.now() + 60000;
        notOpenedNote($("device-body"));
      }, 2500);
      over = setTimeout(stop, 10000);              // a screen that opens after 10 s is not this tap's
    });
    return link;
  }

  // ── the device ─────────────────────────────────────────────────────────────────────────────────
  function device() {
    return ask("status").then(function (s) {
      var body = $("device-body");
      body.textContent = "";
      var dl = el("dl");
      var fact = function (k, v) { dl.appendChild(el("dt", "", k)); var dd = el("dd"); dd.appendChild(v); dl.appendChild(dd); };
      fact("דגם", ltr(s.model || ""));
      fact("אנדרואיד", ltr(String(s.android || "")));
      if (s.battery != null) fact("סוללה", el("span", "", s.battery + "%" + (s.charging ? " · בטעינה" : "")));
      fact("רשת", el("span", "", (NET[s.network] || s.network || "") + (s.operator ? " · " + s.operator : "")));
      body.appendChild(dl);
      var row = el("div", "row");
      var a = s.allowed || {};
      var missing = [];
      GIVES.forEach(function (g) {
        var c = el("span", "chip " + (a[g[0]] ? "ok" : "warn"), g[1] + (a[g[0]] ? " · מאושר" : " · ממתין לאישור"));
        c.title = g[0];
        row.appendChild(c);
        if (!a[g[0]]) missing.push(g[1]);
      });
      body.appendChild(row);
      if (missing.length) {
        var n = el("div", "note");
        n.appendChild(el("span", "", "הבעלים עוד לא אישר: " + missing.join(", ") + ". מאשרים בטלפון עצמו — "));
        n.appendChild(phoneScreenLink());
        if (!a.control && parseInt(s.android, 10) >= 13) n.appendChild(el("div", "restricted", RESTRICTED));
        body.appendChild(n);
        notOpenedNote(body);
      }
    }).catch(function (e) {
      var body = $("device-body");
      body.textContent = "";
      body.appendChild(el("div", "note bad", e.message));
    });
  }

  // ── the screen ─────────────────────────────────────────────────────────────────────────────────
  var shown = "";

  // ── who controls the phone ───────────────────────────────────────────
  // The offices this phone joined, how each one's link stands, and which of them were given the phone.
  // Giving is confirmed with its facts; taking back is one tap — it only ever closes a door.
  var giveTo = null;
  function linkChip(st) {
    if (!st) return el("span", "chip", "אין קישור");
    if (st.up) return el("span", "chip ok", "מחובר");
    var c = el("span", "chip warn", st.carried ? "מתחבר…" : "לא מחובר");
    if (st.error) c.title = st.error;
    return c;
  }
  function giveSettle() {
    giveTo = null;
    $("give-confirm").hidden = true;
  }
  function setGiven(office, on, btn) {
    if (btn) busy(btn, true);
    return ask("give", { office: office, on: on }).then(function () {
      note($("give-note"), "ok", on ? "הלשכה קיבלה שליטה בטלפון." : "השליטה נלקחה מהלשכה.");
    }, function (e) { note($("give-note"), "bad", e.message); }).then(function () {
      if (btn) busy(btn, false);
      giveSettle();
      peers();
      logRows();
    });
  }
  function peers() {
    return ask("give").then(function (j) {
      var card = $("give");
      if (j.remote) { card.hidden = true; return; } // seen from another office: decided on the phone alone
      card.hidden = false;
      var body = $("give-body");
      body.textContent = "";
      if (j.error) body.appendChild(el("div", "note bad", j.error));
      var list = j.offices || [];
      if (!list.length) {
        body.appendChild(el("p", "", "הטלפון עוד לא צומד לאף לשכה. מצמדים ביישום «הרחבת הלשכה», ואז היא מופיעה כאן."));
        return;
      }
      list.forEach(function (o) {
        var row = el("div", "peer");
        var who = el("div", "who");
        who.appendChild(el("span", "name", o.label || o.office));
        who.appendChild(ltr(o.office, true));
        who.appendChild(linkChip(o.link));
        if (o.given) who.appendChild(el("span", "chip ok", "שולטת בטלפון" + (o.since ? " מאז " + when(o.since * 1000) : "")));
        row.appendChild(who);
        var b = el("button", o.given ? "" : "main", o.given ? "להפסיק את השליטה" : "לתת שליטה");
        b.type = "button";
        b.addEventListener("click", function () {
          note($("give-note"), "", "");
          if (o.given) { setGiven(o.office, false, b); return; }
          giveTo = o.office;
          var facts = $("give-facts");
          facts.textContent = "";
          facts.appendChild(el("span", "", "לתת ללשכה «" + (o.label || o.office) + "» שליטה בטלפון? מי שעובד בה יוכל לשלוח SMS ולחייג מהמספר שלך, לפתוח יישומים ולראות את המסך. כל פעולה נרשמת ביומן."));
          $("give-confirm").hidden = false;
          $("give-yes").focus();
        });
        row.appendChild(b);
        body.appendChild(row);
      });
    }).catch(function (e) {
      $("give").hidden = false;
      var body = $("give-body");
      body.textContent = "";
      body.appendChild(el("div", "note bad", e.message));
    });
  }
  function shoot() {
    var btn = $("shoot");
    busy(btn, true);
    return fetch(api("screen"), { credentials: "same-origin" }).then(function (r) {
      if (!r.ok) {
        return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(j.error || ("הלשכה ענתה " + r.status)); });
      }
      return r.blob();
    }).then(function (png) {
      if (shown) URL.revokeObjectURL(shown);
      shown = URL.createObjectURL(png);
      var img = el("img");
      img.alt = "המסך של הטלפון";
      img.src = shown;
      var box = $("shot");
      box.textContent = "";
      box.appendChild(img);
      note($("screen-note"), "", "");
    }).catch(function (e) {
      note($("screen-note"), "bad", e.message);
    }).then(function () { busy(btn, false); logRows(); });
  }
  // ── the mirror ─────────────────────────────────────────────────────────────
  // The picture asked again as soon as the last one came (Android gives one a second), while this page is seen.
  var living = false;
  function wait(ms) { return new Promise(function (ok) { setTimeout(ok, ms); }); }
  function frame() {
    return fetch(api("screen"), { credentials: "same-origin" }).then(function (r) {
      if (r.ok) return r.blob();
      return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(j.error || ("הלשכה ענתה " + r.status)); });
    }).then(function (png) {
      if (!living) return;
      var old = shown, img = $("shot").querySelector("img");
      shown = URL.createObjectURL(png);
      if (!img) { img = el("img"); img.alt = "המסך של הטלפון"; $("shot").textContent = ""; $("shot").appendChild(img); }
      img.src = shown;
      if (old) URL.revokeObjectURL(old);
    });
  }
  function mirror(on) {
    living = on;
    $("live").setAttribute("aria-pressed", String(on));
    $("live").textContent = on ? "להפסיק את השיקוף" : "שיקוף חי";
    $("shot").classList.toggle("live", on);
    note($("screen-note"), "", "");
    (function next() {
      if (!living) return;
      if (document.visibilityState === "hidden") { wait(1000).then(next); return; }
      frame().then(function () { return wait(400); }).then(next, function (e) { mirror(false); note($("screen-note"), "bad", e.message); });
    })();
  }
  // a tap on the picture is a tap on the phone, at the same place of its real screen
  function tapAt(ev) {
    var img = ev.target;
    if (!living || bringing || img.tagName !== "IMG" || !img.naturalWidth) return;
    var box = img.getBoundingClientRect();
    ask("input", { action: "tap", x: Math.round((ev.clientX - box.left) * img.naturalWidth / box.width),
      y: Math.round((ev.clientY - box.top) * img.naturalHeight / box.height) })
      .catch(function (e) { note($("screen-note"), "bad", e.message); });
  }

  // ── this page as ONE of the phone's apps ────────────────────────────────────
  // A linked office opens «YT Music» or «Waze» as an app of its own (core/tiles.go): the same page, that app brought
  // to the front of the phone, its asks beside the live screen.
  var one = null;
  function whichApp() {
    return ask("tile").then(function (j) { one = j.tile || null; }, function () { one = null; }).then(function () {
      if (!one) return;
      document.body.classList.add("one");
      document.title = one.he;
      $("title").textContent = one.he;
      $("lead").textContent = "על המסך של הטלפון";
      $("uses-title").textContent = "לבקש";
      window.addEventListener("focus", bring);
      return bring();
    });
  }
  // That app in front on the phone, and only then its picture: a frame asked while the phone still shows its own office
  // is refused, and that ends the mirror. Again whenever this window is come back to — another of the phone's apps may
  // have been opened from a window beside it, and a tap here must land in the app named here.
  var bringing = false;
  function bring() {
    if (bringing) return Promise.resolve();
    bringing = true;
    return ask("apps/open", { package: one.package }).then(function () { return wait(900); })
      .then(function () { bringing = false; if (!living) mirror(true); },
        function (e) { bringing = false; note($("screen-note"), "bad", e.message); });
  }

  // ── which apps the linked offices see ──────────────────────────────────────
  function tiles() {
    return Promise.all([ask("tiles"), ask("apps")]).then(function (got) {
      if (got[0].remote) return;                     // decided on the phone alone, as who holds it is
      var body = $("tiles-body"), pick = $("tile-pick"), on = {};
      body.textContent = "";
      (got[0].tiles || []).forEach(function (t) {
        on[t.package] = true;
        var c = el("span", "chip ok", t.he);
        if (t.added) {
          var off = el("button", "", "✕");
          off.type = "button";
          off.title = "להסיר את " + t.he;
          off.setAttribute("aria-label", off.title);
          off.addEventListener("click", function () { setTile(t.package, false, off); });
          c.appendChild(off);
        }
        body.appendChild(c);
      });
      pick.textContent = "";
      (got[1].apps || []).forEach(function (a) {
        if (on[a.package]) return;
        var o = el("option", "", a.name);
        o.value = a.package;
        pick.appendChild(o);
      });
      $("tiles").hidden = false;
    }).catch(function () { $("tiles").hidden = true; });
  }
  function setTile(pkg, on, btn) {
    busy(btn, true);
    ask("tiles", { package: pkg, on: on }).then(function () {
      note($("tiles-note"), "ok", on ? "נוסף. הלשכות המקושרות יראו אותו בתוך כמה דקות." : "הוסר.");
    }, function (e) { note($("tiles-note"), "bad", e.message); }).then(function () { busy(btn, false); tiles(); logRows(); });
  }

  // ── the apps that can be asked for something ───────────────────────────────
  // Drawn from the core's own table (GET /api/use): an app added there is here with no line of its own.
  function uses() {
    return ask("use").then(function (j) {
      var body = $("uses-body");
      body.textContent = "";
      (j.apps || []).filter(function (a) { return !one || a.package === one.package; }).forEach(function (a) {
        var tile = el("form", "use"), head = el("div", "head"), names = Object.keys(a.acts || {});
        tile.autocomplete = "off";
        head.appendChild(el("span", "name", a.he));
        var open = el("button", "", "לפתוח");
        open.type = "button";
        open.title = a.package;
        var done = function (btn, run, say) {
          busy(btn, true);
          run.then(function () { note($("uses-note"), "ok", say); if (!living && !ANDROID) mirror(true); },
            function (e) { note($("uses-note"), "bad", e.message); }).then(function () { busy(btn, false); logRows(); });
        };
        open.addEventListener("click", function () { done(open, ask("apps/open", { package: a.package }), a.he + " נפתח בטלפון."); });
        head.appendChild(open);
        tile.appendChild(head);
        if (names.length) {
          var q = el("input");
          q.maxLength = 500;
          q.placeholder = "מה לבקש מ" + a.he;
          q.setAttribute("aria-label", "מה לבקש מ" + a.he);
          tile.appendChild(q);
          var row = el("div", "row");
          names.forEach(function (n, i) {
            var b = el("button", i ? "" : "main", a.acts[n].he), bare = !!a.acts[n].bare;
            b.type = i ? "button" : "submit";
            var go = function (ev) {
              ev.preventDefault();
              if (!bare && !q.value.trim()) { q.focus(); return; }
              done(b, ask("use", { app: a.id, act: n, q: bare ? "" : q.value }), a.he + ": הבקשה הגיעה לטלפון.");
            };
            if (i) b.addEventListener("click", go); else tile.addEventListener("submit", go);
            row.appendChild(b);
          });
          tile.appendChild(row);
        }
        body.appendChild(tile);
      });
      $("uses").hidden = !body.childNodes.length;
    }, function () { $("uses").hidden = true; });
  }

  function key(name, btn) {
    busy(btn, true);
    ask("input", { action: "key", key: name }).then(function () {
      return new Promise(function (ok) { setTimeout(ok, 700); }).then(shoot);
    }, function (e) { note($("screen-note"), "bad", e.message); }).then(function () { busy(btn, false); });
  }
  function apps() {
    var box = $("apps");
    if (!box.hidden) { box.hidden = true; return; }
    var btn = $("apps-show");
    busy(btn, true);
    ask("apps").then(function (j) {
      box.textContent = "";
      (j.apps || []).forEach(function (a) {
        var b = el("button", "", a.name);
        b.type = "button";
        b.title = a.package;
        b.addEventListener("click", function () {
          busy(b, true);
          ask("apps/open", { package: a.package }).then(function () {
            return new Promise(function (ok) { setTimeout(ok, 1200); }).then(shoot);
          }, function (e) { note($("screen-note"), "bad", e.message); }).then(function () { busy(b, false); });
        });
        box.appendChild(b);
      });
      if (!box.childNodes.length) box.appendChild(el("span", "muted", "הטלפון לא החזיר יישומים"));
      box.hidden = false;
    }, function (e) { note($("screen-note"), "bad", e.message); }).then(function () { busy(btn, false); });
  }

  // ── a message, a call ──────────────────────────────────────────────────────────────────────────
  var pending = null;
  function confirm(facts, run) {
    pending = run;
    var box = $("confirm-facts");
    box.textContent = "";
    facts.forEach(function (f) {
      var line = el("div");
      line.appendChild(el("span", "muted", f[0] + ": "));
      line.appendChild(f[2] ? ltr(f[1], true) : el("span", "", f[1]));
      box.appendChild(line);
    });
    $("confirm").hidden = false;
    $("ask").hidden = true;
  }
  function settle() {
    pending = null;
    $("confirm").hidden = true;
    $("ask").hidden = false;
  }
  function reach(path, body, done) {
    var yes = $("yes");
    busy(yes, true);
    ask(path, body).then(function (j) {
      note($("reach-note"), "ok", done(j));
    }, function (e) {
      note($("reach-note"), "bad", e.message);
    }).then(function () { busy(yes, false); settle(); logRows(); });
  }

  // ── the log ────────────────────────────────────────────────────────────────────────────────────
  function logRows() {
    return ask("log?limit=30").then(function (j) {
      var rows = $("log-rows");
      rows.textContent = "";
      (j.log || []).forEach(function (r) {
        var tr = el("tr");
        var cell = function (label, node, cls) {
          var td = el("td", cls || "");
          td.dataset.l = label;
          td.appendChild(node);
          tr.appendChild(td);
        };
        cell("מתי", ltr(when(r.at)), "when");
        cell("מי ביקש", r.who === "local" ? el("span", "", "מהטלפון") : ltr(r.who || ""));
        var op = el("span", "", OP[r.op] || r.op);
        op.title = r.op;
        cell("מה", op);
        cell("על מה", r.what ? ltr(r.what, true) : el("span", "muted", ""));
        var end = el("span", "chip " + (r.ok ? "ok" : UNSURE[r.code] ? "warn" : "bad"), r.ok ? "בוצע" : (CODE[r.code] || "נכשל"));
        if (r.code) end.title = r.code;
        cell("איך נגמר", end);
        rows.appendChild(tr);
      });
      if (!rows.childNodes.length) {
        var tr = el("tr"), td = el("td", "muted", "עוד לא התבקשה מהטלפון שום פעולה.");
        td.colSpan = 5;
        tr.appendChild(td);
        rows.appendChild(tr);
      }
    }).catch(function (e) {
      var rows = $("log-rows");
      rows.textContent = "";
      var tr = el("tr"), td = el("td", "", "");
      td.colSpan = 5;
      td.appendChild(el("div", "note bad", e.message));
      tr.appendChild(td);
      rows.appendChild(tr);
    });
  }

  // ── wiring ─────────────────────────────────────────────────────────────────────────────────────
  $("shoot").addEventListener("click", shoot);
  $("live").addEventListener("click", function () { mirror(!living); });
  $("shot").addEventListener("click", tapAt);
  $("key-home").addEventListener("click", function () { key("home", $("key-home")); });
  $("key-back").addEventListener("click", function () { key("back", $("key-back")); });
  $("apps-show").addEventListener("click", apps);
  $("send").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var to = $("to").value.trim(), text = $("text").value.trim();
    if (!to || !text) { note($("reach-note"), "", "צריך מספר והודעה."); return; }
    confirm([["לשלוח SMS אל", to, true], ["ההודעה", text]], function () {
      reach("sms/send", { to: to, text: text }, function (j) {
        return "ההודעה נשלחה אל " + (j.to || to) + (j.parts > 1 ? " (" + j.parts + " חלקים)" : "") + ".";
      });
    });
  });
  $("call").addEventListener("click", function () {
    var to = $("to").value.trim();
    if (!to) { note($("reach-note"), "", "צריך מספר."); return; }
    confirm([["לחייג מהטלפון אל", to, true]], function () {
      reach("call", { to: to }, function (j) { return "הטלפון מחייג אל " + (j.calling || to) + "."; });
    });
  });
  $("hangup").addEventListener("click", function () {
    var btn = $("hangup");
    busy(btn, true);
    ask("call/end", {}).then(function (j) {
      note($("reach-note"), j.ended ? "ok" : "", j.ended ? "השיחה נותקה." : "לא הייתה שיחה לנתק.");
    }, function (e) { note($("reach-note"), "bad", e.message); }).then(function () { busy(btn, false); logRows(); });
  });
  $("yes").addEventListener("click", function () { if (pending) pending(); });
  $("no").addEventListener("click", settle);
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    if (pending) settle();
    if (giveTo) giveSettle();
  });
  $("give-yes").addEventListener("click", function () { if (giveTo) setGiven(giveTo, true, $("give-yes")); });
  $("give-no").addEventListener("click", giveSettle);

  $("tile-add").addEventListener("click", function () { if ($("tile-pick").value) setTile($("tile-pick").value, true, $("tile-add")); });

  whichApp().then(uses);
  device();
  tiles();
  peers();
  logRows();
  setInterval(device, 15000);
  setInterval(function () { if (!giveTo) peers(); }, 15000);
})();
