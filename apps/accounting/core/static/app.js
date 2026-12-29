/* accounting — the screen. Every URL is a screen (G83): the route after document.baseURI is the state. */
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
(() => {
  // The mount never changes: the console's <base href> on a framed app, our own path otherwise.
  const MOUNT = (() => {
    const p = new URL(document.baseURI || location.href).pathname;
    return p.endsWith('/') ? p : p.replace(/[^/]*$/, '');
  })();
  const base = MOUNT;
  const view = document.getElementById('view');
  const rail = document.getElementById('rail');
  let ACCOUNTS = null;
  let STATE = null;

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const ils = (n) => {
    const v = Number(n || 0);
    const neg = v < 0;
    const s = Math.abs(v).toLocaleString('he-IL', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return (neg ? '−' : '') + '₪' + s;
  };
  // a count is said with its own singular: «חשבון אחד», never «1 חשבונות» (G89)
  const one = (n, single, many) => (Number(n) === 1 ? single : `${n} ${many}`);

  async function api(path, opts) {
    const r = await fetch(base.replace(/\/$/, '') + path, Object.assign({
      headers: { 'content-type': 'application/json' }
    }, opts || {})).catch(binaNoAnswer);
    const body = await r.json().catch(() => ({}));
    // the service's own sentence first; with none, what happened in words (bina-said), never a status code
    if (!body.ok) throw new Error(body.error || binaSaid(r.status));
    return body.data;
  }

  // one screen per address: the URL after the mount IS the state
  function route() {
    const p = location.pathname.slice(MOUNT.length) || '/';
    return '/' + p.replace(/^\/+/, '');
  }

  // A link is a real navigation (the shell hears it and mirrors the address). The one thing we do
  // write ourselves is the canonical form of the mount: `/a/accounting` and `/a/accounting/` are the
  // same screen, and the address a person copies has to be the one that reopens it.
  function go(path) {
    location.assign(MOUNT + path.replace(/^\//, ''));
  }

  window.addEventListener('popstate', render);

  function paintRail(r) {
    const top = '/' + (r.split('/')[1] || '');
    rail.querySelectorAll('a').forEach((a) => {
      const t = '/' + a.getAttribute('href').replace(/^\.?\//, '');
      a.classList.toggle('on', t === top);
    });
  }

  function monthNow() {
    const d = new Date();
    return d.toISOString().slice(0, 7);
  }

  function yearNow() { return String(new Date().getFullYear()); }

  function table(headers, rows, cls) {
    if (!rows.length) return '<div class="empty">אין תנועות בתקופה הזו.</div>';
    return '<table class="' + (cls || '') + '"><thead><tr>' +
      headers.map((h) => '<th' + (h.money ? ' class="money"' : '') + '>' + esc(h.t || h) + '</th>').join('') +
      '</tr></thead><tbody>' + rows.join('') + '</tbody></table>';
  }

  // ── the home ───────────────────────────────────────────────────────────────────────────────────
  async function home() {
    const [st, tb, bal, periods] = await Promise.all([
      api('/api/state'), api('/api/trial-balance'), api('/api/balance-sheet'),
      api('/api/periods').catch(() => ({ months: [], closed: [] })),
    ]);
    STATE = st;
    const vat = periods.months.length ? await api('/api/vat?period=' + encodeURIComponent(periods.months[periods.months.length - 1])).catch(() => null) : null;
    const last = periods.months.length ? periods.months[periods.months.length - 1] : '—';
    view.innerHTML = `
      <h2>מצב הספר</h2>
      <p class="sub">${st.entries} פקודות יומן · ${st.accounts} חשבונות · ${
        st.posted_sources} מסמכים נרשמו מהספרייה</p>
      <div class="grid k3">
        <div class="card"><h4>נכסים</h4><span class="num">${esc(ils(bal.assets_he))}</span></div>
        <div class="card"><h4>התחייבויות</h4><span class="num">${esc(ils(bal.liabilities_he))}</span></div>
        <div class="card"><h4>הון עצמי (כולל רווח התקופה)</h4><span class="num">${esc(ils(bal.equity_total_he))}</span></div>
        <div class="card"><h4>רווח / הפסד מצטבר</h4><span class="num ${bal.result_he < 0 ? 'neg' : 'pos'}">${esc(ils(bal.result_he))}</span></div>
        <div class="card"><h4>מאזן בוחן</h4><span class="num sm ${tb.balanced ? 'pos' : 'neg'}">${tb.balanced ? 'מאוזן' : 'לא מאוזן'}</span></div>
        <div class="card"><h4>מע״מ ${esc(last)}</h4><span class="num sm">${vat ? esc(vat.direction) + ' · ' + esc(ils(Math.abs(vat.due_he))) : '—'}</span></div>
      </div>

      <h3>מהספרייה לספרים</h3>
      <div class="note" id="sync-note">${st.documents.ok
        ? '«מסמכים» זמין. סנכרון קורא אותו ומרשום רק מסמכים שהם אירוע חשבונאי — חשבונית, קבלה, זיכוי. הצעת מחיר והזמנה נשמרות ואינן נרשמות.'
        : '«מסמכים» אינו זמין: ' + esc(st.documents.error || '')}</div>
      <p>
        <button id="btn-dry" class="ghost">הצג מה יירשם</button>
        <button id="btn-sync">סנכרן עכשיו</button>
      </p>
      <div id="sync-out"></div>

      <h3>פקודה חדשה</h3>
      <form class="card" id="je-form">
        <div class="inline">
          <div><label>תאריך</label><input type="date" name="date" value="${new Date().toISOString().slice(0, 10)}" required></div>
          <div><label>פרטים</label><input name="memo" placeholder="חשבונית מס 1001 — דוגמה" required></div>
        </div>
        <div class="grid" id="je-lines" style="margin-top:12px"></div>
        <p style="margin:12px 0 0">
          <button type="button" class="ghost" id="btn-add-line">+ שורה</button>
          <button type="submit">רשום פקודה</button>
          <span id="je-bal" class="sub" style="margin:0 12px"></span>
        </p>
        <div id="je-out"></div>
      </form>
    `;
    document.getElementById('btn-dry').onclick = () => syncNow(true);
    document.getElementById('btn-sync').onclick = () => syncNow(false);
    buildJeForm();
  }

  function accountOptions(sel) {
    return (ACCOUNTS || []).map((a) =>
      `<option value="${a.code}" ${sel === a.code ? 'selected' : ''}>${a.code} · ${esc(a.name)}</option>`).join('');
  }

  async function ensureAccounts() {
    if (!ACCOUNTS) ACCOUNTS = (await api('/api/accounts')).rows;
    return ACCOUNTS;
  }

  function buildJeForm() {
    ensureAccounts().then(() => {
      const box = document.getElementById('je-lines');
      if (!box) return;
      box.innerHTML = '';
      addLine('1100', 'debit');
      addLine('4010', 'credit');
      recalc();
      document.getElementById('btn-add-line').onclick = () => { addLine('', 'debit'); recalc(); };
      document.getElementById('je-form').onsubmit = submitJe;
    });
  }

  function addLine(acc, side) {
    const box = document.getElementById('je-lines');
    const row = document.createElement('div');
    row.className = 'inline je-line';
    row.innerHTML = `
      <div><label>חשבון</label><select class="acc">${accountOptions(acc)}</select></div>
      <div><label>צד</label><select class="side">
        <option value="debit" ${side === 'debit' ? 'selected' : ''}>חובה</option>
        <option value="credit" ${side === 'credit' ? 'selected' : ''}>זכות</option></select></div>
      <div><label>סכום</label><input class="amt" type="number" step="0.01" min="0" placeholder="0.00"></div>
      <div><button type="button" class="ghost rm">הסר</button></div>`;
    box.appendChild(row);
    row.querySelector('.rm').onclick = () => { row.remove(); recalc(); };
    row.querySelector('.amt').oninput = recalc;
    row.querySelector('.side').onchange = recalc;
    row.querySelector('.acc').onchange = recalc;
  }

  function recalc() {
    const out = document.getElementById('je-bal');
    if (!out) return;
    let d = 0, c = 0;
    document.querySelectorAll('.je-line').forEach((r) => {
      const v = Number(r.querySelector('.amt').value || 0);
      if (r.querySelector('.side').value === 'debit') d += v; else c += v;
    });
    const ok = Math.abs(d - c) < 0.005 && d > 0;
    out.innerHTML = `חובה ${esc(ils(d))} · זכות ${esc(ils(c))} — ` +
      (ok ? '<span class="pos">מאוזן</span>' : '<span class="neg">אינו מאוזן</span>');
  }

  async function submitJe(ev) {
    ev.preventDefault();
    const f = ev.target;
    const lines = [...f.querySelectorAll('.je-line')].map((r) => ({
      account: r.querySelector('.acc').value,
      side: r.querySelector('.side').value,
      amount: Number(r.querySelector('.amt').value || 0),
    })).filter((l) => l.amount > 0);
    const out = document.getElementById('je-out');
    try {
      const res = await api('/api/journal', {
        method: 'POST',
        body: JSON.stringify({ date: f.date.value, memo: f.memo.value, lines }),
      });
      out.innerHTML = res.posted
        ? `<div class="note good">נרשם: ${esc(res.entry.id)} — ${esc(ils(res.entry.total_he))}</div>`
        : `<div class="note">הפקודה כבר רשומה: ${esc(res.already)}</div>`;
      f.querySelectorAll('.amt').forEach((i) => { i.value = ''; });
      recalc();
    } catch (e) {
      out.innerHTML = `<div class="note bad">${esc(e.message)}</div>`;
    }
  }

  async function syncNow(dry) {
    const out = document.getElementById('sync-out');
    out.innerHTML = '<div class="empty">קורא את «מסמכים»…</div>';
    try {
      const res = await api('/api/documents/sync' + (dry ? '?dry=1' : ''), { method: 'POST' });
      if (dry) {
        const rows = res.plans.filter((p) => !p.skip);
        out.innerHTML = rows.length
          ? '<h3> מה יירשם</h3>' + table(
            ['מסמך', { t: 'סוג', }, 'שורות', { t: 'סכום', money: true }, 'כלל'],
            rows.map((p) => `<tr><td>${esc(p.number || p.id)}</td><td>${esc(p.type)}</td>` +
              `<td>${(p.lines || []).map((l) => esc(l.account) + ' ' + (l.side === 'debit' ? 'ח' : 'ז') + ' ' + esc(ils(l.amount))).join('<br>')}</td>` +
              `<td class="money">${esc(ils((p.lines || []).filter((l) => l.side === 'debit').reduce((s, l) => s + l.amount, 0)))}</td>` +
              `<td>${esc(p.why || '')}</td></tr>`))
          : '<div class="note">אין מסמך חדש שהוא אירוע חשבונאי. '
            + (Number(res.read) === 1 ? 'נסרקה רשומה אחת.' : 'נסרקו ' + res.read + ' רשומות.') + '</div>';
      } else {
        out.innerHTML = `<div class="note good">${res.posted.length === 1 ? 'נרשמה פקודה אחת' : `נרשמו ${res.posted.length} פקודות`} מתוך ${one(res.read, 'רשומה אחת שנסרקה', 'רשומות שנסרקו')}.</div>` +
          (res.posted.length ? table(['מסמך', 'פקודה'], res.posted.map((p) =>
            `<tr><td>${esc(p.id)}</td><td class="code">${esc(p.entry)}</td></tr>`)) : '') +
          ((res.attention || []).length ? '<h3>לבדיקה: הפקודה בספרים אינה מה שהמסמך אומר</h3>' +
            '<div class="note">בטלו את הפקודה ביומן. הסנכרון הבא ירשום את הנכונה לבד, אם המסמך סופי.</div>' + table(['מסמך', 'פקודה', 'למה'],
            res.attention.map((p) => `<tr><td>${esc(p.id)}</td><td class="code">${esc(p.entry)}</td><td>${esc(p.why)}</td></tr>`)) : '');
      }
    } catch (e) {
      out.innerHTML = `<div class="note bad">${esc(e.message)}</div>`;
    }
  }

  // ── journal ───────────────────────────────────────────────────────────────────────────────────
  async function journal() {
    const rows = await api('/api/journal?limit=300');
    view.innerHTML = `<h2>יומן</h2><p class="sub">כל פקודה דו-צדדית, לפי תאריך. הפקודה אינה ניתנת למחיקה — תיקון הוא פקודה נגדית.</p>` +
      (rows.rows.length ? '<table><thead><tr><th>פקודה</th><th>תאריך</th><th>פרטים</th><th>שורות</th>' +
        '<th class="money">סכום</th><th>מקור</th><th></th></tr></thead><tbody>' +
        rows.rows.slice().reverse().map((e) => `<tr>
          <td class="code">${esc(e.id)}</td><td>${esc(e.date)}</td><td>${esc(e.memo)}</td>
          <td>${e.lines.map((l) => `<span class="code">${esc(l.account)}</span> ${l.side === 'debit' ? 'ח' : 'ז'} ${esc(ils(l.amount / 100))}`).join('<br>')}</td>
          <td class="money">${esc(ils(e.total_he))}</td>
          <td>${esc(e.source || 'ידני')}${e.reversed_by ? ' · <span class="neg">בוטל</span>' : ''}</td>
          <td>${e.reversed_by ? '' : `<button class="ghost" data-rev="${esc(e.id)}">בטל</button>`}</td>
        </tr>`).join('') + '</tbody></table>' : '<div class="empty">היומן ריק. רשום פקודה מהמסך הראשי.</div>');
    view.querySelectorAll('[data-rev]').forEach((b) => { b.onclick = () => reverse(b.dataset.rev); });
  }

  async function reverse(id) {
    // asked in the page (bina-ask), and the question does it: a refusal is said in it, in the service's words
    const why = await binaAsk({ title: 'לבטל את הפקודה?', body: 'הביטול נרשם כפקודה נגדית.', ok: 'ביטול הפקודה',
      danger: true, facts: [['פקודה', id]], input: { label: 'סיבת הביטול (תירשם בפקודה הנגדית)', value: '' },
      run: (memo) => api('/api/journal/reverse', { method: 'POST', body: JSON.stringify({ entry: id, memo }) }) });
    if (why != null) render();
  }

  // ── ledger ───────────────────────────────────────────────────────────────────────────────────
  async function ledger() {
    const months = (await api('/api/periods')).months;
    const sel = months.length ? months[months.length - 1] : monthNow();
    view.innerHTML = `<h2>כרטסת</h2><p class="sub">יתרות לפי חשבון. לחיצה על חשבון מציגה את תנועותיו.</p>
      <form class="inline card" id="f"><div><label>חודש</label><input name="m" type="month" value="${esc(sel)}"></div>
      <div><button>הצג</button></div></form><div id="tb"></div>`;
    const load = async () => {
      const m = document.getElementById('f').m.value;
      const from = m + '-01', to = m + '-31';
      const t = await api('/api/trial-balance?from=' + from + '&to=' + to);
      document.getElementById('tb').innerHTML = t.rows.length
        ? table(['קוד', 'חשבון', 'מחלקה', { t: 'חובה', money: true }, { t: 'זכות', money: true }, { t: 'יתרה', money: true }],
          [...t.rows.map((r) => `<tr><td class="code"><a href="ledger/${r.code}">${esc(r.code)}</a></td><td>${esc(r.name)}</td>
            <td>${esc(r.class_he)}</td><td class="money">${esc(ils(r.debit_he))}</td>
            <td class="money">${esc(ils(r.credit_he))}</td>
            <td class="money ${r.balance < 0 ? 'neg' : ''}">${esc(ils(r.balance_he))}</td></tr>`),
          `<tr><th colspan="3">סה״כ</th><th class="money">${esc(ils(t.debit_total_he))}</th>
           <th class="money">${esc(ils(t.credit_total_he))}</th>
           <th>${t.balanced ? '<span class="pos">מאוזן</span>' : '<span class="neg">לא מאוזן</span>'}</th></tr>`]
        ) : '<div class="empty">אין תנועות בחודש שנבחר.</div>';
      document.getElementById('f').oninput = load;
    };
    document.getElementById('f').onsubmit = (e) => { e.preventDefault(); load(); };
    await load();
  }

  async function accountCard(code) {
    const rows = (await api('/api/journal?account=' + encodeURIComponent(code) + '&limit=100000')).rows;
    const acc = (await ensureAccounts()).find((a) => a.code === code) || { code, name: '', class_he: '' };
    let bal = 0;
    // every line of the account, and an entry may hold two
    const body = rows.flatMap((e) => e.lines.filter((x) => x.account === code).map((l) => {
      const amt = l.amount / 100;
      bal += l.side === 'debit' ? amt : -amt;
      return `<tr><td>${esc(e.date)}</td><td class="code">${esc(e.id)}</td><td>${esc(e.memo)}</td>
        <td class="money">${l.side === 'debit' ? esc(ils(amt)) : ''}</td>
        <td class="money">${l.side === 'credit' ? esc(ils(amt)) : ''}</td>
        <td class="money">${esc(ils(bal))}</td></tr>`;
    })).join('');
    view.innerHTML = `<h2>${esc(acc.code)} · ${esc(acc.name)}</h2>
      <p class="sub">${esc(acc.class_he)} · <a href="ledger">חזרה לכרטסת</a></p>` +
      (rows.length ? '<table><thead><tr><th>תאריך</th><th>פקודה</th><th>פרטים</th><th class="money">חובה</th><th class="money">זכות</th><th class="money">יתרה</th></tr></thead><tbody>' +
        body + '</tbody></table>' : '<div class="empty">אין תנועות בחשבון הזה.</div>');
  }

  // ── VAT ──────────────────────────────────────────────────────────────────────────────────────
  async function vat() {
    const months = (await api('/api/periods')).months;
    const sel = months.length ? months[months.length - 1] : monthNow();
    view.innerHTML = `<h2>מע״מ ודיווח</h2><p class="sub">הדיווח התקופתי, הדו״ח המפורט (874) והספים. השיעור נקבע לפי יום המסמך.</p>
      <form class="card" id="f"><div class="inline">
        <div><label>תקופה</label><input name="p" type="month" value="${esc(sel)}"></div>
        <div><label>מספר עוסק</label><input name="b" placeholder="9 ספרות"></div>
        <div><button>חשב</button></div></div></form><div id="out"></div>`;
    const load = async () => {
      const p = document.getElementById('f').p.value, b = document.getElementById('f').b.value;
      const out = document.getElementById('out');
      try {
        const v = await api('/api/vat?period=' + p);
        const r = await api('/api/pcn874?period=' + p + (b ? '&business_id=' + encodeURIComponent(b) : ''));
        out.innerHTML = `
          <div class="grid k3" style="margin-top:16px">
            <div class="card"><h4>מע״מ עסקאות</h4><span class="num sm">${esc(ils(v.output_vat_he))}</span></div>
            <div class="card"><h4>מע״מ תשומות</h4><span class="num sm">${esc(ils(v.input_vat_he))}</span></div>
            <div class="card"><h4>${esc(v.direction)}</h4><span class="num sm">${esc(ils(Math.abs(v.due_he)))}</span></div>
          </div>
          <table style="margin-top:14px"><tbody>
            <tr><td>מחזור חייב</td><td class="money">${esc(ils(v.taxable_turnover_he))}</td></tr>
            <tr><td>שיעור המע״מ בתקופה</td><td class="money">${esc((v.rate * 100).toFixed(0) + '%')}</td></tr>
            <tr><td>מתכונת הדיווח</td><td>${esc(v.reporting)}</td></tr>
            <tr><td>רשומות בדו״ח 874</td><td class="money">${esc(r.records)}</td></tr>
          </tbody></table>
          <h3>דו״ח מפורט 874</h3>
          <pre>${esc(r.text)}</pre>`;
      } catch (e) { out.innerHTML = `<div class="note bad">${esc(e.message)}</div>`; }
    };
    document.getElementById('f').onsubmit = (e) => { e.preventDefault(); load(); };
    await load();
  }

  // ── reports ─────────────────────────────────────────────────────────────────────────────────
  async function reports() {
    const forms = (await api('/api/reports')).forms;
    view.innerHTML = `<h2>דוחות</h2><p class="sub">מאזן, רווח והפסד, ומה מגישים לרשות המסים.</p>
      <div class="grid k2">
        <div class="card"><h4>רווח והפסד</h4><div class="inline"><div><label>מתאריך</label><input id="pf" type="date" value="${yearNow()}-01-01"></div>
          <div><label>עד</label><input id="pt" type="date" value="${new Date().toISOString().slice(0, 10)}"></div></div>
          <p><button id="go-pnl">הצג</button></p></div>
        <div class="card"><h4>מאזן</h4><div class="inline"><div><label>לתאריך</label><input id="ba" type="date" value="${new Date().toISOString().slice(0, 10)}"></div></div>
          <p><button id="go-bal">הצג</button></p></div>
        <div class="card"><h4>רווח והפסד לפי קודים</h4><div class="inline"><div><label>שנה</label><input id="y6" type="number" value="${yearNow()}"></div></div>
          <p><button id="go-611">הצג</button></p></div>
        <div class="card"><h4>מאזן לפי קודים</h4><div class="inline"><div><label>שנה</label><input id="y1" type="number" value="${yearNow()}"></div></div>
          <p><button id="go-1214">הצג</button></p></div>
      </div>
      <h3>הדוחות שמגישים לרשות המסים</h3>` + table(['טופס', 'מה הוא', 'מתי'],
        forms.map((f) => `<tr><td class="code">${esc(f.id)}</td><td>${esc(f.he)}</td><td>${esc(f.when)}</td></tr>`)) +
      `<div id="repo"></div>`;

    const put = (html) => { document.getElementById('repo').innerHTML = html; };
    document.getElementById('go-pnl').onclick = async () => {
      const p = await api(`/api/profit-loss?from=${document.getElementById('pf').value}&to=${document.getElementById('pt').value}`);
      put(`<h3>רווח והפסד</h3><div class="grid k3">
        <div class="card"><h4>הכנסות</h4><span class="num sm">${esc(ils(p.income_total))}</span></div>
        <div class="card"><h4>הוצאות</h4><span class="num sm">${esc(ils(p.expense_total))}</span></div>
        <div class="card"><h4>רווח נקי</h4><span class="num sm ${p.net < 0 ? 'neg' : 'pos'}">${esc(ils(p.net))}</span></div></div>` +
        table(['קוד', 'הכנסות', { t: 'סכום', money: true }], p.income.map((r) => `<tr><td class="code">${esc(r.code)}</td><td>${esc(r.name)}</td><td class="money">${esc(ils(r.balance_he))}</td></tr>`)) +
        table(['קוד', 'הוצאות', { t: 'סכום', money: true }], p.expense.map((r) => `<tr><td class="code">${esc(r.code)}</td><td>${esc(r.name)}</td><td class="money">${esc(ils(r.balance_he))}</td></tr>`)));
    };
    document.getElementById('go-bal').onclick = async () => {
      const b = await api('/api/balance-sheet?as_of=' + document.getElementById('ba').value);
      const blk = (title, rows) => `<h3>${title}</h3>` + table(['קוד', 'חשבון', { t: 'יתרה', money: true }],
        rows.map((r) => `<tr><td class="code">${esc(r.code)}</td><td>${esc(r.name)}</td><td class="money">${esc(ils(r.balance_he))}</td></tr>`));
      put(`<h3>מאזן ל‑${esc(b.as_of)}</h3>
        <div class="grid k3"><div class="card"><h4>נכסים</h4><span class="num sm">${esc(ils(b.assets_he))}</span></div>
        <div class="card"><h4>התחייבויות</h4><span class="num sm">${esc(ils(b.liabilities_he))}</span></div>
        <div class="card"><h4>הון + רווח התקופה</h4><span class="num sm">${esc(ils(b.equity_total_he))}</span></div></div>
        <div class="note ${b.balanced ? 'good' : 'bad'}">${b.balanced ? 'המאזן מאוזן.' : 'המאזן אינו מאוזן — פער ' + esc(ils(b.gap_he))}</div>` +
        blk('נכסים', b.asset) + blk('התחייבויות', b.liability) + blk('הון עצמי', b.equity));
    };
    document.getElementById('go-611').onclick = async () => {
      const f = await api('/api/forms/611?year=' + document.getElementById('y6').value);
      put(`<h3>רווח והפסד לפי קודים, ${esc(f.year)}</h3>` + table(['קוד', 'חשבון', 'מחלקה', { t: 'סכום', money: true }],
        f.rows.map((r) => `<tr><td class="code">${esc(r.code)}</td><td>${esc(r.name)}</td><td>${esc(r.class)}</td><td class="money">${esc(ils(r.amount))}</td></tr>`)) +
        `<div class="note">רווח נקי: ${esc(ils(f.net))}</div>`);
    };
    document.getElementById('go-1214').onclick = async () => {
      const f = await api('/api/forms/1214?year=' + document.getElementById('y1').value);
      put(`<h3>מאזן לפי קודים, ${esc(f.year)}</h3>` + table(['קוד', 'חשבון', 'מחלקה', { t: 'סכום', money: true }],
        f.rows.map((r) => `<tr><td class="code">${esc(r.code)}</td><td>${esc(r.name)}</td><td>${esc(r.class)}</td><td class="money">${esc(ils(r.amount))}</td></tr>`)));
    };
  }

  // ── accounts ────────────────────────────────────────────────────────────────────────────────
  async function accounts() {
    ACCOUNTS = (await api('/api/accounts')).rows;
    view.innerHTML = `<h2>לוח חשבונות</h2><p class="sub">${one(ACCOUNTS.length, 'חשבון אחד', 'חשבונות')}. הוספת חשבון אינה משנה את הקיים.</p>
      <form class="card" id="f"><div class="inline">
        <div><label>קוד (4 ספרות)</label><input name="code" maxlength="4" required></div>
        <div><label>שם</label><input name="name" required></div>
        <div><label>סוג</label><select name="class">
          <option value="asset">נכס</option><option value="liability">התחייבות</option><option value="equity">הון</option>
          <option value="income">הכנסה</option><option value="expense">הוצאה</option></select></div>
        <div><button>הוסף</button></div></div><div id="out"></div></form>` +
      table(['קוד', 'חשבון', 'מחלקה', 'צד טבעי', 'לפי'],
        ACCOUNTS.map((a) => `<tr><td class="code">${esc(a.code)}</td><td>${esc(a.name)}</td><td>${esc(a.class_he)}</td>
          <td>${a.nature === 'debit' ? 'חובה' : 'זכות'}</td><td>${esc(a.tag)}</td></tr>`));
    document.getElementById('f').onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      try {
        await api('/api/accounts', { method: 'POST', body: JSON.stringify({ code: f.code.value, name: f.name.value, class: f.class.value }) });
        render();
      } catch (err) { document.getElementById('out').innerHTML = `<div class="note bad">${esc(err.message)}</div>`; }
    };
  }

  // ── course ──────────────────────────────────────────────────────────────────────────────────
  async function course() {
    const c = await api('/api/course');
    view.innerHTML = `<h2>הקורס — הנהלת חשבונות בישראל</h2><p class="sub">${esc(c.about)}</p>
      <div class="chapter-list">` + c.chapters.map((ch) =>
      `<a class="chapter" href="course/${ch.id}"><span class="n">${esc(ch.id)}</span>
        <span><span class="t">${esc(ch.title)}</span><br><span class="s">${esc(ch.summary)}</span></span></a>`).join('') + '</div>';
  }

  async function chapterView(id) {
    const ch = await api('/api/course/' + encodeURIComponent(id));
    view.innerHTML = `<p class="sub"><a href="course">← כל הפרקים</a></p><article class="prose">${mdToHtml(ch.md)}</article>
      <p style="margin-top:16px"><a class="chapter" href="course">כל הפרקים</a></p>`;
  }

  function mdToHtml(md) {
    const lines = md.split('\n');
    const out = [];
    let inCode = false, inList = false, inTable = false;
    const inline = (s) => esc(s)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\*([^*]+)\*/g, '<em>$1</em>');
    const closeList = () => { if (inList) { out.push('</ul>'); inList = false; } };
    const closeTable = () => { if (inTable) { out.push('</tbody></table>'); inTable = false; } };
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i];
      if (l.startsWith('```')) {
        if (inCode) { out.push('</code></pre>'); inCode = false; }
        else { closeList(); closeTable(); out.push('<pre><code>'); inCode = true; }
        continue;
      }
      if (inCode) { out.push(esc(l) + '\n'); continue; }
      const isTable = l.trim().startsWith('|') && lines[i + 1] && /^\|[\s:|-]+\|$/.test(lines[i + 1].trim());
      if (isTable) {
        closeList();
        const cells = l.trim().slice(1, -1).split('|').map((c) => c.trim());
        out.push('<table><thead><tr>' + cells.map((c) => '<th>' + inline(c) + '</th>').join('') + '</tr></thead><tbody>');
        inTable = true;
        i++;
        continue;
      }
      if (inTable && l.trim().startsWith('|')) {
        const cells = l.trim().slice(1, -1).split('|').map((c) => c.trim());
        out.push('<tr>' + cells.map((c) => '<td>' + inline(c) + '</td>').join('') + '</tr>');
        continue;
      }
      if (inTable) closeTable();
      const h = /^(#{1,4})\s+(.*)$/.exec(l);
      if (h) { closeList(); out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); continue; }
      if (/^\s*[-*]\s+/.test(l) || /^\s*\d+\.\s+/.test(l)) {
        if (!inList) { out.push('<ul>'); inList = true; }
        out.push('<li>' + inline(l.replace(/^\s*([-*]|\d+\.)\s+/, '')) + '</li>');
        continue;
      }
      if (l.trim() === '') { closeList(); continue; }
      closeList();
      out.push('<p>' + inline(l) + '</p>');
    }
    if (inCode) out.push('</code></pre>');
    closeList(); closeTable();
    return out.join('\n');
  }

  // ── router ──────────────────────────────────────────────────────────────────────────────────
  async function render() {
    const r = route();
    paintRail(r);
    const parts = r.split('/').filter(Boolean);
    try {
      if (parts.length === 2 && parts[0] === 'ledger') return await accountCard(parts[1]);
      switch (parts[0]) {
        case undefined: return await home();
        case 'journal': return await journal();
        case 'ledger': return await ledger();
        case 'vat': return await vat();
        case 'reports': return await reports();
        case 'accounts': return await accounts();
        case 'course':
          if (parts[1]) return await chapterView(parts[1]);
          return await course();
        default: return await home();
      }
    } catch (e) {
      view.innerHTML = `<div class="note bad">${esc(e.message)}</div>`;
    }
  }

  // the address bar carries the canonical screen, and the shell reads the frame's path
  (() => {
    const canonical = MOUNT + route().replace(/^\//, '');
    if (location.pathname !== canonical) history.replaceState(null, '', canonical);
  })();
  render();
})();
