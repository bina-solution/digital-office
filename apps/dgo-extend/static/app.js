// dgo-extend — the page. Everything it offers comes from /api/context, which asks the app that owns
// each fact: machines (computers), git accounts (git), domains (domains), apps (app-management).
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// The repository cell shows the HOST, not the whole URL: the raw address is wider than its cell and
// the cell clipped it at the start (the windowed-layout finding). The address itself stays one click
// away, and a title carries it whole for a hover.
const repoCell = (repo) => {
  const r = String(repo ?? "");
  const m = /^https?:\/\/([^/]+)\/?/.exec(r);
  return m ? `<a href="${esc(r)}" target="_blank" rel="noopener" title="${esc(r)}">${esc(m[1])}</a>` : esc(r);
};
let CTX = null, EDIT = null, POLL = null, RUN_OFFICE = null, LOG_OFF = 0;

// One glyph from the set above, the size of the text it sits in — the same call the console's shell
// makes (app.js `mIcon`). A name the set lacks draws the neutral window rather than a word.
function mIcon(name) {
  // own keys only: a name such as "constructor" is not an icon (another office's catalog names these)
  const p = Object.prototype.hasOwnProperty.call(BINA_ICONS, name) ? BINA_ICONS[name] : "";
  return `<svg class="ic-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p || BINA_ICONS.app}</svg>`;
}

// The office's MARK, as this screen needs it (flt-004): the colour it publishes as a NAME, written as
// the attribute the palette's own rules paint, and its animal as a glyph. The server sends the pair on
// every linked office (/api/link → items[].mark) — the peer's own if it published one, the pair its
// name gets otherwise — so a card is never half-marked and never blank.
function officeMark(o) {
  const mk = (o && o.mark) || {};
  return { hue: mk.color ? ` data-office-hue="${esc(mk.color)}"` : "",
           animal: mk.animal ? `<span class="office-animal">${mIcon(mk.animal)}</span>` : "" };
}

/* THE GLYPHS THIS SCREEN DRAWS (flt-004) — the office's ANIMAL, on the cards that name a linked office.
   The set is the platform's own (platform-base/bina-ui/bina-icons.js), copied byte-identically and
   kept so by G27, exactly like the two blocks below: a screen that draws an icon draws it from here,
   never from a private set and never as an emoji (flt-003). */
/* @bina-icons:start */
const BINA_ICONS = {
  home:      '<path d="M3 10.5 12 3l9 7.5V21a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
  building:  '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M9 22v-4h6v4"/><path d="M8 6h.01M12 6h.01M16 6h.01M8 10h.01M12 10h.01M16 10h.01M8 14h.01M12 14h.01M16 14h.01"/>',
  book:      '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>',
  'file-text': '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M16 13H8"/><path d="M16 17H8"/><path d="M10 9H8"/>',
  folder:    '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
  clipboard: '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/>',
  mail:      '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 6-10 7L2 6"/>',
  inbox:     '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  message:   '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8z"/>',
  activity:  '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
  mic:       '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" x2="12" y1="19" y2="22"/>',   // the recorder «הקלטות» (CHAT-81)
  bell:      '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
  server:    '<rect x="2" y="2" width="20" height="8" rx="2"/><rect x="2" y="14" width="20" height="8" rx="2"/><line x1="6" y1="6" x2="6.01" y2="6"/><line x1="6" y1="18" x2="6.01" y2="18"/>',
  monitor:   '<rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>',
  grid:      '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/>',
  check:     '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
  key:       '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>',
  workflow:  '<rect width="8" height="8" x="3" y="3" rx="2"/><path d="M7 11v4a2 2 0 0 0 2 2h4"/><rect width="8" height="8" x="13" y="13" rx="2"/>',
  alert:     '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  bang:      '<path d="M12 5v9"/><path d="M12 19h.01"/>',
  database:  '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
  box:       '<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
  shield:    '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
  external:  '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  globe:     '<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  logout:    '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
  chevron:   '<path d="m6 9 6 6 6-6"/>',
  back:      '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
  layers:    '<path d="m12 2 9 5-9 5-9-5z"/><path d="m3 12 9 5 9-5"/><path d="m3 17 9 5 9-5"/>',
  refresh:   '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  clock:     '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  calendar:  '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h18"/>',
  link:      '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  plus:      '<path d="M5 12h14"/><path d="M12 5v14"/>',
  trash:     '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/>',
  // A2 — the last four icons that were still characters. A glyph is not an icon: ☰ ✕ ↗ ✓ render in
  // whatever the reader's font stack decides, so they land at a different weight and a different
  // optical size from the 20 stroke icons beside them, and on a Hebrew-first stack they can fall
  // through to a fallback face entirely.
  menu:      '<path d="M3 6h18"/><path d="M3 12h18"/><path d="M3 18h18"/>',
  // "there is more behind this" — the desktop dock's overflow door (Feather's more-horizontal)
  more:      '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  x:         '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  search:    '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  tick:      '<polyline points="20 6 9 17 4 12"/>',
  palette:   '<circle cx="13.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="10.5" r="2.5"/><circle cx="8.5" cy="7.5" r="2.5"/><circle cx="6.5" cy="12.5" r="2.5"/><path d="M12 2a10 10 0 1 0 0 20 2 2 0 0 0 2-2 2 2 0 0 1 2-2h1a4 4 0 0 0 4-4 10 10 0 0 0-9-10z"/>',
  // bina-ds (the office agent) — three candidates so the tile can be re-pointed from app.json alone.
  // `sparkles` is the AI convention every reader already knows; `brain` reads as the literal word
  // בינה; `bot` says "agent". Before these existed, app.json's icon:"sparkles" fell through to the
  // `key` fallback and the agent shared its glyph with the connections tile.
  // [2026-09-25] Owner request: the בינה (bina-ds) tile now points at `bot` — the robot, because the
  // tile opens an agent you talk to, not a star you admire. All three stay mapped so the tile can
  // still be re-pointed from app.json alone.
  sparkles:  '<path d="M9.94 14.34 12 21l2.06-6.66L21 12l-6.94-2.34L12 3 9.94 9.66 3 12z"/><path d="M5 3v4"/><path d="M19 17v4"/><path d="M3 5h4"/><path d="M17 19h4"/>',
  brain:     '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/><path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/><path d="M15 13a4.5 4.5 0 0 1-3-4 4.5 4.5 0 0 1-3 4"/><path d="M17.599 6.5a3 3 0 0 0 .399-1.375"/><path d="M6.003 5.125A3 3 0 0 0 6.401 6.5"/><path d="M3.477 10.896a4 4 0 0 1 .585-.396"/><path d="M19.938 10.5a4 4 0 0 1 .585.396"/><path d="M6 18a4 4 0 0 1-1.967-.516"/><path d="M19.967 17.484A4 4 0 0 1 18 18"/>',
  bot:       '<path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>',
  // git-branch — the version-control app's tile: a commit dot forking off a line, the one shape every
  // reader of a git host already knows. Without this entry app.json's icon:"git-branch" falls through
  // to the generic `app` window below.
  //
  // [2026-09-25] THE VOID THIS FILLED, and the reason it read as a mystery on the rail: the console
  // image running that morning had been built BEFORE this key existed, so the גיט tile was showing
  // the FALLBACK window — a real, deliberate-looking browser glyph that git had never asked for. The
  // owner asked for "the window גיט used to have" on אתרים and this glyph back on גיט; the window is
  // now `browser`, below, and it is declared on purpose rather than inherited from a missing key.
  'git-branch': '<line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
  // flt-003 — THE OFFICE ANIMALS (the owner, 2026-10-09): when offices are linked, a person READS
  // which office a thing belongs to, so each office's animal is a glyph here like every other one —
  // 24x24, outline, stroke = currentColor — and never an emoji, which is a font's opinion and lands
  // as a different animal on every OS. The hue that goes with it is a token of theme-tokens.css
  // (--office-hp / -mac / -vps). The office's own record names the animal.
  elephant:  '<circle cx="12" cy="10" r="6.3"/><circle cx="5.2" cy="10.4" r="3"/><circle cx="18.8" cy="10.4" r="3"/><path d="M12 14.8v3.4a2 2 0 0 0 4 0"/><path d="M9.7 7.7h.01M14.3 7.7h.01"/>',
  deer:      '<path d="M12 21a5 5 0 0 1-5-5v-4a5 5 0 0 1 10 0v4a5 5 0 0 1-5 5z"/><path d="M8.1 9 4.6 6.7M15.9 9l3.5-2.3"/><path d="M9 8.3 7.4 2.6M8.2 5.4 10.4 4.2M7.8 3.9 9.6 2.6"/><path d="M15 8.3 16.6 2.6M15.4 5.4 13.2 4.2M16.2 3.9 14.4 2.6"/><path d="M9.8 13.6h.01M14.2 13.6h.01"/><path d="M11 17.4h2"/>',
  eagle:     '<circle cx="12" cy="5.6" r="2.4"/><path d="M14.2 5.4 17 5.2l-2.2 2"/><path d="M11.6 8.4C8.4 8 5.4 6.6 3 4.4c1.2 3.8 3.6 6.6 8.2 8z"/><path d="M12.4 8.4c3.2-.4 6.2-1.8 8.6-4-1.2 3.8-3.6 6.6-8.2 8z"/><path d="M12 8.2v8.4"/><path d="M12 16.6 9.6 21l2.4-1.7 2.4 1.7z"/>',
  // THE REST OF THE VOCABULARY (flt-004). `identity.OFFICE_ANIMALS` names ten animals — the three the
  // owner chose, plus the seven the next offices take — and these seven had no glyph at all, so an
  // office wearing one of them drew mIcon's fallback window instead: the mark's second half missing on
  // every surface at once, and a `fox` office looking exactly like a `lion` one. Measured 2026-10-11
  // against the pairs the derivation hands out. Same hand as the three above — 24x24, outline, stroke
  // = currentColor — and each drawn once, here, in the file that owns the set.
  owl:       '<path d="M5 11.6a7 7 0 0 1 14 0v3a7 7 0 0 1-14 0z"/><path d="M6.6 7 5.2 2.8l4.1 2.3M17.4 7l1.4-4.2-4.1 2.3"/><circle cx="9.3" cy="11.4" r="2.2"/><circle cx="14.7" cy="11.4" r="2.2"/><path d="M12 13.6 10.9 16.2h2.2z"/>',
  fox:       '<path d="M4.4 4.6 5.4 12.2c0 4 3 7 6.6 7s6.6-3 6.6-7l1-7.6-4.6 3.4H9z"/><path d="M12 19.2V21.2"/><path d="M12 12.6 10.8 15h2.4z"/><path d="M9.4 10.6h.01M14.6 10.6h.01"/>',
  horse:     '<path d="M7 21V12.6L11 6.2 14.6 5l3.8 3.6-4.2 2.8v2.8l2.4 2.8V21"/><path d="M11.6 6.2 12.2 3.4l1.6 2"/><path d="M9.6 7.8 11 10.6"/><path d="M15.4 8.4h.01"/>',
  raven:     '<ellipse cx="14" cy="14" rx="4.4" ry="4.2"/><circle cx="9.8" cy="9" r="2.8"/><path d="M7.4 8.4 2.6 9.6l4.8 1.8"/><path d="M16.8 16.4 21 20.4M17.4 15.4 21 19.4"/><path d="M12.4 18v3M15.8 18v3"/><path d="M9.2 8.6h.01"/>',
  hare:      '<path d="M8.4 9.2 6.8 3.2l3.6 2.6M15.6 9.2 17.2 3.2l-3.6 2.6"/><circle cx="12" cy="14" r="4.8"/><path d="M10.3 13.2h.01M13.7 13.2h.01"/><path d="M12 15.4v1.2"/>',
  lion:      '<circle cx="12" cy="12.4" r="5"/><path d="M12 6.4V4.6M9.2 7.2 8 5.6M14.8 7.2 16 5.6M7 10.8 5.2 10M17 10.8l1.8-.8M7 14 5.2 14.8M17 14l1.8.8M9.2 17.6 8 19.2M14.8 17.6 16 19.2M12 18.4v1.8"/><path d="M10.4 11.6h3.2l-1.6 2.2z"/><path d="M12 13.8v1.1M10.8 15.3c.7.8 1.7.8 2.4 0"/><path d="M9.6 10.4h.01M14.4 10.4h.01"/>',
  swan:      '<path d="M6.2 17.4c0-2.6 2.1-4.6 4.6-4.6h2c2.8 0 5 2 5 4.6"/><path d="M11.4 12.6c-1.8-.7-2.9-2.2-2.9-3.9 0-2 1.6-3.6 3.6-3.6"/><circle cx="13.6" cy="5.6" r="1.7"/><path d="M15.2 5.6h2.2"/><path d="M3 19.4h18"/>',
  // The generic fallback for any icon name this set lacks (see mIcon): a plain app window.
  app:       '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M2 8h20"/><path d="M6 4v4"/><path d="M10 4v4"/>',
  // `browser` — the אתרים (sites) tile, and the same window shape as the fallback above, on purpose
  // (owner request, 2026-09-25): a window with a title bar is what a website actually opens in, and
  // it is the glyph the owner had already read as "the sites tile's mark". It is a SEPARATE key and
  // not `app` so the tile declares what it means; the cost is that a genuinely missing icon name and
  // this tile look alike, which is why mIcon's fallback stays documented as a fallback rather than a
  // design. Keyed to app.json icon:"browser".
  browser:   '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M2 8h20"/><path d="M6 4v4"/><path d="M10 4v4"/>',
  settings:  '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
  // `video` and `phone` — the approved demo's (digital-office/website/site/demo/pixel.html; msg 2388, DGO-1883): the
  // office's meetings are a camera, its Android device a phone. Each had the computer's `monitor`, so five tiles of
  // the drawer were one screen. Keyed to app.json icon:"video" (meet) and icon:"phone" (android-emulator).
  video:     '<path d="m16 13 5.2 3.5a.5.5 0 0 0 .8-.4V7.9a.5.5 0 0 0-.8-.4L16 10.5"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
  phone:     '<rect width="14" height="20" x="5" y="2" rx="2"/><path d="M12 18h.01"/>',
  // one icon per app on the home (msg 2253, DGO-2693; the picture he was sent in msg 2325): each was shared by two or
  // three tiles — message (טלגרם, עזריה בקבוצה), browser (דפדפן הלשכה), link (אינטרניק), key (גרסאות), building (הרחבת
  // הלשכה), video (מצלמות)
  send:      '<path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/><path d="m21.854 2.147-10.94 10.939"/>',
  users:     '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  compass:   '<circle cx="12" cy="12" r="10"/><path d="m16.24 7.76-1.804 5.411a2 2 0 0 1-1.265 1.265L7.76 16.24l1.804-5.411a2 2 0 0 1 1.265-1.265z"/>',
  landmark:  '<line x1="3" x2="21" y1="22" y2="22"/><line x1="6" x2="6" y1="18" y2="11"/><line x1="10" x2="10" y1="18" y2="11"/><line x1="14" x2="14" y1="18" y2="11"/><line x1="18" x2="18" y1="18" y2="11"/><polygon points="12 2 20 7 4 7"/>',
  copy:      '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  network:   '<rect x="16" y="16" width="6" height="6" rx="1"/><rect x="2" y="16" width="6" height="6" rx="1"/><rect x="9" y="2" width="6" height="6" rx="1"/><path d="M5 16v-3a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v3"/><path d="M12 12V8"/>',
  camera:    '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
};
/* @bina-icons:end */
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
/* @bina-ask:start */
var binaAsk, binaTell;
(function () {
  var doc = document;
  // the office's language (DGO-3313): the page's `L` from the bina-lang runtime when it has one, else the Hebrew
  function L(he, en) { try { return typeof window.L === "function" ? window.L(he, en) : he; } catch (e) { return he; } }
  var CSS = ".bask{position:fixed;inset:0;z-index:2147483000;display:grid;grid-template:minmax(0,1fr)/minmax(0,1fr);place-items:center;padding:16px;background:var(--scrim)}"
    + ".bask-card{display:flex;flex-direction:column;width:min(440px,100%);max-height:100%;overflow:auto;box-sizing:border-box;background:var(--surface);color:var(--ink);border:1px solid var(--line);border-radius:16px;padding:20px;box-shadow:var(--shadow-lg);font:14px/1.5 var(--font,system-ui,sans-serif);text-align:start;outline:0}"
    + ".bask-card h2{margin:0 0 8px;font-size:16px;font-weight:800;line-height:1.35}"
    + ".bask-read{overflow:auto}.bask-read:not(:empty){min-height:19px}"   // never squeezed to nothing: a line of it stays, and past that the card itself scrolls
    + ".bask-card p{margin:0 0 6px;font-size:13px;color:var(--muted)}"
    + ".bask-read p:last-child{margin:0}"
    + ".bask-facts{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;margin:10px 0 0;padding:10px 12px;background:var(--surface-2);border:1px solid var(--line);border-radius:9px}"
    + ".bask-facts dt{color:var(--muted);font-size:11px;font-weight:600;line-height:1.7}"
    + ".bask-facts dd{margin:0;font-size:12.5px;font-weight:600;overflow-wrap:anywhere;unicode-bidi:plaintext;text-align:right}"
    + ".bask-card[dir=ltr] .bask-facts dd{text-align:left}"   // an English office's card (not `start`: with plaintext each value would pick its own side)
    + ".bask-field{display:grid;gap:5px;margin-top:10px;font-size:12px;font-weight:600;color:var(--muted)}"
    + ".bask-field input{font:inherit;font-size:13px;font-weight:400;height:36px;padding:0 10px;border:1px solid var(--line);border-radius:9px;background:var(--surface);color:var(--ink)}"
    + ".bask-said{margin-top:10px;padding:8px 12px;border-radius:9px;border-inline-start:4px solid var(--red);background:color-mix(in srgb,var(--red) 14%,var(--surface));font-size:12.5px;overflow-wrap:anywhere}"
    + ".bask-said:empty{display:none}"
    + ".bask-acts{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}"
    + ".bask-btn{height:34px;padding:0 16px;border-radius:9px;border:1px solid var(--line);background:transparent;color:var(--ink);font:inherit;font-size:13px;font-weight:700;cursor:pointer}"
    + ".bask-btn.primary{background:var(--accent);border-color:transparent;color:var(--accent-ink)}"
    + ".bask-btn.danger{background:var(--red);border-color:transparent;color:var(--surface)}"
    + ".bask-btn:disabled{opacity:.5;cursor:default}"
    + ".bask-field input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}"
    + "@media (pointer:coarse){.bask-btn{height:44px}.bask-field input{height:44px}}"
    + "@media (max-height:399px){.bask{padding:8px}.bask-card{padding:12px}.bask-acts{margin-top:10px}}"   // the side menu's own short frame
    + "#bina-tell{position:fixed;inset-block-end:16px;inset-inline-start:16px;z-index:2147483001;display:grid;gap:8px;max-width:min(420px,calc(100vw - 32px))}"
    + "#bina-tell[data-at~=top]{inset-block-start:16px;inset-block-end:auto}#bina-tell[data-at~=end]{inset-inline-start:auto;inset-inline-end:16px}"   // where it covers nothing (place())
    + ".btell{--c:var(--ok);padding:10px 14px;border-radius:12px;background:color-mix(in srgb,var(--c) 14%,var(--surface));color:var(--ink);border:1px solid color-mix(in srgb,var(--c) 38%,var(--surface));border-inline-start:4px solid var(--c);font:13px/1.45 var(--font,system-ui,sans-serif);box-shadow:var(--shadow-lg);cursor:pointer;text-align:start}"
    + ".btell.warn{--c:var(--lime)}.btell.bad{--c:var(--red)}"   // --ok and --red, not the bare hues: they are the steps that are lifted on the dark ground
    + ".btell small{display:block;margin-top:2px;font-size:11.5px;color:var(--muted);overflow-wrap:anywhere;unicode-bidi:plaintext}"
    + ".btell button{margin-inline-start:12px;padding:0;border:0;background:none;font:inherit;font-weight:800;color:var(--blue);text-decoration:underline;cursor:pointer}";

  function el(tag, cls, text) {
    var n = doc.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function style() {
    if (doc.getElementById("bina-ask-css")) return;
    var s = el("style", "", CSS);
    s.id = "bina-ask-css";
    doc.head.appendChild(s);
  }

  binaAsk = function (q) {
    style();
    return new Promise(function (resolve) {
      var back = doc.activeElement, field = null, must = q.input && q.input.must;
      var scrim = el("div", "bask"), card = el("div", "bask-card"), read = el("div", "bask-read"), said = el("div", "bask-said");
      card.setAttribute("role", "alertdialog");
      card.setAttribute("aria-modal", "true");
      card.setAttribute("dir", (doc.documentElement && doc.documentElement.getAttribute("dir")) || "rtl");   // the page's
      card.setAttribute("tabindex", "-1");
      said.setAttribute("role", "alert");
      card.appendChild(el("h2", "", q.title));
      card.appendChild(read);
      String(q.body || "").split(/\n+/).forEach(function (line) { if (line.trim()) read.appendChild(el("p", "", line)); });
      if (q.facts && q.facts.length) {
        var dl = el("dl", "bask-facts");
        q.facts.forEach(function (f) { dl.appendChild(el("dt", "", f[0])); dl.appendChild(el("dd", "", f[1])); });
        read.appendChild(dl);
      }
      if (q.input) {
        var lab = el("label", "bask-field", q.input.label || "");
        field = el("input");
        field.value = q.input.value || "";
        if (q.input.dir) field.setAttribute("dir", q.input.dir);
        lab.appendChild(field);
        card.appendChild(lab);
      }
      var acts = el("div", "bask-acts"), no = el("button", "bask-btn", q.cancel || L("ביטול", "Cancel")),
          yes = el("button", "bask-btn " + (q.danger ? "danger" : "primary"), q.ok || L("אישור", "OK"));
      no.setAttribute("type", "button");
      yes.setAttribute("type", "button");
      acts.appendChild(no);
      acts.appendChild(yes);
      card.appendChild(said);
      card.appendChild(acts);
      scrim.appendChild(card);
      doc.body.appendChild(scrim);

      // (without case: a phone writes «Delete all» where the label shows «delete all»; Hebrew has none — a caller
      // whose service compares exactly sends its own word, not the typed one)
      function fit() { if (must) yes.disabled = field.value.trim().toLowerCase() !== String(must).toLowerCase(); }
      function home() { (field || (q.danger ? no : yes)).focus(); }
      function done(v) {
        doc.removeEventListener("keydown", key, true);
        scrim.remove();
        if (back && back.focus) back.focus();
        resolve(v);
      }
      function cancel() { if (!no.disabled) done(field ? null : false); }
      function agree() {
        if (yes.disabled) return;
        var v = field ? field.value : true;
        if (!q.run) return done(v);
        yes.disabled = no.disabled = true;                // in flight: busy, and there is nothing left to cancel
        yes.textContent = L("מבצע…", "Working…");
        said.textContent = "";
        card.focus();
        Promise.resolve(v).then(q.run).then(function () { done(v); }, function (e) {
          yes.textContent = q.ok || L("אישור", "OK");
          yes.disabled = no.disabled = false;
          fit();
          said.textContent = (e && e.message) || L("הפעולה נכשלה", "The action failed");
          home();
        });
      }
      function key(e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); }
        else if (e.key === "Enter" && field && doc.activeElement === field) { e.preventDefault(); agree(); }
        else if (e.key === "Tab") {                       // the page behind is not reachable while asked
          var ring = [field, no, yes].filter(function (n) { return n && !n.disabled; });
          var i = ring.indexOf(doc.activeElement);
          e.preventDefault();
          if (ring.length) ring[(i + (e.shiftKey ? ring.length - 1 : 1)) % ring.length].focus();
        }
        else if (/^(Arrow|Page)(Up|Down)$/.test(e.key) && doc.activeElement !== field && read.scrollHeight > read.clientHeight) {
          e.preventDefault();                               // the focus lives on the buttons, outside what scrolls
          read.scrollTop += (/Up$/.test(e.key) ? -1 : 1) * (/^Page/.test(e.key) ? read.clientHeight : 40);
        }
      }
      yes.addEventListener("click", agree);
      no.addEventListener("click", cancel);
      scrim.addEventListener("mousedown", function (e) { if (e.target === scrim) cancel(); });
      if (field) field.addEventListener("input", fit);
      doc.addEventListener("keydown", key, true);
      fit();
      home();
    });
  };

  // The notice never sits on a control of the page (DGO-618): it keeps its corner while that covers nothing, and
  // otherwise takes the first corner that does — at every frame size, a desktop window of 380 x 260 included,
  // where the bottom corner is where a window keeps its buttons. With no corner free at its full width, the corners
  // again at two thirds and at half of it (a narrower notice fits over a title, beside a window's ✕); with none
  // free at all, the place that covers fewest.
  var CONTROLS = "button,a[href],input:not([type=hidden]),select,textarea,summary,[role=button],[tabindex]:not([tabindex='-1'])";
  function covered(box) {
    var b = box.getBoundingClientRect(), n = 0;
    if (b.width < 2 || b.height < 2) return 0;
    doc.querySelectorAll(CONTROLS).forEach(function (c) {
      var r = c.getBoundingClientRect();     // the cheap test first: on a screen of thousands of rows most are far away
      if (Math.min(b.right, r.right) - Math.max(b.left, r.left) <= 1 || Math.min(b.bottom, r.bottom) - Math.max(b.top, r.top) <= 1) return;
      // inside the notice, in a part of the page made inert (a window the page put over it), or not drawn: not a control here
      if (box.contains(c) || c.closest("[inert]") || (c.checkVisibility && !c.checkVisibility({ checkVisibilityCSS: true }))) return;
      n++;
    });
    return n;
  }
  function put(box, at, w) {
    if (at) box.setAttribute("data-at", at); else box.removeAttribute("data-at");
    box.style.maxWidth = w;
    // a top spot lets go of the bottom, written on the element: a page's own rule that lifts the notice off its bar
    // (`body:has(…) #bina-tell{inset-block-end:…}`) out-ranks the attribute, and the box stretched to the full height
    box.style.insetBlockEnd = at.indexOf("top") < 0 ? "" : "auto";
  }
  function place(box) {
    var best = null;
    ["", "min(280px,calc((100vw - 32px) * .66))", "min(210px,calc((100vw - 32px) * .5))"].some(function (w) {
      return ["", "end", "top", "top end"].some(function (at) {
        put(box, at, w);
        var n = covered(box);
        if (!best || n < best.n) best = { at: at, w: w, n: n };
        return n === 0;
      });
    });
    put(box, best.at, best.w);
  }
  var placing = 0;
  function replace() { var box = doc.getElementById("bina-tell"); if (box && box.firstChild) place(box); }
  window.addEventListener("resize", function () { clearTimeout(placing); placing = setTimeout(replace, 120); });

  // The third word is how long the notice stays (ms) — or what more it carries: { ms, more, act, stay }.
  //   more  the service's own sentence, on a line of its own under the notice's words
  //   act   [label, fn] — one way on from the notice (an undo, a refresh): pressing it runs fn and takes the notice down
  //   stay  no clock: the notice is there until it is pressed
  binaTell = function (text, kind, opt) {
    style();
    var o = opt && typeof opt === "object" ? opt : { ms: opt };
    var box = doc.getElementById("bina-tell");
    if (!box) { box = el("div"); box.id = "bina-tell"; doc.body.appendChild(box); }
    var n = el("div", "btell " + (kind || "ok"), text);
    n.setAttribute("role", kind === "bad" ? "alert" : "status");
    n.setAttribute("dir", "rtl");
    if (o.more) n.appendChild(el("small", "", o.more));
    if (o.act) {
      var go = el("button", "", o.act[0]);
      go.setAttribute("type", "button");
      go.addEventListener("click", function (e) { e.stopPropagation(); n.remove(); replace(); o.act[1](); });
      n.appendChild(go);
    }
    n.addEventListener("click", function () { n.remove(); replace(); });
    box.appendChild(n);
    place(box);
    if (!o.stay) setTimeout(function () { n.remove(); replace(); }, o.ms || (kind === "bad" ? 9000 : 5200));
    return n;
  };
})();
/* @bina-ask:end */
async function api(path, opt) {
  const r = await fetch(path, opt).catch(binaNoAnswer);
  let body = {};
  try { body = await r.json(); } catch (_) { /* empty */ }
  if (!r.ok) throw Object.assign(new Error(body.error || binaSaid(r.status)), { body, status: r.status });
  return body;
}
const post = (p, b, m = "POST") => api(p, { method: m, headers: { "content-type": "application/json" }, body: JSON.stringify(b || {}) });

function pill(status) {
  const m = { ok: ["ok", L("תקין", "OK")], warn: ["warn", L("תקין עם הערות", "OK, with notes")], failed: ["bad", L("נכשל", "Failed")], running: ["warn", L("רץ…", "Running…")], pending: ["unset", L("ממתין", "Waiting")], skipped: ["unset", L("דולג", "Skipped")] };
  const [c, t] = m[status] || ["unset", L("לא הופעל", "Not started")];
  return `<span class="pill ${c}">${t}</span>`;
}
// the office's language for dates and numbers (the runtime inlined in index.html's head)
const LOC = L("he-IL", "en-US");
// One left-to-right token: bare in a Hebrew cell the line reordered it ("23:56:33 ,4.10.2026").
const when = (t) => (t ? `<bdi>${new Date(t * 1000).toLocaleString(LOC, { dateStyle: "short", timeStyle: "short" })}</bdi>` : "—");

// A sentence the server worded, in which a `backticked` run is something a person types or looks for
// (a file, a line of configuration, a command): the run is shown as one token.
const ticks = (s) => esc(s).replace(/`([^`]+)`/g, '<span class="tok">$1</span>');

// THIS office, as another office sees it. None of it needs the machine, so it is drawn at once.
let SELF = null, GIVING = null;
// what the office gives, in one cell: the count is the fact, the names are one hover away — and its
// doors for machines (DGO-945: the recordings, the transcriber, a webhook) beside the apps, so the
// cell never says "nothing" over a door that is open
const doorsText = (n) => (n === 1 ? L("דלת אחת למכונות", "one door for machines") : L(`${n} דלתות למכונות`, `${n} doors for machines`));
const giveText = (g) => {
  const doors = (g.doors || []).length;
  const apps = g.mode === "all" ? L(`כל היישומים (${g.count})`, `All apps (${g.count})`)
    : g.mode === "some" ? L(`${g.count} מתוך ${g.total}`, `${g.count} of ${g.total}`)
    : doors ? L("לא נותנת יישומים", "Gives no apps") : (g.chosen ? L("לא נותנת דבר", "Gives nothing") : L("עוד לא נבחר", "Not chosen yet"));
  return doors ? `${apps} · ${doorsText(doors)}` : apps;
};
// an app of this office by its name in the office's language: the registry's `name_en` beside its Hebrew `name` — EXW's
// English office read «עזריה · קלוד דסקטופ · קבצים…» over «All apps (19)» (lang crawl 2026-12-21, DGO-3868)
const appName = (a) => L(a.name, a.name_en || a.name);
const giveTitle = (g) => [...g.apps.filter((a) => a.given).map(appName), ...(g.doors || [])].join(" · ");
// An office's name as a person reads it (DGO-3679): `label` stays the data a dialog and a record carry, `label_en` is the
// English name the server gives beside it when it knows one (pair_api, `_peer_names`, /api/map) — EXW's English office
// showed «המחשב הלבן» and its own «… — שרת Example Corp» — and a name with no English half is shown as it is.
const officeName = (o, id) => L((o && o.label) || id || "", (o && o.label_en) || "");
async function loadSelf() {
  // an office on older code has no "giving" answer: the card is drawn without that cell
  const [p, g] = await Promise.all([api("api/pair"), api("api/pair/giving").catch(() => null)]);
  SELF = p.home || {};
  GIVING = g;
  const l = p.listen;
  // An office that cannot be dialed says WHY and what would change it (the server's words, one per
  // kind of machine). The cell holds the fact; the sentence under the strip holds the reason — an
  // older server sends no reason, and the cell alone is then what there is to say.
  const only = !l && p.dial_only ? p.dial_only : null;
  $("self").innerHTML = `${SELF.named ? "" : `<div class="callout warn"><b>${L("ללשכה הזאת עוד אין שם.", "This DGO has no name yet.")}</b> ${L("עד שתקבל שם היא מופיעה בלשכות אחרות לפי המזהה שלה.", "Until it gets one, other DGOs show it by its ID.")}</div>`}
    ${g && !p.phone ? `<div id="giveCell" title="${esc(giveTitle(g))}">${share(L("נותנת לכל מי שמחובר", "Gives to everyone connected"),
      g.count ? chips([...g.apps.filter((a) => a.given).map(appName), ...((g.doors || []).length ? [doorsText(g.doors.length)] : [])]) : `<span class="muted">${esc(giveText(g))}</span>`, "")}</div>` : ""}
    ${detailsOf("@self", L("הזהות של הלשכה הזאת", "This DGO's identity"), `<div class="meta">
      ${SELF.named ? `<div><div class="k">${L("שם", "Name")}</div><div class="v">${esc(officeName(SELF, SELF.id))}</div></div>` : ""}
      <div><div class="k">${L("מזהה", "ID")}</div><div class="v"><span class="tok">${esc(SELF.id || "")}</span></div></div>
      <div><div class="k">${L("טביעת זהות", "Fingerprint")}</div><div class="v"><span class="tok">${esc(SELF.fingerprint || "")}</span></div></div>
      <div><div class="k">${L("כתובת למנהרה", "Tunnel address")}</div><div class="v" id="reachCell">${l ? `<span class="tok">${esc(l.endpoint)}:${esc(l.port)}</span>` : L("אין — רק מחייגת", "None — it only dials out")}</div></div>
    </div>`)}
    ${only ? `<div class="callout subline" id="dialOnly"><b>${L("הלשכה הזאת רק מחייגת", "This DGO only dials out")}</b> — ${L("היא מתחברת רק ללשכה שאפשר לחייג אליה.", "it links only to a DGO it can dial.")} ${ticks(only.reason)} ${ticks(only.fix)}</div>` : ""}
    ${l && l.moved_from ? `<div class="callout subline" id="listenMoved"><b>${L("הכתובת של המחשב התחלפה.", "The computer's address changed.")}</b> ${L("ההצהרה עדיין אומרת", "The declaration still says")} <span class="tok">${esc(l.moved_from)}</span>${L("; הלשכות שמחייגות מגיעות לכתובת שלמעלה, וההצעה הבאה לצימוד תישא אותה. ההצהרה מתעדכנת בהפעלה הבאה של הלשכה.", "; the DGOs that dial in reach the address above, and the next pairing offer carries it. The declaration is updated at the DGO's next start.")}</div>` : ""}`;
  $("btnGive").classList.toggle("hidden", !g);
  const btn = $("btnRename");
  btn.textContent = SELF.named ? L("שינוי שם", "Rename") : L("מתן שם", "Name it");
  btn.className = SELF.named ? "btn ghost sm" : "btn sm";
  // an office that answers only some of the verbs names them (`stands`: a phone that joined, DGO-4040) — it connects
  // one more office, and it installs none, invites none and gives by name only
  if (p.stands) keepVerbs(p.stands);
}

// the page's verbs, but for the ones this office answers, are put away
function keepVerbs(stands) {
  for (const [id, verb] of [["btnRename", "rename"], ["btnGive", "give"], ["btnConnect", "connect"], ["btnPhone", "phone"], ["btnAdd", "add"]])
    if (!stands.includes(verb)) $(id)?.classList.add("hidden");
}

async function loadContext() {
  CTX = await api("api/context");
  const h = CTX.home || {};
  if (h.phone) return;   // a phone has no checkout of its own: no version to compare, nothing to install from
  // The version is read on the machine that runs this office. An office with no door to its own
  // machine cannot read it — and that is a state with consequences, so it is said as one sentence
  // with what it costs; the engine's own reason stays one hover away.
  // What it does NOT cost any more: a linked office's new app becomes a tile by itself (the
  // projection asks the control plane — measured here 2026-10-05 23:46, macbook/hello-bina). The
  // sentence went on saying tiles wait for a `dgo run` for a day after that stopped being true.
  // …and the button the sentence speaks of says the same thing: it was drawn exactly like its
  // enabled neighbour, right over a note that it does nothing here.
  $("btnAdd").disabled = !!h.error;
  if (h.error) $("btnAdd").title = h.refused ? h.error : L("אינה זמינה מכאן: ללשכה הזאת אין גישה למחשב שהיא רצה עליו", "Not available from here: this DGO has no access to the computer it runs on");
  if (h.refused) {   // an office that refuses linking in words (a phone, DGO-1328): its own sentence, not the one below
    // — and said ONCE. The office's card says it too (loadSelf draws the 409 of `api/pair`, which is this very
    // sentence): drawn a second time under the first it read as two problems (seen on the phone, DGO-3686).
    // Whichever of the two answers last settles it — this one draws nothing when the card already holds the
    // sentence, and the card takes this copy away when it comes second; a card that failed to load leaves it.
    $("home").innerHTML = $("selfRefused") ? "" : `<div class="callout warn subline" id="homeRefused">${ticks(h.error)}</div>`;
    return;
  }
  if (h.error) {
    $("home").innerHTML = `<div class="callout warn subline" title="${esc(h.error)}"><b>${L("ללשכה הזאת אין גישה למחשב שהיא רצה עליו.", "This DGO has no access to the computer it runs on.")}</b>
      ${L("לכן הגרסה שלה אינה ידועה ו„התקנת לשכה על מחשב” אינה זמינה מכאן. צימוד לשכה עובד בלי זה, ויישום חדש של לשכה מחוברת מופיע כאן כאריח מעצמו.", "So its version is unknown and “Install a DGO on a computer” is not available from here. Pairing works without it, and a new app of a linked DGO appears here as a tile by itself.")}</div>`;
    return;
  }
  $("home").innerHTML = detailsOf("@version", L("הגרסה של הלשכה הזאת", "This DGO's version"), `<div class="meta">
    <div><div class="k">${L("מאגר", "Repository")}</div><div class="v mono small">${repoCell(h.repo)}</div></div>
    <div><div class="k">${L("ענף", "Branch")}</div><div class="v mono">${esc(h.branch)}</div></div>
    <div><div class="k">${L("גרסה", "Version")}</div><div class="v" title="${esc(h.commit || "")}"><bdi>${esc(h.subject || "—")}</bdi></div></div>
    <div><div class="k">${L("פורסמה ל־origin", "Pushed to origin")}</div><div class="v">${h.pushed ? L("כן", "Yes") : `<span style='color:var(--red)'>${L("לא — לשכה מרוחקת לא תוכל למשוך אותה", "No — a remote DGO cannot pull it")}</span>`}</div></div>
  </div>${h.dirty ? `<div class="small muted subline">${L(`${h.dirty} שינויים שלא נשמרו ב־git (לא יגיעו ללשכה מרוחקת)`, h.dirty === 1 ? "One change not committed to git (it will not reach a remote DGO)" : `${h.dirty} changes not committed to git (they will not reach a remote DGO)`)}</div>` : ""}`);
}

async function revealLogin(oid, btn) {
  try {
    const { login } = await api(`api/office/${oid}/login`);
    const box = document.createElement("div");
    box.className = "callout";
    box.innerHTML = `<b>${L("כניסה ללשכה", "Sign in to the DGO")}</b> · <a href="${esc(login.url)}" target="_blank" rel="noopener">${esc(login.url)}</a><br>
      <span class="mono">${esc(login.email || "")}</span> / <span class="mono">${esc(login.password || "")}</span>
      ${login.admin_email ? `<br><span class="small muted">${L("מנהל authentik:", "authentik admin:")} <span class="mono">${esc(login.admin_email)}</span> / <span class="mono">${esc(login.admin_password || "")}</span></span>` : ""}`;
    btn.closest(".ocard").appendChild(box);
    btn.remove();
  } catch (e) { alertBox(e.message); }
}

// A PAIRED office (kind: paired) linked itself from its own screen: it has no machine, no domain and
// nothing to converge, so it gets its own card — what the link is, how the tunnel is reached, whether
// it answers — and ONE verb: unpair.
const DIR_HE = { use: L("משתמשים כאן ביישומים שלה", "We use its apps here"), serve: L("היא משתמשת ביישומים מכאן", "It uses the apps from here"), both: L("דו־כיווני", "Both ways") };
// an age a person would say, one LTR-safe token: «לפני 61 שנ׳», «לפני 15 שע׳» («61 s ago», «15 h ago»)
const agoN = (s) => (s < 90 ? Math.round(s) + L(" שנ׳", " s") : s < 5400 ? Math.round(s / 60) + L(" דק׳", " min") : s < 172800 ? Math.round(s / 3600) + L(" שע׳", " h") : Math.round(s / 86400) + L(" ימים", " days"));
const ago = (s) => L(`לפני <bdi>${agoN(s)}</bdi>`, `<bdi>${agoN(s)}</bdi> ago`);
// THE TUNNEL, measured where its interface lives (the link's `tunnel`): when a handshake last
// completed. A session is dead at three minutes without one — and for fifteen hours once, and for
// two this afternoon, nothing on this screen could say so.
function shook(t) {
  if (!t) return "";                                    // nothing measures it here: say nothing
  const [cls, text] = t.handshake_age_s == null ? ["muted", L("עוד לא הייתה", "None yet")]
    : t.alive ? ["", ago(t.handshake_age_s)]
      : ["bad", `${ago(t.handshake_age_s)} — ${L("המנהרה לא חיה", "the tunnel is down")}`];
  return `<div><div class="k">${L("לחיצת יד אחרונה", "Last handshake")}</div><div class="v ${cls}" title="${esc(t.endpoint ? L("נשמעה לאחרונה מ-", "Last heard from ") + t.endpoint : L("עוד לא נשמעה", "Not heard yet"))}">${text}</div></div>`;
}
const STATE_HE = { up: ["ok", L("מחוברת", "Linked")], down: ["warn", L("לא עונה", "Not answering")], unknown: ["unset", L("ממתינה לחיבור", "Waiting to link")],
                   away: ["unset", L("לא מחובר עכשיו", "Not connected now")],
                   unlinked: ["unset", L("עוד לא מקושרת", "Not linked yet")] };

// WHAT PASSES, BY NAME (DGO-4050). A person who connects a phone or an office asks two things: what does it get from
// here, and what do I get from it. The card answers both with the names of the apps — a number says how many and never
// which — and each answer carries its own button. How the tunnel is dialed, its address and its fingerprint are the
// link's details, one press away.
const CHIPS = 8;
function chips(names, off) {
  if (!names.length) return "";
  const rest = names.length - CHIPS;
  return `<span class="chips${off ? " off" : ""}">${names.map((n, i) => `<span class="chip${rest > 0 && i >= CHIPS ? " more" : ""}">${esc(n)}</span>`).join("")}${
    rest > 0 ? `<button class="chip act" type="button" data-more title="${L("להראות את כולם", "Show them all")}">+${rest}</button>` : ""}</span>`;
}
// one box for one app: its tiles go together (one app behind one port — «קבצים · הקלטות»), and an administration app
// (`by_name`) reaches an office only when a person ticks it, so it never starts ticked
function appBoxes(apps) {
  const by = new Map();
  for (const a of apps) by.set(a.app || a.alias, [...(by.get(a.app || a.alias) || []), a]);
  return [...by.values()].map((r) => ({ alias: r[0].alias, name: r.map(appName).join(" · "), names: r.flatMap((a) => [a.alias, a.app]), tiles: r,
    given: r.some((a) => a.given), held: r.some((a) => a.by_name) }));
}
function appTicks(apps, on, off, part) {
  const all = appBoxes(apps), held = all.filter((b) => b.held), box = (b) =>
    `<label><input type="checkbox" data-give="${esc(b.alias)}" ${on(b) ? "checked" : ""} ${off ? "disabled" : ""}> ${esc(b.name)}${part ? part(b) : ""}</label>`;
  return all.filter((b) => !b.held).map(box).join("") + (held.length
    ? `<span class="muted small wide">${L("יישומי ניהול — עוברים רק אם מסמנים אותם", "Administration apps — given only when ticked")}</span>` + held.map(box).join("") : "");
}
const share = (k, v, act) => `<div class="share"><div class="share-k">${k}</div><div class="share-v">${v}</div>${act ? `<div class="share-a">${act}</div>` : ""}</div>`;
const isPhone = (link) => (link || {}).device === "phone";

// what the linked office gets from here: the list its door answers with now (/api/link/gives), else — an older
// server — what this office gives and its own narrowing. null when nothing here can say (a phone's core).
function getsFrom(p, giving, gives) {
  if (p.direction === "use") return giving ? [] : null;
  if (gives && gives[p.office]) return gives[p.office].map((a) => (a.door ? L("דלת: ", "Door: ") + a.alias : appName(a)));
  if (!giving) return null;
  const list = (giving.only || {})[p.office];
  return giving.apps.filter((a) => a.given && (!list || list.includes(a.alias) || list.includes(a.app))).map(appName);
}
function giveRow(p, link, giving, gives) {
  // not read yet (undefined; null is «this server cannot say»): the card is drawn without it, and the row says so
  if (gives === undefined && p.direction !== "use" && giving)
    return share(isPhone(link) ? L("מקבל מכאן", "Gets from here") : L("מקבלת מכאן", "Gets from here"), `<span class="muted">${L("טוען…", "Loading…")}</span>`, "");
  const names = getsFrom(p, giving, gives);
  if (!names) return "";
  const phone = isPhone(link), narrowed = !!(giving && (giving.only || {})[p.office]);
  return share(phone ? L("מקבל מכאן", "Gets from here") : L("מקבלת מכאן", "Gets from here"),
    names.length ? chips(names) : `<span class="muted">${phone ? L("לא מקבל דבר", "Gets nothing") : L("לא מקבלת דבר", "Gets nothing")}</span>`,
    giving && giving.apps ? `<button class="btn ghost sm" type="button" data-terms="${esc(p.office)}" title="${
      narrowed ? L("הבחירה הזאת נעשתה במיוחד. לחיצה משנה אותה", "Chosen for it alone. Press to change it") : L("מה שמקבלים כולם. לחיצה בוחרת במיוחד", "What everyone gets. Press to choose for it alone")}">${L("בחירה", "Choose")}</button>` : "");
}
const takesFrom = (p, l) => (l.takes === undefined ? p.direction !== "serve" : l.takes);
const takeBtn = (p, on, text, title) => `<button class="btn ghost sm" type="button" data-take="${esc(p.office)}" data-on="${on ? 1 : 0}" title="${title}">${text}</button>`;
function takeRow(p, link) {
  const l = link || {}, phone = isPhone(l);
  const k = phone ? L("נותן לכאן", "Gives to here") : L("נותנת לכאן", "Gives to here");
  if (!takesFrom(p, l)) {
    return share(k, `<span class="muted">${phone ? L("היישומים שלו לא מוצגים כאן", "Its apps are not shown here") : L("היישומים שלה לא מוצגים כאן", "Its apps are not shown here")}</span>`,
      GIVING ? takeBtn(p, 1, L("להציג כאן", "Show here"), L("הלשכה הזאת מבקשת את רשימת היישומים, והם מופיעים בקונסול. הצימוד נשאר כמו שהוא", "This DGO asks for the list of apps, and they appear in the console. The pairing stays as it is")) : "");
  }
  const names = (l.apps || []).filter((a) => !a.hidden).map((a) => L((a.title || {}).he || a.alias, (a.title || {}).en || a.alias));
  if (names.length) return share(k, chips(names, l.state !== "up"), "");
  const how = phone
    ? L("עוד לא נתן יישומים. נותנים אותם בטלפון: ביישום «הטלפון», תחת «מי שולט בטלפון».", "Has not given any yet. They are given on the phone: in the “Phone” app, under “Who controls the phone”.")
    : L("עוד לא נתנה יישומים. נותנים אותם אצלה: ב«הרחבת הלשכה», «בחירה» ליד השם של הלשכה הזאת.", "Has not given any yet. They are given there: in “DGO Extend”, “Choose” beside this DGO's name.");
  return share(k, `<span class="muted">${l.state === "up" ? how : phone ? L("הרשימה תגיע כשהטלפון יהיה מחובר", "The list arrives when the phone is connected") : L("הרשימה תגיע כשהיא תענה", "The list arrives when it answers")}</span>`, "");
}
// …and what comes through it from the offices IT is linked to, each by its own name (a phone reaches them all through
// the one office it joined, DGO-4040)
function viaRow(s, link) {
  const names = (s.apps || []).map((a) => L((a.title || {}).he || a.alias, (a.title || {}).en || a.alias));
  return names.length ? share(L("דרכה, מ־", "Through it, from ") + `<b>${esc(officeName(s, s.office))}</b>`, chips(names, (link || {}).state !== "up"), "") : "";
}
// the details a person opened stay open while the list is drawn again
const OPEN = new Set();
document.addEventListener("toggle", (ev) => {
  const id = ev.target.dataset && ev.target.dataset.link;
  if (id) OPEN[ev.target.open ? "add" : "delete"](id);
}, true);
const detailsOf = (id, title, body) => `<details class="linkd" data-link="${esc(id)}"${OPEN.has(id) ? " open" : ""}><summary>${title}</summary>${body}</details>`;

function pairedCard(p, link, giving, gives) {
  // DELIVERY, NOT THE TUNNEL. `state` says the peer's catalog arrived; `delivery` (when this office's
  // code measures it) adds whether this pair's own door answers HERE. A link with a live handshake
  // and a dead door was a whole day of "502" that no screen named — so a door that does not answer
  // takes the pill, with the port in the tooltip.
  // WHICH hop fell, and the sentence for it, are the office's own verdict (`verdict` — the one the
  // console marks her tiles by). What the catalog pull itself ended with is a detail after it, never
  // the reason: it is the name of an exception.
  const phone = isPhone(link);
  let [cls, text] = STATE_HE[(link || {}).state] || STATE_HE.unknown;
  if (phone && (link || {}).state === "up") text = L("מחובר", "Connected");
  if (phone && !(link || {}).state) text = L("ממתין לחיבור", "Waiting to connect");
  const v = (link || {}).verdict || {};
  if (v.hop === "door") [cls, text] = ["warn", L("הדלת לא עונה", "The door is not answering")];
  // A pair written the wrong way round is neither "not answering" nor "waiting": nothing on this
  // side can repair it, and the pill says so instead of the card quietly describing a dial into a
  // network this office is not on (lnk-032).
  if (v.hop === "pair") [cls, text] = ["bad", L("הצימוד הפוך", "The pairing is reversed")];
  // …and this office is the one that is dialed while its agreed port is not published at all.
  if (v.hop === "listen") [cls, text] = ["bad", L("הפורט לא מפורסם", "The port is not published")];
  // …and the door's port rides in the tooltip, as the paragraph above promises: the verdict's
  // sentence replaced the old one and the port went with it.
  const door = ((link || {}).delivery || {}).door || {};
  const why = [v.why, v.hop === "door" && door.port ? L(`פורט ${door.port}`, `port ${door.port}`) : "", (link || {}).state_error].filter(Boolean).join(" · ");
  const listens = (p.dial === "host") === (p.role === "joiner");
  // short enough for one cell (the full address is the cell's title): which side is dialed, and where
  const addr = `${p.endpoint}:${p.port}`;
  const reach = p.dial === "relay" ? L("דרך לשכה שלישית", "Through a third DGO")
    : `${listens ? L("מאזינה כאן", "Listens here") : L("מחייגת אליה", "Dials it")} · <span class="mono num">${esc(listens ? "UDP " + p.port : addr)}</span>`;
  const mark = officeMark(link), t = (link || {}).tunnel || {};
  const seen = t.handshake_age_s == null ? "" : t.alive ? ago(t.handshake_age_s) : L(`נראה לאחרונה ${ago(t.handshake_age_s)}`, `last seen ${ago(t.handshake_age_s)}`);
  return `<div class="ocard"${mark.hue}><div class="top">
      <div><h4>${phone ? `<span class="office-animal">${mIcon("phone")}</span>` : mark.animal}${esc(officeName(p, p.office))}</h4>
        <div class="small muted">${phone ? L("טלפון", "A phone") : L("לשכה מצומדת", "Paired DGO")}${p.paired_at ? L(" · מאז ", " · since ") + when(p.paired_at) : ""}</div></div>
      <div class="rowacts">${seen ? `<span class="small muted">${seen}</span>` : ""}<span class="pill ${cls}" title="${esc(why)}">${text}</span></div></div>
      ${v.why && cls !== "ok" ? `<div class="callout warn subline">${ticks(v.why)}</div>` : ""}
      ${giveRow(p, link, giving, gives)}
      ${takeRow(p, link)}
      ${((link || {}).shared || []).map((s) => viaRow(s, link)).join("")}
      ${detailsOf(p.office, L("פרטי הקישור", "Link details"), `<div class="meta">
        <div><div class="k">${L("המנהרה", "The tunnel")}</div><div class="v" title="${esc(addr)} · ${L("זוג", "pair")} ${esc(p.slot)}">${reach}</div></div>
        ${shook((link || {}).tunnel)}
        ${v.hop === "carry" ? `<div><div class="k">${L("הנתיב", "The path")}</div><div class="v" title="${L(
          "שתי הלשכות צריכות לעבור באותו נתיב. עברה רק אחת מהן? dgo link transport <לשכה> tcp מעביר גם את השנייה",
          "Both sides must use the same path. If only one moved: dgo link transport <office> tcp moves the other")}">${L("TCP · לא מחובר", "TCP · not connected")}</div></div>` : ""}
        <div><div class="k">${L("מזהה", "ID")}</div><div class="v"><span class="tok">${esc(p.office)}</span></div></div>
        <div><div class="k">${L("טביעת זהות", "Fingerprint")}</div><div class="v"><span class="tok">${esc(p.fingerprint || "")}</span></div></div>
      </div>
      <div class="rowacts subline">${GIVING && (link || {}).takes ? takeBtn(p, 0, L("לא להציג כאן את היישומים שלה", "Stop showing its apps here").replace("שלה", phone ? "שלו" : "שלה"),
          L("היישומים יורדים מהקונסול. הצימוד נשאר", "The apps leave the console. The pairing stays")) : ""}<button class="btn danger sm" type="button" data-unpair="${esc(p.office)}" data-label="${esc(officeName(p, p.office))}" data-fp="${esc(p.fingerprint || "")}"
          title="${L("מסיר את הקישור מהלשכה הזו: הרשומה, האסימון, העמית במנהרה והאריחים שלה", "Removes the link from this DGO: the record, the token, the tunnel peer and its tiles")}">${phone ? L("ניתוק הטלפון", "Disconnect the phone") : L("ביטול צימוד", "Unpair")}</button></div>`)}</div>`;
}

// WHO IS CONNECTED IS DRAWN AS SOON AS IT IS KNOWN. What each one's door gives it is the slow read (a catalog built for
// every office: 19 s on vps1, and the list said «טוען…» all that time, DGO-3605), so it is drawn when it arrives, over
// the one read before it. GIVES: undefined = not read yet. LISTING, DRAWN: a read
// never draws over a newer one that already did.
let GIVES, LISTING = 0, DRAWN = 0;
async function loadList() {
  const mine = ++LISTING;
  const later = api("api/link/gives").then((d) => d.offices).catch(() => null);
  const read = await Promise.all([
    api("api/office"),
    // an office on older code has no pairing yet; one that REFUSES it in words (409: a phone, DGO-1328) is said so
    api("api/pair").catch((e) => ({ items: [], refused: e.status === 409 })),
    api("api/link").catch(() => ({ items: [] })),
    api("api/pair/giving").catch(() => null),              // …and which office is given less than the rest
  ]);
  if (mine < DRAWN) return;
  DRAWN = mine;
  // an office paired since the last answer is not in it: «not read yet», never a guess
  const held = GIVES && (read[1].items || []).some((p) => p.direction !== "use" && !GIVES[p.office]) ? undefined : GIVES;
  drawList(read, held);
  const gives = await later;
  if (mine < DRAWN) return;
  const same = JSON.stringify(gives) === JSON.stringify(held);
  GIVES = gives;
  // never under a person's hand (relist's rule), unless the rows still say «טוען…»: nothing else would draw them
  if (held === undefined || (!same && !$("list").querySelector(".chips.all, input:focus, select:focus, textarea:focus"))) drawList(read, gives);
}
function drawList([{ items: all }, pairs, link, giving], gives) {
  // the newest first: the phone that was just connected is what a person came here to see
  const paired = [...(pairs.items || [])].sort((a, b) => (b.paired_at || 0) - (a.paired_at || 0));
  const pairedIds = new Set(paired.map((p) => p.office));
  const items = all.filter((o) => !pairedIds.has(o.id) && o.kind !== "paired");
  const linkOf = (id) => (link.items || []).find((i) => i.office === id);
  // THE HERD of each office (DGO-1003): what /api/link says — the owner's mark, then the office's own
  // word — and an office that has neither is taken as one of this office's own herd.
  const ownHerd = (link.home || {}).herd || "";
  const herdOf = (id) => (linkOf(id) || {}).herd || ownHerd;
  const cards = paired.map((p) => ({ herd: herdOf(p.office), html: pairedCard(p, linkOf(p.office), giving, gives) }));
  if (!items.length && !cards.length) {
    // the two verbs are offered only where they are not refused (the office's card says why they are)
    $("list").innerHTML = pairs.refused
      ? `<div class="callout">${L("עדיין אין לשכות מחוברות.", "No linked DGOs yet.")}</div>`
      : `<div class="callout">${L("עדיין אין לשכות מחוברות.", "No linked DGOs yet.")} <b>${L("צימוד לשכה", "Pair a DGO")}</b> ${L("מחבר לשכה שכבר מותקנת;", "links a DGO that is already installed;")} <b>${L("התקנת לשכה על מחשב", "Install a DGO on a computer")}</b> ${L("מקימה אחת חדשה על מחשב מחובר.", "sets up a new one on a linked computer.")}</div>`;
    return;
  }
  // a machine is its label; one with none is «מחשב» — never its instance id in the reading line (DGO-387)
  const mname = (id) => ((CTX?.machines || []).find((m) => m.id === id) || {}).label || L("מחשב", "Computer");
  cards.push(...items.map((o) => ({ herd: herdOf(o.id), html: officeCard(o, mname) })));
  $("list").innerHTML = herdGroups(cards, ownHerd);
}

// THE HERDS (DGO-1003): one group per herd — this office's own first, then the others by name. A
// screen whose offices are all of this office's own herd draws the cards as they always were; one
// external office is enough for the headings, or nothing would say it is external.
function herdGroups(cards, own) {
  const names = [...new Set(cards.map((c) => c.herd))];
  if (names.every((h) => h === own)) return cards.map((c) => c.html).join("");
  names.sort((a, b) => (a === own ? -1 : b === own ? 1 : a.localeCompare(b, L("he", "en"))));
  return names.map((h) => {
    const group = cards.filter((c) => c.herd === h);
    const count = group.length === 1 ? L("לשכה אחת", "one DGO") : L(`<span class="num">${group.length}</span> לשכות`, `<span class="num">${group.length}</span> DGOs`);
    return `<section class="herd"><div class="herd-h"><h4>${esc(h || L("העדר של הלשכה הזאת", "This DGO's herd"))}</h4>
      <span class="small muted">${h === own ? L("העדר שלנו", "Our herd") : L("עדר חיצוני", "An external herd")} · ${count}</span></div>
      ${group.map((c) => c.html).join("")}</section>`;
  }).join("");
}

// A version is said against this office's own (UI law 3, DGO-387): «כמו כאן» or «גרסה אחרת» — the commit itself is
// the hover, never the reading line. A version this office cannot compare (its own unknown) is said as given.
function versionCell(commit) {
  const c = String(commit || ""), here = String(CTX?.home?.commit || "");
  if (!c) return L("לא נמסרה", "Not reported");
  if (!here) return `<span title="${esc(c)}">${L("לא הושוותה", "Not compared")}</span>`;
  const same = here.startsWith(c) || c.startsWith(here.slice(0, 7));
  return `<span title="${esc(c)}">${same ? L("כמו כאן", "Same as here") : L("גרסה אחרת", "A different version")}</span>`;
}

function officeCard(o, mname) {
  const r = o.run || {};
  const behind = CTX?.home?.commit && o.source?.commit && !CTX.home.commit.startsWith(o.source.commit) && !o.source.commit.startsWith(CTX.home.commit.slice(0, 7));
  const mark = officeMark(o);
  return `<div class="ocard"${mark.hue}><div class="top">
    <div><h4 title="${esc(o.id)}">${mark.animal}${esc(o.label || o.id)}</h4>
      <div class="small muted" title="${esc([o.machine, o.path].filter(Boolean).join(" · "))}">${esc(mname(o.machine))}</div></div>
    <div class="rowacts">${pill(r.status)}
      <button class="btn sm" data-run="${esc(o.id)}" title="${L("מביא את הלשכה הזאת למצב שהוצהר כאן", "Brings this DGO to the state declared here")}">${L("הפעלה", "Start")}</button>
      <a class="btn ghost sm" href="https://console.${esc(o.domain)}/" target="_blank" rel="noopener" title="${L("פותח את המסוף של הלשכה בלשונית חדשה", "Opens the DGO's console in a new tab")}">${L("פתיחה", "Open")}</a>
      <button class="btn ghost sm" data-log="${esc(o.id)}" title="${L("מה קרה בהפעלה האחרונה", "What happened in the last start")}">${L("מצב", "Status")}</button>
      <button class="btn ghost sm" data-edit="${esc(o.id)}" title="${L("שינוי ההצהרה של הלשכה", "Change the DGO's declaration")}">${L("עריכה", "Edit")}</button>
      <button class="btn ghost danger sm" data-forget="${esc(o.id)}" data-label="${esc(o.label || o.id)}" title="${L("מוחק רק את ההצהרה מכאן — המחשב והלשכה שעליו נשארים כמו שהם", "Deletes only the declaration from here — the computer and the DGO on it stay as they are")}">${L("מחיקת ההצהרה", "Delete the declaration")}</button></div></div>
    <div class="meta">
      <div><div class="k">${L("דומיין", "Domain")}</div><div class="v mono small">${esc(o.domain)}</div></div>
      <div><div class="k">${L("גרסה מוצהרת", "Declared version")}</div><div class="v">${behind ? `<span class="pill warn" title="${esc(o.source.commit)}">${L("שונה מכאן", "Differs from here")}</span>` : versionCell(o.source?.commit)}</div></div>
      <div><div class="k">${L("הפעלה אחרונה", "Last start")}</div><div class="v small">${when(r.ended || r.started)}</div></div>
      <div><div class="k">${L("קונטיינרים", "Containers")}</div><div class="v">${r.health ? L(`${esc(r.health.healthy)}/${esc(r.health.total)} בריאים`, `${esc(r.health.healthy)}/${esc(r.health.total)} healthy`) : "—"}</div></div>
    </div>
    ${behind ? `<div class="small" style="margin-top:8px"><span class="link" data-upgrade="${esc(o.id)}" title="${esc(CTX.home.commit)}">${L("שדרוג לגרסה של הלשכה הזו", "Upgrade to this DGO's version")}</span></div>` : ""}
  </div>`;
}

// ── THE DGO MAP (DGO-1006) ────────────────────────────────────────────────────────────────────────
// The owner, 2026-10-22: «I will be able to see the three groups, and then every DGO in every group and
// every app we have access to … how everything is connected, where does everything run». One read of
// /api/map; the view is an ADDRESS — the PATH `map/<office>/<app>`, the way every screen of this app is
// one (`showRoute`): the console carries a frame's path into its own address and drops a fragment, so a
// `#map` would not survive a reload or a sent link there (the second reader of DGO-1006).
let MAP = null, MAP_LOADING = null;
const MAP_DIR = { use: L("חד-כיווני: משתמשים כאן ביישומים שלה", "One way: we use its apps here"), serve: L("חד-כיווני: היא משתמשת ביישומים מכאן", "One way: it uses the apps from here"), both: L("דו־כיווני", "Both ways") };
// The words are THIS office's view (as the pairing list's: pair_api.listing mirrors it), but /api/link carries a
// link's `direction` as the FAR office's own record holds it — its role (declaration.py: `serve` = it serves this
// office, so its apps are used HERE). Read through the mirror (DGO-2026): the map said Exampleu and EXF «use the apps
// from here», when the MacBook uses their apps and they see nothing of ours.
const mapDir = (d) => MAP_DIR[d === "serve" ? "use" : d === "use" ? "serve" : d] || "";
const mapRoute = () => {
  let id = "";
  try { id = routeOf(); } catch (_) { return null; }            // a malformed `%` in the address is no route
  if (id !== "map" && !id.startsWith("map/")) return null;
  const [, office = "", app = ""] = id.split("/");
  return { office, app };
};
const goMap = (office, app) => {
  showRoute(["map", office, app].filter(Boolean).map((p, i) => (i ? encodeURIComponent(p) : p)).join("/"), false);
  showMap();
};
// each part isolated: a Hebrew count beside an English system name reorders itself in a right-to-left line
const mapMachine = (m) => [m && m.os, m && m.cores ? L(`${m.cores} ליבות`, `${m.cores} cores`) : "", m && m.memory_gb ? `${m.memory_gb}GB` : ""]
  .filter(Boolean).map((p) => `<bdi>${esc(p)}</bdi>`).join(" · ");

async function showMap() {
  document.body.classList.toggle("mapmode", !!mapRoute());
  if (!mapRoute()) return;
  if (!MAP) {
    $("map").innerHTML = `<div class="spin">${L("טוען…", "Loading…")}</div>`;
    // ONE read in flight: a second call while it loads waits for the same answer
    MAP_LOADING = MAP_LOADING || api("api/map").finally(() => { MAP_LOADING = null; });
    try { MAP = await MAP_LOADING; }
    catch (e) { $("map").innerHTML = `<div class="callout bad" id="mapFailed"><b>${L("המפה לא נטענה:", "The map did not load:")}</b> ${esc(e.message)}</div>`; return; }
  }
  const r = mapRoute();                 // the address NOW — it may have moved while the map loaded
  if (!r) return;
  $("mapAt").innerHTML = `${L("נקרא", "Read at")} ${when(MAP.at)}`;
  renderMap(r);
}

function renderMap(r) {
  const home = MAP.home || {};
  const own = home.herd || "";
  const nodes = [{ office: home.id, label: home.label || home.id, label_en: home.label_en, herd: own, home: true, state: "up",
                   apps: home.apps || [], machine: home.machine || {}, commit: home.commit || "", shared: [] },
                 ...(MAP.items || []).map((i) => ({ ...i, herd: i.herd || own })),
                 // the herd file's client offices no link reaches HERE (DGO-2026), each in its own herd
                 ...(MAP.clients || []).map((i) => ({ ...i, herd: i.herd || own }))];
  const sel = nodes.find((n) => n.office === r.office) || nodes[0];
  const names = [...new Set(nodes.map((n) => n.herd))]
    .sort((a, b) => (a === own ? -1 : b === own ? 1 : a.localeCompare(b, L("he", "en"))));
  const herds = names.map((h) => {
    const group = nodes.filter((n) => n.herd === h);
    const ext = h !== own;
    const dirs = [...new Set(group.filter((n) => !n.home).map((n) => mapDir(n.direction)))].filter(Boolean);
    const line = ext ? `${L("הקישור אליו:", "The link to it:")} ${dirs.join(" · ") || L("עוד אין", "none yet")}` : L("העדר של הלשכה הזאת, והקישורים שלה אל כל לשכה בו", "This DGO's herd, and its links to every DGO in it");
    const count = group.length === 1 ? L("לשכה אחת", "one DGO") : L(`<span class="num">${group.length}</span> לשכות`, `<span class="num">${group.length}</span> DGOs`);
    return `<section class="hpanel${ext ? " ext" : ""}">
      <div class="hpanel-h"><h4>${esc(h || L("העדר של הלשכה הזאת", "This DGO's herd"))}</h4>
        <span class="small muted">${ext ? L("עדר חיצוני", "An external herd") : L("העדר שלנו", "Our herd")} · ${count}</span></div>
      <div class="hlink">${esc(line)}</div>
      <div class="ogrid">${group.map((n) => mapNode(n, n === sel)).join("")}</div></section>`;
  }).join("");
  $("map").innerHTML = `<div class="map"><div class="map-herds">${herds}</div>${mapSide(sel, r.app, own)}</div>`;
}

// A client's server, as THIS office's «מחשבים» knows it (DGO-2026): the herd file names its address, and the
// computers app says whether this office has it and what its last check said.
const SERVER_HE = { ok: L("עונה", "Answers"), needs_action: L("צריך פעולה", "Needs action"), error: L("לא עונה", "Not answering"), no_ssh: L("אין בו SSH", "Has no SSH") };
const mapServer = (s) => !s || !s.host ? "" : s.id
  ? `${L("השרת", "Server")} ${s.host} · ${L("במחשבים:", "in Computers:")} ${SERVER_HE[s.state] || L("עוד לא נבדק", "not checked yet")}`
  : `${L("השרת", "Server")} ${s.host} · ${L("עוד לא במחשבים של הלשכה הזאת", "not in this DGO's Computers yet")}`;

function mapNode(n, on) {
  // a client linked through another office of ours (its herd-file line's `by`) is not «not linked» — on vps1's map
  // Exampleu is linked, through the MacBook
  const [cls, text] = n.home ? ["ok", L("הלשכה הזאת", "This DGO")]
    : n.state === "unlinked" && (n.via || []).length ? ["unset", `${L("מקושרת דרך", "Linked through")} ${n.via.join(" · ")}`]
    : (STATE_HE[n.state] || STATE_HE.unknown);
  const mark = officeMark(n);
  const link = n.home ? L("מכאן מסתכלים", "Seen from here") : n.state === "unlinked" ? (mapServer(n.server) || L("אין עדיין קישור", "No link yet"))
    : [mapDir(n.direction), n.transport ? n.transport.toUpperCase() : ""].filter(Boolean).join(" · ");
  const apps = (n.apps || []).filter((a) => !a.hidden).length;
  return `<button type="button" class="onode${n.home ? " home" : ""}" data-mnode="${esc(n.office)}" aria-pressed="${on}"${mark.hue}
      title="${L("פתיחת הפרטים של", "Open the details of")} ${esc(officeName(n, n.office))}">
    <span class="top"><span class="nm">${mark.animal}${esc(officeName(n, n.office))}</span><span class="pill ${cls}">${text}</span></span>
    <span class="ln${n.state === "up" ? " ok" : ""}">${esc(link)}</span>
    ${n.state === "unlinked" ? "" /* no link yet: nothing given, no machine — its server line above says it all */
      : `<span class="ft"><span>${mapMachine(n.machine) || L("המחשב לא נמסר לכאן", "The computer was not reported here")}</span><span>${apps === 1 ? L("יישום אחד", "one app") : L(`<span class="num">${apps}</span> יישומים`, `<span class="num">${apps}</span> apps`)}</span></span>`}
  </button>`;
}

function mapSide(n, appId, own) {
  const m = n.machine || {};
  const cell = (k, v) => `<div><div class="k">${k}</div><div class="v">${v}</div></div>`;
  const apps = (n.apps || []).filter((a) => !a.hidden);
  const app = apps.find((a) => a.alias === appId);
  const commit = String(n.commit || "");          // another office's catalog: not promised to be text
  const chips = apps.map((a) => `<button type="button" class="achip" data-mapp="${esc(a.alias === appId ? "" : a.alias)}"
      data-moffice="${esc(n.office)}" aria-pressed="${a.alias === appId}" title="${esc(a.desc || a.title)}">${mIcon(a.icon)}${esc(a.title || a.alias)}</button>`).join("");
  const box = app ? `<div class="appbox">
      <div class="hpanel-h"><h5>${esc(app.title || app.alias)}</h5><span class="tok">${esc(app.alias)}</span></div>
      <div>${esc(app.desc || L("היישום לא מסר תיאור", "The app gave no description"))}</div>
      <div class="meta">${cell(L("רץ על", "Runs on"), esc(officeName(n, n.office)))}${cell(L("גרסה", "Version"), versionCell(commit))}
        ${cell(L("דלת API", "API door"), app.api ? L("יש — סוכן ו-CLI מלשכה מקושרת", "Yes — an agent and the CLI from a linked DGO") : L("מסך בלבד", "Screen only"))}${cell(L("מי רואה אותו", "Who sees it"), n.herd === own ? L("הלשכות של העדר", "The herd's DGOs") : L("רק אנחנו, דרך הקישור", "Only us, through the link"))}</div></div>`
    : `<div class="small muted">${L("בחרו יישום כדי לראות מה יש בו, באיזו גרסה הוא רץ ואם יש לו דלת API.", "Choose an app to see what is in it, which version it runs and whether it has an API door.")}</div>`;
  const hops = (n.shared || []).map((s) => `<div class="hop"><b>${esc(officeName(s, s.office))}</b> ${L("נתנה לה:", "gave it:")} ${esc((s.apps || []).map((a) => a.title || a.alias).join(" · ") || L("כלום", "nothing"))}</div>`).join("");
  return `<aside class="map-side" aria-label="${L("פרטי הלשכה שנבחרה", "The chosen DGO's details")}">
    <div class="hpanel-h"><h4>${esc(officeName(n, n.office))}</h4><span class="pill ${n.herd === own ? "ok" : "unset"}">${esc(n.herd || L("העדר של הלשכה הזאת", "This DGO's herd"))}</span></div>
    <div class="meta">
      ${cell(L("המחשב", "Computer"), esc([m.hostname, m.arch].filter(Boolean).join(" · ") || L("לא נמסר לכאן", "Not reported here")))}
      ${cell(L("מערכת ומשאבים", "System and resources"), mapMachine(m) || L("לא נמסר לכאן", "Not reported here"))}
      ${cell(L("גרסה", "Version"), n.home ? (commit ? `<span title="${esc(commit)}">${L("הגרסה של כאן", "The version here")}</span>` : L("לא נמסרה", "Not reported")) : versionCell(commit))}
      ${cell(L("הקישור", "The link"), n.home ? L("הלשכה הזאת", "This DGO") : esc([mapDir(n.direction), n.transport ? n.transport.toUpperCase() : ""].filter(Boolean).join(" · ") || "—"))}
      ${n.home ? "" : cell(L("הכתובת", "Address"), n.endpoint ? `<span class="tok">${esc(n.endpoint)}</span>` : n.state === "unlinked" ? ((n.via || []).length ? `${L("דרך", "Through")} ${esc(n.via.join(" · "))}` : L("אין עדיין קישור", "No link yet")) : L("דרך לשכה אחרת", "Through another DGO"))}
      ${n.server && n.server.host ? cell(L("השרת", "Server"), `<span class="tok">${esc(n.server.host)}</span> · ${n.server.id
        ? `${esc(n.server.label || n.server.id)}: ${esc(SERVER_HE[n.server.state] || L("עוד לא נבדק", "not checked yet"))}${n.server.reason ? ` — ${esc(n.server.reason)}` : ""}`
        : L("עוד לא במחשבים של הלשכה הזאת", "not in this DGO's Computers yet")}`) : ""}
    </div>
    <div class="hpanel-h"><h5>${L("היישומים שהיא נותנת", "The apps it gives")} · <span class="num">${apps.length}</span></h5></div>
    <div class="achips">${chips || `<span class="small muted">${L("לא נותנת כלום לכאן", "Gives nothing here")}</span>`}</div>
    ${box}
    ${hops ? `<h5>${L("צעד אחד הלאה — מה לשכות אחרות נתנו לה", "One step further — what other DGOs gave it")}</h5><div class="hops">${hops}</div>` : ""}
  </aside>`;
}

document.addEventListener("click", (ev) => {
  const node = ev.target.closest("[data-mnode]");
  if (node) { goMap(node.dataset.mnode); return; }
  const chip = ev.target.closest("[data-mapp]");
  if (chip) { goMap(chip.dataset.moffice, chip.dataset.mapp); return; }
  if (ev.target.closest("#btnMap")) { goMap(); return; }
  if (ev.target.closest("#btnMapList")) { showRoute("", false); showMap(); }
});
window.addEventListener("popstate", showMap);

function fillForm(o) {
  EDIT = o;
  $("dlgTitle").textContent = o ? `${L("עריכה", "Edit")} — ${o.label || o.id}` : L("לשכה חדשה", "New DGO");
  $("fId").value = o?.id || ""; $("fId").disabled = !!o;
  $("fLabel").value = o?.label || "";
  $("fMachine").innerHTML = (CTX.machines || []).map((m) =>
    `<option value="${esc(m.id)}">${esc(m.label)} — ${esc(m.account_hint || m.host)}${m.status && m.status !== "ok" ? L(" (לא זמין)", " (not available)") : ""}${m.memory ? ` · ${esc(m.memory.total_mb || "")}MB` : ""}</option>`).join("")
    || `<option value="">${L("אין מחשבים מחוברים — הוסף ביישום מחשבים", "No linked computers — add one in the Computers app")}</option>`;
  if (o) $("fMachine").value = o.machine;
  $("fPath").value = o?.path || "";
  $("fDomain").value = o?.domain || "";
  $("domList").innerHTML = (CTX.domains || []).map((d) => `<option value="office.${esc(d.name)}">`).join("");
  const h = CTX.home || {};
  $("fRepo").value = o?.source?.repo || h.repo || "";
  $("fBranch").value = o?.source?.branch || h.branch || "";
  $("fCommit").value = o?.source?.commit || h.commit || "";
  $("fAccount").innerHTML = `<option value="">${L("ללא (מאגר ציבורי)", "None (a public repository)")}</option>` + (CTX.git_accounts || []).map((a) =>
    `<option value="${esc(a.id)}">${esc(a.label)}${a.ok === false ? L(" (לא תקין)", " (not working)") : ""}</option>`).join("");
  $("fAccount").value = o ? (o.source?.account || "") : ((CTX.git_accounts || []).find((a) => a.ok) || {}).id || "";
  const want = o?.apps || {};
  const placed = new Set(o?.placement || []);
  $("fApps").innerHTML = (CTX.apps || []).map((a) => {
    const on = a.id in want ? want[a.id] === "enabled" : (a.core || a.enabled);
    // "מוצג כאן": the app runs on THAT office and keeps its tile in the home console. It is a
    // property of an app this office runs, which is why the box only makes sense next to a checked
    // one — and why the server refuses a placement for an app that is disabled there.
    const place = `<label class="place" title="${L("רץ על הלשכה הזו, ונשאר מוצג ופתוח בלשכה שאתה נמצא בה", "Runs on that DGO, and stays shown and open in the DGO you are in")}"><input type="checkbox" data-place="${esc(a.id)}" ${placed.has(a.id) ? "checked" : ""} ${a.core ? "disabled" : ""}> ${L("מוצג כאן", "Shown here")}</label>`;
    return `<label class="${a.core ? "core" : ""}"><input type="checkbox" data-app="${esc(a.id)}" ${on ? "checked" : ""} ${a.core ? "disabled" : ""}>
      ${esc(typeof a.title === "object" ? L(a.title.he || a.title.en, a.title.en || a.title.he) : a.title)} <span class="muted mono">${esc(a.memory || "")}</span>${a.core ? "" : place}</label>`;
  }).join("") || `<span class="muted small">${L("רשימת היישומים אינה זמינה", "The list of apps is not available")}</span>`;
  $("fReplace").checked = !!o?.engine?.replace_docker;
  $("dlgErr").innerHTML = ""; $("inspectOut").innerHTML = "";
  $("dlg").classList.remove("hidden");
}

function formBody() {
  const apps = {};
  document.querySelectorAll("#fApps input[data-app]:not([disabled])").forEach((c) => { apps[c.dataset.app] = c.checked ? "enabled" : "disabled"; });
  return {
    id: $("fId").value.trim(), label: $("fLabel").value.trim(), machine: $("fMachine").value,
    path: $("fPath").value.trim(), domain: $("fDomain").value.trim().toLowerCase(),
    source: { repo: $("fRepo").value.trim(), branch: $("fBranch").value.trim(), commit: $("fCommit").value.trim(), account: $("fAccount").value || null },
    apps, engine: { replace_docker: $("fReplace").checked },
    // A placement is only meaningful for an app that runs there; an unchecked app drops out here
    // rather than being refused by the server after the fact.
    placement: [...document.querySelectorAll("#fApps input[data-place]")]
      .filter((c) => c.checked && !c.disabled && apps[c.dataset.place] === "enabled")
      .map((c) => c.dataset.place),
  };
}

async function save(andRun) {
  $("dlgErr").innerHTML = "";
  try {
    const b = formBody();
    const res = EDIT ? await post(`api/office/${EDIT.id}`, b, "PUT") : await post("api/office", b);
    $("dlg").classList.add("hidden");
    await loadList();
    if (andRun) await run(res.office.id);
  } catch (e) { $("dlgErr").innerHTML = `<div class="callout bad"><b>${L("לא נשמר:", "Not saved:")}</b> ${esc(e.message)}</div>`; }
}

async function inspect() {
  const machine = $("fMachine").value, path = $("fPath").value.trim() || `/opt/digital-office/${$("fId").value.trim()}`;
  $("inspectOut").innerHTML = `<span class="muted">${L("בודק…", "Checking…")}</span>`;
  try {
    const r = await post("api/inspect", { machine, path });
    if (!r.exists) { $("inspectOut").innerHTML = `<div class="callout">${L("אין לשכה ב־", "No DGO in ")}<span class="mono">${esc(path)}</span> ${L("— תותקן חדשה.", "— a new one will be installed.")}</div>`; return; }
    if (r.domain) $("fDomain").value = r.domain;
    if (r.repo) $("fRepo").value = r.repo.replace(/https:\/\/[^@/]+@/, "https://");
    Object.entries(r.apps || {}).forEach(([k, v]) => { const c = document.querySelector(`#fApps input[data-app="${k}"]`); if (c && !c.disabled) c.checked = v === "enabled"; });
    $("inspectOut").innerHTML = `<div class="callout ok"><b>${L("נמצאה לשכה קיימת", "An existing DGO was found")}</b> — ${L("דומיין", "domain")} <span class="mono">${esc(r.domain)}</span>, ${L("גרסה:", "version:")} ${versionCell(r.commit)}${r.branch && r.branch !== "HEAD" ? `${L(", בענף", ", on branch")} <bdi>${esc(r.branch)}</bdi>` : r.branch === "HEAD" ? L(", מנותקת מענף", ", detached from any branch") : ""}. ${L("היישומים שמופעלים שם סומנו. הגרסה המוצהרת נשארת זו שבחרת — הפעלה תשדרג אליה; שינויים מקומיים יישמרו ב־git stash, ה־.env וה־volumes נשמרים.", "The apps enabled there are ticked. The declared version stays the one you chose — a start upgrades to it; local changes are kept in git stash, and the .env and the volumes are kept.")}</div>`;
    if (!$("fPath").value.trim()) $("fPath").value = path;
  } catch (e) { $("inspectOut").innerHTML = `<div class="callout bad">${esc(e.message)}</div>`; }
}

function renderRun(run) {
  if (!run) { $("runSteps").innerHTML = `<div class="muted">${L("עדיין לא הופעלה.", "Not started yet.")}</div>`; return; }
  $("runSteps").innerHTML = (CTX?.steps || []).map((s) => {
    const st = run.steps?.[s.id] || {};
    const txt = st.result?.summary || st.error?.reason || "";
    return `<div class="step ${esc(st.status)}"><span class="t">${esc(s.title)}</span><span class="s">${esc(txt)}</span>${pill(st.status)}</div>`;
  }).join("");
  const failed = Object.values(run.steps || {}).find((s) => s.status === "failed");
  $("runErr").innerHTML = failed?.error ? `<div class="callout bad"><b>${esc(failed.error.reason)}</b><div>${esc(failed.error.action || "")}</div>
     ${failed.error.detail ? `<pre class="out err" style="margin-top:8px">${esc(failed.error.detail)}</pre>` : ""}</div>` : "";
}

async function pollRun() {
  if (!RUN_OFFICE) return;
  try {
    const { run } = await api(`api/office/${RUN_OFFICE}/run?since=${LOG_OFF}`);
    renderRun(run);
    if (run?.log?.length) {
      const pre = $("runLog"), atEnd = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30;
      pre.textContent += run.log.map((l) => l.line).join("\n") + "\n";
      if (pre.textContent.length > 200000) pre.textContent = pre.textContent.slice(-150000);
      if (atEnd) pre.scrollTop = pre.scrollHeight;
      LOG_OFF = run.log_offset;
    }
    if (run?.status === "running") { POLL = setTimeout(pollRun, 3000); } else { loadList(); }
  } catch (_) { POLL = setTimeout(pollRun, 6000); }
}

function openRun(oid) {
  clearTimeout(POLL); RUN_OFFICE = oid; LOG_OFF = 0; $("runLog").textContent = "";
  $("runTitle").textContent = L(`הלשכה ${oid}`, `DGO ${oid}`);
  $("runDlg").classList.remove("hidden");
  pollRun();
}

async function run(oid) {
  try { await post(`api/office/${oid}/converge`, {}); } catch (e) { if (e.status !== 409) { alertBox(e.message); return; } }
  openRun(oid);
}

// A removal is asked through the office's question, with the facts of what goes — and the question
// does it (`run`): its button is busy while the request runs, a refusal is said IN the question,
// and the list is reloaded on success so the effect is visible.
const askRemoval = async (q) => { if (await binaAsk({ danger: true, ...q })) await loadList().catch((e) => alertBox(e.message)); };
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape") document.querySelectorAll(".modal-ov:not(.hidden)").forEach((m) => m.classList.add("hidden"));
});

function alertBox(msg) { $("alerts").innerHTML = `<div class="callout bad"><b>${L("שגיאה:", "Error:")}</b> ${esc(msg)}</div>`; }

document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("[data-close],[data-run],[data-edit],[data-log],[data-forget],[data-upgrade],[data-login],[data-unpair],[data-more],[data-terms],[data-take]");
  if (!t) return;
  if (t.dataset.more !== undefined) { t.closest(".chips").classList.add("all"); return; }
  if (t.dataset.terms) return openGive(t.dataset.terms);
  if (t.dataset.take) {
    const on = t.dataset.on === "1";
    t.disabled = true;
    try {
      await post("api/pair/terms", { office: t.dataset.take, take: on });
      binaTell(on ? L("הרשימה התבקשה, והיישומים יופיעו בתוך דקה", "The list was asked for, and the apps appear within a minute") : L("היישומים ירדו מהקונסול", "The apps left the console"), "ok");
    } catch (e) { alertBox(e.message); }
    return loadList().catch((e) => alertBox(e.message));
  }
  if (t.dataset.close !== undefined) { t.closest(".modal-ov").classList.add("hidden"); if (t.closest("#runDlg")) { clearTimeout(POLL); RUN_OFFICE = null; } return; }
  if (t.dataset.run) return run(t.dataset.run);
  if (t.dataset.log) return openRun(t.dataset.log);
  if (t.dataset.login) return revealLogin(t.dataset.login, t);
  if (t.dataset.edit) { const o = await api(`api/office/${t.dataset.edit}`); return fillForm(o); }
  if (t.dataset.upgrade) {
    const o = await api(`api/office/${t.dataset.upgrade}`);
    await post(`api/office/${o.id}`, { source: { ...o.source, commit: CTX.home.commit, branch: CTX.home.branch } }, "PUT");
    return run(o.id);
  }
  if (t.dataset.unpair) {
    return askRemoval({
      title: L(`לבטל את הצימוד עם «${t.dataset.label}»?`, `Unpair from “${t.dataset.label}”?`), ok: L("ביטול הצימוד", "Unpair"),
      body: L("יוסרו מהלשכה הזו: רשומת הצימוד, אסימון הקישור, העמית במנהרה — והאריחים שלה בקונסול (עד דקה).\n"
        + "הלשכה השנייה מסירה את הצד שלה באותה פעולה אצלה.",
        "Removed from this DGO: the pairing record, the link token, the tunnel peer — and its tiles in the console (within a minute).\n"
        + "The other DGO removes its own side in the same act."),
      facts: t.dataset.fp && [[L("טביעת זהות", "Fingerprint"), t.dataset.fp]],
      run: async () => {
        // the pair IS removed when this answers; what may still have failed is the compile that takes
        // her tiles off the console — said on the screen, not as a refusal of the unpairing
        const out = await api(`api/pair/${t.dataset.unpair}`, { method: "DELETE" });
        if (out.compiled && !out.compiled.ok) alertBox(L(`הצימוד הוסר, אבל האריחים של ${t.dataset.label} עוד בקונסול — ההידור לא הצליח${out.compiled.tail ? ": " + out.compiled.tail : ""}. ההפעלה הבאה של הלשכה מסירה אותם.`,
          `The pairing was removed, but ${t.dataset.label}'s tiles are still in the console — the compile failed${out.compiled.tail ? ": " + out.compiled.tail : ""}. The DGO's next start removes them.`));
      },
    });
  }
  if (t.dataset.forget) {
    return askRemoval({
      title: L(`למחוק את ההצהרה של «${t.dataset.label || t.dataset.forget}»?`, `Delete the declaration of “${t.dataset.label || t.dataset.forget}”?`), ok: L("מחיקת ההצהרה", "Delete the declaration"),
      body: L("ההצהרה נמחקת מכאן בלבד.\nהמחשב והלשכה שרצה עליו נשארים כמו שהם.", "The declaration is deleted from here only.\nThe computer and the DGO running on it stay as they are."),
      run: () => api(`api/office/${t.dataset.forget}`, { method: "DELETE" }),
    });
  }
});
/* ── the screen in the address bar (the console's route contract) ────────────────────────────────
   The tail of the console's hash is this app's own URL — `#/m/dgo-extend/<id>` is
   `/a/dgo-extend/<id>` — and the shell mirrors whatever this page's URL says, so nothing here talks
   to the console. One screen of this app is worth an address: the DECLARATION of a linked office
   (`fillForm`); `/` is the list of them. The route holds the office's ID, and the reader resolves it
   against the list the app already reads (`api/office`) — the id is what a person copies, and the
   object it names is looked up rather than baked into the link.
   See context/dgo/build-your-first-app.md § "the address is the state". */
const MOUNT = new URL(document.baseURI).pathname.replace(/\/+$/, "");
const routeOf = () => {
  const p = location.pathname;
  if (!MOUNT) return p === "/" ? "" : p.replace(/^\/+/, "");
  if (p === MOUNT || p === MOUNT + "/") return "";
  return p.startsWith(MOUNT + "/") ? decodeURIComponent(p.slice(MOUNT.length + 1)) : "";
};
const showRoute = (route, replace) => {
  const next = MOUNT + (route ? "/" + route : "/");
  if (location.pathname + location.search !== next) history[replace ? "replaceState" : "pushState"]({}, "", next);
};
async function applyRoute() {
  const id = routeOf();
  if (!id || mapRoute()) return;          // `map/…` is the map's address, not a declaration's
  try {
    const { items } = await api("api/office");
    const hit = (items || []).find((o) => String(o.id) === id);
    if (hit) fillForm(hit);
  } catch (e) {
    /* the list is the source: a read that failed leaves the screen exactly as it is */
  }
}
window.addEventListener("popstate", applyRoute);
// opening a declaration writes the address (`fillForm` is called from the list and from «+», so the
// one function is wrapped instead of teaching each call site about the URL)
const formWithoutRoute = fillForm;
fillForm = function (o) { formWithoutRoute(o); showRoute(o && o.id ? String(o.id) : "", true); };

$("btnAdd").onclick = () => fillForm(null);
$("btnSave").onclick = () => save(false);
$("btnSaveRun").onclick = () => save(true);
$("btnInspect").onclick = inspect;
$("useHome").onclick = () => { $("fCommit").value = CTX.home.commit || ""; $("fBranch").value = CTX.home.branch || ""; };
$("fId").oninput = () => { if (!EDIT) $("fPath").placeholder = `/opt/digital-office/${$("fId").value.trim() || "…"}`; };
$("btnRefresh").onclick = () => { MAP = null; boot(); showMap(); };
$("btnRename").onclick = () => {
  $("fName").value = SELF?.named ? SELF.label : "";
  $("fName").placeholder = SELF?.id || "";
  $("renameErr").innerHTML = "";
  $("renameDlg").classList.remove("hidden");
  $("fName").focus();
};
$("btnRenameSave").onclick = async () => {
  const btn = $("btnRenameSave");
  btn.disabled = true; btn.textContent = L("שומר…", "Saving…");
  try { await post("api/pair/home", { label: $("fName").value }); $("renameDlg").classList.add("hidden"); await loadSelf(); }
  catch (e) { $("renameErr").innerHTML = `<div class="callout bad">${esc(e.message)}</div>`; }
  finally { btn.disabled = false; btn.textContent = L("שמירה", "Save"); }
};
$("fName").addEventListener("keydown", (ev) => { if (ev.key === "Enter") $("btnRenameSave").click(); });

// WHAT THIS OFFICE GIVES. `all` ticks every box and locks them (it also covers apps installed later,
// which no list of boxes can show); `some` is exactly the ticked ones; `none` hides the list.
let GIVE_FOR = "";                       // "" — what everyone gets; else the one office the dialog chooses for
function renderGive() {
  const mode = $("giveMode").value;
  if (GIVE_FOR) {
    const list = (GIVING?.only || {})[GIVE_FOR], open = (GIVING?.apps || []).filter((a) => a.given || !GIVING.chosen);
    $("giveAppsBox").classList.toggle("hidden", mode === "none");
    $("giveHint").textContent = mode === "same" ? L("כל שינוי במה שהלשכה הזאת נותנת יגיע גם לשם, כולל יישומים שיותקנו בעתיד.", "Every change in what this DGO gives reaches it too, apps installed later included.")
      : mode === "some" ? L("יישום שיותקן בעתיד לא יגיע לשם עד שיסומן כאן.", "An app installed later does not reach it until it is ticked here.")
        : L("הקישור נשאר, אבל לא יוצג שם אף יישום מכאן.", "The link stays, but it is shown no app from here.");
    $("giveApps").innerHTML = appTicks(open, (b) => (mode === "same" || !list ? !b.held : b.names.some((n) => list.includes(n))), mode === "same", (b) => {
      const now = list && !list.includes(b.tiles[0].app) ? b.tiles.filter((t) => list.includes(t.alias)) : b.tiles;
      return now.length && now.length < b.tiles.length ? ` <span class="muted">${L("(כעת רק ", "(now only ")}${esc(now.map(appName).join(" · "))})</span>` : "";
    }) || `<span class="muted small">${L("ללשכה הזאת אין יישומים לתת", "This DGO has no apps to give")}</span>`;
    return;
  }
  $("giveAppsBox").classList.toggle("hidden", mode === "none");
  // "nothing" closes the doors for machines too (the writer reads it as nothing at all): said here,
  // with their number, before anyone saves — a door closed by accident cuts another office's workflow
  const doors = (GIVING?.doors || []).length;
  $("giveHint").textContent = mode === "none"
    ? L("הקישורים נשארים, אבל הלשכות המחוברות לא יראו אף יישום של הלשכה הזאת.", "The links stay, but the linked DGOs will not see any app of this DGO.")
      + (doors ? (doors === 1 ? L(" גם הדלת היחידה למכונות שהיא נותנת תיסגר.", " The one door for machines it gives closes too.")
        : L(` גם ${doors} הדלתות למכונות שהיא נותנת ייסגרו.`, ` The ${doors} doors for machines it gives close too.`)) : "")
    : mode === "some" ? L("יישום שיותקן בעתיד לא יינתן עד שיסומן כאן.", "An app installed later is not given until it is ticked here.") : "";
  $("giveApps").innerHTML = appBoxes(GIVING?.apps || []).map((b) =>
    `<label><input type="checkbox" data-give="${esc(b.alias)}" ${mode === "all" || b.given ? "checked" : ""} ${mode === "all" ? "disabled" : ""}>
      ${esc(b.name)}</label>`).join("")
    || `<span class="muted small">${L("ללשכה הזאת אין יישומים לתת", "This DGO has no apps to give")}</span>`;
}
// one dialog, two questions: what everyone connected gets (the office's own card), and what ONE of them gets (its card)
async function openGive(oid) {
  // asked for the one office the dialog is about: which of the apps reach it only by name is that office's own answer
  try { GIVING = await api("api/pair/giving" + (oid ? "?office=" + encodeURIComponent(oid) : "")); } catch (e) { return alertBox(e.message); }
  GIVE_FOR = oid || "";
  const card = oid && document.querySelector(`[data-unpair="${CSS.escape(oid)}"]`);
  const name = card ? card.dataset.label : oid;
  $("giveTitle").textContent = oid ? L(`מה «${name}» מקבל מכאן`, `What “${name}” gets from here`) : L("מה הלשכה הזאת נותנת", "What this DGO gives");
  $("giveNote").classList.toggle("hidden", !!oid);
  // «all» is what everyone gets; «same» is the one office's «like everyone»
  for (const o of $("giveMode").options) o.hidden = o.disabled = o.value === (oid ? "all" : "same");
  const list = (GIVING.only || {})[oid];
  $("giveMode").value = oid ? (!list ? "same" : list.length ? "some" : "none")
    : GIVING.mode === "none" && !GIVING.chosen ? "all" : (GIVING.mode || "all");
  $("giveErr").innerHTML = "";
  renderGive();
  $("giveDlg").classList.remove("hidden");
}
$("btnGive").onclick = () => openGive("");
$("giveMode").onchange = renderGive;
$("btnGiveSave").onclick = async () => {
  const btn = $("btnGiveSave");
  btn.disabled = true; btn.textContent = L("שומר…", "Saving…");
  const apps = [...document.querySelectorAll("#giveApps input[data-give]:checked")].map((c) => c.dataset.give);
  try {
    const out = GIVE_FOR ? await post("api/pair/terms", { office: GIVE_FOR, give: $("giveMode").value, apps })
      : await post("api/pair/giving", { mode: $("giveMode").value, apps });
    $("giveDlg").classList.add("hidden");
    // saved, and the doors did not follow: said, because until they do an app taken away may still open
    const r = out.render || {}, bad = (r.rendered || []).find((x) => x.ok === false);
    const why = r.ok === false ? r.error || r.reason || "?" : (r.proxy || {}).refused || (bad && (bad.reason || bad.office));
    if (why) alertBox(L("הבחירה נשמרה, אבל הדלתות של הקישור לא עודכנו: ", "The choice was saved, but the link's doors were not updated: ") + why);
    GIVES = undefined;                                  // what was given before this choice is not drawn after it
    await Promise.all([loadSelf(), loadList()]);
  }
  catch (e) { $("giveErr").innerHTML = `<div class="callout bad">${esc(e.message)}</div>`; }
  finally { btn.disabled = false; btn.textContent = L("שמירה", "Save"); }
};

// JOINING BY DECLARATION (join_api.py). Two halves on one card: the offices that join THIS one through
// its link door (the requests a person approves here, and the invites that need no person), and this
// office's own declared join (DGO_JOIN) — waiting, joined, refused. The card stays hidden where neither
// applies: an office with no door and no declaration has nothing to show here.
const JOIN_STATE = { waiting: ["warn", L("ממתינה לאישור", "Waiting for approval")], joined: ["ok", L("מצורפת", "Joined")], refused: ["bad", L("נדחתה", "Refused")],
  failed: ["bad", L("נכשלה — מנסה שוב", "Failed — trying again")], invalid: ["bad", L("ההצהרה אינה תקינה", "The declaration is not valid")], asking: ["warn", L("מבקשת", "Asking")] };
let JOIN = null;
async function loadJoin() {
  let d;
  try { d = await api("api/join"); } catch (_) { $("joinCard").classList.add("hidden"); return; }  // older server
  JOIN = d;
  const door = d.door || {}, me = d.joiner || {};
  const declared = me.state && me.state !== "off";
  // a phone that joined has the office's own card for it: this one is for a join still on its way
  $("joinCard").classList.toggle("hidden", !door.host && (!declared || d.phone && me.state === "joined"));
  $("btnInvite").classList.toggle("hidden", !door.host);
  const left = (t) => Math.max(0, Math.round((t - Date.now() / 1000) / 60));
  const reqs = (d.requests || []).filter((r) => r.state === "pending");
  const invs = (d.invites || []).filter((i) => i.state === "live");
  const [cls, word] = JOIN_STATE[me.state] || ["unset", me.state || ""];
  $("join").innerHTML = `
    ${declared ? `<div class="meta" id="joinSelf">
        <div><div class="k">${L("הלשכה הזאת מצטרפת אל", "This DGO joins")}</div><div class="v"><span class="tok">${esc(me.hub || "")}</span></div></div>
        <div><div class="k">${L("מצב", "State")}</div><div class="v"><span class="pill ${cls}">${esc(word)}</span></div></div>
        <div><div class="k">${L("טביעת זהות להשוואה", "Fingerprint to compare")}</div><div class="v"><span class="tok">${esc(me.fingerprint || "")}</span></div></div>
        <div><div class="k">${L("לפי", "By")}</div><div class="v">${me.declared_by === "screen" ? L("קוד שניתן במסך «צימוד לשכה»", "A code given on the “Pair a DGO” screen")
          : me.declared_by === "env" ? L("שורת <span class=\"tok\">DGO_JOIN</span> ב-.env", "The <span class=\"tok\">DGO_JOIN</span> line in .env")
          : me.declared_by === "app" ? L("יישום הלשכה בטלפון — הדלת של העדר בנויה בו", "The DGO app on the phone — the herd's door is built into it") : ""}</div></div>
      </div>
      ${me.error || me.note ? `<div class="callout subline ${me.error ? "bad" : ""}">${ticks(me.error || me.note)}</div>` : ""}
      ${me.declared_by === "screen" ? `<div class="rowacts subline"><button class="btn ghost sm" id="btnDropCode" type="button"
        title="${L("הלשכה מפסיקה להצטרף לפי הקוד הזה. קישור שכבר נכתב נשאר — מנתקים אותו מהכרטיס של הלשכה ברשימה", "The DGO stops joining by this code. A link already written stays — it is cut from the DGO's card in the list")}">${L("הפסקת ההצטרפות לפי הקוד", "Stop joining by the code")}</button></div>` : ""}` : ""}
    ${door.host ? `<div class="small muted" id="joinDoor">${L("דלת הקישור:", "The link door:")} <span class="tok">${esc(door.url)}</span> ${L("— לשכה שאי אפשר להגיע אליה מצטרפת דרכה, בהזמנה או באישור כאן.", "— a DGO that cannot be reached joins through it, by an invite or by an approval here.")}</div>
      ${reqs.length ? `<table class="table" id="joinRequests"><thead><tr><th>${L("מבקשת", "Asking")}</th><th>${L("טביעת זהות", "Fingerprint")}</th><th>${L("מאיפה", "From")}</th><th>${L("תוקף", "Valid for")}</th><th></th></tr></thead><tbody>
        ${reqs.map((r) => `<tr><td><b>${esc(r.label)}</b> <span class="muted tok">${esc(r.office)}</span></td>
          <td><span class="tok">${esc(r.fingerprint)}</span></td><td><span class="tok">${esc(r.from || "?")}</span></td>
          <td>${left(r.expires_at)} ${L("דק׳", "min")}</td>
          <td class="rowacts"><button class="btn sm" data-approve="${esc(r.rid)}" data-label="${esc(r.label)}" data-fp="${esc(r.fingerprint)}" type="button">${L("אישור", "Approve")}</button>
            <button class="btn ghost sm" data-refuse="${esc(r.rid)}" data-label="${esc(r.label)}" type="button">${L("דחייה", "Refuse")}</button></td></tr>`).join("")}
        </tbody></table>` : `<div class="small muted">${L("אין בקשות הצטרפות ממתינות.", "No join requests are waiting.")}</div>`}
      ${invs.length ? `<table class="table subline" id="joinInvites"><thead><tr><th>${L("הזמנה", "Invite")}</th><th>${L("ללשכה", "For DGO")}</th><th>${L("כיוון", "Direction")}</th><th>${L("שימושים", "Uses")}</th><th>${L("פגה", "Expires")}</th><th></th></tr></thead><tbody>
        ${invs.map((i) => `<tr><td><span class="tok">${esc(i.id)}</span></td><td>${esc(i.office || L("כל לשכה", "Any DGO"))}${i.reusable ? L(" · רב-פעמית", " · reusable") : ""}</td>
          <td>${esc(DIR_HE[i.direction] || i.direction)}${i.apps ? ` · ${i.apps.length ? L("רק ", "only ") + esc(i.apps.join(", ")) : L("בלי יישומים", "no apps")}` : ""}</td><td>${esc(i.uses || 0)}</td><td>${i.expires_at ? when(i.expires_at) : L("לעולם לא", "Never")}</td>
          <td><button class="btn ghost sm" data-revoke="${esc(i.id)}" type="button">${L("ביטול", "Revoke")}</button></td></tr>`).join("")}
        </tbody></table>` : ""}` : ""}`;
}
$("join").addEventListener("click", async (ev) => {
  if (ev.target.closest("#btnDropCode")) {
    if (await binaAsk({ title: L("להפסיק להצטרף לפי הקוד?", "Stop joining by the code?"), ok: L("הפסקה", "Stop"),
      body: L("הלשכה הזאת לא תפנה יותר ללשכה שבקוד. קישור שכבר נכתב נשאר, עם הכרטיס שלו ברשימה.", "This DGO will no longer turn to the DGO in the code. A link already written stays, with its card in the list."),
      run: () => api("api/join/accept", { method: "DELETE" }) })) await loadJoin();
    return;
  }
  const t = ev.target.closest("[data-approve],[data-refuse],[data-revoke]");
  if (!t) return;
  if (t.dataset.approve) {
    const ok = await binaAsk({
      title: L(`לאשר את ההצטרפות של «${t.dataset.label}»?`, `Approve “${t.dataset.label}” joining?`), ok: L("אישור", "Approve"),
      body: L("השוו את טביעת הזהות שלמטה לזו שהלשכה המבקשת מציגה אצלה (בפלט שלה או במסך שלה). אם הן שונות — מישהו באמצע: דחו.\nאחרי האישור היא משלימה את הצימוד בעצמה תוך שניות.",
        "Compare the fingerprint below with the one the asking DGO shows (in its output or on its screen). If they differ, someone is in the middle: refuse.\nAfter the approval it completes the pairing by itself within seconds."),
      facts: [[L("טביעת זהות", "Fingerprint"), t.dataset.fp]],
      run: () => post(`api/join/${t.dataset.approve}/approve`, {}),
    });
    if (ok) { binaTell(L(`«${t.dataset.label}» אושרה`, `“${t.dataset.label}” approved`), "ok"); await Promise.all([loadJoin(), loadList()]).catch((e) => alertBox(e.message)); }
  } else if (t.dataset.refuse) {
    if (await binaAsk({ danger: true, title: L(`לדחות את «${t.dataset.label}»?`, `Refuse “${t.dataset.label}”?`), ok: L("דחייה", "Refuse"),
      body: L("הבקשה נמחקת, והלשכה לא תשאל שוב ברבע השעה הקרובה.", "The request is deleted, and the DGO will not ask again for the next 15 minutes."), run: () => post(`api/join/${t.dataset.refuse}/refuse`, {}) })) await loadJoin();
  } else if (t.dataset.revoke) {
    if (await binaAsk({ danger: true, title: L("לבטל את ההזמנה?", "Revoke the invite?"), ok: L("ביטול ההזמנה", "Revoke the invite"),
      body: L("מי שמחזיק בקוד לא יוכל להצטרף בו יותר. לשכה שכבר הצטרפה בו נשארת מחוברת.", "Whoever holds the code can no longer join with it. A DGO that already joined with it stays linked."),
      run: () => api(`api/invite/${t.dataset.revoke}`, { method: "DELETE" }) })) await loadJoin();
  }
});
$("btnInvite").onclick = () => {
  $("inviteForm").classList.remove("hidden");
  $("inviteOut").classList.add("hidden");
  $("inviteErr").innerHTML = "";
  $("inviteText").value = "";
  $("iGive").value = "same";
  inviteApps();
  $("inviteDlg").classList.remove("hidden");
  $("iOffice").focus();
};
// what the invited office will get (DGO-3724): what everyone gets, or the apps ticked here for it alone. The list is
// written for its name before it is let in, so it needs the name; an app that reaches it only by name starts unticked
async function inviteApps() {
  const some = $("iGive").value === "some", box = $("iApps"), oid = $("iOffice").value.trim();
  $("iGiveBox").classList.toggle("hidden", $("iDirection").value === "use");
  box.classList.toggle("hidden", !some);
  if (!some) return;
  const was = new Map([...box.querySelectorAll("input[data-give]")].map((c) => [c.dataset.give, c.checked]));
  try {
    const g = await api("api/pair/giving" + (oid ? "?office=" + encodeURIComponent(oid) : ""));
    box.innerHTML = appTicks((g.apps || []).filter((a) => a.given || !g.chosen), (b) => (was.has(b.alias) ? was.get(b.alias) : !b.held), false);
  } catch (e) { box.innerHTML = `<span class="muted small wide">${esc(e.message)}</span>`; }
}
$("iGive").onchange = $("iDirection").onchange = inviteApps;
$("iOffice").onchange = () => { $("iApps").innerHTML = ""; inviteApps(); };
$("btnInviteMake").onclick = async () => {
  const btn = $("btnInviteMake");
  btn.disabled = true; btn.textContent = L("יוצר…", "Creating…");
  try {
    const out = await post("api/invite", { office: $("iOffice").value.trim(), direction: $("iDirection").value,
      ttl_seconds: Number($("iTtl").value), reusable: $("iReusable").checked,
      ...($("iGive").value === "some" && $("iDirection").value !== "use"
        ? { apps: [...document.querySelectorAll("#iApps input[data-give]:checked")].map((c) => c.dataset.give) } : {}) });
    // ONE CODE (v04b-101): the bare invite, which the joining office's /connect reads pasted or scanned; the
    // .env line is the same code after `DGO_JOIN=` (said under it). The QR is the vendored encoder's own
    // black-on-white picture, so a camera reads it in any theme.
    $("inviteText").value = out.text;
    const qr = $("inviteQr");
    qr.classList.add("hidden");
    if (typeof qrcode === "function") {
      try {
        const q = qrcode(0, "M"); q.addData(out.text); q.make();
        qr.src = q.createDataURL(Math.max(3, Math.floor(300 / (q.getModuleCount() + 8))), 16);
        qr.classList.remove("hidden");
      } catch (_) { /* a code too long for a QR is still the text below */ }
    }
    $("inviteForm").classList.add("hidden");
    $("inviteOut").classList.remove("hidden");
    $("inviteText").select();
    await loadJoin();
  } catch (e) { $("inviteErr").innerHTML = `<div class="callout bad">${esc(e.message)}</div>`; }
  finally { btn.disabled = false; btn.textContent = L("יצירת הזמנה", "Create the invite"); }
};
$("btnInviteCopy").onclick = async () => {
  try { await navigator.clipboard.writeText($("inviteText").value); binaTell(L("ההזמנה הועתקה", "The invite was copied"), "ok"); }
  catch (_) { $("inviteText").select(); document.execCommand("copy"); }
};

// THE LIST NEVER WAITS FOR THE CONTEXT. The context asks four neighbours and reads this office's own
// checkout; on an office with no door to its own machine that takes its whole timeout, and the list —
// which needs none of it for a paired office — sat on „טוען…” the entire time (seen 2026-10-05).
// Only an INSTALLED office's card reads the context (the machine's name, "differs from here"), so the
// list is drawn again once it lands only when such a card exists.
async function boot() {
  const ctx = loadContext().catch((e) => alertBox(e.message));
  loadSelf().catch((e) => {
    // 409 = the office REFUSES in words (no identity yet: the sentence names the command to run) —
    // a state, shown as one, with the two verbs that would be refused the same way put away.
    // Anything else is a failure to load.
    const refused = e.status === 409;
    $("self").innerHTML = refused
      ? `<div class="callout warn" id="selfRefused">${ticks(e.message)}</div>`
      : `<div class="callout bad"><b>${L("פרטי הלשכה לא נטענו:", "The DGO's details did not load:")}</b> ${esc(e.message)}</div>`;
    if (refused) {
      // …and every verb refused the same way: a phone pairs and installs nothing (DGO-1328). A verb the office
      // names as standing stays: a phone that waits for an invite takes it on the pairing screen, and its own
      // sentence sends the person there — with the button put away nobody could follow it (DGO-3686).
      keepVerbs((e.body && e.body.stands) || []);
      $("homeRefused")?.remove();   // the same sentence, drawn first by loadContext: said once, here
    }
  });
  loadJoin();
  try { await loadList(); }
  catch (e) {
    // A list that was never read says so where it stands, as the office's own card above it does: under an
    // alert at the top of the page it went on saying „טוען…” for good. One that was read keeps what it read.
    if ($("list").querySelector(":scope > .spin, :scope > #listFailed"))
      $("list").innerHTML = `<div class="callout bad" id="listFailed"><b>${L("הלשכות לא נטענו:", "The DGOs did not load:")}</b> ${esc(e.message)}</div>`;
    else alertBox(e.message);
  }
  await ctx;
  if (document.querySelector("#list [data-run]")) { try { await loadList(); } catch (e) { alertBox(e.message); } }
}
boot().then(applyRoute);   // …and the URL decides which declaration is open (a deep link lands on it)
showMap();                 // …and `map/…` opens the DGO map in place of the list

// THE LIST STAYS TRUE BY ITSELF. What a linked office or a phone gives arrives with its catalog, pulled every
// minute (PROJECTION_SECONDS), but the list was read once, when the page opened: the owner gave «הטלפון» on his
// phone, and the card he had open went on saying «עוד לא נתן יישומים» until he reloaded (msg 7642). So the list
// is read again while the page is seen, and at once when it is seen again — never under a person's hand: not while
// a dialog is open, a field of the list has the focus, or a list of names he opened is drawn in full.
const LIST_EVERY_MS = 30000;
let RELISTING = false;
async function relist() {
  if (document.hidden || RELISTING || document.querySelector(".modal-ov:not(.hidden)")
    || $("list").querySelector(".chips.all, input:focus, select:focus, textarea:focus")) return;
  RELISTING = true;
  try { await loadList(); } catch (_) { /* a list once read keeps what it read; the next read tries again */ }
  finally { RELISTING = false; }
}
setInterval(relist, LIST_EVERY_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) relist(); });
