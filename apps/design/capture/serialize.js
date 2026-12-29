/* serialize.js — a live screen becomes a page that can be edited (DGO-4451).
 *
 * Runs inside the frame it reads. The answer is the document as it stands NOW: what scripts drew is there, the scripts
 * are not. Every file it needs (style sheets, pictures, fonts) comes back beside it by address, so the design opens with
 * no network, no sign-in and no product behind it.
 *
 * What never leaves the screen: a password's value, a hidden field's value, a link's address with its query (a one-time
 * link is an address), and any script, so nothing in a design can act.
 */
async (opt) => {
  const MAX = (opt.film ? 40 : 12) * 1024 * 1024;
  const files = new Map();                       // address → key
  const gone = [];
  const abs = (u, base) => { try { return new URL(u, base || document.baseURI).href; } catch { return ''; } };
  const key = (u) => { if (!files.has(u)) files.set(u, 'cap-file-' + files.size + '-'); return files.get(u); };
  const ref = (u, base) => {
    if (!u) return u;
    if (/^(data:|#|about:)/i.test(u)) return u;
    const a = abs(u, base);
    return /^(https?|blob|file):/.test(a) ? key(a) : u;
  };
  // url(…) of a style, against the sheet it stands in
  const css = (text, base) => String(text || '')
    .replace(/@import\s+(?:url\()?["']?[^"');]+["']?\)?[^;]*;/g, '')
    .replace(/url\(\s*(["']?)([^"')]+)\1\s*\)/g, (m, q, u) => /^(data:|#)/i.test(u) ? m : 'url("' + ref(u, base) + '")');
  const rules = (sheet) => { try { return [...sheet.cssRules].map((r) => r.cssText).join('\n'); } catch { return null; } };

  const styles = [];                             // the text of each sheet, in order; a sheet is a file of its own
  const sheetText = async (sheet) => {
    const base = sheet.href || document.baseURI;
    if (sheet.href) {
      try { const r = await fetch(sheet.href, { credentials: 'include' }); if (r.ok) return css(await r.text(), base); } catch { /* the rules, then */ }
      return css(rules(sheet) || '', base);
    }
    const own = sheet.ownerNode && sheet.ownerNode.textContent;
    const made = rules(sheet);                   // a sheet filled by script holds no text of its own
    return css(own && own.trim() ? own : made || '', base);
  };

  const sheets = new Map();
  const everySheet = async (root) => {
    for (const s of root.styleSheets || []) if (s.ownerNode) sheets.set(s.ownerNode, await sheetText(s));
    for (const n of root.querySelectorAll('*')) if (n.shadowRoot) await everySheet(n.shadowRoot);
  };
  await everySheet(document);

  const out = document.implementation.createHTMLDocument('');
  const SKIP = new Set(['SCRIPT', 'NOSCRIPT', 'BASE', 'OBJECT', 'EMBED']);
  let frames = 0;
  const copy = (n) => {
    if (n.nodeType === 3) return out.createTextNode(n.data);
    if (n.nodeType !== 1) return null;
    if (SKIP.has(n.tagName)) return null;
    if (n.tagName === 'LINK' || n.tagName === 'STYLE') {
      if (n.tagName === 'LINK' && !sheets.has(n)) return null;
      const s = out.createElement('style'), media = n.getAttribute('media');
      if (media) s.setAttribute('media', media);
      s.setAttribute('data-sheet', styles.length);
      styles.push(sheets.get(n) ?? css(n.textContent));
      return n.disabled ? null : s;
    }
    if (n.tagName === 'META' && !/^(viewport|color-scheme|theme-color)$/.test(n.name || '')) return null;
    if (n.tagName === 'CANVAS') {
      const i = out.createElement('img');
      for (const a of n.attributes) if (!/^on/i.test(a.name)) i.setAttribute(a.name, a.value);
      const r = n.getBoundingClientRect();
      i.style.width = (n.offsetWidth || r.width) + 'px'; i.style.height = (n.offsetHeight || r.height) + 'px';
      try { i.setAttribute('src', n.width && n.height ? n.toDataURL('image/png') : ''); } catch { gone.push('canvas'); }
      return i;
    }
    if (n.tagName === 'VIDEO' && opt.film) {
      const v = out.createElement('video');
      for (const a of ['controls', 'muted', 'loop', 'playsinline', 'style', 'id']) if (n.hasAttribute(a)) v.setAttribute(a, n.getAttribute(a));
      v.setAttribute('src', ref(n.currentSrc || n.src));
      return v;
    }
    if (n.tagName === 'VIDEO') {
      const i = out.createElement('img'), r = n.getBoundingClientRect();
      if (n.className) i.className = n.className;
      i.style.cssText = n.style.cssText + ';object-fit:' + getComputedStyle(n).objectFit + ';width:' + r.width + 'px;height:' + r.height + 'px';
      try {
        const c = document.createElement('canvas'); c.width = Math.min(960, n.videoWidth || 0); c.height = Math.round(c.width * n.videoHeight / (n.videoWidth || 1));
        if (c.width) { c.getContext('2d').drawImage(n, 0, 0, c.width, c.height); i.src = c.toDataURL('image/jpeg', .8); }
        else if (n.poster) i.setAttribute('src', ref(n.poster));
      } catch { if (n.poster) i.setAttribute('src', ref(n.poster)); }
      return i;
    }
    const c = out.createElementNS(n.namespaceURI, n.localName);
    for (const a of n.attributes) {
      const k = a.name.toLowerCase();
      if (k.startsWith('on') || k === 'nonce' || k === 'integrity' || k === 'srcset' || k === 'sizes' || k === 'contenteditable' || k === 'autofocus') continue;
      try { c.setAttributeNS(a.namespaceURI, a.name, a.value); } catch { /* a name HTML will not write */ }
    }
    if (c.hasAttribute('style')) c.setAttribute('style', css(n.getAttribute('style')));
    const T = n.tagName.toUpperCase();
    if (T === 'IMG') { c.removeAttribute('loading'); c.setAttribute('src', ref(n.currentSrc || n.src)); }
    else if (T === 'SOURCE') return null;
    else if (T === 'IMAGE' || T === 'USE' || T === 'FEIMAGE') {
      const h = n.getAttribute('href') || n.getAttribute('xlink:href') || '';
      if (h && !h.startsWith('#') && !h.startsWith('data:')) {
        const [u, id] = h.split('#');
        c.removeAttribute('xlink:href'); c.setAttribute('href', ref(u) + (id ? '#' + id : ''));
      }
    } else if (T === 'A' || T === 'AREA') { c.setAttribute('href', '#'); c.removeAttribute('target'); c.removeAttribute('ping'); }
    else if (T === 'FORM') { c.removeAttribute('action'); }
    else if (T === 'INPUT') {
      const kind = (n.type || 'text').toLowerCase();
      if (kind === 'password' || kind === 'hidden' || kind === 'file') c.removeAttribute('value');
      else if (kind === 'checkbox' || kind === 'radio') { if (n.checked) c.setAttribute('checked', ''); else c.removeAttribute('checked'); }
      else c.setAttribute('value', n.value);
    } else if (T === 'OPTION') { if (n.selected) c.setAttribute('selected', ''); else c.removeAttribute('selected'); }
    else if (T === 'IFRAME') {
      c.removeAttribute('src'); c.removeAttribute('srcdoc'); c.removeAttribute('sandbox'); c.removeAttribute('allow');
      n.setAttribute('data-cap-frame', frames); c.setAttribute('src', 'cap-frame-' + frames + '-'); frames++;
      return c;
    }
    if (T === 'TEXTAREA') { c.textContent = n.value; return c; }
    if (n.scrollTop > 1 && n !== document.documentElement) c.setAttribute('data-st', Math.round(n.scrollTop));
    if (Math.abs(n.scrollLeft) > 1 && n !== document.documentElement) c.setAttribute('data-sl', Math.round(n.scrollLeft));
    if (n.shadowRoot) {
      const t = out.createElement('template'); t.setAttribute('shadowrootmode', 'open');
      const made = [...(n.shadowRoot.adoptedStyleSheets || [])].map(rules).filter(Boolean).join('\n');
      if (made) { const s = out.createElement('style'); s.setAttribute('data-sheet', styles.length); styles.push(css(made)); t.content.appendChild(s); }
      for (const k of n.shadowRoot.childNodes) { const x = copy(k); if (x) t.content.appendChild(x); }
      c.appendChild(t);
    }
    const kids = T === 'TEMPLATE' ? n.content.childNodes : n.childNodes;
    for (const k of kids) { const x = copy(k); if (x) (T === 'TEMPLATE' ? c.content : c).appendChild(x); }
    return c;
  };
  const root = copy(document.documentElement);
  const adopted = [...(document.adoptedStyleSheets || [])].map(rules).filter(Boolean).join('\n');
  if (adopted) { const s = out.createElement('style'); s.setAttribute('data-sheet', styles.length); styles.push(css(adopted)); (root.querySelector('head') || root).appendChild(s); }
  const st = document.scrollingElement ? document.scrollingElement.scrollTop : 0;
  if (st > 1) root.setAttribute('data-st', Math.round(st));

  // the files, read by the page itself: it holds the sign-in and the address book the picture came by
  const got = [];
  await Promise.all([...files].map(async ([u, k]) => {
    try {
      const r = await fetch(u, { credentials: 'include' });
      const b = r.ok ? await r.blob() : null;
      if (!b || !b.size || b.size > MAX || /^text\/html/.test(b.type)) { gone.push(u.split('?')[0]); return; }
      const data = await new Promise((ok, no) => { const f = new FileReader(); f.onload = () => ok(f.result); f.onerror = no; f.readAsDataURL(b); });
      got.push({ key: k, type: b.type, data: data.slice(data.indexOf(',') + 1), name: u.split('?')[0].split('#')[0] });
    } catch { gone.push(u.split('?')[0]); }
  }));
  return { html: '<!doctype html>' + root.outerHTML, styles, files: got, gone, frames, w: innerWidth, h: innerHeight, title: document.title };
}
