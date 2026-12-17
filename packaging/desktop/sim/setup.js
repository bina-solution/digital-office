// THE WINDOWS INSTALLER, DRAWN (DGO-3530, the owner's msg 5207: «שישאל אותי, לא כאילו לחצתי על זה ואז פשוט התחיל
// להתקין הכל» and «חלון ההתקנה נראה מיושן — בסגנון של אפליקציות רשמיות»). Loaded by sim/index.html, whose scenes 21–24
// call dgoSetup.show(kind, hooks):
//   file     the folder of downloads with the installer in it; a double click opens it (the new one)
//   before   v0.4.0's installer as electron-builder builds it from the yml before this change: assisted, Modern UI 2,
//            four pages, English on every Windows (electron-builder's own 26 languages have no Hebrew), NSIS's own
//            pictures — its words are NSIS's English.nsh/.nlf and electron-builder's assistedMessages.yml, quoted
//   after    the change: three pages — the asking page, progress, done — in the computer's language (&lang=en:
//            English), the office's two bitmaps; its words are read from build/installer.nsh itself
//   compare  every page of both, side by side (on a phone, one under another)
// «Finish» with its box ticked opens the app's first screen (hooks.openApp: scene 17). The frame, the buttons, the box
// and the bar are drawn (sim/setup.css says how); there is no Windows in the herd to take them from.
'use strict';
(function () {
  const q = new URLSearchParams(location.search);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const img = (cls, src) => { const e = el('img', cls); e.src = src; e.alt = ''; return e; };
  const FOLDER = String.raw`C:\Users\shlomi\AppData\Local\Programs\Digital Office`;
  const OTHER = String.raw`D:\Apps\Digital Office`;
  const U = 1.627;                               // px per dialog unit, down (MUI2's numbers are in units)
  let run = 0;                                   // the show now on screen: a step of an earlier one that comes due does nothing

  // NSIS's buttons in its two languages (Language files/English.nlf, Hebrew.nlf)
  const BTN = { en: { back: '< Back', next: 'Next >', cancel: 'Cancel', browse: 'Browse...' },
    he: { back: '< הקודם', next: 'הבא >', cancel: 'ביטול', browse: 'עיין...' } };

  // v0.4.0: electron-builder 26.18's assisted template, the yml's oneClick false / perMachine false /
  // allowToChangeInstallationDirectory true, no installerLanguages, no pictures of its own
  const BEFORE = { lang: 'en', caption: 'Digital Office Setup', brand: 'Digital Office 0.4.0', side: 'nsis3-metro.png', headImg: null,
    pages: [
      { head: ['Choose Installation Options', 'Who should this application be installed for?'], body: 'mode', back: 'hide' },
      { head: ['Choose Install Location', 'Choose the folder in which to install Digital Office.'], body: 'dir', next: 'Install' },
      { head: ['Installing', 'Please wait while Digital Office is being installed.'], body: 'progress', back: 'off', next: 'off', cancel: 'off' },
      { full: true, title: 'Completing Digital Office Setup', text: 'Digital Office has been installed on your computer.\n\nClick Finish to close Setup.',
        run: 'Run Digital Office', back: 'off', next: 'Finish', cancel: 'off' },
    ] };

  // build/installer.nsh → { name: text } in one language (1033 English, 1037 Hebrew)
  async function words(id) {
    const nsh = await (await fetch('../build/installer.nsh')).text();
    const w = {};
    for (const [, name, lang, text] of nsh.matchAll(/^LangString (\w+) (\d+) "(.*)"$/gm)) {
      if (lang === id) w[name] = text.replace(/\$\\r\$\\n/g, '\n');
    }
    return w;
  }
  async function after(lang) {
    const w = await words(lang === 'en' ? '1033' : '1037');
    return { lang, caption: w.dgoCaption, brand: 'Digital Office 0.4.1', side: '../build/installerSidebar.bmp', headImg: '../build/installerHeader.bmp',
      pages: [
        { full: true, title: w.dgoAskTitle, text: w.dgoAskText, change: w.dgoAskChange, back: 'hide', next: w.dgoInstallBtn },
        { head: [w.dgoProgressTitle, w.dgoProgressText], body: 'progress', back: 'off', next: 'off', cancel: 'off' },
        { full: true, title: w.dgoDoneTitle, text: w.dgoDoneText, run: w.dgoDoneRun, large: true, back: 'hide', next: w.dgoDoneBtn, cancel: 'hide' },
      ] };
  }

  // one page of a window; state: { folder, progress, ticked }; on: { next(), back(), cancel(), change(), tick(v) }
  function draw(m, i, state, on = {}) {
    const p = m.pages[i], b = BTN[m.lang];
    const win = el('div', 'nsis'); win.dir = m.lang === 'he' ? 'rtl' : 'ltr';
    const tb = el('div', 'ns-tb');
    tb.append(img('', '../build/icons/icon-192.png'), el('span', 'ns-cap', m.caption), el('span', 'ns-ctl', '—'), el('span', 'ns-ctl', '✕'));
    const client = el('div', 'ns-client'), page = el('div', p.full ? 'ns-page' : 'ns-page ns-head');
    if (p.full) {
      const text = el('div', 'ns-txt');
      for (const [k, part] of p.text.split('$INSTDIR').entries()) {
        if (k) text.append(el('span', 'ns-path', state.folder));
        text.append(part);
      }
      if (p.run) text.style.height = `${(p.large ? 60 : 40) * U}px`;    // Pages/Finish.nsh: 40u, or 60u with TEXT_LARGE
      page.append(img('ns-side', m.side), el('div', 'ns-ttl', p.title), text);
      if (p.change) { const c = el('button', 'ns-change', p.change); c.type = 'button'; c.onclick = () => on.change?.(); page.append(c); }
      if (p.run) {
        const o = el('label', 'ns-opt'); o.style.top = `${(p.large ? 110 : 90) * U}px`;    // …and the box 5u under it
        const box = el('input'); box.type = 'checkbox'; box.checked = state.ticked; box.onchange = () => on.tick?.(box.checked);
        o.append(box, p.run); page.append(o);
      }
    } else {
      const hdr = el('div', 'ns-hdr'); hdr.append(el('b', '', p.head[0]), el('span', '', p.head[1]));
      if (m.headImg) hdr.append(img('', m.headImg));
      const inner = el('div', 'ns-inner');
      const at = (top, node) => { node.classList.add('ns-at'); node.style.top = `${top}px`; inner.append(node); return node; };
      if (p.body === 'mode') {     // multiUserUi.nsh: the label at 0u, the two choices at 30u and 50u, what it will do at 110u
        at(0, el('div', '', 'Please select whether you wish to make this software available to all users or just yourself'));
        for (const [top, label, checked] of [[30 * U, 'Anyone who uses this computer (all users)', false], [50 * U, 'Only for me', true]]) {
          const r = el('label', 'ns-opt'); r.style.insetInlineStart = '15px'; r.style.width = 'auto';
          const radio = el('input'); radio.type = 'radio'; radio.name = `mode${run}`; radio.checked = checked;
          r.append(radio, label); at(top, r);
        }
        at(110 * U, el('div', '', 'Fresh install for current user only.'));
      } else if (p.body === 'dir') {
        at(0, el('div', '', 'Setup will install Digital Office in the following folder. To install in a different folder, click Browse and select another folder. Click Install to start the installation.')).style.width = '450px';
        const fs = el('fieldset'); fs.append(el('legend', '', 'Destination Folder'), el('div', 'ns-field', state.folder));
        const br = el('button', 'ns-browse', b.browse); br.type = 'button'; fs.append(br); inner.append(fs);
        at(163, el('div', '', 'Space required: 310.2 MB'));   // the Dell build's APP_64_UNPACKED_SIZE, 317 686 KB
        at(179, el('div', '', 'Space available: 41.2 GB'));
      } else {
        const bar = el('progress'); bar.max = 100; bar.value = state.progress; inner.append(bar);
      }
      page.append(hdr, inner);
    }
    const bottom = el('div', 'ns-bottom');
    const button = (cls, text, how, act) => {
      if (how === 'hide') return;
      const x = el('button', cls, text); x.type = 'button'; x.disabled = how === 'off'; if (act) x.onclick = act; bottom.append(x);
    };
    button('ns-back', b.back, p.back || 'on', on.back);
    button('ns-next ns-go', p.next && p.next !== 'off' ? p.next : b.next, p.next === 'off' ? 'off' : 'on', on.next);
    button('ns-cancel', b.cancel, p.cancel || 'on', on.cancel);
    client.append(page, el('div', 'ns-sep'), bottom);
    if (!p.full) client.append(el('div', 'ns-brand', m.brand));
    win.append(tb, client);
    return win;
  }

  // on a phone each window is as wide as the screen
  function fit(win, scale = 1) {
    if (narrow()) win.style.zoom = String(Math.min(1, (innerWidth - 32) / 499));
    else if (scale !== 1) win.style.zoom = String(scale);
    return win;
  }

  // the app's scenes are a 1440 × 900 desktop: on a phone, the whole of it at the screen's width; these scenes lay
  // themselves out for the phone instead (sim/setup.css)
  const narrow = () => matchMedia('(max-width: 820px)').matches;
  function layer() {
    let s = document.getElementById('wsLayer');
    if (!s) { s = el('div', 'ws-layer'); s.id = 'wsLayer'; document.body.append(s); }
    s.replaceChildren(); s.hidden = false;
    document.body.classList.add('ws-on');
    document.body.style.zoom = '';
    document.querySelector('.win').hidden = true;
    return s;
  }
  function note(s, title, text) { const n = el('div', 'ws-note'); n.append(el('b', '', title), text); s.append(n); }

  const DRAWN = 'מצויר: אין מחשב Windows בעדר (הורדת Windows 10 ל-VM בדל מחכה לתשובה על הודעה 5392). המסגרת, הכפתורים, התיבה והפס הם של הדפדפן במקום של Windows. המידות הן של NSIS עצמו (MUI2), המילים הן של הקבצים עצמם, ושתי התמונות הן הקבצים שייכנסו להתקנה.';

  // a window that walks its pages by its own buttons
  function walk(s, m, hooks) {
    const mine = run;
    const state = { folder: FOLDER, progress: 0, ticked: true };
    let i = 0, win = null;
    const show = () => {
      if (mine !== run) return;
      const next = fit(draw(m, i, state, {
        next: () => { if (m.pages[i].run) return finish(); i += 1; show(); },
        back: () => { if (i) { i -= 1; show(); } },
        cancel: () => hooks.closed(),
        change: () => { state.folder = state.folder === FOLDER ? OTHER : FOLDER; show(); },
        tick: (v) => { state.ticked = v; },
      }));
      if (win) win.replaceWith(next); else s.prepend(next);
      win = next;
      if (m.pages[i].body === 'progress') progress();
    };
    const progress = () => {
      const t0 = performance.now();
      const step = () => {
        if (mine !== run) return;
        state.progress = Math.min(100, ((performance.now() - t0) / 2600) * 100);
        win.querySelector('progress').value = state.progress;
        if (state.progress < 100) requestAnimationFrame(step);
        else setTimeout(() => { if (mine === run) { i += 1; show(); } }, 300);   // MUI moves to the done page by itself
      };
      requestAnimationFrame(step);
    };
    const finish = () => (state.ticked ? hooks.openApp() : hooks.closed());
    const at = Number(q.get('page') || 1) - 1;     // &page=N: start at that page (a progress page stands at 60%)
    if (at > 0 && at < m.pages.length) {
      i = at;
      if (m.pages[i].body === 'progress') { state.progress = 60; win = fit(draw(m, i, state)); s.prepend(win); return; }
    }
    show();
  }

  async function show(kind, hooks) {
    run += 1;
    const mine = run;
    const lang = q.get('lang') === 'en' ? 'en' : 'he';
    if (kind === 'file') {
      const s = layer();
      const files = el('div', 'ws-files'); files.dir = 'rtl';
      const tb = el('div', 'ws-tb'); tb.append(el('b', '', 'הורדות'));
      const cols = el('div', 'ws-cols'); cols.append(el('span', '', 'שם'), el('span', '', 'סוג'), el('span', '', 'גודל'));
      const row = el('div', 'ws-row'); const name = el('span', 'ws-fname');
      name.append(img('', '../build/icons/icon-192.png'), 'dgo-desktop-win-x64.exe');
      row.append(name, el('span', '', 'יישום'), el('span', '', '110,246 KB'));   // the Dell build's: 112 891 825 bytes
      row.onclick = () => row.classList.add('ws-sel');
      row.ondblclick = () => hooks.open();
      files.append(tb, cols, row);
      s.append(files);
      note(s, 'הקובץ מהאתר, בתיקיית ההורדות', 'לחיצה כפולה פותחת את המתקין. עד שקובץ ההתקנה חתום (DGO-1980), Windows עוצר פעם אחת לפני שהוא מריץ אותו (SmartScreen: More info ← Run anyway). זה חלון של Windows, ולכן הוא לא מצויר כאן.');
      return;
    }
    if (kind === 'compare') {
      const s = layer();
      const a = await after(lang);
      if (mine !== run) return;
      const box = el('div', 'ws-compare');
      for (const [m, h, p] of [
        [BEFORE, 'היום · 0.4.0', 'ארבעה דפים, באנגלית בכל Windows. קודם «כל המשתמשים או רק אני», ואז תיקייה, התקדמות וסיום. התמונות הן של NSIS.'],
        [a, 'אחרי · 0.4.1', 'שלושה דפים בשפת המחשב: דף אחד ששואל ואומר מה יקרה ואיפה, התקדמות, וסיום עם «פתיחת הלשכה הדיגיטלית». רק בשבילך, בלי סיסמת מנהל.'],
      ]) {
        const col = el('div'); const grid = el('div', 'ws-grid');
        m.pages.forEach((pg, k) => grid.append(fit(draw(m, k, { folder: FOLDER, progress: 60, ticked: true }), 0.62)));
        col.append(el('h2', '', h), el('p', '', p), grid);
        box.append(col);
      }
      s.append(box);
      note(s, 'מה מצויר', DRAWN);
      return;
    }
    const s = layer();
    const m = kind === 'before' ? BEFORE : await after(lang);
    if (mine !== run) return;
    walk(s, m, hooks);
    note(s, kind === 'before' ? 'המתקין היום (0.4.0), כמו ש-electron-builder בונה אותו' : 'המתקין החדש (0.4.1): שואל קודם, בשלושה דפים', DRAWN);
  }

  function hide() {
    run += 1;
    const s = document.getElementById('wsLayer'); if (s) { s.hidden = true; s.replaceChildren(); }
    document.body.classList.remove('ws-on');
    document.body.style.zoom = narrow() ? String(innerWidth / 1440) : '';
    const w = document.querySelector('.win'); if (w) w.hidden = false;
  }

  window.dgoSetup = { show, hide };
})();
