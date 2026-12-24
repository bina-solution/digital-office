/* «שמע» — the screen (DGO-3808). Speech to text for every app of the office: the queue in five states, the models,
 * the latest transcriptions, a new one from a file or the microphone, and one transcription over the page.
 * Everything comes from the service's own API (the capability `speech`): this file draws it.
 * Routes, kept in the app's own address (G83): ROOT (the page) · ROOT j/<id> (one transcription, open over it). */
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
  const ROOT = window.HEAR_ROOT || '/';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // ── the service's words, in the office's ────────────────────────────────────────────────────────
  const STATUS_HE = { queued: 'בתור', processing: 'בעבודה', completed: 'הושלם', error: 'נכשל', cancelled: 'בוטל' };
  const KPIS = [['queued', 'בתור', 'todo'], ['processing', 'בעבודה', 'running'], ['completed', 'הושלמו', 'done'],
    ['error', 'נכשלו', 'failed'], ['cancelled', 'בוטלו', 'muted']];
  const ERROR_HE = {
    interrupted: 'הלשכה הופעלה מחדש באמצע העבודה — אפשר לשלוח שוב',
    timeout: 'העבודה ארכה יותר מהזמן המותר לה',
    internal_error: 'המנוע נתקל בשגיאה',
    queue_full: 'התור היה מלא',
  };
  // a model is its language for a person; its engine's name is a token beside it, its repository one hover away
  const MODEL_HE = {
    ivrit: ['עברית', 'ivrit-ai turbo'], parakeet: ['אנגלית', 'Parakeet v2'], whisper: ['רב־לשוני', 'Whisper turbo'],
  };
  const MSTATE_HE = {
    absent: ['לא הורד עדיין', 'cancelled'], downloading: ['בהורדה', 'processing'], cached: ['מוכן, לא בזיכרון', 'cancelled'],
    loading: ['נטען לזיכרון', 'processing'], ready: ['טעון ועובד', 'completed'], error: ['תקלה', 'error'],
  };
  const LANG_HE = { he: 'עברית', en: 'אנגלית', auto: 'זיהוי אוטומטי' };
  // which model hears which language, when the service has it (it decides when a request names none: English
  // goes to Whisper where an office has no Parakeet)
  const LANG_MODEL = { he: 'ivrit', en: 'parakeet', auto: 'whisper' };
  // a model the catalogue brought (DGO-4034) is called by its catalogue name
  const modelName = (k) => (MODEL_HE[k] || [catName(k) || k])[0];
  const catName = (k) => { const e = C && (C.models || []).find((m) => m.id === k); return e ? e.name : ''; };

  // ── numbers and times ─────────────────────────────────────────────────────────────────────────
  const TZ = 'Asia/Jerusalem';
  function clock(sec) {
    sec = Math.max(0, Math.round(Number(sec) || 0));
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return (h ? h + ':' + String(m).padStart(2, '0') : String(m)) + ':' + String(s).padStart(2, '0');
  }
  const dayKey = (d) => d.toLocaleDateString('en-CA', { timeZone: TZ });
  function when(iso) {
    if (!iso) return '';
    const d = new Date(iso), now = new Date();
    const hm = d.toLocaleTimeString('he-IL', { timeZone: TZ, hour: '2-digit', minute: '2-digit' });
    const ago = (now - d) / 1000;
    if (ago < 60) return 'עכשיו';
    if (ago < 3600) return 'לפני ' + Math.round(ago / 60) + ' דק׳';
    if (dayKey(d) === dayKey(now)) return 'היום ' + hm;
    if (dayKey(d) === dayKey(new Date(now - 864e5))) return 'אתמול ' + hm;
    return d.toLocaleDateString('he-IL', { timeZone: TZ, day: 'numeric', month: 'numeric' }) + ' ' + hm;
  }
  function gb(bytes) { return bytes ? (bytes / 1073741824).toFixed(1) + ' GB' : '—'; }
  // how fast, said as a person says it: «מהיר פי 3.4 מזמן אמת» / «איטי פי 11 מזמן אמת»
  function speed(rtf) {
    if (!rtf) return '';
    return rtf >= 1 ? 'מהיר פי ' + rtf.toFixed(1) + ' מזמן אמת' : 'איטי פי ' + Math.round(1 / rtf) + ' מזמן אמת';
  }
  // what a recording was, for a person: the office's own callers name their pieces by an id — those get a word
  function sourceLabel(src) {
    const n = (src && src.name) || '';
    if (src && src.kind === 'voice-session') return 'הכתבה';
    if (src && src.kind === 'voice-segment') return 'קטע הכתבה';
    if (/^tg-/.test(n)) return 'הודעה קולית מטלגרם';
    if (/^rec-/.test(n)) return 'הקלטה';
    if (/^v\d+\.(ogg|oga|opus)$/i.test(n)) return 'הודעה קולית';
    return n.replace(/\.[A-Za-z0-9]{2,4}$/, '') || 'הקלטה';   // its type is one hover away, with the whole name
  }
  // what a line under it says: the language, and the model only when it is not that language's own
  function hearing(o, res) {
    const code = (res && res.language) || o.language || 'auto';
    const out = [LANG_HE[code] || code];
    const def = (C && C.chosen && C.chosen[o.language]) || LANG_MODEL[o.language || 'auto'];
    if (o.model && def !== o.model) out.push(modelName(o.model));
    return out;
  }

  // ── talking to the service ────────────────────────────────────────────────────────────────────
  async function api(method, path) {
    const r = await fetch(ROOT + path, { method, credentials: 'same-origin', headers: { accept: 'application/json' } })
      .catch(binaNoAnswer);
    let data = {};
    try { data = await r.json(); } catch (e) { data = {}; }
    if (!r.ok && r.status !== 202) throw new Error(said(r.status, data));
    return data;
  }
  // the service's refusals, in words: the ones a person can act on get a sentence of their own
  function said(status, data) {
    if (status === 413) return 'הקובץ ארוך או גדול מהמותר לתמלול אחד';
    if (status === 429) return 'התור מלא כרגע — נסו שוב בעוד כמה דקות';
    if (status === 400 && data && /audio|file/.test(String(data.detail || ''))) return 'הקובץ לא נקרא כשמע';
    return binaSaid(status);
  }

  let toastTimer = 0;
  function toast(t) {
    const el = $('toast');
    el.textContent = t;
    el.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
  }

  // ── the page: five states, the models, the list ──────────────────────────────────────────────
  let H = null, J = [], C = null, failedAt = 0, lastOk = 0, timer = 0;
  function active() {
    const q = (H && H.jobs) || {};
    return (q.queue_depth || 0) > 0 || !!q.current || J.some((j) => j.status === 'queued' || j.status === 'processing')
      || !!(C && (C.models || []).some((m) => m.state === 'downloading'));
  }
  async function load() {
    clearTimeout(timer);
    try {
      const [h, j, c] = await Promise.all([api('GET', 'speechHealth'), api('GET', 'speechJobs?limit=30'),
        api('GET', 'speechCatalog').catch(() => null)]);
      H = h; J = j.jobs || []; C = c || C; lastOk = Date.now(); failedAt = 0;
      draw();
    } catch (e) {
      failedAt = Date.now();
      if (!H) drawFailed(e.message);
    }
    live();
    timer = setTimeout(load, active() ? 3000 : 15000);
  }
  function live() {
    const el = $('live'), t = $('live-t');
    if (failedAt) { el.dataset.stale = '1'; t.textContent = 'אין תשובה מהשירות — מנסה שוב'; return; }
    delete el.dataset.stale;
    t.textContent = active() ? 'עובד עכשיו · מתעדכן' : 'עודכן ' + new Date(lastOk).toLocaleTimeString('he-IL', { timeZone: TZ, hour: '2-digit', minute: '2-digit' });
  }
  function drawFailed(msg) {
    $('kpis').innerHTML = '';
    $('models').innerHTML = `<div class="pg-empty">לא הצלחנו לקרוא את המודלים: ${esc(msg)}</div>`;
    $('jobs').innerHTML = `<div class="pg-empty">לא הצלחנו לקרוא את התמלולים: ${esc(msg)}</div>`;
  }
  function draw() {
    const counts = (H.jobs && H.jobs.counts) || {};
    $('kpis').innerHTML = KPIS.map(([k, he, st]) => {
      const n = counts[k] || 0;
      return `<div class="pg-kpi${n ? '' : ' is-zero'}" data-state="${st}" title="ב־30 הימים האחרונים"><span class="pg-kpi-k">${he}</span><span class="pg-kpi-v num">${n}</span></div>`;
    }).join('');
    drawModels();
    drawLimits();
    drawJobs();
    drawCatalog();
  }
  function drawModels() {
    // the models this office holds: the three built in, and a catalogue one once it is on the disk or chosen
    const kept = new Set(['ivrit', 'whisper', 'parakeet']);
    ((C && C.models) || []).forEach((m) => { if (m.runnable && (m.on_disk || (m.roles || []).length || m.state === 'downloading')) kept.add(m.id); });
    const ms = Object.entries(H.models || {}).filter(([k]) => kept.has(k));
    if (!ms.length) { $('models').innerHTML = '<div class="pg-empty">אין מודל מוגדר בשירות</div>'; return; }
    $('models').innerHTML = ms.map(([key, m]) => {
      const [name, engine] = MODEL_HE[key] || [catName(key) || key, ''];
      const [stHe, stCls] = MSTATE_HE[m.state] || [m.state, 'cancelled'];
      const used = m.busy || (m.idle_seconds != null && m.idle_seconds < 60) ? 'עכשיו'
        : m.idle_seconds == null ? 'לא מאז שהופעל' : 'לפני ' + clock(m.idle_seconds);
      return `<div class="model" title="${esc(m.repo)} @ ${esc(String(m.revision || '').slice(0, 10))}">
        <div class="model-h"><span class="model-n">${esc(name)}</span>${engine ? `<span class="mono">${esc(engine)}</span>` : ''}
          <span class="pill ${stCls}"${m.last_error ? ` title="${esc(m.last_error)}"` : ''}>${esc(stHe)}</span></div>
        <div class="facts">
          <div class="fact"><span class="fact-k">גודל</span><span class="fact-v num">${gb(m.bytes)}</span></div>
          <div class="fact"><span class="fact-k">נטען</span><span class="fact-v"><span class="num">${m.loads || 0}</span> פעמים</span></div>
          <div class="fact"><span class="fact-k">זמן טעינה</span><span class="fact-v">${m.load_seconds ? '<span class="num">' + clock(m.load_seconds) + '</span>' : 'עוד לא נטען'}</span></div>
          <div class="fact"><span class="fact-k">עבד לאחרונה</span><span class="fact-v">${esc(used)}</span></div>
        </div></div>`;
    }).join('');
  }
  function drawLimits() {
    const l = (H.jobs && H.jobs.limits) || {};
    const parts = [];
    if (l.max_duration_seconds) parts.push('עד ' + Math.round(l.max_duration_seconds / 3600) + ' שעות שמע');
    if (l.max_upload_bytes) parts.push('קובץ עד ' + gb(l.max_upload_bytes));
    if (H.jobs && H.jobs.queue_limit) parts.push('תור של ' + H.jobs.queue_limit);
    $('limits').textContent = parts.join(' · ');
  }
  function jobRow(j) {
    const src = j.source || {}, o = j.options || {}, p = j.progress || {};
    const st = j.status;
    let stCell = `<span class="pill ${st}">${esc(STATUS_HE[st] || st)}</span>`;
    if (st === 'processing') {
      const pct = Math.max(2, Math.min(100, Number(p.percent) || 0));
      stCell = `<span class="pill processing">${p.phase === 'diarization' ? 'מזהה דוברים' : 'בעבודה <span class="num">' + Math.round(p.percent || 0) + '%</span>'}</span><span class="bar" style="--p:${pct}%"><i></i></span>`;
    }
    const meta = hearing(o, null);
    if (st === 'error' && j.error) meta.push(ERROR_HE[j.error.code] || 'נכשל');
    return `<button class="job" type="button" role="listitem" data-id="${esc(j.id)}" title="${esc(src.name || '')}">
      <span class="c-n"><span class="job-n">${esc(sourceLabel(src))}</span><span class="job-m">${esc(meta.join(' · '))}</span></span>
      <span class="c-dur num">${src.duration ? clock(src.duration) : '—'}</span>
      <span class="c-model job-m num">${st === 'completed' && j.usage && j.usage.wall_seconds ? clock(j.usage.wall_seconds) : ''}</span>
      <span class="c-st">${stCell}</span>
      <span class="c-when">${esc(when(j.created))}</span>
    </button>`;
  }
  function drawJobs() {
    if (!J.length) {
      $('jobs').innerHTML = '<div class="pg-empty">עוד לא תומלל כאן כלום. גררו קובץ שמע לתמלול חדש, או הקליטו מהמיקרופון.</div>';
      return;
    }
    $('jobs').innerHTML = `<div class="job head" role="presentation"><span>הקלטה</span><span>אורך</span><span>זמן עבודה</span><span>מצב</span><span>מתי</span></div>`
      + J.map(jobRow).join('');
  }
  $('jobs').addEventListener('click', (ev) => {
    const b = ev.target.closest('.job[data-id]');
    if (b) go('j/' + encodeURIComponent(b.dataset.id));
  });

  // ── the catalogue (DGO-4034): every model, its numbers, and the choice of each language's ─────────
  const ROLE_HE = { he: 'עברית', en: 'אנגלית', live_he: 'זמן אמת בעברית', live_en: 'זמן אמת באנגלית' };
  const SET_HE = { d1: 'פודקאסט', wa: 'הודעות קוליות', fleurs: 'FLEURS', lb: 'אנגלית', dell16: 'נמדד אצלנו', card: 'לפי המפתח' };
  let catFilter = 'he';
  function mb(n) { return n == null ? '' : n >= 1000 ? (n / 1000).toFixed(1) + ' GB' : Math.round(n) + ' MB'; }
  function werLine(m) {
    // the ivrit.ai leaderboard's sets first (the one fair comparison), then the rest; a model's own claim says so
    const ws = (m.wer || []).filter((w) => (catFilter === 'he' || catFilter === 'en') ? w.lang === catFilter : true);
    return ws.map((w) => {
      const label = w.set === 'lb' ? 'אנגלית' : (SET_HE[w.set] || w.set) + (w.lang === 'en' && w.set !== 'lb' ? ' (אנגלית)' : '');
      const own = w.src === 'card' ? ' title="מדד שפרסם מי שאימן את המודל, על מערך משלו"' : '';
      return `<span class="wer"${own}><span class="wer-k">${esc(label)}${w.src === 'card' ? '*' : ''}</span><span class="wer-v num">${w.value}%</span></span>`;
    }).join('');
  }
  function catState(m) {
    if (!m.runnable) return '<span class="pill cancelled">לא רץ אצלנו</span>';
    if (m.state === 'downloading') {
      const p = m.progress && m.progress.percent;
      return `<span class="pill processing">בהורדה${p != null ? ' <span class="num">' + Math.round(p) + '%</span>' : ''}</span>`
        + (p != null ? `<span class="bar" style="--p:${Math.max(2, p)}%"><i></i></span>` : '');
    }
    if (m.state === 'error') return `<span class="pill error" title="${esc(m.error || '')}">ההורדה נכשלה</span>`;
    if (m.loaded) return '<span class="pill processing">בזיכרון</span>';
    if (m.on_disk) return '<span class="pill completed">על הדיסק</span>';
    return '<span class="pill idle">לא הורד</span>';
  }
  function catActions(m) {
    if (!m.runnable) return '';
    const roles = (m.roles || []).slice(), langs = m.languages || [], out = [], ch = (C && C.chosen) || {};
    // nobody chose: the service's own rule hears the language (Hebrew ivrit, English parakeet) — that one is chosen
    if (!ch.he && m.id === 'ivrit') roles.push('he');
    if (!ch.en && m.id === 'parakeet') roles.push('en');
    for (const lang of ['he', 'en']) {
      if (!langs.includes(lang) || (catFilter === 'he' && lang === 'en') || (catFilter === 'en' && lang === 'he')) continue;
      out.push(roles.includes(lang)
        ? `<span class="chip on">✓ ${(m.roles || []).includes(lang) ? 'נבחר' : 'ברירת המחדל'} ל${ROLE_HE[lang]}</span>`
        : `<button class="btn xs primary" type="button" data-act="choose" data-role="${lang}" data-id="${esc(m.id)}">בחר ל${ROLE_HE[lang]}</button>`);
      if (m.streaming) {
        const r = 'live_' + lang;
        out.push(roles.includes(r)
          ? `<span class="chip on">✓ ל${ROLE_HE[r]}</span>`
          : `<button class="btn xs" type="button" data-act="choose" data-role="${r}" data-id="${esc(m.id)}">ל${ROLE_HE[r]}</button>`);
      }
    }
    if (!m.on_disk && m.state !== 'downloading') out.push(`<button class="btn xs" type="button" data-act="download" data-id="${esc(m.id)}">הורד</button>`);
    if (m.on_disk && !m.builtin && !roles.length && !m.loaded) out.push(`<button class="btn xs ghost" type="button" data-act="remove" data-id="${esc(m.id)}">הסר מהדיסק</button>`);
    return out.join('');
  }
  function catRow(m) {
    const langs = (m.languages || []).map((l) => `<span class="chip">${esc(LANG_HE[l] || l)}</span>`).join('');
    const sp = m.speed && m.speed.x_realtime ? `<span class="fact-v">${esc(speed(m.speed.x_realtime))}${m.speed.where === 'dell16' ? ' · נמדד אצלנו' : ''}</span>` : '';
    return `<div class="cm${m.runnable ? '' : ' off'}${(m.roles || []).length ? ' picked' : ''}" role="listitem" title="${esc(m.repo || '')}">
      <div class="cm-h"><span class="cm-n">${esc(m.name)}</span>${m.streaming ? '<span class="chip live">זורם</span>' : ''}${langs}
        <span class="cm-st">${catState(m)}</span></div>
      <div class="cm-m"><span>${esc(m.by || '')}</span>${m.size_mb ? `<span class="num">${mb(m.size_mb)}</span>` : ''}${m.params_m ? `<span><span class="num">${m.params_m}</span>M פרמטרים</span>` : ''}${m.licence ? `<span>${esc(m.licence)}</span>` : ''}</div>
      ${(m.wer || []).length ? `<div class="cm-w">${werLine(m)}</div>` : ''}
      ${sp ? `<div class="cm-s">${sp}</div>` : ''}
      <p class="cm-v">${esc(m.verdict || '')}</p>
      ${m.not_here ? `<p class="cm-why">${esc(m.not_here)}</p>` : ''}
      ${m.runnable ? `<div class="cm-a">${catActions(m)}</div>` : ''}
    </div>`;
  }
  function drawCatalog() {
    if (!C) { $('cat').innerHTML = '<div class="pg-empty">המאגר לא נטען</div>'; return; }
    const ch = C.chosen || {};
    // what hears each role now: the model chosen, else the service's own rule (Hebrew ivrit, English parakeet) — by
    // the model's own name, never the language's (MODEL_HE says «עברית» for ivrit: right in a job row, not here)
    const eff = (r) => ch[r] || ({ he: 'ivrit', en: 'parakeet' })[r] || '';
    $('chosen').innerHTML = (C.roles || []).map((r) => `<span class="ch"><span class="ch-k">${esc(ROLE_HE[r] || r)}</span>`
      + `<span class="ch-v">${esc(eff(r) ? (catName(eff(r)) || modelName(eff(r))) : 'לא נבחר')}</span></span>`).join('');
    $('cat-upd').textContent = C.disk_free_mb != null ? 'פנוי בדיסק ' + mb(C.disk_free_mb) : '';
    const ms = (C.models || []).filter((m) => catFilter === 'all' || (catFilter === 'live' ? m.streaming : (m.languages || []).includes(catFilter)));
    $('cat').innerHTML = ms.length ? ms.map(catRow).join('') : '<div class="pg-empty">אין מודלים בסינון הזה</div>';
  }
  $('cat-filter').addEventListener('click', (ev) => {
    const b = ev.target.closest('button[data-f]');
    if (!b) return;
    catFilter = b.dataset.f;
    $('cat-filter').querySelectorAll('button').forEach((x) => x.setAttribute('aria-selected', String(x === b)));
    drawCatalog();
  });
  $('cat').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button[data-act]');
    if (!b) return;
    const id = b.dataset.id, act = b.dataset.act;
    const path = act === 'choose' ? 'speechModelChoose?role=' + encodeURIComponent(b.dataset.role) + '&id=' + encodeURIComponent(id)
      : act === 'download' ? 'speechModelDownload?id=' + encodeURIComponent(id) : 'speechModelRemove?id=' + encodeURIComponent(id);
    busy(b, act === 'remove' ? 'מסיר…' : act === 'download' ? 'מתחיל…' : 'בוחר…');
    try {
      await api('POST', path);
      const m = (C.models || []).find((x) => x.id === id) || {};
      toast(act === 'choose' ? (m.on_disk ? 'מעכשיו ' + ROLE_HE[b.dataset.role] + ' ב־' + m.name : 'מוריד את ' + m.name + ' — כשיסיים, ' + ROLE_HE[b.dataset.role] + ' תעבור אליו')
        : act === 'download' ? 'ההורדה התחילה' : 'הוסר מהדיסק');
    } catch (e) { toast(e.message); }
    busy(b, null);
    load();
  });
  $('live').addEventListener('click', load);

  // ── a new transcription: a file dropped or chosen, or the microphone ──────────────────────────
  let chosen = null;
  function choose(f) {
    chosen = f || null;
    $('go').disabled = !chosen;
    $('drop').classList.toggle('has', !!chosen);
    $('drop-t').textContent = chosen ? chosen.name : 'גררו לכאן קובץ שמע או וידאו, או לחצו לבחירה';
    $('drop-s').innerHTML = chosen ? '<span class="num">' + (chosen.size / 1048576).toFixed(1) + ' MB</span> · לחצו «תמלל»'
      : '<span class="mono">mp3 · m4a · ogg · wav · webm · mp4</span>';
  }
  $('file').addEventListener('change', () => choose($('file').files[0]));
  const drop = $('drop');
  ['dragenter', 'dragover'].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', (e) => { const f = e.dataTransfer && e.dataTransfer.files[0]; if (f) choose(f); });

  function busy(btn, text) {
    if (text == null) { btn.disabled = false; if (btn.dataset.was) btn.innerHTML = btn.dataset.was; delete btn.dataset.was; return; }
    if (!btn.dataset.was) btn.dataset.was = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<span class="spin" aria-hidden="true"></span>' + esc(text);
  }
  // an upload is sent with XHR, not fetch: a meeting is hundreds of megabytes, and the button says how far it got
  function upload(file) {
    const lang = $('lang').value, models = (H && H.models) || {};
    const fd = new FormData();
    fd.append('file', file, file.name);
    // «זיהוי אוטומטי» is sent as `auto`: sent as nothing, the service took its default (he) and Whisper heard
    // every language as Hebrew (the second reader of DGO-3808)
    fd.append('language', lang);
    // Hebrew and English go to the model chosen for them in the catalogue (the service decides, DGO-4034); «זיהוי
    // אוטומטי» is Whisper's, which hears each stretch in its own language
    if (lang === 'auto' && models.whisper) fd.append('model', 'whisper');
    const prompt = $('prompt').value.trim();
    if (prompt) fd.append('prompt', prompt);
    let q = 'transcribe?async=1';
    if ($('speakers').value) q += '&num_speakers=' + encodeURIComponent($('speakers').value);
    const btn = $('go');
    busy(btn, 'שולח…');
    return new Promise((resolve) => {
      const x = new XMLHttpRequest();
      x.open('POST', ROOT + q);
      x.withCredentials = true;
      x.setRequestHeader('accept', 'application/json');
      x.upload.onprogress = (e) => { if (e.lengthComputable) busy(btn, 'שולח… ' + Math.round(100 * e.loaded / e.total) + '%'); };
      x.onload = () => {
        let data = {};
        try { data = JSON.parse(x.responseText || '{}'); } catch (e) { data = {}; }
        busy(btn, null);
        if (x.status === 202 || x.status === 200) {
          toast(data.position ? 'נשלח לתמלול — מקום ' + data.position + ' בתור' : 'נשלח לתמלול');
          choose(null); $('file').value = '';
          load();
          if (data.id) go('j/' + encodeURIComponent(data.id));
        } else {
          toast(said(x.status, data));
          $('go').disabled = !chosen;
        }
        resolve();
      };
      x.onerror = () => { busy(btn, null); $('go').disabled = !chosen; toast(binaSaid(0)); resolve(); };
      x.send(fd);
    });
  }
  $('form').addEventListener('submit', (e) => { e.preventDefault(); if (chosen) upload(chosen); });

  // the microphone: a second press stops and sends; the browser asks the person first, and only on https
  let rec = null, recStart = 0, recTick = 0;

  // THE LIVE DRAFT (DGO-4034, «זמן אמת»): while the microphone records, the language's streaming model (chosen in the
  // catalogue, e.g. ivrit.ai's zipformer) writes the words as they are said. The sound goes to it as 16 kHz mono
  // PCM every ~0.4 s, one request at a time so the pieces keep their order; each answer is the lines so far and the
  // one still being heard. When the recording stops, the whole of it goes to the big model as before — the draft is
  // the fast first pass, the job the accurate one.
  let liveSid = '', liveCtx = null, liveNode = null, liveSrc = null, liveRate = 16000, liveBuf = [], liveBusy = false;
  let liveLines = [], livePartial = '';
  function liveModel(lang) {
    const id = C && C.chosen && C.chosen['live_' + lang];
    return id && (C.models || []).find((m) => m.id === id && m.on_disk);
  }
  function drawDraft() {
    $('draft-x').innerHTML = liveLines.map((l) => `<p>${esc(l)}</p>`).join('')
      + (livePartial ? `<p class="part">${esc(livePartial)}</p>` : '')
      + (!liveLines.length && !livePartial ? `<p class="part">${liveSid ? 'מקשיב…' : 'לא נשמעו מילים'}</p>` : '');
    $('draft-x').scrollTop = $('draft-x').scrollHeight;
  }
  // the microphone's rate (often 48 kHz) to the model's 16 kHz: each output sample is the mean of the input samples
  // it covers — a box filter, enough to keep a draft clean of aliasing
  function to16k(f32, rate) {
    if (rate === 16000) return f32;
    const r = rate / 16000, n = Math.floor(f32.length / r), out = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const a = Math.floor(i * r), b = Math.max(a + 1, Math.floor((i + 1) * r));
      let s = 0;
      for (let j = a; j < b; j++) s += f32[j];
      out[i] = s / (b - a);
    }
    return out;
  }
  async function pump(flush) {
    if (liveBusy || !liveSid) return;
    const total = liveBuf.reduce((n, b) => n + b.length, 0);
    if (!total || (!flush && total < liveRate * 0.4)) return;
    const all = new Float32Array(total);
    let o = 0;
    liveBuf.forEach((b) => { all.set(b, o); o += b.length; });
    liveBuf = [];
    const s = to16k(all, liveRate);
    liveBusy = true;
    for (let at = 0; at < s.length && liveSid; at += 16000 * 8) {        // at most 8 s a request (the service takes 10)
      const part = s.subarray(at, at + 16000 * 8), pcm = new Int16Array(part.length);
      for (let i = 0; i < part.length; i++) pcm[i] = Math.max(-1, Math.min(1, part[i])) * 32767;
      try {
        const r = await fetch(ROOT + 'v1/live/' + encodeURIComponent(liveSid) + '/audio', {
          method: 'POST', credentials: 'same-origin', body: pcm.buffer,
          headers: { 'content-type': 'application/octet-stream', accept: 'application/json' } });
        if (r.ok) { const d = await r.json(); liveLines = d.lines || []; livePartial = d.partial || ''; drawDraft(); }
        else if (r.status === 404) liveSid = '';
      } catch (e) { /* a lost piece costs the draft a few words; the accurate pass hears all of it */ }
    }
    liveBusy = false;
    if (liveBuf.length && !flush) pump();
  }
  // each open has its number: an open that answers after its recording ended (or after the next began) closes itself
  let liveGen = 0;
  async function liveOpen(stream, lang) {
    if (!liveModel(lang)) return false;
    const gen = ++liveGen;
    let r;
    try { r = await api('POST', 'v1/live?language=' + encodeURIComponent(lang)); } catch (e) { toast(e.message); return false; }
    const endIt = () => api('POST', 'v1/live/' + encodeURIComponent(r.id) + '/end').catch(() => {});
    if (gen !== liveGen || !rec) { endIt(); return false; }
    let ctx, src, node;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      ctx = new AC();
      src = ctx.createMediaStreamSource(stream);
      node = ctx.createScriptProcessor(4096, 1, 1);
    } catch (e) {                       // no draft on this browser; the recording goes on, and is sent whole
      try { if (ctx) ctx.close(); } catch (e2) { /* closed */ }
      endIt(); return false;
    }
    liveSid = r.id; liveLines = []; livePartial = ''; liveBuf = [];
    liveCtx = ctx; liveSrc = src; liveNode = node; liveRate = ctx.sampleRate;
    $('draft').hidden = false; $('draft').classList.add('on');
    $('draft-t').textContent = 'טיוטה חיה'; $('draft-m').textContent = modelName(r.model);
    drawDraft();
    // no stream (the service closed it): the sound is not kept
    node.onaudioprocess = (e) => { if (!liveSid) return; liveBuf.push(new Float32Array(e.inputBuffer.getChannelData(0))); pump(); };
    src.connect(node); node.connect(ctx.destination);
    return true;
  }
  // the draft's end: the audio graph is always taken apart and its context closed, even when the service has
  // already closed the stream; the last piece and /end only when there is still a stream
  async function liveClose() {
    const gen = ++liveGen, sid = liveSid;
    const ctx = liveCtx, src = liveSrc, node = liveNode;
    liveCtx = liveSrc = liveNode = null;
    if (!ctx) return;
    node.onaudioprocess = null;
    try { src.disconnect(); node.disconnect(); } catch (e) { /* already apart */ }
    let d = null;
    if (sid) {
      while (liveBusy) await new Promise((res) => setTimeout(res, 50));
      if (liveSid === sid) { await pump(true); liveSid = ''; }
      try { d = await api('POST', 'v1/live/' + encodeURIComponent(sid) + '/end'); } catch (e) { /* closed already */ }
    }
    try { ctx.close(); } catch (e) { /* closed */ }
    if (gen !== liveGen) return;        // the next recording's draft is on the screen now: this one draws nothing
    if (d) { liveLines = d.lines || liveLines; livePartial = ''; }
    liveBuf = [];
    $('draft').classList.remove('on');
    $('draft-t').textContent = 'טיוטה — הנוסח המדויק בדרך';
    drawDraft();
  }
  const canRecord = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
  if (!canRecord) { $('rec').disabled = true; $('rec').title = 'הדפדפן הזה לא מאפשר הקלטה כאן (צריך חיבור מאובטח)'; }
  $('rec').addEventListener('click', async () => {
    if (rec) { if (rec.state === 'recording') rec.stop(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) {
      toast('אין גישה למיקרופון — אשרו אותה בדפדפן ונסו שוב'); return;
    }
    if (rec) { stream.getTracks().forEach((t) => t.stop()); return; }   // a second press while the browser asked
    const chunks = [];
    rec = new MediaRecorder(stream);
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onstop = async () => {
      clearInterval(recTick);
      $('rec').classList.remove('rec-on'); $('rec-t').textContent = 'הקלטה';
      // this recording's own sound and type, before anything waits: a new recording may begin meanwhile
      const type = rec.mimeType || 'audio/webm';
      rec = null;
      stream.getTracks().forEach((t) => t.stop());
      const ext = /ogg/.test(type) ? 'ogg' : /mp4/.test(type) ? 'm4a' : 'webm';
      const stamp = new Date().toLocaleString('he-IL', { timeZone: TZ, day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' }).replace(/[^\d]+/g, '-');
      const f = new File(chunks, 'הקלטה-' + stamp + '.' + ext, { type });
      // the accurate text first — the whole recording, to the language's big model, as an ordinary job — so the
      // draft's last piece never holds it back; then the draft's end
      if (f.size) { choose(f); upload(f); }
      await liveClose();
    };
    // the recording starts at once; the draft joins it when its stream is open (a model's first load takes seconds)
    rec.start(1000);
    liveOpen(stream, $('lang').value);
    recStart = Date.now();
    $('rec').classList.add('rec-on');
    $('rec-t').textContent = 'עצור ושלח · 0:00';
    recTick = setInterval(() => { $('rec-t').textContent = 'עצור ושלח · ' + clock((Date.now() - recStart) / 1000); }, 500);
  });

  // ── one transcription, over the page (ROOT j/<id>) ─────────────────────────────────────────────
  let openId = '', openTimer = 0;
  function go(path) {
    history.pushState(null, '', ROOT + path);
    route();
  }
  function route() {
    const m = /^j\/([^/]+)/.exec(location.pathname.slice(ROOT.length));
    const id = m ? decodeURIComponent(m[1]) : '';
    if (id !== openId) { openId = id; clearTimeout(openTimer); id ? openJob(id) : closeLayer(); }
  }
  function closeLayer() { $('layer').innerHTML = ''; openId = ''; }
  function close() { if (openId) go(''); }
  window.addEventListener('popstate', route);
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if ($('layer').querySelector('.modal')) { $('layer').querySelector('.modal').remove(); return; }
    close();
  });

  async function openJob(id) {
    let j;
    try { j = await api('GET', 'transcriptionStatus?id=' + encodeURIComponent(id)); } catch (e) {
      if (openId !== id) return;
      drawer(id, 'תמלול', '', `<div class="callout">${esc(/לא מכיר/.test(e.message) ? 'התמלול הזה לא נמצא — תמלולים נשמרים 30 יום' : e.message)}</div>`, '');
      return;
    }
    if (openId !== id) return;
    drawJob(j);
    if (j.status === 'queued' || j.status === 'processing') openTimer = setTimeout(() => { if (openId === id) openJob(id); }, 3000);
  }
  function drawer(id, title, meta, body, foot) {
    const keepScroll = $('layer').querySelector('.d-body');
    const top = keepScroll ? keepScroll.scrollTop : 0;
    $('layer').innerHTML = `<div class="scrim" data-close></div>
      <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="d-title">
        <div class="d-head"><div><h2 id="d-title">${esc(title)}</h2>${meta ? `<span class="job-m">${esc(meta)}</span>` : ''}</div>
          <button class="x" type="button" data-close title="סגור (Esc)" aria-label="סגור">×</button></div>
        <div class="d-body">${body}</div>
        ${foot ? `<div class="d-foot">${foot}</div>` : ''}
      </aside>`;
    const b = $('layer').querySelector('.d-body');
    if (b && top) b.scrollTop = top;
    $('layer').querySelectorAll('[data-close]').forEach((el) => el.addEventListener('click', close));
    if (!keepScroll) { const x = $('layer').querySelector('.x'); if (x) x.focus(); }
  }
  function speakerOf(res) {
    const names = {};
    ((res && res.speakers) || []).forEach((s, i) => { names[s.label != null ? s.label : s.id] = i + 1; });
    return (seg) => {
      if (seg.speaker == null) return '';
      const n = names[seg.speaker] || (Object.keys(names).length + 1);
      names[seg.speaker] = n;
      return `<span class="spk s${((n - 1) % 4) + 1}">דובר ${n}</span>`;
    };
  }
  function drawJob(j) {
    const src = j.source || {}, o = j.options || {}, u = j.usage || {}, p = j.progress || {}, res = j.result || null;
    const meta = [src.duration ? clock(src.duration) + ' דק׳' : ''].concat(hearing(o, res), [when(j.created)]).filter(Boolean).join(' · ');
    const facts = [
      ['מצב', `<span class="pill ${j.status}">${esc(STATUS_HE[j.status] || j.status)}</span>`],
      ['אורך השמע', `<span class="num">${src.duration ? clock(src.duration) : '—'}</span>`],
      ['זמן עבודה', u.wall_seconds ? `<span class="num">${clock(u.wall_seconds)}</span>`
        : j.status === 'processing' && j.started ? `<span class="num">${clock((Date.now() - new Date(j.started)) / 1000)}</span>` : 'עוד לא התחיל'],
      ['מהירות', esc(speed(u.rtf) || (j.status === 'completed' || j.status === 'processing' || j.status === 'queued' ? 'תחושב בסוף' : 'לא נמדדה'))],
    ];
    let body = `<div class="facts">${facts.map(([k, v]) => `<div class="fact"><span class="fact-k">${k}</span><span class="fact-v">${v}</span></div>`).join('')}</div>`;
    if (j.status === 'error') {
      body += `<div class="callout" title="${esc(j.error ? j.error.code + ': ' + j.error.message : '')}">${esc((j.error && ERROR_HE[j.error.code]) || 'התמלול נכשל')}</div>`;
    } else if (j.status === 'queued') {
      body += '<div class="callout info">ממתין בתור. המודל עובד על תמלול אחד בכל פעם; זה יתחיל כשיגיע תורו.</div>';
    } else if (j.status === 'processing') {
      const pct = Math.round(p.percent || 0);
      body += `<div class="callout info">${p.phase === 'diarization' ? 'המילים מוכנות; עכשיו מזהה מי דיבר.' : `עובד: <span class="num">${pct}%</span> — <span class="num">${clock(p.processed_seconds || 0)}</span> מתוך <span class="num">${clock(p.audio_seconds || src.duration || 0)}</span>`}</div>
        <div class="bar" style="--p:${Math.max(2, pct)}%"><i></i></div>`;
    } else if (j.status === 'cancelled') {
      body += '<div class="callout info">התמלול בוטל.</div>';
    }
    if (res) {
      const segs = res.segments || [];
      const spk = speakerOf(res);
      body += segs.length
        ? `<div class="segs">${segs.map((s) => `<div class="seg"><span class="seg-t num">${clock(s.start)}</span><span class="seg-x">${spk(s)}${esc(s.text)}</span></div>`).join('')}</div>`
        : '<div class="pg-empty">לא נשמע דיבור בהקלטה הזאת.</div>';
    }
    const base = (src.name || j.id).replace(/\.[^.]+$/, '');
    const dl = (fmt, label, ext) => `<a class="btn sm" href="${ROOT}transcriptionResult?id=${encodeURIComponent(j.id)}&amp;format=${fmt}" download="${esc(base)}.${ext}" title="הורדה כקובץ ${label}">${label}</a>`;
    let foot = '';
    if (j.status === 'completed') {
      foot = `<button class="btn sm primary" type="button" id="copy" title="מעתיק את כל הטקסט">העתק טקסט</button>`
        + dl('txt', 'טקסט', 'txt') + dl('docx', 'קובץ Word', 'docx') + dl('srt', 'כתוביות SRT', 'srt') + dl('vtt', 'כתוביות VTT', 'vtt');
    }
    if (j.status === 'queued' || j.status === 'processing') {
      foot += `<button class="btn sm danger end" type="button" id="cancel" title="עוצר את התמלול; מה שתומלל עד עכשיו לא יישמר">בטל תמלול</button>`;
    }
    drawer(j.id, sourceLabel(src), meta, body, foot);
    const copy = $('copy');
    if (copy) copy.addEventListener('click', async () => {
      const text = (res && res.text) || '';
      try { await navigator.clipboard.writeText(text); toast('הטקסט הועתק'); } catch (e) { toast('ההעתקה נחסמה בדפדפן — סמנו את הטקסט והעתיקו'); }
    });
    const cancel = $('cancel');
    if (cancel) cancel.addEventListener('click', () => confirmCancel(j));
  }
  // a cancel says what it stops before it stops it, and only says «בוטל» when the service says so
  function confirmCancel(j) {
    const p = j.progress || {}, src = j.source || {};
    const fact = j.status === 'processing'
      ? `תומללו <span class="num">${clock(p.processed_seconds || 0)}</span> מתוך <span class="num">${clock(p.audio_seconds || src.duration || 0)}</span>; הטקסט הזה לא יישמר.`
      : 'התמלול עוד לא התחיל; הוא יוצא מהתור.';
    const m = document.createElement('div');
    m.className = 'modal';
    m.innerHTML = `<div class="scrim"></div><div class="card" role="alertdialog" aria-modal="true" aria-labelledby="m-t">
      <h2 id="m-t">לבטל את התמלול?</h2><p>${esc(sourceLabel(src))} · ${fact}</p>
      <div class="foot"><button class="btn sm danger" type="button" id="m-yes">בטל תמלול</button>
      <button class="btn sm" type="button" id="m-no">השאר</button></div></div>`;
    $('layer').appendChild(m);
    $('m-no').focus();
    m.querySelector('.scrim').addEventListener('click', () => m.remove());
    $('m-no').addEventListener('click', () => m.remove());
    $('m-yes').addEventListener('click', async () => {
      busy($('m-yes'), 'מבטל…');
      try {
        const r = await api('POST', 'transcriptionCancel?id=' + encodeURIComponent(j.id));
        m.remove();
        toast(r.status === 'cancelled' ? 'התמלול בוטל' : 'הבקשה נשלחה — הוא ייעצר בסוף הקטע הנוכחי');
        load(); openJob(j.id);
      } catch (e) { busy($('m-yes'), null); toast(e.message); }
    });
  }

  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
  route();
  load();
})();
