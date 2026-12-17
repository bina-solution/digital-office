// The window that says what the office on this computer uses: the machine as Windows counts it, the office's own
// account (memory, processor, swap), and its largest apps by memory. Measured when asked; the last answer stays on
// screen while a new one is made.
'use strict';
(async function () {
  const dgo = window.dgo || window.parent.dgoSim;
  const t = window.dgoWords(dgo.locale);
  document.documentElement.dir = t.dir;
  document.documentElement.lang = t.dir === 'rtl' ? 'he' : 'en';
  const $ = (id) => document.getElementById(id);
  const gb = (bytes) => `${(bytes / 2 ** 30).toFixed(1)} GB`;
  const mb = (bytes) => `${Math.round(bytes / 2 ** 20).toLocaleString('en-US')} MB`;
  const pct = (part, whole) => `${Math.max(0, Math.min(100, whole > 0 ? Math.round((part / whole) * 100) : 0))}%`;

  document.title = t.usageTitle;
  $('title').textContent = t.usageTitle;
  $('lMem').textContent = t.usageMemory; $('lCpu').textContent = t.usageCpu; $('lSwap').textContent = t.usageSwap;
  $('byApp').textContent = t.usageByApp;
  $('again').textContent = t.usageAgain;
  $('again').onclick = () => dgo.local.measure().then(draw);

  function draw(u) {
    if (!u) return;
    // the machine as Windows counts it: only where Windows has such a row
    $('vm').hidden = !u.vm;
    if (u.vm) {
      // the figure is one piece, written left to right inside a Hebrew sentence too («9.4 GB», never «GB 9.4»)
      const [before, after = ''] = t.usageVm.split('{gb}');
      const figure = document.createElement('bdi'); figure.dir = 'ltr'; figure.textContent = gb(u.vm);
      $('vmText').replaceChildren(before, figure, after);
      $('vmNote').textContent = ` ${t.usageVmNote}`;
    }
    const r = u.reading;
    $('totals').hidden = !r;
    if (r) {
      $('bMem').style.width = pct(r.memory.used, r.memory.total);
      $('nMem').textContent = t.usageOf(gb(r.memory.used), gb(r.memory.total));
      $('bCpu').style.width = `${Math.max(0, Math.min(100, Math.round(r.cpu || 0)))}%`;
      $('nCpu').textContent = r.cpu === null ? '—' : `${Math.round(r.cpu)}%`;
      $('rSwap').hidden = !r.swap.total;
      $('bSwap').style.width = pct(r.swap.used, r.swap.total);
      $('nSwap').textContent = t.usageOf(gb(r.swap.used), gb(r.swap.total));
      const most = r.apps.length ? r.apps[0].memory : 1;
      $('apps').replaceChildren(...r.apps.map((a) => {
        const row = document.createElement('div'); row.className = 'app';
        // an app's own name is written left to right, and stands at the row's start like the labels above it
        const name = document.createElement('div'); name.className = 'nm';
        const own = document.createElement('bdi'); own.dir = 'ltr'; own.textContent = a.name; name.append(own);
        const track = document.createElement('div'); track.className = 'track';
        const fill = document.createElement('div'); fill.className = 'fill'; fill.style.width = pct(a.memory, most); track.append(fill);
        const n = document.createElement('span'); n.className = 'n'; n.textContent = mb(a.memory);
        row.append(name, track, n);
        return row;
      }));
    }
    // the time the office itself gives for its account; the app's own clock only when the office gave none
    const when = r && !Number.isNaN(Date.parse(r.at)) ? Date.parse(r.at) : u.measuredAt;
    const at = when ? new Date(when).toLocaleTimeString(t.dir === 'rtl' ? 'he-IL' : 'en-GB', { hour: '2-digit', minute: '2-digit' }) : '';
    $('state').textContent = u.measuring ? t.usageMeasuring
      : u.error ? (t.usageErr[u.error] || t.usageErr.other)
        : r ? `${t.usageAt(at)} · ${t.usageServices(r.services)}`
          : u.running ? t.usageNone : t.usageErr['no-office'];
    $('again').disabled = !!u.measuring || !u.running;
    // Asked for by the window itself, once: when it first learns the office runs and there is no account yet, or the
    // last one is older than five minutes (the old one stays on screen meanwhile). A window opened as the app starts
    // hears «running» a moment later — the first proof of this window stood at «not measured yet» for three minutes.
    if (!asked && u.running && !u.measuring && !u.error && (!r || Date.now() - u.measuredAt > 300000)) {
      asked = true;
      dgo.local.measure().then(draw);
    }
  }
  let asked = false;
  dgo.on('local-usage', draw);
  draw(await dgo.local.usage());
})();
