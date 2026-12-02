// The first run's behaviour — an installer (DGO-2510). `window.dgo` is the app's bridge (src/preload-shell.js); the
// simulation (sim/index.html) hands the same calls in as `parent.dgoSim`, so the screens it shows are these files.
//
// One page at a time beside the brand's column, chosen from the office's state (main.js localOut()):
//   no office here         → 1 · the computer's facts, what gets installed, «Install» in the bar
//   installing / starting  → 2 · the percentage, the bar, each phase with its own minutes, the lines on request
//   stopped with a fault   → where and why, its last lines, «Try again»
//   running                → 3 · ready: its facts, «Open the office» — and under a hairline, optional, another office
//   «another office» later → the connection alone (the tray, the rail's +, Ctrl+Shift+N)
'use strict';
(async function () {
  const dgo = window.dgo || window.parent.dgoSim;
  const t = window.dgoWords(dgo.locale);
  const $ = (id) => document.getElementById(id);
  const PAGES = ['pInstall', 'pProgress', 'pFailed', 'pDone', 'pConnect'];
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
  const adding = list.offices.length > 0;            // the window shows this page again only for «another office»
  if (adding) { $('back').hidden = false; $('back').textContent = t.back; $('back').onclick = () => dgo.back(); }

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
      const v = el('span', 'v', r.v || '—'); v.dir = 'ltr'; cell.append(v);
      if (r.state) cell.append(el('span', `pill ${r.state}`, t.pill[r.state]));
      if (r.need) cell.append(el('span', 'need', r.need));
      box.append(cell);
    }
  }
  function steps(now, stopped, notes = {}) {        // the brand column: done · now · waiting (· stopped)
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
      const st = key === 'folder' ? '' : x.ok === true ? 'ok' : x.ok === false ? (key === 'system' ? 'later' : 'bad') : 'none';
      // a Mac without Apple's command line tools installs all the same: macOS asks for them once, in its own window
      const tools = key === 'system' && x.ok === true && s.macTools === false ? t.checkNeed.tools : '';
      return { k: t.checks[key], v: x.value, state: st, need: x.ok === false ? t.checkNeed[key] : tools };
    };
    facts($('facts'), ['folder', 'disk', 'memory', 'system'].map(row));
    $('apps').hidden = off; $('appsTitle').hidden = off;
    const unsupported = !off && c.system && c.system.ok === false;
    show('pInstall');
    steps('check', false, { check: t.stepNow });
    bar({
      primary: off ? t.startBtn : unsupported ? t.installGuide : t.installBtn,
      onPrimary: () => (off ? dgo.local.start() : dgo.local.install()),
      disabled: !off && !unsupported && s.canInstall === false,
      secondary: adding ? '' : t.skip, onSecondary: () => { only = 'connect'; render(); },
    });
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
    steps('install', false, { check: s.installing ? systemNote(s) : t.stepDone, install: `${pct}%` });
    bar({ primary: '', note: t.installFine });
  }

  // ── a stop ──
  function pageFailed(s) {
    const f = s.failed || {};
    $('failText').textContent = t.failText(t.phases[f.phase] || f.phase || '');
    $('failLines').textContent = kept.slice(-14).join('\n') || f.reason || '';
    show('pFailed');
    steps(f.phase === 'check' ? 'check' : 'install', true);
    bar({ primary: t.retry, onPrimary: () => (f.during === 'start' ? dgo.local.start() : dgo.local.install()),
      secondary: adding ? '' : t.skip, onSecondary: () => { only = 'connect'; render(); } });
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
    bar({ primary: t.open, onPrimary: () => (dgo.local.open ? dgo.local.open() : dgo.connect(s.origin)) });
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
    if (!(s.installing || s.starting)) clearInterval(tick);
    if (s.installing || s.starting) return pageProgress(s);
    if (only === 'connect') return pageConnect(s);     // «another office» is asked for: it wins over an old stop
    if (s.running) return pageDone(s);                 // an office that answers is ready, however its run ended
    if (s.failed) return pageFailed(s);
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

  $('installTitle').textContent = t.localChecking;
  show('pInstall');
  steps('check', false);
  bar({ primary: t.installBtn, disabled: true });
  state = await dgo.local.status();
  render();
})();
