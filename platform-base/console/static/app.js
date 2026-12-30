// הלשכה הדיגיטלית — the unified business-system shell. Builds the nav from the module registry,
// embeds each module in an iframe under shared chrome. The first-run install wizard is its own page
// connections credential plane.
const $ = s => document.querySelector(s);
const el = (t, c, h) => { const e = document.createElement(t); if (c) e.className = c; if (h != null) e.innerHTML = h; return e; };

// ── the tile icons: ONE set for every surface that lists apps — a copy of
// platform-base/bina-ui/bina-icons.js, kept byte-identical by gate G27. mIcon() wraps a glyph.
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
function mIcon(name) {
  const p = BINA_ICONS[name];
  return p
    ? `<svg class="ic-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`
    // An unknown name used to render AS TEXT, on the theory that it might be a legacy glyph. It
    // never is: the only callers pass a key, so the fallback printed the key next to the label —
    // "whatsappוואטסאפ · Baileys" in the connect wizard, once provider icons started coming from
    // the services' own catalogues (chat serves icon:"whatsapp"/"telegram", which this set has no
    // glyph for). A missing icon must be INVISIBLE, not a word.
    // The fallback was then `key`, chosen for that wizard (no icon = a credential = a key) — and it
    // leaked into the module rail, where an app whose icon name this set lacked (bina-ds asked for
    // "sparkles" before it existed) showed the same glyph as the connections tile. The generic mark
    // is `app`: a neutral window that says "a tile" and nothing else.
    : `<svg class="ic-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${BINA_ICONS.app}</svg>`;
}
let MODULES = [], ME = null;

// ── apps that live on their own host (compiled `external: true`) ─────────────────────────────────
// The shell FRAMES such an app on that host instead of proxying it: the app keeps its own origin and
// its own login, and the shell shows it in the content frame (and in a desktop window), like any
// other app. The origin is derived here, at click time, from the shell's OWN hostname — the app's
// host label NESTS under it (`console.localhost` → `plane.console.localhost`), because on an
// unregistered TLD the site is the last two labels: nesting keeps both hosts in one site, which is
// what lets the session cookie travel, while `plane.localhost` would be a different site.
// Nothing host-specific is baked into the rendered registry this way.
function externalUrl(m) {
  if (m.url) return m.url;                                  // an app that names its own origin wins
  const label = m.host || m.id;
  const here = String(location.hostname || "");
  const target = here ? label + "." + here : label;
  return location.protocol + "//" + target + (location.port ? ":" + location.port : "") + (m.path || "");
}

// A console on which a REMOTE app's nested host cannot work. Two kinds of address, one answer:
//  · `*.localhost` — every label under `localhost` is its own site, so `auth.localhost` is
//    cross-site to this page: an app framed on its own nested host cannot authorize there (the
//    provider's session cookie is not sent to a cross-site frame, and its login page refuses
//    framing) and the frame shows a browser error.
//  · a name with nothing under it — a bare service name (`console:8000`, which is how anything
//    INSIDE the office's network reaches this console: the office's own browser, an agent) or an
//    IP address. `<alias>.<office>.console` resolves nowhere. Measured 2026-10-05 from the MacBook
//    office's browser: the tile of a linked office framed `drive.hp-laptop.console:8000` — a DNS
//    failure — while the same console answered the app on its own origin.
// On a real domain the nested host resolves and shares a registrable domain with the identity
// provider, so it works — and this is asked of the hostname, once.
function localhostFamily(hostname) {
  return /(^|\.)localhost$/.test(String(hostname || "").toLowerCase());
}
function noNestedHost(hostname) {
  const h = String(hostname || "").toLowerCase();
  return localhostFamily(h)                    // the localhost family
    || !h.includes(".")                          // a bare name (or nothing at all)
    || /^\d{1,3}(\.\d{1,3}){3}$/.test(h)         // an IPv4 address
    || h.includes(":");                          // an IPv6 address
}
const NO_NESTED_HOST = noNestedHost(location.hostname);
// …and of those, the consoles under whose name a nested name cannot even be LOOKED UP: a bare service
// name or an address has no names under it (`bina.hp-laptop.console:8000` and `n8n.192.168.16.102` are DNS
// failures, measured 2026-11-02), while every name under `localhost` is answered by the browser itself, so
// on `console.localhost` a top-level trip to a nested host IS a sign-in (6adb272d) — to this office's own
// app behind the office's sign-in (DGO-1594: `n8n.console.localhost`) and to a linked office's on its own
// host (DGO-1502: Meet on vps1, Plane on the HP, another office's agent, which had become the «כתובת
// מספרית» card with nothing to press). The localhost family is the one whose nested names resolve.
function noNestedName(hostname) {
  return noNestedHost(hostname) && !localhostFamily(hostname);
}
const NO_NESTED_NAME = noNestedName(location.hostname);

// …and the remote apps that have ONLY their own host there. The registry gives a remote app this
// console's own path (`proxy`) when it can live under one; an app that owns its origin — the
// office agent addresses `/api`, `/plugins` and a websocket at the ROOT, and on this origin the root
// is the local agent's — gets none and is framed on its nested host on every console. On a console
// of the kind above that frame cannot sign in by itself, so the host is ASKED first, on the path
// its tile names (`signed_in`), which this office's edge answers itself: a redirect is the sign-in
// door (an unsigned browser is sent to the identity provider), any other answer is a signed-in
// browser, and no answer at all is a name that does not exist from here.
async function ownHostState(m) {
  try {
    const r = await fetch(externalUrl(m) + m.signed_in,
                          { credentials: "include", redirect: "manual", cache: "no-store" });
    UNREACHED.delete(m.id);
    return r.type === "opaqueredirect" ? "signin" : "ok";
  } catch (e) {
    UNREACHED.add(m.id);
    return /(^|\.)localhost$/i.test(location.hostname) ? "down" : "address";
  }
}
// A host that REFUSED the question on a real domain (not one that was slow: a limit reached marks nothing) has no
// certificate yet or no name: its frame is the browser's error page. Measured 2026-12-29 (DGO-3808): ten apps moved to
// the Dell in one day, Let's Encrypt had given the domain its 50 certificates of the week, and nine of the ten opened
// as a blank grey pane on the public console. Such an app is framed through this console's own path (`proxy`, which
// `/a/<alias>.<office>/` already answers) until its host answers. ONLY an app of this business's own machines
// (`ownHerd`): a page served here is in the console's origin, and a client's DGO keeps its own (app.py, «WHAT THIS COSTS»).
const UNREACHED = new Set();
function wayIn(m, url) {
  const own = externalUrl(m);
  if (!m.proxy || !ownHerd(m) || !UNREACHED.has(m.id) || !String(url).startsWith(own)) return url;
  return m.proxy + String(url).slice(own.length).replace(/^\/+/, "");
}
// …and "signin" is not an errand for the person. The office's sign-in is alive — this page is drawn
// from it — and the host has only never been shown it. So the browser is TAKEN there: a top-level
// load of the path the tile names (`enter`), which this office's edge answers with its sign-in and
// then with this page again, at the tile's own route. Once a minute per host and one trip per page:
// a host that still asks after that gets the card, whose button is the same trip.
// …and a trip with nowhere to go is not a trip. On a console whose own hostname has nothing under it
// (noNestedName, above) the name this trip would load cannot exist from here: `<alias>.<office>.console:8000`
// is a DNS failure, not a sign-in — measured 2026-11-02 on the live `console` run, where opening a
// linked office's tile was a top-level load of `bina.hp-laptop.console:8000` and the browser drew
// «This site can't be reached» in place of the whole shell. The trip is refused HERE, once, so every
// caller of it (the shell's own host, a desktop window) is covered by one answer, and `openOwnHost`
// then draws the card that says the name does not exist from this address.
// -> whether the browser is on its way. Refused only where the name cannot be LOOKED UP (NO_NESTED_NAME: a
// bare name or an address), never on the localhost family or a real domain: this office's own app behind the
// office's sign-in (DGO-1594 — refusing it left the n8n tile with «the office is open at a numeric address»
// and nothing to press) and a linked office's app on its own host (DGO-1502) both take the trip.
function leaveFor(url) {
  if (NO_NESTED_NAME) return false;
  location.assign(url);
  return true;                                  // …and the browser is on its way
}
function enterUrl(m) {
  const at = (parseModuleHash() || [])[1] === m.id ? location.hash.slice(1) : "/m/" + m.id;
  return externalUrl(m) + m.enter + at;
}
function enterOwnHost(m) {
  if (enterOwnHost.gone) return false;          // this page has already tried: the card stands
  const key = "do-enter:" + m.id;
  try {
    if (!m.enter || Date.now() - (+sessionStorage.getItem(key) || 0) < 60000) return false;
    sessionStorage.setItem(key, String(Date.now()));
  } catch (e) { return false; }                 // private mode: no memory of a trip, so no trip
  enterOwnHost.gone = true;                     // one attempt per page, however it ends
  return leaveFor(enterUrl(m));
}
let OWN_HOST_WAITING = "";   // the tile whose own host asked for a sign-in (the card is showing)
async function openOwnHost(m, url) {
  const state = await ownHostState(m);
  const cur = parseModuleHash();
  if (!cur || cur[1] !== m.id) return;          // the person moved on while the host was asked
  if (state === "signin" && enterOwnHost(m)) return;   // the trip's door takes it from here
  if (state === "signin" && NO_NESTED_NAME) {
    // …but a trip that `leaveFor` refused (NO_NESTED_NAME) went nowhere, and a shell left standing on the
    // screen it had is not an answer: say the name does not exist from this address, with nothing to press
    // (the same card a measured `address` already draws).
    renderExternalNotice(m, url, "address");
    return;
  }
  OWN_HOST_WAITING = state === "signin" ? m.id : "";
  if (state === "ok") return showEmbed(url);
  renderExternalNotice(m, url, state);
}

// ON A REAL DOMAIN, THE HOST IS ASKED FIRST TOO (DGO-2238, v040-001). It used to be framed first and asked 3 s and
// 5.5 s later (watchOwnHost, below): a host whose own sign-in had run out showed the identity provider's login page
// in the frame, which refuses to be framed (X-Frame-Options: DENY), so for those seconds the person saw the browser's
// own dead page — grey, one icon, no sentence — and only then the card (the owner's phone, 2026-11-24, a linked
// office's Plane at the public door). Measured that night on vps1's edge: the question (`signed_in`) is answered on a
// real domain as on `*.localhost` — a 302 for an unsigned browser, with the console's origin allowed and credentials
// — so it can come first here as well:
//   · the host knows this browser (or cannot be asked: an older edge with no CORS, a fetch that fails) → the frame,
//     exactly as before, with its two later checks;
//   · it asks for a sign-in → the «מתחבר…» card, never the frame, while a HIDDEN frame is given the host once
//     (silentSignIn): on a real domain the host shares a site with the identity provider, so a provider session that
//     is still alive signs the host in without a page; asked again → the frame;
//   · still asking → the top-level trip through the sign-in and back (enterOwnHost: once a page, once a minute a host);
//   · the trip spent → the «נדרשת כניסה» card, whose button is the same trip.
// The decision alone, with what it needs handed in, so test_own_host_domain.mjs walks every path without a browser:
// ask() → "ok" | "signin" | "address" | "down"; here() → whether the person is still on this tile; -> what was done.
async function domainOpen(ask, here, frame, opening, silent, trip, card) {
  const first = await ask();
  if (!here()) return "moved";
  if (first !== "signin") { frame(); return "frame"; }
  opening();
  await silent();
  if (!here()) return "moved";
  // anything but «sign in» is the frame, as on the first answer: a host that just failed to answer is never a reason to
  // send the whole page away to it (the second reader)
  if ((await ask()) !== "signin") { if (!here()) return "moved"; frame(); return "silent"; }
  if (!here()) return "moved";
  if (trip()) return "trip";
  card();
  return "card";
}
// A hidden frame given the host once — see above. It settles at its load (and a moment for a redirect the page makes
// itself) or after 4 s, whichever comes first, and is removed: nothing reads inside it (it is cross-origin); the host
// is asked again afterwards.
function silentSignIn(src) {
  return new Promise((done) => {
    const f = document.createElement("iframe");
    f.hidden = true; f.tabIndex = -1; f.setAttribute("aria-hidden", "true"); f.title = "";
    // what a sign-in needs (its redirects, its scripts, its cookies, a form) — and never this page's own navigation
    f.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
    let over = false;
    const end = () => { if (over) return; over = true; clearTimeout(limit); f.remove(); done(); };
    const limit = setTimeout(end, 4000);
    f.addEventListener("load", () => setTimeout(end, 1500));
    f.src = src;
    document.body.appendChild(f);
  });
}
// The host asked with a limit: an answer within 4 s, else "address" — the frame, as before the host was asked first.
// A host that drops packets must not hold the person on the last app, or on the opening card, for the browser's own
// connection timeout (the second reader of DGO-2238). Desktop windows ask the same way (desktop.js askOwnHost).
function askHostBriefly(m) {
  return Promise.race([ownHostState(m), new Promise(r => setTimeout(() => r("address"), 4000))]);
}
let DOMAIN_OPEN_RUN = 0;     // the newest openOnDomain: an older one still in flight is no longer «here»
function openOnDomain(m, url) {
  // One run at a time: a phone that leaves the tab and comes back mid-way (freshen → route) or a person who goes A→B→A
  // starts a new run, and the older one stops drawing at its next step (the second reader).
  const run = ++DOMAIN_OPEN_RUN;
  const here = () => {
    const cur = parseModuleHash();
    return run === DOMAIN_OPEN_RUN && !!cur && (BinaModuleRef.resolve(MODULES, cur[1]) || {}).id === m.id;
  };
  return domainOpen(() => askHostBriefly(m), here,
    () => {
      OWN_HOST_WAITING = "";
      showEmbed(wayIn(m, url));
      setTimeout(() => externalFallback(m, url), 2500);   // card only when nothing rendered
      watchOwnHost(m, url);                               // …and the host again, once the frame had its chance
    },
    () => renderExternalNotice(m, url, "opening"),
    () => silentSignIn(externalUrl(m) + m.signed_in),
    () => enterOwnHost(m),
    () => { OWN_HOST_WAITING = m.id; renderExternalNotice(m, url, "signin"); });
}

// ON A REAL DOMAIN the order is the other way round, and it has to be. There the nested host shares a
// SITE with the identity provider, so a frame signs itself in silently while the provider's own
// session is alive — asking first would interrupt a person for nothing. What it does NOT share is the
// SESSION: every host behind the edge has its own proxy outpost cookie, host-only (`measured
// 2026-10-12`: `authentik_proxy_8M9zLX1H` on the console's host, `authentik_proxy_qt2aADxS` on the
// app's), so the frame's sign-in is the LOGIN PAGE whenever that session has run out — and that page
// answers `X-Frame-Options: DENY`, which a browser renders as its own error page: a flat grey, one
// grey icon, no sentence, no button (the owner's phone, 2026-10-12 23:59 — the identical dead end
// `issues/a-linked-office-tile-fails-blank-and-no-surface-says-why.yaml` ends for the hops the link
// measures). Nothing here can see INSIDE such a frame: it is cross-origin by construction, so
// `externalFallback` returns "cross-origin: it loaded" for an error page as readily as for an app.
// The HOST, though, can be asked — and by then it has had its chance: a host that took the browser
// answers the path its tile names (`signed_in`), and a host still sending an unsigned browser to a
// sign-in redirects. Redirects twice, and the shell draws the card it already owns, whose button is
// the top-level trip through the sign-in and back. `again` is for a window on the desktop, which
// draws its own card; the shell's frame gets `renderExternalNotice`.
function watchOwnHost(m, url, again) {
  if (!m.signed_in) return;
  let left = 2;                                 // one retry: a redirect chain mid-flight is not a verdict
  const ask = async () => {
    if (!again) {                               // the shell's one content frame
      const cur = parseModuleHash();
      if (!cur || cur[1] !== m.id) return;      // the person moved on while the host was asked
      if ($("#embedwrap").classList.contains("hidden")) return;   // a card is already standing there
    }
    if ((await ownHostState(m)) !== "signin") return;   // the host took the browser: the frame is the app
    if (--left > 0) return setTimeout(ask, 2500);
    OWN_HOST_WAITING = m.id;
    if (again) return again();
    renderExternalNotice(m, url, "signin");
  };
  setTimeout(ask, 3000);
}

// ── a tab that stays open ───────────────────────────────────────────────────────────────────────
// The shell is one page that lives for days while the office under it changes: a build is deployed,
// an office is linked, a tile changes where it opens, a sign-in on another host runs out. A page
// loaded before such a change kept drawing the office as it had been — measured 2026-10-05: the
// owner's tab showed a linked office's console as this office's own, an hour after the fix was
// live, because nothing ever told the page. So it asks (`/api/version`) what it should have been
// drawn from, on every navigation, on every return to the tab and every few minutes in view:
//  · a changed REGISTRY is re-read at once, and the tile in view re-opened only if ITS entry changed;
//  · a changed SHELL cannot be patched into a running page, so the page reloads — at the next
//    navigation, where one frame is being replaced by another anyway, never under a person's hands;
//  · a tile on its own host is asked again, so a card becomes the app once the sign-in is done and
//    an app whose sign-in ran out becomes the card instead of "reconnecting…" with no way forward.
//  · and the page's OWN sign-in is asked about with the same request: when it has run out, the edge
//    answers a REDIRECT to the identity provider where a signed-in page gets JSON. The page itself
//    stays, and from then on every request it makes and every frame it opens is sent to the
//    provider — the rail empties and each window is the browser's "could not connect to auth…",
//    with nothing saying why (measured 2026-10-06, hp-laptop, the owner's own tab the morning after).
//    There is one cure, a top-level load, where the provider's sign-in can be shown and where a
//    sign-in that is still alive THERE passes without a keystroke. Taken at once when nothing is
//    under anybody's hands (a navigation, a return to the tab, the first load); otherwise said, with
//    one button.
let STAMP = null;            // what this page was drawn from: {shell, registry}
// A top-level load the edge cannot answer from anybody's cache.
function signInAgain() { location.replace(location.pathname + "?signin=" + Date.now() + location.hash); }
function signedOut(now) {
  if (signedOut.asked) return;         // once: a second answer of the same kind changes nothing
  signedOut.asked = true;
  let last = 0;
  try { last = +sessionStorage.getItem("do-signin") || 0; sessionStorage.setItem("do-signin", String(Date.now())); } catch (e) { /* private mode */ }
  if (now && Date.now() - last > 30000) return signInAgain();      // …but never twice in a row: that is a loop
  const el = document.createElement("div");
  el.className = "modal-ov signed-out"; el.setAttribute("role", "alertdialog"); el.setAttribute("aria-live", "assertive");
  el.innerHTML = `<div class="modal"><div class="modal-h"><h3>${t("הכניסה ללשכה פגה", "Your sign-in has expired")}</h3></div>
    <span>${t("כדי להמשיך צריך להיכנס שוב. אחרי הכניסה הלשכה נטענת מחדש, עם החלונות שהיו פתוחים.", "Sign in again to go on. The DGO then loads again, with the windows that were open.")}</span>
    <button class="btn" type="button" title="${t("טוען את הלשכה מחדש דרך מסך הכניסה", "Loads the DGO again through the sign-in screen")}">${t("כניסה", "Sign in")}</button></div>`;
  el.querySelector("button").onclick = signInAgain;
  document.body.appendChild(el);
  el.querySelector("button").focus();
}
const stamp = (now) => fetch("/api/version", { cache: "no-store", redirect: "manual" })
  .then(r => r.type === "opaqueredirect" ? (signedOut(now), null) : r.json()).catch(() => null);
// What a tile IS, apart from what was last measured about its office (`remote.ok` / `remote.why`).
// A changed verdict redraws every mark and reloads nothing: one catalog pull that timed out must not
// take a working app out from under a person's hands. The one exception loses nothing — the shell's
// own "office unreachable" card is what is showing, and the office is back.
// …and whether its office is one of this business's own machines (`remote.herd`, DGO-2122): an office that joins or
// leaves the herd moves where its copies are shown, not the app that is open.
const tileKey = (m) => JSON.stringify(m, (k, v) => (k === "ok" || k === "why" || k === "herd" ? undefined : v));
function isOff(m) { return !!(remoteInfo(m) || {}).off; }
async function freshen(navigating, returned) {
  const now = await stamp(navigating || returned);
  if (!now || !STAMP) return;
  // a return to the tab is when a session can have changed under the page: ask WHO is signed in now, and let the
  // sign-out answer follow it (DGO-2992) — a menu opened after the change is the new session's, not the old one's
  if (returned) fetch("/api/me", { cache: "no-store" }).then(r => r.json()).then(w => signoutFollow((w && (w.user || w.email)) || null)).catch(() => {});
  if (now.shell !== STAMP.shell) { if (navigating) location.reload(); return; }
  const cur = parseModuleHash();
  const inView = () => MODULES.find(x => cur && x.id === cur[1]) || null;
  if (now.registry !== STAMP.registry) {
    const was = inView(), wasKey = tileKey(was);
    STAMP = now;
    await refreshModules(false);
    const is = inView();
    const card = !$("#content").classList.contains("hidden") && $("#content .xn");
    if (wasKey !== tileKey(is) || (card && isOff(was) && !isOff(is))) return route();
    // The home and an office's page are drawn FROM the registry: a new verdict, an app installed or linked, redraws
    // them (DGO-2122, the second reader); the desk's home redraws itself (desktop.js refresh, from refreshModules).
    if (document.documentElement.classList.contains("at-home")) return route();
    if (is) { setViewTitle(is); setActive(is.id); }
  }
  if (navigating) return;
  if (window.BinaDesktop && BinaDesktop.isOn()) return BinaDesktop.askOwnHosts();
  // …and the tile in view whose app lives on its own host, on EVERY console: it is the same question
  // `openOwnHost` and `watchOwnHost` ask, and its answer is what decides between the frame and the
  // card. Asked on the console's own clock (`measured 2026-10-12`: a sign-in that ran out under a
  // page left open for the evening turned the tile into a grey frame, and a page left open is the
  // normal case on a phone). On a real domain the old guard skipped this — the assumption above,
  // that a shared domain is a shared session, is what it rested on.
  const m = inView();
  // `external`: a tile framed through this console's proxy (NO_NESTED_HOST) carries `signed_in` too since
  // DGO-2628, but it does not live on its own host here — asking that host would re-route for nothing
  if (!m || !m.signed_in || !m.external) return;
  if (((await ownHostState(m)) === "signin") !== (OWN_HOST_WAITING === m.id)) route();
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) freshen(false, true); });
setInterval(() => { if (!document.hidden) freshen(false); }, 5 * 60 * 1000);

// How long a frame whose own load has not fired yet is waited on before its card: the HP's tiles through vps1's link
// drew at 6–11 s on a first open (context/private/reports/all-screens sweep 2026-11-28.md), so 2.5 s is no verdict on them.
const FRAME_WAIT_MS = 20000;
// The card is a FALLBACK, not the destination: it is shown only when the frame does not come up
// (a refused embed, a dead host). A same-origin frame that never left about:blank is the one that
// can be detected; a cross-origin one throws and is by definition loaded.
function externalFallback(m, url, waited = 0) {
  // …and only while the address still names that app: a person who went to the home or to another screen during
  // the 2.5 s would get this app's card over where they went (the second reader, DGO-2122) — openOwnHost asks the same.
  // (A link may name the app by its alias or by another office's id: module-ref.js reads it, as route() did.)
  const cur = parseModuleHash();
  if (!cur || (BinaModuleRef.resolve(MODULES, cur[1]) || {}).id !== m.id) return;
  if (frameKnown(url)) return;   // the app refuses a frame: its «open in a tab» card is the screen (#63)
  const f = $("#frame");
  let doc = null;
  try { doc = f && f.contentDocument; } catch (e) { return; }   // cross-origin: it loaded
  if (doc && (doc.location.href === "about:blank" || !doc.body || !doc.body.childElementCount)) {
    // A frame whose host has not answered yet still holds its first about:blank, which is same-origin and so reads
    // as «nothing rendered»: the HP's «entities» got «לא ענתה» at 8.5 s while its frame went on loading behind the
    // card (issues/a-linked-offices-tile-…-slower-than-2-5-s.yaml). Until the frame's own load fires it is waited on.
    if (f.dataset.loaded !== url && waited < FRAME_WAIT_MS) {
      setTimeout(() => externalFallback(m, url, waited + 2500), 2500);
      return;
    }
    renderExternalNotice(m, url);
    // …and a frame that loads after all takes its place back: the card judged a wait, not the app
    if (f.dataset.loaded !== url) f.addEventListener("load", () => {
      const now = parseModuleHash();
      if (!now || (BinaModuleRef.resolve(MODULES, now[1]) || {}).id !== m.id || f.dataset.loaded !== url || frameKnown(url)) return;
      $("#embedwrap").classList.remove("hidden"); $("#content").classList.add("hidden");
    }, { once: true });
  }
}
// «נסה שוב» on the card of an office marked unreachable: the frame is opened for real, once, whatever
// was last measured — the verdict is up to a minute old, and asking is also what wakes a tunnel.
let ASKED_ANYWAY = "";
function askAnyway(id) {
  if (window.BinaDesktop && BinaDesktop.isOn()) return BinaDesktop.askAnyway(id);
  ASKED_ANYWAY = id; route();
}
// `need` is what an app's own host answered when it was asked first (ownHostState): "signin",
// "address", or nothing — the frame was tried and did not come up.
function renderExternalNotice(m, url, need, why) {
  $("#embedwrap").classList.add("hidden"); $("#content").classList.remove("hidden");
  setActive(m.id); setViewTitle(m);
  $("#content").innerHTML = externalNotice(m, url, need, why);
}
// The card itself — drawn in the shell's content and in a desktop window (desktop.js: askOwnHost).
function externalNotice(m, url, need, why) {
  const r = remoteInfo(m);
  // An app of a linked office is introduced by its office; an app of this one needs no introduction.
  const where = r ? esc(officeName(r)) + " · " : "";
  const lead = r ? `${t("היישום הזה רץ בלשכת", "This app runs in the DGO")} <b>${esc(officeName(r))}</b> ` : t("היישום הזה ", "This app ");
  const apart = t("פתיחה בחלון נפרד", "Open in a separate window");
  let sub, body, action = `<a class="btn" href="${esc(url)}" target="_blank" rel="noopener">${apart}</a>`;
  if (need === "old") {
    sub = `${where}${t("הלשכה הזו עדיין לא מאפשרת את זה כאן", "this DGO does not allow that here yet")}`;
    body = `${lead}${t(`אינו מעודכן לגרסה שמאפשרת לפתוח אותו בתוך הקונסול הזה.
       הקישור עצמו תקין — <b>אחרי עדכון אותה לשכה</b> האריח ייפתח כאן במלואו.
       בינתיים אפשר לפתוח אותו בחלון נפרד.`, `is not on a version that can open inside this console.
       The link itself works — <b>once that DGO is updated</b>, the tile opens here in full.
       Until then you can open it in a separate window.`)}`;
  } else if (need === "opening") {
    // the host asked for a sign-in and it is being given one in the background (openOnDomain): seconds, not an errand
    sub = `${where}${t("מתחבר…", "Connecting…")}`;
    body = `${lead}${t("נפתח כאן בכתובת משלו. הכניסה ללשכה עוברת אליה עכשיו, ברקע; אם צריך, יופיע מסך הכניסה.",
                       "opens here at an address of its own. Your sign-in is being passed to it now, in the background; if needed, the sign-in screen appears.")}`;
    action = "";
  } else if (need === "signin") {
    sub = `${where}${t("נדרשת כניסה", "Sign-in needed")}`;
    body = `${lead}${t(`נפתח כאן בכתובת משלו, והכתובת הזאת מבקשת את הכניסה ללשכה.
       לחיצה אחת עוברת דרך מסך הכניסה וחוזרת לכאן, אל היישום.`, `opens here at an address of its own, and that address asks for your sign-in to the DGO.
       One press goes through the sign-in screen and comes back here, to the app.`)}`;
    action = m.enter
      ? `<a class="btn" href="${esc(enterUrl(m))}" title="${t("עובר דרך מסך הכניסה של הלשכה וחוזר לכאן", "Goes through the DGO's sign-in screen and comes back here")}">${t("כניסה", "Sign in")}</a>`
      : `<a class="btn" href="${esc(url)}" target="_blank" rel="noopener"
       title="${t("פותח את הכתובת של היישום בלשונית חדשה, לכניסה", "Opens the app's address in a new tab, to sign in")}">${t("כניסה", "Sign in")}</a>`;
  } else if (need === "address") {
    // The address the office was opened at is one hover away, not a number in the sentence.
    sub = `${where}${t("לא ניתן להצגה מהכתובת הזאת", "cannot be shown from this address")}`;
    body = `${lead}${t(`נפתח בכתובת משלו, תחת השם של הלשכה.
       <span title="${esc(location.host)}">הלשכה פתוחה עכשיו בכתובת מספרית</span>, ולכתובת כזאת אין
       שמות תחתיה. פתחו את הלשכה בשם שלה, והיישום ייפתח כאן.`, `opens at an address of its own, under the DGO's name.
       <span title="${esc(location.host)}">The DGO is open now at a numeric address</span>, which has no
       names under it. Open the DGO by its name, and the app opens here.`)}`;
    action = "";
  } else if (need === "refused") {
    // #63: the app's own answer forbids showing it inside another page (X-Frame-Options or CSP
    // frame-ancestors, asked by /api/frame-check) — so it opens in a tab of its own, and the window
    // says so instead of staying empty. Before the remote card: a linked office's app that refuses a
    // frame is not a fallen link, and the header is the reason (the second reader, DGO-3321).
    sub = `${where}${t("נפתח בלשונית נפרדת", "Opens in a tab of its own")}`;
    body = `${lead}${t("אינו מאפשר להציג אותו בתוך הלשכה, ולכן הוא נפתח בלשונית משלו.",
                       "does not allow being shown inside the DGO, so it opens in a tab of its own.")}`
      + (why ? `<br><code dir="ltr">${esc(why)}</code>` : "");
    action = `<a class="btn" href="${esc(url)}" target="_blank" rel="noopener">${t("פתיחה בלשונית", "Open in a tab")}</a>`;
  } else if (r) {
    // The remote card names the OFFICE and what is actually wrong with it: a blank frame tells the
    // owner nothing, and "the app did not load" sends them to the wrong office's logs.
    // …and WHICH hop of the link fell, in the office's own measured words (`remote.why`).
    sub = `${esc(officeName(r))} — ${r.off ? t("אין חיבור כרגע", "not connected") : t("אין תשובה", "no answer")}`;   // no agreement: the office's name has its own gender (msg 2882)
    body = `${lead}${t("מגיע לכאן דרך הקישור בין הלשכות.", "comes here through the link between the DGOs.")}
       ${r.off ? esc(r.why || t("הלשכה הזאת לא ענתה כרגע — היא מכובה, מנותקת או שהקישור אליה נפל.", "That DGO did not answer just now — it is off, disconnected, or its link is down."))
               : t("הטעינה לא הושלמה.", "It did not finish loading.")}`;
    if (r.off) action = `<div class="xn-acts"><button class="btn" type="button" onclick="askAnyway('${esc(m.id)}')"
       title="${t("פותח את היישום עכשיו, גם אם הלשכה סומנה כלא זמינה", "Opens the app now, even though the DGO is marked as unavailable")}">${t("נסה שוב", "Try again")}</button>
       <a class="btn ghost" href="${esc(url)}" target="_blank" rel="noopener">${apart}</a></div>`;
  } else {
    sub = t("היישום לא נטען בתוך הלשכה — אפשר לפתוח אותו בחלון נפרד", "The app did not load inside the DGO — you can open it in a separate window");
    body = `${esc(modDesc(m) || "")}<br><code dir="ltr">${esc(url)}</code>`;
  }
  // ONE card for every "this app is not shown here": it was a title in one corner, a paragraph
  // floating mid-page and, under them, most of a blank screen.
  const mark = need === "signin" || need === "opening" ? "shield" : need === "address" ? "link" : "alert";
  // the one card that changes by itself (opening → the app or the sign-in) is said to a screen reader as it comes
  return `<div class="xn"${need === "opening" ? ' role="status" aria-live="polite"' : ""}><div class="xn-card">
      <span class="xn-ic">${mIcon(mark)}</span>
      <h2>${esc(modName(m) || "")}</h2>
      <div class="xn-sub">${sub}</div>
      <p>${body}</p>
      ${action}
    </div></div>`;
}
// ── THE HOME'S ORDER (DGO-2122) ──────────────────────────────────────────────────────────────────
// The owner, 2026-11-20: «כל האפליקציות לניהול העסק הכל מאורגן נקי וגנרי מוכן לשוק הישראלי». An app says which of
// these words it belongs to (`module.group` in its app.json, as it says its name and icon); the console knows the
// words, their order and their colour, and never an app (gate G9). The four words that came before — ראשי, עסק,
// תשתית, הגדרות — are what an office that has not taken this release still says, so each is read as the nearest
// new word, and a word nobody knows lands in the last group, never on the floor.
const GROUPS = ["בינה מלאכותית", "ניהול העסק", "עבודה וקבצים", "תקשורת", "העסק ברשת", "ניהול הלשכה", "פיתוח ואוטומציות", "יישומים נוספים"];
// The colour of a group's tiles: a family of the one palette, by NAME (style.css draws `[data-hue]` from its tokens).
// The office's own machinery is the logo's green and the developer's tools a deep olive, as in the simulation the owner
// approved (msg 2199; msg 2295, DGO-1883) — they were grey, and his phone's home showed grey discs among coloured ones.
// What no group claims stays the palette's grey.
const GROUP_HUE = { "בינה מלאכותית": "violet", "ניהול העסק": "olive", "עבודה וקבצים": "lime", "תקשורת": "sky", "העסק ברשת": "plum", "ניהול הלשכה": "mark", "פיתוח ואוטומציות": "moss" };
const GROUP_WAS = { "ראשי": "ניהול העסק", "עסק": "ניהול העסק", "תשתית": "ניהול הלשכה", "הגדרות": "ניהול הלשכה" };
function groupOf(m) {
  const g = String((m && m.group) || "");
  return GROUPS.includes(g) ? g : (GROUP_WAS[g] || GROUPS[GROUPS.length - 1]);
}

// ── ONE TILE PER KIND OF APP (DGO-2122; the desktop's dock has drawn it so since DGO-1426) ─────────────
// A linked machine of THIS business (`remote.herd`, app.py `_herd_ids`) gives the home its apps, and its copy of an
// app this office also runs is the same app: the home showed «עזריה» seven times on the owner's Mac, «מחשבים» eight.
// So the home has one tile per kind (`bina.hp-laptop` and `bina` are one kind, `bina`), and it opens this office's
// own copy first, then one whose office answers, then the first in the registry's order. Every copy stays one tap
// away on its office's own page (`#/o/<office>`), which is also where another business's office lives: a linked
// office that is not this herd is an office card on the home, never its apps mixed into this business's own.
const kindOf = (m) => String((m && (m.alias || m.id)) || "").split(".")[0];
const ownHerd = (m) => { const r = m && m.remote; return !r || typeof r !== "object" || r.herd === true; };
function rather(a, b) {                       // should the kind's tile open copy `a` rather than `b`?
  const ra = remoteInfo(a), rb = remoteInfo(b);
  if (!ra !== !rb) return !ra;               // this office's own
  if (ra && rb && ra.off !== rb.off) return !ra.off;   // one that answers
  return false;                              // the first, in the registry's order
}
function homeModel() {
  const kinds = new Map(), offices = new Map();
  for (const m of MODULES) {
    const r = remoteInfo(m);
    if (r) {
      let o = offices.get(r.office);
      if (!o) offices.set(r.office, o = { id: r.office, label: officeName(r), known: `${r.label || ""} ${r.labelEn || ""}`, hue: r.hue, animal: r.animal, off: r.off, herd: ownHerd(m), mods: [] });
      o.mods.push(m);
    }
    if (!ownHerd(m)) continue;
    const k = kindOf(m), e = kinds.get(k);
    if (!e) kinds.set(k, { tile: m, copies: [m] });
    else { e.copies.push(m); if (rather(m, e.tile)) e.tile = m; }
  }
  return { kinds: [...kinds.values()], offices: [...offices.values()] };
}
// …the home's tiles: one per kind, the copy each one opens
const homeTiles = () => homeModel().kinds.map((e) => e.tile);
// …and the screen search's rows: ONE PER KIND, as the desk's dock (desktop.js dockGroups: one tile, its copies in its
// stack). The owner's photo of the phone's search (msg 918: «אפלקציות כפולות צריכות להיות מקובצות כמו בדסקטופ») had
// «קבצים» and «הקלטות» twice; msg 3169 then asked to see the HP's files from the hub («למה אני לא רואה פה גם את הקבצים
// של הhp ?», DGO-2683), and each copy came back as a row of its own — «קבצים» six times on the HP's console (its own,
// the hub's, four businesses'; measured 2026-12-10 at 390px, DGO-1883). So a kind is ONE row and every other copy of it
// — another computer's, another business's — rides that row as a chip named by where it runs (`also`). Once something
// is typed, a kind stays when any copy answers, and the row opens the first copy that does: «HP» opens the HP's files,
// «קבצים» the copy the home opens. Before the herd's kinds, nothing; after them, a kind only another business runs.
function searchRows(typed) {
  const q = String(typed || "").trim(), kinds = new Map();
  const put = (m) => { const k = kindOf(m); if (!kinds.has(k)) kinds.set(k, []); kinds.get(k).push(m); };
  for (const e of homeModel().kinds) { put(e.tile); e.copies.forEach((m) => { if (m !== e.tile) put(m); }); }
  MODULES.filter((m) => !ownHerd(m)).forEach(put);
  const rows = [];
  for (const all of kinds.values()) {
    const at = q ? all.find((m) => moduleMatches(m, q)) : all[0];
    if (at) rows.push({ ...at, also: all.filter((m) => m !== at) });
  }
  return rows;
}
// …the list before anything is typed: every kind
const paletteMods = () => searchRows("");
function inGroups(mods) {
  return GROUPS.map((g) => ({ g, hue: GROUP_HUE[g] || "grey", mods: mods.filter((m) => groupOf(m) === g) }))
    .filter((s) => s.mods.length);
}

// ── REMOTE apps: an app that runs on a LINKED office ───────────────────────────────────────────
// context/private/docs/dgo-remote-apps.md §4. A remote app is `(office, alias)`: it runs THERE, is never
// copied, installed or disabled here, and it appears in every list a local app appears in — the
// rail, the launcher, the phone launcher, the recent-apps cards and the desktop dock — with ONE
// mark and its office's name. The compiler puts `remote: {office, label, port}` on the module entry
// (label = the office's own name, `{he,en}` or a plain string, because "הלשכה הזאת" is not a name
// anyone recognises from the other side); the shell reads those fields and nothing else.
//
// WHICH office is what the mark says, and the shell says it in Hebrew when that office does not
// answer — never a blank frame and never a tile that simply disappears. ONE source of truth for
// that: what the office itself last MEASURED about the link (`remote.ok === false`, and `remote.why`
// — the hop that fell, already a sentence), which the registry carries and every re-read of the
// registry replaces. So a mark appears before anything is opened and goes when the office is back.
// (There was a second source — a set of tiles whose frame this page once saw blank. Nothing ever
// took a tile out of it, so one slow load marked an office dead for the life of the page.)
// An app installed here AND on a linked office is TWO entries with two ids and two tiles; the id is
// the module's own (the compiler's, unique in the registry), never a name derived here.
function remoteInfo(m) {
  const r = m && m.remote;
  if (!r || typeof r !== "object") return null;
  const lab = r.label;
  const label = (typeof lab === "string" ? lab
    : lab && typeof lab === "object" ? (lab.he || lab.en || "") : "") || "";
  const office = String(r.office || "");
  // THE OFFICE'S OWN MARK (flt-004): `{color, animal}` — NAMES, never a value. The colour is drawn
  // by the palette's `[data-office-hue="<name>"]` rules (one per family, so the ground re-points it
  // by itself) and the animal is a glyph of the icon set below, the same one every other icon comes
  // from. An office that publishes neither is still the office the row names, so the mark is simply
  // absent and every surface draws exactly what it drew before this existed.
  const mk = (r.mark && typeof r.mark === "object") ? r.mark : null;
  const labelEn = (lab && typeof lab === "object" ? String(lab.en || lab.he || office) : String(label || office));
  return { office, label: label || office, labelEn, off: r.ok === false, why: String(r.why || ""),
           hue: mk && mk.color ? String(mk.color) : "",
           animal: mk && mk.animal ? String(mk.animal) : "",
           // …and every name the office goes by, for whoever types one: «המחשב הלבן» and «HP» (DGO-2683)
           names: lab && typeof lab === "object" ? [lab.he, lab.en].filter(Boolean).map(String) : [label || office] };
}
// DOES THIS APP MATCH WHAT WAS TYPED — one answer, for every place a person types to find an app
// (⌘K, the desktop dock's «עוד» panel). It was written twice, both times as a case-sensitive
// search of the Hebrew name and description: typing `drive`, `Drive` or `macbook` found nothing in
// an office that has all three (hp-laptop, 2026-10-06 — 24 apps, 0 hits). A person types what they
// call the thing: its name, what it says it does, its id (`drive`, `plane`, `bina.macbook`) or the
// office it runs on — in whatever case their keyboard is in.
function moduleMatches(m, typed) {
  const q = String(typed || "").trim().toLocaleLowerCase();
  if (!q) return true;
  const r = remoteInfo(m);
  // …and its English name and description (`name_en`/`desc_en`, compiled from the manifest's own
  // title and summary) and its alias: an office in Hebrew is still searched in English (OP-12).
  const hay = [m.name, m.desc, m.id, m.alias, m.name_en, m.desc_en, r ? r.names.join(" ") : "", r ? r.office : ""]
    .join(" ").toLocaleLowerCase();
  if (hay.includes(q)) return true;
  // Every typed WORD on its own, in any order — and a Hebrew word that differs only in its ending:
  // the owner typed «שירותים» for «שירותי צ׳ימני» (EXF, C2 2:25:05; the construct form drops the ־ם).
  // A typed word finds a word that begins with it, or a word of 4+ letters that it begins with.
  const words = hay.split(/[\s·,.:;()\/\-–—]+/).filter(Boolean);
  return q.split(/\s+/).every(w => words.some(x => x.startsWith(w) || (x.length >= 4 && w.startsWith(x))));
}
// EVERY INSTALLED APP IS FOUND (OP-12). The palette reads MODULES — the apps this console FRAMES — and
// an app whose UI lives only on its own host (`embed: false`, e.g. the services apps) has no tile
// there, while the apps screen lists it: «אני עושה חיפוש אני לא מוצא את האפליקציה של השירותים» (EXF,
// C2 2:25:05). So the search also reads the apps screen's OWN list (app-management's /api/apps,
// through this console's proxy — one answer to "what is installed") and opens such an app the way
// that screen does (app-management openApp): a window on the desktop, a new tab anywhere else.
let OTHER_APPS = { at: 0, list: [], p: null };
// A screen the search (and the desktop's «כל היישומים») may offer from app-management's list: on, with a
// launch address, not already a tile — and DECLARED a screen. `launch.screen` false is a service whose host
// is all it has (forward-auth's sign-in, traefik's dashboard): they read as «two sign-in apps» (DGO-1760, the
// owner: «כפל זה חמור»). A list from an app-management before that field (no `screen`) is read as before.
function offersScreen(a, known) {
  return !!(a && a.enabled && a.launch && a.launch.url && a.launch.screen !== false
            && !known.has(a.id) && !known.has(a.launch.module));
}
function otherApps() {
  if (OTHER_APPS.p) return OTHER_APPS.p;
  if (Date.now() - OTHER_APPS.at < 60000) return Promise.resolve(OTHER_APPS.list);
  OTHER_APPS.p = fetch("/a/app-management/api/apps").then(r => r.ok ? r.json() : null).catch(() => null)
    .then(j => {
      const known = new Set(MODULES.map(m => m.id));
      const list = ((j && j.apps) || [])
        .filter(a => offersScreen(a, known))
        .map(a => ({ id: a.id, name: a.name || a.id, name_en: a.name_en || "", desc: a.summary || "",
                     icon: a.icon || "app", url: a.launch.url, outside: true }));
      OTHER_APPS = { at: j ? Date.now() : 0, list, p: null };
      return list;
    });
  return OTHER_APPS.p;
}
function openOutside(a) {
  const d = window.BinaDesktop;
  if (d && d.isOn && d.isOn() && d.openExternal && d.openExternal({ id: a.id, name: a.name, url: a.url, icon: a.icon })) return;
  window.open(a.url, "_blank", "noopener");
}
// MAY THIS URL BE SHOWN INSIDE THE OFFICE (#63)? A browser hides a refused frame's reason from the
// page that framed it, so the console asks the app's own answer server-side (/api/frame-check:
// X-Frame-Options and CSP frame-ancestors, judged against this console's origin). A refusal is kept
// per origin for the session, so the next open goes straight to a tab. Anything but a clear
// "refused" (no answer, a sign-in redirect) frames exactly as before.
const FRAME_SAID = {};
function frameKnown(url) { try { return FRAME_SAID[new URL(url).origin] || null; } catch (e) { return null; } }
function frameVerdict(url) {
  let o; try { o = new URL(url).origin; } catch (e) { return Promise.resolve(null); }
  if (FRAME_SAID[o]) return Promise.resolve(FRAME_SAID[o]);
  return fetch("/api/frame-check?url=" + encodeURIComponent(url)).then(r => r.ok ? r.json() : null)
    .catch(() => null).then(v => { if (v && v.verdict === "refused") FRAME_SAID[o] = v; return v; });
}
// `<title> · <office label>` — the tooltip every surface of the shell uses for a remote app, and the
// one string the CLI/agent side can point at when asking "which of these two is the Mac's".
function remoteTip(m) {
  const r = remoteInfo(m);
  if (!r) return modName(m) || "";
  // The office's ANIMAL in words, beside its name: the rail's meta column is 5em and cannot carry a
  // glyph next to a name, so the mark's second half is said here — where the first half (the colour)
  // is drawn on the tag itself by `[data-office-hue]`.
  const said = r.animal ? ` (${r.animal})` : "";
  return r.off ? `${modName(m)} · ${officeName(r)}${said} — ${t("אין חיבור כרגע", "not connected")}${r.why ? " — " + r.why : ""}`
               : `${modName(m)} · ${officeName(r)}${said}`;
}
// `office-<id>` is what a stylesheet colours with: the token family `--office-hp/-mac/-vps` lives in
// platform-base/bina-ui/theme-tokens.css (and only there — G27/G82), and `remoteInfo` already carries
// the office's own id, so a row or a tile says WHOSE app it is without a second registry.
const remoteCls = (m) => { const r = remoteInfo(m); return r ? " is-remote office-" + r.office + (r.off ? " is-offline" : "") : ""; };
// `data-office-hue="<name>"` — the office's colour, on whatever element the surface already builds for
// that office (flt-004). The ONE spelling of the attribute: every surface that draws into a string
// takes it from here (the launcher tile, the palette row, the switcher card, the chip in the title
// bar, the desktop dock's icons and its «עוד» panel), and the two that build a NODE instead (the
// phone tab bar, the dock's app icon) set the same attribute from `remoteInfo`, which is where this
// helper reads it too. One CSS rule per surface paints it from the palette. Absent when the office
// publishes no colour: the surface draws exactly what it drew before.
function officeHue(m) {
  const r = remoteInfo(m);
  return r && r.hue ? ` data-office-hue="${esc(r.hue)}"` : "";
}


// ── the office record, read once per boot ──────────────────────────────────────
// One in-flight-or-last promise shared by every reader; `fresh=true` starts a new fetch. (The
// connections cache that sat beside it served the old install screen's rows and went with it.)
let _officeP = null;
function getOffice(fresh) {
  if (fresh || !_officeP) _officeP = fetch("/api/office").then(r => r.ok ? r.json() : null).catch(() => null);
  return _officeP;
}

// ── the brand line names the OFFICE ─────────────────────────────────────────────
// The name the install wizard asked for (the `office:` record the control plane keeps — /api/office)
// is the ONE place this office's name is kept: "ניהול תהליכים עסקיים של <name>" once the wizard has
// run, and the bare "ניהול תהליכים עסקיים" until then. index.html ships the bare form, so the frame
// before this resolves reads as a sentence rather than as a placeholder or as the wrong office. The
// business's trading name and registration number are the ledger's own (apitools), not the shell's:
// the install screen that collected them here is gone (core-003). Both forms are said in the office's language.
function applyBrand(rec) {
  const office = rec && rec.installed && rec.office ? rec.office : null;
  const name = office && office.name ? String(office.name).trim() : "";
  const sub = name ? t(`ניהול תהליכים עסקיים של ${name}`, `business process management for ${name}`)
    : t("ניהול תהליכים עסקיים", "business process management");
  document.title = `${t("הלשכה הדיגיטלית", "Digital Office")} · ${sub}`;
}

// HOW THE LAST READ OF THE REGISTRY WENT — `{at, error}`, error empty when it answered with something to draw. The
// home draws from it (`emptyRegistryCard`), so a failed or empty answer is a sentence on the screen and a door to try
// again, never the blank page it used to be: `.catch(() => ({}))` swallowed every failure into a home with no tiles.
let REGISTRY = { at: 0, error: "" };
const REGISTRY_TIMEOUT_MS = 15000;      // a local read of one file; 15 s is already «this office is not answering»
async function refreshModules(reroute = true) {
  let list = [], error = "";
  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  const timer = ctl ? setTimeout(() => ctl.abort(), REGISTRY_TIMEOUT_MS) : null;
  try {
    const r = await fetch("/api/modules", { cache: "no-store", signal: ctl ? ctl.signal : undefined });
    if (!r.ok) throw new Error(binaSaid(r.status));
    const body = (await r.json()) || {};
    list = Array.isArray(body.modules) ? body.modules : [];
  } catch (e) {
    const s = Math.round(REGISTRY_TIMEOUT_MS / 1000);
    error = e && e.name === "AbortError" ? t(`לא ענתה בזמן (${s} שנ׳)`, `no answer in time (${s} s)`)
      : String((e && e.message) || e || t("שגיאה לא ידועה", "unknown error"));
  } finally {
    if (timer) clearTimeout(timer);
  }
  REGISTRY = { at: Date.now(), error, empty: !error && !list.length };
  // ONE entry per id: the hash grammar addresses a module by id (`#/m/<id>`), so two entries sharing
  // one id are one unreachable tile and two identical rail rows. A remote entry carries its own id —
  // `<alias>.<office>` when a local app already owns the alias — and this is the guard that says so
  // out loud instead of rendering the confusion.
  MODULES = [];
  for (const m of list) {
    if (MODULES.some((x) => x.id === m.id)) {
      console.warn("[console] the registry names module id twice — keeping the first:", m.id, m.remote || "");
      continue;
    }
    // A REMOTE app on such a console is framed through this console's OWN origin (`proxy`, served by
    // the console's same-origin proxy exactly like a local app) instead of on its nested host. Decided
    // here, once, so every surface that opens a module — the frame, a desktop window, the phone —
    // gets the same answer; the tile keeps its `remote` mark, which is what names the office.
    if (m.proxy && m.external && NO_NESTED_HOST) { m.external = false; m.embed = m.proxy; }
    MODULES.push(m);
  }
  buildBottomNav();
  wireGestures(document.querySelector(".bottomnav"));
  if (window.BinaDesktop) BinaDesktop.refresh();   // the desk's dock and its home list the same modules
  if (reroute) route();
}

async function boot() {
  forgetRail();
  // The office's language before anything is drawn (DGO-3311): shell-lang.js asked for it as the page loaded, and
  // nothing redraws when it answers, so a home painted first stayed Hebrew in an English office. Waited for beside
  // /api/me, and for 3 s at most: a console that cannot learn its language still opens, in Hebrew.
  const lang = window.SHELL_LANG ? Promise.race([SHELL_LANG.load(), new Promise((r) => setTimeout(r, 3000))]) : null;
  ME = await fetch("/api/me").then(r => r.json()).catch(() => null);
  await lang;
  if (!ME) ME = { name: t("אורח", "Guest") };
  HOME_LAYOUT.load();          // the person's own arrangement of the phone's home, from this browser and then from the DGO
  tbMeInit();
  // The sign-out address is read HERE, once, in the background — never on a press (DGO-2992: opening the account
  // menu waits for it no more, see meMenu). After /api/me, so the read records WHO it answered for: a session that
  // ends under the page is then told from an office with no sign-out at all (`SIGNOUT_WHO` / signoutUrl).
  SIGNOUT_WHO = (ME && (ME.user || ME.email)) || null;
  signoutAsk();
  STAMP = await stamp(true);
  await refreshModules(false);
  const pb = $("#paletteBtn"); if (pb) pb.onclick = shellSearch;
  focusInit();
  buildBottomNav();
  wireGestures(document.querySelector(".bottomnav"));
  // The palette (theme) menu that used to be built here is gone with the top bar's other two
  // ornaments (owner, 2026-09-25 — see index.html). The theme itself is still APPLIED below:
  // `do-theme` may already be in localStorage from when the menu existed.
  applyThemeTo(document, themeSaved());
  // The brand line names the OFFICE — read on every boot (one cached request, see the fetch cache
  // above), because a deep link into an app must not show the generic brand line either.
  const record = await getOffice();
  applyBrand(record); ownHue(((record || {}).office || {}).hue);
  openLoad();
  // The desk (desktop.js) — the console on a screen 1024px wide or wider (DGO-2132) — mounts before the first route,
  // so that route() opens a WINDOW for the addressed module, or the desk's home, instead of the phone's shell.
  if (window.BinaDesktop && !ASSIST) BinaDesktop.boot();             // the assistant's sheet is the bar alone, on any screen
  // A link that names the CONSOLE and is clicked INSIDE an app's frame is the shell's to open —
  // the frame would otherwise navigate itself and the desk would not move (frame-links.js says why,
  // measured 2026-10-12). The shell's own navigation is the hash, in both modes: route() turns it
  // into the content frame or into a window.
  if (window.BinaFrameLinks) {
    BinaFrameLinks.watch((href) => {
      let hash = "";
      try { hash = new URL(href).hash; } catch (e) { return; }
      if (hash) location.hash = hash;
    });
  }
  // First-run is the SERVER's decision now (app.py spa(): a fresh office — no `installed_at` in the
  // control plane's record — is served install.html instead of this shell), so a bare visit that
  // reaches this line is an installed office, and it opens on its first tile.
  route();
  if (ASSIST) assistStart();
  // An app that needs the person in another app's screen — a sign-in waiting in the office browser —
  // brings him there and back (handoffs.js, DGO-1336; the desktop's window beside it, DGO-1434). It asks
  // WHERE HE IS here, by the one grammar this file owns: on the phone the tile the address names; on the
  // desktop the focused window, with every open window in view — a press inside a window on an app's own
  // host moves neither the focus nor the address, so the address alone missed the window he pressed in.
  // …once per tab: a console view inside a desktop window (`?bare`) runs this shell too, and a second poller
  // would share the trip's memory with the top page (the second reader of DGO-1434).
  const tileOfWin = w => (w && !w.native && !w.sleeping ? String(w.mid).replace(/^ext:/, "") : "");
  if (window.BinaHandoffs && !new URLSearchParams(location.search).has("bare")) BinaHandoffs.start(() => {
    const dm = parseModuleHash();
    const m = dm ? BinaModuleRef.resolve(MODULES, dm[1]) : null;
    const addressed = m ? m.id : "";
    if (!(window.BinaDesktop && BinaDesktop.isOn())) return { front: addressed, seen: [], addressed };
    return { front: tileOfWin(BinaDesktop.wm.focused()), seen: BinaDesktop.wm.wins().map(tileOfWin).filter(Boolean), addressed };
  }, { name: id => (MODULES.find(x => x.id === id) || {}).name || "" });
}
window.addEventListener("hashchange", () => { route(); freshen(true); });
window.addEventListener("message", e => {
  if (e.origin !== location.origin) return;
  if (!e.data || e.data.type !== "platform:modules-changed") return;
  // another console says who it is signed in as (DGO-2992): the sign-out answer is about a session, not the office
  if (e.data.signedIn !== undefined) { signoutFollow(e.data.signedIn); return; }
  refreshModules();
});

/* ── ONE SEARCH ON THE SCREEN (DGO-1507) ────────────────────────────────────────────────────────
 * The owner's phone, 2026-11-09: mail under the console showed this bar's «חיפוש» (the palette: find
 * a SCREEN) and, a row lower, the app's own magnifier (find MAIL) — two searches, and the one at the top
 * was not the one he wanted inside mail. Google's shell has one: in Gmail its search searches mail.
 * So an app that has a search offers it, and while the frame shows that app the bar's search IS the
 * app's: it says what the app calls it («חיפוש בדואר») and a press opens the app's own search. The app
 * steps its magnifier aside only when the shell answers, so an app under an older console keeps it.
 * Ctrl/⌘ K stays the palette everywhere, and so does the button wherever no app offered.
 *   in   { type: 'bina:search-offer', app, label }   — only from the document #frame shows
 *   out  { type: 'bina:search-taken' }  ·  { type: 'bina:search-released' }  ·  { type: 'bina:find' }
 * The offer belongs to that DOCUMENT: the frame's window stays the same object across navigations,
 * its document does not, so another app in the same frame never inherits a search it did not offer.
 * …and it is taken only while this bar is ON the screen: full screen (`html.bare`) hides the bar, its
 * search and the phone's tab bar, so the shell gives the search back (`bina:search-released`) and takes
 * it again when the bar returns; a console inside a desktop window (`?bare`) has no bar and never takes
 * it. An app that had stepped its magnifier aside brings it back (the second reader of DGO-1507). */
var SEARCH_OFFER = null;                        // { doc, label } — `var`: showContent may ask before this line has run
function shellBarShown() {
  return !document.documentElement.classList.contains("bare") && !new URLSearchParams(location.search).has("bare");
}
/* tell the app that offered whether the bar is over it now (after full screen comes or goes) */
function searchToFrame() {
  const o = offeredSearch(); if (!o) return;
  try { $("#frame").contentWindow.postMessage({ type: shellBarShown() ? "bina:search-taken" : "bina:search-released" }, location.origin); }
  catch (err) { /* gone */ }
}
function offeredSearch() {
  if (!SEARCH_OFFER) return null;
  try {
    const f = $("#frame");
    if (!f || $("#embedwrap").classList.contains("hidden")) return null;
    return f.contentWindow.document === SEARCH_OFFER.doc ? SEARCH_OFFER : null;
  } catch (err) { return null; }                // the frame went to another host
}
function syncShellSearch() {
  const pb = $("#paletteBtn"); if (!pb) return;
  const o = offeredSearch();
  const label = pb.querySelector("span:not(.kbd)");
  if (label) label.textContent = o ? o.label : t("חיפוש", "Search");
  pb.title = o ? `${o.label} (Ctrl+K: ${t("חיפוש מסך", "search the screens")})` : t("חיפוש מסך (Ctrl+K)", "Search the screens (Ctrl+K)");
}
function shellSearch() {
  const o = offeredSearch();
  if (!o) { openPalette(); return; }
  try { $("#frame").contentWindow.postMessage({ type: "bina:find" }, location.origin); }
  catch (err) { openPalette(); }
}
window.addEventListener("message", e => {
  if (e.origin !== location.origin || !e.data || e.data.type !== "bina:search-offer") return;
  let doc = null;
  try {
    const f = $("#frame");
    if (f && e.source === f.contentWindow) doc = f.contentWindow.document;
  } catch (err) { return; }
  if (!doc) return;                             // a desktop window, a widget: not the bar's frame
  const label = String(e.data.label || "").trim().slice(0, 40) || t("חיפוש", "Search");
  SEARCH_OFFER = { doc, label };
  if (shellBarShown()) {
    try { e.source.postMessage({ type: "bina:search-taken" }, location.origin); } catch (err) { /* gone */ }
  }
  syncShellSearch();
});

// ── phone mode ────────────────────────────────────────────────────────────────
// This shell is the phone's wherever the desk is not up (desktop.js — a computer, DGO-2132): every width under 1024px,
// and a console shown in a desk's window at any width. style.css says where its bar stands; the one question the
// script asks is whether the desk is up (renderSwitcher).

// ── the home screen ──────────────────────────────────────────────────────────
// The office's apps, in the home's groups (GROUPS), one tile per kind, and the offices it is linked to — on a phone
// AND on a desktop (DGO-2122, the owner: «מסך הבית מושלם גם במובייל וגם בדסקטופ»). On a desktop the bare address
// opened the FIRST tile by order instead, which on our offices was another machine's admins-only app; the old
// «לוח בקרה» (2026-09-25) only restated the rail beside it, and this one is the launcher itself, drawn as one.
// The tiles come from MODULES — the compiled registry — so a newly installed app appears here by itself.
// THE ACCOUNT, AND THE WAY OUT (DGO-1621 — the owner, 2026-11-09: «אין לי אפשרות להתנתקות … אתה לוחץ על האייקון של
// הלשכה הדיגיטלית, ואז … ניהול חשבון … תחשוב טוב טוב איפה לשים את זה … שיהיה נקי»; he cleared the browser's site
// data to leave). One small menu, opened from the office's mark and from the «מחובר/ת» line (on a phone, from the
// home screen's header): who is signed in, and «התנתקות» — the office's own sign-out (/api/signout), told to
// come back to this console. A visitor nobody signed in is told there is nothing to leave.
// WHERE THE SIGN-OUT IS IS A FACT ABOUT THE OFFICE, NOT AN ACT OF OPENING A MENU (DGO-2992). It used to be read
// inside the press (`await signoutUrl()` before the menu was drawn), so opening the account menu performed a
// network round-trip first: measured 2398 ms click→menu with the endpoint answering 1.5 s late, and a request
// on every menu a page opened before that answer came back. So the address is read ONCE at boot (below), and
// the menu is drawn SYNCHRONOUSLY from what is already known — "opening a menu performs no request" is true by
// construction, not by timing. `""` = no sign-out here; `null` = the answer has not arrived yet.
// A press made before the answer arrives still opens at once (the row says it is being looked up, disabled, and
// is filled in the moment the answer lands) — the press never waits.
let SIGNOUT = null;     // the office's sign-out page (/api/signout); "" = none here, null = still being read
let SIGNOUT_ASK = null; // the one read in flight, so a second need joins it instead of a second request
function signoutAsk() {
  if (SIGNOUT_ASK) return SIGNOUT_ASK;
  SIGNOUT_ASK = fetch("/api/signout").then((r) => r.json()).then((d) => (d && d.url) || "").catch(() => "")
    .then((u) => { SIGNOUT = u; SIGNOUT_ASK = null; meSignoutChanged(); return u; });
  return SIGNOUT_ASK;
}
// /api/signout answers "" both for an office with no sign-out and for a session that has ENDED (app.py: signout's
// `signed_in` is the door's X-authentik-username). The two are told apart by WHO is signed in — which /api/me, read
// on every boot, answers: a person it names now and answered "" earlier means their session ended under the page,
// and the address is asked again rather than kept as "there is no sign-out here".
let SIGNOUT_WHO = null;   // the signed-in name at the time of the last read
// What is KNOWN now, for any menu drawn this instant: the address, "" (none here), or null (not landed yet).
const signoutKnown = () => SIGNOUT;
async function signoutUrl() {
  if (SIGNOUT === null) await signoutAsk();
  return SIGNOUT;
}
// An answer belongs to the session it was asked in (DGO-2992). When the page learns the person is someone else than
// the one the read recorded — signed out and back in, another person at the same tab — the old answer is dropped and
// asked again, so the menu never offers the previous session's way out (nor claims "none here" for a person who has one).
function signoutFollow(who) {
  const now = who || null;
  if (now === SIGNOUT_WHO) return;
  const had = SIGNOUT_WHO;
  SIGNOUT_WHO = now;
  if (had === null && SIGNOUT !== null) return;   // the boot's read has not recorded a name yet: it is not stale
  SIGNOUT = null;
  signoutAsk().then(() => meSignoutChanged());
}
// the answer changed under an OPEN menu: redraw it where it stands (the press drew it with what was known then)
function meSignoutChanged() {
  if (meOpen) meMenu(meOpen.from, true);
  if (window.BinaDeskMenu) window.BinaDeskMenu.repaintSys();   // the desk's own office-mark menu draws the row too
}
let meOpen = null;   // { menu, from } while the menu stands
function meClose(focusBack) {
  if (!meOpen) return;
  const { menu, from } = meOpen;
  meOpen = null;
  menu.remove();
  from.setAttribute("aria-expanded", "false");
  document.removeEventListener("pointerdown", meOutside, true);
  document.removeEventListener("keydown", meKey, true);
  if (focusBack) from.focus();
}
function meOutside(e) { if (meOpen && !meOpen.menu.contains(e.target) && !meOpen.from.contains(e.target)) meClose(false); }
function meKey(e) { if (meOpen && e.key === "Escape") { e.stopPropagation(); e.preventDefault(); meClose(true); } }
// The account button in the top bar, on every screen (DGO-1892): the person's initial in a circle, where every phone
// app keeps it, opening the same account menu as the office's mark (DGO-1621).
function tbMeInit() {
  const b = $("#tbMe"); if (!b) return;
  b.textContent = meInitial();
  b.onclick = () => meMenu(b);
}
// The person's initial, for every account door the shell draws: this bar's (#tbMe) and the desk's, which
// desktop.js adds to its menu bar (DGO-1892: the account is the bar's last control «בכל מסך» — and the desk's
// bar had none, so a computer kept «התנתקות» only inside the office's mark menu, one press further). The two
// shells load the same page, so the desk reads this through `window.BinaMe`: a `let` at the top of a classic
// script is not a property of `window`, and desktop.js cannot see ME otherwise.
function meInitial() { return (((ME && ME.name) || "?").trim().charAt(0) || "?"); }
window.BinaMe = { initial: meInitial, open: (btn) => meMenu(btn), signout: signoutKnown, ask: signoutAsk };
// SYNCHRONOUS, deliberately (DGO-2992): everything it draws comes from what this page already knows — the person
// (ME, read at boot), the build (STAMP), the modules (MODULES) and the sign-out address (SIGNOUT, read at boot).
// It awaits nothing, so opening the menu makes no request and appears in the same frame as the press.
function meMenu(anchor, redraw) {
  const was = meOpen && meOpen.from;
  meClose(false);
  if (!redraw && was === anchor) return;   // a second press on what opened it closes it
  const url = signoutKnown();              // null while the boot's one read is still in flight: the row says so
  const m = el("div", "me-menu");
  m.setAttribute("role", "menu");
  const back = encodeURIComponent(location.origin + "/");
  // The build, visible (C1 — it stood at the foot of the side rail until the rail went, DGO-2132): "is this the
  // version with the fix?" is answered here, not by guessing, and a stale cached shell is told from a broken deploy.
  const ver = STAMP && STAMP.version ? `<div class="me-ver num" dir="ltr">digital-office ${esc(STAMP.version)}</div>` : "";
  // The account's own pages (DGO-2843), on the office's sign-in host beside its sign-out: the person's settings, and
  // for the office's admins the office's people. Only where the sign-out is offered — the same office, its own host.
  let sign = "";
  try { sign = url ? new URL(url).origin : ""; } catch (_) { sign = ""; }
  const admin = (ME.groups || []).some((g) => g === "admins" || g === "authentik-admins");
  // «חברי הלשכה» is a screen of THIS shell (DGO-3010): who is here, what the role opens, what is waiting. It used to
  // be a link off to the sign-in app's own page, which left the console to answer a question about the office.
  const members = MODULES.some((x) => x.id === "members")
    ? `<a class="me-out" role="menuitem" href="#/m/members">${mIcon("users")}<span>${t("חברי הלשכה", "DGO members")}</span></a>` : "";
  const pages = (sign
    ? `<a class="me-out" role="menuitem" href="${esc(sign + "/account")}">${mIcon("settings")}<span>${t("הגדרות החשבון", "Account settings")}</span></a>` +
      (admin ? `<a class="me-out" role="menuitem" href="${esc(sign + "/members")}">${mIcon("building")}<span>${t("חברי הלשכה · כולם", "DGO members · everyone")}</span></a>` : "")
    : "") + members;
  m.innerHTML = `<div class="me-who" title="${esc(ME.email || "")}">${t("מחובר/ת בתור", "Signed in as")}<b>${esc(ME.name)}</b></div>` + ver + pages +
    (url
      ? `<a class="me-out" role="menuitem" href="${esc(url + (url.includes("?") ? "&" : "?") + "rd=" + back)}"
           title="${t("יוצא מהלשכה בכל היישומים; הכניסה הבאה תבקש סיסמה", "Signs out of the DGO in every app; the next sign-in asks for a password")}">${mIcon("logout")}<span>${t("התנתקות", "Sign out")}</span></a>`
      : url === null
        // the boot's one read has not landed yet: the row is there, disabled, and becomes the link the moment it
        // does (meSignoutChanged redraws this same open menu) — a disabled row is honest, a late menu is not
        ? `<div class="me-none">${t("התנתקות… בודק איפה היא בלשכה הזאת", "Sign out… finding where it is in this DGO")}</div>`
        : `<div class="me-none" title="${t("לשכה בלי מסך התנתקות מכאן", "A DGO with no sign-out screen from here")}">${mIcon("logout")}` +
          `<span>${t("לשכה הזאת: אין התנתקות מכאן", "This DGO: no sign-out from here")}</span></div>`);
  document.body.appendChild(m);
  // beside what opened it, inside the window: under it in the top half, above it in the bottom half
  const r = anchor.getBoundingClientRect(), w = m.offsetWidth, h = m.offsetHeight;
  m.style.top = `${Math.max(8, Math.min(r.top < innerHeight / 2 ? r.bottom + 6 : r.top - h - 6, innerHeight - h - 8))}px`;
  m.style.left = `${Math.max(8, Math.min(r.right - w, innerWidth - w - 8))}px`;
  meOpen = { menu: m, from: anchor };
  anchor.setAttribute("aria-expanded", "true");
  document.addEventListener("pointerdown", meOutside, true);
  document.addEventListener("keydown", meKey, true);
  const out = m.querySelector(".me-out");
  if (out) out.focus();
  // ↑ ↓ move between the menu's items, as a menu's keys do (it now holds more than the sign-out)
  m.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = [...m.querySelectorAll('[role="menuitem"]')];
    const i = items.indexOf(document.activeElement);
    const next = items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length];
    if (next) { e.preventDefault(); next.focus(); }
  });
}

// A tile of the home: the app's glyph on a squircle in its group's colour and its name under it. Which machine of the
// herd runs the copy it opens is not the business's concern — the herd is one business — so it is said in the tooltip
// only (and on that machine's page). An office that is not answering dims the tile, in FORM as the rail does, and says
// so in WORDS under the name: a phone has no tooltip.
// THE COMPUTER'S COLOUR AROUND ITS APPS (DGO-3956, dgo101: «מסגרת בצבע של המחשב», «תחלק אותו … וכל רבע יהיה בצבע אחר»).
// Off until a person turns it on in «הגדרות › מראה» (msg 7007), kept in this browser as the theme is. The colour is each
// DGO's own mark by its NAME — its record's `hue` here, the link's `mark.color` for a linked one — so changing a DGO's
// colour changes its rings, and no colour is written twice. A ring answers «which computer», so two of the business's
// computers never wear one colour: a mark whose colour is taken (the Dell's blue IS the server's to the eye) gets the
// next free one here.
const ringsOn = () => { try { return localStorage.getItem("do-rings") === "1"; } catch (e) { return false; } };
let OWN_HUE = "";
function ownHue(hue) { OWN_HUE = !hue ? "" : hue === "muted" ? "grey" : String(hue); }        // "": no colour was ever chosen here
// one copy of the app per computer, in one order on every tile: this DGO's own first, then by the DGO's name
function ringCopies(m, copies) {
  const by = new Map();
  for (const c of [m].concat(copies || [])) { const k = (remoteInfo(c) || {}).office || ""; if (!by.has(k)) by.set(k, c); }
  return [...by].sort((a, b) => (a[0] < b[0] ? -1 : 1)).map((e) => e[1]);
}
const RING_HUES = ["grey", "lime", "sky", "violet", "olive", "plum", "teal", "sea", "forest", "sage", "sand", "honey", "terracotta", "clay", "coral", "rose", "lavender", "slate"];
function ringHues(mods, own) {
  const out = new Map([["", own]]), used = new Set(own ? [own] : []), late = own ? [] : [""];       // no colour here yet: the others keep their marks, and this one is first at what is free
  for (const m of mods) {
    const r = remoteInfo(m);
    if (!r || out.has(r.office) || !ownHerd(m)) continue;
    out.set(r.office, r.hue);
    if (RING_HUES.includes(r.hue) && !used.has(r.hue)) used.add(r.hue); else late.push(r.office);
  }
  for (const o of late) { const hue = RING_HUES.find((h) => !used.has(h)); if (hue) { used.add(hue); out.set(o, hue); } }
  return out;
}
function ringHtml(list) {
  const step = 360 / list.length, gap = list.length > 1 ? 14 : 0, hues = ringHues(MODULES, OWN_HUE);
  return `<span class="lt-ring" aria-hidden="true">` + list.map((c, i) => {
    const r = remoteInfo(c);
    return `<i data-office-hue="${esc(hues.get(r ? r.office : "") || (r && r.hue) || "grey")}"${r && r.off ? ' class="off"' : ""} style="--from:${(i * step + gap / 2).toFixed(1)}deg;--len:${(step - gap).toFixed(1)}deg"></i>`;
  }).join("") + `</span>`;
}
// A press on a divided ring's colour opens the app on that computer; in the middle, the copies are offered (dgo101
// 12:18: «אם אני לוחץ על המסגרת זה ישר פותח … ואם אני לוחץ באמצע זה מציע לי את שתיהן»). -1 is the middle.
function ringPart(x, y, box, n) {
  const dx = x - (box.left + box.width / 2), dy = y - (box.top + box.height / 2), half = box.width / 2;
  // the ring stands at 1.0–1.18 of the tile's half: a finger is given more inward, and nothing where the name begins
  if (!(Math.hypot(dx, dy) / half > 0.78 && Math.max(Math.abs(dx), Math.abs(dy)) / half < 1.25)) return -1;
  return Math.floor((((Math.atan2(dx, -dy) * 180) / Math.PI + 360) % 360) / (360 / n));
}
// what a press on a tile with copies asks for: one of them (its colour was pressed), or all of them (the middle)
function ringPress(e, tile) {
  const list = tile.dataset.copies.split(" ").map((id) => MODULES.find((m) => m.id === id)).filter(Boolean);
  const part = ringPart(e.clientX, e.clientY, tile.querySelector(".lt-ic").getBoundingClientRect(), list.length);
  return { one: part >= 0 ? list[part] : null, all: list, name: modName(MODULES.find((m) => m.id === tile.dataset.hid) || list[0]) };
}
function homeTile(m, copies) {
  const r = remoteInfo(m);
  const also = (copies || []).filter((c) => c !== m).map((c) => officeName(remoteInfo(c)) || t("הלשכה הזאת", "This DGO"));
  const tip = remoteTip(m) + (also.length ? ` · ${t("גם ב:", "also on:")} ${also.join(", ")}` : "");
  const off = r && r.off, ring = ringsOn() ? ringCopies(m, copies) : null;
  return `<a class="lt${off ? " is-offline" : ""}" href="#/m/${esc(m.id)}" data-hid="${esc(m.id)}"${ring && ring.length > 1 ? ` data-copies="${esc(ring.map((c) => c.id).join(" "))}"` : ""} data-hue="${GROUP_HUE[groupOf(m)] || "grey"}" title="${esc(tip)}">` +
    `<span class="lt-ic">${mIcon(m.icon)}${ring ? ringHtml(ring) : ""}</span><span class="lt-nm">${esc(modName(m))}</span>` +
    (off ? `<span class="lt-off">${esc(officeName(r))} — ${t("אין חיבור כרגע", "not connected")}</span>` : "") + `</a>`;
}
const appsCount = (n) => (n === 1 ? t("יישום אחד", "1 app") : t(`${n} יישומים`, `${n} apps`));
// An office's id in an address. A peer's record is not this office's to vouch for: a lone surrogate in it made
// encodeURIComponent throw, and the home — the whole shell, once — went with it (the second reader, DGO-2122).
const hashPart = (s) => { try { return encodeURIComponent(s); } catch (e) { return encodeURIComponent(String(s).replace(/[\ud800-\udfff]/g, String.fromCharCode(0xfffd))); } };
function officeCard(o) {
  return `<a class="lo${o.off ? " is-off" : ""}" href="#/o/${esc(hashPart(o.id))}" data-office="${esc(o.id)}"${o.hue ? ` data-office-hue="${esc(o.hue)}"` : ""} title="${esc(o.label)}">` +
    `<span class="lo-ic">${mIcon(o.animal || "building")}</span>` +
    `<span class="lo-tx"><b dir="auto">${esc(o.label)}</b><small>${o.off ? t("אין חיבור כרגע", "not connected") : appsCount(o.mods.length)}</small></span></a>`;
}
function homeSection(s, copiesOf) {
  return `<section class="lh-sec" aria-label="${esc(groupName(s.g))}"><h2 class="lh-h">${esc(groupName(s.g))}</h2>` +
    `<div class="lh-grid">${s.mods.map((m) => homeTile(m, copiesOf ? copiesOf(m) : null)).join("")}</div></section>`;
}
function officesSection(title, list) {
  return !list.length ? "" : `<section class="lh-sec lh-offs-sec" aria-label="${esc(title)}"><h2 class="lh-h">${esc(title)}</h2>` +
    `<div class="lh-offs">${list.map(officeCard).join("")}</div></section>`;
}
// The office's name and mark lead the top bar on the home (DGO-1892, DGO-1846). `at-home` takes full screen off the
// bar there — on the home nothing is open to enlarge. The mark is the one copy index.html carries (#brandMark, G27).
function brandSvg() {
  const mark = document.getElementById("brandMark");
  const svg = mark && mark.content ? mark.content.querySelector("svg") : null;
  return svg ? svg.outerHTML : "";
}
// THE OFFICE'S LANGUAGE WRITES ITS DAYS AND HOURS, as it writes its words (DGO-3311: an English office read «יום ראשון,
// 13 בדצמבר» over its home). The shell's two languages are shell-lang.js's: Hebrew, and English when the office says so —
// English as written in Israel, so the clock and the dates read as the Hebrew office's do (15:45, 13/12), not 03:45 PM.
const shellLocale = () => (SHELL_LANG.en() ? "en-IL" : "he-IL");
// WHOSE DGO THIS IS (the owner, msg 4689, DGO-3330: «תשנה שיהיה דינמי עם יש שם העסק של הלשכה … אם הנתון שכבר מוגדר
// בזהות … כשאין עסק מרכזי אז זה פשוט הופך ללשכה האישית של הבן אדם»). A company's DGO is named by its business as «זהות»
// defines it (brand.v1 `name` / `name_en`, which the console's own server reads for every member: /api/brand-names);
// a personal DGO by its person: the DGO's own name in its record (`office.name`, what the wizard asks), which wins,
// because a person with several businesses has none of them as the DGO's (EXW's «זהות» holds DFW Top Fence; the DGO
// is Willi's). Neither: the product's bare name. Measured 2026-12-13: Exampleu and Examplek carry `office.name`,
// the HP and EXF only «זהות», Examplen's neither. Both languages are kept and one is chosen when the line is drawn. The
// last names read are kept in the browser, so the line does not flash the bare name on every load, and a read that
// failed («זהות» asked and silent) leaves them as they were.
const DGO_NAME_KEY = "dgo-names";
let DGO_NAMES = (() => {
  try { const v = JSON.parse(localStorage.getItem(DGO_NAME_KEY) || "{}"); return v && typeof v === "object" ? v : {}; }
  catch (e) { return {}; }
})();
let _dgoNamesP = null;
function dgoNames() {
  if (_dgoNamesP) return _dgoNamesP;
  const brand = fetch("/api/brand-names", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  _dgoNamesP = Promise.all([getOffice(), brand]).then(([rec, b]) => {
    const str = (v) => (typeof v === "string" ? v.trim() : "");
    const mine = str(rec && rec.office && rec.office.name), names = b ? b.brand : null;
    if (names == null && !mine) return DGO_NAMES;
    DGO_NAMES = { mine, he: str(names && names.name), en: str(names && names.name_en) };
    try { localStorage.setItem(DGO_NAME_KEY, JSON.stringify(DGO_NAMES)); } catch (e) { /* private mode: this page keeps it */ }
    return DGO_NAMES;
  });
  return _dgoNamesP;
}
// The wizard writes the product's own name when its name field is left empty (install.js), and the line would then say
// «הלשכה הדיגיטלית של הלשכה הדיגיטלית» — read off a phone's first start (DGO-3605). That name is nobody's.
const DGO_BARE = /^\s*(הלשכה הדיגיטלית|(the )?digital office|dgo)\s*$/i;
function dgoName(n) {
  const str = (v) => (typeof v === "string" && !DGO_BARE.test(v) ? v : "");
  return str(n.mine) || (SHELL_LANG.en() ? str(n.en) || str(n.he) : str(n.he) || str(n.en));
}
function dgoLine(name) {
  if (!name) return t("הלשכה הדיגיטלית", "Digital Office");
  if (/^\s*הלשכה הדיגיטלית\s|\sdigital office\s*$/i.test(name)) return name;   // already the whole line
  return t(`הלשכה הדיגיטלית של ${name}`, `${name}${/s$/i.test(name) ? "'" : "'s"} digital office`);
}
// On a phone the line over it is the day, as the simulation's At a Glance (style.css shows `.vt-date` there only).
// The name beside the mark is the product's, «הלשכה הדיגיטלית» (DGO-1846), in the office's language, and whose it is.
function homeTitle() {
  const day = new Date().toLocaleDateString(shellLocale(), { weekday: "long", day: "numeric", month: "long" });
  $("#viewTitle").innerHTML = `<span class="vt-date">${esc(day)}</span>` +
    `<span class="vt-brand"><span class="logo vt-home-logo" aria-hidden="true">${brandSvg()}</span>` +
    `<span class="vt-name">${esc(dgoLine(dgoName(DGO_NAMES)))}</span></span>`;
  document.documentElement.classList.add("at-home");
  dgoNames().then((n) => { const el = $("#viewTitle .vt-name"); if (el) el.textContent = dgoLine(dgoName(n)); });
}

// THE HOME'S BAR (the owner, msg 2062, DGO-1883: «תחליף את הסימון של גוגל בסימון של הלשכה … אפשר להקליד ולדבר עם עזריה
// ואו להקליט לו קול או סרטון ישר מהמסך הראשי»). Where Android's home keeps Google's search pill, the phone's home keeps
// the office's mark and a line to the office's agent — and it only ROUTES: the words open the agent's own screen (a
// new conversation is where that screen opens), the mic the office's main action, the recorder (`tab: "center"`, its
// `go` starts a take — the same door as the bar's raised centre). No second copy of either screen is drawn here.
// Each half is there only when its app is: no agent of this business, no bar; no recorder, no mic — as the home has
// no tile for an app the office does not run. The design: lane-3's simulation, ci-artifacts/fullscreen-mock/
// msg2062-home-bar-*.
// THE AGENT IS NAMED HERE, by its kind, and it is the one app this shell names: the compiler carries no declaration
// that says «this tile is the office's agent» (only `tab`), and carrying one is a schema field in both compilers
// (reconcile.py and packaging/dgo) — the next step, so the console can again name no app (DGO-1800).
// THE CAMERA beside the mic, as the demo he approved (msg 2392: «בדיוק זה מה שאני רוצה»): the recorder takes a video
// too since 454095d14 (apps/drive/static/js/recorder.js, the camera the person faces, saved to «קבצים» as a sound
// is) and answers `/video` as it answers `/go`. A recorder of an office that has not followed yet opens on its list.
const HOME_BAR_AGENT = "bina";
// THE RECORDER, by its kind too (msg 7651: «למה לא מופיע כמו בלשכה של השרת ?»): `tab` is read from THIS office's copy
// of the app's manifest, and a phone carries the manifests of what it runs only — the recorder it is given by another DGO
// came with no `tab`, stood in the dock below, and the bar over it had no mic and no camera. The app that asks for the
// centre comes first; with none, the recorder the dock already shows.
const HOME_BAR_RECORDER = "recorder";
const recorderOf = (tiles) => tiles.find((m) => m.tab === "center") || tiles.find((m) => kindOf(m) === HOME_BAR_RECORDER) || null;
// AZARIA'S OWN MARK leads the bar that talks to him (DGO-2994, msg 3966: «בעצם למעלה זה מושלם ולמטה זה צריך להיות
// הסמל של עזריה»): his standing line, digital-office/brand/logo-2026-12/svg/azaria-official-inline.svg. The office's mark
// stays beside its name at the top. In the bar it has no ground and is the size of the bar's icons (azaria-bubble.css .hb-mark).
const AZARIA_MARK = '<svg viewBox="215 215 570 570" aria-hidden="true" focusable="false"><rect class="t" x="215" y="215" ' +
  'width="570" height="570"/><rect class="m" x="464.38" y="286.25" width="71.25" height="427.5" rx="19.24"/></svg>';
// «עזריה בקונסולה» (DGO-4648, msg 9240): the bar at the home's foot, and the assistant's sheet, are the shell using
// «עזריה בבועה» — how the bubble looks, what it is made of and what it does are azaria-bubble.css and azaria-bubble.js.
// What the shell gives it is its own: who he is here, his app's address, and the recorder's.
function homeBar(kinds) {
  const agent = (kinds.find((e) => kindOf(e.tile) === HOME_BAR_AGENT) || {}).tile;
  if (!agent) return "";
  const rec = recorderOf(kinds.map((e) => e.tile)), at = (m) => `#/m/${esc(m.id)}`;
  return BinaBubble.html({
    who: esc(modName(agent)), mark: AZARIA_MARK, open: at(agent), tip: esc(remoteTip(agent)), hears: ASSIST, glow: ASSIST_STAYS, t, icon: mIcon,
    rec: rec && { name: esc(modName(rec)), icon: rec.icon, audio: at(rec) + CENTER_GO, video: at(rec) + CENTER_VIDEO },
  });
}
// The bar stands on the page itself, not in the home's content: the content is written anew whenever the list of apps
// changes, and a bar somebody is writing in, or that Azaria is answering in, is not (azaria-bubble.js mount).
// AZARIA AT A PRESS (DGO-4357, msg 8426: «עזריה בלחיצה … במקום סירי וגוגל … לכלול את כל מה שיש בווידגט … למנוע כפילות»).
// The phone's assistant button opens the app's sheet (packaging/android AssistActivity), and the sheet holds THIS page
// at `?assist=1`: the home's own bar and nothing else of the shell, on a clear ground, over whatever was on the screen
// (azaria-bubble.css `html.assist`). Not a second bar: the same homeBar, the same azaria-bubble.js, the same page of his inside
// it — what the home's bar learns, the button has. The sheet is spoken to through the one object the app gives this
// page (`DgoAssist`: wake, ready, haptic, full, away, close); a browser that opens the address without it shows the bar
// and simply has nobody to tell.
const ASSIST = new URLSearchParams(location.search).has("assist");
if (ASSIST) document.documentElement.classList.add("assist");
function assistHost(verb, value) {
  try { if (window.DgoAssist && DgoAssist[verb]) return value === undefined ? DgoAssist[verb]() : DgoAssist[verb](value); } catch (e) { /* the sheet is gone */ }
  return undefined;
}
// the bar was put away: the sheet goes with it — and not when he opened the bar again meanwhile. While what he said is
// still on its way to his conversation the sheet only steps out of the way (`away`: a clear page left in front would take
// every touch of the app under it) and this page lives on behind, a minute at most, until it is in; then it closes.
let ASSIST_LEAVING = 0;
function assistLeave() {
  clearTimeout(ASSIST_LEAVING);
  const since = Date.now();
  let away = false;
  const go = () => {
    if (BinaBubble.isOpen()) return;
    if (!BinaBubble.unsent() || Date.now() - since >= 60000) return void assistHost("close");
    if (!away) { away = true; assistHost("away"); }
    ASSIST_LEAVING = setTimeout(go, 300);
  };
  ASSIST_LEAVING = setTimeout(go, 0);
}
// the press itself: the bar opens and listens (azaria-bubble.js press). `BinaAssist.press` is the same press, made
// again while the sheet is open. NOTHING HERE OPENS HIS APP BY ITSELF (DGO-4506, msg 8855): his tile comes from another
// computer, over a link that a phone just woken is still putting up, so a list without him — or with him off — is read
// again for a while and the sheet waits; then the bar says he is not connected, or, with no Azaria at all, the sheet
// itself does (`none`; a computer's window, which has no such word, shows the console as before).
const ASSIST_STAYS = ASSIST && !(window.DgoAssist && DgoAssist.desktop), ASSIST_WAIT_MS = 20000, ASSIST_OFF_MS = 6000;
async function assistStart() {
  window.BinaAssist = { press: (wake) => BinaBubble.press({ wake: !!wake }) };
  for (const since = Date.now(); ASSIST_STAYS && !BinaBubble.can(); ) {
    const here = document.querySelector(".hbar"), waited = Date.now() - since;
    if (waited >= (here ? ASSIST_OFF_MS : ASSIST_WAIT_MS)) break;
    await new Promise((r) => setTimeout(r, 1200));
    await refreshModules().catch(() => {});
  }
  if (BinaBubble.press({ wake: !!assistHost("wake") })) assistHost("ready");
  else if (window.DgoAssist && DgoAssist.none) assistHost("none");
  else assistHost("full", "");
}
// one plain thing he asked at a press, done on the phone this sheet stands on (DGO-4438): its own office's «הטלפון», at
// this very address — so it is the phone in his hand and never another one, whichever computer his Azaria runs on.
// → whether the phone took it; "late" when it has the request and did not answer in time
async function assistAct(a) {
  const post = (path, body) => fetch(`/a/phone/api/${path}`, { method: "POST", credentials: "same-origin", signal: AbortSignal.timeout(8000),
    headers: { "content-type": "application/json", accept: "application/json" }, body: JSON.stringify(body) }).then((r) => r.ok, (e) => (e && e.name === "TimeoutError" ? "late" : false));
  try {
    if (a.act !== "open") return await post("use", { app: a.app, act: a.act, q: a.q });
    const known = await (await fetch("/a/phone/api/use", { credentials: "same-origin", signal: AbortSignal.timeout(6000) })).json();
    const app = (known.apps || []).find((x) => x.id === a.app);
    return !!app && await post("apps/open", { package: app.package });
  } catch (e) { return false; }
}
// His page can stand in the bar wherever his tile can stand in this shell's frame (openModule): on his own host too, and
// on a `*.localhost` console as well when that host can be asked first (`signed_in`, openOwnHost). The phone is such a
// console, and its Azaria is another computer's: refused here, every press on its bar only opened his app in full, and
// so did the assistant's button (DGO-4438, msg 8756). A name that cannot be looked up from here stands nowhere.
function barHolds(agent) {
  return !isOff(agent) && !agent.top && !(agent.external && (NO_NESTED_NAME || (NO_NESTED_HOST && !agent.signed_in)));
}
function mountHomeBar(kinds) {
  const html = homeBar(kinds), agent = (kinds.find((e) => kindOf(e.tile) === HOME_BAR_AGENT) || {}).tile;
  document.documentElement.classList.toggle("home-bar", !!html);
  // (the sheet's bar outlives a list that did not come, or came without him: what was said in it is in it, DGO-4506)
  if (!html && ASSIST_STAYS && document.querySelector(".hbar")) return void document.documentElement.classList.add("home-bar");
  if (!html) return BinaBubble.drop();
  const rec = recorderOf(kinds.map((e) => e.tile));
  const full = (id, instead) => {
    const to = `#/m/${agent.id}${id ? `?s=${encodeURIComponent(id)}` : ""}`;
    if (ASSIST) return void assistHost("full", to);                  // the sheet has no screens: the app's console opens it
    if (instead) location.replace(to); else location.hash = to;      // from the open bar: in its place in the history, so back is the home
  };
  BinaBubble.mount({
    html, agent, sig: `${rec ? rec.id : ""}|${document.documentElement.lang}`, t, full,
    ...(ASSIST ? { press: true, felt: (kind) => assistHost("haptic", kind), closed: assistLeave, stays: ASSIST_STAYS, fresh: () => refreshModules(),
      ...(window.DgoAssist && !DgoAssist.desktop ? { act: assistAct } : {}) } : {}),
    can: () => barHolds(agent),
    door: async () => {
      if (!agent.external) return { url: joinEmbed(agent.embed, "") };
      const url = externalUrl(agent);
      if (!agent.signed_in || (await askHostBriefly(agent)) !== "signin") return { url };
      await silentSignIn(url + agent.signed_in);                     // the same order as his tile's (openOnDomain)
      return (await askHostBriefly(agent)) === "signin" ? { why: "signin" } : { url };
    },
    enter: () => { if (ASSIST || !enterOwnHost(agent)) full(""); },
    gesture: navGesture, strip: window.BinaGestures && !ASSIST ? BinaGestures.strip : null,
  });
}

// «עזריה בבועה» OVER A WORLD (DGO-4648, msg 9240: «שזה יתבסס על אותו קוד … בדיוק כמו הווידג'ט»). «סקיי סיטי» is an app in a
// frame of this shell, on its own address, and whoever goes up to Azaria there meets the home's bubble and not a second
// one drawn in the world: the app asks, and the shell opens its bar over the app's frame (azaria-bubble.js `over`).
//   in   { type: "bina:azaria", op: "hello" } → { op: "can", on } · "open" → "opened" | "no" · "close" · { op: "did", n, say }
//   out  { op: "top", … } where the bubble begins · "state" · "body" what he does · { op: "do", n, text } · { op: "closed", why, words }
// Heard only from the frame that is on the screen now, showing this business's own app of this kind, at the address the
// frame was given; and answered to that address alone. The world is not told what Azaria answers, nor what is asked of
// him: only a short line that asks nothing, said into the bubble that stands over it, since it may be an order to him
// there («צא החוצה»; azaria-bubble.js mayOrder). A client's own world is not this one, and is told nothing.
const WORLD_KIND = "skycity", WORLD_DO_MS = 3000;
const WORLD = { asked: new Map(), n: 0, on: null };
const worldShown = (m, f) => !!m && kindOf(m) === WORLD_KIND && ownHerd(m) && !!f && f.isConnected && f.getClientRects().length > 0;
// the frame a world speaks from, and whether it is still what the person looks at: the shell's one frame, or the desk's window in front
function worldSeat(source) {
  if (window.BinaDesktop && BinaDesktop.isOn()) {
    const wm = BinaDesktop.wm, w = wm.wins().find((x) => x.frame && x.frame.contentWindow === source);
    return w && { f: w.frame, here: () => wm.focused() === w && !w.sleeping && worldShown(wm.modById(String(w.mid).replace(/^ext:/, "")), w.frame) };
  }
  const f = $("#frame"); if (!f || f.contentWindow !== source) return null;
  return { f, here: () => { const at = parseModuleHash(); return f.contentWindow === source && worldShown(at && BinaModuleRef.resolve(MODULES, at[1]), f); } };
}
function worldBar() {                         // the bar may never have been drawn: a link opened the world, or this is the desk
  const html = document.documentElement, was = html.classList.contains("home-bar");
  mountHomeBar(homeModel().kinds);
  html.classList.toggle("home-bar", was);
}
const worldCan = () => { const e = homeModel().kinds.find((x) => kindOf(x.tile) === HOME_BAR_AGENT); return !ASSIST && !!e && barHolds(e.tile); };
window.addEventListener("message", (e) => {
  const d = e.data; if (!d || d.type !== "bina:azaria") return;
  const seat = worldSeat(e.source); if (!seat || !seat.here()) return;
  let from = ""; try { from = new URL(seat.f.src, location.href).origin; } catch (err) { return; }
  if (from !== e.origin) return;
  const told = (m) => { try { e.source.postMessage({ type: "bina:azaria", ...m }, from); } catch (err) { /* the world is gone */ } };
  if (d.op === "hello") told({ op: "can", on: worldCan() });
  else if (d.op === "did") { const f = WORLD.asked.get(d.n); if (f) f(String(d.say || "")); }
  else if (d.op === "close") { if (WORLD.on === e.source) BinaBubble.close(); }
  else if (d.op === "open") {
    if (WORLD.on === e.source && BinaBubble.isOpen()) return told({ op: "opened" });
    if (worldCan()) worldBar();
    const on = worldCan() && BinaBubble.over({
      told, box: () => (seat.here() ? seat.f.getBoundingClientRect() : null),
      order: (text) => new Promise((done) => {
        const n = ++WORLD.n, end = (say) => { clearTimeout(late); WORLD.asked.delete(n); done(say); }, late = setTimeout(() => end(""), WORLD_DO_MS);
        WORLD.asked.set(n, end); told({ op: "do", n, text });
      }),
      closed: (m) => { WORLD.on = null; told({ op: "closed", ...m }); },
    });
    WORLD.on = on ? e.source : null;
    told({ op: on ? "opened" : "no" });
  }
});

// The herd's apps stand on desks in that world, each by the name it has on its own DGO, and this console shows some of them and not
// others (DGO-4690). So the world asks which: the names of the tiles alone, by the same rule of who is heard.
//   in   { type: "bina:tiles" } → { type: "bina:tiles", tiles: [id, …], open: [[id, seconds], …] }
// `open` is what this person has open here and how long ago he left it: over that app's desk the world says who is at it
// now (DGO-4678). Which app, and never what is on its screen. On a telephone one app is before him, until the address is
// another's: the next app, the home, a screen of the console's own.
const WORLD_OPEN_S = 600;
window.addEventListener("hashchange", () => {
  const o = OPEN[0], at = parseModuleHash(), m = at && BinaModuleRef.resolve(MODULES, at[1]);
  if (o && !o.left && (!m || m.id !== o.id)) { o.left = Date.now(); openSave(); }
});
function worldOpen() {
  const now = Date.now(), rows = window.BinaDesktop && BinaDesktop.isOn()
    ? BinaDesktop.wm.wins().filter((w) => !w.sleeping).sort((a, b) => (b.lastFocus || 0) - (a.lastFocus || 0)).map((w) => [String(w.mid).replace(/^ext:/, ""), 0])
    : OPEN.filter((o) => o.left).map((o) => [o.id, Math.round((now - o.left) / 1000)]);
  return rows.filter(([id, s]) => { const m = MODULES.find((x) => x.id === id); return s >= 0 && s <= WORLD_OPEN_S && m && kindOf(m) !== WORLD_KIND; }).slice(0, 8);
}
window.addEventListener("message", (e) => {
  if (!e.data || e.data.type !== "bina:tiles") return;
  const seat = worldSeat(e.source); if (!seat || !seat.here()) return;
  let from = ""; try { from = new URL(seat.f.src, location.href).origin; } catch (err) { return; }
  if (from === e.origin) try { e.source.postMessage({ type: "bina:tiles", tiles: MODULES.map((m) => m.id), open: worldOpen() }, from); } catch (err) { /* the world is gone */ }
});

// THE PHONE'S HOME IS A LAUNCHER, as the approved simulation (msg 2199 on 2187; the owner on it, msg 2295: «זה צריך
// להיות התצוגה של השלכה במובייל מעכשו … לעבור על כל הפרטים הקטנים», DGO-1883): the day on top (homeTitle), a grid of
// round icons over the home's bar, and every app in the DRAWER — a sheet a swipe up on the home opens: the search on
// top, the five most used, then every app by name, then the computers and the linked offices.
// WHAT STANDS ON IT, AND WHERE, is home-layout.js: a few apps and the folders, and then as the person arranged it (msg
// 9475: «רק את עזריה, פגישות, אתרים … כל השאר מאורגן בתקיות»; before it, twelve icons, a folder and a dock of four with no
// names). Here is only how it is drawn. The phone's shell only (style.css `.ph`, `.pd`, `.pf`): the desk's «בית» and a
// console in a desk's window keep homeBody.
const PHONE_SUGGEST = ["bina", "drive", ["project-pln", "plane"], ["mail", "mailview"], "recorder"];
function pickKinds(kinds, list) {
  const by = new Map(kinds.map((e) => [kindOf(e.tile), e]));
  return list.map((k) => [].concat(k).map((x) => by.get(x)).find(Boolean)).filter(Boolean);
}
function phoneHome(kinds, offices) {
  const tiles = (es) => es.map((e) => homeTile(e.tile, e.copies)).join("");
  // every app by the name its tile shows, in the order of the office's language
  const byName = kinds.slice().sort((a, b) => String(modName(a.tile)).localeCompare(String(modName(b.tile)), shellLocale()));
  const by = new Map(kinds.map((e) => [kindOf(e.tile), e]));
  const grid = HOME_LAYOUT.view(kinds).map((n) => (n.f ? homeCell("f:" + n.f, folderTile(n.name, n.apps.map((k) => by.get(k).tile), n.f), "")
    : homeCell(n.k, tiles([by.get(n.k)]), modName(by.get(n.k).tile)))).join("");
  return `<div class="ph"><div class="ph-grid">${grid}</div></div>` +
    `<div class="pf" id="phoneFolder" role="dialog" aria-modal="true" inert></div>` +
    `<div class="pd" id="phoneDrawer" role="dialog" aria-modal="true" aria-label="${t("כל היישומים", "All apps")}" inert><div class="pd-sheet">` +
    `<button type="button" class="pd-search"><span class="logo pd-mark" aria-hidden="true">${brandSvg()}</span>` +
    `<span>${t("חיפוש בלשכה", "Search the DGO")}</span></button><div class="pd-sug">${tiles(pickKinds(kinds, PHONE_SUGGEST))}</div>` +
    `<div class="pd-all">${tiles(byName)}</div>` + officesSection(t("מחשבי הלשכה", "The DGO's computers"), offices.filter((o) => o.herd)) +
    officesSection(t("לשכות מקושרות", "Linked DGOs"), offices.filter((o) => !o.herd)) + `</div></div>`;
}
// One place on the home, or in a folder: the tile, and — seen only while the home is arranged — the «−» that takes it off
function homeCell(key, tile, name) {
  return `<div class="ph-cell" data-key="${esc(key)}">${tile}` +
    (name ? `<button type="button" class="ph-off" aria-label="${esc(t(`הסרת ${name} ממסך הבית`, `Remove ${name} from the home`))}"></button>` : "") + `</div>`;
}
// A divided ring pressed in its middle: the folder's own box, holding the app's copies — each named by its computer and
// wearing that computer's whole ring.
const copiesBox = (name, list) => `<div class="pf-box"><div class="pf-name">${esc(name)}</div><div class="pf-grid">${list.map(copyTile).join("")}</div></div>`;
const copyTile = (m) => homeTile(m, null).replace(/(<span class="lt-nm">)[^<]*/, (_x, a) => a + esc(remoteInfo(m) ? officeName(remoteInfo(m)) : t("הלשכה הזאת", "This DGO")));
// A folder's tile: four of its apps in small, each in its group's colour, and the folder's name under them.
function folderTile(name, mods, id) {
  return `<button type="button" class="lt pf-tile" aria-haspopup="dialog" aria-expanded="false" data-folder="${esc(id)}">` +
    `<span class="lt-ic pf-ic" aria-hidden="true">${mods.slice(0, 4).map((m) =>
      `<i data-hue="${GROUP_HUE[groupOf(m)] || "grey"}">${mIcon(m.icon)}</i>`).join("")}</span>` +
    `<span class="lt-nm">${esc(name)}</span></button>`;
}
// The folder's box: its name, which a tap writes over, and its apps, four to a row
function folderBox(id) {
  const { kinds } = homeModel(), n = HOME_LAYOUT.view(kinds).find((x) => x.f === id); if (!n) return null;
  const by = new Map(kinds.map((e) => [kindOf(e.tile), e]));
  return { name: n.name, html: `<div class="pf-box"><input class="pf-name" value="${esc(n.name)}" maxlength="40" autocomplete="off" enterkeyhint="done" aria-label="${t("שם התיקייה", "The folder's name")}">` +
    `<div class="pf-grid">${n.apps.map((k) => homeCell(k, homeTile(by.get(k).tile, by.get(k).copies), modName(by.get(k).tile))).join("")}</div></div>` };
}
// One box for whatever is open over the home: a folder, by its id in the arrangement, or a tile's copies (`box`). It
// opens with a step in the history, as the drawer does, so the phone's back closes it; `quiet` leaves the history alone.
let folderOpen = "";
const folderNow = () => folderOpen;
function setFolder(on, { id = "", name = "", box = "", from = null, quiet = false } = {}) {
  const html = document.documentElement, pf = $("#phoneFolder"), writing = document.activeElement;
  if (!on && writing && writing.matches("input.pf-name")) writing.blur();      // its new name is kept (home-layout.js), while it is still open
  if (!pf || on === html.classList.contains("folder-on")) return;
  const tileOf = (f) => (f ? $(`#content .pf-tile[data-folder="${CSS.escape(f)}"]`) : null);
  if (on) {
    const made = id ? folderBox(id) : { name, html: box }; if (!made) return;
    folderOpen = id;
    pf.innerHTML = made.html; pf.setAttribute("aria-label", made.name);
  }
  const tile = tileOf(folderOpen);
  html.classList.toggle("folder-on", on);
  pf.inert = !on;
  if (tile) tile.setAttribute("aria-expanded", String(on));
  if (on) {
    try { if (!quiet) history.pushState({ folder: 1 }, ""); } catch (e) {}
    pf._from = from || tile;
    const first = pf.querySelector(".lt"); if (first) first.focus({ preventScroll: true });
  } else {
    folderOpen = "";
    const back = pf._from && pf._from.isConnected ? pf._from : tile;
    if (back && !HOME_LAYOUT.busy()) back.focus({ preventScroll: true });     // not while its own app is carried out of it
    if (!quiet && history.state && history.state.folder) history.back();
  }
}
// The home drawn anew under an open folder (the list of apps changed, or the person moved one): the box is drawn anew
// too, where it was; a folder that is no longer there is closed.
function folderAgain() {
  if (!document.documentElement.classList.contains("folder-on")) return;
  const pf = $("#phoneFolder"), made = folderOpen ? folderBox(folderOpen) : null;
  if (!made) { document.documentElement.classList.remove("folder-on"); folderOpen = ""; if (history.state && history.state.folder) history.back(); return; }
  pf.innerHTML = made.html; pf.setAttribute("aria-label", made.name); pf.inert = false;
  const tile = $(`#content .pf-tile[data-folder="${CSS.escape(folderOpen)}"]`); if (tile) tile.setAttribute("aria-expanded", "true");
}
// The drawer leaves a step in the history when it opens, as Android's does, so the phone's back closes it.
function setDrawer(on) {
  const pd = $("#phoneDrawer"), html = document.documentElement;
  if (!pd || on === html.classList.contains("drawer-on")) return;
  html.classList.toggle("drawer-on", on);
  pd.inert = !on;
  if (on) {
    pd.querySelector(".pd-sheet").scrollTop = 0;
    try { history.pushState({ drawer: 1 }, ""); } catch (e) {}
  } else if (history.state && history.state.drawer) history.back();
}
// Wired once: a swipe up (or the wheel) on the phone's home opens the drawer; a swipe down from its top, the wheel up
// there, Esc and back close it. Not on the home's bar — a swipe up there is «פתוחים» (renderHome).
let drawerWired = false;
function wireDrawer() {
  if (drawerWired) return;
  drawerWired = true;
  const html = document.documentElement;
  // drawn = the phone's shell shows the launcher (a fixed element has no offsetParent, so its boxes are asked)
  const onHome = () => { const ph = $("#content .ph"); return html.classList.contains("at-home") && !!$("#phoneDrawer") && !!ph && ph.getClientRects().length > 0; };
  const sheetTop = () => { const s = $("#phoneDrawer .pd-sheet"); return !s || s.scrollTop <= 0; };
  let y0 = null, fromTop = false, fromBar = false, pageTop = true, homeEnd = true;
  document.addEventListener("touchstart", (e) => {
    y0 = null;
    // an overlay's own swipes are its own: a card swiped up in the recents, a drag in the search, the handle's hold
    if (!onHome() || shadeOn() || e.touches.length !== 1 || html.classList.contains("folder-on") || HOME_LAYOUT.editing()
      || e.target.closest(".hbar, .modal-ov, .shade, .switcher, .pal-ov, .nav-pill")) return;
    y0 = e.touches[0].clientY;
    fromTop = sheetTop();
    fromBar = !!e.target.closest(".topbar");   // the At a Glance: a pull down there is the shade's, never the drawer's
    // a short screen scrolls the launcher with the page (style.css): a pull down there scrolls back up first
    // …and so does a home with more on it than the screen holds: the drawer opens from its end, the shade from its top
    const long = $("#content .ph.scrolls");
    pageTop = (document.scrollingElement || document.documentElement).scrollTop <= 0 && (($("#content") || {}).scrollTop || 0) <= 0 && (!long || long.scrollTop <= 0);
    homeEnd = !long || long.scrollTop + long.clientHeight >= long.scrollHeight - 2;
  }, { passive: true });
  document.addEventListener("touchend", (e) => {
    if (y0 === null || HOME_LAYOUT.editing()) { y0 = null; return; }      // a tile was taken in this touch: it is not a swipe
    const dy = e.changedTouches[0].clientY - y0;
    y0 = null;
    // closed: up is the drawer, down is the shade (msg 2255, the simulation's home surface)
    if (!html.classList.contains("drawer-on")) { if (dy < -48 && !fromBar && homeEnd) setDrawer(true); else if (dy > 64 && pageTop) setShade(true); }
    else if (dy > 64 && fromTop) setDrawer(false);
  }, { passive: true });
  document.addEventListener("wheel", (e) => {
    if (!onHome() || HOME_LAYOUT.editing() || e.target.closest(".modal-ov,.pf,.ph.scrolls")) return;
    if (!html.classList.contains("drawer-on")) { if (e.deltaY > 30) setDrawer(true); }
    else if (e.deltaY < -30 && sheetTop()) setDrawer(false);
  }, { passive: true });
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && html.classList.contains("drawer-on") && !document.querySelector(".modal-ov")) setDrawer(false);
  });
  window.addEventListener("popstate", () => {
    if (html.classList.contains("drawer-on") && !(history.state && history.state.drawer)) setDrawer(false);
    if (html.classList.contains("folder-on") && !(history.state && history.state.folder)) setFolder(false);
  });
  document.addEventListener("click", (e) => { if (e.target.closest(".pd-search")) openPalette(); });
  // the folder: its tile opens it; a tap beside its box and Esc close it; an app in it opens in the folder's place in
  // the history, so the phone's back from that app is the home in one press
  document.addEventListener("click", (e) => {
    const ft = e.target.closest("#content .pf-tile");
    if (ft) return setFolder(true, { id: ft.dataset.folder, from: ft });
    const many = e.target.closest("#content .lt[data-copies]");
    if (many && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
      const { one, all, name } = ringPress(e, many);
      if (one) {
        e.preventDefault();
        if (!many.closest(".pf")) { location.hash = `#/m/${one.id}`; return; }
        html.classList.remove("folder-on"); location.replace(`#/m/${one.id}`); return;
      }
      // the middle: the copies — over the home itself; inside the drawer or a folder the tile opens its own copy, as ever
      if (many.closest(".ph") && $("#phoneFolder")) {
        e.preventDefault();
        return setFolder(true, { name, box: copiesBox(name, all), from: many });
      }
    }
    if (!e.target.closest(".pf")) return;
    const a = e.target.closest("a[href]");
    if (a) { e.preventDefault(); html.classList.remove("folder-on"); location.replace(a.getAttribute("href")); return; }
    if (!e.target.closest(".pf-box")) setFolder(false);
  });
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && html.classList.contains("folder-on")) { e.preventDefault(); setFolder(false); }
  });
}

// THE SHADE (msg 2255: «פשוט מערכת הפעלה פיקסל»; the approved simulation §4–5, DGO-1883): a pull down on the phone's
// home brings it from the top — the time and the day, the quick settings, and the notifications. Every tile does what
// it says with what the console already has (the theme, full screen, the one search, the recents, the agent, the
// office's main action), and a tile for an app the office does not run is left out. As the simulation's first pull
// (msg 2388: «כמו בהדגמה»), the tiles are round icons four to a row, each named for a screen reader and a long press;
// the account is the head's, as a Pixel's quick settings carry the user; and the notifications are the OFFICE'S — the
// newest unread of its notifications app (/api/shade-notes), each under the app it came from, a tap opening where it
// points. None is ever made up: no app or no answer says so in words. It is the whole screen, as the demo's (glass
// over the home), closed by a swipe up, its grip, Esc and the phone's back.
const shadeOn = () => document.documentElement.classList.contains("shade-on");
const themeDark = () => {
  const t = document.documentElement.getAttribute("data-theme");
  return t ? t === "midnight" : matchMedia("(prefers-color-scheme: dark)").matches;
};
function shadeTiles() {
  const tiles = homeTiles(), az = tiles.find((m) => kindOf(m) === "bina"), go = recorderOf(tiles);
  return [
    { k: "theme", icon: "palette", name: t("עיצוב כהה", "Dark theme"), on: themeDark() },
    { k: "focus", icon: "monitor", name: t("מסך מלא", "Full screen"), on: focusOn() },
    { k: "search", icon: "search", name: t("חיפוש", "Search") },
    { k: "recents", icon: "layers", name: t("יישומים פתוחים", "Open apps") },
    az && { k: "app", id: az.id, icon: az.icon, name: modName(az) },
    go && { k: "app", id: go.id, go: CENTER_GO, icon: go.icon, name: modName(go) },
    ...["alerts", "settings"].map((k) => tiles.find((m) => kindOf(m) === k)).filter(Boolean)
      .map((m) => ({ k: "app", id: m.id, icon: m.icon, name: modName(m) })),
  ].filter(Boolean);
}
function paintShade() {
  const sh = $("#phoneShade"); if (!sh) return;
  const now = new Date();
  sh.querySelector(".sh-time").textContent = now.toLocaleTimeString(shellLocale(), { hour: "2-digit", minute: "2-digit" });
  sh.querySelector(".sh-date").textContent = now.toLocaleDateString(shellLocale(), { weekday: "long", day: "numeric", month: "long" });
  sh.querySelector(".sh-me").textContent = (((ME && ME.name) || "?").trim().charAt(0) || "?");
  sh.querySelector(".sh-qs").innerHTML = shadeTiles().map((t) =>
    `<button class="sh-tile" type="button" data-qs="${t.k}"${t.id ? ` data-id="${esc(t.id)}"` : ""}${t.go ? ` data-go="${esc(t.go)}"` : ""}` +
    `${"on" in t ? ` aria-pressed="${t.on}"` : ""} aria-label="${esc(t.name)}" title="${esc(t.name)}">${mIcon(t.icon)}</button>`).join("");
  fetch("/api/shade-notes", { cache: "no-store" }).then((r) => r.json()).catch(() => ({ ok: false }))
    .then((d) => { if (shadeOn()) paintNotes(sh.querySelector(".sh-notes"), d); });
}
// A notification under the app it came from (its `source` is the app's kind); one from no app the office shows is
// the notifications app's own. Its text in the person's language: a body mostly in another script is left out — the
// title says what happened, and the notifications app holds the rest.
const latinHeavy = (s) => (s.match(/[A-Za-z]/g) || []).length > (s.match(/[\u0590-\u05FF]/g) || []).length;
// the other script is the office's other language: in an English office the body left out is the Hebrew one, and a
// body of neither (digits, a time) stays in both (DGO-3311)
const hebrewHeavy = (s) => (s.match(/[֐-׿]/g) || []).length > (s.match(/[A-Za-z]/g) || []).length;
const otherScript = (s) => (SHELL_LANG.en() ? hebrewHeavy(s) : latinHeavy(s));
// a source that is a service's name and not its app's kind: Azaria's agent writes as `bina-ds`, and as `azaria` since
// azaria is the agent's app (DGO-3933) — the same tile. One line, ending in its `;`: test_shade_notes reads it so.
const NOTE_KIND = { "bina-ds": "bina", "azaria": "bina" };
function noteWhen(iso) {
  const at = new Date(iso || ""); if (isNaN(at)) return "";
  const day = (d) => d.toDateString(), now = new Date(), y = new Date(now - 864e5);
  return day(at) === day(now) ? at.toLocaleTimeString(shellLocale(), { hour: "2-digit", minute: "2-digit" })
    : day(at) === day(y) ? t("אתמול", "Yesterday") : at.toLocaleDateString(shellLocale(), { day: "numeric", month: "numeric" });
}
function paintNotes(box, d) {
  if (!box) return;
  const notes = (d && d.notes) || [];
  if (!notes.length) {
    box.innerHTML = `<div class="sh-notifs">${mIcon("bell")}<span>${d && d.ok ? t("אין התראות חדשות", "No new notifications")
      : t("ההתראות לא זמינות כרגע", "Notifications are not available right now")}</span></div>`;
    return;
  }
  const tiles = homeTiles(), alerts = tiles.find((m) => kindOf(m) === "alerts");
  box.innerHTML = `<h2 class="sh-sec">${t("התראות", "Notifications")}</h2>` + notes.map((n) => {
    const src = String(n.source || ""), app = tiles.find((m) => kindOf(m) === (NOTE_KIND[src] || src)) || alerts;
    const own = String(n.link || "").match(/^\/?#\/[\w./-]*$/);   // a place in this console; anything else is the app's
    const href = own ? own[0].replace(/^\//, "") : app ? `#/m/${app.id}` : "";
    // its words in the office's language: `shown` from the notifications app (DGO-3678), else the words as written
    const w = n.shown && typeof n.shown === "object" ? n.shown : n;
    const body = String(w.body || "").trim(), title = String(w.title || "").trim();
    const hue = app ? GROUP_HUE[groupOf(app)] || "grey" : "mark";
    return `<a class="sh-note lt" data-hue="${hue}"${href ? ` href="${esc(href)}"` : ""}>` +
      `<span class="lt-ic" aria-hidden="true">${mIcon(app ? app.icon : "bell")}</span><span class="sh-note-tx">` +
      `<small>${esc(app ? modName(app) : t("התראות", "Notifications"))}${noteWhen(n.last_seen || n.created_at) ? ` · <span class="num">${esc(noteWhen(n.last_seen || n.created_at))}</span>` : ""}</small>` +
      `<b dir="auto">${esc(title)}</b>${body && !otherScript(body) ? `<span dir="auto">${esc(body)}</span>` : ""}</span></a>`;
  }).join("");
}
// `quiet`: closed on the way to somewhere else — its history entry is that move's to replace (the app tiles) or keep
let SH_FROM = null;   // what had the focus when it opened: it gets it back
function setShade(on, quiet) {
  const sh = buildShade(), html = document.documentElement;
  if (on === shadeOn()) return;
  html.classList.toggle("shade-on", on);
  sh.inert = !on;
  if (on) {
    SH_FROM = document.activeElement;
    paintShade();
    try { history.pushState({ shade: 1 }, ""); } catch (e) {}
    // the focus goes into the dialog, onto the sheet itself: a ring on its first tile is not the demo's, and a
    // keyboard's next Tab is that tile
    sh.querySelector(".sh-panel").focus({ preventScroll: true });
    return;
  }
  if (!quiet && SH_FROM && SH_FROM.isConnected && SH_FROM !== document.body) SH_FROM.focus({ preventScroll: true });
  SH_FROM = null;
  if (!quiet && history.state && history.state.shade) history.back();
}
function buildShade() {
  let sh = $("#phoneShade");
  if (sh) return sh;
  sh = el("div", "shade");
  sh.id = "phoneShade"; sh.inert = true;
  sh.setAttribute("role", "dialog"); sh.setAttribute("aria-modal", "true");
  sh.setAttribute("aria-label", t("הגדרות מהירות והתראות", "Quick settings and notifications"));
  sh.innerHTML = `<div class="sh-panel" tabindex="-1"><div class="sh-head"><b class="sh-time num" dir="ltr"></b><span class="sh-date"></span>` +
    `<button class="icon-btn tb-me sh-me" type="button" title="${t("החשבון שלך: מי מחובר, והתנתקות", "Your account: who is signed in, and sign out")}" ` +
    `aria-label="${t("החשבון שלך", "Your account")}" aria-haspopup="menu" aria-expanded="false"></button></div>` +
    `<div class="sh-qs"></div><div class="sh-notes"></div>` +
    `<button class="sh-grab" type="button" aria-label="${t("סגירה", "Close")}"></button></div>`;
  document.body.appendChild(sh);
  sh.addEventListener("click", (e) => {
    if (e.target === sh || e.target.closest(".sh-grab")) return setShade(false);
    const me = e.target.closest(".sh-me"); if (me) return meMenu(me);
    const note = e.target.closest(".sh-note[href]");
    if (note) { e.preventDefault(); setShade(false, true); location.replace(note.getAttribute("href")); return; }
    const t = e.target.closest("[data-qs]"); if (!t) return;
    const k = t.dataset.qs;
    if (k === "theme") {
      const next = themeDark() ? "light" : "midnight";
      try { localStorage.setItem("do-theme", next); } catch (err) { /* private mode: this page keeps it */ }
      applyThemeTo(document, next); themeIntoFrame(); paintShade();
      const again = sh.querySelector('[data-qs="theme"]'); if (again) again.focus({ preventScroll: true });   // drawn anew
      return;
    }
    // an app opens in the shade's place in the history, so the phone's back leaves it in one press; full screen pushes
    // an entry of its own right away (toggleFocus), which a back() now would undo — those two close quietly. The search
    // and the recents keep no history: the shade's entry goes back first.
    if (k === "app") { setShade(false, true); location.replace("#/m/" + t.dataset.id + (t.dataset.go || "")); return; }
    if (k === "focus") { setShade(false, true); toggleFocus(); return; }
    setShade(false);
    if (k === "search") openPalette();
    else if (k === "recents") renderSwitcher();
  });
  let y0 = null;
  sh.addEventListener("touchstart", (e) => {
    // a list of notifications taller than its room scrolls under the finger: a swipe up there is the list's
    const list = e.target.closest(".sh-notes"), scrolls = list && list.scrollHeight > list.clientHeight + 1;
    y0 = e.touches.length === 1 && !scrolls ? e.touches[0].clientY : null;
  }, { passive: true });
  sh.addEventListener("touchend", (e) => {
    if (y0 !== null && e.changedTouches[0].clientY - y0 < -48) setShade(false);
    y0 = null;
  }, { passive: true });
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && shadeOn()) { e.preventDefault(); setShade(false); } });
  window.addEventListener("popstate", () => { if (shadeOn() && !(history.state && history.state.shade)) setShade(false, true); });
  window.addEventListener("hashchange", () => { if (shadeOn()) setShade(false, true); });
  return sh;
}

// THE HOME'S BODY — one drawing for both shells (DGO-2132): the phone's home (renderHome) and the desk's «בית»
// (desktop.js openHome) draw it from the same model, so a computer and a phone cannot show two different homes.
// `kinds` are homeModel()'s (a tile per kind and its copies), `offices` the machines and offices to show, `extra`
// apps the console does not frame (the desk's search adds them). "" when there is nothing at all to draw.
// A REGISTRY THAT DID NOT ARRIVE IS A SENTENCE, NEVER AN EMPTY SCREEN. Measured: on the HP under load the home drew its
// own title over nothing at all — not one tile, not one word about why (the owner's own shot, msgs 2881 and 3167:
// «באג זה איטי מידי ולא עובד», «הבאג עדיין קיים»). The read answers `REGISTRY.error`; the card says it and offers the
// same read again, and a home that really holds no app says THAT instead — the two are different facts and only one of
// them is a fault.
const emptyRegistryCard = () => {
  const why = String((REGISTRY && REGISTRY.error) || "");
  return `<div class="wcard" id="empty-registry"><h3>${why ? t("רשימת היישומים לא נטענה", "The list of apps did not load") : t("אין כאן עדיין יישום", "No app here yet")}</h3>` +
    `<div class="sub">${why
      ? t(`הבקשה לקונסול לא ענתה (${esc(why)}). היישומים עצמם לא נפגעו — רק הרשימה לא הגיעה.`, `The console did not answer the request (${esc(why)}). The apps themselves are fine — only the list did not arrive.`)
      : t("הלשכה הזאת עלתה, ואף יישום לא הותקן בה. אפשר להתקין מהמסך של ניהול היישומים.", "This DGO is up, and no app is installed on it. You can install some from the app management screen.")}</div>` +
    `<div style="margin-top:4px"><button class="btn" id="registry-again" type="button">${t("נסה שוב", "Try again")}</button></div></div>`;
};
// …and the one door the card has: the same read, the same screen, drawn again when it answers.
function wireRegistryAgain() {
  const b = $("#registry-again");
  if (!b) return;
  b.onclick = () => {
    b.disabled = true;
    b.textContent = t("טוען…", "Loading…");
    refreshModules(true).catch(() => { b.disabled = false; b.textContent = t("נסה שוב", "Try again"); });
  };
}

function homeBody(kinds, offices, extra) {
  const copies = new Map(kinds.map((e) => [e.tile, e.copies]));
  const main = inGroups(kinds.map((e) => e.tile).concat(extra || [])).map((s) => homeSection(s, (m) => copies.get(m))).join("");
  const side = officesSection(t("מחשבי הלשכה", "The DGO's computers"), offices.filter((o) => o.herd)) +
    officesSection(t("לשכות מקושרות", "Linked DGOs"), offices.filter((o) => !o.herd));
  if (!main && !side) return emptyRegistryCard();
  return `<div class="lh"><div class="lh-main">${main}</div>` +
    `${side ? `<aside class="lh-side" aria-label="${t("מחשבים ולשכות", "Computers and DGOs")}">${side}</aside>` : ""}</div>`;
}
// A linked office's page, drawn for both shells as well: its head, and `mods` — its apps, or the ones a search kept.
function officePage(o, mods) {
  const r = remoteInfo(o.mods[0]) || {};
  return `<div class="lh lh-office"><div class="lh-main">` +
    `<div class="lo-head${o.off ? " is-off" : ""}"${o.hue ? ` data-office-hue="${esc(o.hue)}"` : ""}>` +
    `<span class="lo-ic">${mIcon(o.animal || "building")}</span><span class="lo-tx"><b dir="auto">${esc(o.label)}</b>` +
    `<small>${o.off ? `${t("אין חיבור כרגע", "not connected")}${r.why ? " — " + esc(r.why) : ""}`
      : `${o.herd ? t("מחשב של הלשכה", "The DGO's computer") : t("לשכה מקושרת", "Linked DGO")} · ${appsCount(o.mods.length)}`}</small></span></div>` +
    inGroups(mods).map((s) => homeSection(s, null)).join("") + `</div></div>`;
}

function renderHome() {
  if (HOME_LAYOUT.busy()) {                // a tile is in the person's hand: drawn when it is put down (home-layout.js) —
    document.documentElement.classList.add("at-home");          // and the home stays under it (route() took it off)
    if (folderOpen) document.documentElement.classList.add("folder-on");
    return;
  }
  setActive("");
  setViewTitle(null);
  showContent();
  const { kinds, offices } = homeModel();
  // The home screen is its tiles (the owner, 2026-11-18, msg 1270, DGO-1892): no clock and no account button inside
  // the view — the office's name is the top bar's title here, and the account is the bar's last control (#tbMe).
  $("#content").innerHTML = homeBody(kinds, offices, []) + phoneHome(kinds, offices);
  wireRegistryAgain();          // the card homeBody drew in place of an empty screen (`#registry-again`)
  homeTitle();
  wireDrawer();
  folderAgain();
  HOME_LAYOUT.drawn();
  // The home's bar stands in the bottom bar's place (style.css `home-bar`; route() takes it off), and carries the
  // bottom bar's hand: a swipe up opens «פתוחים», a swipe along walks the open apps (gestures.js).
  mountHomeBar(kinds);
}

// A linked office's own page (`#/o/<office>`): every app it gives this office, in the home's groups — the copies the
// home folds into one tile, and another business's apps, which the home never mixes into this business's own.
function renderOffice(id) {
  setViewTitle(null);
  showContent();
  // `at-home` on both answers: the page is drawn from the registry, so a registry that changes redraws it (freshen) —
  // the card below too, which becomes the office's page the moment that office is linked (the second reader).
  document.documentElement.classList.add("at-home");
  const o = homeModel().offices.find((x) => x.id === id);
  if (!o) {
    setActive(null);
    $("#content").innerHTML = `<div class="wcard"><h3>${t("אין לשכה מקושרת בשם הזה", "No linked DGO has this name")}</h3>` +
      `<div class="sub">${t(`הכתובת מבקשת <bdi>${esc(id)}</bdi>, והלשכה הזאת לא מקושרת אליה כרגע.`, `The address asks for <bdi>${esc(id)}</bdi>, and this DGO is not linked to it right now.`)} ` +
      `<a href="#/">${t("לכל היישומים", "All the apps")}</a></div></div>`;
    return;
  }
  setActive("");                          // an office's page is one of the home's: «בית» stays lit
  $("#content").innerHTML = officePage(o, o.mods);
  $("#viewTitle").textContent = o.label;
}

// NO SIDE RAIL (DGO-2132 — the owner, 2026-11-20: «חייב לנקות את המצב קונסולה אחת ולתמיד»). This shell is the
// phone's — and every screen narrower than the desk's 1024px — so its navigator is the home and the bar under it
// (buildBottomNav); a computer is the desk (desktop.js), whose «בית» draws the same home. The rail that stood beside
// the frame on a computer (the shared side menu's markup, its pin «nav.pin.desktop», its fold while an app was open,
// DGO-160) went with the computer's old shell; the browser's old keys are taken out once at boot (forgetRail).
function forgetRail() {
  try { localStorage.removeItem("nav.pin.desktop"); localStorage.removeItem("railCollapsed"); } catch (e) { /* none kept */ }
}

// ── full screen: the app in the whole screen, and a way back that cannot be hidden ──────────────
// The owner's ask (2026-10-12): «איך כדאי לאפשר מצב מסך מלא וחזרה כדי לאפשר את ייעול השימוש במסך».
// On a phone the shell's own chrome is paid twice — 58px of top bar above the app, 60px of tab bar
// below — and 15% of the screen is not a detail. Two layers, one control, because whoever is holding
// the phone does not care which of them is which:
//
//   * the SHELL's chrome goes by the class `bare`, which desktop.css already defines for a console
//     view shown inside a desktop window (html.bare .side/.topbar/.bottomnav). Same rule, given a
//     door a phone can reach — plus ONE line it needs to be honest, in style.css: the phone block
//     reserves the tab bar's 60px inside the embed (.embed{inset:0 0 60px 0}), and a reservation
//     without the bar is a 60px hole under the app.
//   * the BROWSER's own chrome goes by the Fullscreen API, where the browser allows it: no page can
//     hide an address bar any other way. A refusal or an unsupported browser is not a failure of
//     this mode — the API is asked for, never depended on.
//
// The way back is the chip in index.html, Esc, or the phone's own back button — and NOT only the
// button that just disappeared with the chrome: a state that hides its own control is a trap, and
// this is the one place the shell could set one.
const FOCUS_KEY = "do-focus";
const focusSaved = () => { try { return localStorage.getItem(FOCUS_KEY) === "1"; } catch (e) { return false; } };
const focusOn = () => document.documentElement.classList.contains("focus");
// #focusBtn's name follows its state, so it is named here and not by shell-lang's data-title-en (DGO-3868: an English
// office read «מסך מלא» on every screen) — again when the office's language arrives, which may be after boot named it.
function focusLabel(on) {
  const b = $("#focusBtn"); if (!b) return;
  const label = on ? t("יציאה ממסך מלא", "Exit full screen") : t("מסך מלא", "Full screen");
  b.setAttribute("aria-pressed", String(on));
  b.title = label; b.setAttribute("aria-label", label);
}
document.addEventListener("bina-lang", () => focusLabel(focusOn()));
function applyFocus(on, opts) {
  const save = !opts || opts.save !== false;
  document.documentElement.classList.toggle("focus", on);
  document.documentElement.classList.toggle("bare", on);
  focusLabel(on);
  if (save) { try { localStorage.setItem(FOCUS_KEY, on ? "1" : "0"); } catch (e) { /* private mode */ } }
  focusToFrame(on);
  searchToFrame();                          // the bar's search goes with the bar, and comes back with it (DGO-1507)
  if (!on) leaveFullscreen();
}
// The embedded app's own navigation is the app's to hide — and it is the other half of the same
// screen: on a phone the agent's rail is 57px of a 390px frame (15% of the width, always), and its
// side panel opens over another 45–70%. So the shell DECLARES its state on the app's own document
// (`data-shell-focus`), exactly as it already declares the theme there (`applyThemeTo`), and the
// app's plugin reads it: one writer of one fact, and an app that knows nothing about it simply
// ignores the attribute. Same-origin by construction — every app is proxied under /a/<name>/.
function focusToFrame(on) {
  const f = $("#frame");
  if (!f) return;
  try {
    const d = f.contentDocument;
    if (d && d.documentElement) d.documentElement.toggleAttribute("data-shell-focus", !!on);
  } catch (e) { /* a frame not loaded yet, or a future cross-origin app: the shell's half still works */ }
}

function askFullscreen() {
  if (!document.fullscreenEnabled || !document.documentElement.requestFullscreen) return;
  document.documentElement.requestFullscreen().catch(() => { /* refused: focus mode is still on */ });
}
function leaveFullscreen() {
  if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
}
function toggleFocus() {
  if (focusOn()) { applyFocus(false); return; }
  applyFocus(true);
  askFullscreen();
  // An entry of its own, so the phone's back button is a way out as well. (`#` routes use the hash,
  // so this does not disturb the router.)
  try { history.pushState({ doFocus: 1 }, ""); } catch (e) { /* about:blank frames */ }
}
function focusInit() {
  // A console view inside a desktop WINDOW arrives as `?bare=1` and is desktop.js's business: its
  // chrome is deliberately off there, and a floating exit button inside such a window would be
  // chrome of its own.
  if (new URLSearchParams(location.search).has("bare")) return;
  const fb = $("#focusBtn"); if (fb) fb.onclick = toggleFocus;
  const fx = $("#focusExit"); if (fx) fx.onclick = () => applyFocus(false);
  window.addEventListener("popstate", () => { if (focusOn()) applyFocus(false); });
  window.addEventListener("keydown", e => { if (e.key === "Escape" && focusOn()) applyFocus(false); });
  // A remembered choice is re-applied, and WITHOUT asking for the browser's fullscreen: browsers
  // grant that to a gesture only, and a page that asks on load is refused — silently, every time.
  if (focusSaved()) applyFocus(true, { save: false });
  else focusLabel(false);        // named after boot awaited the language: `bina-lang` may have fired before app.js ran
}

// ── B6 · theming: applied, not switched ────────────────────────────────────────
// A theme is JUST a set of CSS-variable overrides — the palettes live in style.css keyed on
// :root[data-theme], and the shell only decides which attribute is set. No JS touches a colour.
//
// The top bar's palette MENU was removed on the owner's request (2026-09-25), together with #hint
// and #installPill beside it: three ornaments that named no screen and no state the rail did not
// already carry. What stays is the APPLICATION of a theme, because `do-theme` may already be in
// localStorage from when the menu existed.
//
// "" means no attribute at all, which is not the same as "light": it lets @media
// (prefers-color-scheme) decide, so a person whose machine is dark gets a dark console without ever
// choosing anything.
// What «הגדרות» (settings-app.js) is given of the shell: who the person is, the tiles and their groups, the icon set, and
// the two choices this browser keeps — the theme and the rings — each written where the shell itself reads it.
function settingsCtx() {
  if (SIGNOUT === null) signoutAsk().then(() => { if ((parseModuleHash() || [])[1] === "settings") route(); });
  return {
    modules: MODULES, groups: GROUPS, groupOf, me: ME || {}, signout: SIGNOUT, icon: mIcon,
    theme: { get: themeSaved, set: (v) => {
      try { if (v) localStorage.setItem("do-theme", v); else localStorage.removeItem("do-theme"); } catch (e) { /* private mode: this page keeps it */ }
      applyThemeTo(document, v); themeIntoFrame();
      try { if (window.top !== window) applyThemeTo(window.top.document, v); } catch (e) { /* another origin frames this page */ }
    } },
    rings: { get: ringsOn, own: (hue) => {
      ownHue(hue);
      try { if (window.parent !== window && window.parent.ownHue) window.parent.ownHue(hue); } catch (e) { /* another origin frames this page */ }
    }, set: (v) => { try { if (v) localStorage.setItem("do-rings", "1"); else localStorage.removeItem("do-rings"); } catch (e) { /* private mode */ } } },
  };
}
// A theme chosen in one page of the DGO is every open page's: the desk, and each window on it.
window.addEventListener("storage", (e) => {
  if (e.key !== "do-theme" || e.newValue === e.oldValue) return;
  applyThemeTo(document, themeSaved()); themeIntoFrame();
  if (window.BinaDesktop && window.BinaDesktop.isOn && window.BinaDesktop.isOn()) window.BinaDesktop.setPref("bg", window.BinaDesktop.wm.prefs().bg);
});
const themeSaved = () => { try { return localStorage.getItem("do-theme") || ""; } catch (e) { return ""; } };
function applyThemeTo(doc, t) {
  if (!doc || !doc.documentElement) return;
  if (t) doc.documentElement.setAttribute("data-theme", t);
  else doc.documentElement.removeAttribute("data-theme");
}
// The embedded app is same-origin (the console proxies every app under /a/<name>/), so the shell can
// set the attribute on the app's own document and the app's bundled bina-ui.css does the rest. If a
// future app is ever cross-origin this throws and is swallowed: a themed shell around an unthemed
// app is a blemish, an exception during navigation is a broken console.
function themeIntoFrame() {
  const f = $("#frame");
  try { if (f && f.contentDocument) applyThemeTo(f.contentDocument, themeSaved()); } catch (e) {}
  focusToFrame(focusOn());     // the fact, not a request: the app folds its own navigation with it
}

// ── a link inside an app that points INTO the office opens HERE ───────────────────────────────────
// An app framed at `/a/<alias>/` is same-origin with this shell, so the shell can read its document —
// and it must, because a link in it to another part of the office was leaving the office: the agent's
// own answer carries a work-item link, the harness renders every absolute http(s) link with
// `target="_blank"` (its own renderer, by design), and the click opened a SECOND TAB that then asked
// for a sign-in — while the office was open, signed in, one click away (owner, 2026-10-09: «אין מצב
// שכל פעם שאני שולח לי קישור למשימה זה יפתח בחלון נוסף וידרוש לוגין»).
//
// What opens here is a URL THIS OFFICE serves: this console's own route (`#/m/<id>…`) or a tile's
// nested host (`<host>.<this console's host>`). Anything else — a site on the internet — is somebody
// else's page; a new tab is right for it and this listener does nothing to it.
//
// `officeTarget` is the rule, whole and pure, so the test can hold it without a browser.
function officeTarget(href, base, modules, here) {
  let u, me;
  try { u = new URL(href, base); me = new URL(base); } catch (e) { return null; }
  if (u.origin !== me.origin) {
    // a linked office's app lives on its own nested host, port-less match on the host name
    if (u.hostname.endsWith("." + me.hostname)) {
      const label = u.hostname.slice(0, -(me.hostname.length + 1));
      const m = (modules || []).find(x => (x.host || x.id) === label);
      if (m && m.external) return { module: m.id, path: u.pathname + u.search };
    }
    return null;
  }
  // a person's link (DGO-1433): `/go/<ref>`, which this console resolves into one of its own routes
  if (/^\/go(\/|$)/.test(u.pathname)) return { go: u.pathname + u.search };
  const route = /^#\/m\/([^/?#]+)([/?].*)?$/.exec(u.hash || "");
  if (route) {
    const m = (modules || []).find(x => x.id === route[1]);
    if (m) return { module: m.id, path: route[2] || "" };
    return null;
  }
  return null;
}

// …a `/go/<ref>` is asked of this console's own resolver, which answers the route as JSON when asked for JSON
// (app.py `go`), and the shell moves its own route: navigated as it is, the FRAME would load the shell again
// inside itself. A console that cannot answer: the address itself, as a top-level page.
function goTo(path) {
  fetch(path, { headers: { Accept: "application/json" }, credentials: "same-origin", redirect: "manual" })
    .then(r => (r.ok ? r.json() : null))
    .then(j => { if (j && typeof j.to === "string" && j.to.startsWith("/#/m/")) location.hash = j.to.slice(1); else location.assign(path); })
    .catch(() => location.assign(path));
}

// …and the listener that uses it, on the APP's document (the frame is replaced on every navigation,
// so the mark is put on the document, not on the shell).
function officeLinksIntoFrame() {
  const f = $("#frame");
  let doc;
  try { doc = f && f.contentDocument; } catch (e) { return; }   // cross-origin: not ours to read
  if (!doc || doc.__officeLinks) return;
  doc.__officeLinks = true;
  doc.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
    if (!a) return;
    const t = officeTarget(a.getAttribute("href"), doc.baseURI || location.href, MODULES);
    if (!t) return;
    e.preventDefault();
    e.stopPropagation();
    if (t.go) { goTo(t.go); return; }
    location.hash = "#/m/" + t.module + (t.path || "");
  }, true);
}

// ── ⌘K / Ctrl-K command palette ────────────────────────────────────────────────
function openPalette() {
  closePalette();
  const ov = el("div", "pal-ov");
  const box = el("div", "pal");
  box.innerHTML = `<input id="palInput" class="pal-input" placeholder="${t("חיפוש מסך…  (Esc לסגירה)", "Find a screen…  (Esc closes)")}" autocomplete="off">
                   <div id="palList" class="pal-list"></div>`;
  ov.appendChild(box); document.body.appendChild(ov);
  ov.onclick = e => { if (e.target === ov) closePalette(); };
  const input = $("#palInput"), list = $("#palList");
  let items = [], sel = 0, others = [];
  const render = () => {
    items = searchRows(input.value)
      .concat(others.filter(m => moduleMatches(m, input.value)));
    if (sel >= items.length) sel = Math.max(0, items.length - 1);
    list.innerHTML = items.map((m, i) => {
      const r = remoteInfo(m);
      // The palette's second column is what a search result is FILTERED on and what a person needs
      // to choose between two rows of the same name: for a remote app, the office it runs on (and
      // that it is not answering, when that is what was observed).
      //
      // The office is added here only when `desc` does not already END with it, because the
      // compiler appends it to a remote app's description itself (`serve.py`: every one of the 29
      // remote tiles carries `… · <office>`). Adding it unconditionally read "… · HP · HP" in the
      // palette — found on 2026-10-05 in a screenshot of the move's own tile, where the row's two
      // halves said the same thing.
      //
      // …and only for a REMOTE app at all: `r` is null for an app of this office, which is most of
      // them. 65e6f3d2 read `r.off` before asking, so the palette threw on its first local row and
      // ⌘K opened nothing, on every office that ran that build (hp-laptop from 2026-10-06 00:45
      // until this fix) — unseen because no flow ever opened the palette. `console/find` in
      // digital-office/sim/flow-qa.py does now, and it is what found this.
      //
      let d = m.desc || "";
      if (r) {
        const who = officeName(r) && !d.trimEnd().endsWith(officeName(r)) ? `${d ? " · " : ""}${officeName(r)}` : "";
        d = `${d}${who}${r.off ? " — " + t("אין חיבור כרגע", "not connected") : ""}`;
      }
      // the kind's other copies (searchRows `also`), each a chip named by where it runs — the desk's stack, on the row
      const also = (m.also || []).map((c) => {
        const rc = remoteInfo(c), where = rc ? officeName(rc) || rc.office : t("הלשכה הזאת", "This DGO");
        return `<button type="button" class="pal-cp${!rc ? " is-here" : rc.off ? " is-off" : ""}" data-cp="${esc(c.id)}"${rc && rc.hue ? ` data-office-hue="${esc(rc.hue)}"` : ""}` +
          ` title="${esc(modName(c) + " · " + where + (rc && rc.off ? " — " + t("אין חיבור כרגע", "not connected") : ""))}">${esc(where)}</button>`;
      }).join("");
      return `<div class="pal-item${i === sel ? " sel" : ""}${remoteCls(m)}"${r && r.hue ? ` data-office-hue="${esc(r.hue)}"` : ""} data-i="${i}" title="${esc(remoteTip(m))}"><span class="pal-ic">${mIcon(m.icon)}</span>` +
        `<span class="pal-t">${esc(modName(m))}</span><span class="pal-d">${esc(modDesc(m) || d)}</span>` +
        (also ? `<span class="pal-cps">${also}</span>` : "") + `</div>`;
    }).join("")
      || `<div class="pal-empty">${t("אין תוצאות", "No results")}</div>`;
    list.querySelectorAll(".pal-cp").forEach(b => {
      b.onclick = (e) => { e.stopPropagation(); closePalette(); location.hash = "#/m/" + b.dataset.cp; };
    });
    list.querySelectorAll(".pal-item").forEach(d => {
      d.onmousemove = () => { sel = +d.dataset.i; markSel(); };
      d.onclick = () => go(+d.dataset.i);
    });
  };
  const markSel = () => list.querySelectorAll(".pal-item").forEach(d =>
    d.classList.toggle("sel", +d.dataset.i === sel));
  const go = i => {
    const m = items[i]; if (!m) return;
    closePalette();
    if (m.outside) openOutside(m); else location.hash = "#/m/" + m.id;
  };
  input.oninput = render;
  input.onkeydown = e => {
    if (e.key === "ArrowDown") { sel = Math.min(items.length - 1, sel + 1); markSel(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); markSel(); e.preventDefault(); }
    else if (e.key === "Enter") { go(sel); e.preventDefault(); }
    else if (e.key === "Escape") closePalette();
  };
  render(); input.focus();
  // the apps that are not framed here join the list when the apps screen's answer comes in
  otherApps().then(l => { others = l; if (l.length && document.body.contains(list)) render(); });
}
function closePalette() { const o = document.querySelector(".pal-ov"); if (o) o.remove(); }
window.addEventListener("keydown", e => {
  // not behind an open dialog: it opens over the desktop now (DGO-1634), and the palette would open unseen under
  // it — the key is still this page's (not the browser's address bar), it only waits for the dialog to close
  if ((e.metaKey || e.ctrlKey) && (e.key === "k" || e.key === "K")) {
    e.preventDefault();
    if (!document.querySelector(".modal-ov")) openPalette();
  }
});

// ── the bottom tab bar: this shell's navigator wherever the desk is not up (style.css says where it stands) ──
// FIVE AT MOST (DGO-2122): «בית», three apps, «פתוחים» — every platform's guidance is three to five, labelled, and no
// overflow tab. «עוד» went: it opened the screen search, which the top bar's search already is on every screen (the
// one search, DGO-1507), and the home is every app.
const BOTTOM_PICKS = 3;
// the route the bar's centre opens: the app's main action (`tab: "center"`, DGO-1892)
const CENTER_GO = "/go";
// the same door, a video take (recorder.js boot)
const CENTER_VIDEO = "/video";
function buildBottomNav() {
  const old = document.querySelector(".bottomnav"); if (old) old.remove();
  // The apps that ASK for a place here (`routing[].module.tab: true` in their app.json, carried by the
  // compiler), in the home's order, at most three — the console names no app above it (gate G9; DGO-1800). An app
  // that is not installed has no tile and so no place. A linked office's tile carries the `tab` its app's manifest
  // asks for — THIS office's copy, read by the compiler (serve.module_tab; DGO-2122: the MacBook's bar had one app,
  // its documents and files being linked copies); an app PLACED on this office from another (dgo-extend) keeps the
  // tile its own app.json gives, `tab` included. One place per kind, as on the home.
  const tiles = homeTiles();
  // THE CENTRE (DGO-1892, msg 1009: «יותר כמו examplex בניווט הראשי והכפתור באמצע יהיה של הקלטה (אם הקלטות מותקן)»): the
  // one app that asks for it (`tab: "center"`) stands raised in the middle as the office's main action, as Examplex's «+»
  // does, and takes one of the three places. A tap opens its `go` route — the app answers by doing that action (the
  // recorder starts a take). With no such app installed the bar is as it was: three apps, no hole in the middle.
  const center = tiles.find(m => m.tab === "center") || null;
  const picks = GROUPS.flatMap(g => tiles.filter(m => groupOf(m) === g && m.tab === true))
    .slice(0, center ? BOTTOM_PICKS - 1 : BOTTOM_PICKS);
  const bn = el("nav", "bottomnav");
  bn.setAttribute("aria-label", t("ניווט ראשי", "Main navigation"));
  // Home first, always (the right edge: the page is right to left): it is every app. `#/` renders it (route()).
  const homeBtn = el("a", "bn-item", `<span class="bn-ic">${mIcon("home")}</span><span class="bn-nm">${t("בית", "Home")}</span>`);
  homeBtn.dataset.id = ""; homeBtn.href = "#/"; homeBtn.title = t("בית — כל היישומים", "Home — every app");
  bn.appendChild(homeBtn);
  const tab = (m, cls, tail) => {
    // A pick that runs on a LINKED office carries the office's mark here too (flt-004): the hue on the
    // tab (the palette's own rule colours the corner bracket) and the animal ON THE ICON, because a phone
    // has no tooltip and the mark would otherwise be a colour nobody can name — on the icon, not beside the
    // name: a tab is a fifth of the bar, and «מסמכים שלי» with the animal beside it was «מסמכים של…» (DGO-2122).
    const r = remoteInfo(m);
    const a = el("a", "bn-item" + cls + remoteCls(m),
      `<span class="bn-ic">${mIcon(m.icon)}${r && r.animal ? `<span class="office-animal">${mIcon(r.animal)}</span>` : ""}</span><span class="bn-nm">${esc(modName(m))}</span>`);
    if (r && r.hue) a.dataset.officeHue = r.hue;
    a.dataset.id = m.id; a.href = "#/m/" + m.id + tail; a.title = remoteTip(m);
    return a;
  };
  let mid = null;
  picks.forEach((m, i) => {
    bn.appendChild(tab(m, "", ""));
    if (center && i === 0) mid = bn.appendChild(tab(center, " bn-center", CENTER_GO));
  });
  if (center && !picks.length) mid = bn.appendChild(tab(center, " bn-center", CENTER_GO));
  // On its own app the centre does nothing: the console has one frame, and `go` again would reload it under a take.
  if (mid) mid.onclick = (e) => { if (NAV_AT === mid.dataset.id) e.preventDefault(); };
  // The raised circle stands above the bar's top: an app's frame then ends above it (style.css `has-center`), so the
  // circle never lies over an app's last line nor takes a tap meant for it (a composer's input — the second reader)
  if (document.documentElement) document.documentElement.classList.toggle("has-center", !!mid);
  // Open apps, last: a phone user needs one tap back to what they were doing. The count is the whole affordance
  // that something is waiting, and with nothing open the sheet says so (renderSwitcher) instead of doing nothing.
  const rec = el("button", "bn-item",
    `<span class="bn-ic">${mIcon("layers")}<span class="bn-badge" id="bnOpen"></span></span><span class="bn-nm">${t("פתוחים", "Open")}</span>`);
  rec.type = "button"; rec.title = t("היישומים שנפתחו בחלון הזה", "The apps opened in this window");
  rec.onclick = () => renderSwitcher();
  bn.appendChild(rec);
  document.body.appendChild(bn);
}

// ── the bar's hand, as on a Pixel (gestures.js, DGO-1883) ────────────────────────────────────────
// A swipe along the bar goes to the app before (quick swipes walk on); a swipe up opens «פתוחים». Inside an app the
// bar tucks away to a handle — when the person starts using the app (the frame takes the focus) or leaves it alone
// for TUCK_MS — and the handle brings it back (a tap, or a swipe up) and swipes between apps the same way. The home
// never tucks it: there the bar IS the way around. The desk has windows, not this bar: none of it runs there.
let NAV_AT = null;       // what setActive last said is in view: "" the home, an app's id, null nothing
let NAV_WALK = null;     // the quick-switch walk in progress (BinaGestures.step)
let NAV_TUCK = 0;        // the timer that tucks the bar away
const navPhone = () => !(window.BinaDesktop && BinaDesktop.isOn()) && !document.documentElement.classList.contains("in-desk")
  && matchMedia("(max-width:1023.98px)").matches;
// Tucked only over an APP's frame (a card, the settings, are pages of the shell: the bar stays), never in full screen
// (`bare` already hides the bar, and the frame's room is its own there), and never from under a keyboard's focus.
function navTuck(on) {
  clearTimeout(NAV_TUCK);
  const root = document.documentElement, bar = document.querySelector(".bottomnav"), wrap = $("#embedwrap");
  const may = navPhone() && !!NAV_AT && !root.classList.contains("bare") && !!wrap && !wrap.classList.contains("hidden")
    && !(bar && bar.querySelector(":focus-visible"));      // a tap focuses a tab too: only a keyboard's focus holds it
  root.classList.toggle("nav-tucked", !!on && may);
}
function navTuckLater() {
  clearTimeout(NAV_TUCK);
  if (NAV_AT && window.BinaGestures) NAV_TUCK = setTimeout(() => navTuck(true), BinaGestures.TUCK_MS);
}
// the app that way along the handle, by the walk's own rule — and going there, keeping the walk it was found by
function navStep(dir) {
  const open = OPEN.map((e) => e.id).filter((id) => MODULES.some((x) => x.id === id));
  return BinaGestures.step(open, NAV_AT || "", NAV_WALK, dir, Date.now());
}
function navGo(r) {
  NAV_WALK = r.walk;
  const entry = OPEN.find((x) => x.id === r.id);
  location.hash = "#/m/" + r.id + ((entry && entry.route) || "");
}
function navSwitch(dir) {
  const r = navStep(dir);
  if (r) navGo(r);
}
// THE APP FOLLOWS THE FINGER (msg 2170: «שירגיש ממש כמו אנדרואיד איכותי»; the approved simulation, pixel-mode-mock.src.html
// quickSwitch and its bottom zone, DGO-1883). Measured 2026-12-10 at 390px: along the handle the next app simply
// replaced the one in view, and up the home simply appeared. Now, on the phone's handle over an app, the app is a card
// under the finger — along the handle it slides aside and the app that way slides in beside it; up, it rises and
// shrinks. Let go: it carries on where the gesture goes (aside, then that app's address; down into the home) or springs
// back. The app coming in is its card (one live frame: its icon on its colour, as an older card in the recents) and the
// card stays over the frame until that app's first load. Less motion asked for: none of it, the gestures as they were.
let NAV_DRAG = null;     // the drag in progress: {ax, dir, step, next, peer, rect, h}
let NAV_DONE = "";       // the gesture the drag's end has already carried out (navGesture then does nothing more)
let NAV_FLY = null;      // the last drag's flight still under way: {timer, land} — a new drag lands it at once
function navFollow(dx, dy, end) {
  const wrap = $("#embedwrap"), G = window.BinaGestures;
  let d = NAV_DRAG;
  if (end === undefined) {
    if (!d) {
      if (!navPhone() || !NAV_AT || !wrap || wrap.classList.contains("hidden") || wrap.classList.contains("sw-pic")
          || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      const ax = G.axis(dx, dy);
      if (!ax) return;
      navLand();                  // a quick second flick: the first one arrives now, and this one starts from there
      navFlyEnd(wrap);
      d = NAV_DRAG = { ax, dir: 0, next: null, peer: null, rect: wrap.getBoundingClientRect(), h: innerHeight };
      document.documentElement.classList.add("nav-drag");
    }
    if (d.ax === "x" && (dx > 0 ? 1 : -1) !== d.dir) navPeer(d, dx > 0 ? 1 : -1);
    const p = G.pose(d.ax, dx, dy, d.rect.width, d.h, !!d.next);
    wrap.style.transform = navAt(d, p.x, p.y, p.s);
    if (d.peer) d.peer.style.transform = navAt(d, p.x - d.dir * d.rect.width, 0, p.s);
    return;
  }
  if (!d) return;
  NAV_DRAG = null;
  const goes = d.ax === "x" && d.next && end === (d.dir > 0 ? "prev" : "next");
  const fly = (to, peerTo) => {
    wrap.classList.add("nav-fly"); wrap.style.transform = to;
    if (d.peer) { d.peer.classList.add("nav-fly"); d.peer.style.transform = peerTo || ""; }
  };
  if (goes) {
    // aside, then the address — the app that comes in is under its card until it has loaded
    NAV_DONE = end;
    fly(navAt(d, d.dir * d.rect.width, 0, 0.94), "");
    const peer = d.peer, f = $("#frame"), was = f ? f.dataset.loaded : "";
    navFlight(230, () => {
      navFlyEnd(wrap);
      navGo(d.step);              // the app its card showed, by the walk it was found by
      if (!peer) return;
      peer.classList.add("is-in");
      const t0 = Date.now();
      const wait = () => {
        const fr = $("#frame"), done = fr && fr.dataset.loaded && fr.dataset.loaded !== was;
        if (!done && Date.now() - t0 < 2500 && peer.isConnected) return void setTimeout(wait, 80);
        peer.classList.add("is-out");
        setTimeout(() => peer.remove(), 260);
      };
      setTimeout(wait, 120);
    });
    return;
  }
  if (d.peer) { const p = d.peer; fly("", navAt(d, -d.dir * d.rect.width, 0, 1)); setTimeout(() => p.remove(), 260); }
  if (d.ax === "y" && end === "up") {
    // down into the home: it shrinks away toward the foot, then the home is the screen
    NAV_DONE = end;
    fly(navAt(d, 0, d.h * 0.18, 0.32));
    wrap.classList.add("nav-gone");
    navFlight(210, () => { location.hash = "#/"; setTimeout(() => navFlyEnd(wrap), 120); });
    return;
  }
  // up and hold: the recents take the app from where the finger left it (liveInCard) — with no card for it, it is
  // put back; anything else springs back
  if (d.ax === "y" && end === "hold") {
    document.documentElement.classList.remove("nav-drag");
    setTimeout(() => { if (!wrap.classList.contains("sw-pic")) navFlyEnd(wrap); }, 0);
    return;
  }
  fly("");
  navFlight(260, () => navFlyEnd(wrap));
}
// a flight's landing, at its time — or at once, when the next drag starts before it (navLand)
function navFlight(ms, land) {
  navLand();
  const f = NAV_FLY = { land, timer: setTimeout(() => { if (NAV_FLY === f) NAV_FLY = null; land(); }, ms) };
}
function navLand() {
  const f = NAV_FLY;
  if (!f) return;
  NAV_FLY = null;
  clearTimeout(f.timer);
  f.land();
  document.querySelectorAll(".nav-peer").forEach((p) => p.remove());   // a card still over a loading app goes with it
}
// a place for the app as a transform about its top corner — the corner the recents' card scales it from (liveInCard),
// so up and hold hands the app over where it stands: moved by (x, y) and scaled by s about its own centre
function navAt(d, x, y, s) {
  return `translate(${x + (1 - s) * d.rect.width / 2}px,${y + (1 - s) * d.rect.height / 2}px) scale(${s})`;
}
// the card of the app that way along the handle (the walk's own rule, BinaGestures.step), beside the app in view
function navPeer(d, dir) {
  if (d.peer) d.peer.remove();
  d.dir = dir; d.peer = null;
  d.step = navStep(dir);
  d.next = d.step ? MODULES.find((x) => x.id === d.step.id) : null;
  if (!d.next) return;
  const m = d.next, p = el("div", "nav-peer lt" + remoteCls(m));
  p.dataset.hue = GROUP_HUE[groupOf(m)] || "grey";
  // its icon rides the edge that comes in first — the side the finger moves away from (a swipe to the right brings
  // the card in from the left), said in the page's own direction — and comes to the middle as the card lands
  const rtl = getComputedStyle(document.documentElement).direction === "rtl";
  p.dataset.edge = (dir > 0) === rtl ? "start" : "end";
  p.setAttribute("aria-hidden", "true");
  p.innerHTML = `<span class="nav-peer-in"><span class="lt-ic">${mIcon(m.icon)}</span><b>${esc(modName(m))}</b></span>`;
  const box = ($("#embedwrap .embed") || $("#embedwrap")).getBoundingClientRect();   // the app's own screen, not the handle's strip
  Object.assign(p.style, { left: box.left + "px", top: box.top + "px", width: box.width + "px", height: box.height + "px" });
  document.body.appendChild(p);
  d.peer = p;
}
// the app back in its place, at once: no transform, no card corners, nothing in flight
function navFlyEnd(wrap) {
  if (!wrap) return;
  wrap.classList.remove("nav-fly", "nav-gone");
  wrap.style.transform = "";
  document.documentElement.classList.remove("nav-drag");
}
// FULL SCREEN IS A PIXEL'S IMMERSIVE MODE (msg 918: «ניווט תחתון שגם נעלם לפעמים», DGO-1883). Full screen (`bare`)
// hides the handle with the rest of the chrome, and nothing but the exit chip brought a way around back (measured
// 2026-12-10). Now a swipe up from the screen's foot shows the handle for a moment, over the app, as Android shows its
// bar in an immersive app — and while it shows it is the handle (up home, along the open apps, up and hold the
// recents); left alone it goes again. The foot is 14px over the app, the strip a full-screen app leaves to the system.
const PEEK_MS = 3500;
let NAV_PEEK = 0;
function navPeek(on) {
  clearTimeout(NAV_PEEK);
  document.documentElement.classList.toggle("nav-peek", !!on);
  if (on) NAV_PEEK = setTimeout(() => navPeek(false), PEEK_MS);
}
function navGesture(kind) {
  if (NAV_DONE && NAV_DONE === kind) { NAV_DONE = ""; return; }   // the app under the finger has already gone there
  NAV_DONE = "";
  if (kind === "prev" || kind === "next") return navSwitch(kind === "prev" ? +1 : -1);
  // THE PHONE HAS NO BAR (msg 2255: «בלי הניווט התחתון המכוער הזה … פשוט מערכת הפעלה פיקסל», DGO-1883): the handle is a
  // Pixel's — up goes home (on the home, up is the drawer), up and hold is the recents. A console in a desk's window
  // keeps its bar, and the bar's way below.
  if (navPhone()) {
    if (kind === "hold") return renderSwitcher();
    if (kind !== "up") return;
    if (NAV_AT === "" && $("#content .ph")) return setDrawer(true);
    location.hash = "#/";
    return;
  }
  if (kind !== "up" && kind !== "hold") return;
  if (document.documentElement.classList.contains("nav-tucked")) { navTuck(false); navTuckLater(); }
  else renderSwitcher();
}
function wireGestures(bn) {
  if (!window.BinaGestures) return;
  BinaGestures.strip(bn, navGesture);
  bn.addEventListener("pointerdown", () => navTuckLater());     // a hand on the bar keeps it up a while longer
  bn.addEventListener("focusin", () => navTuck(false));         // a keyboard that tabs to the bar finds it up
  if (document.querySelector(".nav-pill")) return;               // the handle and the focus watch are the page's, once
  const pill = el("button", "nav-pill");
  pill.type = "button"; pill.title = t("ידית הניווט", "Navigation handle"); pill.setAttribute("aria-label", pill.title);
  pill.onclick = (e) => {
    // the phone's handle brings no bar back (msg 2255): a tap is nothing, as on a Pixel's; a keyboard's press (a click
    // with no pointer, detail 0) opens the recents, the one place a keyboard could not reach by a swipe
    if (navPhone()) { if (e.detail === 0) renderSwitcher(); return; }
    navTuck(false);
    // the handle hides itself: the focus goes to the bar it brought back, not to nowhere
    const tab = document.querySelector(".bottomnav .bn-item.active") || document.querySelector(".bottomnav .bn-item");
    if (tab && document.activeElement === pill) tab.focus();
    navTuckLater();
  };
  BinaGestures.strip(pill, navGesture, navFollow);
  // a hand on the handle shown over a full-screen app keeps it shown while it is used
  pill.addEventListener("pointerdown", () => { if (document.documentElement.classList.contains("nav-peek")) navPeek(true); });
  document.body.appendChild(pill);
  const foot = el("div", "nav-foot");
  foot.setAttribute("aria-hidden", "true");
  BinaGestures.strip(foot, (k) => { if (k === "up" || k === "hold") navPeek(true); });
  document.body.appendChild(foot);
  // the person started using the app: the frame took the focus from this page
  window.addEventListener("blur", () => setTimeout(() => {
    if (document.activeElement && document.activeElement.id === "frame") navTuck(true);
  }, 0));
}

function updateOpenBadge() {
  const b = document.getElementById("bnOpen");
  if (!b) return;
  // what the sheet will show: an app the registry no longer has is not open (the second reader of DGO-2122)
  const n = OPEN.filter((e) => MODULES.some((x) => x.id === e.id)).length;
  b.textContent = n ? String(n) : "";
  b.classList.toggle("on", n > 0);
}

function setActive(id) {
  updateOpenBadge();
  NAV_AT = id;
  if (id) navTuckLater(); else navTuck(false);     // an app: the bar tucks away by and by; the home: it is the way around
  // `""` is the home (a linked office's page is one of its pages), null nothing, an id the app in view. The bar has
  // one place per KIND (DGO-2122), so an app opened from another machine's copy lights its kind's place.
  const kindById = (x) => kindOf(MODULES.find((m) => m.id === x) || { id: x });
  const k = id ? kindById(id) : null;
  document.querySelectorAll(".bottomnav .bn-item").forEach((a) => {
    const at = a.dataset.id;   // «בית» is "", an app its id, «פתוחים» none
    const on = at === undefined ? false : at === "" ? id === "" : !!k && kindById(at) === k;
    a.classList.toggle("active", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
}
// The top bar names the screen — and, for a linked office's tile, WHOSE it is. The same title over
// the same «הסר» / «מחק סודות» was this office's screen and the other's; the only difference was a
// pale tag in the rail, and for a tile under the fold not even that.
function setViewTitle(m) {
  const r = m ? remoteInfo(m) : null;
  $("#viewTitle").innerHTML = !m ? "" : esc(modName(m))
    + (r ? `<span class="vt-office${r.off ? " is-off" : ""}"${r.hue ? ` data-office-hue="${esc(r.hue)}"` : ""} title="${esc(remoteTip(m))}">${r.animal ? `<span class="vt-animal">${mIcon(r.animal)}</span>` : ""}${esc(officeName(r))}</span>` : "");
}

// The shell's addresses: `#/` the home, `#/o/<office>` a linked office's page (DGO-2122), `#/m/<id>…` an app.
// The ONE parser of the shell's hash grammar for an app: #/m/<id>[/inner/path][?query].
// [1] = module id, [2] = the embedded app's inner route (or undefined).
function parseModuleHash() {
  return /^#\/m\/([^/?#]+)([/?].*)?$/.exec(location.hash || "#/");
}

// Module ids that were RENAMED, old -> new.
//
// A console URL is a permanent address: it is in the owner's bookmarks, in ai/context, in the sim's
// ui-map and on every screenshot ever taken. So a rename ADDS a line here and never repoints or
// removes the old route. Without this the old hash names no live module and route() falls through
// to "open the FIRST tile", which is not a 404 the user can see — it silently teleports them to
// drive, exactly the failure the #content guard above was added for.
//
// `whatsapp` -> `chat` (2026-09-02): the module stopped being a WhatsApp bot and became the chat
// service — local profiles, Telegram and Baileys behind one API — so the id was the last place
// still naming one transport. The app's alias and service were already `chat`.
const LEGACY_MODULE_IDS = { whatsapp: "chat" };

// This office's OWN app, by the name it has on every other console: `<alias>.<this office>`. A link is written once and
// read wherever it lands, and here that name is no tile's id. Only the server knows what this office is called, and its
// resolver has the rule (links.py `find_all`), so it is asked, once a name; `route()` then rewrites the address as it does
// for a renamed module. Name → the tile's id here; "" — asked, and there is none.
const OWN_NAMES = {};
function askOwnName(name) {
  OWN_NAMES[name] = "";
  fetch("/go/" + encodeURIComponent(name), { headers: { Accept: "application/json" }, credentials: "same-origin", redirect: "manual" })
    .then(r => (r.ok ? r.json() : null))
    .then(j => { if (j && typeof j.tile === "string") OWN_NAMES[name] = j.tile; })
    .catch(() => {})
    .then(() => { const now = parseModuleHash(); if (now && now[1] === name) route(); });   // he may have gone on meanwhile
}

function route() {
  // Plain fragments (#content — the a11y skip link) are the BROWSER's business, not a
  // module address. Hijacking them to the fallback silently teleported the user to the
  // first module (measured live 2026-08-24).
  if (location.hash && !location.hash.startsWith("#/")) return;
  document.documentElement.classList.remove("at-home", "home-bar", "drawer-on", "folder-on");   // the home puts both back, an office's page `at-home`
  // On a computer the screen is the desk (desktop.js, DGO-2132): an app opens as a window, and the home and an
  // office's page are its «בית» over the desk — the same drawing as the phone's (homeBody, officePage).
  const desk = !!(window.BinaDesktop && BinaDesktop.isOn());
  // A linked office's own page: every app it gives this office (renderOffice; on the desk, inside its «בית»).
  const om = /^#\/o\/([^/?#]+)/.exec(location.hash);
  if (om && MODULES.length) {
    let id = om[1];
    try { id = decodeURIComponent(id); } catch (e) { /* kept as typed */ }
    return desk ? BinaDesktop.home(id) : renderOffice(id);
  }
  // Deep link: everything after the module id is the APP's inner route, handed to its
  // iframe. "המקור היחיד לסלקטור הוא הקישור" (owner, 2026-08-24): a console URL restores
  // the exact screen inside the exact app, same as the direct mount.
  const dm = parseModuleHash();
  // WHAT A LINK NAMES. `<app>` was read as the module id of THIS office; a link is written once and
  // read on whichever office it reaches, so it may carry the app's alias (`plane`), or the module id
  // of the office that WROTE it (`project-pln` — a tile here is `plane.hp-laptop`). Reading only the
  // id made such a link fall through to the first tile: the owner got the AGENT where he asked for
  // the work item (measured 2026-10-09, DGO-511). module-ref.js holds the resolution and its test.
  const m = dm ? BinaModuleRef.resolve(MODULES, dm[1]) : null;
  if (m) return openModule(m, dm[2] || "");
  // A renamed module: rewrite the address and keep the inner route, so a deep link into the old id
  // survives the rename intact. location.replace, so the dead id never becomes a history entry.
  const renamed = dm && LEGACY_MODULE_IDS[dm[1]];
  if (renamed && MODULES.some(x => x.id === renamed)) {
    return location.replace("#/m/" + renamed + (dm[2] || ""));
  }
  const own = dm && OWN_NAMES[dm[1]];
  if (own && MODULES.some(x => x.id === own)) return location.replace("#/m/" + own + (dm[2] || ""));
  if (dm && MODULES.length && dm[1].includes(".") && !(dm[1] in OWN_NAMES)) return askOwnName(dm[1]);
  // A LINK THAT NAMES NOTHING IS SAID, NOT TELEPORTED. Until now an unknown id went to the office's
  // FIRST tile (`location.replace("#/m/" + MODULES[0].id)`), so a link to an app this office does not
  // run put the person in a different app, under a different address, with nothing explaining it —
  // the same shape as the rename bug above (the owner got the agent where he asked for the work item),
  // and the `layout` suite catches it as «the office has no tile of this name: its address became …».
  // The address is KEPT and the screen says what it is.
  // …and only once the registry is IN. `route()` also runs while the module list is still being
  // fetched (the address is read at load, the tiles arrive a moment later), and an unknown id at that
  // moment is not an unknown id at all — saying "no such screen" then covered EVERY screen on the
  // office and made the live `layout` suite skip six of its modules and pass green (measured
  // 2026-10-13). With nothing in the registry this falls through to the old behaviour, and the
  // shell re-routes when the tiles arrive.
  if (dm && MODULES.length) {
    if (!desk) return renderNoSuchScreen(dm[1]);
    BinaDesktop.home();                   // the desk has no page to say it on: «בית», and a line over it
    return BinaDesktop.wm.toast(t(`אין בלשכה הזאת מסך בשם ${dm[1]}`, `This DGO has no screen named ${dm[1]}`));
  }
  // The bare address is the home on every screen (DGO-2122, DGO-2132) — never whichever app happens to be first in the
  // registry, as it was on a computer, in both its shells.
  if (MODULES.length) return desk ? BinaDesktop.home() : renderHome();
  if (!desk) return renderNoModules();
  // the desk hides the phone's content: the same sentence, said over the desk (the second reader, DGO-2132)
  BinaDesktop.home();
  return BinaDesktop.wm.toast(t("רשימת היישומים חזרה ריקה. ודאו שהשירותים פועלים, ורעננו את הדף.", "The list of apps came back empty. Check that the services are running, and refresh the page."));
}

// "/a/incoming/" + "/repos/x?y=1" → "/a/incoming/repos/x?y=1"; a bare "?y=1" appends to the root.
function joinEmbed(embed, rest) {
  // `dgoUrl` (mount.js) keeps an embed inside the mount when this shell is served from another
  // office's console (`/a/console-home.<office>/`); at home it is the identity function.
  var base = (typeof dgoUrl === "function") ? dgoUrl(embed) : embed;
  if (!rest) return base;
  return rest.startsWith("?") ? base + rest : base.replace(/\/+$/, "") + rest;
}

// WHAT A FRAME OF THE OFFICE MAY ASK FOR (DGO-3149). The camera, the microphone, the screen, full screen, sound and
// writing the clipboard, for every app (index.html says why `*`). READING the clipboard — what a page can do with no
// press of the person's, a copied password or code included — only for an app that declares it (`clipboard: "read"`
// in its app.json: a desktop app the office streams, Claude Desktop or the office browser, whose Ctrl+V reads the
// person's clipboard, text and pictures, and hands it to the app). Any other page under /a/ — a published site, a
// linked office's app — is not let ask (the second reader). Said as 'none', not left out: a frame of the console's own
// origin — every app under /a/ — has it by default otherwise. The Digital Office app grants the rest only inside the
// console (offices.js mayGrant).
const FRAME_ALLOW = "camera *; microphone *; display-capture *; fullscreen *; autoplay *; clipboard-write *";
function frameAllow(m) {
  return FRAME_ALLOW + (m && m.clipboard === "read" ? "; clipboard-read *" : "; clipboard-read 'none'");
}
// The app whose mount holds an address the shell frames (`/a/<alias>/…`, or an app on its own host), or null: the same
// origin, and the longest mount that holds the path — whole segments (`/a/bina-claude` holds `/a/bina-claude/x`, never
// `/a/bina-claude-x/`).
function moduleAt(url) {
  let u;
  try { u = new URL(url, location.href); } catch (e) { return null; }
  let best = null, len = -1;
  for (const m of MODULES) {
    if (!m.embed) continue;
    let b;
    try { b = new URL(joinEmbed(m.embed, ""), location.href); } catch (e) { continue; }
    const dir = b.pathname.endsWith("/") ? b.pathname : b.pathname + "/";
    if (b.origin !== u.origin || !(u.pathname === dir.slice(0, -1) || u.pathname.startsWith(dir)) || dir.length <= len) continue;
    best = m; len = dir.length;
  }
  return best;
}
// The shell's frame, about to show `url`: what that app's page may ask for (frameAllow). A frame's `allow` holds from
// its next load, which aimFrame makes, so it is set first.
function frameAllowInto(f, url) {
  const allow = frameAllow(moduleAt(url));
  if (f.getAttribute("allow") !== allow) f.setAttribute("allow", allow);
}

// The embedded app reports its inner route after every in-app navigation (same-origin
// postMessage), and the shell mirrors it into the hash with replaceState — the address bar
// is therefore ALWAYS a copyable deep link, with no history spam and no hashchange loop
// (replaceState does not fire hashchange, so route() never re-runs on its own echo).
//
// ── THE `bina:route` LISTENER THAT USED TO BE HERE (deleted 2026-10-13) ─────────────────────────
// It listened for `{type:"bina:route", path}` from the embedded frame and wrote the address bar with
// replaceState — the office protocol the owner retired: «אסור שזה תהיה תלוי בסריקות וקוד מורכב חייב
// פשוט לנתב את כל מה שהקישור בפנימי של אפלקציות בברירת מחדל». The shell reads the frame's own URL
// now (`watchFrameRoute` above, the standard Navigation API), so nothing has to be told. It went once
// its last two carriers — `mailview` and `incoming` — were converted, deployed and measured, and once
// no app in the tree sent it any more (verified repo-wide; `desktop.js`'s twin went with it).
// The two apps that are not installed on this office, `digital-assets` and `social-list`, are
// converted in SOURCE too; a build of them older than that would simply not report its route, and any
// `dgo run`/`dgo update` rebuilds them from source.

// Nothing to draw: the home's own card — which says whether the list did not arrive, and why, or the office has no app —
// with its «נסה שוב». A second card stood here that said «empty» of a failed read too, and gave no way on (DGO-4040).
function renderNoModules() {
  setActive(null); setViewTitle(null);
  showContent();
  $("#content").innerHTML = emptyRegistryCard();
  wireRegistryAgain();
}

/* The address asks for a screen this office does not have — an app it does not run, or an id from
   another office's tile. Said, with the address kept: the person asked for something specific, and a
   screen that quietly shows a different app is how a link "does not work" (see the note in route()). */
function renderNoSuchScreen(id) {
  setActive(null); setViewTitle(null);
  showContent();
  // in the DGO's language (DGO-3313: an English DGO showed this card in Hebrew only, EXW 12-24 08:29Z)
  $("#content").innerHTML = `<div class="wcard"><h3>${L("אין מסך בשם הזה בלשכה הזאת", "There is no screen by that name in this DGO")}</h3>` +
    `<div class="sub">${L(`הכתובת מבקשת <bdi>${esc(id)}</bdi>, והלשכה הזאת לא מריצה אריח בשם הזה. ` +
      `הכתובת נשארת כפי שהיא; כל המסכים של הלשכה <a href="#/">בבית</a>.`,
      `The address asks for <bdi>${esc(id)}</bdi>, and this DGO runs no tile by that name. ` +
      `The address stays as it is; all of this DGO's screens are <a href="#/">at home</a>.`)}</div></div>`;
}

/* «חברי הלשכה» (DGO-3010, bs115): the people of this office, the permissions the console actually enforces, and
   what is waiting in it — one screen, opened from the account menu and from the home's search, on a phone and in a
   desk window alike (a console-own view: its window is `/?bare=1#/m/members`, app.js route → openModule).
   WHAT IT DRAWS IS WHAT /api/members PROVES. The console holds one identity (the request's own sign-in headers);
   the office's people list is the sign-in app's `/members`, admins only, and its users file is that app's to read
   (AGENTS: an app never reaches into another's store). So the people row LINKS there, with the reason said, rather
   than drawing a table the console cannot vouch for — an empty list would read as "the office has no one in it". */
async function renderMembers(c) {
  const title = `<h3>${t("חברי הלשכה", "Members")}</h3>`;
  c.innerHTML = `<div class="wcard">${title}<div class="sub">${t("קורא את הלשכה…", "Reading the DGO…")}</div></div>`;
  let d = null;
  try { d = await fetch("/api/members", { cache: "no-store" }).then((r) => r.json()); } catch (e) { d = null; }
  if (!d) {
    c.innerHTML = `<div class="wcard">${title}<div class="sub">` +
      t("הלשכה לא ענתה על השאלה מי חבר בה. רעננו את הדף; אם זה חוזר, השירות עצמו לא עונה.", "The DGO did not say who its members are. Refresh the page; if it happens again, the service itself is not answering.") + `</div></div>`;
    return;
  }
  const me = d.me || {};
  const role = d.role === "admin" ? t("מנהל/ת הלשכה", "DGO admin") : d.role === "member" ? t("חבר/ת הלשכה", "DGO member") : t("אורח/ת — לא מחובר/ת", "Guest — not signed in");
  const chip = d.role === "admin" ? "healthy" : d.role === "member" ? "checking" : "unset";
  const doors = (d.doors || []).map((x) => `<li>` +
    `<span class="chip ${x.open ? "healthy" : "unset"}">${x.open ? t("פתוח/ה", "Open") : t("סגור/ה", "Closed")}</span> ` +
    `<b>${esc(x.name)}</b> <span class="sub">${esc(x.why)}</span></li>`).join("");
  const url = await signoutUrl();
  let sign = "";
  try { sign = url ? new URL(url).origin : ""; } catch (_) { sign = ""; }
  const people = d.people || {};
  const canList = d.role === "admin" && sign;
  const peopleRow = canList
    ? `<a class="me-out" href="${esc(sign + people.path)}">` +
      `${mIcon("building")}<span>${t("כל האנשים, התפקידים וההזמנות — במסך הכניסה של הלשכה", "Everyone, their roles and the invitations — on the DGO's sign-in screen")}</span></a>`
    : `<div class="sub">${esc(people.why || "")}` +
      (d.role === "admin" ? t(" — מהמסך הזה אין כתובת למסך הכניסה.", " — this screen has no address for the sign-in screen.") : t(" — רק מנהלי הלשכה רואים אותה.", " — only the DGO's admins see it.")) + `</div>`;
  const q = d.queue;
  const queue = !Array.isArray(q)
    ? `<div class="sub">${t("התור לא נקרא: יישום ההתראות לא ענה.", "The queue was not read: the notifications app did not answer.")}</div>`
    : !q.length ? `<div class="sub">${t("אין מה שמחכה בלשכה.", "Nothing is waiting in the DGO.")}</div>`
    : `<ul class="mem-q">` + q.map((n) => `<li><span class="chip ${n.level === "error" ? "degraded" : n.level === "warn" ? "needs_action" : "unset"}">` +
        `${esc(n.source || "")}</span> <b>${esc(n.title || "")}</b>` +
        (n.link ? ` <a href="${esc(n.link)}">${t("לפתיחה", "Open")}</a>` : "") + `</li>`).join("") + `</ul>`;
  c.innerHTML = `<div class="wcard">${title}` +
    `<div class="sub">${t("מי בלשכה הזאת, מה התפקיד שלו פותח, ומה מחכה בה. הרשימה המלאה של האנשים היא של מסך הכניסה של הלשכה.",
      "Who is in this DGO, what their role opens, and what is waiting in it. The full list of people is on the DGO's sign-in screen.")}</div>` +
    `<div class="mem-me"><span class="mem-av" aria-hidden="true">${esc(me.initials || "?")}</span>` +
    `<div><b>${esc(me.name || t("אורח/ת", "Guest"))}</b>` +
    (me.email ? `<div class="sub" dir="ltr">${esc(me.email)}</div>` : "") + `</div>` +
    `<span class="chip ${chip}">${esc(role)}</span></div>` +
    `<h4>${t("מה התפקיד פותח", "What the role opens")}</h4><ul class="mem-doors">${doors}</ul>` +
    `<h4>${t("האנשים", "People")}</h4>${peopleRow}` +
    `<h4>${t("מה מחכה בלשכה", "What is waiting")}</h4>${queue}</div>`;
  const out = c.querySelector(".me-out");
  if (out) out.classList.remove("me-out");     // it is a link in a card here, not a row of the account menu
}

function showContent() {
  $("#content").classList.remove("hidden"); $("#embedwrap").classList.add("hidden");
  syncShellSearch();                        // …and so does the bar's search, when an app had offered its own
}
/* A frame that is already on the page is re-aimed WITHOUT an entry in the page's back list (DGO-2677).
 * The page and every frame in it share ONE back list, and `src` set on a frame that is on the page is a navigation of
 * that frame which goes onto it — a replace only for the same URL from the same origin (HTML «navigate»), never for
 * an app on its own host. So each app the shell's one frame was re-aimed at left a «back» that moved the FRAME and not
 * the address: measured 2026-12-05 on the public console at 375×812, every app opened after the first needed two
 * backs, and Documents → home → Files → back showed Documents under «קבצים» (scripts/ui-coverage/frame-back.mjs
 * replays it). A frame put on the page holds only its first about:blank, and navigating away from that is always a
 * replace — so the frame leaves the page, takes the address, and is put back in its place: one load, no entry. The
 * element, its listeners and every reference to it stay; its window is a new one, as after any load; `src` still
 * names what it shows, which the desk compares (desktop.js). What the app does inside the frame afterwards — its
 * rail, its routes — is its own and goes onto the list as before: back inside an app is right. Every frame the shell
 * or the desk re-aims is re-aimed here, `about:blank` included (test_frame_aim.mjs holds the callers).
 * A frame that shows a page is first sent to about:blank with `location.replace` (no entry either, and allowed on
 * another origin): a frame taken off the page is gone without being asked, and a page may be holding work — a
 * Files upload, a recording, Mail's unsaved rules guard it with `beforeunload`, and `src =` used to let the browser
 * ask «Leave site?» (measured: removing the frame skipped it). So the browser asks the page as it always did, and
 * only a frame that LEFT is put on its new address; one that stays keeps its page. That blank's load is nobody's
 * (stopped on its way down, before the frame's own listeners); any other load — the page finishing its own, or
 * going somewhere by itself — is the page's and passes. A frame waits for one address at a time: the newest. */
function aimFrame(f, url) {
  const was = f.__binaLeft;
  if (was) { was.at.removeEventListener("load", was, true); f.__binaLeft = null; }
  if (!f.isConnected) { f.src = url; return; }   // not on the page: nothing loads until it is put there
  const at = f.parentNode;
  const blank = () => { try { return f.contentWindow.location.href === "about:blank"; } catch (e) { return false; } };
  const seat = () => { const p = f.parentNode, next = f.nextSibling; p.removeChild(f); f.src = url; p.insertBefore(f, next); };
  if (!f.contentWindow || blank()) return seat();
  const left = (e) => {
    if (e.target !== f || !blank()) return;
    at.removeEventListener("load", left, true);
    f.__binaLeft = null;
    e.stopImmediatePropagation();
    seat();
  };
  left.at = at; f.__binaLeft = left;        // on the parent: a window closed meanwhile takes its wait with it
  at.addEventListener("load", left, true);
  f.contentWindow.location.replace("about:blank");
}
function showEmbed(url, service) {
  $("#embedwrap").classList.remove("hidden"); $("#content").classList.add("hidden");
  const f = $("#frame");
  // Skip the reload only when the frame is ALREADY THERE — compared against the frame's
  // LIVE location, never the src attribute. SPA navigation moves the frame without
  // touching the attribute, and the account-switch reload rewrites it to an absolute
  // URL; both made the attribute a record of where the shell last AIMED, not where the
  // app IS — which is how a rail click could desync the address bar from the screen
  // (measured live 2026-08-24). Same-origin, so reading the location is ours to do.
  let cur = null;
  try { cur = f.contentWindow.location.pathname + f.contentWindow.location.search; } catch (err) { /* not ours */ }
  // No app's account in the office's bar (DGO-1624, DGO-1641 — the owner: «התפריט הזה אמור להיות נקי, בלי החשבון
  // של הדרייב או החשבון של המייל … בתוך הכותרת של האפליקציה, לא הכותרת של כל האפליקציות»). Every app that has
  // accounts shows, switches and connects them in its own screen (drive's «כוננים», mail's mailboxes, git's
  // «גרסאות», computers, digital assets, the registrar's session), so the bar keeps the screen's name,
  // the search and full screen. `service` still names whose account switches reload this frame.
  if (cur === url) { watchFrameRoute(); return; } // already there
  // the app arrives with the shell's theme already applied — set it on load, not after, so the app
  // never paints light for a frame and then flips
  // `loaded` names the address whose load fired, for externalFallback: until then the frame is still on its way
  f.dataset.loaded = "";
  f.onload = () => { f.dataset.loaded = url; themeIntoFrame(); watchFrameRoute(); officeLinksIntoFrame(); syncShellSearch(); };
  frameAllowInto(f, url);
  aimFrame(f, url);
  watchFrameRoute();
  syncShellSearch();                        // the app that offered is leaving: the bar is the palette until the next one offers
}

/* ── the app's route IS the shell's route ────────────────────────────────────────────────────────
 * One rule, and no protocol for the apps: the tail of the console's hash and the app's own URL are
 * the SAME string under the app's mount — `#/m/drive/folder/5` is `/a/drive/folder/5`. Nothing is
 * encoded, nothing is translated, and the address a person copies is the address that reopens that
 * exact screen (owner, 2026-10-12: «הנתיב תמיד יהיה הנתיב המלא שניתן לשתף ומוביל לאותה נקודת מסך»).
 *
 * The half that cannot be a rule is TIME: the app moves inside its frame without telling anybody
 * (that is what a router does), so the shell has to hear about it. It hears it from the frame's own
 * navigations — the Navigation API's `navigate` event, subscribed from here because the frame is
 * same-origin (every embedded app is proxied under /a/<alias>/). One listener, no polling, no code
 * in the app, no message protocol: measured 2026-10-12 (`ci-artifacts/route-contract/
 * navigate-probe.py`) — a click in the app's own rail reached this listener and the console's
 * address became `#/m/drive/p/home`, the app's own route, verbatim.
 *
 * `navigate` fires BEFORE the URL moves, so the route comes from `event.destination` — one
 * property, no waiting. A frame that loads a document of its own (a full page inside the app)
 * replaces its window's navigation object, which is why this is subscribed again from `f.onload`:
 * the console already hooks `load` to hand the app its theme. Engines without the Navigation API
 * get the two events every router also fires (`hashchange`/`popstate` on the frame) — still no
 * polling, and nothing the app has to do.
 */
function watchFrameRoute() {
  const f = $("#frame");
  let w = null;
  try {                                                             // a frame that is not ours: a
    w = f.contentWindow;                                            // tile redirected to its own host
    if (!w || !w.location || !w.location.pathname) return;          // throws on reading pathname
  } catch (err) { return; }
  const map = parseModuleHash();
  const m = map && MODULES.find(x => x.id === map[1]);
  if (!m || !m.embed) return;                                       // an external host: its own URL is its own
  // "/a/<alias>" — or, for a linked office's app framed through this console (wayIn), its path here, "/a/<alias>.<office>"
  const mount = ((m.external && m.proxy) || m.embed).replace(/\/+$/, "");
  const inner = (href) => {
    const url = new URL(href, location.origin);
    if (url.pathname !== mount && !url.pathname.startsWith(mount + "/")) return null;   // the frame left the app
    const path = url.pathname.slice(mount.length);
    // The mount itself IS the root: `/a/bina/` must read as `#/m/bina`, never `#/m/bina/`, or the
    // address a person copies after a step is a different string from the one they arrived with.
    //
    // The frame's FRAGMENT is deliberately NOT carried. An app that routes by hash (domains, sites)
    // TRANSLATES the path it is handed into its own hash on load, so the path is the canonical form —
    // and appending the fragment put a second `#` inside the console's tail
    // (`#/m/sites/s/<id>/overview#/s/<id>/overview`, measured 2026-10-12), which the shell's own
    // grammar (`#/m/<id>[/inner][?query]`) has no room for.
    return (path === "/" ? "" : path) + url.search;
  };
  const reflect = (href) => {
    const route = inner(href);
    if (route === null) return;
    const now = parseModuleHash();
    if (!now || now[1] !== m.id) return;                            // the person moved on meanwhile
    const next = "#/m/" + m.id + (route === "/" ? "" : route);
    if (location.hash !== next) history.replaceState(null, "", next);
  };
  if (!w.__binaWatched) {
    w.__binaWatched = true;
    if (w.navigation && typeof w.navigation.addEventListener === "function") {
      w.navigation.addEventListener("navigate", (event) => reflect(event.destination.url));
    } else {
      w.addEventListener("hashchange", () => reflect(w.location.href));
      w.addEventListener("popstate", () => reflect(w.location.href));
    }
  }
  reflect(w.location.href);                                         // whatever the frame is on right now
}

// openLauncher() + renderKpis() are gone with the "לוח בקרה" module: a tile grid of the modules
// already in the rail beside it, over KPIs that each linked to the screen that owns them. Its only
// backend, /api/overview, went with it (console/app.py).

// `m` is the module OBJECT — route() is the only caller and has already resolved it.
// `rest` is the deep-link tail ("/inner/path?query"), empty for a bare module link.
// Every compiled module carries an `/a/<alias>/` embed (reconcile.py refuses to emit one
// without it), so embed-or-install is the WHOLE dispatch — the old launch-card path for
// external hosts was structurally unreachable and is gone.
// ── open apps (the phone's recents) ──────────────────────────────────────────
// A phone has no rail and no windows: the two things a person needs to keep their place are
// "what did I open" and "where was I in it". This tracks both — the list is MRU, and each entry
// remembers the app's INNER route, so coming back lands where you left rather than at its root.
//
// ONE live frame, not N. Keeping several apps alive would preserve in-app state (a half-typed
// form), and it is what Android does — but it costs one document per app on a host where the
// whole office shares 5 GB. The honest tradeoff: the LIST and the LOCATION survive, the app's
// in-memory state does not, and switching reloads it. `sessionStorage`, so a reload keeps the
// list and a new tab starts empty.
const OPEN = [];
const OPEN_KEY = "do-open-apps";
function openLoad() {
  try {
    const raw = JSON.parse(sessionStorage.getItem(OPEN_KEY) || "[]");
    if (Array.isArray(raw)) OPEN.push(...raw.filter((e) => e && typeof e.id === "string"));
  } catch (e) { /* private mode: recents simply do not survive a reload */ }
}
function openSave() {
  try { sessionStorage.setItem(OPEN_KEY, JSON.stringify(OPEN.slice(0, 8))); } catch (e) { /* ignore */ }
}
function openTouch(id, route) {
  if (OPEN[0] && OPEN[0].id !== id && !OPEN[0].left) OPEN[0].left = Date.now();      // …and he left the one before it (worldOpen)
  const i = OPEN.findIndex((e) => e.id === id);
  if (i >= 0) OPEN.splice(i, 1);
  // The bar's centre opens an app at its `go` — an ACTION, not a place: «פתוחים» and a swipe return to the app, never
  // to the action again (they replayed it, and the recorder started a second take unasked — the second reader, DGO-1892)
  OPEN.unshift({ id, route: route && route !== CENTER_GO ? route : "" });
  openSave();
}
function openClose(id) {
  const i = OPEN.findIndex((e) => e.id === id);
  if (i >= 0) OPEN.splice(i, 1);
  openSave();
  renderSwitcher();
}

// The switcher: the cards of what is open. Phone-only surface, like the home screen — on a
// desktop the windows ARE the open apps, and desktop.js already draws them.
// A PIXEL'S RECENTS (msg 2255, the approved simulation §6, DGO-1883): a card per open app across the screen, its name
// on a pill above it, the app in view in the middle and the older ones further along (right to left here: the older to
// the right, «ניקוי הכול» at the far end). A tap opens a card, a card swiped up is closed, a tap on the space around
// them goes home. The app in view is its card's picture (liveInCard); an older card is the app's own icon in its home
// colour — one live frame (above), so there is no picture of an app that is not in view to show, and none is made up.
let SW_ESC = null;   // the open sheet's Escape listener: a sheet drawn again (an app taken off it) replaces it
let SW_FROM = null;  // what opened the sheet (the handle, a keyboard's press on it): a redraw keeps it, so Escape returns there
function renderSwitcher() {
  const old = document.querySelector(".switcher");
  if (!old) SW_FROM = document.activeElement;
  if (old) old.remove();
  if (SW_ESC) { document.removeEventListener("keydown", SW_ESC, true); SW_ESC = null; }
  if (window.BinaDesktop && BinaDesktop.isOn()) return;   // the desk's windows ARE its open apps

  const ov = el("div", "switcher");
  const open = OPEN.map((e) => MODULES.find((x) => x.id === e.id)).filter(Boolean);
  ov.innerHTML = `<div class="sw-track">${open.length ? `<button class="sw-clear" type="button">${t("ניקוי הכול", "Clear all")}</button>` +
    open.slice().reverse().map((m) => `<div class="sw-card lt${remoteCls(m)}"${officeHue(m)} data-hue="${GROUP_HUE[groupOf(m)] || "grey"}" data-sw="${esc(m.id)}">
        <button class="sw-pill" type="button" data-open="${esc(m.id)}" title="${esc(remoteTip(m))}">
          <span class="sw-ic">${mIcon(m.icon)}</span><span class="sw-nm">${esc(modName(m))}</span></button>
        <button class="sw-thumb" type="button" data-open="${esc(m.id)}" aria-label="${esc(modName(m))}">
          <span class="lt-ic">${mIcon(m.icon)}</span><b>${esc(modName(m))}</b></button>
        <button class="sw-x" type="button" aria-label="${t("סגירת", "Close")} ${esc(modName(m))}" title="${t("סגירת היישום", "Close the app")}" data-x="${esc(m.id)}">${mIcon("x")}</button>
      </div>`).join("")
    : `<p class="sw-none">${t("אין פריטים אחרונים", "No recent items")}</p>`}</div>`;
  // A dialog a keyboard can use too (the second reader, DGO-2122): it takes the focus, Escape closes it, and the
  // focus goes back to what opened it.
  ov.setAttribute("role", "dialog");
  ov.setAttribute("aria-modal", "true");
  ov.setAttribute("aria-label", t("יישומים פתוחים", "Open apps"));
  const from = SW_FROM;
  const close = (back) => {
    ov.remove();
    if (SW_ESC === onEsc) { document.removeEventListener("keydown", onEsc, true); SW_ESC = null; }
    if (back && from && from.isConnected) from.focus();
  };
  const onEsc = (e) => { if (e.key === "Escape" && ov.isConnected) { e.preventDefault(); e.stopPropagation(); close(true); } };
  document.addEventListener("keydown", onEsc, true);
  SW_ESC = onEsc;
  document.body.appendChild(ov);
  const track = ov.querySelector(".sw-track");
  // the space around the cards is the home, as on a Pixel; in a desk's window, where a mouse has no swipe, it closes them
  ov.onclick = (e) => {
    if (e.target !== ov && e.target !== track && !e.target.closest(".sw-none")) return;
    if (navPhone()) { close(false); location.hash = "#/"; } else close(true);
  };
  const clear = ov.querySelector(".sw-clear");
  if (clear) clear.onclick = () => { OPEN.splice(0); openSave(); updateOpenBadge(); close(false); location.hash = "#/"; };
  ov.querySelectorAll("[data-open]").forEach((b) => {
    b.onclick = () => {
      if (b.closest(".sw-card").dataset.dragged) return;   // the click a swipe up leaves behind opens nothing
      const entry = OPEN.find((x) => x.id === b.dataset.open);
      close(false);
      location.hash = "#/m/" + b.dataset.open + ((entry && entry.route) || "");
    };
  });
  ov.querySelectorAll("[data-x]").forEach((b) => {
    b.onclick = (e) => { e.stopPropagation(); openClose(b.dataset.x); };
  });
  ov.querySelectorAll(".sw-card").forEach(swipeToClose);
  // the app in view (the newest) stands in the middle, the older ones further along
  const last = track.querySelector(".sw-card:last-of-type");
  if (last) last.scrollIntoView({ block: "nearest", inline: "center" });
  (last ? last.querySelector(".sw-thumb") : track).focus({ preventScroll: true });
  liveInCard(ov);
}
// THE APP IN VIEW IS ITS CARD'S PICTURE (msg 2392: «בדיוק זה מה שאני רוצה» — the demo's recents show each app as it
// looks): the live frame itself shrinks into its card, as a Pixel's recents do, and stays on it while the track
// scrolls or the card is swiped up (it fades with the card). The frame takes no touch while it is a picture: the card
// under it answers — a tap opens, up closes, along walks. Drawn again (a card closed) the new sheet takes it over; with
// no card for it, or no sheet, the frame is the app's whole screen again.
function liveInCard(ov) {
  const wrap = $("#embedwrap"), at = location.hash.match(/^#\/m\/([^/?#]+)/);
  let id = ""; try { id = at ? decodeURIComponent(at[1]) : ""; } catch (e) { /* not an address of ours */ }
  const card = id && wrap && !wrap.classList.contains("hidden") ? ov.querySelector(`.sw-card[data-sw="${CSS.escape(id)}"]`) : null;
  if (!card) return unPic(wrap);
  const thumb = card.querySelector(".sw-thumb");
  card.classList.add("sw-live");
  unPic(wrap);
  // the app's own place, untransformed — read under no transform, then the app goes on from where it stands: up and
  // hold on the handle leaves it where the finger left it (navFollow), and it shrinks into its card from there
  const held = wrap.style.transform;
  wrap.style.transform = "";
  const r0 = wrap.getBoundingClientRect();
  wrap.style.transform = held;
  if (!r0.width || !r0.height) return;
  wrap.classList.add("sw-pic", "sw-pic-in");
  void wrap.offsetWidth;                     // from the whole screen, so the first placing is seen shrinking
  setTimeout(() => wrap.classList.remove("sw-pic-in"), 300);
  const place = () => {
    if (!ov.isConnected || !card.isConnected) { if (!document.querySelector(".switcher .sw-live")) unPic(wrap); return; }
    const t = thumb.getBoundingClientRect(), k = t.width / r0.width;
    wrap.style.transform = `translate(${t.left - r0.left}px,${t.top - r0.top}px) scale(${k})`;
    wrap.style.clipPath = `inset(0 0 ${Math.max(0, r0.height - t.height / k)}px 0 round ${24 / k}px)`;
    wrap.style.opacity = getComputedStyle(card).opacity;
    requestAnimationFrame(place);
  };
  place();
}
function unPic(wrap) {
  if (!wrap || !wrap.classList.contains("sw-pic")) return;
  wrap.classList.remove("sw-pic", "sw-pic-in");
  wrap.style.transform = wrap.style.clipPath = wrap.style.opacity = "";
}
// A card swiped up is closed (the simulation's wireCard): it follows the finger up and fades, and past 120 px (or a
// flick) it leaves and the app is off the list. Sideways is the track's own scroll (touch-action: pan-x).
function swipeToClose(card) {
  let pid = null, x0 = 0, y0 = 0, t0 = 0, up = false;
  const back = () => { card.style.transform = ""; card.style.opacity = ""; };
  card.addEventListener("pointerdown", (e) => { pid = e.pointerId; x0 = e.clientX; y0 = e.clientY; t0 = e.timeStamp; up = false; delete card.dataset.dragged; });
  card.addEventListener("pointermove", (e) => {
    if (e.pointerId !== pid) return;
    const dx = e.clientX - x0, dy = e.clientY - y0;
    if (!up && dy < -10 && -dy > Math.abs(dx)) {
      up = true; card.dataset.dragged = "1"; card.classList.add("sw-drag");
      try { card.setPointerCapture(pid); } catch (err) { /* gone */ }
    }
    if (up) { card.style.transform = `translateY(${Math.min(0, dy)}px)`; card.style.opacity = String(1 - Math.min(0.6, -Math.min(0, dy) / 500)); }
  });
  card.addEventListener("pointerup", (e) => {
    if (e.pointerId !== pid) return;
    pid = null;
    if (!up) return;
    card.classList.remove("sw-drag");
    const dy = e.clientY - y0, fast = dy / Math.max(1, e.timeStamp - t0) < -0.8;
    if (dy < -120 || fast) {
      card.style.transform = "translateY(-120%)"; card.style.opacity = "0";
      setTimeout(() => { if (card.isConnected) openClose(card.dataset.sw); }, 200);   // closed meanwhile: stays closed
    }
    else back();
    setTimeout(() => { delete card.dataset.dragged; }, 400);
  });
  card.addEventListener("pointercancel", () => { pid = null; card.classList.remove("sw-drag"); if (up) back(); });
}

// A LINKED OFFICE'S «המרכז» THAT CARRIES NO DOOR is an office whose console cannot be mounted: its
// `/mount.js` is not JavaScript there, so the tile can only reach the nested host — another SITE on
// `*.localhost`, where a frame can neither sign a browser in nor be inspected (measured 2026-11-01:
// the MacBook's `/mount.js` answered `text/html` — its own SPA). That is a RELEASE, not a sign-in
// problem, and it has to be answered BEFORE the own-host flow: that flow would try to sign the person
// in and end in a card about «כניסה» or «כתובת», sending the owner to look for the wrong thing.
//
// ONE RULE, BOTH SURFACES: the desktop draws the same card for the same window and calls this through
// the window (desktop.js:askOwnHost), because a fix that reaches only the framed view leaves the other
// one lying. The own-host flow stays right for every OTHER remote app that owns its origin (Plane,
// בינה) — those keep it.
function staleRemoteConsole(m) {
  return !!(NO_NESTED_HOST && m && m.remote && !m.door && m.remote.module_id === "console");
}
window.staleRemoteConsole = staleRemoteConsole;

function openModule(m, rest) {
  // A tile that opens AS THE PAGE (`top`): the business's door on a phone (DGO-1328) — another site, whose
  // sign-in and cookies work only first-party; a frame of it (the content frame or a desktop window) on a
  // localhost console could not sign in. An https address only — a peer's tile is copied as its office
  // wrote it — and its own address alone, no inner path. The tile's hash goes first, so the phone's back
  // lands on the launcher, not on a route that would leave for the door again.
  if (m.top && m.external && /^https:\/\/[^/]/i.test(m.url || "")) {
    history.replaceState(null, "", location.pathname + location.search);
    location.assign(m.url);
    return;
  }
  // Desktop mode: every module is a window on the desktop, not the content of the one frame. For an
  // app of its own host the window IS that host (desktop.js's openExternal), so nothing is proxied.
  if (window.BinaDesktop && BinaDesktop.isOn()) return BinaDesktop.openModule(m, rest);
  if (m.external) {
    const url = externalUrl(m) + (rest || "");
    // an app on its own host — another machine's, most of all — is an open app too: «פתוחים» on the owner's Mac,
    // where 101 of 115 tiles are other machines', stayed empty whatever he opened (DGO-2122)
    openTouch(m.id, rest || "");
    setActive(m.id); setViewTitle(m);
    // An office MEASURED unreachable gets the card, not the frame: on its own host a frame that
    // cannot load is the browser's error page, which nothing here can read, replace or explain
    // (2026-10-04: the owner's only sign that a tunnel had been dead for fifteen hours).
    const asked = ASKED_ANYWAY === m.id; ASKED_ANYWAY = "";
    if (isOff(m) && !asked) return renderExternalNotice(m, url);
    if (staleRemoteConsole(m)) return renderExternalNotice(m, url, "old");
    if (NO_NESTED_HOST && m.signed_in) return openOwnHost(m, url);
    if (m.signed_in) return openOnDomain(m, url);       // a real domain: asked first as well (DGO-2238)
    // A REMOTE APP WITH NO DOOR ON A `*.localhost` OFFICE cannot be framed at all: its tile carries
    // no `door` (the linked office publishes it as own-host-only), so the frame would open the
    // nested host — another SITE here — and that frame can neither sign a browser in nor be
    // inspected (a cross-origin frame is by definition "loaded"), so the person sees a dead pane
    // with no explanation (DGO-553: the «המרכז» tile of an office that has not been updated yet).
    // Saying so beats a blank frame: the link is fine, the other office is older.
    if (NO_NESTED_HOST && m.remote && !m.door) return renderExternalNotice(m, url, "old");
    // #63 here as in a desktop window (desktop.js guardFrame): an app whose own answer forbids framing it gets the
    // card that opens it in a tab — a refused frame fires `load` on the browser's error page, cross-origin, so
    // externalFallback reads it as rendered and the phone kept a dead pane (exwpq.com, SAMEORIGIN — DGO-3321)
    const refused = frameKnown(url);
    if (refused) return renderExternalNotice(m, url, "refused", refused.why || "");
    showEmbed(url);
    frameVerdict(url).then(v => {
      const cur = parseModuleHash();
      if (!v || v.verdict !== "refused" || !cur || (BinaModuleRef.resolve(MODULES, cur[1]) || {}).id !== m.id) return;
      renderExternalNotice(m, url, "refused", v.why || "");
    });
    setTimeout(() => externalFallback(m, url), 2500);   // card only when nothing rendered
    // (no watchOwnHost here: a tile with `signed_in` went to openOwnHost or openOnDomain above, which watch it)
    return;
  }
  if (m.embed) openTouch(m.id, rest || "");
  setActive(m.id); setViewTitle(m);
  if (m.view === "settings") { showContent(); return BinaSettings.render($("#content"), rest || "", settingsCtx()); }
  return showEmbed(joinEmbed(m.embed, rest), m.service);
}


// The "apps" screen used to be a native console view (renderApps) listing apps + tools. It is now
// the app-management app (#/m/apps embeds /a/app-management/), which owns launching AND lifecycle
// (enable/disable/install/uninstall) in one place. The old renderApps was removed here.

// An app's accounts are the app's own (DGO-1624, DGO-1641): drive's «כוננים», mail's mailboxes, git's «חשבונות
// ומראות» list, switch, connect and remove them in their own screens, so the shell keeps no account bar, no
// health panel and no connect wizard of its own (they were removed with the chip, DGO-1621).

function esc(s) { return (s == null ? "" : String(s)).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
boot();
