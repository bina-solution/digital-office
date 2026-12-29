// Azaria at a press, on a computer (DGO-4438): one shortcut anywhere in the system opens his bar over whatever is on the
// screen, listening, and it goes when he is done. The computer's counterpart of the phone's sheet (packaging/android
// AssistActivity): the same page of the office, `?assist=1`, in the office's own session — so nothing here signs in,
// hears or answers; this is the window and the key.
'use strict';
const { isBar } = require('./offices');

// macOS: ⌥Space, where assistants live there. Windows and Linux: Alt+Space is the window's own menu, so Ctrl+Shift+Space.
const KEY = { darwin: 'Alt+Space' };
const keyFor = (platform) => KEY[platform] || 'Control+Shift+Space';
const WIDE = 640, TALL = 620, FROM_EDGE = 12;

/** Where the bar stands: the foot of the screen the pointer is on, in its middle, clear of the taskbar and the dock. */
function placeOn(area) {
  const width = Math.min(WIDE, area.width), height = Math.min(TALL, area.height);
  return { x: Math.round(area.x + (area.width - width) / 2), y: Math.round(area.y + area.height - height - FROM_EDGE), width, height };
}

/**
 * @param make     (bounds, origin) → the window, made and not shown (main.js: hardened as every office view is)
 * @param office   () → the origin of the office on screen, or null
 * @param area     () → the work area of the screen the pointer is on
 * @param full     (path) → the app's own window, on that screen of the office ('' = as it is)
 */
function createAssist({ make, office, area, full, note = () => {} }) {
  let win = null, of = null, leaving = false;
  const alive = () => win && !win.isDestroyed();
  const drop = () => { const w = win; win = null; of = null; if (w && !w.isDestroyed()) w.destroy(); };
  const hide = () => { if (alive() && win.isVisible()) win.hide(); };
  const run = (js) => (alive() ? win.webContents.executeJavaScript(js, true).catch(() => null) : Promise.resolve(null));

  function press() {
    const origin = office();
    if (!origin) return full('');
    if (alive() && of !== origin) drop();                          // another office is on screen now: its own Azaria answers
    if (alive()) {
      leaving = false;
      win.setBounds(placeOn(area()));
      // pressed again while it is open: put away, as every assistant of a computer
      if (win.isVisible() && win.isFocused()) return away();
      win.show(); win.focus();
      return run('!!window.BinaAssist && (BinaAssist.press(), true)').then((ok) => { if (!ok) { drop(); full(''); } });
    }
    const w = win = make(placeOn(area()), origin);
    of = origin; leaving = false;
    const wc = w.webContents;
    // no page to stand in the bar — signed out, or no office: his own window says why, in full
    const instead = (why) => { if (win !== w) return; note('[assist]', why); drop(); full(''); };
    wc.on('did-navigate', (_e, url, status) => { if (!isBar(url, origin) || status >= 400) instead(`no bar: ${status}`); });
    wc.on('did-fail-load', (_e, code, _t, _u, main) => { if (main && code !== -3) instead(`did not load: ${code}`); });
    wc.on('render-process-gone', () => instead('its page died'));
    w.on('blur', away);
    w.on('closed', () => { if (win === w) { win = null; of = null; } });
    wc.loadURL(`${origin}/?assist=1`).catch(() => {});
  }
  // he went to another window: the bar closes, and its page says when what he said is in (`close`)
  function away() {
    if (!alive() || !win.isVisible() || leaving) return;
    leaving = true;
    hide();
    run('!!window.BinaBubble && (BinaBubble.close(), true)');
  }
  // what the page says through `DgoAssist` (preload-assist.js), and only the page of this window
  function said(sender, verb, value) {
    if (!alive() || sender !== win.webContents) return;
    if (verb === 'ready') { if (!leaving) { win.show(); win.focus(); } }
    else if (verb === 'full') { hide(); full(/^#\/[\w./?=&%-]{0,300}$/.test(value) ? value : ''); }
    else if (verb === 'away' || verb === 'close') { leaving = false; hide(); }
  }
  return { press, said, drop, of: () => of };
}

module.exports = { createAssist, placeOn, keyFor };
