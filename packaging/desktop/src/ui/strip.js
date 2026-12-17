// The line above an office's view. Above its sign-in page: which office the page signs into — «the office on this
// computer» for this computer's own, with its address beside it; any other by its own domain. And what the app is
// doing there for the person (DGO-2842: the form stood on screen and said nothing, and a person could not tell
// whether to type or to wait): entering by itself with this computer's key, trying again when the office did not
// answer, or waiting for a page that is slow to come.
'use strict';
(async function () {
  const dgo = window.dgo || window.parent.dgoSim;
  const t = window.dgoWords(dgo.locale);
  document.documentElement.dir = t.dir;
  document.documentElement.lang = t.dir === 'rtl' ? 'he' : 'en';
  const $ = (id) => document.getElementById(id);

  function draw(list) {
    const o = list && list.offices.find((x) => x.origin === list.current);
    if (!o) return;
    // what the line leads with, the most telling first: the app is entering by itself · it is trying again · the
    // page is slow to come · which office the form is for
    const key = o.here && o.key && o.key.state;     // the key is this computer's office's alone, whatever it is told
    const busy = key === 'trying' || key === 'again' || !!o.slow;
    // a page of the office with no bar of its own (DGO-3149): its name, which office, and — when it is not the console
    // (an older office's console has no bar either, and is the office already) — the way back to the office
    const page = !busy && !o.signIn && !!o.bare;
    $('lead').textContent = key === 'trying' ? t.keyEntering
      : key === 'again' ? t.keyAgain(o.key.n, o.key.of)
        : o.slow ? t.slowTo : page ? '' : t.signInTo;
    document.querySelector('.strip').classList.toggle('busy', busy);
    $('home').hidden = !page || !o.away;
    $('home').textContent = t.backToOffice;
    const office = o.here ? t.officeHere : o.where;
    const title = page ? String(o.page || '').trim() : '';
    $('name').textContent = title || office;
    $('name').dir = !title && !o.here ? 'ltr' : '';   // an address is read left to right in Hebrew too

    // this computer's office has a name of ours («the office on this computer»), so its address is said too;
    // another office's name IS its address. Above a page, the page's title leads and the office follows it.
    $('at').textContent = title ? office : o.here ? new URL(o.origin).host : '';
    $('at').dir = title && o.here ? '' : 'ltr';
    // an office on the local network over plain http: what is typed here travels in clear (DGO-2843)
    $('warn').hidden = !o.insecure;
    $('warn').textContent = o.insecure ? t.notSecure : '';
  }
  $('home').addEventListener('click', () => { if (dgo.home) dgo.home(); });
  dgo.on('offices', draw);
  draw(await dgo.offices());
})();
