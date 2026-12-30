/* «ראייה» — the screen (DGO-3810): choose a document, its text comes when it is read; search it, copy it, ask it.
 * Everything comes from the service's own routes (/read, /job, /find, /jobs, /health, /documentImage, /documentOcrDraw). */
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
  const ROOT = window.VISION_ROOT || '/';
  const $ = (id) => document.getElementById(id);
  const L = window.L || ((he) => he);
  const MOST = 50 * 1024 * 1024;
  const STATUS = { reading: [L('נקרא עכשיו', 'Reading'), 'now'], done: [L('נקרא', 'Read'), ''],
    cancelled: [L('נעצר', 'Stopped'), 'cut'], failed: [L('נכשל', 'Failed'), 'bad'] };
  const secs = (ms) => { const s = Math.round((ms || 0) / 1000); return s < 60 ? s + L(' שנ׳', ' s') : Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0') + L(' דק׳', ' min'); };

  let up = null, job = null, shown = null, turn = 0;

  async function ask(path, init) {
    const r = await fetch(ROOT + path, { credentials: 'same-origin', headers: { accept: 'application/json' }, ...init }).catch(binaNoAnswer);
    const doc = await r.json().catch(() => null);
    if (!r.ok || !doc) throw Object.assign(new Error('refused'), { status: r.status });
    return doc;
  }

  // ── is it there, what was read ──────────────────────────────────────────────────────────────────
  function look() {
    $('off').hidden = up !== false;
    $('live').dataset.stale = up === false ? '1' : '0';
    const says = up === null ? ['טוען…', 'Loading…'] : !up ? ['לא עונה', 'Not answering'] : job ? ['קורא', 'Reading'] : ['מוכן', 'Ready'];
    $('live-t').dataset.langHe = says[0];
    $('live-t').dataset.langEn = says[1];
    $('live-t').textContent = L(says[0], says[1]);
    $('drop').classList.toggle('busy', !!job);
    $('file').disabled = !!job;
    $('work').hidden = !job;
  }

  async function refresh() {
    try {
      const [health, jobs] = await Promise.all([ask('health'), ask('jobs')]);
      up = health.engine === 'up';
      rows(jobs.jobs);
    } catch (e) { up = false; }
    look();
  }

  function rows(jobs) {
    const list = jobs.slice(0, 8).map((j) => {
      const row = document.createElement('div'), at = new Date(j.at * 1000), [word, look_] = STATUS[j.status] || [j.status, 'cut'];
      const today = at.toDateString() === new Date().toDateString();
      row.className = 'row';
      row.innerHTML = '<div><b></b><small></small></div><span class="pill"></span><small class="num"></small>';
      row.querySelector('b').textContent = j.kind === 'pdf' ? L('מסמך PDF', 'PDF document') : L('תמונה', 'Picture');
      row.querySelector('div small').textContent = (j.words === null ? '' : j.words.toLocaleString('en') + ' ' + L('מילים', 'words') + ' · ') + secs(j.ms);
      row.querySelector('.pill').textContent = word;
      if (look_) row.querySelector('.pill').classList.add(look_);
      row.lastElementChild.textContent = at.toLocaleString(L('he-IL', 'en-GB'), today ? { hour: '2-digit', minute: '2-digit' }
        : { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' });
      return row;
    });
    if (!list.length) {
      const none = document.createElement('div');
      none.className = 'none';
      none.textContent = L('עוד לא נקרא כאן כלום.', 'Nothing was read here yet.');
      list.push(none);
    }
    $('rows').replaceChildren(...list);
  }

  // ── one document ────────────────────────────────────────────────────────────────────────────────
  function bad(words) { $('bad').textContent = words || ''; $('bad').hidden = !words; }

  const WHY = {
    timeout: () => L('הקריאה ארכה יותר מדי ונעצרה. צילום קטן או חד יותר נקרא מהר יותר.', 'It took too long and was stopped. A smaller or sharper picture is read faster.'),
    busy: () => L('המנוע עמוס במסמכים אחרים. כדאי לנסות שוב בעוד כמה דקות.', 'The engine is busy with other documents. Try again in a few minutes.'),
  };
  const refused = (status) => status === 413 ? L('הקובץ גדול מ־50MB', 'The file is over 50 MB')
    : status === 415 ? L('זה לא PDF ולא תמונה שאפשר לקרוא', 'This is not a PDF or a picture that can be read')
    : status === 429 ? L('נקראים כבר שלושה מסמכים. כדאי לנסות שוב בעוד רגע.', 'Three documents are being read already. Try again in a moment.')
    : binaSaid(status);

  // the engine reads PDF, PNG and JPEG; any other picture this browser can open (WebP, HEIC on an iPhone) goes as a JPEG
  async function readable(file) {
    if (!file.type.startsWith('image/') || /^image\/(png|jpeg)$/.test(file.type)) return file;
    let pic;
    try { pic = await createImageBitmap(file); } catch (e) { throw { status: 415 }; }
    const c = document.createElement('canvas'), g = c.getContext('2d');
    c.width = pic.width; c.height = pic.height;
    g.fillStyle = 'white';                            // what is see-through would come out black in a JPEG
    g.fillRect(0, 0, c.width, c.height);
    g.drawImage(pic, 0, 0);
    const out = await new Promise((done) => c.toBlob(done, 'image/jpeg', 0.95));
    if (!out) throw { status: 415 };
    return out;
  }

  async function read(file) {
    if (!file || job) return;
    if (file.size > MOST) return bad(refused(413));
    const mine = ++turn;
    bad('');
    job = { id: null };
    $('work-t').textContent = L('הקובץ נשלח…', 'Sending the file…');
    look();
    let last = null, lost = 0;
    try {
      const body = await readable(file);
      if (mine !== turn) return;
      last = await ask('read', { method: 'POST', body, headers: { 'Content-Type': 'application/octet-stream' } });
      if (mine !== turn) { ask('cancel?id=' + last.id, { method: 'POST' }).catch(() => {}); return; }      // stopped while it was sent
      job = last;
      while (last.status === 'reading') {
        $('work-t').textContent = L('קורא את המסמך… ', 'Reading the document… ') + secs(last.ms)
          + (last.ms > 40000 ? L(' · סריקה יכולה לקחת כמה דקות', ' · a scan can take a few minutes') : '');
        await new Promise((go) => setTimeout(go, 1500));
        if (mine !== turn) return;
        // one lost answer (a phone that slept, a network that blinked) does not lose the reading
        last = await ask('job?id=' + last.id).then((got) => { lost = 0; return got; }, (e) => {
          if ([401, 403, 404].includes(e.status) || ++lost > 20) throw e;
          return last;
        });
        if (mine !== turn) return;
      }
      if (last.status === 'done') show(last);
      else if (last.status === 'failed') bad((WHY[last.error] || (() => L('המסמך לא נקרא. כדאי לנסות שוב.', 'The document was not read. Try again.')))());
    } catch (e) { if (mine === turn) bad(refused(e.status)); } finally {
      if (mine === turn) { job = null; $('file').value = ''; refresh(); }
    }
  }

  function show(doc) {
    shown = doc;
    $('out').hidden = false;
    $('about').textContent = doc.words.toLocaleString('en') + ' ' + L('מילים', 'words') + ' · ' + secs(doc.ms);
    $('q').value = $('after').value = $('found').textContent = '';
    $('marks').checked = false;
    paint();
    page();
    $('out').scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth' });
  }

  function page() {
    $('img').hidden = false;
    $('page').hidden = !shown.file_id;
    if (shown.file_id) $('img').src = ROOT + ($('marks').checked ? 'documentOcrDraw' : 'documentImage') + '?file_id=' + shown.file_id;
  }

  // the text, with what is searched for marked in it; text nodes only, never markup
  function paint() {
    const all = shown.text, q = $('q').value.trim().toLowerCase(), box = $('text');
    $('hits').textContent = '';
    if (!all) { box.textContent = L('לא נמצא טקסט בקובץ הזה.', 'No text was found in this file.'); return; }
    if (!q) { box.textContent = all; return; }
    const low = all.toLowerCase(), parts = [];
    let at = 0, n = 0;
    // a letter whose lower case is longer would move every place after it: then the text is shown unmarked
    for (let i = low.length === all.length ? low.indexOf(q) : -1; i >= 0 && n < 2000; i = low.indexOf(q, at)) {
      const m = document.createElement('mark');
      m.textContent = all.slice(i, i + q.length);
      parts.push(all.slice(at, i), m);
      at = i + q.length;
      n += 1;
    }
    box.replaceChildren(...parts, all.slice(at));
    $('hits').textContent = String(n);
    box.querySelector('mark')?.scrollIntoView({ block: 'nearest' });
  }

  async function copy() {
    let ok = true;
    try { await navigator.clipboard.writeText(shown.text); } catch (e) {
      const all = document.createRange();            // a frame with no clipboard: selected, and copied the old way
      all.selectNodeContents($('text'));
      getSelection().removeAllRanges();
      getSelection().addRange(all);
      ok = document.execCommand('copy');
    }
    $('copy').textContent = ok ? L('הועתק', 'Copied') : L('הטקסט מסומן', 'The text is selected');
    setTimeout(() => { $('copy').textContent = L('העתקה', 'Copy'); }, 1800);
  }

  function save() {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([shown.text], { type: 'text/plain;charset=utf-8' }));
    a.download = L('ראייה', 'vision') + '.txt';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }

  async function find(ev) {
    ev.preventDefault();
    const after = $('after').value.trim(), out = $('found'), of = shown;
    if (!after || !shown?.file_id) return;
    $('find').disabled = true;
    out.className = 'none';
    out.textContent = L('מחפש…', 'Looking…');
    try {
      const { value } = (await ask('find', { method: 'POST', body: JSON.stringify({ file_id: shown.file_id, after }) }));
      if (of !== shown) return;                       // another document is on the screen by now
      out.className = value ? '' : 'none';
      out.textContent = value ? (typeof value === 'string' ? value : JSON.stringify(value)) : L('לא נמצא ערך אחרי המילים האלה.', 'Nothing was found after these words.');
    } catch (e) { if (of === shown) out.textContent = binaSaid(e.status); } finally { $('find').disabled = false; }
  }

  $('file').addEventListener('change', (e) => read(e.target.files[0]));
  $('stop').addEventListener('click', () => {
    const id = job && job.id;
    turn += 1;
    job = null;
    $('file').value = '';
    look();
    if (id) ask('cancel?id=' + id, { method: 'POST' }).catch(() => {}).finally(refresh);
  });
  for (const ev of ['dragover', 'dragleave', 'drop']) $('drop').addEventListener(ev, (e) => {
    e.preventDefault();
    $('drop').classList.toggle('over', ev === 'dragover');
    if (ev === 'drop') read(e.dataTransfer.files[0]);
  });
  document.addEventListener('paste', (e) => { if (e.clipboardData?.files.length) read(e.clipboardData.files[0]); });
  $('q').addEventListener('input', paint);
  $('copy').addEventListener('click', copy);
  $('save').addEventListener('click', save);
  $('marks').addEventListener('change', page);
  $('img').addEventListener('error', () => {
    if (!$('marks').checked) { $('page').hidden = true; return; }
    $('marks').checked = false;                       // the marked page failed: the clean one is still there
    page();
  });
  $('ask').addEventListener('submit', find);

  refresh();
  setInterval(() => { if (!document.hidden) refresh(); }, 15000);
})();
