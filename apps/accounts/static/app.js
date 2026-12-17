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
  const WAYS = [['password', 'סיסמה'], ['mail', 'קוד במייל'], ['telegram', 'קוד בטלגרם']];
  const ROLE_SAYS = { admin: 'כל היישומים, וניהול הלשכה', member: 'יישומי העבודה; בלי יישומי הניהול', agent: 'הסוכן של הלשכה' };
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
    el.innerHTML = esc(t) + (undo ? ' <button class="btn" type="button" id="toast-undo">ביטול</button>' : '');
    el.hidden = false;
    if (undo) $('toast-undo').onclick = () => { el.hidden = true; undo(); };
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, undo ? 8000 : 3500);
  }
  const initial = (a) => esc((a.display || a.name).trim().charAt(0) || '?');
  const ways = (a) => WAYS.map(([k, he]) => `<span class="way${a.ways[k] ? ' on' : ''}" title="${a.ways[k] ? 'פתוח' : 'סגור'}">${he}</span>`).join('');

  function drawRoads() {
    const r = DATA.roads;
    const cell = (k, on, yes, no) => `<div><div class="k">${k}</div><div class="v ${on ? 'on' : 'off'}">${on ? yes : no}</div></div>`;
    $('roads').innerHTML = cell('סיסמה', true, 'פתוחה לכל חשבון שבחר סיסמה', '') +
      cell('קוד במייל', r.mail, 'פתוח בלשכה הזו', 'כבוי בלשכה הזו') +
      cell('קוד בטלגרם', r.telegram, 'פתוח, לחשבון שקושר לטלגרם', 'כבוי בלשכה הזו');
    const s = DATA.signin || {};
    $('signin').hidden = !!s.ok;
    $('signin').textContent = s.ok ? '' : 'הכניסה של הלשכה לא ענתה, אז הרשימה מראה רק את הקישורים לישויות: ' + (s.said || '');
  }

  function drawList() {
    const list = DATA.accounts;
    $('list').innerHTML = list.length ? list.map((a) => {
      const ent = a.entity && a.entity.name ? a.entity.name : 'בלי ישות';
      const need = a.needs.length ? `<div class="need">חסר: ${esc(a.needs[0].he)}${a.needs.length > 1 ? ` (ועוד ${a.needs.length - 1})` : ''}</div>` : '';
      return `<button class="row" type="button" role="listitem" data-n="${esc(a.name)}" title="פתיחת החשבון ${esc(a.name)}">` +
        `<span class="av ${a.state}" aria-hidden="true">${initial(a)}</span>` +
        `<span class="who"><span class="name">${esc(a.display)} <span class="tag">${esc(a.role_he)}</span></span>` +
        `<span class="sub"><span class="mono">${esc(a.name)}</span> · ${esc(ent)}</span>${need}</span>` +
        `<span class="ways">${ways(a)}</span><span class="pill ${a.state}">${esc(a.state_he)}${a.until ? ' עד ' + esc(a.until.split('-').reverse().join('.')) : ''}</span></button>`;
    }).join('') : '<div class="empty">אין עדיין חשבונות בלשכה הזו. «+ חשבון» מוסיף אחד, מקושר לישות.</div>';
    const apart = DATA.apart || [];
    $('apart').hidden = !apart.length;
    $('apart').textContent = apart.length ? `ועוד ${apart.length} חשבונות שלא נכנסים בעצמם (הסוכן של הלשכה וחשבונות שירות): ` + apart.map((x) => x.name).join(', ') : '';
    $('list').querySelectorAll('.row').forEach((b) => { b.onclick = () => open(b.dataset.n, true); });
  }

  function entityHref(id) {
    // under the console, «ישויות» is the sibling mount: /a/accounts/ → /a/entities/e/<id>
    return /\/a\/accounts\/$/.test(ROOT) ? ROOT.replace(/accounts\/$/, 'entities/e/' + encodeURIComponent(id)) : '';
  }

  function roadWhy(a, k) {
    const r = DATA.roads, ent = a.entity || {};
    if (a.ways[k]) return k === 'password' ? 'בחר/ה סיסמה' : k === 'mail' ? 'הקוד נשלח למייל של החשבון' : 'הקוד נשלח בבוט של הלשכה לטלגרם שקושר';
    if (a.state !== 'active') return 'אחרי שהחשבון ייכנס ללשכה';
    if (k === 'password') return 'לחשבון הזה אין סיסמה';
    if (k === 'mail') return r.mail ? 'אין לחשבון מייל שאפשר לשלוח אליו' : 'הלשכה הזו לא שולחת מייל';
    if (!r.telegram) return 'כבוי בלשכה הזו';
    return ent.telegram ? 'הטלגרם שבישות עוד לא קושר לכניסה' : 'אין טלגרם בישות';
  }

  function drawCard(a) {
    const ent = a.entity;
    const href = ent ? entityHref(ent.id) : '';
    const val = (v, miss) => v ? esc(v) : `<span class="miss">${miss}</span>`;
    const entBlock = ent ? `<dl class="kv">
        <dt>שם</dt><dd>${href ? `<a href="${esc(href)}" target="_top">${esc(ent.name)}</a>` : esc(ent.name)}</dd>
        <dt>מייל</dt><dd class="mono">${val(ent.email, 'חסר')}</dd>
        <dt>נייד</dt><dd class="mono">${val(ent.phone, 'חסר')}</dd>
        <dt>טלגרם</dt><dd class="mono">${val(ent.telegram, 'חסר')}</dd></dl>`
      : `<p class="miss">${a.entity_unreachable ? '«ישויות» לא ענתה — פרטי האדם לא נקראו' : 'החשבון לא מקושר לאף ישות'}</p>`;
    $('layer').innerHTML = `<div class="scrim" id="scrim"></div>
      <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="d-title">
        <div class="d-head"><span class="av ${a.state}" aria-hidden="true">${initial(a)}</span>
          <div style="min-width:0"><h2 id="d-title">${esc(a.display)}</h2><span class="pill ${a.state}">${esc(a.state_he)}</span></div>
          <button class="x" type="button" id="close" title="סגירה" aria-label="סגירה">×</button></div>
        <div class="d-body">
          <section class="sec"><h3>החשבון</h3><dl class="kv">
            <dt>שם משתמש</dt><dd class="mono">${esc(a.name)}</dd>
            <dt>הרשאות</dt><dd>${esc(a.role_he)} — ${esc(ROLE_SAYS[a.role] || '')}</dd>
            <dt>מצב</dt><dd>${esc(a.state_he)}${a.until ? ' — ההזמנה בתוקף עד ' + esc(a.until.split('-').reverse().join('.')) : ''}</dd>
            <dt>מייל בכניסה</dt><dd class="mono">${val(a.email, a.state === 'planned' ? 'ייקבע בהזמנה' : 'אין')}</dd></dl></section>
          <section class="sec"><h3>הישות</h3>${entBlock}
            <div class="foot"><button class="btn" type="button" id="relink" title="בחירת האדם שהחשבון הזה הוא">${ent ? 'שינוי ישות' : 'קישור לישות'}</button>
              ${ent ? '<button class="btn danger" type="button" id="unlink" title="הסרת הקישור בלבד — הכניסה של החשבון לא משתנה">הסרת הקישור</button>' : ''}</div></section>
          <section class="sec"><h3>דרכי כניסה</h3>${WAYS.map(([k, he]) =>
            `<div class="road"><span class="way${a.ways[k] ? ' on' : ''}">${he}</span><span>${a.ways[k] ? 'פתוח' : 'סגור'}</span><span class="why">${esc(roadWhy(a, k))}</span></div>`).join('')}</section>
          ${a.needs.length ? `<section class="sec"><h3>מה חסר</h3><ul class="needs">${a.needs.map((n) => `<li>${esc(n.he)}</li>`).join('')}</ul></section>` : ''}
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
      $('list').innerHTML = `<div class="empty">החשבונות לא נטענו: ${esc(e.message)}</div>`;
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
      toast('הקישור הוסר. הכניסה של החשבון לא השתנתה.', () => saveLink(a.name, before, 'הקישור חזר.').catch((e) => toast(e.message)));
      await load();
    } catch (e) { toast(e.message); }
  }

  // one picker for both: a new account (name, person, role) and another entity for an account that exists
  function pickEntity(a) {
    const isNew = !a;
    let chosen = a && a.entity_id || '', timer = 0;
    $('layer').insertAdjacentHTML('beforeend', `<div class="scrim" id="m-scrim" style="z-index:29"></div>
      <div class="modal" role="dialog" aria-modal="true" aria-labelledby="m-title"><form class="card" id="m-form">
        <h2 id="m-title">${isNew ? 'חשבון חדש' : 'הישות של ' + esc(a.display)}</h2>
        <p class="sub">${isNew ? 'שם המשתמש בלשכה, האדם שהוא, וההרשאות. הכניסה עצמה — הזמנה או קוד — יוצאת למייל ולטלגרם שבישות.' : 'האדם שהחשבון הזה הוא. כל הפרטים שלו נשמרים ב«ישויות».'}</p>
        ${isNew ? `<div class="field"><label for="m-name">שם משתמש</label><input id="m-name" class="mono" required pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{0,31}" autocomplete="off" placeholder="examplen"></div>
          <div class="field"><label for="m-role">הרשאות</label><select id="m-role"><option value="admin">הרשאות מלאות — כל היישומים</option><option value="member">חבר/ה — יישומי העבודה</option></select></div>` : ''}
        <div class="field"><label for="m-q">אדם ב«ישויות»</label><input id="m-q" type="search" placeholder="חיפוש: שם, מייל, טלפון" autocomplete="off"></div>
        <div class="picks" id="m-picks" role="listbox" aria-label="אנשים"><div class="empty">טוען…</div></div>
        <div class="err" id="m-err" role="alert"></div>
        <div class="foot"><button class="btn primary" type="submit" id="m-save">שמירה</button><button class="btn" type="button" id="m-cancel">ביטול</button></div>
      </form></div>`);
    const done = () => { ['m-scrim'].forEach((id) => $(id) && $(id).remove()); const m = document.querySelector('.modal'); if (m) m.remove(); };
    async function find() {
      try {
        const got = await api('GET', 'people?q=' + encodeURIComponent($('m-q').value.trim()));
        $('m-picks').innerHTML = got.people.length ? got.people.map((p) =>
          `<button class="pick" type="button" role="option" data-id="${esc(p.id)}" aria-pressed="${p.id === chosen}">${esc(p.name)}<span class="sub mono">${esc(p.key || p.id)}</span></button>`).join('')
          : '<div class="empty">אין אדם כזה ב«ישויות». מוסיפים אותו שם, ואז חוזרים לכאן.</div>';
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
      if (!chosen) { $('m-err').textContent = 'בחרו את האדם שהחשבון הוא.'; return; }
      $('m-save').setAttribute('aria-busy', 'true');
      try {
        const before = !isNew && a.entity_id ? { entity: a.entity_id } : null;
        await saveLink(name, isNew ? { entity: chosen, role: $('m-role').value } : { entity: chosen },
          isNew ? 'החשבון נוסף, מקושר לישות.' : 'הישות של החשבון השתנתה.',
          before ? () => saveLink(name, before, 'הישות הקודמת חזרה.').catch((e) => toast(e.message)) : undefined);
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
