/* «קול» — the screen (DGO-3809): write, choose who speaks, hear it from its first sentence, take the file.
 * Everything comes from the service's own routes (/say, /voices, /jobs, /health); the audio lives in this page only. */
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
  const ROOT = window.VOICE_ROOT || '/';
  const $ = (id) => document.getElementById(id);
  const L = window.L || ((he) => he);
  const EN = L('he', 'en') === 'en';
  const RATE = 44100, AHEAD = 2, HEADER = 44;     // the service's sample rate; pieces scheduled ahead; a WAV's header

  const icon = (d) => `<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="${d}"/></svg>`;
  const PLAY = icon('M7 4l13 8-13 8z'), PAUSE = icon('M6 4h4v16H6zM14 4h4v16h-4z');
  const STATUS = { speaking: [L('מדבר', 'Speaking'), 'now'], done: [L('הושלם', 'Done'), ''],
    cancelled: [L('נעצר', 'Stopped'), 'cut'], failed: [L('נכשל', 'Failed'), 'bad'] };
  const clock = (s) => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');

  let voices = [], up = null, engine = '', ctx = null, run = null;

  // ── the service: is it there, who speaks, what was said ─────────────────────────────────────────
  async function get(path) {
    const r = await fetch(ROOT + path, { credentials: 'same-origin', headers: { accept: 'application/json' } });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }

  function look() {
    $('count').textContent = $('text').value.length.toLocaleString('en');
    $('go').disabled = up === false || !voices.length || !$('text').value.trim();
    $('off').hidden = up !== false;
    $('live').dataset.stale = up === false ? '1' : '0';
    // one element, one language at a time: the runtime re-reads these when the language is switched
    const says = up === null ? ['טוען…', 'Loading…'] : !up ? ['לא עונה', 'Not answering']
      : { ready: ['מוכן', 'Ready'], loading: ['הקול עולה', 'Starting up'], error: ['תקלה במנוע', 'Engine problem'] }[engine] || ['במנוחה', 'Resting'];
    $('live-t').dataset.langHe = says[0];
    $('live-t').dataset.langEn = says[1];
    $('live-t').textContent = L(says[0], says[1]);
    document.querySelectorAll('[data-try]').forEach((b) => { b.disabled = up === false; });
  }

  async function refresh() {
    try {
      const [health, jobs, who] = await Promise.all([get('health'), get('jobs'), voices.length ? null : get('voices')]);
      up = true;
      engine = health.state;
      if (who) people(who);
      rows(jobs.jobs);
    } catch (e) { up = false; }
    look();
  }

  function people(doc) {
    voices = doc.voices;
    // who speaks is in the address, so a link opens on the voice that was chosen
    const asked = new URL(location.href).searchParams.get('voice'), chosen = voices.some((v) => v.id === asked) ? asked : doc.default;
    $('voices').replaceChildren(...voices.map((v) => {
      const name = EN ? v.name.en : v.name.he, row = document.createElement('label');
      row.className = 'voice';
      row.innerHTML = `<input type="radio" name="v"><span><b></b></span><button class="round" type="button">${PLAY}</button>`;
      const radio = row.querySelector('input'), sample = row.querySelector('button');
      radio.value = v.id;
      radio.checked = v.id === chosen;
      row.querySelector('b').textContent = name;
      if (v.id === doc.default) {
        const usual = document.createElement('small');
        usual.textContent = L('ברירת המחדל', 'Default');
        row.querySelector('span').append(usual);
      }
      sample.dataset.try = v.id;
      sample.title = L('שמיעת דוגמה של ' + name, 'Hear a sample of ' + name);
      sample.setAttribute('aria-label', sample.title);
      return row;
    }));
  }

  function rows(jobs) {
    const list = jobs.slice(0, 8).map((j) => {
      const row = document.createElement('div'), at = new Date(j.at * 1000), v = voices.find((x) => x.id === j.voice);
      const today = at.toDateString() === new Date().toDateString(), [word, look_] = STATUS[j.status] || [j.status, 'cut'];
      row.className = 'row';
      row.innerHTML = '<div><b></b><small></small></div><span class="pill"></span><small class="num"></small>';
      row.querySelector('b').textContent = v ? (EN ? v.name.en : v.name.he) : j.voice;
      row.querySelector('div small').textContent = `${j.characters.toLocaleString('en')} ${L('תווים', 'characters')} · ${clock(j.audio_seconds)}`;
      row.querySelector('.pill').textContent = word;
      if (look_) row.querySelector('.pill').classList.add(look_);
      row.lastElementChild.textContent = at.toLocaleString(L('he-IL', 'en-GB'), today ? { hour: '2-digit', minute: '2-digit' }
        : { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' });
      return row;
    });
    if (!list.length) {
      const none = document.createElement('div');
      none.className = 'none';
      none.textContent = L('עוד לא נאמר כאן כלום.', 'Nothing was said here yet.');
      list.push(none);
    }
    $('rows').replaceChildren(...list);
  }

  // ── one answer: its pieces arrive while the first is already heard ──────────────────────────────
  function button(playing) {
    $('pause').innerHTML = playing ? PAUSE : PLAY;
    $('pause').title = playing ? L('השהה', 'Pause') : run && run.finished ? L('השמע שוב', 'Play again') : L('המשך', 'Resume');
    $('pause').setAttribute('aria-label', $('pause').title);
  }

  function waiting(words) {
    const w = document.createElement('span');
    w.className = 'wait';
    w.textContent = words;
    $('words').replaceChildren(w);
  }

  function bad(words) {
    $('bad').textContent = words || '';
    $('bad').hidden = !words;
  }

  /** What is speaking stops: its sound, its drawing, and — when it is still being made — its making. */
  function stop() {
    if (!run) return;
    const r = run;
    run = null;
    cancelAnimationFrame(r.frame);
    r.sources.forEach((s) => { s.onended = null; s.stop(); });
    if (!r.whole) {
      r.request.abort();
      // through a proxy a closed connection may be noticed late: the job is stopped by its name too
      fetch(ROOT + 'cancel?id=' + r.id, { method: 'POST', credentials: 'same-origin' }).catch(() => {});
    }
  }

  function add(r, piece) {
    const bytes = Uint8Array.from(atob(piece.wav), (c) => c.charCodeAt(0)).subarray(HEADER);
    const p = { pcm: bytes, seconds: bytes.length / 2 / RATE, from: r.seconds, marks: [], at: null };
    r.seconds += p.seconds;
    if (!r.pieces.length) $('words').replaceChildren();
    // a word's place in its sentence is its share of the letters: near enough for the eye to follow
    const words = piece.text.trim().split(/\s+/), all = words.reduce((n, w) => n + w.length + 1, 0);
    let sofar = 0;
    for (const w of words) {
      const i = document.createElement('i');
      i.textContent = w;
      $('words').append(i, ' ');
      p.marks.push([p.from + p.seconds * sofar / all, i]);
      sofar += w.length + 1;
    }
    r.pieces.push(p);
    pump(r);
  }

  /** The next pieces go to the speaker, two ahead at the most: a long text never sits in memory twice. */
  function pump(r) {
    while (run === r && r.next < r.pieces.length && r.sources.size < AHEAD) {
      const p = r.pieces[r.next++], view = new DataView(p.pcm.buffer, p.pcm.byteOffset, p.pcm.byteLength);
      const buffer = ctx.createBuffer(1, Math.max(1, p.pcm.length >> 1), RATE), out = buffer.getChannelData(0);
      for (let i = 0; i < p.pcm.length >> 1; i++) out[i] = view.getInt16(i * 2, true) / 32768;
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(ctx.destination);
      p.at = Math.max(ctx.currentTime + 0.03, r.until);
      r.until = p.at + p.seconds;
      source.start(p.at);
      r.sources.add(source);
      source.onended = () => { r.sources.delete(source); pump(r); finish(r); };
    }
  }

  function finish(r) {
    if (run !== r || !r.whole || r.sources.size || r.next < r.pieces.length) return;
    r.finished = true;
    draw(r);
    button(false);
  }

  function draw(r) {
    if (run !== r) return;
    let at = r.finished ? r.seconds : 0;
    if (!r.finished) {
      for (const p of r.pieces) if (p.at !== null && ctx.currentTime >= p.at) at = p.from + Math.min(p.seconds, ctx.currentTime - p.at);
      r.frame = requestAnimationFrame(() => draw(r));
    }
    let on = null;
    for (const p of r.pieces) for (const [from, i] of p.marks) {
      const heard = r.finished || from <= at;
      if (heard && !r.finished && at > 0) on = i;
      if (i.className !== (heard ? 'was' : '')) i.className = heard ? 'was' : '';
    }
    if (on) {
      on.className = 'on';
      if (on !== r.on) {
        r.on = on;
        const box = $('words'), a = on.getBoundingClientRect(), b = box.getBoundingClientRect();
        if (a.bottom > b.bottom || a.top < b.top) box.scrollTop += a.top - b.top - 40;
      }
    }
    $('bar').style.width = (r.seconds ? Math.min(100, at / r.seconds * 100) : 0) + '%';
    $('time').textContent = r.whole ? clock(at) + ' / ' + clock(r.seconds) : clock(at);
  }

  function begin(r) {
    run = r;
    bad('');
    $('player').hidden = false;
    $('bar').style.width = '0';
    $('time').textContent = '0:00';
    button(true);
    ctx.resume();
    draw(r);
  }

  /** The device's sound. When it fails nothing more is heard from it: that is said, and the next press opens another. */
  function sound() {
    const c = new (window.AudioContext || window.webkitAudioContext)();
    c.onerror = () => {
      if (ctx !== c) return;
      stop();
      ctx = null;
      $('player').hidden = true;
      $('save').disabled = true;
      bad(L('הצליל במכשיר הזה נפסק. אפשר ללחוץ «השמע» שוב.', 'The sound on this device stopped. You can press Play again.'));
    };
    return c;
  }

  const fresh = (more) => Object.assign({ pieces: [], next: 0, seconds: 0, until: 0, sources: new Set(), whole: false, finished: false, on: null }, more);

  async function say(text, voice, keep) {
    stop();
    // the browser lets sound out only from a person's press, and this is it
    ctx = ctx || sound();
    const id = 'sp_' + Array.from(crypto.getRandomValues(new Uint8Array(6)), (b) => b.toString(16).padStart(2, '0')).join('');
    const r = fresh({ id, keep, request: new AbortController() });
    $('save').disabled = true;
    begin(r);
    waiting(engine === 'ready' ? L('מכין את המשפט הראשון', 'Making the first sentence') : L('הקול עולה, עד 10 שניות', 'The voice is starting, up to 10 seconds'));
    let status = 0, words = '';
    try {
      const answer = await fetch(ROOT + 'say', { method: 'POST', credentials: 'same-origin', signal: r.request.signal,
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ text, voice, id, format: 'events', speed: +$('speed').value, language: /[\u0590-\u05FF]/.test(text) ? 'he' : 'en' }) });
      status = answer.status;
      if (!answer.ok) throw new Error('refused');
      const reader = answer.body.getReader(), utf8 = new TextDecoder();
      let left = '', ended = false;
      for (;;) {
        const { value, done } = await reader.read();
        if (run !== r) return;
        left += done ? '' : utf8.decode(value, { stream: true });
        const lines = left.split('\n');
        left = lines.pop();
        for (const line of lines) {
          const e = JSON.parse(line);
          if (e.type === 'audio') { engine = 'ready'; add(r, e); }
          if (e.type === 'end') ended = true;
          if (e.type === 'error') throw new Error('cut');
        }
        if (done) break;
      }
      if (!ended) throw new Error('cut');
      r.whole = true;
      if (r.keep) $('save').disabled = false;
      finish(r);
    } catch (e) {
      if (run !== r) return;
      words = status === 429 ? L('כמה תשובות כבר מדברות עכשיו. אפשר לנסות שוב בעוד רגע.', 'Several answers are speaking already. Try again in a moment.')
        : status === 422 ? L('אין בטקסט הזה מה להקריא.', 'There is nothing in this text to read out.')
        : r.pieces.length ? L('ההשמעה נקטעה באמצע. אפשר ללחוץ «השמע» שוב.', 'The playback was cut in the middle. You can press Play again.')
        : binaSaid(status === 200 ? 500 : status);
      stop();
      $('player').hidden = true;
      bad(words);
    }
    refresh();
  }

  // ── a person's hand ─────────────────────────────────────────────────────────────────────────────
  const chosen = () => document.querySelector('[name=v]:checked').value;
  $('go').onclick = () => say($('text').value, chosen(), true);
  $('pause').onclick = () => {
    if (!run) return;
    if (run.finished) {         // again, from the pieces this page holds: nothing is asked for
      const old = run;
      return begin(Object.assign(old, { next: 0, until: 0, finished: false, on: null, pieces: old.pieces.map((p) => Object.assign(p, { at: null })) })), pump(old);
    }
    if (ctx.state === 'running') { ctx.suspend(); button(false); } else { ctx.resume(); button(true); }
  };
  $('voices').onclick = (e) => {
    const b = e.target.closest('[data-try]');
    if (!b) return;
    e.preventDefault();
    const v = voices.find((x) => x.id === b.dataset.try), her = v.id === 'noa' || v.id === 'lily';
    say(EN ? `Hello, I am ${v.name.en}. This is how I sound.` : `שלום, אני ${v.name.he}. ככה אני ${her ? 'נשמעת' : 'נשמע'}.`, v.id, false);
  };
  $('voices').onchange = (e) => {
    const at = new URL(location.href);
    at.searchParams.set('voice', e.target.value);
    history.replaceState(null, '', at);
  };
  $('save').onclick = () => {
    if (!run || !run.whole) return;
    const size = run.pieces.reduce((n, p) => n + p.pcm.length, 0), head = new DataView(new ArrayBuffer(HEADER));
    const put = (at, s) => { for (let i = 0; i < s.length; i++) head.setUint8(at + i, s.charCodeAt(i)); };
    put(0, 'RIFF'); head.setUint32(4, size + 36, true); put(8, 'WAVEfmt '); head.setUint32(16, 16, true);
    head.setUint16(20, 1, true); head.setUint16(22, 1, true); head.setUint32(24, RATE, true); head.setUint32(28, RATE * 2, true);
    head.setUint16(32, 2, true); head.setUint16(34, 16, true); put(36, 'data'); head.setUint32(40, size, true);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([head.buffer, ...run.pieces.map((p) => p.pcm)], { type: 'audio/wav' }));
    a.download = L('קול', 'voice') + '.wav';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  };
  $('speed').oninput = () => { $('speed-t').textContent = '×' + (+$('speed').value).toFixed(1); };
  let warmed = 0;
  $('text').oninput = () => {
    $('save').disabled = true;
    look();
    // whoever writes will listen: the model is loaded while they do
    if (up && engine !== 'ready' && Date.now() - warmed > 60000) {
      warmed = Date.now();
      fetch(ROOT + 'warm', { method: 'POST', credentials: 'same-origin' }).catch(() => {});
    }
  };

  look();
  refresh();
  setInterval(() => { if (!document.hidden) refresh(); }, 15000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
