/* The map (#/) — «זהות», the business as a MAP: the basics first (identity), then the
 * blueprint per business type, then the gallery's folders. Pictures, not paragraphs. Uses app.js's
 * helpers at call time; declares only window.pageMap. */
(function () {
  'use strict';
  // the business as every document, page and product prints it (brand_fields.py, DGO-2048) — a missing one says so
  // (the words in the office's language: `L(he, en)`, the runtime inlined in index.html's head — DGO-3313)
  const FACTS = [
    ['identity.name.brand-he', L('שם העסק', 'Business name')], ['identity.name.brand-en', L('שם באנגלית', 'Name in English')],
    ['identity.name.legal', L('שם משפטי', 'Legal name')], ['identity.legal.entity-type', L('סוג העוסק', 'Entity type')],
    ['identity.legal.business-number', L('מספר עוסק / ח״פ', 'Business / company number')], ['identity.legal.signatory', L('החותם בשם העסק', 'Signs for the business')],
    ['identity.bank.name', L('בנק', 'Bank')], ['identity.bank.branch', L('סניף', 'Branch')], ['identity.bank.account', L('מספר חשבון', 'Account number')],
    ['identity.description.short', L('תיאור קצר', 'Short description'), 'wide'],
    ['identity.description.long', L('תיאור מלא', 'Full description'), 'wide'], ['identity.contact.phone', L('טלפון', 'Phone')],
    ['identity.contact.email', L('אימייל', 'Email')], ['identity.contact.address', L('כתובת', 'Address')], ['identity.contact.website-url', L('אתר', 'Website')],
  ];
  /* The business, in the order a person fills it (3259/2929: «לא מרגיש מאורגן… לא ברור איפה אני שם
   * מידע»): every slot of the identity, in labelled groups, each one its own link `?slot=<key>`. The
   * map used to show only a dozen facts, so a person could not see where the bank goes or what is missing. */
  const GROUPS = [
    ['name', L('שם העסק', 'Business name')], ['legal', L('פרטים משפטיים', 'Legal details')], ['contact', L('יצירת קשר', 'Contact')], ['bank', L('חשבון בנק — מודפס על בקשת תשלום', 'Bank account — printed on a payment request')],
    ['description', L('מילים', 'Words')], ['logo', L('לוגו ואייקונים', 'Logo and icons')], ['color', L('צבעים ועיצוב', 'Colors and design')], ['hours', L('שעות פעילות', 'Opening hours')],
    ['profile', L('פרופיל Google', 'Google profile')], ['', L('שונות', 'Other')],
  ];
  async function pageMap() {
    header(L('זהות', 'Identity'), L('המקום היחיד שבו מגדירים את העסק: הבסיס, התבנית לפי סוג העסק, והגלריה.', 'The one place where the business is defined: the basics, the blueprint for the kind of business, and the gallery.'),
      `<a class="btn sm primary" href="#/gallery">${ic('image')}${L('לגלריה', 'To the gallery')}</a>`);
    const [ids, bps, gal] = await Promise.all([api('api/slots?section=identity'), api('api/blueprints'), api('api/gallery')]);
    const slots = (ids.ok && ids.body.slots) || [];
    S.slotCache.identity = slots;
    const by = Object.fromEntries(slots.map((s) => [s.key, s]));
    const act = (k) => by[k] && by[k].active;
    const logoKey = ['identity.logo.square', 'identity.logo.primary'].find((k) => act(k) && act(k).thumb) || (by['identity.logo.primary'] ? 'identity.logo.primary' : 'identity.logo.square');
    const lg = act(logoKey);
    const fact = ([k, label, cls]) => {
      const a = act(k);
      const txt = a && (a.text || a.title);
      return `<button class="gx-fact ${cls || ''} ${txt ? '' : 'empty'}" onclick="openSlot('${esc(k)}')"><span class="k">${esc(label)}</span>
        <span class="v" dir="auto">${txt ? esc(txt) : L('חסר — הוספה', 'Missing — add')}</span></button>`;
    };
    const colors = ['identity.color.primary', 'identity.color.secondary', 'identity.color.neutral'].map((k) => act(k) && act(k).text).filter(Boolean);
    let html = `<section class="gx-sec" aria-labelledby="gx-h1"><h2 id="gx-h1">${ic('id')}${L('הבסיס — זהות העסק', "The basics — the business's identity")}</h2>
      <div class="gx-id"><button class="gx-logo${lg && lg.ground ? ` on-${esc(lg.ground)}` : ''}" onclick="${lg ? `openSlot('${esc(logoKey)}')` : by[logoKey] ? `gxPickFor('${esc(logoKey)}','logos')` : `go('/blueprints')`}" aria-label="${L('לוגו', 'Logo')}">
        ${lg ? `<img alt="${L('הלוגו הפעיל', 'The active logo')}" src="${esc(lg.thumb)}">` : `<span class="gx-ph">${gxIcon('award')}<b>${L('אין עדיין לוגו', 'No logo yet')}</b><span>${by[logoKey] ? L('בחירה מהגלריה', 'Choose from the gallery') : L('קודם בוחרים תבנית', 'First choose a blueprint')}</span></span>`}</button>
        <div class="gx-facts">${FACTS.map(fact).join('')}
          <button class="gx-fact" onclick="openSlot('identity.color.primary')"><span class="k">${L('צבעים', 'Colors')}</span>
            ${colors.length ? `<span class="gx-sw">${colors.map((c) => `<span style="background:${esc(c)}" title="${esc(c)}"></span>`).join('')}</span>` : `<span class="v">${L('חסר — הוספה', 'Missing — add')}</span>`}</button>
        </div></div>
      ${slots.length ? '' : `<div class="note" style="margin-top:8px">${L('המשבצות של הזהות נוצרות מתבנית — בחרו את סוג העסק למטה.', 'The identity slots are created from a blueprint — choose the kind of business below.')}</div>`}</section>`;
    /* where every datum goes: one row per slot, its value as the documents print it, and its own link */
    if (slots.length) {
      const order = Object.keys(GROUPS.reduce((o, [g]) => (o[g] = 1, o), {}));
      const byGrp = {};
      slots.forEach((s) => (byGrp[s.grp || ''] = byGrp[s.grp || ''] || []).push(s));
      const keys = Object.keys(byGrp).sort((a, b) => {
        const ia = order.indexOf(a), ib = order.indexOf(b);
        return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
      });
      const gname = (g) => (GROUPS.find(([k]) => k === g) || [])[1] || (grpHe ? grpHe(g) : g);
      const val = (s) => {
        const a = s.active;
        if (!a) return `<span class="miss">${L('חסר — לוחצים למלא', 'Missing — click to fill')}</span>`;
        if (a.text) return esc(a.text);
        return esc(a.title || KIND_HE[a.kind] || a.kind);
      };
      html += `<section class="gx-sec" aria-labelledby="gx-hfill"><h2 id="gx-hfill">${ic('check')}${L('כל נתוני העסק — מה שמור ואיפה ממלאים', "All the business's data — what is kept and where to fill it")}</h2>
        <div class="note" style="margin-bottom:8px">${L('כל שורה היא מקום אחד למלא. לחיצה על השורה פותחת אותו, ו«קישור» מעתיק קישור ישר לאותו שדה — אפשר לשלוח אותו ולמלא בלי לחפש.',
          'Each row is one place to fill. A click on the row opens it, and “Link” copies a direct link to that field — it can be sent and filled without searching.')}</div>
        <div class="cards">${keys.map((g) => {
          const list = byGrp[g];
          const filled = list.filter((s) => s.active).length;
          return `<div class="card"><h3>${esc(gname(g))} <span class="hint">${L(`${filled} מתוך ${list.length} מולאו`, `${filled} of ${list.length} filled`)}</span></h3>
            <div class="slots">${list.map((s) => `<div class="slot" data-key="${esc(s.key)}" tabindex="0" title="${esc(s.key)}">
              <div class="t"><div class="tx"><div class="lbl">${esc(lbl(s.label))}</div>
                <div class="val" dir="auto">${val(s)}</div></div></div>
              <div class="end">${s.required && !s.active ? chip(L('חובה', 'Required'), 'req') : ''}${s.active ? chip(L('פעיל', 'Active'), 'ok') : ''}
                <button class="btn sm ghost" data-link="${esc(s.key)}" title="${L('העתקת קישור ישיר לשדה הזה', 'Copy a direct link to this field')}">${ic('link')}${L('קישור', 'Link')}</button></div>
            </div>`).join('')}</div></div>`;
        }).join('')}</div></section>`;
    }
    const pend = (S.ov && S.ov.pending) || [];
    if (pend.length) html += `<section class="gx-sec"><h2>${ic('check')}${L('ממתין לך', 'Waiting for you')}</h2><div class="card">${pendingList(pend)}</div></section>`;
    const list = (bps.ok && bps.body.blueprints) || [];
    html += `<section class="gx-sec" aria-labelledby="gx-h2"><h2 id="gx-h2">${ic('layers')}${L('תבנית לפי סוג העסק', 'A blueprint for the kind of business')}<a class="btn sm ghost gx-more" href="#/blueprints">${L('כל התבניות', 'All blueprints')}</a></h2>
      <div class="gx-bps">${list.filter((b) => !/^content-/.test(b.id)).map((b) => `<a class="gx-bp ${b.applied ? 'on' : ''}" href="#/blueprints?bp=${encodeURIComponent(b.id)}">
        ${ic(b.applied ? 'check' : 'layers')}<span><span class="t">${esc(lbl(b.name))}</span><br><span class="s">${b.applied ? L('בשימוש · ', 'In use · ') : ''}${one((b.counts || {}).slots || 0, L('משבצת אחת', 'one slot'), L('משבצות', 'slots'))}</span></span></a>`).join('')}</div></section>`;
    html += `<section class="gx-sec" aria-labelledby="gx-h3"><h2 id="gx-h3">${gxIcon('folder')}${L('הגלריה', 'The gallery')}<a class="btn sm ghost gx-more" href="#/gallery">${L('פתיחה', 'Open')}</a></h2><div id="gx-mapgal"></div></section>`;
    $('view').innerHTML = html;
    $('view').querySelectorAll('.slot').forEach((el) => {
      el.onclick = () => openSlot(el.dataset.key);
      el.onkeydown = (e) => { if (e.key === 'Enter') openSlot(el.dataset.key); };
    });
    $('view').querySelectorAll('[data-link]').forEach((b) => {
      b.onclick = (e) => { e.stopPropagation(); copySlotLink(b.dataset.link, by[b.dataset.link]); };
    });
    if (pend.length) bindPendingActions();
    const box = $('gx-mapgal');
    if (!gal.ok || !gal.body.drive.ok) { box.innerHTML = gxState('bad', 'off', L('הגלריה לא זמינה כרגע', 'The gallery is not available now'), gal.ok ? gal.body.drive.reason : errText(gal.body)); return; }
    if (!gal.body.exists) { box.innerHTML = gxState('', 'folder', L('לגלריה עוד אין תיקיות', 'The gallery has no folders yet'), L('פתחו את הגלריה כדי ליצור אותן ב«קבצים».', 'Open the gallery to create them in “Files”.')); return; }
    box.innerHTML = `<div class="gx-grid">${gal.body.folders.map((f) => `<a class="gx-tile" href="#/gallery?f=${encodeURIComponent(f.id)}" style="text-decoration:none">
      <span class="gx-pic">${f.covers[0] ? gxPic(f.covers[0], 320) : `<span class="gx-kind">${gxIcon('folder')}${L('ריקה', 'Empty')}</span>`}</span>
      <span class="gx-cap"><span class="nm">${esc(window.gxFolderName ? gxFolderName(f) : f.name)}</span><span class="gx-tag">${num(f.count)}</span></span></a>`).join('')}</div>`;
    gxDrawModels(box);
  }
  window.pageMap = pageMap;
})();

/* A ready link to ONE field — «תן לי קישור מוכן למקום שצריך למלא» (owner, msg 2929): the hash the app
 * already routes on (`#/s/<section>?slot=<key>` opens that slot's drawer), absolute so it can be sent. */
function copySlotLink(key, slot) {
  const sec = (slot && slot.section) || 'identity';
  const url = location.origin + location.pathname + '#/s/' + sec + '?slot=' + encodeURIComponent(key);
  const say = (msg, kind) => { if (typeof binaTell === 'function') binaTell(msg, kind || 'ok'); };
  const fallback = () => {
    const ta = document.createElement('textarea');
    ta.value = url; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); say(L('הקישור הועתק: ', 'The link was copied: ') + url); } catch (e) { say(url, 'plain'); }
    document.body.removeChild(ta);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(url).then(() => say(L('הקישור הועתק: ', 'The link was copied: ') + url), fallback);
  } else fallback();
}
window.copySlotLink = copySlotLink;
