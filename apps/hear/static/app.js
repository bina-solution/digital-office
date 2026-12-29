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

  // the office's language (DGO-3313): `L(he, en)` from the runtime index.html carries, and the dates' own form
  const L = window.L || ((he) => he);
  const LOC = L('he-IL', 'en-US');
  // words the SERVICE wrote (a catalogue entry, a model the office trained): it sends the English beside them, in
  // `en`. One that has none is left out of an English screen, never shown in Hebrew.
  // (asked of LOC and not of L: L with an empty English answers the Hebrew)
  const plain = (s) => (LOC === 'en-US' && /[\u0590-\u05FF]/.test(s || '') ? '' : s || '');
  const own = (m, key) => (LOC === 'en-US' && m.en && m.en[key]) || plain(m[key]);

  // ── the service's words, in the office's ────────────────────────────────────────────────────────
  const STATUS = { queued: L('בתור', 'Queued'), processing: L('בעבודה', 'In progress'), completed: L('הושלם', 'Done'),
    error: L('נכשל', 'Failed'), cancelled: L('בוטל', 'Cancelled') };
  const KPIS = [['queued', L('בתור', 'Queued'), 'todo'], ['processing', L('בעבודה', 'In progress'), 'running'],
    ['completed', L('הושלמו', 'Done'), 'done'], ['error', L('נכשלו', 'Failed'), 'failed'], ['cancelled', L('בוטלו', 'Cancelled'), 'muted']];
  const ERRORS = {
    interrupted: L('הלשכה הופעלה מחדש באמצע העבודה — אפשר לשלוח שוב', 'Your DGO restarted in the middle of the work — you can send it again'),
    timeout: L('העבודה ארכה יותר מהזמן המותר לה', 'The work took longer than it is allowed'),
    internal_error: L('המנוע נתקל בשגיאה', 'The engine ran into an error'),
    queue_full: L('התור היה מלא', 'The queue was full'),
  };
  // a model is its language for a person; its engine's name is a token beside it, its repository one hover away
  const MODEL = {
    ivrit: [L('עברית', 'Hebrew'), 'ivrit-ai turbo'], parakeet: [L('אנגלית', 'English'), 'Parakeet v2'], whisper: [L('רב־לשוני', 'Multilingual'), 'Whisper turbo'],
  };
  const MSTATE = {
    absent: [L('לא הורד עדיין', 'Not downloaded yet'), 'cancelled'], downloading: [L('בהורדה', 'Downloading'), 'processing'],
    cached: [L('מוכן, לא בזיכרון', 'Ready, not in memory'), 'cancelled'], loading: [L('נטען לזיכרון', 'Loading into memory'), 'processing'],
    ready: [L('טעון ועובד', 'Loaded and working'), 'completed'], error: [L('תקלה', 'Problem'), 'error'],
  };
  const LANGS = { he: L('עברית', 'Hebrew'), en: L('אנגלית', 'English'), auto: L('זיהוי אוטומטי', 'Detected automatically') };
  // which model hears which language, when the service has it (it decides when a request names none: English
  // goes to Whisper where an office has no Parakeet)
  const LANG_MODEL = { he: 'ivrit', en: 'parakeet', auto: 'whisper' };
  // a model the catalogue brought (DGO-4034) is called by its catalogue name
  const modelName = (k) => (MODEL[k] || [catName(k) || k])[0];
  const catName = (k) => { const e = C && (C.models || []).find((m) => m.id === k); return e ? own(e, 'name') : (N && N.hearing && N.hearing.learned && N.hearing.model === k ? own(N.hearing.learned, 'name') : ''); };

  // ── numbers and times ─────────────────────────────────────────────────────────────────────────
  // a Hebrew office is in Israel; anywhere else the hour is the reader's own
  const TZ = L('Asia/Jerusalem', Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC');
  function clock(sec) {
    sec = Math.max(0, Math.round(Number(sec) || 0));
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return (h ? h + ':' + String(m).padStart(2, '0') : String(m)) + ':' + String(s).padStart(2, '0');
  }
  const dayKey = (d) => d.toLocaleDateString('en-CA', { timeZone: TZ });
  const hour = (d) => d.toLocaleTimeString(LOC, { timeZone: TZ, hour: L('2-digit', 'numeric'), minute: '2-digit' });
  function when(iso) {
    if (!iso) return '';
    const d = new Date(iso), now = new Date();
    const ago = (now - d) / 1000;
    if (ago < 60) return L('עכשיו', 'now');
    if (ago < 3600) return L('לפני ' + Math.round(ago / 60) + ' דק׳', Math.round(ago / 60) + ' min ago');
    if (dayKey(d) === dayKey(now)) return L('היום ', 'Today ') + hour(d);
    if (dayKey(d) === dayKey(new Date(now - 864e5))) return L('אתמול ', 'Yesterday ') + hour(d);
    return d.toLocaleDateString(LOC, { timeZone: TZ, day: 'numeric', month: L('numeric', 'short') }) + L(' ', ', ') + hour(d);
  }
  function gb(bytes) { return bytes ? (bytes / 1073741824).toFixed(1) + ' GB' : '—'; }
  // how fast, said as a person says it: «מהיר פי 3.4 מזמן אמת» / «איטי פי 11 מזמן אמת»
  function speed(rtf) {
    if (!rtf) return '';
    return rtf >= 1 ? L('מהיר פי ' + rtf.toFixed(1) + ' מזמן אמת', rtf.toFixed(1) + '× faster than real time')
      : L('איטי פי ' + Math.round(1 / rtf) + ' מזמן אמת', Math.round(1 / rtf) + '× slower than real time');
  }
  // what a recording was, for a person: the office's own callers name their pieces by an id — those get a word
  function sourceLabel(src) {
    const n = (src && src.name) || '';
    if (src && src.kind === 'voice-session') return L('הכתבה', 'Dictation');
    if (src && src.kind === 'voice-segment') return L('קטע הכתבה', 'Dictation clip');
    if (src && src.kind === 'learn') return L('למידה: שמיעה חוזרת', 'Learning: second hearing');
    if (/^tg-/.test(n)) return L('הודעה קולית מטלגרם', 'Telegram voice message');
    if (/^rec-/.test(n)) return L('הקלטה', 'Recording');
    if (/^v\d+\.(ogg|oga|opus)$/i.test(n)) return L('הודעה קולית', 'Voice message');
    return n.replace(/\.[A-Za-z0-9]{2,4}$/, '') || L('הקלטה', 'Recording');   // its type is one hover away, with the whole name
  }
  // what a line under it says: the language, and the model only when it is not that language's own
  function hearing(o, res) {
    const code = (res && res.language) || o.language || 'auto';
    const out = [LANGS[code] || code];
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
    if (!r.ok && r.status !== 202) throw Object.assign(new Error(said(r.status, data)), { status: r.status });
    return data;
  }
  // the service's refusals, in words: the ones a person can act on get a sentence of their own
  function said(status, data) {
    if (status === 413) return L('הקובץ ארוך או גדול מהמותר לתמלול אחד', 'The file is longer or larger than one transcription allows');
    if (status === 429) return L('התור מלא כרגע — נסו שוב בעוד כמה דקות', 'The queue is full right now — try again in a few minutes');
    if (status === 400 && data && /audio|file/.test(String(data.detail || ''))) return L('הקובץ לא נקרא כשמע', 'The file could not be read as audio');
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
  let H = null, J = [], C = null, N = null, failedAt = 0, lastOk = 0, timer = 0;
  function active() {
    const q = (H && H.jobs) || {};
    return (q.queue_depth || 0) > 0 || !!q.current || J.some((j) => j.status === 'queued' || j.status === 'processing')
      || !!(C && (C.models || []).some((m) => m.state === 'downloading'));
  }
  async function load() {
    clearTimeout(timer);
    try {
      const [h, j, c, n] = await Promise.all([api('GET', 'speechHealth'), api('GET', 'speechJobs?limit=30'),
        api('GET', 'speechCatalog').catch(() => null), api('GET', 'speechLearn').catch(() => null)]);
      H = h; J = j.jobs || []; C = c || C; N = n || N; lastOk = Date.now(); failedAt = 0;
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
    if (failedAt) { el.dataset.stale = '1'; t.textContent = L('אין תשובה מהשירות — מנסה שוב', 'The service did not answer — trying again'); return; }
    delete el.dataset.stale;
    t.textContent = active() ? L('עובד עכשיו · מתעדכן', 'Working now · updating') : L('עודכן ', 'Updated ') + hour(new Date(lastOk));
  }
  function drawFailed(msg) {
    $('kpis').innerHTML = '';
    $('models').innerHTML = `<div class="pg-empty">${L('לא הצלחנו לקרוא את המודלים', 'The models could not be read')}: ${esc(msg)}</div>`;
    $('jobs').innerHTML = `<div class="pg-empty">${L('לא הצלחנו לקרוא את התמלולים', 'The transcriptions could not be read')}: ${esc(msg)}</div>`;
  }
  function draw() {
    const counts = (H.jobs && H.jobs.counts) || {};
    $('kpis').innerHTML = KPIS.map(([k, name, st]) => {
      const n = counts[k] || 0;
      return `<div class="pg-kpi${n ? '' : ' is-zero'}" data-state="${st}" title="${L('ב־30 הימים האחרונים', 'In the last 30 days')}"><span class="pg-kpi-k">${name}</span><span class="pg-kpi-v num">${n}</span></div>`;
    }).join('');
    drawModels();
    drawLimits();
    drawJobs();
    drawLearn();
    drawCatalog();
  }
  function drawModels() {
    // the models this office holds: the three built in, and a catalogue one once it is on the disk or chosen
    const kept = new Set(['ivrit', 'whisper', 'parakeet']);
    ((C && C.models) || []).forEach((m) => { if (m.runnable && (m.on_disk || (m.roles || []).length || m.state === 'downloading')) kept.add(m.id); });
    const ms = Object.entries(H.models || {}).filter(([k]) => kept.has(k));
    if (!ms.length) { $('models').innerHTML = `<div class="pg-empty">${L('אין מודל מוגדר בשירות', 'No model is set up in the service')}</div>`; return; }
    $('models').innerHTML = ms.map(([key, m]) => {
      const [name, engine] = MODEL[key] || [catName(key) || key, ''];
      const [stName, stCls] = MSTATE[m.state] || [m.state, 'cancelled'];
      const used = m.busy || (m.idle_seconds != null && m.idle_seconds < 60) ? L('עכשיו', 'now')
        : m.idle_seconds == null ? L('לא מאז שהופעל', 'Not since it started') : L('לפני ' + clock(m.idle_seconds), clock(m.idle_seconds) + ' ago');
      const err = plain(m.last_error);
      return `<div class="model" title="${esc(m.repo)} @ ${esc(String(m.revision || '').slice(0, 10))}">
        <div class="model-h"><span class="model-n">${esc(name)}</span>${engine ? `<span class="mono">${esc(engine)}</span>` : ''}
          <span class="pill ${stCls}"${err ? ` title="${esc(err)}"` : ''}>${esc(stName)}</span></div>
        <div class="facts">
          <div class="fact"><span class="fact-k">${L('גודל', 'Size')}</span><span class="fact-v num">${gb(m.bytes)}</span></div>
          <div class="fact"><span class="fact-k">${L('נטען', 'Loaded')}</span><span class="fact-v"><span class="num">${m.loads || 0}</span> ${L('פעמים', m.loads === 1 ? 'time' : 'times')}</span></div>
          <div class="fact"><span class="fact-k">${L('זמן טעינה', 'Load time')}</span><span class="fact-v">${m.load_seconds ? '<span class="num">' + clock(m.load_seconds) + '</span>' : L('עוד לא נטען', 'Not loaded yet')}</span></div>
          <div class="fact"><span class="fact-k">${L('עבד לאחרונה', 'Last worked')}</span><span class="fact-v">${esc(used)}</span></div>
        </div></div>`;
    }).join('');
  }
  function drawLimits() {
    const l = (H.jobs && H.jobs.limits) || {};
    const parts = [];
    if (l.max_duration_seconds) { const h = Math.round(l.max_duration_seconds / 3600); parts.push(L('עד ' + h + ' שעות שמע', 'Up to ' + h + (h === 1 ? ' hour' : ' hours') + ' of audio')); }
    if (l.max_upload_bytes) parts.push(L('קובץ עד ', 'file up to ') + gb(l.max_upload_bytes));
    if (H.jobs && H.jobs.queue_limit) parts.push(L('תור של ', 'queue of ') + H.jobs.queue_limit);
    $('limits').textContent = parts.join(' · ');
  }
  function jobRow(j) {
    const src = j.source || {}, o = j.options || {}, p = j.progress || {};
    const st = j.status;
    let stCell = `<span class="pill ${st}">${esc(STATUS[st] || st)}</span>`;
    if (st === 'processing') {
      const pct = Math.max(2, Math.min(100, Number(p.percent) || 0));
      stCell = `<span class="pill processing">${p.phase === 'diarization' ? L('מזהה דוברים', 'Telling speakers apart') : L('בעבודה', 'In progress') + ' <span class="num">' + Math.round(p.percent || 0) + '%</span>'}</span><span class="bar" style="--p:${pct}%"><i></i></span>`;
    }
    const meta = hearing(o, null);
    if (st === 'error' && j.error) meta.push(ERRORS[j.error.code] || L('נכשל', 'Failed'));
    return `<button class="job" type="button" role="listitem" data-id="${esc(j.id)}" title="${esc(src.kind === 'learn' ? sourceLabel(src) : src.name || '')}">
      <span class="c-n"><span class="job-n">${esc(sourceLabel(src))}</span><span class="job-m">${esc(meta.join(' · '))}</span></span>
      <span class="c-dur num">${src.duration ? clock(src.duration) : '—'}</span>
      <span class="c-model job-m num">${st === 'completed' && j.usage && j.usage.wall_seconds ? clock(j.usage.wall_seconds) : ''}</span>
      <span class="c-st">${stCell}</span>
      <span class="c-when">${esc(when(j.created))}</span>
    </button>`;
  }
  function drawJobs() {
    if (!J.length) {
      $('jobs').innerHTML = `<div class="pg-empty">${L('עוד לא תומלל כאן כלום. גררו קובץ שמע לתמלול חדש, או הקליטו מהמיקרופון.', 'Nothing has been transcribed here yet. Drop an audio file on New transcription, or record from the microphone.')}</div>`;
      return;
    }
    $('jobs').innerHTML = `<div class="job head" role="presentation"><span>${L('הקלטה', 'Recording')}</span><span>${L('אורך', 'Length')}</span><span>${L('זמן עבודה', 'Work time')}</span><span>${L('מצב', 'Status')}</span><span>${L('מתי', 'When')}</span></div>`
      + J.map(jobRow).join('');
  }
  $('jobs').addEventListener('click', (ev) => {
    const b = ev.target.closest('.job[data-id]');
    if (b) go('j/' + encodeURIComponent(b.dataset.id));
  });

  // ── what the small model learns here (DGO-4187): who agreed, how much there is, what each night gave ────────
  const RUNS = { better: [L('השתפר ונבחר', 'Better, now in use'), 'completed'], 'no better': [L('לא השתפר, לא הוחלף', 'No better, not replaced'), 'cancelled'],
    stopped: [L('נעצר לטובת עבודה', 'Stopped to make room for work'), 'queued'], 'goes on': [L('ממשיך בלילה הבא', 'Goes on next night'), 'queued'],
    forgotten: [L('נעצר, אדם ביקש למחוק', 'Stopped, someone asked to delete'), 'cancelled'] };
  const pc = (n) => `<span class="num">${n}%</span>`;
  const count = (n, one, many) => n === 1 ? one : `<span class="num">${n}</span> ${many}`;
  const minutes = (n) => `<span class="num">${n}</span> ${L('דקות', 'min')}`;
  function drawLearn() {
    $('learn').hidden = !N || !N.on;
    if (!N || !N.on) return;
    const card = N.hearing && N.hearing.learned, ready = N.ready || {}, needs = N.needs || {}, people = N.people || [];
    const enough = ready.train >= needs.train && ready.test_words >= needs.test_words;
    $('learn-st').innerHTML = N.doing ? `<span class="pill processing">${esc(plain(N.doing) || L('לומד עכשיו', 'Learning now'))}</span>`
      : card ? `<span class="pill completed">${L('שומע המודל של הלשכה', 'Your DGO’s own model is listening')}</span>`
        : `<span class="pill idle">${people.length ? L('עוד לא הוחלף מודל', 'No model replaced yet') : L('עוד אף אחד לא הסכים', 'Nobody has agreed yet')}</span>`;
    const of = (n) => ` ${L('מתוך', 'of')} <span class="num">${n}</span>`;
    const [from, to] = String(N.hours).split('-');
    const fact = (k, v, t) => `<div class="fact"${t ? ` title="${esc(t)}"` : ''}><span class="fact-k">${k}</span><span class="fact-v">${v}</span></div>`;
    const facts = [
      fact(L('שגיאות במילים', 'Word errors'), card ? `${pc(card.after)} ${L('במקום', 'instead of')} ${pc(card.before)}` : L('עוד לא נמדד', 'Not measured yet'), L('על הקלטות של הלשכה שהמודל לא למד מהן', 'On recordings of this DGO the model did not learn from')),
      fact(L('נאסף ללימוד', 'Collected to learn from'), `${minutes(Math.round(ready.train || 0))}${ready.train < needs.train ? of(needs.train) : ''}`),
      fact(L('נשמר למבחן', 'Kept for the test'), `<span class="num">${ready.test_words || 0}</span> ${L('מילים', 'words')}${ready.test_words < needs.test_words ? of(needs.test_words) : ''}`),
      fact(L('האימון הבא', 'Next training'), N.goes_on ? L('ממשיך מהמקום שבו נעצר', 'Goes on from where it stopped') : enough ? L('כשיצטברו הקלטות חדשות', 'When there are new recordings') : L('כשיהיה מספיק', 'When there is enough'), L(`בלילה, בין ${from} ל־${to}`, `At night, between ${from} and ${to}`)),
    ].join('');
    const rows = people.map((p) => `<div class="lrow"><div><span class="job-n">${esc(p.name)}</span>
        <span class="job-m">${count(p.recordings, L('הקלטה אחת', 'One recording'), L('הקלטות', 'recordings'))} · ${minutes(p.minutes)}</span></div>
        <button class="btn sm danger" type="button" data-learn="forget" data-id="${esc(p.id)}" data-name="${esc(p.name)}" title="${L('מוחק את ההקלטות שנשמרו ואת המודלים שלמדו מהן', 'Deletes the recordings that were kept and the models that learned from them')}">${L('הפסק ומחק', 'Stop and delete')}</button></div>`)
      .concat((N.not_asked || []).map((p) => `<div class="lrow"><div><span class="job-n">${esc(p.name)}</span>
        <span class="job-m">${count(p.recordings, L('שלח הקלטה אחת', 'Sent one recording'), L('הקלטות נשמעו', 'recordings heard'))}, ${L('לא נשמרו', 'not kept')}</span></div>
        <button class="btn sm primary" type="button" data-learn="agree" data-id="${esc(p.id)}" data-name="${esc(p.name)}" title="${L('ההקלטות הבאות יישמרו בלשכה וילמדו את המודל', 'The next recordings will be kept in your DGO and teach the model')}">${L('אישור ללמידה', 'Allow learning')}</button></div>`));
    const runs = (N.runs || []).slice(-5).reverse().map((r) => {
      const [name, cls] = RUNS[r.result] || [L('נכשל', 'Failed'), 'error'], was = r.before;
      return `<div class="lrow"><div><span class="job-n">${esc(when(r.at))}</span>
        <span class="job-m">${was != null ? L(`${pc(was)} שגיאות לפני, ${pc(r.after)} אחרי`, `${pc(was)} errors before, ${pc(r.after)} after`) : L('לא הגיע למדידה', 'Did not reach the measurement')}</span></div><span class="pill ${cls}">${name}</span></div>`;
    });
    $('learn-b').innerHTML = `<div class="facts">${facts}</div>`
      + (rows.length ? `<div class="lrows">${rows.join('')}</div>` : `<div class="pg-empty">${L('מי ששולח הקלטה קולית יופיע כאן, ואפשר יהיה לאשר ללמוד מהקול שלו', 'Anyone who sends a voice recording appears here, and learning from their voice can be allowed')}</div>`)
      + (runs.length ? `<div class="lrows">${runs.join('')}</div>` : '')
      + (N.error ? `<div class="callout" title="${esc(plain(N.error))}">${L('האימון האחרון נעצר בתקלה. הלילה הבא ינסה שוב.', 'The last training stopped on a problem. The next night will try again.')}</div>` : '');
  }
  $('learn-b').addEventListener('click', (ev) => {
    const b = ev.target.closest('button[data-learn]');
    if (!b) return;
    const { id, name } = b.dataset, forget = b.dataset.learn === 'forget';
    const p = ((N && N.people) || []).find((x) => x.id === id) || {};
    const layer = $('layer');
    layer.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="lm-h"><div class="scrim" data-x></div><div class="card">
      <h2 id="lm-h">${forget ? L('להפסיק ללמוד מ־', 'Stop learning from ') : L('ללמוד מהקול של ', 'Learn from the voice of ')}${esc(name)}?</h2>
      <p>${forget ? `${count(p.recordings || 0, L('הקלטה אחת שנשמרה ללמידה תימחק', 'One recording kept for learning will be deleted'), L('הקלטות שנשמרו ללמידה יימחקו', 'recordings kept for learning will be deleted'))}${L(', וגם כל מודל שלמד מהן. אי אפשר לשחזר.', ', and so will every model that learned from them. This cannot be undone.')}`
    : L('רק באישור האדם עצמו. ההקלטות הבאות שלו יישמרו בלשכה הזאת וילמדו את המודל הקטן. הטקסט שלהן, בלי הקול, עובר לבינה מלאכותית לניקוי. אפשר להפסיק ולמחוק בכל רגע.', 'Only with that person’s own consent. Their next recordings will be kept in this DGO and teach the small model. The text, without the voice, goes to AI to be cleaned up. You can stop and delete at any moment.')}</p>
      <div class="foot"><button class="btn sm ${forget ? 'danger' : 'primary'}" type="button" data-ok>${forget ? L('הפסק ומחק', 'Stop and delete') : L('אישור', 'Allow')}</button><button class="btn sm" type="button" data-x>${L('ביטול', 'Cancel')}</button></div></div></div>`;
    const shut = () => { layer.innerHTML = ''; document.removeEventListener('keydown', key); b.focus(); };
    const key = (e) => { if (e.key === 'Escape') shut(); };
    document.addEventListener('keydown', key);
    layer.querySelectorAll('[data-x]').forEach((x) => x.addEventListener('click', shut));
    const ok = layer.querySelector('[data-ok]');
    ok.focus();
    ok.addEventListener('click', async () => {
      busy(ok, forget ? L('מוחק…', 'Deleting…') : L('שומר…', 'Saving…'));
      try {
        N = await api('POST', (forget ? 'speechLearnForget?id=' : 'speechLearnAgree?id=') + encodeURIComponent(id));
        toast(forget ? L('מה שנשמר ללמידה נמחק', 'What was kept for learning is deleted') : L('מעכשיו שמע לומד מ', 'From now on Hear learns from ') + name);
      } catch (e) { toast(e.message); }
      shut();
      drawLearn();
    });
  });

  // ── the catalogue (DGO-4034): every model, its numbers, and the choice of each language's ─────────
  const ROLES = { he: L('עברית', 'Hebrew'), en: L('אנגלית', 'English'), live_he: L('זמן אמת בעברית', 'Hebrew live'), live_en: L('זמן אמת באנגלית', 'English live') };
  const SETS = { d1: L('פודקאסט', 'Podcast'), wa: L('הודעות קוליות', 'Voice messages'), fleurs: 'FLEURS', lb: L('אנגלית', 'English'), dell16: L('נמדד אצלנו', 'Measured here'), card: L('לפי המפתח', 'By its developer') };
  let catFilter = 'he';
  function mb(n) { return n == null ? '' : n >= 1000 ? (n / 1000).toFixed(1) + ' GB' : Math.round(n) + ' MB'; }
  function werLine(m) {
    // the ivrit.ai leaderboard's sets first (the one fair comparison), then the rest; a model's own claim says so
    const ws = (m.wer || []).filter((w) => (catFilter === 'he' || catFilter === 'en') ? w.lang === catFilter : true);
    return ws.map((w) => {
      const label = w.set === 'lb' ? SETS.lb : (SETS[w.set] || w.set) + (w.lang === 'en' && w.set !== 'lb' ? L(' (אנגלית)', ' (English)') : '');
      const claim = w.src === 'card' ? ` title="${L('מדד שפרסם מי שאימן את המודל, על מערך משלו', 'A figure published by whoever trained the model, on their own set')}"` : '';
      return `<span class="wer"${claim}><span class="wer-k">${esc(label)}${w.src === 'card' ? '*' : ''}</span><span class="wer-v num">${w.value}%</span></span>`;
    }).join('');
  }
  function catState(m) {
    if (!m.runnable) return `<span class="pill cancelled">${L('לא רץ אצלנו', 'Does not run here')}</span>`;
    if (m.state === 'downloading') {
      const p = m.progress && m.progress.percent;
      return `<span class="pill processing">${L('בהורדה', 'Downloading')}${p != null ? ' <span class="num">' + Math.round(p) + '%</span>' : ''}</span>`
        + (p != null ? `<span class="bar" style="--p:${Math.max(2, p)}%"><i></i></span>` : '');
    }
    if (m.state === 'error') return `<span class="pill error" title="${esc(plain(m.error))}">${L('ההורדה נכשלה', 'The download failed')}</span>`;
    if (m.loaded) return `<span class="pill processing">${L('בזיכרון', 'In memory')}</span>`;
    if (m.on_disk) return `<span class="pill completed">${L('על הדיסק', 'On disk')}</span>`;
    return `<span class="pill idle">${L('לא הורד', 'Not downloaded')}</span>`;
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
        ? `<span class="chip on">✓ ${(m.roles || []).includes(lang) ? L('נבחר ל', 'In use for ') : L('ברירת המחדל ל', 'The default for ')}${ROLES[lang]}</span>`
        : `<button class="btn xs primary" type="button" data-act="choose" data-role="${lang}" data-id="${esc(m.id)}">${L('בחר ל', 'Use for ')}${ROLES[lang]}</button>`);
      if (m.streaming) {
        const r = 'live_' + lang;
        out.push(roles.includes(r)
          ? `<span class="chip on">✓ ${L('ל', 'For ')}${ROLES[r]}</span>`
          : `<button class="btn xs" type="button" data-act="choose" data-role="${r}" data-id="${esc(m.id)}">${L('ל', 'For ')}${ROLES[r]}</button>`);
      }
    }
    if (!m.on_disk && m.state !== 'downloading') out.push(`<button class="btn xs" type="button" data-act="download" data-id="${esc(m.id)}">${L('הורד', 'Download')}</button>`);
    if (m.on_disk && !m.builtin && !roles.length && !m.loaded) out.push(`<button class="btn xs ghost" type="button" data-act="remove" data-id="${esc(m.id)}">${L('הסר מהדיסק', 'Remove from disk')}</button>`);
    return out.join('');
  }
  function catRow(m) {
    const langs = (m.languages || []).map((l) => `<span class="chip">${esc(LANGS[l] || l)}</span>`).join('');
    const sp = m.speed && m.speed.x_realtime ? `<span class="fact-v">${esc(speed(m.speed.x_realtime))}${m.speed.where === 'dell16' ? L(' · נמדד אצלנו', ' · measured here') : ''}</span>` : '';
    const by = own(m, 'by'), licence = own(m, 'licence'), why = own(m, 'not_here');
    return `<div class="cm${m.runnable ? '' : ' off'}${(m.roles || []).length ? ' picked' : ''}" role="listitem" title="${esc(m.repo || '')}">
      <div class="cm-h"><span class="cm-n">${esc(own(m, 'name'))}</span>${m.streaming ? `<span class="chip live">${L('זורם', 'Streaming')}</span>` : ''}${langs}
        <span class="cm-st">${catState(m)}</span></div>
      <div class="cm-m"><span>${esc(by)}</span>${m.size_mb ? `<span class="num">${mb(m.size_mb)}</span>` : ''}${m.params_m ? `<span><span class="num">${m.params_m}</span>M ${L('פרמטרים', 'parameters')}</span>` : ''}${licence ? `<span>${esc(licence)}</span>` : ''}</div>
      ${(m.wer || []).length ? `<div class="cm-w">${werLine(m)}</div>` : ''}
      ${sp ? `<div class="cm-s">${sp}</div>` : ''}
      <p class="cm-v">${esc(own(m, 'verdict'))}</p>
      ${why ? `<p class="cm-why">${esc(why)}</p>` : ''}
      ${m.runnable ? `<div class="cm-a">${catActions(m)}</div>` : ''}
    </div>`;
  }
  function drawCatalog() {
    if (!C) { $('cat').innerHTML = `<div class="pg-empty">${L('המאגר לא נטען', 'The catalog did not load')}</div>`; return; }
    const ch = C.chosen || {};
    // what hears each role now: the model chosen, else the service's own rule (Hebrew ivrit, English parakeet) — by
    // the model's own name, never the language's (MODEL says «עברית» for ivrit: right in a job row, not here)
    const eff = (r) => ch[r] || ({ he: 'ivrit', en: 'parakeet' })[r] || '';
    $('chosen').innerHTML = (C.roles || []).map((r) => `<span class="ch"><span class="ch-k">${esc(ROLES[r] || r)}</span>`
      + `<span class="ch-v">${esc(eff(r) ? (catName(eff(r)) || modelName(eff(r))) : L('לא נבחר', 'None'))}</span></span>`).join('');
    $('cat-upd').textContent = C.disk_free_mb != null ? L('פנוי בדיסק ' + mb(C.disk_free_mb), mb(C.disk_free_mb) + ' free on disk') : '';
    const ms = (C.models || []).filter((m) => catFilter === 'all' || (catFilter === 'live' ? m.streaming : (m.languages || []).includes(catFilter)));
    $('cat').innerHTML = ms.length ? ms.map(catRow).join('') : `<div class="pg-empty">${L('אין מודלים בסינון הזה', 'No models match this filter')}</div>`;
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
    busy(b, act === 'remove' ? L('מסיר…', 'Removing…') : act === 'download' ? L('מתחיל…', 'Starting…') : L('בוחר…', 'Choosing…'));
    try {
      await api('POST', path);
      const m = (C.models || []).find((x) => x.id === id) || {}, role = ROLES[b.dataset.role], name = own(m, 'name');
      toast(act === 'choose' ? (m.on_disk ? L('מעכשיו ' + role + ' ב־' + name, 'From now on ' + role + ' uses ' + name)
        : L('מוריד את ' + name + ' — כשיסיים, ' + role + ' תעבור אליו', 'Downloading ' + name + ' — when it finishes, ' + role + ' moves to it'))
        : act === 'download' ? L('ההורדה התחילה', 'The download started') : L('הוסר מהדיסק', 'Removed from disk'));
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
    $('drop-t').textContent = chosen ? chosen.name : L('גררו לכאן קובץ שמע או וידאו, או לחצו לבחירה', 'Drop an audio or video file here, or click to choose one');
    $('drop-s').innerHTML = chosen ? '<span class="num">' + (chosen.size / 1048576).toFixed(1) + ' MB</span> · ' + L('לחצו «תמלל»', 'press Transcribe')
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
    busy(btn, L('שולח…', 'Sending…'));
    return new Promise((resolve) => {
      const x = new XMLHttpRequest();
      x.open('POST', ROOT + q);
      x.withCredentials = true;
      x.setRequestHeader('accept', 'application/json');
      x.upload.onprogress = (e) => { if (e.lengthComputable) busy(btn, L('שולח… ', 'Sending… ') + Math.round(100 * e.loaded / e.total) + '%'); };
      x.onload = () => {
        let data = {};
        try { data = JSON.parse(x.responseText || '{}'); } catch (e) { data = {}; }
        busy(btn, null);
        if (x.status === 202 || x.status === 200) {
          toast(data.position ? L('נשלח לתמלול — מקום ' + data.position + ' בתור', 'Sent — number ' + data.position + ' in the queue') : L('נשלח לתמלול', 'Sent to be transcribed'));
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
      + (!liveLines.length && !livePartial ? `<p class="part">${liveSid ? L('מקשיב…', 'Listening…') : L('לא נשמעו מילים', 'No words were heard')}</p>` : '');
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
    $('draft-t').textContent = L('טיוטה חיה', 'Live draft'); $('draft-m').textContent = modelName(r.model);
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
    $('draft-t').textContent = L('טיוטה — הנוסח המדויק בדרך', 'Draft — the accurate text is on its way');
    drawDraft();
  }
  const canRecord = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
  if (!canRecord) {
    $('rec').disabled = true;
    // the runtime rewrites the attribute it translates once the page is loaded: this title is no longer its to write
    ['data-lang-attr', 'data-lang-he', 'data-lang-en'].forEach((a) => $('rec').removeAttribute(a));
    $('rec').title = L('הדפדפן הזה לא מאפשר הקלטה כאן (צריך חיבור מאובטח)', 'This browser does not allow recording here (a secure connection is needed)');
  }
  $('rec').addEventListener('click', async () => {
    if (rec) { if (rec.state === 'recording') rec.stop(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) {
      toast(L('אין גישה למיקרופון — אשרו אותה בדפדפן ונסו שוב', 'No access to the microphone — allow it in the browser and try again')); return;
    }
    if (rec) { stream.getTracks().forEach((t) => t.stop()); return; }   // a second press while the browser asked
    const chunks = [];
    rec = new MediaRecorder(stream);
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onstop = async () => {
      clearInterval(recTick);
      $('rec').classList.remove('rec-on'); $('rec-t').textContent = L('הקלטה', 'Record');
      // this recording's own sound and type, before anything waits: a new recording may begin meanwhile
      const type = rec.mimeType || 'audio/webm';
      rec = null;
      stream.getTracks().forEach((t) => t.stop());
      const ext = /ogg/.test(type) ? 'ogg' : /mp4/.test(type) ? 'm4a' : 'webm';
      const stamp = new Date().toLocaleString(LOC, { timeZone: TZ, day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).replace(/[^\d]+/g, '-');
      const f = new File(chunks, L('הקלטה-', 'recording-') + stamp + '.' + ext, { type });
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
    const stopWord = L('עצור ושלח · ', 'Stop and send · ');
    $('rec-t').textContent = stopWord + '0:00';
    recTick = setInterval(() => { $('rec-t').textContent = stopWord + clock((Date.now() - recStart) / 1000); }, 500);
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
      drawer(id, L('תמלול', 'Transcription'), '', `<div class="callout">${esc(e.status === 404 ? L('התמלול הזה לא נמצא — תמלולים נשמרים 30 יום', 'This transcription was not found — transcriptions are kept for 30 days') : e.message)}</div>`, '');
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
          <button class="x" type="button" data-close title="${L('סגור (Esc)', 'Close (Esc)')}" aria-label="${L('סגור', 'Close')}">×</button></div>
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
      return `<span class="spk s${((n - 1) % 4) + 1}">${L('דובר', 'Speaker')} ${n}</span>`;
    };
  }
  function drawJob(j) {
    const src = j.source || {}, o = j.options || {}, u = j.usage || {}, p = j.progress || {}, res = j.result || null;
    const meta = [src.duration ? clock(src.duration) + L(' דק׳', ' min') : ''].concat(hearing(o, res), [when(j.created)]).filter(Boolean).join(' · ');
    const facts = [
      [L('מצב', 'Status'), `<span class="pill ${j.status}">${esc(STATUS[j.status] || j.status)}</span>`],
      [L('אורך השמע', 'Audio length'), `<span class="num">${src.duration ? clock(src.duration) : '—'}</span>`],
      [L('זמן עבודה', 'Work time'), u.wall_seconds ? `<span class="num">${clock(u.wall_seconds)}</span>`
        : j.status === 'processing' && j.started ? `<span class="num">${clock((Date.now() - new Date(j.started)) / 1000)}</span>` : L('עוד לא התחיל', 'Not started yet')],
      [L('מהירות', 'Speed'), esc(speed(u.rtf) || (j.status === 'completed' || j.status === 'processing' || j.status === 'queued' ? L('תחושב בסוף', 'Worked out at the end') : L('לא נמדדה', 'Not measured')))],
    ];
    const outOf = L(' מתוך ', ' of ');
    let body = `<div class="facts">${facts.map(([k, v]) => `<div class="fact"><span class="fact-k">${k}</span><span class="fact-v">${v}</span></div>`).join('')}</div>`;
    if (j.status === 'error') {
      body += `<div class="callout" title="${esc(j.error ? j.error.code + ': ' + plain(j.error.message) : '')}">${esc((j.error && ERRORS[j.error.code]) || L('התמלול נכשל', 'The transcription failed'))}</div>`;
    } else if (j.status === 'queued') {
      body += `<div class="callout info">${L('ממתין בתור. המודל עובד על תמלול אחד בכל פעם; זה יתחיל כשיגיע תורו.', 'Waiting in the queue. The model works on one transcription at a time; this one starts when its turn comes.')}</div>`;
    } else if (j.status === 'processing') {
      const pct = Math.round(p.percent || 0);
      body += `<div class="callout info">${p.phase === 'diarization' ? L('המילים מוכנות; עכשיו מזהה מי דיבר.', 'The words are ready; now telling who spoke.') : `${L('עובד', 'Working')}: <span class="num">${pct}%</span> — <span class="num">${clock(p.processed_seconds || 0)}</span>${outOf}<span class="num">${clock(p.audio_seconds || src.duration || 0)}</span>`}</div>
        <div class="bar" style="--p:${Math.max(2, pct)}%"><i></i></div>`;
    } else if (j.status === 'cancelled') {
      body += `<div class="callout info">${L('התמלול בוטל.', 'The transcription was cancelled.')}</div>`;
    }
    if (res) {
      const segs = res.segments || [];
      const spk = speakerOf(res);
      // what was said keeps its own direction, whatever the screen's language is
      body += segs.length
        ? `<div class="segs">${segs.map((s) => `<div class="seg"><span class="seg-t num">${clock(s.start)}</span><span class="seg-x">${spk(s)}<bdi>${esc(s.text)}</bdi></span></div>`).join('')}</div>`
        : `<div class="pg-empty">${L('לא נשמע דיבור בהקלטה הזאת.', 'No speech was heard in this recording.')}</div>`;
    }
    const base = (src.name || j.id).replace(/\.[^.]+$/, '');
    const dl = (fmt, label, ext) => `<a class="btn sm" href="${ROOT}transcriptionResult?id=${encodeURIComponent(j.id)}&amp;format=${fmt}" download="${esc(base)}.${ext}" title="${L('הורדה כקובץ ' + label, 'Download as ' + label)}">${label}</a>`;
    let foot = '';
    if (j.status === 'completed') {
      foot = `<button class="btn sm primary" type="button" id="copy" title="${L('מעתיק את כל הטקסט', 'Copies all of the text')}">${L('העתק טקסט', 'Copy text')}</button>`
        + dl('txt', L('טקסט', 'Text'), 'txt') + dl('docx', L('קובץ Word', 'Word'), 'docx') + dl('srt', L('כתוביות SRT', 'SRT captions'), 'srt') + dl('vtt', L('כתוביות VTT', 'VTT captions'), 'vtt');
    }
    if (j.status === 'queued' || j.status === 'processing') {
      foot += `<button class="btn sm danger end" type="button" id="cancel" title="${L('עוצר את התמלול; מה שתומלל עד עכשיו לא יישמר', 'Stops the transcription; what was transcribed so far is not kept')}">${L('בטל תמלול', 'Cancel transcription')}</button>`;
    }
    drawer(j.id, sourceLabel(src), meta, body, foot);
    const copy = $('copy');
    if (copy) copy.addEventListener('click', async () => {
      const text = (res && res.text) || '';
      try { await navigator.clipboard.writeText(text); toast(L('הטקסט הועתק', 'The text was copied')); } catch (e) { toast(L('ההעתקה נחסמה בדפדפן — סמנו את הטקסט והעתיקו', 'The browser blocked the copy — select the text and copy it')); }
    });
    const cancel = $('cancel');
    if (cancel) cancel.addEventListener('click', () => confirmCancel(j));
  }
  // a cancel says what it stops before it stops it, and only says «בוטל» when the service says so
  function confirmCancel(j) {
    const p = j.progress || {}, src = j.source || {};
    const done = `<span class="num">${clock(p.processed_seconds || 0)}</span>`, all = `<span class="num">${clock(p.audio_seconds || src.duration || 0)}</span>`;
    const fact = j.status === 'processing'
      ? L(`תומללו ${done} מתוך ${all}; הטקסט הזה לא יישמר.`, `${done} of ${all} transcribed; that text will not be kept.`)
      : L('התמלול עוד לא התחיל; הוא יוצא מהתור.', 'The transcription has not started; it leaves the queue.');
    const m = document.createElement('div');
    m.className = 'modal';
    m.innerHTML = `<div class="scrim"></div><div class="card" role="alertdialog" aria-modal="true" aria-labelledby="m-t">
      <h2 id="m-t">${L('לבטל את התמלול?', 'Cancel the transcription?')}</h2><p>${esc(sourceLabel(src))} · ${fact}</p>
      <div class="foot"><button class="btn sm danger" type="button" id="m-yes">${L('בטל תמלול', 'Cancel transcription')}</button>
      <button class="btn sm" type="button" id="m-no">${L('השאר', 'Keep it')}</button></div></div>`;
    $('layer').appendChild(m);
    $('m-no').focus();
    m.querySelector('.scrim').addEventListener('click', () => m.remove());
    $('m-no').addEventListener('click', () => m.remove());
    $('m-yes').addEventListener('click', async () => {
      busy($('m-yes'), L('מבטל…', 'Cancelling…'));
      try {
        const r = await api('POST', 'transcriptionCancel?id=' + encodeURIComponent(j.id));
        m.remove();
        toast(r.status === 'cancelled' ? L('התמלול בוטל', 'The transcription was cancelled') : L('הבקשה נשלחה — הוא ייעצר בסוף הקטע הנוכחי', 'Asked — it stops at the end of the current part'));
        load(); openJob(j.id);
      } catch (e) { busy($('m-yes'), null); toast(e.message); }
    });
  }

  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
  route();
  load();
})();
