// «019sms» — the screens. Every button calls the same route the CLI and the API call (app.py, area.py).
//
// THE ADDRESS IS THE STATE (context/dgo/build-your-first-app.md): each screen is `<mount><name>`, read on load and
// written when it opens — so a screen, a list or a message can be linked.

/* @bina-ask:start */
var binaAsk, binaTell;
(function () {
  var doc = document;
  // the office's language (DGO-3313): the page's `L` from the bina-lang runtime when it has one, else the Hebrew
  function L(he, en) { try { return typeof window.L === "function" ? window.L(he, en) : he; } catch (e) { return he; } }
  var CSS = ".bask{position:fixed;inset:0;z-index:2147483000;display:grid;grid-template:minmax(0,1fr)/minmax(0,1fr);place-items:center;padding:16px;background:var(--scrim)}"
    + ".bask-card{display:flex;flex-direction:column;width:min(440px,100%);max-height:100%;overflow:auto;box-sizing:border-box;background:var(--surface);color:var(--ink);border:1px solid var(--line);border-radius:16px;padding:20px;box-shadow:var(--shadow-lg);font:14px/1.5 var(--font,system-ui,sans-serif);text-align:start;outline:0}"
    + ".bask-card h2{margin:0 0 8px;font-size:16px;font-weight:800;line-height:1.35}"
    + ".bask-read{overflow:auto}.bask-read:not(:empty){min-height:19px}"   // never squeezed to nothing: a line of it stays, and past that the card itself scrolls
    + ".bask-card p{margin:0 0 6px;font-size:13px;color:var(--muted)}"
    + ".bask-read p:last-child{margin:0}"
    + ".bask-facts{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;margin:10px 0 0;padding:10px 12px;background:var(--surface-2);border:1px solid var(--line);border-radius:9px}"
    + ".bask-facts dt{color:var(--muted);font-size:11px;font-weight:600;line-height:1.7}"
    + ".bask-facts dd{margin:0;font-size:12.5px;font-weight:600;overflow-wrap:anywhere;unicode-bidi:plaintext;text-align:right}"
    + ".bask-card[dir=ltr] .bask-facts dd{text-align:left}"   // an English office's card (not `start`: with plaintext each value would pick its own side)
    + ".bask-field{display:grid;gap:5px;margin-top:10px;font-size:12px;font-weight:600;color:var(--muted)}"
    + ".bask-field input{font:inherit;font-size:13px;font-weight:400;height:36px;padding:0 10px;border:1px solid var(--line);border-radius:9px;background:var(--surface);color:var(--ink)}"
    + ".bask-said{margin-top:10px;padding:8px 12px;border-radius:9px;border-inline-start:4px solid var(--red);background:color-mix(in srgb,var(--red) 14%,var(--surface));font-size:12.5px;overflow-wrap:anywhere}"
    + ".bask-said:empty{display:none}"
    + ".bask-acts{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}"
    + ".bask-btn{height:34px;padding:0 16px;border-radius:9px;border:1px solid var(--line);background:transparent;color:var(--ink);font:inherit;font-size:13px;font-weight:700;cursor:pointer}"
    + ".bask-btn.primary{background:var(--accent);border-color:transparent;color:var(--accent-ink)}"
    + ".bask-btn.danger{background:var(--red);border-color:transparent;color:var(--surface)}"
    + ".bask-btn:disabled{opacity:.5;cursor:default}"
    + ".bask-field input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}"
    + "@media (pointer:coarse){.bask-btn{height:44px}.bask-field input{height:44px}}"
    + "@media (max-height:399px){.bask{padding:8px}.bask-card{padding:12px}.bask-acts{margin-top:10px}}"   // the side menu's own short frame
    + "#bina-tell{position:fixed;inset-block-end:16px;inset-inline-start:16px;z-index:2147483001;display:grid;gap:8px;max-width:min(420px,calc(100vw - 32px))}"
    + "#bina-tell[data-at~=top]{inset-block-start:16px;inset-block-end:auto}#bina-tell[data-at~=end]{inset-inline-start:auto;inset-inline-end:16px}"   // where it covers nothing (place())
    + ".btell{--c:var(--ok);padding:10px 14px;border-radius:12px;background:color-mix(in srgb,var(--c) 14%,var(--surface));color:var(--ink);border:1px solid color-mix(in srgb,var(--c) 38%,var(--surface));border-inline-start:4px solid var(--c);font:13px/1.45 var(--font,system-ui,sans-serif);box-shadow:var(--shadow-lg);cursor:pointer;text-align:start}"
    + ".btell.warn{--c:var(--lime)}.btell.bad{--c:var(--red)}"   // --ok and --red, not the bare hues: they are the steps that are lifted on the dark ground
    + ".btell small{display:block;margin-top:2px;font-size:11.5px;color:var(--muted);overflow-wrap:anywhere;unicode-bidi:plaintext}"
    + ".btell button{margin-inline-start:12px;padding:0;border:0;background:none;font:inherit;font-weight:800;color:var(--blue);text-decoration:underline;cursor:pointer}";

  function el(tag, cls, text) {
    var n = doc.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function style() {
    if (doc.getElementById("bina-ask-css")) return;
    var s = el("style", "", CSS);
    s.id = "bina-ask-css";
    doc.head.appendChild(s);
  }

  binaAsk = function (q) {
    style();
    return new Promise(function (resolve) {
      var back = doc.activeElement, field = null, must = q.input && q.input.must;
      var scrim = el("div", "bask"), card = el("div", "bask-card"), read = el("div", "bask-read"), said = el("div", "bask-said");
      card.setAttribute("role", "alertdialog");
      card.setAttribute("aria-modal", "true");
      card.setAttribute("dir", (doc.documentElement && doc.documentElement.getAttribute("dir")) || "rtl");   // the page's
      card.setAttribute("tabindex", "-1");
      said.setAttribute("role", "alert");
      card.appendChild(el("h2", "", q.title));
      card.appendChild(read);
      String(q.body || "").split(/\n+/).forEach(function (line) { if (line.trim()) read.appendChild(el("p", "", line)); });
      if (q.facts && q.facts.length) {
        var dl = el("dl", "bask-facts");
        q.facts.forEach(function (f) { dl.appendChild(el("dt", "", f[0])); dl.appendChild(el("dd", "", f[1])); });
        read.appendChild(dl);
      }
      if (q.input) {
        var lab = el("label", "bask-field", q.input.label || "");
        field = el("input");
        field.value = q.input.value || "";
        if (q.input.dir) field.setAttribute("dir", q.input.dir);
        lab.appendChild(field);
        card.appendChild(lab);
      }
      var acts = el("div", "bask-acts"), no = el("button", "bask-btn", q.cancel || L("ביטול", "Cancel")),
          yes = el("button", "bask-btn " + (q.danger ? "danger" : "primary"), q.ok || L("אישור", "OK"));
      no.setAttribute("type", "button");
      yes.setAttribute("type", "button");
      acts.appendChild(no);
      acts.appendChild(yes);
      card.appendChild(said);
      card.appendChild(acts);
      scrim.appendChild(card);
      doc.body.appendChild(scrim);

      // (without case: a phone writes «Delete all» where the label shows «delete all»; Hebrew has none — a caller
      // whose service compares exactly sends its own word, not the typed one)
      function fit() { if (must) yes.disabled = field.value.trim().toLowerCase() !== String(must).toLowerCase(); }
      function home() { (field || (q.danger ? no : yes)).focus(); }
      function done(v) {
        doc.removeEventListener("keydown", key, true);
        scrim.remove();
        if (back && back.focus) back.focus();
        resolve(v);
      }
      function cancel() { if (!no.disabled) done(field ? null : false); }
      function agree() {
        if (yes.disabled) return;
        var v = field ? field.value : true;
        if (!q.run) return done(v);
        yes.disabled = no.disabled = true;                // in flight: busy, and there is nothing left to cancel
        yes.textContent = L("מבצע…", "Working…");
        said.textContent = "";
        card.focus();
        Promise.resolve(v).then(q.run).then(function () { done(v); }, function (e) {
          yes.textContent = q.ok || L("אישור", "OK");
          yes.disabled = no.disabled = false;
          fit();
          said.textContent = (e && e.message) || L("הפעולה נכשלה", "The action failed");
          home();
        });
      }
      function key(e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); }
        else if (e.key === "Enter" && field && doc.activeElement === field) { e.preventDefault(); agree(); }
        else if (e.key === "Tab") {                       // the page behind is not reachable while asked
          var ring = [field, no, yes].filter(function (n) { return n && !n.disabled; });
          var i = ring.indexOf(doc.activeElement);
          e.preventDefault();
          if (ring.length) ring[(i + (e.shiftKey ? ring.length - 1 : 1)) % ring.length].focus();
        }
        else if (/^(Arrow|Page)(Up|Down)$/.test(e.key) && doc.activeElement !== field && read.scrollHeight > read.clientHeight) {
          e.preventDefault();                               // the focus lives on the buttons, outside what scrolls
          read.scrollTop += (/Up$/.test(e.key) ? -1 : 1) * (/^Page/.test(e.key) ? read.clientHeight : 40);
        }
      }
      yes.addEventListener("click", agree);
      no.addEventListener("click", cancel);
      scrim.addEventListener("mousedown", function (e) { if (e.target === scrim) cancel(); });
      if (field) field.addEventListener("input", fit);
      doc.addEventListener("keydown", key, true);
      fit();
      home();
    });
  };

  // The notice never sits on a control of the page (DGO-618): it keeps its corner while that covers nothing, and
  // otherwise takes the first corner that does — at every frame size, a desktop window of 380 x 260 included,
  // where the bottom corner is where a window keeps its buttons. With no corner free at its full width, the corners
  // again at two thirds and at half of it (a narrower notice fits over a title, beside a window's ✕); with none
  // free at all, the place that covers fewest.
  var CONTROLS = "button,a[href],input:not([type=hidden]),select,textarea,summary,[role=button],[tabindex]:not([tabindex='-1'])";
  function covered(box) {
    var b = box.getBoundingClientRect(), n = 0;
    if (b.width < 2 || b.height < 2) return 0;
    doc.querySelectorAll(CONTROLS).forEach(function (c) {
      var r = c.getBoundingClientRect();     // the cheap test first: on a screen of thousands of rows most are far away
      if (Math.min(b.right, r.right) - Math.max(b.left, r.left) <= 1 || Math.min(b.bottom, r.bottom) - Math.max(b.top, r.top) <= 1) return;
      // inside the notice, in a part of the page made inert (a window the page put over it), or not drawn: not a control here
      if (box.contains(c) || c.closest("[inert]") || (c.checkVisibility && !c.checkVisibility({ checkVisibilityCSS: true }))) return;
      n++;
    });
    return n;
  }
  function put(box, at, w) {
    if (at) box.setAttribute("data-at", at); else box.removeAttribute("data-at");
    box.style.maxWidth = w;
    // a top spot lets go of the bottom, written on the element: a page's own rule that lifts the notice off its bar
    // (`body:has(…) #bina-tell{inset-block-end:…}`) out-ranks the attribute, and the box stretched to the full height
    box.style.insetBlockEnd = at.indexOf("top") < 0 ? "" : "auto";
  }
  function place(box) {
    var best = null;
    ["", "min(280px,calc((100vw - 32px) * .66))", "min(210px,calc((100vw - 32px) * .5))"].some(function (w) {
      return ["", "end", "top", "top end"].some(function (at) {
        put(box, at, w);
        var n = covered(box);
        if (!best || n < best.n) best = { at: at, w: w, n: n };
        return n === 0;
      });
    });
    put(box, best.at, best.w);
  }
  var placing = 0;
  function replace() { var box = doc.getElementById("bina-tell"); if (box && box.firstChild) place(box); }
  window.addEventListener("resize", function () { clearTimeout(placing); placing = setTimeout(replace, 120); });

  // The third word is how long the notice stays (ms) — or what more it carries: { ms, more, act, stay }.
  //   more  the service's own sentence, on a line of its own under the notice's words
  //   act   [label, fn] — one way on from the notice (an undo, a refresh): pressing it runs fn and takes the notice down
  //   stay  no clock: the notice is there until it is pressed
  binaTell = function (text, kind, opt) {
    style();
    var o = opt && typeof opt === "object" ? opt : { ms: opt };
    var box = doc.getElementById("bina-tell");
    if (!box) { box = el("div"); box.id = "bina-tell"; doc.body.appendChild(box); }
    var n = el("div", "btell " + (kind || "ok"), text);
    n.setAttribute("role", kind === "bad" ? "alert" : "status");
    n.setAttribute("dir", "rtl");
    if (o.more) n.appendChild(el("small", "", o.more));
    if (o.act) {
      var go = el("button", "", o.act[0]);
      go.setAttribute("type", "button");
      go.addEventListener("click", function (e) { e.stopPropagation(); n.remove(); replace(); o.act[1](); });
      n.appendChild(go);
    }
    n.addEventListener("click", function () { n.remove(); replace(); });
    box.appendChild(n);
    place(box);
    if (!o.stay) setTimeout(function () { n.remove(); replace(); }, o.ms || (kind === "bad" ? 9000 : 5200));
    return n;
  };
})();
/* @bina-ask:end */

// ── the address ─────────────────────────────────────────────────────────────────────────────────────────
const TABS = [["", "סקירה"], ["send", "שליחה"], ["reports", "דוחות"], ["contacts", "אנשי קשר"], ["blocked", "חסומים"],
  ["whatsapp", "WhatsApp"], ["settings", "הגדרות"]];
const SCREEN = /(?:(?:message|contacts|send|reports)\/[^/]+|send|reports|contacts|blocked|whatsapp|settings)\/?$/;
// The mount is the path before the screen's own part: `/a/sms-019/` framed, `/` on the app's own host.
const MOUNT = location.pathname.replace(SCREEN, "").replace(/[^/]*$/, "");
const at = (p) => new URL(MOUNT + p, location.origin).toString();
const here = () => decodeURIComponent(location.pathname.slice(MOUNT.length)).replace(/\/$/, "");
const $ = (id) => document.getElementById(id);
const view = $("view");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const newKey = () => "screen-" + ([...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join(""));

async function api(path, body) {
  const opts = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  try {
    const r = await fetch(at("api/" + path), opts);
    return await r.json();
  } catch (e) {
    return {ok: false, state: "app_down", error: ""};
  }
}

// ── words ───────────────────────────────────────────────────────────────────────────────────────────────
const STATES = {
  sent: ["נשלח", "info"], delivered: ["הגיע ליעד", "ok"], undelivered: ["לא הגיע ליעד", "bad"],
  failed: ["נכשל", "bad"], test: ["בדיקה, לא נשלח", "warn"], sent_no_receipt: ["נשלח, ללא אישור מסירה", "info"],
  sending: ["בשליחה", "info"], pending: ["ממתין לאישור", "info"], scheduled: ["מתוזמן", "info"], cancelled: ["בוטל", "warn"],
  unknown: ["לא ידוע אם נשלח", "warn"],
};
const ERR = {
  app_down: "היישום לא עונה", unreachable: "019 לא עונים", vault_unreachable: "«חיבורים ומפתחות» לא עונה",
  vault_refused: "«חיבורים ומפתחות» סירב", credential_missing: "המפתח לא הוגדר", auth_failed: "019 דחו את המפתח",
  ip_not_allowed: "כתובת ה-IP לא מורשית ב-019", rate_limited: "יותר מדי בקשות, אפשר לנסות שוב בעוד רגע",
  no_credit: "אין מספיק יתרה ב-019", not_allowed: "לחשבון ב-019 אין הרשאה לפעולה הזאת", not_allowed_now: "אסור לשלוח בשעה הזאת",
  unverified_source: "שם השולח לא מאושר ב-019", bad_source: "שם השולח או המספר השולח לא תקין", blocked: "כל המספרים חסומים",
  bad_phone: "מספר לא תקין", bad_message: "ההודעה ארוכה או קצרה מדי", bad_input: "משהו בטופס לא תקין", too_many: "יותר מ-500 נמענים בשליחה אחת",
  in_the_past: "המועד שנבחר כבר עבר", already_cancelled: "כבר בוטל", already_sent: "כבר נשלח, אי אפשר לבטל",
  not_cancelled: "019 לא ביטלו", not_found: "לא נמצא", not_in_blacklist: "חלק מהמספרים לא ברשימת החסומים",
  needs_template: "עברו 24 שעות מההודעה האחרונה של הלקוח: צריך לשלוח תבנית", bad_template: "התבנית או המשתנים לא תקינים",
  not_approved: "התבנית עוד לא מאושרת", whatsapp_refused: "WhatsApp סירב", token_required: "צריך טוקן API; סיסמה לא מספיקה",
  key_reused: "הבקשה כבר נשלחה", confirm_needed: "מספר הנמענים השתנה, צריך לבדוק שוב", provider_error: "019 החזירו שגיאה",
  bad_request: "019 לא קיבלו את הבקשה", not_set_up: "לא הוגדר", foreign_request: "הבקשה נדחתה", unknown: "לא ידוע אם נשלח",
};
const TEMPLATE = {approved: ["מאושרת", "ok"], pending: ["ממתינה לאישור", "warn"], rejected: ["נדחתה", "bad"], paused: ["מושהית", "warn"],
  banned: ["חסומה", "bad"], deleted: ["נמחקה", "bad"], flagged: ["מאושרת, מסומנת", "warn"], unknown: ["לא ידוע", "warn"]};
const KIND = {sms: "SMS", bulk: "SMS, טקסט לכל מספר", whatsapp_text: "WhatsApp", whatsapp_template: "תבנית WhatsApp",
  otp_sms: "קוד ב-SMS", otp_whatsapp: "קוד ב-WhatsApp"};
const said = (r) => ERR[r.state] || "הפעולה נכשלה";
const chip = (label, cls) => `<span class="chip ${cls}">${esc(label)}</span>`;
const state = (m) => chip(...(STATES[m.state] || [m.state, "warn"]));
const when = (iso) => {                                        // ours are UTC: shown on the viewer's clock
  const d = new Date(iso || "");
  return isNaN(d) ? "" : d.toLocaleString("he-IL", {dateStyle: "short", timeStyle: "short"});
};
const num = (p) => `<span class="ltr mono">${esc(p)}</span>`;
const day = (back) => { const d = new Date(Date.now() - back * 864e5); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
const bad = (r) => `<div class="note bad">${esc(said(r))}${r.error ? `<div class="muted ltr">${esc(r.error)}</div>` : ""}</div>`;
const table = (heads, rows, empty) => rows.length
  ? `<table class="stack"><thead><tr>${heads.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>` +
    rows.map((r) => `<tr${r.go ? ` data-go="${esc(r.go)}" tabindex="0"` : ""}>` +
      r.cells.map((c, i) => `<td data-l="${esc(heads[i])}">${c ? `<span class="wrap">${c}</span>` : ""}</td>`).join("") + `</tr>`).join("") + `</tbody></table>`
  : `<p class="muted">${esc(empty)}</p>`;
const card = (title, body, id) => `<section class="card"${id ? ` id="${id}"` : ""}><h2>${esc(title)}</h2>${body}</section>`;
const subs = (items) => !items.length ? "" : `<div class="sub">${items.map(([p, t]) => `<a href="${esc(at(p))}" data-nav="${esc(p)}"${here() === p ? ' aria-current="page"' : ""}>${esc(t)}</a>`).join("")}</div>`;
const wait = `<p class="muted">טוען…</p>`;

// a screen's answer that comes after the person left it is dropped
let shown = 0;
async function fill(id, path, draw, body) {
  const mine = shown, box = $(id);
  if (!box) return null;
  const r = await api(path, body);
  if (mine !== shown || !$(id)) return null;
  box.innerHTML = r.ok ? draw(r.data) : bad(r);
  return r;
}
// one change: the button waits, the notice says what happened; `done` runs after a success
async function change(btn, path, body, done, ok) {
  btn.disabled = true;
  const r = await api(path, body);
  btn.disabled = false;
  if (!r.ok) { binaTell(said(r), "bad", {more: r.error || "", stay: true}); return r; }
  binaTell(body.test ? "019 ענו על הבדיקה. דבר לא השתנה" : ok, body.test ? "warn" : "ok");
  if (done) done(r.data);
  return r;
}
// the same, asked first: the question stays open and says why if 019 refuses
async function ask(q, path, body, ok) {
  let last = null;
  const yes = await binaAsk({...q, run: async () => {
    last = await api(path, body);
    if (!last.ok) throw new Error(said(last) + (last.error ? `\n${last.error}` : ""));
  }});
  if (yes) binaTell(body.test ? "019 ענו על הבדיקה. דבר לא השתנה" : ok, body.test ? "warn" : "ok");
  return yes ? last : null;
}
const errorsOf = (d) => { if (d && (d.errors || []).length) binaTell(`019 לא קיבלו ${d.errors.length === 1 ? "מספר אחד" : `${d.errors.length} מהמספרים`}`, "warn", {more: d.errors.join(" · "), stay: true}); };
const TEST = `<label class="check"><input type="checkbox" name="test"> בדיקה בלבד: 019 עונים, ודבר לא קורה</label>`;
const form = (id, fn) => { $(id).onsubmit = (e) => { e.preventDefault(); fn(new FormData(e.target), e.target.querySelector("button.main"), e.target); }; };
const lines = (t) => String(t || "").split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean);

// ── סקירה ───────────────────────────────────────────────────────────────────────────────────────────────
const keyCard = (d) => {
  const c = d.credential || {}, k = d.check || {};
  const missing = (c.missing || []).length ? "חסר: " + c.missing.join(", ") + ". ממלאים פעם אחת ב«חיבורים ומפתחות», בשורה sms-019-api." : "";
  return `<div class="row">${c.set ? chip("מפתח מוגדר", "ok") : chip("המפתח לא הוגדר", "warn")}
    ${k.ok ? chip("נבדק מול 019, תקין", "ok") : chip(ERR[k.state] || "לא נבדק", k.state === "credential_missing" ? "warn" : "bad")}
    ${c.sender ? `<span class="muted">שולח: <b class="ltr">${esc(c.sender)}</b></span>` : ""}
    ${c.username ? `<span class="muted">משתמש: <span class="ltr">${esc(c.username)}</span></span>` : ""}</div>
    <p class="muted">${esc(k.ok ? "נבדק " + when(k.at) : missing)}</p>
    <div class="row"><button type="button" data-check>בדיקה מול 019 עכשיו</button> <a href="/a/connections/" target="_top">«חיבורים ומפתחות»</a></div>`;
};
async function keyInto(id, force) {
  const r = await fill(id, "status" + (force ? "?check=1" : ""), keyCard);
  const b = $(id) && $(id).querySelector("[data-check]");
  if (b) b.onclick = async () => {
    b.disabled = true;
    const k = (((await keyInto(id, true)) || {}).data || {}).check || {};
    if (k.ok) binaTell("019 אישרו את המפתח", "ok"); else binaTell(ERR[k.state] || "הבדיקה נכשלה", k.state === "credential_missing" ? "warn" : "bad", {more: k.error || ""});
  };
  return r;
}
const balances = (b) => {
  const w = b.whatsapp || {};
  const box = (v, l) => `<div class="stat"><div class="big">${esc(v ?? "—")}</div><div class="muted">${esc(l)}</div></div>`;
  return `<div class="stats">${box(b.sms, "יתרת SMS")}${box(b.international, "יתרה בינלאומית (ש״ח)")}${box(w.credits, "קרדיט WhatsApp")}</div>` +
    (w.state !== "ok" ? `<p class="muted">WhatsApp: ${esc(ERR[w.state] || "לא זמין")}</p>` : "");
};
const messageRows = (rows) => table(["מתי", "מספר", "מצב", "הודעה", "הפניה"], rows.map((m) => ({go: "message/" + m.id,
  cells: [esc(when(m.at)), num(m.phone), state(m), esc(m.text.length > 70 ? m.text.slice(0, 70) + "…" : m.text), esc(m.ref || "")]})), "עוד לא נשלחה הודעה");
function home() {
  view.innerHTML = card("יתרה", wait, "bal") + card("המפתח של 019", `<div id="key">${wait}</div>`) +
    card("ההודעות האחרונות", `<div id="last">${wait}</div>`);
  fill("bal", "balance", (b) => `<h2>יתרה</h2>` + balances(b));
  keyInto("key");
  fill("last", "history?n=10", (d) => messageRows(d) + `<p><a href="${esc(at("reports"))}" data-nav="reports">כל ההודעות</a></p>`);
}

// ── שליחה ───────────────────────────────────────────────────────────────────────────────────────────────
const SEND = [["send", "למספר או לכמה"], ["send/bulk", "טקסט לכל מספר"], ["send/campaigns", "שליחות ותזמונים"], ["send/otp", "קוד חד-פעמי"]];
const schedule = `<div class="row end"><label class="field">מועד (ריק: עכשיו)<input type="datetime-local" name="at"></label>
  <label class="field">שם השליחה (לא חובה)<input name="name" maxlength="30" autocomplete="off"></label></div>`;
function sendOne() {
  view.innerHTML = subs(SEND) + card("שליחת SMS", `<form id="f">
    <label class="field">מספרים, אחד בכל שורה<textarea name="phones" class="ltr" inputmode="tel" placeholder="050-1234567"></textarea></label>
    <label class="field">או רשימת אנשי קשר<select name="list"><option value="">ללא</option></select></label>
    <label class="field">שולח<select name="source"><option value="">השם המאושר</option></select></label>
    <label class="field"><span>הודעה <span class="muted" id="len"></span></span><textarea name="text" maxlength="1005" required></textarea></label>
    ${schedule}
    <label class="field">אפשרות הסרה בסוף ההודעה<select name="unsubscribe"><option value="">ללא</option><option value="link">קישור להסרה</option><option value="reply">הסרה ב-SMS חוזר</option></select></label>
    ${TEST}<div class="row"><button class="main">בדיקה לפני שליחה</button></div></form>`) + `<div id="plan"></div>`;
  const t = $("f").elements.text;
  t.oninput = () => { $("len").textContent = `${t.value.length} מתוך 1005`; };
  const mine = shown;
  // msg 3837: a number 019 verified for this account may send instead of the approved name
  api("senders").then((r) => { if (mine === shown && r.ok) $("f").elements.source.insertAdjacentHTML("beforeend", r.data.filter((p) => p.phone).map((p) => `<option value="${esc(p.phone)}">${esc(p.phone)}</option>`).join("")); });
  api("lists").then((r) => { if (mine === shown && r.ok) $("f").elements.list.insertAdjacentHTML("beforeend", r.data.map((l) => `<option value="${esc(l.id)}">${esc(l.name || l.id)} (${l.count})</option>`).join("")); });
  form("f", (fd, btn) => plan({phones: lines(fd.get("phones")), text: fd.get("text"), ...(fd.get("list") ? {lists: [fd.get("list")]} : {}),
    ...(fd.get("source") ? {source: fd.get("source")} : {}),
    ...(fd.get("unsubscribe") ? {unsubscribe: fd.get("unsubscribe")} : {})}, fd, btn));
  planGoesStale();
}
function sendBulk() {
  view.innerHTML = subs(SEND) + card("טקסט אחר לכל מספר", `<form id="f">
    <label class="field">שורה לכל נמען: מספר, פסיק, הודעה<textarea name="rows" required style="min-height:160px" placeholder="0501234567, שלום דנה"></textarea></label>
    ${schedule}${TEST}<div class="row"><button class="main">בדיקה לפני שליחה</button></div></form>`) + `<div id="plan"></div>`;
  form("f", (fd, btn) => plan({messages: fd.get("rows").split("\n").filter((l) => l.trim()).map((l) => {
    const i = l.search(/[,\t]/);
    return {phone: (i < 0 ? l : l.slice(0, i)).trim(), text: i < 0 ? "" : l.slice(i + 1).trim()};
  })}, fd, btn));
  planGoesStale();
}
// the plan on screen is of the form as it was: a change takes it down
function planGoesStale() { $("f").addEventListener("input", () => { $("plan").innerHTML = ""; }); }
async function plan(body, fd, btn) {
  for (const k of ["at", "name"]) if (fd.get(k)) body[k] = fd.get(k);
  const test = Boolean(fd.get("test"));
  btn.disabled = true;
  const r = await api("sms/preview", body);
  btn.disabled = false;
  if (!$("plan")) return;
  if (!r.ok) { $("plan").innerHTML = bad(r); $("plan").scrollIntoView({block: "nearest"}); return; }
  const d = r.data, black = d.blacklist, blocked = !d.invalid.length && d.count > 0;
  const facts = [["נמענים", d.count], ["חלקים (הערכה)", `${d.parts}${d.parts_each > 1 ? ` (עד ${d.parts_each} להודעה)` : ""}`], ["שולח", d.sender],
    ["מועד", d.at ? d.at.replace("T", " ") + " (שעון ישראל)" : "עכשיו"]];
  $("plan").innerHTML = card(test ? "לפני הבדיקה" : "לפני השליחה",
    `<dl>${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}${d.duplicates ? `<dt>כפולים שהוסרו</dt><dd>${esc(d.duplicates)}</dd>` : ""}</dl>
     <p class="muted">מספר החלקים הוא הערכה לפי תקן GSM. 019 לא מפרסמים איך הם מחלקים ומחייבים.</p>
     ${d.invalid.length ? `<div class="note bad">לא מספרי נייד תקינים: <span class="ltr">${esc(d.invalid.slice(0, 10).join(", "))}</span></div>` : ""}
     ${black.numbers.length ? `<div class="note">נמצאים ברשימת החסומים: <span class="ltr">${esc(black.numbers.slice(0, 10).join(", "))}</span>${black.numbers.length > 10 ? ` ועוד ${black.numbers.length - 10}` : ""}</div>` : ""}
     ${black.checked ? "" : `<div class="note">רשימת החסומים לא נקראה מ-019, ולכן לא נבדק אם נמען חסום.</div>`}
     <div class="row"><button class="main" type="button" id="go"${blocked ? "" : " disabled"}>${test ? "הרצת הבדיקה" : d.at ? "תזמון השליחה" : `שליחה ל${d.count === 1 ? "נמען אחד" : `-${d.count} נמענים`}`}</button></div>`);
  $("plan").scrollIntoView({block: "nearest"});
  $("go").onclick = async () => {
    const key = newKey();                                  // one key per confirmation: a second click sends nothing more
    const ok = await ask({title: test ? `להריץ בדיקה על ${d.count === 1 ? "נמען אחד" : `${d.count} נמענים`}?`
      : d.at ? `לתזמן SMS ל${d.count === 1 ? "נמען אחד" : `-${d.count} נמענים`}?` : `לשלוח SMS אמיתי ל${d.count === 1 ? "נמען אחד" : `-${d.count} נמענים`}?`,
      ok: test ? "הרצה" : d.at ? "תזמון" : "שליחה", facts: facts.map(([k, v]) => [k, String(v)]).concat(black.numbers.length ? [["חסומים", String(black.numbers.length)]] : []),
      body: test ? "019 יענו על הבקשה ולא ישלחו." : d.at ? "אפשר לבטל עד המועד, במסך «שליחות ותזמונים»." : "ההודעות יחויבו מהיתרה, ואי אפשר לבטל אותן אחרי השליחה."},
      "sms/send", {...body, test, confirm: d.count, idempotency_key: key, caller: "screen"}, d.at ? "השליחה תוזמנה" : "נשלח");
    if (ok) go("send/campaigns");
  };
}
function campaigns() {
  view.innerHTML = subs(SEND) + card("שליחות ותזמונים", `<div id="list">${wait}</div>`) + card("ביטול לפי מספר קמפיין", `<form id="f">
    <p class="muted">לקמפיין שנוצר באתר של 019.</p>
    <div class="row end"><label class="field">מספר הקמפיין ב-019<input name="cid" class="ltr" inputmode="numeric" required pattern="[0-9]+"></label><button class="main">ביטול</button></div></form>`);
  fill("list", "campaigns", (rows) => table(["מתי", "סוג", "נמענים", "מצב", "מועד", "שם", ""], rows.map((s) => ({cells: [esc(when(s.at)), esc(KIND[s.kind] || s.kind),
    s.target ? num(s.target) : esc(s.count), state(s), esc(when(s.send_at)), esc(s.name || ""),
    s.state === "scheduled" && new Date(s.send_at) > Date.now() ? `<button class="link" data-cancel="${esc(s.id)}" data-n="${esc(s.count)}">ביטול</button>` : ""]})), "עוד לא נשלח מכאן")).then(() => {
    for (const b of view.querySelectorAll("[data-cancel]")) b.onclick = async () => {
      if (await ask({title: "לבטל את השליחה המתוזמנת?", ok: "ביטול השליחה", cancel: "חזרה", danger: true, facts: [["נמענים", b.dataset.n]]},
        "campaigns/cancel", {id: b.dataset.cancel, confirm: true}, "השליחה בוטלה")) campaigns();
    };
  });
  form("f", async (fd) => { await ask({title: `לבטל את קמפיין ${fd.get("cid")}?`, ok: "ביטול הקמפיין", cancel: "חזרה", danger: true},
    "campaigns/cancel", {campaign_id: fd.get("cid"), confirm: true}, "הקמפיין בוטל"); });
}
function otp() {
  const channel = `<label class="field">ערוץ<select name="channel"><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option></select></label>`;
  view.innerHTML = subs(SEND) + card("שליחת קוד", `<form id="f"><p class="muted">019 יוצרים את הקוד ושולחים אותו. הקוד עצמו לא מוצג ולא נשמר כאן.</p>
    <div class="row end"><label class="field">מספר נייד<input name="phone" class="ltr" inputmode="tel" required></label>${channel}</div>
    <label class="field">נוסח ההודעה, רק ב-SMS (לא חובה, חייב לכלול [code])<input name="text"></label>${TEST}
    <div class="row"><button class="main">שליחת קוד</button></div></form>`) +
    card("אימות קוד", `<form id="v"><div class="row end"><label class="field">מספר נייד<input name="phone" class="ltr" inputmode="tel" required></label>
    <label class="field">הקוד<input name="code" class="ltr" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="off" required></label>${channel}
    <button class="main">אימות</button></div></form><div id="valid"></div>`);
  form("f", (fd) => ask({title: fd.get("test") ? "להריץ בדיקה?" : `לשלוח קוד ל-${fd.get("phone")}?`, ok: "שליחה", facts: [["ערוץ", fd.get("channel") === "sms" ? "SMS" : "WhatsApp"]]},
    "otp/send", {phone: fd.get("phone"), channel: fd.get("channel"), ...(fd.get("text") && fd.get("channel") === "sms" ? {text: fd.get("text")} : {}),
      test: Boolean(fd.get("test")), confirm: 1, idempotency_key: newKey(), caller: "screen"}, "הקוד נשלח"));
  form("v", async (fd, btn) => {
    btn.disabled = true;
    const r = await api("otp/validate", {phone: fd.get("phone"), code: fd.get("code"), channel: fd.get("channel")});
    btn.disabled = false;
    if ($("valid")) $("valid").innerHTML = r.ok ? `<p>${r.data.valid ? chip("הקוד נכון", "ok") : chip("הקוד לא נכון או פג", "bad")}</p>` : bad(r);
  });
}

// ── דוחות ───────────────────────────────────────────────────────────────────────────────────────────────
const REPORTS = [["reports", "מה נשלח מכאן"], ["reports/dlr", "דוחות מסירה מ-019"], ["reports/incoming", "הודעות נכנסות"]];
function reports() {
  view.innerHTML = subs(REPORTS) + card("מה נשלח מכאן", `<div class="row"><button type="button" id="dlr">בקשת דוחות מסירה מ-019</button><span class="muted" id="dlr-said"></span></div><div id="list">${wait}</div>`);
  const load = () => fill("list", "history?n=100", messageRows);
  load();
  $("dlr").onclick = async () => {
    $("dlr").disabled = true;
    const r = await api("dlr/refresh", {}), d = r.data || {};
    if (!$("dlr")) return;
    $("dlr").disabled = false;
    if (!r.ok || d.error) binaTell("דוחות המסירה לא נקראו", "bad", {more: ERR[d.error || r.state] || ""});
    else binaTell(d.asked ? `${d.updated} מתוך ${d.asked} הודעות עודכנו` : "אין הודעות שממתינות לדוח", "ok");
    load();
  };
}
function ranged(title, note, path, from, draw, items) {
  view.innerHTML = subs(items) + card(title, `<form id="f"><div class="row end"><label class="field">מתאריך<input type="date" name="from" value="${day(from)}" required></label>
    <label class="field">עד תאריך<input type="date" name="to" value="${day(0)}" required></label><button class="main">הצגה</button></div></form><p class="muted">${esc(note)}</p><div id="list"></div>`);
  const load = (f, t) => { $("list").innerHTML = wait; fill("list", `${path}?from=${f}&to=${t}`, draw); };
  form("f", (fd) => load(fd.get("from"), fd.get("to")));
  load(day(from), day(0));
}
const dlr = () => ranged("דוחות מסירה מ-019", "עד שבוע בכל בקשה. השעות כפי ש-019 שולחים.", "reports/dlr", 1, (rows) =>
  table(["מתי", "מספר", "שולח", "מצב", "019 אמרו", "מפעיל"], rows.map((t) => ({cells: [esc(t.date), num(t.phone), esc(t.source), state(t), esc(t.he || t.en), esc(t.operator)]})), "אין דוחות בטווח הזה"), REPORTS);
const incoming = () => ranged("הודעות נכנסות", "עד שבוע בכל בקשה, עד שנה אחורה.", "reports/incoming", 6, (rows) =>
  table(["מתי", "ממי", "אל", "הודעה"], rows.map((t) => ({cells: [esc(t.date), num(t.source), num(t.destination), esc(t.message)]})), "אין הודעות נכנסות בטווח הזה"), REPORTS);

// ── אנשי קשר ────────────────────────────────────────────────────────────────────────────────────────────
const CONTACTS_HELP = "שורה לכל מספר. אחרי פסיק אפשר להוסיף עד 6 שדות: 0501234567, דנה, חיפה";
const contactsFrom = (t) => t.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
  const [phone, ...df] = l.split(/[,\t]/).map((x) => x.trim());
  return Object.assign({phone}, ...df.slice(0, 6).map((v, i) => (v ? {["df" + (i + 1)]: v} : {})));
});
function contacts() {
  view.innerHTML = card("רשימות אנשי קשר", `<div id="list">${wait}</div>`) + card("רשימה חדשה", `<form id="f">
    <label class="field">שם הרשימה<input name="name" maxlength="100" required></label>
    <label class="field">מספרים<textarea name="contacts" placeholder="0501234567, דנה" required></textarea></label><p class="muted">${CONTACTS_HELP}</p>${TEST}
    <div class="row"><button class="main">יצירה</button></div></form>`);
  fill("list", "lists", (rows) => table(["שם", "מספרים", "מזהה"], rows.map((l) => ({go: "contacts/" + l.id, cells: [esc(l.name), esc(l.count), num(l.id)]})), "אין רשימות"));
  form("f", (fd, btn) => change(btn, "lists", {name: fd.get("name"), contacts: contactsFrom(fd.get("contacts")), test: Boolean(fd.get("test"))},
    (d) => { errorsOf(d); if (!d.test) contacts(); }, "הרשימה נוצרה"));
}
function oneList(id) {
  view.innerHTML = `<p style="margin:0"><a href="${esc(at("contacts"))}" data-nav="contacts">חזרה לרשימות</a></p>` + card(`רשימה ${id}`, `<div id="list">${wait}</div>`) +
    card("הוספת מספרים", `<form id="f"><label class="field">מספרים<textarea name="contacts" required></textarea></label><p class="muted">${CONTACTS_HELP}</p>${TEST}<div class="row"><button class="main">הוספה</button></div></form>`) +
    card("הסרת מספרים", `<form id="r"><label class="field">מספרים, אחד בכל שורה<textarea name="phones" class="ltr" required></textarea></label>${TEST}<div class="row"><button class="main">הסרה</button></div></form>`) +
    card("מחיקת הרשימה", `<p>הרשימה נמחקת גם ב-019, ואי אפשר לשחזר אותה מכאן.</p><button class="danger" id="del" type="button">מחיקת הרשימה</button>`);
  let count = "";
  fill("list", "lists/" + id, (d) => {
    count = String(d.members.length);
    return `<p class="muted">${esc((d.members[0] || {}).name || "")} · ${count === 1 ? "מספר אחד" : `${count} מספרים`}</p>` + table(["מספר", ""], d.members.slice(0, 500).map((m) => ({
      cells: [num(m.phone), `<button class="link" data-rm="${esc(m.phone)}">הסרה</button>`]})), "הרשימה ריקה");
  }).then(() => { for (const b of view.querySelectorAll("[data-rm]")) b.onclick = () => drop([b.dataset.rm], false); });
  const drop = async (phones, test) => {
    const r = await ask({title: `להסיר ${phones.length === 1 ? "את " + phones[0] : phones.length + " מספרים"} מהרשימה?`, ok: "הסרה", danger: true},
      `lists/${id}/remove`, {phones, test, confirm: true}, "המספרים הוסרו");
    if (r) { errorsOf(r.data); if (!test) oneList(id); }
  };
  form("f", (fd, btn) => change(btn, `lists/${id}/add`, {contacts: contactsFrom(fd.get("contacts")), test: Boolean(fd.get("test"))},
    (d) => { errorsOf(d); if (!d.test) oneList(id); }, "המספרים נוספו"));
  form("r", (fd) => drop(lines(fd.get("phones")), Boolean(fd.get("test"))));
  $("del").onclick = async () => {
    const r = await ask({title: "למחוק את הרשימה?", ok: "מחיקה", danger: true, body: "הרשימה נמחקת ב-019. אי אפשר לשחזר.", facts: [["רשימה", id], ["מספרים", count]]},
      `lists/${id}/delete`, {confirm: true}, "הרשימה נמחקה");
    if (r) { errorsOf(r.data); go("contacts"); }
  };
}

// ── חסומים ──────────────────────────────────────────────────────────────────────────────────────────────
function blocked() {
  ranged("מספרים חסומים", "019 לא שולחים למספרים האלה. הטווח הוא תאריך החסימה.", "blacklist", 365, (rows) =>
    table(["מספר", "מתי"], rows.map((t) => ({cells: [num(t.phone), esc(t.date)]})), "אין מספרים חסומים בטווח הזה"), []);
  view.insertAdjacentHTML("beforeend", card("חסימת מספרים", `<form id="a"><label class="field">מספרים, אחד בכל שורה<textarea name="phones" class="ltr" required></textarea></label>${TEST}<div class="row"><button class="main">חסימה</button></div></form>`) +
    card("הסרה מהחסומים", `<form id="r"><label class="field">מספרים, אחד בכל שורה<textarea name="phones" class="ltr" required></textarea></label>
      <label class="field">סיבה (019 דורשים)<input name="reason" maxlength="200" required></label>${TEST}<div class="row"><button class="main">הסרה</button></div></form>`));
  const send = (verb, q, ok) => async (fd) => {
    const phones = lines(fd.get("phones")), test = Boolean(fd.get("test"));
    const r = await ask({title: `${q} ${phones.length === 1 ? phones[0] : phones.length + " מספרים"}?`, ok: "אישור", danger: verb === "add",
      body: verb === "add" ? "מספר חסום לא יקבל הודעות מהחשבון." : "מי שהוסר מהחסומים יקבל שוב הודעות. מסירים רק מי שביקש."},
      "blacklist/" + verb, {phones, test, confirm: true, ...(verb === "remove" ? {reason: fd.get("reason")} : {})}, ok);
    if (!r) return;
    if (r.data.partial) binaTell("חלק מהמספרים לא היו חסומים", "warn", {more: r.data.message || "", stay: true});
    if (!test) blocked();
  };
  form("a", send("add", "לחסום את", "נחסם"));
  form("r", send("remove", "להסיר מהחסומים את", "הוסר מהחסומים"));
}

// ── WhatsApp ────────────────────────────────────────────────────────────────────────────────────────────
async function whatsapp() {
  view.innerHTML = card("WhatsApp דרך 019", `<div id="wa">${wait}</div>`) + `<div id="more" style="display:grid;gap:16px"></div>`;
  const r = await fill("wa", "whatsapp", (d) => (d.state === "ok" ? `<div class="row">${chip("מוגדר", "ok")}</div>` : notSet(d)) +
    `<dl style="margin-top:10px"><dt>קרדיט</dt><dd>${esc(d.credits ?? "—")}</dd><dt>מספרים</dt><dd>${d.phones.map(num).join(" ") || "אין"}</dd></dl>`);
  if (!r || !r.ok || !r.data.phones.length) return;
  const phones = r.data.phones, src = `<label class="field">מהמספר<select name="source">${phones.map((p) => `<option>${esc(p)}</option>`).join("")}</select></label>`;
  const to = `<label class="field">למספר נייד<input name="phone" class="ltr" inputmode="tel" required></label>`;
  $("more").innerHTML = card("תבניות", `<div id="tpl">${wait}</div>`) +
    card("שליחת תבנית", `<form id="t"><div class="row end">${src}${to}</div><label class="field">תבנית<select name="template" required></select></label><p class="wrap muted" id="body"></p><div id="vars" class="row end"></div><div class="row"><button class="main">שליחה</button></div></form>`) +
    card("הודעת טקסט", `<form id="x"><p class="muted">רק בתשובה ללקוח שכתב ב-24 השעות האחרונות. אחרת שולחים תבנית.</p><div class="row end">${src}${to}</div>
      <label class="field">הודעה<textarea name="text" required></textarea></label><div class="row"><button class="main">שליחה</button></div></form>`);
  let all = [];
  const sel = $("t").elements.template;
  const pick = () => {
    const t = all.find((x) => x.id === sel.value);
    $("body").textContent = t ? t.body : "";
    $("vars").innerHTML = !t ? "" : Array.from({length: t.variables}, (_, i) => `<label class="field">משתנה ${i + 1}<input name="v${i + 1}" required></label>`).join("") +
      (t.media ? `<label class="field">קישור לקובץ (https)<input name="headerLink" class="ltr" type="url" required></label>` : "") +
      (t.website_variable ? `<label class="field">סוף הקישור של הכפתור<input name="websiteVariable" class="ltr" required></label>` : "");
  };
  const load = async () => {
    const q = await fill("tpl", "whatsapp/templates?phone=" + encodeURIComponent($("t").elements.source.value), (rows) => table(["שם", "מצב", "נוסח"],
      rows.map((t) => ({cells: [esc(t.name), chip(...(TEMPLATE[t.state] || [t.state, "warn"])), esc(t.body)]})), "אין תבניות. יוצרים תבנית באתר של 019."));
    if (!q) return;
    all = (q.data || []).filter((t) => ["approved", "flagged"].includes(t.state));
    sel.innerHTML = all.map((t) => `<option value="${esc(t.id)}">${esc(t.name)}</option>`).join("") || `<option value="">אין תבנית מאושרת</option>`;
    pick();
  };
  sel.onchange = pick;
  $("t").elements.source.onchange = load;
  load();
  const cost = "אין ל-019 מצב בדיקה ב-WhatsApp. ההודעה נשלחת באמת ומחויבת מהקרדיט.";
  form("t", (fd) => {
    const t = all.find((x) => x.id === fd.get("template"));
    if (!t) return;
    const extra = Object.fromEntries(["headerLink", "websiteVariable"].filter((k) => fd.get(k)).map((k) => [k, fd.get(k)]));
    ask({title: "לשלוח תבנית WhatsApp?", ok: "שליחה", body: cost, facts: [["אל", fd.get("phone")], ["מ", fd.get("source")], ["תבנית", t.name]]}, "whatsapp/template",
      {source: fd.get("source"), phone: fd.get("phone"), template_id: t.id, variables: Array.from({length: t.variables}, (_, i) => fd.get("v" + (i + 1))), extra, confirm: 1, idempotency_key: newKey(), caller: "screen"}, "נשלח");
  });
  form("x", (fd) => ask({title: "לשלוח הודעת WhatsApp?", ok: "שליחה", body: cost, facts: [["אל", fd.get("phone")], ["מ", fd.get("source")]]}, "whatsapp/text",
    {source: fd.get("source"), phone: fd.get("phone"), text: fd.get("text"), confirm: 1, idempotency_key: newKey(), caller: "screen"}, "נשלח"));
}
const notSet = (d) => `<div class="note">${d.state === "not_set_up" ? "לא הוגדר" : esc(ERR[d.state] || "לא זמין")}${(d.missing || []).length ? `. חסר:<ul>${d.missing.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>` : ""}</div>`;

// ── הגדרות ──────────────────────────────────────────────────────────────────────────────────────────────
function settings() {
  view.innerHTML = card("המפתח של 019", `<div id="key">${wait}</div>`) +
    card("מספרי שולח מאומתים", `<div id="snd">${wait}</div><form id="v" style="margin-top:12px"><div class="row end"><label class="field">אימות מספר חדש<input name="phone" class="ltr" inputmode="tel" required></label><button class="main">התחלת אימות</button></div>${TEST}
      <p class="muted">לנייד 019 שולחים קישור. לקווי צריך להתקשר למספר שהם נותנים בתשובה.</p></form><div id="vsaid"></div>`) +
    card("קמפיינים של יום הולדת", `<div id="bd">${wait}</div><div id="bde"></div>`) +
    card("תתי-חשבונות (צפייה בלבד)", `<div id="sub">${wait}</div>`) + card("מייל", `<div id="mail">${wait}</div>`);
  keyInto("key");
  fill("snd", "senders", (rows) => table(["מספר", "אומת", "עודכן"], rows.map((p) => ({cells: [num(p.phone), esc(p.assigned), esc(p.updated)]})), "אין מספרים מאומתים"));
  fill("bd", "birthday", (rows) => table(["שם", "נמענים פעילים", "נוצר", ""], rows.map((b) => ({cells: [esc(b.name), esc(b.active), esc(b.created), `<button class="link" data-bd="${esc(b.id)}" data-n="${esc(b.name)}">עריכה</button>`]})), "אין קמפיינים")).then(() => {
    for (const b of view.querySelectorAll("[data-bd]")) b.onclick = () => {
      $("bde").innerHTML = `<form id="e" style="margin-top:12px"><p class="muted">019 לא מחזירים את הנוסח הקיים. הנוסח החדש מחליף אותו.</p><label class="field">הודעה חדשה ל«${esc(b.dataset.n)}»<textarea name="m" maxlength="1005" required></textarea></label>${TEST}<div class="row"><button class="main">החלפת ההודעה</button></div></form>`;
      form("e", (fd) => ask({title: `להחליף את ההודעה של «${b.dataset.n}»?`, ok: "החלפה", body: "הנוסח הקודם יימחק ב-019."}, "birthday/edit", {id: b.dataset.bd, message: fd.get("m"), test: Boolean(fd.get("test")), confirm: true}, "ההודעה הוחלפה"));
    };
  });
  fill("sub", "subaccounts", (rows) => table(["שם", "יתרה", "מזהה"], rows.map((s) => ({cells: [esc(s.name), esc(s.amount), num(s.user_id)]})), "אין תתי-חשבונות"));
  fill("mail", "email", notSet);
  form("v", async (fd) => {
    const r = await ask({title: `להתחיל אימות של ${fd.get("phone")}?`, ok: "התחלה", body: "019 יפנו למספר הזה."}, "senders/verify", {phones: [fd.get("phone")], test: Boolean(fd.get("test")), confirm: true}, "האימות התחיל");
    if (r && $("vsaid")) $("vsaid").innerHTML = `<div class="note">019 ענו: <span class="ltr">${esc(r.data.message || "")}</span></div>`;
  });
}

// ── הודעה אחת ───────────────────────────────────────────────────────────────────────────────────────────
function message(id) {
  view.innerHTML = `<p style="margin:0"><a href="${esc(at("reports"))}" data-nav="reports">חזרה לרשימה</a></p>` + card("הודעה", `<dl id="one"><dt></dt><dd>${wait}</dd></dl>`);
  fill("one", "messages/" + encodeURIComponent(id), (m) => [["מצב", state(m)], ["מספר", num(m.phone)], ["נשלח", esc(when(m.at))], ["מועד", esc(when(m.send_at))],
    ["שולח", esc(m.source || "")], ["הודעה", `<span class="wrap">${esc(m.text)}</span>`], ["הפניה", esc(m.ref || "")], ["מי ביקש", esc(m.caller || "")],
    ["מזהה משלוח ב-019", esc(m.shipment_id || "")], ["דוח מסירה", esc([m.dlr_text, m.dlr_at, m.operator].filter(Boolean).join(" · "))],
    ["שגיאה", esc(m.error || "")], ["מזהה", num(m.id)]].filter(([, v]) => v).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join(""));
}

// ── the router ──────────────────────────────────────────────────────────────────────────────────────────
const SCREENS = {"": home, send: sendOne, "send/bulk": sendBulk, "send/campaigns": campaigns, "send/otp": otp, reports, "reports/dlr": dlr,
  "reports/incoming": incoming, contacts, blocked, whatsapp, settings};
function route() {
  shown++;
  const p = here(), [first, second] = p.split("/");
  const tab = first === "message" ? "reports" : first;
  $("tabs").innerHTML = TABS.map(([t, l]) => `<a href="${esc(at(t))}" data-nav="${esc(t)}"${t === tab ? ' aria-current="page"' : ""}>${esc(l)}</a>`).join("");
  const cur = $("tabs").querySelector("[aria-current]");
  if (cur) {                                             // only the strip of tabs moves, never the page under it
    const box = $("tabs"), r = cur.getBoundingClientRect(), b = box.getBoundingClientRect();
    box.scrollLeft += r.left + r.width / 2 - (b.left + b.width / 2);
  }
  if (first === "message" && second) return message(second);
  if (first === "contacts" && second) return oneList(second);
  (SCREENS[p] || home)();
}
function go(p) { history.pushState(null, "", at(p)); route(); window.scrollTo(0, 0); }
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-nav]");
  if (a && !e.ctrlKey && !e.metaKey && !e.shiftKey && e.button === 0) { e.preventDefault(); go(a.dataset.nav); return; }
  const tr = e.target.closest("tr[data-go]");
  if (tr && !e.target.closest("a,button")) go(tr.dataset.go);
});
document.addEventListener("keydown", (e) => { const tr = e.target.closest && e.target.closest("tr[data-go]"); if (tr && e.key === "Enter") go(tr.dataset.go); });
window.addEventListener("popstate", route);
route();
