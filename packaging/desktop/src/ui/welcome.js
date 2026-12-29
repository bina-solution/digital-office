// The first run's behaviour — an installer (DGO-2510). `window.dgo` is the app's bridge (src/preload-shell.js); the
// simulation (sim/index.html) hands the same calls in as `parent.dgoSim`, so the screens it shows are these files.
//
// One page at a time beside the brand's column, chosen from the office's state (main.js localOut()):
//   no office here         → 1 · the computer's facts, what gets installed, «Install» in the bar
//   installing / starting  → 2 · the percentage, the bar, each phase with its own minutes, the lines on request
//   stopped with a fault   → where and why, its last lines, «Try again»
//   running                → 3 · ready: its facts, «Open the office» — and under a hairline, optional, another office
//   «another office» later → the connection alone (the tray, the rail's +, Ctrl+Shift+N)
// And, with an office already in the window (main.js welcomeMode() says which, once, as this page loads):
//   'local' · this computer's office is the one on screen and does not answer → «installed and off», «Start», the
//             run's progress; with nothing that says where it is, «does not answer» and «Try again»
//   'down'  · another office did not load → «does not answer» and «Try again»
//   'opening' · no page of the office on screen has come yet → «opening the office…», where its view would be an
//             empty white rectangle (DGO-3690); nothing to press — the page comes, or the app loads this page again
//             for «off» or «does not answer»
'use strict';
(async function () {
  const dgo = window.dgo || window.parent.dgoSim;
  const t = window.dgoWords(dgo.locale);
  const $ = (id) => document.getElementById(id);
  const PAGES = ['pInstall', 'pProgress', 'pFailed', 'pDown', 'pDone', 'pConnect'];
  const INSTALL_PHASES = ['check', 'files', 'engine', 'office', 'start'];
  const START_PHASES = ['engine', 'office', 'start'];
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  document.documentElement.dir = t.dir;
  document.documentElement.lang = t.dir === 'rtl' ? 'he' : 'en';
  document.title = t.title;
  for (const k of ['title', 'subtitle', 's1', 's2', 's3', 'appsTitle', 'installFine', 'failTitle']) $(k).textContent = t[k];
  for (const n of document.querySelectorAll('[data-w]')) n.textContent = t[n.dataset.w];
  $('foot').textContent = t.version(dgo.version);
  $('addrLabel').textContent = t.address;
  $('connect').textContent = t.connect;

  const list = await dgo.offices();
  // what the window shows this page for: the first run, «another office», or an office that does not answer
  const mode = list.mode || (list.offices.length ? 'add' : 'first');
  const adding = mode === 'add';
  const shown = list.offices.find((o) => o.origin === list.current) || null;   // the office on screen, for «does not answer»
  if (adding) { $('back').hidden = false; $('back').textContent = t.back; $('back').onclick = () => dgo.back(); }
  // under the brand: what this screen is about — installing, or the office that does not answer
  const away = mode === 'down' || mode === 'opening';
  if (mode === 'local' || (away && shown && shown.here)) $('subtitle').textContent = t.thisComputer;
  else if (away && shown) { $('subtitle').textContent = shown.label; $('subtitle').dir = 'ltr'; }

  let state = null;
  let only = adding ? 'connect' : '';                // «only connect», chosen by the person or by «another office»
  const seen = {};                                   // phase → when it began (each phase's own minutes)
  let tick = null;

  // ── the parts every page uses ──
  function facts(box, rows) {
    box.textContent = '';
    for (const r of rows) {
      const cell = el('div', `fact ${r.state || ''}`);
      cell.append(el('span', 'k', r.k));
      // a value is a token (a path, a size, a version: left to right) unless it is words of the page's own language
      // …and one that does not fit its cell (a folder's path) is there whole on hover
      const v = el('span', 'v', r.v || '—'); v.dir = r.words ? 'auto' : 'ltr'; v.title = r.v || ''; cell.append(v);
      if (r.state) cell.append(el('span', `pill ${r.state}`, t.pill[r.state]));
      // what is missing (a shortage) is said in the colour of a stop; what the install will do, in the colour of «look here»
      if (r.need) cell.append(el('span', `need ${r.ahead ? 'ahead' : ''}`, r.need));
      box.append(cell);
    }
  }
  // the brand column: done · now · waiting (· stopped). `office`: the third step is the office itself — off, coming
  // up, stopped — and is named «the office», where an install's third step is «the office is ready»
  function steps(now, stopped, notes = {}, office = false) {
    $('s3').textContent = office ? t.s3office : t.s3;
    const order = ['check', 'install', 'ready'];
    [...$('steps').children].forEach((li, i) => {
      const at = order.indexOf(now);
      const kind = i < at ? 'done' : i === at ? (stopped ? 'stopped' : 'now') : '';
      li.className = kind;
      li.querySelector('small').textContent = notes[order[i]] || { done: t.stepDone, now: t.stepNow, stopped: t.stepStopped, '': t.stepWait }[kind];
    });
  }
  function bar({ primary, onPrimary, disabled = false, note = '', secondary = '', onSecondary = null }) {
    const p = $('primaryBtn'), s = $('secondaryBtn');
    p.hidden = !primary; p.textContent = primary || ''; p.disabled = disabled; p.onclick = onPrimary || null;
    $('barNote').textContent = note;
    s.hidden = !secondary; s.textContent = secondary; s.onclick = onSecondary;
  }
  function show(...ids) { for (const p of PAGES) $(p).hidden = !ids.includes(p); }
  const clock = (ms) => t.elapsed(Math.max(0, Math.round(ms / 1000)));
  const systemNote = (s) => (s.checks && s.checks.system ? s.checks.system.value : '');

  // ── 1 · check ──
  function pageInstall(s) {
    const off = s.installed && !s.running;
    $('installTitle').textContent = off ? t.startTitle : t.installTitle;
    $('installText').textContent = off ? t.startText : t.installText;
    const c = s.checks || {};
    const row = (key) => {
      const x = c[key] || {};
      // WSL on Windows (DGO-3530), asked before «Install»: what is there, and what the install will do about it — an
      // administrator and a restart only when WSL itself is missing, never as a word said to every computer
      if (key === 'wsl') {
        const w = x.state || 'checking';
        const there = w === 'ours' || w === 'theirs';
        return { k: t.checks.wsl, v: there ? 'WSL · Ubuntu' : t.wslValue[w], words: !there,
          state: there ? 'ok' : w === 'none' || w === 'noDistro' ? 'add' : w === 'checking' ? 'checking' : 'none',
          need: t.wslNeed[w] || '', ahead: true };
      }
      if (key === 'version') return { k: t.checks.version, v: dgo.version };
      // «installing from the app comes later» is about installing: an office that is installed and off names its
      // system and nothing more; a folder is a place, with a word only when it is no place for an office (OneDrive)
      // (an office installed and off is started where it is: its folder is said, never judged — the second reader)
      const told = (key === 'folder' && (off || x.ok !== false)) || (off && key === 'system');
      const st = told ? '' : x.ok === true ? 'ok' : x.ok === false ? ({ system: 'later', folder: 'unfit' }[key] || 'bad') : 'none';
      const folderNeed = key === 'folder' && x.why ? t.checkNeed[x.why] : '';
      // a Mac without Apple's command line tools installs all the same: macOS asks for them once, in its own window
      const tools = key === 'system' && x.ok === true && s.macTools === false ? t.checkNeed.tools : '';
      return { k: t.checks[key], v: x.value, state: st, ahead: !!tools,
        need: told ? '' : folderNeed || (x.ok === false ? t.checkNeed[key] : tools) };
    };
    // six cells on a Windows computer to install on (two by two by three: no lone tile), four elsewhere
    const winInstall = !off && dgo.platform === 'win32' && c.system && c.system.ok;
    facts($('facts'), ['folder', 'disk', 'memory', 'system', ...(winInstall ? ['wsl', 'version'] : [])].map(row));
    $('apps').hidden = off; $('appsTitle').hidden = off; $('installFine').hidden = off;   // all three are about installing
    const unsupported = !off && c.system && c.system.ok === false;
    show('pInstall');
    // an office that is installed and off has been checked and installed: what is stopped is the office itself
    if (off) steps('ready', true, { check: t.stepDone, install: t.stepDone, ready: t.trayOff }, true);
    else steps('check', false, { check: t.stepNow });
    bar({
      // after the restart Windows wanted for WSL, the install goes on: «Continue the installation», as its page said
      primary: off ? t.startBtn : unsupported ? t.installGuide : s.resume ? t.resumeBtn : t.installBtn,
      onPrimary: () => (off ? dgo.local.start() : dgo.local.install()),
      disabled: !off && !unsupported && s.canInstall === false,
      secondary: mode === 'first' ? t.skip : '', onSecondary: () => { only = 'connect'; render(); },
    });
  }

  // ── an office that does not answer ──
  let asking = false;
  function pageDown(s) {
    // this computer's office: off with nothing that says where it is ('local'), or running while its console did not
    // load ('down' — the network's failure, like any other office's, under this computer's own name)
    const here = mode === 'local' || !!(shown && shown.here);
    $('downTitle').textContent = here ? t.downLocalTitle : t.downTitle(shown ? shown.label : '');
    $('downText').textContent = mode === 'local' ? t.downLocalText : t.downText;
    // two cells either way: the address, and what stands at it — this computer's system, or the other office's name
    facts($('downFacts'), [
      { k: t.doneFacts.address, v: String((shown && shown.origin) || s.origin || '').replace(/^https?:\/\//, '') },
      here ? { k: t.checks.system, v: systemNote(s) } : { k: t.office, v: shown ? shown.label : '' },
    ]);
    show('pDown');
    // the three steps are this computer's install: beside another office they say nothing, and are not drawn
    $('steps').hidden = !here;
    steps('ready', true, { check: t.stepDone, install: t.stepDone }, true);
    bar({ primary: t.retry, disabled: asking, note: asking ? t.checking : '', onPrimary: async () => {
      asking = true; $('downSaid').textContent = ''; render();
      let ok = false;
      try { ok = await dgo.retry(); } catch { /* said below */ }
      asking = false;
      $('downSaid').textContent = ok ? '' : t.stillDown; $('downSaid').className = `said ${ok ? '' : 'bad'}`;
      render();
    } });
  }

  // ── an office whose first page has not come yet ('opening') ── the two cells of «does not answer», its own words,
  // and nothing to press. Drawn before the computer's state arrives too (`s` null): it never waits on anything.
  function pageOpening(s) {
    const here = !!(shown && shown.here);
    $('downTitle').textContent = here ? t.openingLocalTitle : t.openingTitle(shown ? shown.label : '');
    $('downText').textContent = t.openingText;
    facts($('downFacts'), [
      { k: t.doneFacts.address, v: String((shown && shown.origin) || (s && s.origin) || '').replace(/^https?:\/\//, '') },
      here ? { k: t.checks.system, v: s ? systemNote(s) : '' } : { k: t.office, v: shown ? shown.label : '' },
    ]);
    $('downSaid').textContent = '';
    show('pDown');
    $('steps').hidden = !here;
    steps('ready', false, { check: t.stepDone, install: t.stepDone, ready: t.stepNow }, true);
    bar({ primary: '' });
  }

  // ── 2 · installing or starting ──
  function pageProgress(s) {
    const names = s.installing ? INSTALL_PHASES : START_PHASES;
    const at = Math.max(0, names.indexOf(s.phase));
    if (seen.run !== s.startedAt) { for (const k of Object.keys(seen)) delete seen[k]; seen.run = s.startedAt; }   // a new run
    if (s.phase && !seen[s.phase]) seen[s.phase] = Date.now();
    if (!seen[names[0]]) seen[names[0]] = s.startedAt || Date.now();
    $('progTitle').textContent = s.installing ? t.progInstall : t.progStart;
    $('progText').textContent = t.progText;
    const pct = typeof s.pct === 'number' ? s.pct : Math.round((at / names.length) * 100);
    $('pct').textContent = `${pct}%`;
    $('meterFill').style.width = `${Math.max(2, Math.min(100, pct))}%`;
    $('meter').setAttribute('aria-valuenow', String(pct));
    $('progNow').textContent = t.phases[names[at]] || '';
    const ol = $('phases');
    ol.textContent = '';
    names.forEach((p, i) => {
      const li = el('li', i < at ? 'done' : i === at ? 'now' : '');
      li.append(el('span', 'dot'), el('span', 'name', t.phases[p]));
      const took = el('span', 'took'); took.dir = 'ltr';
      if (i < at && seen[p]) took.textContent = clock((seen[names[i + 1]] || Date.now()) - seen[p]);
      if (i === at) took.dataset.since = String(seen[p] || Date.now());
      li.append(took);
      ol.append(li);
    });
    const since = s.startedAt || Date.now();
    const draw = () => {
      $('progTime').textContent = clock(Date.now() - since);
      const now = ol.querySelector('[data-since]');
      if (now) now.textContent = clock(Date.now() - Number(now.dataset.since));
    };
    draw();
    clearInterval(tick);
    tick = setInterval(draw, 1000);
    show('pProgress');
    // a start is not an install: the office was checked and installed long ago, and what is coming up is the office
    if (s.installing) steps('install', false, { check: systemNote(s), install: `${pct}%` });
    else steps('ready', false, { check: t.stepDone, install: t.stepDone, ready: `${pct}%` }, true);
    bar({ primary: '', note: s.installing ? t.installFine : t.startFine });
  }

  // ── a stop ──
  function pageFailed(s) {
    const f = s.failed || {};
    const starting = f.during === 'start';
    const skip = { secondary: mode === 'first' ? t.skip : '', onSecondary: () => { only = 'connect'; render(); } };
    // Windows installed WSL and wants the computer restarted (DGO-3530): a step of the install, said as one — never a
    // red stop with an English line. Nothing to press here: before the restart WSL is half there, and installing again
    // would ask for an administrator once more (the second reader); after it, the first screen says «Continue»
    if (f.restart) {
      $('failTitle').textContent = t.restartTitle;
      $('failText').textContent = t.restartText;
      $('failLines').hidden = true;
      show('pFailed');
      steps('install', false, { check: t.stepDone, install: t.stepRestart });
      bar({ primary: '', ...skip });
      return;
    }
    $('failLines').hidden = false;
    $('failTitle').textContent = starting ? t.startFailTitle : t.failTitle;
    $('failText').textContent = t.failText(t.phases[f.phase] || f.phase || '');
    $('failLines').textContent = kept.slice(-14).join('\n') || f.reason || '';
    show('pFailed');
    if (starting) steps('ready', true, { check: t.stepDone, install: t.stepDone }, true);
    else steps(f.phase === 'check' ? 'check' : 'install', true);
    bar({ primary: t.retry, onPrimary: () => (f.during === 'start' ? dgo.local.start() : dgo.local.install()), ...skip });
  }

  // ── 3 · ready, and the optional other office ──
  function pageDone(s) {
    $('doneTitle').textContent = t.doneTitle;
    $('doneText').textContent = t.doneText;
    const took = s.startedAt ? clock(Date.now() - s.startedAt) : '';
    // always four cells, two by two (a lone tile is the one layout the office never shows): the install's own minutes
    // when this window watched it, otherwise the system it runs on
    facts($('doneFacts'), [
      { k: t.doneFacts.address, v: String(s.origin || '').replace(/^https?:\/\//, '') },
      { k: t.doneFacts.version, v: dgo.version },
      { k: t.doneFacts.folder, v: s.checks && s.checks.folder ? s.checks.folder.value : '' },
      took && s.pct === 100 ? { k: t.doneFacts.took, v: took } : { k: t.checks.system, v: systemNote(s) },
    ]);
    $('connectTitle').textContent = t.connectTitle;
    $('connectText').textContent = t.connectText;
    $('connect').className = 'btn ghost';
    show('pDone', 'pConnect');
    steps('ready', false, { check: t.stepDone, install: t.stepDone, ready: t.stepNow });
    bar({ primary: t.open, onPrimary: () => (dgo.local.open ? dgo.local.open() : dgo.connect(s.origin)),
      secondary: dgo.local.openFolder ? t.openFolder : '', onSecondary: () => dgo.local.openFolder && dgo.local.openFolder() });
  }

  function pageConnect(s) {
    $('connectTitle').textContent = t.connectOnly;
    $('connectText').textContent = t.connectOnlyText;
    $('connect').className = 'btn ghost hidden-in-bar';
    show('pConnect');
    steps(s && s.running ? 'ready' : 'check', false);
    bar({ primary: t.connect, onPrimary: () => $('connectForm').requestSubmit(),
      secondary: adding || (s && s.running) ? '' : t.toInstall, onSecondary: () => { only = ''; render(); } });
    $('addr').focus();
  }

  function render() {
    const s = state;
    if (!s) return;
    // an office that answers is not «starting», though its run still builds beside it (DGO-4533)
    const under = s.installing || (s.starting && !s.running);
    if (!under) clearInterval(tick);
    if (under) return pageProgress(s);
    if (mode === 'down') return pageDown(s);           // another office did not load: nothing here is about this computer
    if (mode === 'opening') return pageOpening(s);     // its first page is on its way: nothing here is to be pressed
    if (only === 'connect') return pageConnect(s);     // «another office» is asked for: it wins over an old stop
    if (s.running) return pageDone(s);                 // an office that answers is ready, however its run ended
    if (s.failed) return pageFailed(s);
    if (mode === 'local' && !s.installed) return pageDown(s);   // it was here and is not: nothing says where to start it
    return pageInstall(s);
  }

  // ── the connection (under «ready», or alone) ──
  const said = (text, cls) => { $('connectSaid').textContent = text; $('connectSaid').className = `said ${cls || ''}`; };
  $('connectForm').onsubmit = async (e) => {
    e.preventDefault();
    $('connect').disabled = true; $('primaryBtn').disabled = only === 'connect';
    said(t.checking);
    try {
      const r = await dgo.probe($('addr').value);
      if (r.error) said(t.err[r.error] || r.error, 'bad');
      else if (r.kind === 'not-office') said(t.notOffice, 'bad');
      else { said(t.found(r.origin), 'ok'); await dgo.connect(r.origin); }
    } catch (err) {
      said(t.err.unreachable, 'bad');
    } finally {
      $('connect').disabled = false; $('primaryBtn').disabled = false;   // never left greyed by a call that threw
    }
  };

  // ── the run's lines, on request ──
  const lines = $('localLines');
  $('linesBtn').textContent = t.showLines;
  $('linesBtn').onclick = () => {
    lines.hidden = !lines.hidden;
    if (!lines.hidden) lines.textContent = `${kept.join('\n')}\n`;
    $('linesBtn').textContent = lines.hidden ? t.showLines : t.hideLines;
    $('linesBtn').setAttribute('aria-expanded', String(!lines.hidden));
    lines.scrollTop = lines.scrollHeight;
  };
  dgo.on('local-state', (s) => { state = s; render(); });
  const KEEP = 1500;                                   // the lines kept on screen: a run prints thousands
  const kept = [];
  dgo.on('local-line', (line) => {
    kept.push(line);
    if (kept.length > KEEP) kept.splice(0, kept.length - KEEP);
    if (!lines.hidden || kept.length % 25 === 0) lines.textContent = `${kept.join('\n')}\n`;
    lines.scrollTop = lines.scrollHeight;
  });

  // until the computer's state arrives: «looking for an office here» on the first run — and nothing at all beside an
  // office that does not answer, where a greyed «Install» would be a word about something else
  if (mode === 'first' || mode === 'add') {
    $('installTitle').textContent = t.localChecking;
    show('pInstall');
    steps('check', false);
    bar({ primary: t.installBtn, disabled: true });
  } else if (mode === 'opening') {
    pageOpening(null);                                 // at once: «opening» is said before anything is asked
  } else {
    show();
    bar({ primary: '' });
  }
  state = await dgo.local.status();
  render();
})();
