/* install.js — the office's first-run wizard (core-004, DGO-480; the fleet step is flt-001).
 *
 * app.py serves install.html instead of the shell while the control plane's /api/office carries no
 * installed_at. Seven steps: welcome → the language → the terms (one checkbox, nothing moves without it) → the
 * office's name, animal and hue (what a linked office shows beside this office's apps) → the accounts: who else
 * works here, each invited by the sign-in app's own link (DGO-3804) → the apps to install, where the base is shown
 * ticked, the AI app is ticked, and so is what the setup link asked for (`?apps=`, a business template's id or an
 * app's), and NOTHING is installed until «התקנה» → the install,
 * followed app by app, then the office. Everything goes through the console's own origin
 * (/a/app-management/…): one PUT of the office record, one enable per chosen app — the same enable
 * the apps screen does, so dependencies (INDOX brings n8n) are the compiler's, not this page's.
 *
 * It names no colour: the hue is a palette family NAME, drawn as var(--<hue>) (G27/G82), and the
 * icons are the one set's copy below (G27 keeps it byte-identical to bina-icons.js).
 */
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

const API = "/a/app-management/api";
const TERMS_VERSION = "2026-10-09.1";
const AI_APP = "azaria";           // the one app checked by default: "get to work with AI very fast"
const ANIMALS = [["elephant", "פיל", "Elephant"], ["deer", "צבי", "Deer"], ["eagle", "נשר", "Eagle"]];
const HUES = [["olive", "זית", "Olive"], ["lime", "ליים", "Lime"], ["sky", "שמיים", "Sky"], ["plum", "שזיף", "Plum"], ["violet", "סגול", "Violet"], ["muted", "אפור", "Grey"],
  ["teal", "טורקיז", "Teal"], ["sea", "ים", "Sea"], ["forest", "יער", "Forest"], ["sage", "מרווה", "Sage"], ["sand", "חול", "Sand"], ["honey", "דבש", "Honey"], ["terracotta", "טרקוטה", "Terracotta"], ["clay", "חימר", "Clay"], ["coral", "אלמוג", "Coral"], ["rose", "ורד", "Rose"], ["lavender", "לבנדר", "Lavender"], ["slate", "צפחה", "Slate"]];
const JOB_POLL_MS = 3000, JOB_MAX_MS = 15 * 60 * 1000;
const S_LANG = 1, S_TERMS = 2, S_OFFICE = 3, S_PEOPLE = 4, S_APPS = 5, S_INSTALL = 6;

const st = {
  step: 0, terms: false, termsAt: "", name: "", animal: "elephant", hue: "muted",
  lang: "he", langs: null, langError: "", langBusy: false, langAsked: false,
  people: null, invites: [], peopleError: "", inv: { email: "", user: "", named: false }, invBusy: false, invError: "", made: null,
  apps: null, appsError: "", base: [], rest: [], asked: [], templates: [], picked: new Set(), missing: [],
  chosen: new Set(), installing: false, done: false, error: "", results: {},
};

const $ = (s) => document.querySelector(s);
const esc = (s) => (s == null ? "" : String(s)).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const utc = () => new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
// ── the office's language, chosen here before anything else is read (DGO-3804) ────────────────────
// ONE language for the office: the write is the control plane's own (/api/language → reconcile.py `lang`,
// the console's door to it), and this wizard draws itself in it — he reads the terms he is asked to accept.
const T = (he, en) => (st.lang === "en" ? en : he);
const dirOf = (code) => (code === "en" ? "ltr" : "rtl");
function setDocLang(code) {
  const root = document.documentElement;
  root.lang = code || "he";
  root.dir = dirOf(code || "he");
}
function icon(name) {
  const inner = BINA_ICONS[name] || BINA_ICONS.app;
  return '<svg class="ic-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + inner + "</svg>";
}
// What a failed request is CALLED: the service's own sentence when it sent one, the status otherwise.
async function said(r) {
  const body = await r.json().catch(() => null);
  return (body && (body.error || body.message)) || binaSaid(r.status);
}

// ── the steps ────────────────────────────────────────────────────────────────────────────────────
function terms() {
  if (st.lang === "en") return `
<h3>1. What the DGO is</h3>
<p>The DGO is software installed on your computer that runs business applications — documents, mail, automations and an AI agent — inside your DGO, on your machine.</p>
<h3>2. Your data</h3>
<p>Your data stays on the computer where the DGO is installed. The DGO sends no data anywhere unless you connect an account or an outside service yourself (a mail account, for example), and then under that service's own terms.</p>
<h3>3. Applications and components</h3>
<p>Every application you choose to install is downloaded and run as it is. Open-source components the DGO uses are under their own licences. You are responsible for what you run in the DGO and for whom you give access to it.</p>
<h3>4. Updates</h3>
<p>The DGO may update itself and the applications installed in it to fix and improve them. An update does not change your data and does not install an application you did not choose.</p>
<h3>5. Warranty</h3>
<p>The software is provided as it is. There is no warranty that it fits any purpose or runs without interruption, and no warranty for damage caused by using it, as far as the law allows.</p>
<h3>6. Privacy</h3>
<p>The DGO collects no information about you and sends none to its developers. System logs stay on your computer only.</p>
<p class="sub">Terms version: ${TERMS_VERSION}</p>`;
  return `
<h3>1. מהי הלשכה הדיגיטלית</h3>
<p>הלשכה הדיגיטלית היא תוכנה שמותקנת על המחשב שלכם ומריצה יישומים עסקיים — מסמכים, דואר, אוטומציות וסוכן בינה מלאכותית — בתוך הלשכה שלכם, על המכונה שלכם.</p>
<h3>2. הנתונים שלכם</h3>
<p>הנתונים נשמרים במחשב שבו הלשכה מותקנת. הלשכה אינה מעבירה נתונים לשום מקום אלא כשאתם מחברים חשבון או שירות חיצוני בעצמכם (למשל חשבון דואר), ואז לפי תנאיו של אותו שירות.</p>
<h3>3. יישומים ורכיבים</h3>
<p>כל יישום שתבחרו להתקין מורד ומופעל כפי שהוא. רכיבי קוד פתוח שהלשכה משתמשת בהם כפופים לרישיונותיהם. אתם אחראים למה שאתם מריצים בלשכה ולמי שאתם נותנים גישה אליה.</p>
<h3>4. עדכונים</h3>
<p>הלשכה עשויה לעדכן את עצמה ואת היישומים המותקנים כדי לתקן ולשפר. עדכון אינו משנה את הנתונים שלכם ואינו מתקין יישום שלא בחרתם.</p>
<h3>5. אחריות</h3>
<p>התוכנה מסופקת כמות שהיא. אין אחריות לכך שתתאים לכל מטרה או שתפעל ללא הפרעה, ואין אחריות לנזק שנגרם מהשימוש בה, ככל שהדין מתיר זאת.</p>
<h3>6. פרטיות</h3>
<p>הלשכה אינה אוספת מידע עליכם ואינה שולחת מידע למפתחיה. יומני המערכת נשמרים במחשב שלכם בלבד.</p>
<p class="sub">גרסת התנאים: ${TERMS_VERSION}</p>`;
}

function view(step) {
  if (step === 0) return `
<h2>${T("ברוכים הבאים ללשכה הדיגיטלית", "Welcome to your DGO")}</h2>
<p>${T("הלשכה מותקנת על המחשב הזה. בשלבים הבאים תבחרו את השפה, תאשרו את תנאי השימוש, תיתנו ללשכה שם וסימן, תזמינו את מי שעובד בה, ותבחרו אילו יישומים להתקין.",
      "The DGO is installed on this computer. In the next steps you choose the language, accept the terms of use, give the DGO a name and a mark, invite the people who work in it, and choose which applications to install.")}</p>
<p class="sub">${T("שום דבר לא מותקן בלי בחירה שלכם. אפשר לשנות כל בחירה לפני לחיצה על «התקנה», ולהוסיף יישומים אחר כך ממסך היישומים.",
      "Nothing is installed without your choice. Every choice can be changed before pressing «Install», and applications can be added later from the apps screen.")}</p>`;
  if (step === S_LANG) return langView();
  if (step === S_TERMS) return `
<h2>${T("תנאי שימוש", "Terms of use")}</h2>
<div class="terms" id="terms">${terms()}</div>
<label class="check"><input type="checkbox" id="accept" ${st.terms ? "checked" : ""}/> ${T("קראתי ואני מקבל/ת את תנאי השימוש", "I have read and accept the terms of use")}</label>`;
  if (step === S_OFFICE) return `
<h2>${T("הלשכה הזאת", "This DGO")}</h2>
<p class="sub">${T("כשכמה לשכות מקושרות, כל יישום נושא את הסימן של הלשכה שלו — חיה וצבע — כדי שיֵדעו ממבט אחד של מי הוא.",
      "When several DGOs are linked, every application carries its own DGO's mark — an animal and a colour — so it is clear at a glance whose it is.")}</p>
<div class="field"><label for="oname">${T("שם הלשכה", "DGO name")}</label><input type="text" id="oname" maxlength="60" placeholder="${T("למשל: דפוס כהן", "e.g. Cohen Print")}" value="${esc(st.name)}"/></div>
<div class="field"><label>${T("חיה", "Animal")}</label><div class="picks" id="animals">${ANIMALS.map(([id, he, en]) =>
    `<button type="button" class="pick" data-animal="${id}" aria-pressed="${st.animal === id}">${icon(id)}<span>${st.lang === "en" ? en : he}</span></button>`).join("")}</div></div>
<div class="field"><label>${T("צבע", "Colour")}</label><div class="picks" id="hues">${HUES.map(([id, he, en]) =>
    `<button type="button" class="pick" data-hue="${id}" aria-pressed="${st.hue === id}" style="--pick-hue:var(--${id})"><span class="swatch"></span><span>${st.lang === "en" ? en : he}</span></button>`).join("")}</div></div>
<div class="mark-row"><span class="mark" style="--pick-hue:var(--${st.hue})">${icon(st.animal)}</span><span class="sub">${T("כך תיראה הלשכה אצל לשכה מקושרת", "This is how the DGO looks at a linked DGO")}</span></div>`;
  if (step === S_PEOPLE) return peopleView();
  if (step === S_APPS) return appsView();
  if (step === S_INSTALL) return installView();
  return "";
}

// the accounts step (DGO-3804): who is in the office, and an invitation for whoever else works in it. The list, the
// checks, the link and the mail are the sign-in app's (/api/setup/people → people_api.go); nothing is kept here.
function peopleView() {
  const head = `<h2>${T("חשבונות", "Accounts")}</h2>
<p class="sub">${T("מי עובד בלשכה? כל אחד מקבל קישור אישי ובוחר בו סיסמה משלו. אפשר גם לדלג ולהזמין אחר כך.",
      "Who works in this DGO? Each person gets a personal link and chooses their own password there. You can also skip this and invite people later.")}</p>`;
  if (!st.people && !st.peopleError) return head + `<p class="sub">${T("טוען את החשבונות…", "Loading the accounts…")}</p>`;
  if (!st.people) return head + `<p class="bad" role="alert">${esc(st.peopleError)}</p><button type="button" class="btn ghost sm" id="retryPeople">${T("נסו שוב", "Try again")}</button>`;
  const role = p => (p.role === "agent" ? T("הסוכן של הלשכה", "the DGO's agent") : p.role === "admin" ? T("ניהול הלשכה", "manages the DGO") : T("חשבון רגיל", "member"));
  const rows = st.people.map(p => `<div class="app who"><span class="name">${icon(p.role === "agent" ? "bot" : "users")}<bdi>${esc(p.display || p.name)}</bdi>${p.me ? ` <span class="pill ok">${T("החשבון שלכם", "your account")}</span>` : ""}</span><span class="sum">${role(p)}</span></div>`)
    .concat(st.invites.map(v => `<div class="app who"><span class="name">${icon("mail")}<bdi>${esc(v.display || v.user)}</bdi></span><span class="sum">${T("הזמנה פתוחה", "invited")} · <bdi>${esc(v.email)}</bdi></span></div>`)).join("");
  const made = st.made ? `<div class="made" role="status"><p><b>${T("ההזמנה מוכנה", "The invitation is ready")}: <bdi>${esc(st.made.user)}</bdi></b></p>
<p class="sub">${st.made.mailed ? T("היא נשלחה במייל. הקישור גם כאן: הוא תקף שבעה ימים, לכניסה אחת.", "It was sent by email. The link is here too: it works for seven days, once.")
    : T("שלחו את הקישור הזה: הוא תקף שבעה ימים, לכניסה אחת.", "Send this link: it works for seven days, once.")}</p>
<div class="copyrow"><input type="text" id="madeLink" readonly dir="ltr" aria-label="${T("קישור ההזמנה", "Invitation link")}" value="${esc(st.made.link)}"/><button type="button" class="btn ghost sm" id="copyLink">${T("העתקה", "Copy")}</button></div></div>` : "";
  return head + `<div class="apps">${rows}</div>${made}
<form id="invite" class="invite" novalidate>
<div class="field"><label for="iemail">${T("מייל", "Email")}</label><input type="email" id="iemail" dir="ltr" autocomplete="off" maxlength="254" placeholder="name@example.com" value="${esc(st.inv.email)}"/></div>
<div class="field"><label for="iuser">${T("שם משתמש", "Username")}</label><input type="text" id="iuser" dir="ltr" autocomplete="off" autocapitalize="none" maxlength="32" value="${esc(st.inv.user)}"/></div>
<button type="submit" class="btn ghost" ${st.invBusy ? "disabled" : ""}>${st.invBusy ? T("יוצר הזמנה…", "Creating the invitation…") : T("הזמנה", "Invite")}</button>
</form>` + (st.invError ? `<p class="bad" role="alert">${esc(st.invError)}</p>` : "");
}
// a first username out of the address, in the letters the sign-in app takes (users.go userNameRE)
function userFrom(email) {
  return String(email || "").split("@")[0].toLowerCase().replace(/[^a-z0-9._-]/g, "").replace(/^[^a-z0-9]+/, "").slice(0, 32);
}

// the language step (DGO-3804): the office's ONE language, from the document /api/language answers —
// the list is the office's own (`available`), never a second vocabulary kept here.
function langView() {
  const head = `<h2>${T("שפה", "Language")}</h2>`;
  if (!st.langs) return head + `<p class="sub">${T("טוען את השפות…", "Loading the languages…")}</p>`;
  return head + `
<p class="sub">${T("כל הלשכה מדברת בשפה אחת — המסכים, היישומים וההודעות שלה. אפשר להחליף אותה אחר כך בהגדרות.",
      "The whole DGO speaks one language — its screens, its applications and its messages. It can be switched later in the settings.")}</p>
<div class="picks" id="langs">${langsList()}</div>` +
    (st.langError ? `<p class="bad" role="alert">${esc(st.langError)}</p>` : "");
}
function langsList() {
  return (st.langs || []).map(l =>
    `<button type="button" class="pick" data-lang="${esc(l.code)}" aria-pressed="${st.lang === l.code}" ${st.langBusy ? "disabled" : ""}>` +
    `<span>${esc(st.lang === "en" ? (l.label_en || l.label) : (l.label || l.label_en))}</span></button>`).join("");
}

function appsView() {
  if (st.appsError) return `<h2>${T("יישומים", "Applications")}</h2><p class="bad">${esc(st.appsError)}</p><button type="button" class="btn ghost sm" id="retryApps">${T("נסו שוב", "Try again")}</button>`;
  if (!st.apps) return `<h2>${T("יישומים", "Applications")}</h2><p class="sub">${T("טוען את רשימת היישומים…", "Loading the applications…")}</p>`;
  const rows = st.apps.map(a => {
    const had = a.installed || a.enabled;
    const on = had || st.chosen.has(a.id);
    return `<label class="app"><input type="checkbox" data-app="${esc(a.id)}" ${on ? "checked" : ""} ${had ? "disabled" : ""}/>` +
      `<span><span class="name">${icon(a.icon)}${esc(st.lang === "en" && a.name_en ? a.name_en : a.name)}${had ? ` <span class="pill ok">${T("כבר מותקן", "already installed")}</span>` : ""}</span>` +
      `<span class="sum">${esc(st.lang === "en" && a.summary_en ? a.summary_en : a.summary)}</span></span></label>`;
  }).join("");
  const cases = st.templates.length ? `<div class="field"><label>${T("לפי סוג העסק", "By kind of business")}</label><div class="picks">${st.templates.map(t =>
    `<button type="button" class="pick" data-template="${esc(t.id)}" aria-pressed="${st.picked.has(t.id)}">${esc((t.title || {})[st.lang] || t.name || t.id)}</button>`).join("")}</div></div>` : "";
  const base = st.base.length ? `<div class="app"><input type="checkbox" checked disabled aria-label="${T("הבסיס של הלשכה", "The DGO's base")}"/><span><span class="name">${icon("layers")}${T("הבסיס של הלשכה", "The DGO's base")} <span class="pill ok">${T("תמיד מותקן", "always installed")}</span></span>` +
    `<span class="sum">${st.base.map(a => esc(st.lang === "en" && a.name_en ? a.name_en : a.name)).join(" · ")}</span></span></div>` : "";
  const lead = st.asked.length ? T("מה שהוכן עבורכם כבר מסומן. אפשר לשנות כל בחירה, עכשיו או אחר כך.", "What was prepared for you is already ticked. Every choice can be changed, now or later.")
    : T("הבסיס ויישום הבינה כבר מסומנים. השאר לבחירתכם, עכשיו או אחר כך. תלויות (למשל אוטומציות למסמכים נכנסים) מגיעות מעצמן.",
        "The base and the AI application are already ticked. The rest is your choice, now or later. Dependencies (for example automations for incoming documents) come by themselves.");
  return `<h2>${T("אילו יישומים להתקין?", "Which applications to install?")}</h2>
<p class="sub">${lead}</p>${st.missing.length ? `<p class="sub">${T("התבקש ואינו קיים בלשכה הזאת", "Asked for, and not in this DGO")}: <bdi>${esc(st.missing.join(", "))}</bdi></p>` : ""}
${cases}<div class="apps">${base}${rows || `<p class="sub">${T("אין יישומים להתקנה בחבילה הזאת.", "There are no applications to install in this bundle.")}</p>`}</div>
<div class="count">${T(`נבחרו ${st.chosen.size} להתקנה`, `${st.chosen.size} chosen to install`)}</div>`;
}

function installView() {
  const ids = [...st.rest, ...st.chosen];
  const rows = ids.map(id => {
    const a = [...st.apps, ...st.base].find(x => x.id === id) || { name: id, icon: "app" };
    const r = st.results[id] || { st: "", text: T("ממתין", "waiting") };
    return `<div class="app"><span class="st ${r.st}">${esc(r.text)}</span><span><span class="name">${icon(a.icon)}${esc(st.lang === "en" && a.name_en ? a.name_en : a.name)}</span></span></div>`;
  }).join("");
  // an app that did not install is said in the heading, not under «ready» (DGO-2097, DGO-1984 line 15): the office is
  // up and the rest works, and the one row that failed says why below
  // an app the herd runs elsewhere is reached through the link, not missing: never counted here (the second reader)
  const failed = ids.filter(id => { const r = st.results[id] || {}; return r.st === "bad" && !r.herd; }).length;
  const name = esc(st.name || T("הלשכה", "the DGO"));
  if (st.done && failed) return `<h2>${T(`הלשכה הותקנה — ${failed === 1 ? "יישום אחד לא הותקן" : `${failed} יישומים לא הותקנו`}`, `The DGO is installed — ${failed === 1 ? "one application did not install" : `${failed} applications did not install`}`)}</h2><p>${T(`${name} פועלת. מה שלא הותקן מסומן למטה עם הסיבה, ואפשר להתקין אותו שוב ממסך היישומים.`, `${name} is running. What did not install is marked below with the reason, and can be installed again from the apps screen.`)}</p><div class="apps">${rows}</div>`;
  if (st.done) return `<h2>${T("הלשכה מוכנה", "The DGO is ready")}</h2><p>${T(`${name} הותקנה. ${ids.length ? "היישומים שבחרתם:" : "לא נבחרו יישומים — אפשר להוסיף ממסך היישומים."}`, `${name} is installed. ${ids.length ? "The applications you chose:" : "No applications were chosen — they can be added from the apps screen."}`)}</p><div class="apps">${rows}</div>`;
  if (st.error) return `<h2>${T("ההתקנה לא הושלמה", "The installation did not finish")}</h2><p class="bad">${esc(st.error)}</p><div class="apps">${rows}</div>`;
  return `<h2>${T("מתקינה…", "Installing…")}</h2><p class="sub">${T("כל יישום מופעל בתורו. אפשר להשאיר את החלון פתוח; התקנה ארוכה ממשיכה גם אם נסגר.", "Each application is switched on in turn. You can leave the window open; a long installation goes on even if it is closed.")}</p><div class="apps">${rows}</div>`;
}

// ── drawing ──────────────────────────────────────────────────────────────────────────────────────
function render() {
  const names = [T("ברוכים הבאים", "Welcome"), T("שפה", "Language"), T("תנאי שימוש", "Terms of use"),
    T("הלשכה", "The DGO"), T("חשבונות", "Accounts"), T("יישומים", "Apps"), T("התקנה", "Install")];
  document.querySelectorAll("#steps li").forEach(li => {
    const n = Number(li.dataset.step);
    if (names[n]) li.textContent = names[n];
    li.classList.toggle("on", n === st.step);
    li.classList.toggle("done", n < st.step);
  });
  setDocLang(st.lang);
  // …and the page around the steps: the tab's name, the brand line, the steps' own label
  document.title = T("התקנת הלשכה הדיגיטלית", "Set up your DGO");
  $("#steps").setAttribute("aria-label", T("שלבי ההתקנה", "Installation steps"));
  const brand = document.querySelector(".brand-text");
  if (brand) brand.innerHTML = `<b>${T("הלשכה הדיגיטלית", "Digital Office")}</b><small>${T("התקנה ראשונה", "First setup")}</small>`;
  $("#view").innerHTML = view(st.step);
  // the language is /api/language's document, asked once at the first draw: a DGO already set to English greets in it
  if (!st.langs && !st.langAsked) { st.langAsked = true; setTimeout(loadLangs, 0); }
  const back = $("#back"), next = $("#next"), note = $("#note");
  back.hidden = st.step === 0 || st.installing || st.done;
  back.textContent = T("הקודם", "Back");
  note.textContent = ""; note.className = "wiz-note";
  if (st.step === S_LANG) { next.textContent = T("הבא", "Next"); next.disabled = !st.lang || st.langBusy; }
  else if (st.step === S_TERMS) { next.textContent = T("הבא", "Next"); next.disabled = !st.terms; if (!st.terms) note.textContent = T("סמנו שקראתם את התנאים כדי להמשיך", "Tick that you have read the terms to continue"); }
  else if (st.step === S_APPS) { next.textContent = st.chosen.size ? T(`התקנה (${st.chosen.size})`, `Install (${st.chosen.size})`) : T("המשך בלי יישומים", "Continue without applications"); next.disabled = !st.apps; }
  else if (st.step === S_INSTALL) {
    if (st.done) { next.textContent = T("אל הלשכה", "To the DGO"); next.disabled = false; }
    else if (st.error) { next.textContent = T("נסו שוב", "Try again"); next.disabled = false; back.hidden = false; }
    else { next.textContent = T("מתקינה…", "Installing…"); next.disabled = true; }
  } else { next.textContent = T("הבא", "Next"); next.disabled = false; }
  wire();
}

function wire() {
  const accept = $("#accept");
  if (accept) accept.onchange = () => { st.terms = accept.checked; if (st.terms) st.termsAt = utc(); render(); };
  const oname = $("#oname");
  if (oname) oname.oninput = () => { st.name = oname.value; };
  document.querySelectorAll("[data-lang]").forEach(b => b.onclick = () => { setLang(b.dataset.lang); });
  document.querySelectorAll("[data-animal]").forEach(b => b.onclick = () => { st.animal = b.dataset.animal; render(); });
  document.querySelectorAll("[data-hue]").forEach(b => b.onclick = () => { st.hue = b.dataset.hue; render(); });
  document.querySelectorAll("[data-app]").forEach(c => c.onchange = () => {
    if (c.checked) st.chosen.add(c.dataset.app); else st.chosen.delete(c.dataset.app);
    $(".count").textContent = T(`נבחרו ${st.chosen.size} להתקנה`, `${st.chosen.size} chosen to install`);
    $("#next").textContent = st.chosen.size ? T(`התקנה (${st.chosen.size})`, `Install (${st.chosen.size})`) : T("המשך בלי יישומים", "Continue without applications");
  });
  const retry = $("#retryApps");
  if (retry) retry.onclick = () => { st.appsError = ""; st.apps = null; render(); loadApps(); };
  document.querySelectorAll("[data-template]").forEach(b => b.onclick = () => { pickTemplate(b.dataset.template, !st.picked.has(b.dataset.template)); render(); });
  const again = $("#retryPeople"), form = $("#invite"), email = $("#iemail"), user = $("#iuser"), copy = $("#copyLink");
  if (again) again.onclick = () => { st.peopleError = ""; render(); loadPeople(); };
  if (form) form.onsubmit = (e) => { e.preventDefault(); invite(); };
  if (email) email.oninput = () => { st.inv.email = email.value; if (!st.inv.named) user.value = st.inv.user = userFrom(email.value); };
  if (user) user.oninput = () => { st.inv.user = user.value; st.inv.named = user.value !== ""; };
  if (copy) copy.onclick = async () => {
    const box = $("#madeLink"); box.select();
    // http on a local office is no secure context, so the browser gives no clipboard: the older command copies the selection
    const ok = await (navigator.clipboard ? navigator.clipboard.writeText(st.made.link).then(() => true, () => false) : Promise.resolve(document.execCommand("copy")));
    copy.textContent = ok ? T("הועתק", "Copied") : T("העתקה", "Copy");
  };
}

// a business template ticks its apps; taken back, it unticks those no other picked template brings
function pickTemplate(id, on) {
  const t = st.templates.find(x => x.id === id);
  if (!t) return;
  if (on) st.picked.add(id); else st.picked.delete(id);
  const kept = new Set(st.templates.filter(x => st.picked.has(x.id)).flatMap(x => x.apps));
  for (const a of t.apps) {
    const app = st.apps.find(x => x.id === a);
    if (!app || app.installed || app.enabled) continue;
    if (on) st.chosen.add(a); else if (!kept.has(a) && a !== AI_APP) st.chosen.delete(a);
  }
}

async function loadPeople() {
  const r = await fetch("/api/setup/people", { cache: "no-store" }).catch(() => null);
  const d = r ? await r.json().catch(() => null) : null;
  if (r && r.ok && d && Array.isArray(d.people)) { st.people = d.people; st.invites = d.invites || []; }
  else st.peopleError = (d && d.error) || binaSaid(r ? r.status : 0);
  render();
}

async function invite() {
  if (st.invBusy) return;
  st.invBusy = true; st.invError = ""; st.made = null; render();
  const sent = { user: st.inv.user.trim().toLowerCase(), email: st.inv.email.trim() };
  const r = await fetch("/api/setup/people", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(sent) }).catch(() => null);
  const d = r ? await r.json().catch(() => null) : null;
  if (r && r.ok && d && d.link) {
    st.people = d.people; st.invites = d.invites || []; st.made = { user: sent.user, link: d.link, mailed: !!d.mailed };
    st.inv = { email: "", user: "", named: false };
  } else st.invError = (d && d.error) || binaSaid(r ? r.status : 0);
  st.invBusy = false; render();
}

// the office's language: the list is /api/language's own document, the write the same door's POST.
async function loadLangs() {
  try {
    const r = await fetch("/api/language", { cache: "no-store" });
    if (!r.ok) throw new Error(String(r.status));
    const d = await r.json();
    st.langs = (d && Array.isArray(d.available)) ? d.available : [];
    if (d && typeof d.active === "string" && d.active) { st.lang = d.active; setDocLang(d.active); }
  } catch (e) {
    st.langError = T("רשימת השפות לא נטענה.", "The list of languages did not load.");
  }
  render();
}

async function setLang(code) {
  if (st.langBusy || !code || code === st.lang) { render(); return; }
  st.langBusy = true; st.langError = ""; render();
  let r = null;
  try {
    r = await fetch("/api/language", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lang: code }) });
  } catch (e) { r = null; }
  const body = r ? await r.json().catch(() => null) : null;
  if (r && r.ok && !(body && body.ok === false)) {
    st.lang = code; setDocLang(code);
  } else {
    st.langError = T("השפה לא נשמרה: ", "The language was not saved: ") + ((body && (body.error || body.message)) || binaSaid(r ? r.status : 0));
  }
  st.langBusy = false; render();
}

async function loadApps() {
  let r;
  try { r = await fetch(API + "/apps"); } catch (e) { st.appsError = T("מסך היישומים אינו זמין כרגע.", "The applications screen is not available right now."); render(); return; }
  if (!r.ok) { st.appsError = T("רשימת היישומים לא נטענה: ", "The list of applications did not load: ") + await said(r); render(); return; }
  const d = await r.json().catch(() => null);
  const apps = (d && Array.isArray(d.apps)) ? d.apps : [];
  // what a person may choose: the installable layer — never the core (it IS the office) and never a
  // broken manifest (it could not be installed anyway)
  // what was prepared for this office (`asked`), and the templates, before anything is drawn: a draw between them
  // would offer «install» with the ticks still missing
  const get = path => fetch(API + path).then(x => (x.ok ? x.json() : null)).catch(() => null);
  const [office, t] = await Promise.all([get("/office"), get("/templates")]);
  st.asked = office && Array.isArray(office.asked) ? office.asked.map(String) : [];
  st.templates = ((t && t.templates) || []).filter(x => x.ready && Array.isArray(x.apps));
  const on = a => a.installed || a.enabled;
  st.apps = apps.filter(a => !a.core && !a.broken && (a.layer === 3 || a.layer == null));
  const ai = st.apps.find(a => a.id === AI_APP);
  // …unless the herd runs it on another office (DGO-579): there this office reaches it through the link
  if (ai && !(ai.installed || ai.enabled) && !ai.herd_home) st.chosen.add(AI_APP);
  // the base: what runs, and the parts an office that started from its core is still to be given (they come first)
  st.base = apps.filter(a => a.core && !a.broken && a.name && (on(a) || st.asked.includes(a.id)));
  st.rest = st.base.filter(a => !on(a)).map(a => a.id);
  st.missing = [];
  for (const w of st.asked) {                    // a template by its id, else an app by its own
    if (w === AI_APP) continue;                  // decided just above
    const app = st.apps.find(a => a.id === w);
    if (st.templates.some(x => x.id === w)) pickTemplate(w, true);
    else if (app) { if (!app.installed && !app.enabled) st.chosen.add(w); }
    else if (!st.base.some(a => a.id === w)) st.missing.push(w);
  }
  render();
}

// ── the install: ONE record, then one enable per chosen app, each followed to its end ────────────
async function followJob(id) {
  const until = Date.now() + JOB_MAX_MS;
  while (Date.now() < until) {
    await new Promise(res => setTimeout(res, JOB_POLL_MS));
    const r = await fetch(API + "/apps/" + encodeURIComponent(id) + "/job").catch(() => null);
    if (!r) continue;
    const body = await r.json().catch(() => ({}));
    if (r.status === 202) { st.results[id] = { st: "", text: T("מתקינה… ", "Installing… ") + esc(body.step || "") }; render(); continue; }
    return { ok: r.ok && body.ok !== false, body };
  }
  return { ok: false, body: { error: T("ההתקנה עדיין רצה ברקע — בדקו במסך היישומים", "The installation is still running in the background — check the applications screen") } };
}

async function install() {
  st.step = S_INSTALL; st.installing = true; st.error = ""; st.results = {}; render();
  const record = {
    name: st.name.trim() || T("הלשכה הדיגיטלית", "The Digital Office"), animal: st.animal, hue: st.hue,
    terms_version: TERMS_VERSION, terms_accepted_at: st.termsAt || utc(), installed_at: utc(),
  };
  let r;
  try {
    r = await fetch(API + "/office", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(record) });
  } catch (e) { r = null; }
  if (!r || !r.ok) { st.error = T("רישום הלשכה נכשל: ", "Recording the DGO failed: ") + (r ? await said(r) : T("אין תשובה מהמערכת", "no answer from the system")); st.installing = false; render(); return; }
  for (const id of [...st.rest, ...st.chosen]) {
    st.results[id] = { st: "", text: T("מתקינה…", "Installing…") }; render();
    let e, body = {};
    try {
      e = await fetch(API + "/apps/" + encodeURIComponent(id) + "/enable", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      body = await e.json().catch(() => ({}));
    } catch (err) { e = null; }
    let ok = !!(e && e.ok && body.ok !== false);
    if (e && e.status === 202) { const f = await followJob(id); ok = f.ok; body = f.body; }
    // an app the herd runs on another office (DGO-579) is said in the office's words, with where it runs
    const herd = e && e.status === 409 && body && body.herd;
    st.results[id] = ok ? { st: "ok", text: T("הותקן", "installed") }
      : herd ? { st: "bad", herd: true, text: T(`בעדר הוא רץ ב-${herd.label || herd.home} ומגיע לכאן דרך הקישור — עותק שני מפעילים ממסך היישומים`, `It runs in the herd at ${herd.label || herd.home} and is reached here through the link — a second copy is switched on from the applications screen`) }
      : { st: "bad", text: (body && body.error) || binaSaid(e ? e.status : 0) };
    render();
  }
  st.installing = false; st.done = true; render();
}

// ── the two buttons ──────────────────────────────────────────────────────────────────────────────
$("#next").onclick = () => {
  if (st.step === S_TERMS && !st.terms) return;
  if (st.step === S_APPS) { install(); return; }
  if (st.step === S_INSTALL) {
    if (st.done) {
      // an office that installed the world opens by it: out of the sky, to one's own desk, and on into this console (DGO-4671)
      if (st.results.skycity?.st === "ok") { location.replace("/start"); return; }
      // The shell is served at "/" now that the record carries installed_at — but from "/" a change
      // of hash alone is NOT a navigation (measured 2026-10-09: the wizard simply stayed), so the
      // page is reloaded with the hash set: the shell opens on the apps screen.
      location.hash = "#/m/apps"; location.reload(); return;
    }
    if (st.error) { install(); return; }
    return;
  }
  st.step += 1; render();
  if (st.step === S_PEOPLE && !st.people && !st.peopleError) loadPeople();
  if (st.step === S_APPS && !st.apps && !st.appsError) loadApps();
};
$("#back").onclick = () => { if (st.step > 0 && !st.installing) { st.step -= 1; render(); } };

// ── an address that names an app ─────────────────────────────────────────────────────────────────
// «A deep link into an app is served as asked» (app.py's spa()), and `/#/m/<id>` is one — but the part after the `#`
// never reaches the server, so on a fresh office it met the wizard: the phone's own «הרחבת לשכה» button opened «ברוכים
// הבאים» in place of the pairing screen, and a phone could not join the herd before it was set up as an office of its
// own (measured 2026-12-23 on the phone's core, DGO-4040). An app this office already runs is therefore opened in the
// shell, at a path of the shell — `/` is the wizard's. An id nobody runs, or a list that does not come, stays here.
async function namedApp(hash) {
  const id = (String(hash || "").match(/^#\/m\/([a-z0-9][a-z0-9.-]*)/) || [])[1];   // a linked office's app: <alias>.<office>
  if (!id) return "";
  const d = await fetch("/api/modules").then(r => (r.ok ? r.json() : null)).catch(() => null);
  return ((d && d.modules) || []).some(m => m.id === id) ? "/open" + hash : "";
}

async function start() {
  const to = await namedApp(location.hash);
  if (to) location.replace(to); else render();
}
// …and an address that changes under an open wizard is a hash change, not a load: the phone's window is one, and its
// button lands here with the wizard already drawn. An install under way is not left.
addEventListener("hashchange", () => { if (!st.installing && !st.done) start(); });
start();
