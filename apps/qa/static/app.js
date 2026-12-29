/* app.js — the screen of «אבטחת איכות» (DGO-4197). It draws what the engine measured (api/state) and asks for runs; it
   decides nothing about a check. Every screen is an address: apps · screens · app/<id> · check/<id> · screen/<id>. */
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
(function () {
  'use strict';
  const ROOT = window.QA_ROOT || '/';
  const $ = (s) => document.querySelector(s);
  const L = (he, en) => (window.BinaLang ? window.BinaLang.pick(he, en) : he);
  const en = () => !!(window.BinaLang && window.BinaLang.lang === 'en');
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const MY = { fwd: '<path d="m14 6-6 6 6 6"/>', ret: '<path d="m10 6 6 6-6 6"/>', play: '<path d="M8 5v14l11-7z"/>', stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    ok: '<path d="m5 12.5 4.5 4.5L19 7"/>', bad: '<path d="M6 6l12 12M18 6 6 18"/>', none: '<path d="M7 12h10"/>',
    eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>' };
  const ic = (n) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${MY[n] || BINA_ICONS[n] || BINA_ICONS.app}</svg>`;
  const WORD = () => ({ ok: L('עבר', 'Passed'), bad: L('נכשל', 'Failed'), none: L('לא רץ כאן', 'Could not run here'), new: L('עוד לא רץ', 'Not run yet'), run: L('רץ עכשיו', 'Running now') });
  const KIND = () => ({ code: L('קוד', 'Code'), screen: L('מסכים', 'Screens'), flow: L('תהליכים מקצה לקצה', 'End-to-end flows'), rule: L('תקן הלשכה', "The DGO's rules") });
  const mark = (v) => `<span class="m ${v}" role="img" aria-label="${WORD()[v]}" title="${WORD()[v]}">${MY[v] ? ic(v) : ''}</span>`;
  const n = (x) => `<span class="num">${Number(x || 0).toLocaleString('en')}</span>`;
  const st = { doc: null, at: null, tab: 'state', page: null, chip: 'all', shown: 'all', size: 'phone', x: 50, q: '', open: {}, trouble: '' };

  // ── where we are
  const here = () => {
    const rest = decodeURIComponent(location.pathname).slice(ROOT.length), [k, ...id] = rest.split('/');
    st.page = ['app', 'check', 'screen'].includes(k) && id.length ? [k, id.join('/')] : null;
    if (k === 'apps') st.tab = 'apps'; else if (k === 'screens' || k === 'screen') st.tab = 'screens'; else if (!rest) st.tab = 'state';
  };
  const go = (path) => { history.pushState(null, '', ROOT + path.split('/').map(encodeURIComponent).join('/')); here(); draw(true); };

  // ── what the engine says
  const apps = () => (st.doc && st.doc.apps) || [];
  const appOf = (id) => apps().find((a) => a.id === id);
  const checkOf = (id) => { for (const a of apps()) { const c = a.checks.find((x) => x.id === id); if (c) return [a, c]; } return [null, null]; };
  const name = (a) => (en() ? a.en : a.he) || a.id;
  const running = () => (st.doc && st.doc.run) || null;
  const v = (c) => (running() && running().now === c.id ? 'run' : c.v);
  const says = (c) => { const own = en() ? c.en || c.he : c.he; return own ? `<b>${esc(own)}</b>` : `<b dir="ltr">${esc(c.file.split('/').pop())}</b>${c.en ? `<small dir="auto">${esc(c.en)}</small>` : ''}`; };
  const worst = (a) => (a.checks.some((c) => v(c) === 'run') ? 'run' : a.checks.some((c) => c.v === 'bad') || a.wrong.length ? 'bad' : !a.checks.length || a.checks.every((c) => c.v === 'new') ? 'new' : a.checks.every((c) => c.v === 'ok') ? 'ok' : a.checks.some((c) => c.v === 'ok') ? 'part' : 'none');
  const count = (a) => (worst(a) === 'part' ? `${L('עברו', 'Passed')} ${n(a.checks.filter((c) => c.v === 'ok').length)} ${L('מתוך', 'of')} ${n(a.checks.length)}` : a.checks.length === 0 ? L('אין בדיקות', 'No checks') : a.checks.length === 1 ? L('בדיקה אחת', 'One check') : `${n(a.checks.length)} ${a.id === 'rules' ? L('כללים שחלים על כל היישומים', 'rules every app is held to') : L('בדיקות', 'checks')}`);
  const OLD = () => L('השתנה מאז', 'Changed since');
  const ago = (iso) => {
    const m = Math.max(0, Math.round((Date.now() - new Date(iso)) / 6e4)), f = new Intl.RelativeTimeFormat(en() ? 'en' : 'he', { numeric: 'auto' });
    return m < 60 ? f.format(-m, 'minute') : m < 2880 ? f.format(-Math.round(m / 60), 'hour') : f.format(-Math.round(m / 1440), 'day');
  };
  const secs = (s) => (s == null ? '' : s < 60 ? `${n(Math.max(1, Math.round(s)))} ${L('שניות', 'seconds')}` : `${n(Math.round(s / 60))} ${L('דקות', 'minutes')}`);
  const appRow = (a) => `<button class="row" data-go="app/${esc(a.id)}"${st.page && st.page[0] === 'app' && st.page[1] === a.id ? ' aria-current="true"' : ''}><span class="tile">${ic(a.icon)}</span><span class="t"><b>${esc(name(a))}</b><small>${count(a)}${a.checks.some((c) => c.old) ? ` · ${OLD()}` : ''}</small></span>${mark(worst(a) === 'part' ? 'new' : worst(a))}</button>`;
  const to = (c) => `${c.shot ? 'screen' : 'check'}/${esc(c.id)}`;
  const checkRow = (c) => `<button class="row chk" data-go="${to(c)}">${mark(v(c))}<span class="t">${says(c)}${c.old ? `<small>${OLD()}</small>` : ''}</span><span class="fwd turn">${ic('fwd')}</span></button>`;

  // ── the places
  const VIEW = {
    state() {
      const t = st.doc.total, r = running(), all = t.ok + t.bad + t.none + t.new, wait = r ? r.total - r.done : 0;
      const bad = apps().flatMap((a) => a.checks.filter((c) => c.v === 'bad').map((c) => [a, c])), wrong = apps().filter((a) => a.wrong.length);
      const head = r ? `${r.total === 1 ? L('בודק', 'Checking') : `${L('בודק, נשארו', 'Checking,')} ${n(wait)}${en() ? ' left' : ''}`}` : t.bad ? (t.bad === 1 ? L('דבר אחד לתקן', 'One thing to fix') : `${n(t.bad)} ${L('דברים לתקן', 'things to fix')}`) : t.ok ? L('מה שרץ תקין', 'What ran is well') : L('עוד לא רצה בדיקה', 'No check has run yet');
      return `<div class="top"><h1>${L('אבטחת איכות', 'Quality')}</h1></div>
      <section class="card big"><div class="v">${mark(r ? 'run' : t.bad ? 'bad' : t.ok ? 'ok' : 'new')}<div><b>${head}</b><small>${r ? L('אפשר לסגור, זה ממשיך לרוץ', 'You can close this, it goes on') : st.doc.last ? `${L('הבדיקה האחרונה', 'The last check')} ${ago(st.doc.last)}` : `${n(all)} ${L('בדיקות מחכות', 'checks waiting')}`}</small></div></div>
      <div class="bar" role="img" aria-label="${L('מצב הבדיקות', 'The state of the checks')}">${['ok', 'bad', 'none'].filter((k) => t[k]).map((k) => `<i class="${k}" style="flex:${Math.max(t[k], all * 0.012)}"></i>`).join('')}${t.new ? `<i style="flex:${t.new}"></i>` : ''}</div>
      <div class="leg">${[['ok', L('עברו', 'passed')], ['bad', L('נכשלו', 'failed')], ['none', L('לא רצות כאן', 'cannot run here')], ['new', L('עוד לא רצו', 'not run yet')]].filter(([k]) => t[k]).map(([k, w]) => `<span><i class="${k}"></i><b>${n(t[k])}</b> ${w}</span>`).join('')}</div>
      <div class="btns">${r ? `<button class="b" data-stop>${ic('stop')}${L('לעצור', 'Stop')}</button>` : `<button class="b p" data-which="changed"${t.due ? '' : ' disabled'}>${ic('play')}${t.due ? `<span>${L('מה שהשתנה', 'What changed')} (${n(t.due)})</span>` : L('שום דבר לא השתנה', 'Nothing changed')}</button><button class="b" data-which="all">${L('הכל', 'Everything')}</button>`}</div></section>
      ${bad.length || wrong.length ? `<h2>${L('לתקן', 'To fix')}</h2><div class="card">${wrong.map((a) => `<button class="row" data-go="app/${esc(a.id)}"><span class="tile">${ic(a.icon)}</span><span class="t"><b>${L('הצהרת הבדיקות של היישום לא נקראת', "The app's list of checks cannot be read")}</b><small>${esc(name(a))}</small></span>${mark('bad')}</button>`).join('')}${bad.slice(0, st.open.bad ? 999 : 8).map(([a, c]) => `<button class="row" data-go="${to(c)}"><span class="tile">${ic(a.icon)}</span><span class="t">${says(c)}<small>${esc(name(a))}${c.kind === 'rule' ? '' : ` · ${KIND()[c.kind]}`}</small></span>${mark(v(c))}</button>`).join('')}${bad.length > 8 && !st.open.bad ? `<button class="row" data-more="bad"><span class="t"><b>${L('עוד', 'More')} ${n(bad.length - 8)}</b></span></button>` : ''}</div>` : ''}
      <h2>${L('ליבת הלשכה', "The DGO's core")}</h2><div class="card">${apps().filter((a) => a.core).map(appRow).join('')}</div>
      <h2>${L('רץ לבד בלשכה הזאת', 'Runs by itself here')}</h2><div class="card">${[['each', L('אחרי כל שינוי', 'After every change'), L('רק מה שהשתנה', 'Only what changed')], ['night', L('כל לילה', 'Every night'), L('הסט המלא', 'The full set')]].map(([k, t1, t2]) => `<button class="row" role="switch" aria-checked="${!!st.doc.auto[k]}" data-auto="${k}"><span class="t"><b>${t1}</b><small>${t2}</small></span><span class="sw"></span></button>`).join('')}</div>`;
    },
    apps() {
      const q = st.q.toLowerCase(), l = apps().filter((a) => !a.core && (!q || `${a.he} ${a.en} ${a.id}`.toLowerCase().includes(q)) && (st.chip === 'all' || (st.chip === 'bad' ? worst(a) === 'bad' : !a.checks.length)));
      return `<div class="top"><h1>${L('יישומים', 'Apps')}</h1></div><label class="find">${ic('search')}<input id="q" type="search" placeholder="${L('חיפוש יישום', 'Find an app')}" aria-label="${L('חיפוש יישום', 'Find an app')}" value="${esc(st.q)}"></label>
      <div class="chips">${[['all', L('הכל', 'All')], ['bad', L('נכשלו', 'Failed')], ['no', L('בלי בדיקות', 'No checks')]].map(([k, t]) => `<button class="chip" data-chip="${k}" aria-pressed="${st.chip === k}">${t}</button>`).join('')}</div>
      ${l.length ? `<div class="card">${l.map(appRow).join('')}</div>` : `<p class="note">${L('אין יישומים כאלה.', 'No such apps.')}</p>`}`;
    } };
  // a screen: its picture as it was last shot, held to the last one a person said is right
  const screens = () => apps().flatMap((a) => a.checks.filter((c) => c.tile).map((c) => [a, c]));
  const when = (c, size) => (c.shot && c.shot.when[size]) || '';     // '' = there is no picture of it in this size
  const shot = (c, size, base) => `${ROOT}shots/${encodeURIComponent(c.tile)}/${size}${base ? '.base' : ''}.jpg?${encodeURIComponent(when(c, size))}`;
  const title = ([a, c]) => (a.checks.filter((x) => x.tile)[0] === c ? name(a) : (/«(.+?)»/.exec(c.he) || [])[1] || name(a));
  const eye = (c) => (v(c) === 'run' ? 'run' : c.v === 'bad' || c.v === 'none' ? c.v : c.moved ? 'eye' : c.shot ? 'ok' : 'new');
  const seen = (c) => (eye(c) === 'eye' ? `<span class="m eye" role="img" aria-label="${L('השתנה', 'Changed')}" title="${L('השתנה', 'Changed')}">${ic('eye')}</span>` : mark(eye(c)));
  VIEW.screens = () => {
    const all = screens(), taken = all.filter(([, c]) => c.shot), r = running(), rank = ([, c]) => ({ bad: 0, eye: 1 })[eye(c)] ?? 2;
    const l = taken.filter(([, c]) => st.shown === 'all' || eye(c) === st.shown).sort((x, y) => rank(x) - rank(y) || Math.max(y[1].shot.phone, y[1].shot.desktop) - Math.max(x[1].shot.phone, x[1].shot.desktop));
    return `<div class="top"><h1>${L('מסכים', 'Screens')}</h1></div>
    <p class="note first">${taken.length ? `${L('צולמו', 'Shot:')} ${n(taken.length)} ${L('מתוך', 'of')} ${n(all.length)}. ${L('מסך מסומן כשהיישום עודכן והוא נראה אחרת.', 'A screen is marked when its app was updated and it looks different.')}` : L('כל מסך של הלשכה מצולם בטלפון ובמחשב, ומסומן כשהיישום עודכן והוא נראה אחרת. עוד לא צולם אף אחד.', 'Every screen of the DGO is shot on a phone and on a desktop, and marked when its app was updated and it looks different. None was shot yet.')}</p>
    <div class="btns first"><button class="b p" data-which="screens"${r || !all.length ? ' disabled' : ''}>${ic('camera')}${taken.length ? L('לצלם שוב', 'Shoot again') : `${L('לצלם', 'Shoot')} ${n(all.length)} ${L('מסכים', 'screens')}`}</button></div>
    ${taken.length ? `<div class="chips">${[['all', L('הכל', 'All')], ['eye', L('השתנו', 'Changed')], ['bad', L('נכשלו', 'Failed')]].map(([k, t]) => `<button class="chip" data-shown="${k}" aria-pressed="${st.shown === k}">${t}${k === 'eye' && st.doc.total.moved ? ` (${n(st.doc.total.moved)})` : ''}</button>`).join('')}</div>` : ''}
    ${l.length ? `<div class="scr">${l.map((x) => `<button data-go="screen/${esc(x[1].id)}"${st.page && st.page[1] === x[1].id ? ' aria-current="true"' : ''}><span class="ph">${when(x[1], 'phone') ? `<img loading="lazy" alt="" src="${shot(x[1], 'phone')}">` : ''}${seen(x[1])}</span>${esc(title(x))}</button>`).join('')}</div>` : taken.length ? `<p class="note">${L('אין מסכים כאלה.', 'No such screens.')}</p>` : ''}`;
  };
  function screenPage(id) {
    const [a, c] = checkOf(id); if (!c || !c.tile) return gone();
    const r = running(), has = when(c, st.size), both = has && c.shot[st.size] > 0, w = eye(c), judge = w === 'eye' || (c.shot && c.shot.raw && w === 'bad');
    return `<div class="top">${back('screens')}<h1>${esc(title([a, c]))}</h1></div>
    ${c.v === 'bad' || c.v === 'none' ? `<p class="warn">${WORD()[c.v]}: <span class="raw">${esc(c.said)}</span></p>` : ''}
    ${c.shot ? `<div class="chips">${[['phone', L('טלפון', 'Phone')], ['desktop', L('מחשב', 'Desktop')]].map(([k, t]) => `<button class="chip" data-size="${k}" aria-pressed="${st.size === k}">${t}</button>`).join('')}</div>
    ${both ? `<div class="cmp ${st.size}" id="cmp" style="--x:${st.x}%"><img alt="${L('הצילום הקודם', 'The picture before')}" src="${shot(c, st.size, true)}"><img class="nw" alt="${L('הצילום החדש', 'The new picture')}" src="${shot(c, st.size)}"><em class="o">${L('קודם', 'Before')}</em><em class="n">${L('עכשיו', 'Now')}</em><span class="ln"></span></div>` : has ? `<div class="cmp ${st.size}"><img alt="${esc(title([a, c]))}" src="${shot(c, st.size)}"></div>` : `<p class="note mid">${L('אין צילום של המסך הזה בגודל הזה.', 'There is no picture of this screen in this size.')}</p>`}
    <p class="note mid">${w === 'eye' ? `${L('היישום עודכן, והמסך נראה אחרת. גוררים את הקו כדי להשוות.', 'The app was updated, and its screen looks different. Drag the line to compare.')} ` : ''}${has ? `${L('צולם', 'Shot')} ${ago(has)}` : ''}${c.s != null ? ` · ${secs(c.s)}` : ''}</p>` : ''}
    <div class="btns">${judge ? `<button class="b p" data-accept="${esc(c.id)}" data-at="${esc(c.shot.at)}">${ic('ok')}${L('זה נכון', 'This is right')}</button>` : ''}<button class="b${judge ? '' : ' p'}" data-what="${esc(c.id)}"${r ? ' disabled' : ''}>${ic('camera')}${c.shot ? L('לצלם שוב', 'Shoot again') : L('לצלם', 'Shoot')}</button></div>`;
  }
  const back = (to) => `<button class="ib turn back" data-go="${to}" title="${L('חזרה', 'Back')}" aria-label="${L('חזרה', 'Back')}">${ic('ret')}</button>`;
  function page() {
    const [k, id] = st.page, r = running();
    if (k === 'screen') return screenPage(id);
    if (k === 'app') {
      const a = appOf(id); if (!a) return gone();
      const w = worst(a), cut = 40;
      return `<div class="top">${back(a.core ? '' : 'apps')}<h1>${esc(name(a))}</h1></div>
      <section class="card big"><div class="v"><span class="tile">${ic(a.icon)}</span><div><b>${({ ok: a.checks.some((c) => c.old) ? L('היה תקין', 'It was well') : L('הכל תקין', 'All is well'), part: L('מה שרץ תקין', 'What ran is well'), bad: L('יש מה לתקן', 'Something to fix'), run: L('רץ עכשיו', 'Running now'), none: L('לא רץ כאן', 'Could not run here'), new: a.checks.length ? L('עוד לא רץ', 'Not run yet') : L('עוד אין בדיקות', 'No checks yet') })[w]}</b><small>${count(a)}${a.checks.some((c) => c.old) ? ` · ${OLD()}` : ''}</small></div></div>${a.checks.length ? `<div class="btns"><button class="b p" data-what="${esc(a.id)}"${r ? ' disabled' : ''}>${ic('play')}${L('להריץ את הבדיקות', 'Run the checks')}</button></div>` : ''}</section>
      ${a.wrong.map((x) => `<p class="warn">${L('שורה בהצהרה שלא נקראת', 'A line of the list that cannot be read')}: <span class="raw">${esc(x)}</span></p>`).join('')}
      ${['screen', 'flow', 'code', 'rule'].map((g) => { const l = a.checks.filter((c) => c.kind === g), all = st.open[id + g]; return l.length ? `<h2>${KIND()[g]}</h2><div class="card">${[...l].sort((x, y) => (y.v === 'bad') - (x.v === 'bad') || !!y.he - !!x.he).slice(0, all ? 9999 : cut).map(checkRow).join('')}${l.length > cut && !all ? `<button class="row" data-more="${esc(id + g)}"><span class="t"><b>${L('עוד', 'More')} ${n(l.length - cut)}</b></span></button>` : ''}</div>` : ''; }).join('')}
      <h2>${L('איפה הבדיקות נשמרות', 'Where the checks live')}</h2><div class="card home">${ic('folder')}<div><span class="raw">${esc(a.folder)}/${a.checks.some((c) => c.he && c.kind !== 'rule') ? 'qa/' : ''}</span>${a.core ? '' : `<p class="note">${L('בתיקייה של היישום עצמו: מתקינים אותו והבדיקות באות איתו, מסירים אותו והן הולכות איתו.', "In the app's own folder: its checks come with it, and leave with it.")}</p>`}</div></div>`;
    }
    const [a, c] = checkOf(id); if (!c) return gone();
    const w = v(c);
    return `<div class="top">${back(`app/${esc(a.id)}`)}<h1>${esc((en() ? c.en || c.he : c.he) || c.file.split('/').pop())}</h1></div>
    <section class="card big"><div class="v">${mark(w)}<div><b>${WORD()[w]}</b><small>${esc(name(a))} · ${KIND()[c.kind]}${c.s != null ? ` · ${secs(c.s)}` : ''}${c.at ? ` · ${ago(c.at)}` : ''}</small></div></div><div class="btns"><button class="b p" data-what="${esc(c.id)}"${r ? ' disabled' : ''}>${ic('play')}${c.v === 'new' ? L('להריץ', 'Run it') : L('להריץ שוב', 'Run it again')}</button></div></section>
    ${c.old ? `<p class="warn">${L('היישום השתנה מאז הריצה הזאת.', 'The app has changed since this run.')}</p>` : ''}
    ${c.said && (c.v !== 'ok' || /skipped/.test(c.said)) ? `<h2>${L('מה הבדיקה אמרה', 'What the check said')}</h2><div class="card said raw">${esc(c.said)}</div>` : ''}
    ${c.h ? `<h2>${L('הריצות האחרונות', 'The last runs')}</h2><div class="card hist">${[...c.h].reverse().map((x) => mark({ 1: 'ok', 0: 'bad', '-': 'none' }[x])).join('')}</div>` : ''}
    <h2>${L('הבדיקה עצמה', 'The check itself')}</h2><div class="card said"><div class="raw">${esc(c.file)}</div>${!c.he && c.en ? `<p class="note" dir="auto">${esc(c.en)}</p>` : ''}</div>`;
  }
  const gone = () => `<div class="top">${back('')}<h1>${L('אין כאן בדיקה כזאת', 'No such check here')}</h1></div>`;

  // ── drawing
  const wide = matchMedia('(min-width:860px)');
  let last = '';
  let held = false;                                  // a finger is on the comparing line: the page is not drawn anew under it
  function draw(moved) {
    if (moved) held = false;
    if (held) return;
    const w = wide.matches, was = [$('.pane.list'), $('.pane.page')].map((e) => (e ? e.scrollTop : 0));
    let html;
    if (!st.doc || !st.doc.apps) html = `<section class="pane list wide"><div class="top"><h1>${L('אבטחת איכות', 'Quality')}</h1></div><p class="note">${st.trouble || (st.doc ? L('סופר בפעם הראשונה את הבדיקות של הלשכה…', "Counting the DGO's checks for the first time…") : L('טוען…', 'Loading…'))}</p></section>`;
    else {
      const list = !st.page || w ? `<section class="pane list${w && !st.page ? ' wide' : ''}">${st.trouble ? `<p class="warn">${esc(st.trouble)}</p>` : ''}${VIEW[st.tab]()}</section>` : '';
      html = `${list}${st.page ? `<section class="pane page">${page()}</section>` : ''}<nav aria-label="${L('מקומות', 'Places')}">${[['state', '', L('מצב', 'State'), 'activity'], ['apps', 'apps', L('יישומים', 'Apps'), 'grid'], ['screens', 'screens', L('מסכים', 'Screens'), 'phone']].map(([k, to, t, g]) => `<button data-go="${to}"${st.tab === k ? ' aria-current="page"' : ''}>${ic(g)}${t}${k === 'state' && st.doc.total.bad ? `<u>${st.doc.total.bad}</u>` : ''}</button>`).join('')}</nav>`;
    }
    if (html === last && !moved) return;
    const typing = document.activeElement && document.activeElement.id === 'q';
    $('#app').innerHTML = last = html;
    const pane = $('.pane.page') || $('.pane.list');
    if (moved) { pane.classList.add('go'); if (w && $('.pane.list')) $('.pane.list').scrollTop = was[0]; }
    else [$('.pane.list'), $('.pane.page')].forEach((e, i) => { if (e) e.scrollTop = was[i]; });
    if (typing && $('#q')) { $('#q').focus(); $('#q').setSelectionRange(st.q.length, st.q.length); }
  }
  let tt;
  const tell = (t) => { const e = $('#tell'); e.textContent = t; e.hidden = false; clearTimeout(tt); tt = setTimeout(() => { e.hidden = true; }, 3500); };

  // ── reading and asking
  async function load() {
    try {
      const r = await fetch(`${ROOT}api/state`, st.at ? { headers: { 'If-None-Match': st.at } } : {}).catch(binaNoAnswer);
      if (r.status === 304) st.trouble = '';
      else if (r.ok) { st.at = r.headers.get('ETag'); st.doc = (await r.json()).data; st.trouble = ''; } else st.trouble = binaSaid(r.status);
    } catch (e) { st.trouble = binaSaid(200); }
    draw();
  }
  let timer;
  const soon = () => { clearTimeout(timer); timer = setTimeout(async () => { if (!document.hidden) await load(); soon(); }, st.doc && (st.doc.run || st.doc.asked) ? 1500 : 15000); };
  async function post(path, body) {
    const r = await fetch(`${ROOT}api/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Qa': '1' }, body: JSON.stringify(body || {}) }).catch(binaNoAnswer);
    const j = await r.json().catch(() => ({}));
    if (!r.ok) tell(j.error || binaSaid(r.status));
    await load(); soon();
    return r.ok;
  }
  document.addEventListener('click', async (e) => {
    const b = e.target.closest('button'); if (!b || b.disabled) return;
    const d = b.dataset;
    if ('go' in d) { st.x = 50; if (['', 'apps', 'screens'].includes(d.go)) st.tab = d.go || 'state'; go(d.go); }
    else if (d.chip) { st.chip = d.chip; draw(); }
    else if (d.shown) { st.shown = d.shown; draw(); }
    else if (d.size) { st.size = d.size; draw(); }
    else if (d.accept) {
      const bad = ((checkOf(d.accept)[1]) || {}).v === 'bad'; b.disabled = true;
      if (await post('accept', { what: d.accept, at: d.at })) { tell(L('הצילום החדש הוא מעכשיו הנכון', 'The new picture is the right one from now on')); if (bad) await post('run', { what: d.accept }); }
    }
    else if (d.more) { st.open[d.more] = true; draw(); }
    else if (d.auto) await post('auto', { [d.auto]: b.getAttribute('aria-checked') !== 'true' });
    else if ('stop' in d) { b.disabled = true; if (await post('stop')) tell(L('נעצר אחרי הבדיקה הנוכחית', 'It stops after this check')); }
    else if (d.what || d.which) { b.disabled = true; if (await post('run', d.what ? { what: d.what } : { which: d.which })) tell(L('הבדיקות מתחילות', 'The checks are starting')); }
  });
  document.addEventListener('pointerdown', (e) => {
    const c = e.target.closest('#cmp'); if (!c || e.button) return;
    const move = (ev) => { const r = c.getBoundingClientRect(); st.x = Math.round(Math.min(98, Math.max(2, ((ev.clientX - r.left) / r.width) * 100))); c.style.setProperty('--x', `${st.x}%`); };
    c.setPointerCapture(e.pointerId); held = true; move(e);
    c.onpointermove = move; c.onpointerup = c.onpointercancel = () => { c.onpointermove = null; held = false; draw(); };
  });
  document.addEventListener('input', (e) => { if (e.target.id === 'q') { st.q = e.target.value; draw(); } });
  addEventListener('popstate', () => { here(); draw(true); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
  wide.addEventListener('change', () => draw());
  here(); draw(); load().then(soon);
})();
