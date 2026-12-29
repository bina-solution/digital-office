/* «חשבונות» — the screen (DGO-2632). The office's accounts, each linked to the entity it is: the list, and each
 * account's card over it with its entity, its ways in and what is missing. Everything is the server's (GET api/accounts):
 * this file draws it. Routes, kept in the app's own address (G83): ROOT (the list) · ROOT u/<name> (one account). */
/* what a failed request is called when the service sent no sentence of its own — the office's words (G27) */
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
  'use strict';
  const ROOT = window.ACC_ROOT || '/';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // the DGO's language (DGO-3313): bina-lang.js's `L`, in the page
  const L = window.L || ((he) => he);
  const EN = L('he', 'en') === 'en';
  const inLang = (o, k) => (EN && o[k + '_en']) || o[k + '_he'] || '';      // what the server says in both
  const need = (n) => (EN && n.en) || n.he;
  const until = (a) => (a.until ? L(' עד ', ' until ') + esc(EN ? a.until : a.until.split('-').reverse().join('.')) : '');
  const WAYS = [['password', L('סיסמה', 'Password')], ['mail', L('קוד במייל', 'Code by email')], ['telegram', L('קוד בטלגרם', 'Code by Telegram')]];
  const ROLE_SAYS = { admin: L('כל היישומים, וניהול הלשכה', 'Every app, and managing the DGO'),
    member: L('יישומי העבודה; בלי יישומי הניהול', 'The work apps; not the management apps'), agent: L('הסוכן של הלשכה', "The DGO's agent") };
  let DATA = null, openName = '';

  async function api(method, path, body) {
    const r = await fetch(ROOT + 'api/' + path, {
      method, credentials: 'same-origin',
      headers: body !== undefined ? { 'content-type': 'application/json' } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }).catch(binaNoAnswer);
    let data = {};
    try { data = await r.json(); } catch (e) { data = {}; }
    if (!r.ok) throw new Error(data.detail || binaSaid(r.status));
    return data;
  }
  // a notice in the page; with `undo`, a way back on it for a while
  let toastTimer = 0;
  function toast(t, undo) {
    const el = $('toast');
    el.innerHTML = esc(t) + (undo ? ` <button class="btn" type="button" id="toast-undo">${L('ביטול', 'Undo')}</button>` : '');
    el.hidden = false;
    if (undo) $('toast-undo').onclick = () => { el.hidden = true; undo(); };
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, undo ? 8000 : 3500);
  }
  const initial = (a) => esc((a.display || a.name).trim().charAt(0) || '?');
  const isOpen = (on) => (on ? L('פתוח', 'Open') : L('סגור', 'Closed'));
  const ways = (a) => WAYS.map(([k, said]) => `<span class="way${a.ways[k] ? ' on' : ''}" title="${isOpen(a.ways[k])}">${said}</span>`).join('');

  function drawRoads() {
    const r = DATA.roads, off = L('כבוי בלשכה הזו', 'Off in this DGO');
    const cell = (k, on, yes, no) => `<div><div class="k">${k}</div><div class="v ${on ? 'on' : 'off'}">${on ? yes : no}</div></div>`;
    $('roads').innerHTML = cell(WAYS[0][1], true, L('פתוחה לכל חשבון שבחר סיסמה', 'Open to every account that chose a password'), '') +
      cell(WAYS[1][1], r.mail, L('פתוח בלשכה הזו', 'Open in this DGO'), off) +
      cell(WAYS[2][1], r.telegram, L('פתוח, לחשבון שקושר לטלגרם', 'Open, to an account linked to Telegram'), off);
    const s = DATA.signin || {};
    $('signin').hidden = !!s.ok;
    $('signin').textContent = s.ok ? '' : L('הכניסה של הלשכה לא ענתה, אז הרשימה מראה רק את הקישורים לישויות: ',
      "The DGO's sign-in did not answer, so the list shows only the links to entities: ") + (s.said || '');
  }

  function drawList() {
    const list = DATA.accounts;
    $('list').innerHTML = list.length ? list.map((a) => {
      const ent = a.entity && a.entity.name ? a.entity.name : L('בלי ישות', 'No entity');
      const more = a.needs.length - 1;
      const miss = a.needs.length ? `<div class="need">${L('חסר: ', 'Missing: ')}${esc(need(a.needs[0]))}${more ? L(` (ועוד ${more})`, ` (and ${more} more)`) : ''}</div>` : '';
      return `<button class="row" type="button" role="listitem" data-n="${esc(a.name)}" title="${L('פתיחת החשבון', 'Open the account')} ${esc(a.name)}">` +
        `<span class="av ${a.state}" aria-hidden="true">${initial(a)}</span>` +
        `<span class="who"><span class="name">${esc(a.display)} <span class="tag">${esc(inLang(a, 'role'))}</span></span>` +
        `<span class="sub"><span class="mono">${esc(a.name)}</span> · ${esc(ent)}</span>${miss}</span>` +
        `<span class="ways">${ways(a)}</span><span class="pill ${a.state}">${esc(inLang(a, 'state'))}${until(a)}</span></button>`;
    }).join('') : `<div class="empty">${L('אין עדיין חשבונות בלשכה הזו. «+ חשבון» מוסיף אחד, מקושר לישות.', 'This DGO has no accounts yet. “+ Account” adds one, linked to an entity.')}</div>`;
    const apart = DATA.apart || [];
    $('apart').hidden = !apart.length;
    $('apart').textContent = apart.length ? (apart.length === 1
      ? L('ועוד חשבון אחד שלא נכנס בעצמו (הסוכן של הלשכה או חשבון שירות): ', "And one account that does not sign in itself (the DGO's agent or a service account): ")
      : L(`ועוד ${apart.length} חשבונות שלא נכנסים בעצמם (הסוכן של הלשכה וחשבונות שירות): `,
        `And ${apart.length} accounts that do not sign in themselves (the DGO's agent and service accounts): `)) + apart.map((x) => x.name).join(', ') : '';
    $('list').querySelectorAll('.row').forEach((b) => { b.onclick = () => open(b.dataset.n, true); });
  }

  function entityHref(id) {
    // under the console, «ישויות» is the sibling mount: /a/accounts/ → /a/entities/e/<id>
    return /\/a\/accounts\/$/.test(ROOT) ? ROOT.replace(/accounts\/$/, 'entities/e/' + encodeURIComponent(id)) : '';
  }

  function roadWhy(a, k) {
    const r = DATA.roads, ent = a.entity || {};
    if (a.ways[k]) return k === 'password' ? L('בחר/ה סיסמה', 'Chose a password') : k === 'mail' ? L('הקוד נשלח למייל של החשבון', "The code goes to the account's email")
      : L('הקוד נשלח בבוט של הלשכה לטלגרם שקושר', "The DGO's bot sends the code to the linked Telegram");
    if (a.state !== 'active') return L('אחרי שהחשבון ייכנס ללשכה', 'After the account signs in to the DGO');
    if (k === 'password') return L('לחשבון הזה אין סיסמה', 'This account has no password');
    if (k === 'mail') return r.mail ? L('אין לחשבון מייל שאפשר לשלוח אליו', 'The account has no email to send to') : L('הלשכה הזו לא שולחת מייל', 'This DGO does not send email');
    if (!r.telegram) return L('כבוי בלשכה הזו', 'Off in this DGO');
    return ent.telegram ? L('הטלגרם שבישות עוד לא קושר לכניסה', "The entity's Telegram is not linked to the sign-in yet") : L('אין טלגרם בישות', 'The entity has no Telegram');
  }

  function drawCard(a) {
    const ent = a.entity, NONE = L('חסר', 'Missing');
    const href = ent ? entityHref(ent.id) : '';
    const val = (v, miss) => v ? esc(v) : `<span class="miss">${miss}</span>`;
    const entBlock = ent ? `<dl class="kv">
        <dt>${L('שם', 'Name')}</dt><dd>${href ? `<a href="${esc(href)}" target="_top">${esc(ent.name)}</a>` : esc(ent.name)}</dd>
        <dt>${L('מייל', 'Email')}</dt><dd class="mono">${val(ent.email, NONE)}</dd>
        <dt>${L('נייד', 'Mobile')}</dt><dd class="mono">${val(ent.phone, NONE)}</dd>
        <dt>${L('טלגרם', 'Telegram')}</dt><dd class="mono">${val(ent.telegram, NONE)}</dd></dl>`
      : `<p class="miss">${a.entity_unreachable ? L('«ישויות» לא ענתה — פרטי האדם לא נקראו', "Entities did not answer — the person's details were not read")
        : L('החשבון לא מקושר לאף ישות', 'The account is linked to no entity')}</p>`;
    const shut = L('סגירה', 'Close');
    $('layer').innerHTML = `<div class="scrim" id="scrim"></div>
      <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="d-title">
        <div class="d-head"><span class="av ${a.state}" aria-hidden="true">${initial(a)}</span>
          <div style="min-width:0"><h2 id="d-title">${esc(a.display)}</h2><span class="pill ${a.state}">${esc(inLang(a, 'state'))}</span></div>
          <button class="x" type="button" id="close" title="${shut}" aria-label="${shut}">×</button></div>
        <div class="d-body">
          <section class="sec"><h3>${L('החשבון', 'The account')}</h3><dl class="kv">
            <dt>${L('שם משתמש', 'Username')}</dt><dd class="mono">${esc(a.name)}</dd>
            <dt>${L('הרשאות', 'Permissions')}</dt><dd>${esc(inLang(a, 'role'))} — ${esc(ROLE_SAYS[a.role] || '')}</dd>
            <dt>${L('מצב', 'State')}</dt><dd>${esc(inLang(a, 'state'))}${a.until ? L(' — ההזמנה בתוקף', ' — the invitation is good') + until(a) : ''}</dd>
            <dt>${L('מייל בכניסה', 'Sign-in email')}</dt><dd class="mono">${val(a.email, a.state === 'planned' ? L('ייקבע בהזמנה', 'Set by the invitation') : L('אין', 'None'))}</dd></dl></section>
          <section class="sec"><h3>${L('הישות', 'The entity')}</h3>${entBlock}
            <div class="foot"><button class="btn" type="button" id="relink" title="${L('בחירת האדם שהחשבון הזה הוא', 'Choose the person this account is')}">${ent ? L('שינוי ישות', 'Change the entity') : L('קישור לישות', 'Link to an entity')}</button>
              ${ent ? `<button class="btn danger" type="button" id="unlink" title="${L('הסרת הקישור בלבד — הכניסה של החשבון לא משתנה', "Removes only the link — the account's sign-in does not change")}">${L('הסרת הקישור', 'Remove the link')}</button>` : ''}</div></section>
          <section class="sec"><h3>${L('דרכי כניסה', 'Ways to sign in')}</h3>${WAYS.map(([k, said]) =>
            `<div class="road"><span class="way${a.ways[k] ? ' on' : ''}">${said}</span><span>${isOpen(a.ways[k])}</span><span class="why">${esc(roadWhy(a, k))}</span></div>`).join('')}</section>
          ${a.needs.length ? `<section class="sec"><h3>${L('מה חסר', 'What is missing')}</h3><ul class="needs">${a.needs.map((n) => `<li>${esc(need(n))}</li>`).join('')}</ul></section>` : ''}
        </div></aside>`;
    $('scrim').onclick = close;
    $('close').onclick = close;
    $('relink').onclick = () => pickEntity(a);
    if ($('unlink')) $('unlink').onclick = () => unlink(a);
    $('close').focus();
  }

  function setRoute(name, push) {
    const url = ROOT + (name ? 'u/' + encodeURIComponent(name) : '');
    if (location.pathname !== url) history[push ? 'pushState' : 'replaceState'](null, '', url);
  }
  function open(name, push) {
    const a = DATA && DATA.accounts.find((x) => x.name === name);
    if (!a) { close(); return; }
    openName = name;
    setRoute(name, push);
    drawCard(a);
  }
  function close() {
    openName = '';
    $('layer').innerHTML = '';
    setRoute('', true);
  }

  async function load() {
    try {
      DATA = await api('GET', 'accounts');
    } catch (e) {
      $('list').innerHTML = `<div class="empty">${L('החשבונות לא נטענו: ', 'The accounts did not load: ')}${esc(e.message)}</div>`;
      return;
    }
    drawRoads();
    drawList();
    if (openName) open(openName, false);
  }

  async function saveLink(name, body, said, undo) {
    await api('PUT', 'accounts/' + encodeURIComponent(name), body);
    toast(said, undo);
    await load();
  }

  async function unlink(a) {
    const before = { entity: a.entity_id, role: a.role === 'agent' ? 'member' : a.role };
    try {
      await api('DELETE', 'accounts/' + encodeURIComponent(a.name));
      toast(L('הקישור הוסר. הכניסה של החשבון לא השתנתה.', "The link was removed. The account's sign-in did not change."),
        () => saveLink(a.name, before, L('הקישור חזר.', 'The link is back.')).catch((e) => toast(e.message)));
      await load();
    } catch (e) { toast(e.message); }
  }

  // one picker for both: a new account (name, person, role) and another entity for an account that exists
  function pickEntity(a) {
    const isNew = !a;
    let chosen = a && a.entity_id || '', timer = 0;
    $('layer').insertAdjacentHTML('beforeend', `<div class="scrim" id="m-scrim" style="z-index:29"></div>
      <div class="modal" role="dialog" aria-modal="true" aria-labelledby="m-title"><form class="card" id="m-form">
        <h2 id="m-title">${isNew ? L('חשבון חדש', 'New account') : L('הישות של ', 'The entity of ') + esc(a.display)}</h2>
        <p class="sub">${isNew ? L('שם המשתמש בלשכה, האדם שהוא, וההרשאות. הכניסה עצמה — הזמנה או קוד — יוצאת למייל ולטלגרם שבישות.',
          "The username in the DGO, the person it is, and the permissions. The sign-in itself — an invitation or a code — goes to the entity's email and Telegram.")
          : L('האדם שהחשבון הזה הוא. כל הפרטים שלו נשמרים ב«ישויות».', 'The person this account is. All their details are kept in Entities.')}</p>
        ${isNew ? `<div class="field"><label for="m-name">${L('שם משתמש', 'Username')}</label><input id="m-name" class="mono" required pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{0,31}" autocomplete="off" placeholder="examplen"></div>
          <div class="field"><label for="m-role">${L('הרשאות', 'Permissions')}</label><select id="m-role"><option value="admin">${L('הרשאות מלאות — כל היישומים', 'Full permissions — every app')}</option><option value="member">${L('חבר/ה — יישומי העבודה', 'Member — the work apps')}</option></select></div>` : ''}
        <div class="field"><label for="m-q">${L('אדם ב«ישויות»', 'A person in Entities')}</label><input id="m-q" type="search" placeholder="${L('חיפוש: שם, מייל, טלפון', 'Search: name, email, phone')}" autocomplete="off"></div>
        <div class="picks" id="m-picks" role="listbox" aria-label="${L('אנשים', 'People')}"><div class="empty">${L('טוען…', 'Loading…')}</div></div>
        <div class="err" id="m-err" role="alert"></div>
        <div class="foot"><button class="btn primary" type="submit" id="m-save">${L('שמירה', 'Save')}</button><button class="btn" type="button" id="m-cancel">${L('ביטול', 'Cancel')}</button></div>
      </form></div>`);
    const done = () => { ['m-scrim'].forEach((id) => $(id) && $(id).remove()); const m = document.querySelector('.modal'); if (m) m.remove(); };
    async function find() {
      try {
        const got = await api('GET', 'people?q=' + encodeURIComponent($('m-q').value.trim()));
        $('m-picks').innerHTML = got.people.length ? got.people.map((p) =>
          `<button class="pick" type="button" role="option" data-id="${esc(p.id)}" aria-pressed="${p.id === chosen}">${esc(p.name)}<span class="sub mono">${esc(p.key || p.id)}</span></button>`).join('')
          : `<div class="empty">${L('אין אדם כזה ב«ישויות». מוסיפים אותו שם, ואז חוזרים לכאן.', 'Entities has no such person. Add them there, then come back here.')}</div>`;
        $('m-picks').querySelectorAll('.pick').forEach((b) => { b.onclick = () => {
          chosen = b.dataset.id;
          $('m-picks').querySelectorAll('.pick').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
        }; });
      } catch (e) { $('m-picks').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
    }
    $('m-q').oninput = () => { clearTimeout(timer); timer = setTimeout(find, 250); };
    $('m-cancel').onclick = done;
    $('m-scrim').onclick = done;
    $('m-form').onsubmit = async (ev) => {
      ev.preventDefault();
      const name = isNew ? $('m-name').value.trim() : a.name;
      if (!chosen) { $('m-err').textContent = L('בחרו את האדם שהחשבון הוא.', 'Choose the person the account is.'); return; }
      $('m-save').setAttribute('aria-busy', 'true');
      try {
        const before = !isNew && a.entity_id ? { entity: a.entity_id } : null;
        await saveLink(name, isNew ? { entity: chosen, role: $('m-role').value } : { entity: chosen },
          isNew ? L('החשבון נוסף, מקושר לישות.', 'The account was added, linked to its entity.') : L('הישות של החשבון השתנתה.', "The account's entity was changed."),
          before ? () => saveLink(name, before, L('הישות הקודמת חזרה.', 'The previous entity is back.')).catch((e) => toast(e.message)) : undefined);
        done();
        open(name, true);
      } catch (e) { $('m-err').textContent = e.message; }
      finally { const s = $('m-save'); if (s) s.removeAttribute('aria-busy'); }
    };
    (isNew ? $('m-name') : $('m-q')).focus();
    find();
  }

  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const m = document.querySelector('.modal');
    if (m) { m.remove(); const s = $('m-scrim'); if (s) s.remove(); return; }
    if (openName) close();
  });
  window.addEventListener('popstate', () => {
    const m = /\/u\/([^/]+)\/?$/.exec(location.pathname);
    openName = m ? decodeURIComponent(m[1]) : '';
    if (openName) open(openName, false); else $('layer').innerHTML = '';
  });
  $('new').onclick = () => pickEntity(null);
  const m = /\/u\/([^/]+)\/?$/.exec(location.pathname);
  openName = m ? decodeURIComponent(m[1]) : '';
  load();
})();
