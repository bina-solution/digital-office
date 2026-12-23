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
  const MODEL_HE = { ivrit: ['עברית', 'ivrit-ai turbo'], whisper: ['רב־לשוני', 'Whisper turbo'] };
  const MSTATE_HE = {
    absent: ['לא הורד עדיין', 'cancelled'], downloading: ['בהורדה', 'processing'], cached: ['מוכן, לא בזיכרון', 'cancelled'],
    loading: ['נטען לזיכרון', 'processing'], ready: ['טעון ועובד', 'completed'], error: ['תקלה', 'error'],
  };
  const LANG_HE = { he: 'עברית', en: 'אנגלית', auto: 'זיהוי אוטומטי' };
  // which model hears which language, when the service has it (it decides when a request names none)
  const LANG_MODEL = { he: 'ivrit', en: 'whisper', auto: 'whisper' };
  const modelName = (k) => (MODEL_HE[k] || [k])[0];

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
    if (o.model && LANG_MODEL[o.language || 'auto'] !== o.model) out.push(modelName(o.model));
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
  let H = null, J = [], failedAt = 0, lastOk = 0, timer = 0;
  function active() {
    const q = (H && H.jobs) || {};
    return (q.queue_depth || 0) > 0 || !!q.current || J.some((j) => j.status === 'queued' || j.status === 'processing');
  }
  async function load() {
    clearTimeout(timer);
    try {
      const [h, j] = await Promise.all([api('GET', 'speechHealth'), api('GET', 'speechJobs?limit=30')]);
      H = h; J = j.jobs || []; lastOk = Date.now(); failedAt = 0;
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
  }
  function drawModels() {
    const ms = Object.entries(H.models || {});
    if (!ms.length) { $('models').innerHTML = '<div class="pg-empty">אין מודל מוגדר בשירות</div>'; return; }
    $('models').innerHTML = ms.map(([key, m]) => {
      const [name, engine] = MODEL_HE[key] || [key, ''];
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
    if (lang !== 'auto') fd.append('language', lang);
    if (models[LANG_MODEL[lang]]) fd.append('model', LANG_MODEL[lang]);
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
  let rec = null, recChunks = [], recStart = 0, recTick = 0;
  const canRecord = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
  if (!canRecord) { $('rec').disabled = true; $('rec').title = 'הדפדפן הזה לא מאפשר הקלטה כאן (צריך חיבור מאובטח)'; }
  $('rec').addEventListener('click', async () => {
    if (rec) { rec.stop(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) {
      toast('אין גישה למיקרופון — אשרו אותה בדפדפן ונסו שוב'); return;
    }
    recChunks = [];
    rec = new MediaRecorder(stream);
    rec.ondataavailable = (e) => { if (e.data && e.data.size) recChunks.push(e.data); };
    rec.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      clearInterval(recTick);
      $('rec').classList.remove('rec-on'); $('rec-t').textContent = 'הקלטה';
      const type = rec.mimeType || 'audio/webm';
      rec = null;
      const ext = /ogg/.test(type) ? 'ogg' : /mp4/.test(type) ? 'm4a' : 'webm';
      const stamp = new Date().toLocaleString('he-IL', { timeZone: TZ, day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' }).replace(/[^\d]+/g, '-');
      const f = new File(recChunks, 'הקלטה-' + stamp + '.' + ext, { type });
      if (f.size) { choose(f); upload(f); }
    };
    rec.start(1000);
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
