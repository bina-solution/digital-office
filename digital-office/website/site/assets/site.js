// Small progressive enhancements: mobile menu + current-page highlight.
(function () {
  var nav = document.querySelector('nav.main');
  var btn = document.querySelector('.menu-btn');
  // The download page is the official install path (DGO-2503). On a desktop it is the header button; at ≤980px the
  // menu folds and at ≤640px that button is hidden, so the folded menu carries it too (the wide menu has no room).
  if (nav && !nav.querySelector('a[href="/download.html"]')) {
    var dl = document.createElement('a'); dl.href = '/download.html'; dl.className = 'nav-dl'; dl.textContent = 'הורדה';
    nav.insertBefore(dl, nav.firstChild);
    var st = document.createElement('style'); st.textContent = '@media (min-width:981px){nav.main a.nav-dl{display:none}}';
    document.head.appendChild(st);
  }
  if (btn && nav) btn.addEventListener('click', function () { nav.classList.toggle('open'); });
  var path = location.pathname.replace(/index\.html$/, '');
  document.querySelectorAll('nav.main a').forEach(function (a) {
    var href = a.getAttribute('href').replace(/index\.html$/, '');
    if (href === path || (href !== '/' && path.indexOf(href) === 0)) a.setAttribute('aria-current', 'page');
  });
})();
// Fit the 1440px simulator preview into the hero card.
(function () {
  var vps = document.querySelectorAll('.hero-shot .vp');
  function fit() { vps.forEach(function (vp) { var f = vp.querySelector('iframe'); if (f) f.style.transform = 'scale(' + (vp.clientWidth / 1440) + ')'; }); }
  if (vps.length) { fit(); window.addEventListener('resize', fit); }
})();
// Load the hero demo only after the page has painted, so it never competes with the LCP — and only on a wide screen
// with a mouse. On a phone or a tablet the scaled simulator is a still picture anyway, and it cost every home-page
// view 1.8–3.1 MB (DGO-687, measured 2026-11-10): there the empty frame goes, and the picture under it
// (/assets/demo-still.jpg, a shot of the same demo) is what the card shows. Where the demo loads, the card is as before.
(function(){ var f=document.querySelector('.hero-shot iframe[data-src]'); if(!f) return; if(!window.matchMedia('(min-width: 768px) and (hover: hover) and (pointer: fine)').matches){ f.remove(); return; } var s=f.parentNode.querySelector('img'); if(s) s.remove(); var go=function(){ f.src=f.getAttribute('data-src'); }; if(document.readyState==='complete') setTimeout(go,1200); else window.addEventListener('load',function(){ setTimeout(go,1200); }); })();
