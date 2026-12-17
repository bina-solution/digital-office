/* version control — the office's OWN two screens, and nothing that displays a repository.
 *
 * The owner's direction (DGO-57) is that 99% of the display is the open-source one: Forgejo is the
 * shell's tile and it renders repositories, diffs, issues, PRs and releases far better than anything
 * written here. So what is left in this app is exactly what only the OFFICE knows and Forgejo cannot:
 * the ACCOUNTS it acts with (GitHub, GitLab, the local forge — tokens in the credential plane) and
 * the MIRRORS it declares (which external repository is copied into the forge for browsing).
 *
 * There is deliberately NO repository list, NO file tree, NO issue/PR/release view and NO code
 * viewer here. An earlier version had all of them; it went into history in DGO-4 and was removed
 * again in DGO-57, because two places that show repositories is one place too many.
 *
 * Vanilla JS, relative URLs (the console serves this app and injects <base href>), no build step.
 */
'use strict';

const $ = (id) => document.getElementById(id);

/* ── the office's language (DGO-3313) ────────────────────────────────────────────────────────────
 * `L(he, en)` is the runtime's, from the block at the top of index.html; the Node sandbox of
 * tools/ui-selfcheck.mjs has no runtime, and reads the Hebrew. The service sends its words twice where it can
 * (`*_en` beside each); a sentence it has only in Hebrew gives way, in an English office, to this screen's own. */
var L = (typeof window !== 'undefined' && typeof window.L === 'function') ? window.L : function (he) { return he; };
const EN = typeof window !== 'undefined' && ((window.BinaLang || {}).lang) === 'en';
const en = (o, k) => (o && ((EN && o[k + '_en']) || o[k])) || '';
const srv = (s) => (s && !(EN && /\p{Script=Hebrew}/u.test(String(s)))) ? s : '';
/** An account's name: the service's English one in an English office (the forge's own default name), else as stored. */
const acctName = (a) => (EN && a.label_en) || a.label || a.login;

/* ── helpers ─────────────────────────────────────────────────────────────────────────────────── */
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
/* `when` is what the service gives: unix SECONDS for a mirror's last run (the registry's own
 * clock), an ISO string elsewhere. Parsing the number as a date string gave no time at all, so
 * every mirror row read " · 1.25GB" — a separator with nothing before it — since the day it shipped. */
function timeAgo(when) {
  if (!when) return '';
  const t = typeof when === 'number' ? when * 1000 : Date.parse(when);
  if (!t) return '';
  const s = Math.round((Date.now() - t) / 1000);
  if (s < 60) return L('עכשיו', 'just now');
  if (s < 3600) return L(`לפני ${Math.round(s / 60)} דק׳`, `${Math.round(s / 60)} min ago`);
  if (s < 86400) return L(`לפני ${Math.round(s / 3600)} שע׳`, `${Math.round(s / 3600)} h ago`);
  if (s < 2592000) { const d = Math.round(s / 86400); return L(`לפני ${d} ימים`, d === 1 ? '1 day ago' : `${d} days ago`); }
  return new Date(t).toLocaleDateString(L('he-IL', 'en-US'));
}
function bytes(n) {
  if (!n && n !== 0) return '';
  if (n > 1024 ** 3) return (n / 1024 ** 3).toFixed(2) + 'GB';
  if (n > 1024 ** 2) return Math.round(n / 1024 ** 2) + 'MB';
  if (n > 1024) return Math.round(n / 1024) + 'KB';
  return n + 'B';
}
const PROVIDER_HE = L({ github: 'GitHub', gitlab: 'GitLab', forgejo: "פורג' מקומי", generic: 'מארח אחר' },
                      { github: 'GitHub', gitlab: 'GitLab', forgejo: 'Local forge', generic: 'Another host' });
/* The states the service really reports (accounts.probe_instance: ok | git_only | needs_action), plus
 * `unknown` — what the CHEAP list returns before anything is probed. Each one is a different sentence
 * to the owner, so each is its own chip; a state this app has not been taught is shown as itself
 * rather than coloured green. */
const STATE_HE = {
  ok: [L('מחובר', 'Connected'), 'ok'],
  git_only: [L('קוד בלבד', 'Code only'), ''],
  needs_action: [L('דורש טיפול', 'Needs attention'), 'bad'],
  unknown: [L('לא נבדק', 'Not checked'), ''],
  // a probe that failed on its own (accounts.probe_instance) — it showed the raw word «error» in both languages
  error: [L('תקלה', 'Error'), 'bad'],
};
const MIRROR_HE = { ok: [L('מסונכרן', 'Synced'), 'ok'], new: [L('עוד לא סונכרן', 'Not synced yet'), ''],
                    error: [L('הסנכרון נכשל', 'Sync failed'), 'bad'] };
function stateChip(a) {
  const [txt, cls] = STATE_HE[a.state] || [a.state || L('לא ידוע', 'Unknown'), ''];
  return `<span class="chip ${cls}">${esc(txt)}</span>`;
}
const ICO = {
  branch: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="6" cy="5" r="2.5"/><circle cx="6" cy="19" r="2.5"/><circle cx="18" cy="9" r="2.5"/><path d="M6 7.5v9M18 11.5c0 4-6 2.5-6 6"/></svg>',
  sync: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 11a8 8 0 0 0-14-5M4 13a8 8 0 0 0 14 5"/><path d="M4 6v5h5M20 18v-5h-5"/></svg>',
  plus: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 5v14M5 12h14"/></svg>',
  ext: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 5h5v5M19 5l-8 8M12 5H7a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/></svg>',
};

/* ── api ─────────────────────────────────────────────────────────────────────────────────────── */
async function jget(path) {
  try {
    const r = await fetch(path, { headers: { accept: 'application/json' } });
    return await r.json();
  } catch (e) {
    return { ok: false, error: L('השירות אינו מגיב', 'The service is not answering') };   // (it added the error's type — «(TypeError)» — which names nothing a person can act on)
  }
}
/* ── state ───────────────────────────────────────────────────────────────────────────────────── */
const S = { accounts: [], active: null, loaded: false, vault_error: null, mirrors: null,
            wiz: { provider: null, method: null } };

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

/* ── accounts ────────────────────────────────────────────────────────────────────────────────── */
const acctById = (id) => S.accounts.find((a) => a.id === id) || null;
/** A mirror names its source by vault id; a person reads labels. */
const _acctLabel = (id) => {
  const a = acctById(id);
  return a ? (acctName(a) || id) : (id || '—');
};

async function loadAccounts(force, probe) {
  if (S.loaded && !force) return;
  const d = await jget('connections?probe=' + (probe ? 1 : 0));
  if (d && d.connections) {
    S.accounts = d.connections;
    S.active = d.active || null;
    S.loaded = true;
    /* A failing vault is not an empty vault: /connections answers 200 with a `reason` when it cannot be
     * read, and reporting that as "no accounts" would send the owner to connect one all over again. A
     * read that SUCCEEDS clears the previous complaint, or a fixed vault keeps showing its old error. */
    S.vault_error = d.reason || null;
  } else if (d && d.error) {
    S.vault_error = d.error;
  }
  renderTop();
  renderNav();
}

function renderTop() {
  /* The account line lives in the MENU's brand now, not in a top bar of our own: navigation is the
     component's, and the one thing this line must say is which credential the office is acting as. */
  if (NAV) NAV.setBrand({ sub: brandSub() });
}

async function viewAccounts() {
  $('main').innerHTML = `<div class="card"><div class="skel">${L('טוען חשבונות…', 'Loading accounts…')}</div></div>`;
  await loadAccounts(true, false);
  const p = await jget('providers');
  const provs = (p && p.providers) || [];
  renderAccounts(provs);
  /* The cheap list paints instantly (it is what makes the screen feel alive); the REAL state of each
   * credential is probed right after, and the chips are corrected. Both matter: a screen that shows
   * "not checked" for a live token, and one that shows a green chip it never earned, are the same bug
   * seen from the owner's side. The second paint is skipped if he has left this screen meanwhile. */
  loadAccounts(true, true).then(() => {
    if (parseHash().parts[0] !== 'mirrors') renderAccounts(provs);
  }).catch(() => {});
}

/* Two accounts of ONE user at one provider look like one row drawn twice (they are two tokens — the
 * vault keeps both, and an account connected again is added, not replaced). Each says whose twin it
 * is, so the owner can tell a duplicate from a mistake of the screen and disconnect the one he
 * does not need. */
function twinsOf(a) {
  /* The login a row can be compared on. `login` is the service's own word for it; a stored hint is
   * "<login>@<host>" (app.py builds it so), so its local part is a login ONLY for that provider's
   * own host — an address from anywhere else (an owner's mailbox, a forge the office does not own)
   * says nothing about which user this credential is. */
  const loginOf = (x) => {
    const known = String(x.login || '').split('@')[0].trim().toLowerCase();
    if (known) return known;
    const hint = String(x.account_hint || '');
    const at = hint.lastIndexOf('@');
    if (at < 1) return '';
    const host = String(x.host || (x.provider === 'github' ? 'github.com'
      : x.provider === 'gitlab' ? 'gitlab.com' : '')).toLowerCase();
    return host && hint.slice(at + 1).toLowerCase() === host ? hint.slice(0, at).toLowerCase() : '';
  };
  /* One provider, and the two cannot be told apart: two logins the provider gave must agree, and an
   * unknown one is not evidence of a DIFFERENT person — reading it as one hides the duplicate the
   * note exists to show. */
  const me = loginOf(a);
  return S.accounts
    .filter((x) => x.id !== a.id && x.provider === a.provider && (!me || !loginOf(x) || loginOf(x) === me))
    .map((x) => acctName(x) || x.account_hint);
}
/** What the service says of an account (a probe's failure, or a note) — in an English office its English words, and
 *  a failure it said only in Hebrew is told in this screen's own words. */
function acctSaid(a) {
  if (!EN) return a.reason || a.note;
  if (a.reason) return srv(a.reason) || 'This account needs attention — check it, or connect it again.';
  return a.note_en || srv(a.note);
}

function renderAccounts(provs) {
  $('main').innerHTML = `
    <div class="card">
      ${S.accounts.map((a) => `
        <div class="item-row">
          <span class="avatar">${esc(((a.login || acctName(a) || '?')).slice(0, 1).toUpperCase())}</span>
          <div class="grow">
            <div class="ttl">${esc(acctName(a))} ${a.id === S.active ? `<span class="chip ok">${L('פעיל', 'Active')}</span>` : ''}</div>
            <div class="sub">
              <span>${esc(PROVIDER_HE[a.provider] || a.provider || '')}</span>
              <span class="ltr">${esc(a.login || a.account_hint || '')}</span>
              ${stateChip(a)}
            </div>
            ${acctSaid(a) ? `<div class="note">${esc(acctSaid(a))}</div>` : ''}
            ${twinsOf(a).length ? `<div class="note">${L('אותו משתמש כמו ', 'Same user as ')}${twinsOf(a).map((l) => L('„', '“') + esc(l) + '”').join(', ')}</div>` : ''}
          </div>
          <div class="row">
            ${a.id === S.active ? '' : `<button class="btn sm" data-act="select" data-id="${esc(a.id)}">${L('בחר כפעיל', 'Make active')}</button>`}
            <button class="btn sm" data-act="probe" data-id="${esc(a.id)}">${L('בדוק', 'Check')}</button>
            <button class="btn sm danger" data-act="del" data-id="${esc(a.id)}">${L('נתק', 'Disconnect')}</button>
          </div>
        </div>`).join('') || `<div class="empty">${S.vault_error
          ? L('לא ניתן להציג את החשבונות — ראו את השגיאה למטה.', 'The accounts cannot be shown — see the error below.')
          : L('לא מחובר אף חשבון. חבר אחד למטה.', 'No account is connected. Connect one below.')}</div>`}
    </div>
    ${S.vault_error ? `<div class="card"><div class="body"><div class="err">${L(`לא ניתן לקרוא את מאגר
      החשבונות: ${esc(S.vault_error)}`, `The account store cannot be read. ${esc(srv(S.vault_error) || 'The vault is not answering.')}`)}</div></div></div>` : ''}
    <div class="card">
      <header><h2>${L('חיבור חשבון חדש', 'Connect a new account')}</h2></header>
      <div class="body">
        <div class="pick" id="ghsign">
          <div class="ttl">${L('התחברות עם GitHub · מומלץ', 'Sign in with GitHub · recommended')}</div>
          <div class="note">${L('כניסה אחת בדף הרשמי של GitHub — בלי להעתיק טוקן. כל כניסה מחברת חשבון אחד; לחשבון נוסף לוחצים שוב.',
            'One sign-in on GitHub\'s own page — no token to copy. Each sign-in connects one account; press again for another.')}</div>
        </div>
        <div id="ghcode" class="hidden"></div>
        <div class="note">${L('או בדרך אחרת:', 'Or another way:')}</div>
        <div class="row" id="prov">${provs.map((x) => `<button class="btn" data-p="${esc(x.id)}">${esc(en(x, 'name'))}</button>`).join('')}</div>
        <div id="method" class="hidden"></div>
        <div id="fields" class="hidden"></div>
      </div>
    </div>`;

  $('main').querySelectorAll('[data-act]').forEach((b) => {
    b.onclick = async () => {
      const id = b.dataset.id;
      if (b.dataset.act === 'select') {
        await fetch('connections/select', {
          method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ id }),
        });
        await loadAccounts(true); viewAccounts();
      } else if (b.dataset.act === 'probe') {
        b.disabled = true;
        await fetch('api/accounts/' + encodeURIComponent(id) + '/probe');
        await loadAccounts(true); viewAccounts();
      } else {
        if (!await binaAsk({ title: L('לנתק את החשבון?', 'Disconnect the account?'),
                             body: L('הטוקן יימחק מהכספת.', 'The token will be deleted from the vault.'),
                             ok: L('ניתוק', 'Disconnect'), danger: true })) return;
        await fetch('api/accounts/' + encodeURIComponent(id), { method: 'DELETE' });
        await loadAccounts(true); viewAccounts();
      }
    };
  });
  // Sign in with GitHub (github_login.py): GitHub's own device flow — the code here, the approval on github.com
  $('ghsign').onclick = async () => {
    const box = $('ghcode');
    box.classList.remove('hidden');
    box.innerHTML = `<div class="note">${L('מבקש קוד מ-GitHub…', 'Asking GitHub for a code…')}</div>`;
    let r;
    try { r = await (await fetch('api/github/signin', { method: 'POST' })).json(); } catch (e) { r = { error: String(e) }; }
    if (!r || !r.code) { box.innerHTML = `<div class="err">${esc(srv(r && r.error) || L('GitHub לא נתן קוד', 'GitHub gave no code'))}</div>`; return; }
    box.innerHTML = `
      <div class="note">${L('1. העתק את הקוד:', '1. Copy the code:')}</div>
      <div class="ttl" dir="ltr" style="font-size:28px;letter-spacing:4px;user-select:all">${esc(r.code)}</div>
      <div class="note">${L('2. פתח את GitHub, היכנס לחשבון שרוצים לחבר, הדבק את הקוד ואשר:',
        '2. Open GitHub, sign in to the account to connect, paste the code and approve:')}</div>
      <a class="btn" href="${esc(r.url)}" target="_blank" rel="noopener" dir="ltr">${esc(r.url)}</a>
      <div class="note" id="ghstate">${L('ממתין לאישור ב-GitHub…', 'Waiting for approval on GitHub…')}</div>`;
    const poll = async () => {
      let s;
      try { s = await (await fetch('api/github/signin/' + encodeURIComponent(r.job))).json(); } catch (e) { s = { state: 'waiting' }; }
      if (s.state === 'done') {
        $('ghstate').textContent = L(`מחובר: ${s.login || s.id}. לחשבון נוסף — לחץ שוב על «התחברות עם GitHub».`,
          `Connected: ${s.login || s.id}. For another account, press “Sign in with GitHub” again.`);
        await loadAccounts(true); viewAccounts();
      } else if (s.state === 'failed' || s.state === 'unknown') {
        $('ghstate').innerHTML = `<span class="err">${esc(srv(s.error) || L('ההתחברות לא הושלמה', 'The sign-in was not completed'))}</span>`;
      } else {
        setTimeout(poll, 3000);
      }
    };
    setTimeout(poll, 3000);
  };
  $('main').querySelectorAll('[data-p]').forEach((b) => {
    b.onclick = () => {
      S.wiz.provider = provs.find((x) => x.id === b.dataset.p);
      S.wiz.method = null;
      const box = $('method');
      box.classList.remove('hidden');
      box.innerHTML = `<div class="note">${L('איך להתחבר:', 'How to connect:')}</div>` +
        (S.wiz.provider.auth_methods || []).map((m) => `
          <div class="pick" data-m="${esc(m.id)}">
            <div class="ttl">${esc(en(m, 'label'))}${m.recommended ? L(' · מומלץ', ' · recommended') : ''}</div>
            <div class="note">${esc(en(m, 'explain'))}</div>
          </div>`).join('');
      box.querySelectorAll('[data-m]').forEach((row) => {
        row.onclick = () => {
          S.wiz.method = (S.wiz.provider.auth_methods || []).find((m) => m.id === row.dataset.m);
          renderWizard();
        };
      });
    };
  });
}

function renderWizard() {
  const box = $('fields');
  const f = (S.wiz.method.fields || []).filter((x) => x.name !== 'readonly');
  box.classList.remove('hidden');
  box.innerHTML = `<div class="field"><label>${L('שם לחיבור (לא חובה)', 'A name for the connection (optional)')}</label><input id="w-label"></div>` +
    f.map((x) => `<div class="field"><label>${esc(en(x, 'label'))}${x.required ? ' *' : ''}</label>
      <input id="w-${esc(x.name)}" type="${x.type === 'password' ? 'password' : 'text'}"
             placeholder="${esc(x.placeholder || '')}" ${x.dir === 'ltr' ? 'dir="ltr"' : ''}></div>`).join('') +
    `<button class="btn primary" id="w-save">${L('אמת ושמור', 'Verify and save')}</button>`;
  $('w-save').onclick = async () => {
    const payload = { provider: S.wiz.provider.id, method: S.wiz.method.id, label: ($('w-label') || {}).value || '' };
    f.forEach((x) => { const el = $('w-' + x.name); if (el) payload[x.name] = el.value; });
    $('w-save').disabled = true; $('w-save').textContent = L('מאמת…', 'Verifying…');
    const r = await fetch('api/accounts', {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload),
    });
    const j = await r.json().catch(() => ({}));
    if (r.ok && j.ok !== false) { binaTell(L('החשבון אומת ונשמר', 'The account was verified and saved')); await loadAccounts(true); viewAccounts(); }
    else {
      binaTell(srv(j.error) || L('האימות נכשל', 'Verification failed'), 'bad');
      $('w-save').disabled = false; $('w-save').textContent = L('אמת ושמור', 'Verify and save');
    }
  };
}

/* ── mirrors ─────────────────────────────────────────────────────────────────────────────────── */
async function loadMirrors() {
  const d = await jget('api/mirrors');
  S.mirrors = (d && d.mirrors) || [];
  return d || {};
}

async function viewMirrors() {
  $('main').innerHTML = `<div class="card"><div class="skel">${L('טוען מראות…', 'Loading mirrors…')}</div></div>`;
  await loadAccounts();
  const meta = await loadMirrors();
  if (meta.forge) FORGE_URL = meta.forge;
  renderNav();
  const rows = S.mirrors;
  const interval = meta.interval_seconds ? L(Math.round(meta.interval_seconds / 60) + ' דק׳', Math.round(meta.interval_seconds / 60) + ' min') : '';
  $('main').innerHTML = `
    <div class="card">
      <header><span class="note">${L(`עותק של מאגר חיצוני בפורג'${interval ? ' · מסונכרן אוטומטית כל ' + esc(interval) : ''}`,
        `A copy of an outside repository in the forge${interval ? ' · synced automatically every ' + esc(interval) : ''}`)}</span>
        <a class="btn sm end" id="open-forge" href="${esc(FORGE_URL)}" target="_blank" rel="noopener">${ICO.ext} ${L("פתח את הפורג'", 'Open the forge')}</a></header>
      ${rows.map((m) => `
        <div class="item-row">
          ${ICO.branch}
          <div class="grow">
            <div class="ttl ltr">${esc(m.source_repo)}</div>
            <div class="sub">
              <span class="chip ${(MIRROR_HE[m.last_status] || ['', 'bad'])[1]}">${esc((MIRROR_HE[m.last_status] || [m.last_status || L('לא ידוע', 'Unknown')])[0])}</span>
              ${m.paused ? `<span class="chip warn">${L('התזמון מושהה', 'Schedule paused')}</span>` : ''}
              ${m.consecutive_failures > 1 ? `<span class="chip warn">${esc(String(m.consecutive_failures))}${L(' כשלים ברצף', ' failures in a row')}</span>` : ''}
              ${m.next_due && m.next_due * 1000 > Date.now() ? `<span>${L('הניסיון הבא בעוד ', 'Next try in ')}${esc(String(Math.max(1, Math.round((m.next_due * 1000 - Date.now()) / 60000))))}${L(' דק׳', ' min')}</span>` : ''}
              <span class="ltr">${L('עותק: ', 'Copy: ')}${esc(m.target_owner + '/' + m.target_repo)}</span>
              <span>${L('מקור: ', 'Source: ')}${esc(_acctLabel(m.source_account))}</span>
              <span>${esc([timeAgo(m.last_run), m.bytes ? bytes(m.bytes) : ''].filter(Boolean).join(' · '))}</span>
            </div>
            ${m.last_error ? `<div class="err">${esc(srv(m.last_error) || 'The last sync failed — sync again, or open the forge to see why.')}</div>` : ''}
          </div>
          <div class="row">
            <a class="btn sm" href="${esc(m.browse_url)}" target="_blank" rel="noopener">${ICO.ext} ${L('פתח', 'Open')}</a>
            <button class="btn sm" data-sync="${esc(m.id)}">${ICO.sync} ${L('סנכרן', 'Sync')}</button>
            <button class="btn sm" data-pause="${esc(m.id)}" data-on="${m.paused ? '0' : '1'}" title="${m.paused ? L('החזר את התזמון', 'Turn the schedule back on') : L('השהה את התזמון — סנכרון ידני ימשיך לעבוד', 'Pause the schedule — a manual sync keeps working')}">${m.paused ? L('▶ הפעל תזמון', '▶ Resume schedule') : L('⏸ השהה תזמון', '⏸ Pause schedule')}</button>
            <button class="btn sm danger" data-del="${esc(m.id)}">${L('הסר', 'Remove')}</button>
          </div>
        </div>`).join('') || `<div class="empty">${L('אין מראות עדיין.', 'No mirrors yet.')}</div>`}
    </div>
    <div class="card">
      <header><h2>${L('הצהרת מראה חדשה', 'Declare a new mirror')}</h2></header>
      <div class="body">
        <div class="field"><label>${L('חשבון מקור', 'Source account')}</label>
          <select id="m-acct">${S.accounts.filter((a) => a.provider !== 'forgejo')
            .map((a) => `<option value="${esc(a.id)}">${esc(acctName(a))} — ${esc(PROVIDER_HE[a.provider] || a.provider)}</option>`).join('')}</select></div>
        <div class="field"><label>${L('מאגר (owner/repo)', 'Repository (owner/repo)')}</label>
          <input id="m-repo" dir="ltr" placeholder="bina-solution/digital-office"></div>
        <div class="field check"><input type="checkbox" id="m-private" checked><label for="m-private">${L("עותק פרטי בפורג'", 'A private copy in the forge')}</label></div>
        <div class="row"><button class="btn primary" id="m-add">${ICO.plus} ${L('צור מראה', 'Create mirror')}</button>
          <span class="note">${L("המאגר יימשך מהספק דרך ה-proxy של הלשכה — הטוקן לא נשמר בפורג'.",
            'The repository is pulled from the provider through the office\'s proxy — the token is not kept in the forge.')}</span></div>
      </div>
    </div>`;

  $('m-add').onclick = async () => {
    const acct = $('m-acct').value;
    const repo = $('m-repo').value.trim();
    if (!acct) { binaTell(L('אין חשבון מקור — חבר חשבון GitHub/GitLab.', 'No source account — connect a GitHub/GitLab account.'), 'bad'); return; }
    if (!repo.includes('/')) { binaTell(L('צורת המאגר: owner/repo', 'Write the repository as owner/repo'), 'bad'); return; }
    $('m-add').disabled = true;
    const r = await fetch('api/mirrors', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ source_account: acct, repo, private: $('m-private').checked }),
    });
    const j = await r.json().catch(() => ({}));
    $('m-add').disabled = false;
    if (!r.ok || j.ok === false) { binaTell(srv(j.error) || L('יצירת המראה נכשלה', 'Creating the mirror failed'), 'bad'); return; }
    binaTell(L('המראה נוצרה — הסנכרון רץ ברקע', 'The mirror was created — the sync runs in the background'));
    viewMirrors();
  };
  $('main').querySelectorAll('[data-sync]').forEach((b) => {
    b.onclick = async () => {
      b.disabled = true; const busy = binaTell(L('מסנכרן…', 'Syncing…'));
      const r = await fetch(`api/mirrors/${encodeURIComponent(b.dataset.sync)}/sync`, { method: 'POST' }).catch(() => null);
      const j = r ? await r.json().catch(() => ({})) : {};
      busy.remove(); b.disabled = false;
      // «הסנכרון הופעל» used to be said whatever came back - also when nothing did
      if (r && r.ok && j.ok !== false) binaTell(L('הסנכרון הופעל', 'The sync started'));
      else binaTell(srv(j.error) || L('הפעלת הסנכרון נכשלה', 'Starting the sync failed'), 'bad');
    };
  });
  $('main').querySelectorAll('[data-pause]').forEach((b) => {
    b.onclick = async () => {
      b.disabled = true;
      const r = await fetch(`api/mirrors/${encodeURIComponent(b.dataset.pause)}/pause?on=${b.dataset.on === '1' ? 1 : 0}`,
                            { method: 'POST' }).catch(() => null);
      const j = r ? await r.json().catch(() => ({})) : {};
      b.disabled = false;
      if (r && r.ok && j.ok !== false) { binaTell((EN ? (j.note_en || srv(j.note)) : j.note) || L('עודכן', 'Updated')); viewMirrors(); }
      else binaTell(srv(j.error) || L('עדכון התזמון נכשל', 'Updating the schedule failed'), 'bad');
    };
  });
  $('main').querySelectorAll('[data-del]').forEach((b) => {
    b.onclick = async () => {
      if (!await binaAsk({ title: L('להסיר את המראה?', 'Remove the mirror?'), body: L("העותק בפורג' נשאר.", 'The copy in the forge stays.'),
                           ok: L('הסרה', 'Remove'), danger: true })) return;
      await fetch(`api/mirrors/${encodeURIComponent(b.dataset.del)}`, { method: 'DELETE' }).catch(() => null);
      viewMirrors();
    };
  });
}

/* ── router: two screens, and that is the whole app ──────────────────────────────────────────── */
/* The forge's browser-facing origin is NOT hardcoded here: /api/mirrors reports it (mirrors.public_base,
   which is the one place that knows whether the office is on localhost or a real domain), and this is
   only the fallback for the moment before that answer arrives. */
let FORGE_URL = 'http://forge.localhost:8080';

/* The address is the state (G83): the screen is the URL's PATH under this app's mount —
   `/a/git-accounts/mirrors` framed, `/mirrors` on its own host — because that is what the console
   mirrors into its own address. The mount is document.baseURI's folder. An old `#/mirrors` link still
   lands on its screen; the next go() writes the path. */
function mountPath() {
  return new URL('.', document.baseURI).pathname;
}
function parseHash() {
  const mount = mountPath();
  const own = location.pathname.startsWith(mount) ? location.pathname.slice(mount.length) : '';
  const raw = own || location.hash.replace(/^#\/?/, '');
  const [pathPart, queryPart] = raw.split('?');
  return { parts: pathPart.split('/').filter((x) => x !== '').map(decodeURIComponent),
           q: new URLSearchParams(queryPart || location.search.slice(1)) };
}
/** Go to a screen: one address per screen, written with pushState, then drawn. */
function go(route) {
  const to = mountPath() + route;
  if (location.pathname === to && !location.hash) return;   // already there: no repaint, no refetch
  history.pushState(null, '', to);
  router();
}

async function router() {
  const mirrors = parseHash().parts[0] === 'mirrors';
  const t = $('viewTitle');
  if (t) t.textContent = mirrors ? L('מראות', 'Mirrors') : L('חשבונות', 'Accounts');
  document.title = mirrors ? L('ניהול גרסאות — מראות', 'Version control — mirrors') : L('ניהול גרסאות — חשבונות', 'Version control — accounts');
  markRoute();
  return mirrors ? viewMirrors() : viewAccounts();
}

/* ── the menu: DECLARED, never hand-built ──────────────────────────────────────────────────────
 * The shell owns navigation (DGO-52/53). This app hands the shared component a DESCRIPTION of what
 * it has — its two screens, the mirrors it declares, the account it is acting as — and the component
 * builds every row, owns the breakpoints (full menu / rail / drawer) and remembers the rail the
 * owner chose. There is no menu markup in index.html and no row is built here; the five promises an
 * adopter makes are executed by `node platform-base/bina-ui/test_bina_nav.mjs`, and gate G27 keeps the
 * component byte-identical in every app that carries it. */
let NAV = null;

/** Which account the app is acting as — the brand's context line, as bina-ds has it. */
function brandSub() {
  const a = acctById(S.active) || S.accounts[0];
  if (!a) return L('אין חשבון מחובר', 'No account connected');
  return (a.login || acctName(a)) + ' · ' + (PROVIDER_HE[a.provider] || a.provider || '');
}
function openForge() { if (FORGE_URL) window.open(FORGE_URL, '_blank', 'noopener'); }
/** The one action this app always has: connect an account. It lands ON the wizard, not near it. */
function startConnect() {
  go('accounts');
  setTimeout(() => {
    const b = document.querySelector('#prov [data-p]');
    if (b) { b.scrollIntoView({ block: 'center' }); b.focus(); }
  }, 500);
}

function navSections() {
  const sections = [{
    id: 'screens',
    title: L('מסכים', 'Screens'),
    items: [
      { id: 'accounts', label: L('חשבונות', 'Accounts'), icon: 'key', meta: String(S.accounts.length || '') },
      { id: 'mirrors', label: L('מראות', 'Mirrors'), icon: 'repo', meta: String((S.mirrors || []).length || '') },
    ],
  }];
  /* The mirrors are this app's working objects, so they are rows — with the state the service
     reported, and a badge only when something is WRONG (a menu that decorates every row with a
     count nobody asked for is noise). */
  const rows = (S.mirrors || []).map((m) => ({
    id: 'mirror:' + m.id, label: m.source_repo, icon: 'git',
    // the state in words, as the mirror's own chip says it (it showed the raw key — «error», «new» — in both languages)
    meta: (MIRROR_HE[m.last_status] || [m.last_status || ''])[0],
    badge: m.last_status === 'error' ? '!' : '',
  }));
  if (rows.length) sections.push({ id: 'mirrors', title: L('מראות', 'Mirrors'), items: rows });
  return sections;
}

function markRoute() {
  if (NAV) NAV.setActive(parseHash().parts[0] === 'mirrors' ? 'mirrors' : 'accounts');
}

/** Mount (and re-mount when the data changes) — a remount is safe: the component reads the rail
 *  state out of localStorage at mount, so nothing the owner chose is lost by rebuilding the rows. */
let NAV_SIG = '';
function renderNav() {
  const el = $('sideNav');
  if (!el || typeof BinaNav === 'undefined') return null;
  /* Remounting closes an open drawer, so it happens only when the DECLARATION really changed — the
     second paint of the accounts screen (the probed states) must not slam a phone's menu shut. */
  const sig = JSON.stringify([brandSub(), navSections()]);
  if (NAV && sig === NAV_SIG) { renderTop(); markRoute(); return NAV; }
  NAV_SIG = sig;
  el.innerHTML = '';
  el.classList.remove('bnv');
  NAV = BinaNav.mount(el, {
    id: 'git',
    brand: { name: L('ניהול גרסאות', 'Version control'), sub: brandSub(), avatar: L('ג', 'V') },
    primary: { label: L('חבר חשבון', 'Connect an account'), icon: 'plus', onClick: startConnect },
    sections: navSections(),
    footer: { items: [{ id: 'forge', label: L("פתח את הפורג'", 'Open the forge'), icon: 'repo', onClick: openForge }] },
    onPick: (id) => {
      if (id === 'accounts') go('accounts');
      else if (id === 'mirrors' || String(id).indexOf('mirror:') === 0) go('mirrors');
    },
  });
  const t = $('navToggle');
  if (t && !t.innerHTML.trim()) t.innerHTML = BinaNav.svg('menu');
  markRoute();
  return NAV;
}

/* ── wiring ──────────────────────────────────────────────────────────────────────────────────── */
window.addEventListener('popstate', router);       // back and forward walk the screens
window.addEventListener('hashchange', router);     // an old `#/…` link typed or pasted in place

(async function boot() {
  renderNav();
  await loadAccounts();
  renderNav();
  await router();
})();
