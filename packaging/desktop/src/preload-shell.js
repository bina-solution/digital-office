// The bridge of the app's OWN screens (ui/welcome.html, ui/rail.html, ui/strip.html — local files): what they may ask the main
// process. The office's pages never get this one; theirs is preload-office.js.
'use strict';
const { contextBridge, ipcRenderer } = require('electron');

const hello = ipcRenderer.sendSync('dgo:hello');
const EVENTS = new Set(['offices', 'local-state', 'local-line', 'local-usage']);

// THE WINDOW'S BUTTONS over the top of every one of these screens (DGO-3600): their height (--caption-h, 0 in full
// screen), and on a Mac, where the system's lights stand at the LEADING side — the rail's and the welcome's brand
// column's side, which a view's own env(titlebar-area-*) cannot say when the lights cover all of its width — a mark the
// CSS keeps that band clear by (html[data-lights="lead"], ui/shell.css)
let captionH = hello.caption || 0;
function showCaption() {
  const root = document.documentElement;
  if (!root) return;
  root.style.setProperty('--caption-h', `${captionH}px`);
  if (hello.platform === 'darwin' && captionH) root.dataset.lights = 'lead'; else delete root.dataset.lights;
}
window.addEventListener('DOMContentLoaded', showCaption);
ipcRenderer.on('dgo:caption', (_e, h) => { captionH = Number(h) || 0; showCaption(); });

contextBridge.exposeInMainWorld('dgo', {
  locale: hello.locale,
  version: hello.version,
  platform: hello.platform,
  offices: () => ipcRenderer.invoke('dgo:offices'),
  probe: (address) => ipcRenderer.invoke('dgo:probe', String(address || '')),
  connect: (origin) => ipcRenderer.invoke('dgo:connect', String(origin)),
  open: (origin) => ipcRenderer.invoke('dgo:open', String(origin)),
  addOffice: () => ipcRenderer.invoke('dgo:add'),
  back: () => ipcRenderer.invoke('dgo:back'),
  retry: () => ipcRenderer.invoke('dgo:retry'),              // the office on screen did not answer: asked again
  home: () => ipcRenderer.invoke('dgo:home'),                // the office on screen, back at its console (DGO-3149)
  local: {
    status: () => ipcRenderer.invoke('dgo:local-status'),
    start: () => ipcRenderer.invoke('dgo:local-start'),
    install: () => ipcRenderer.invoke('dgo:local-install'),
    open: () => ipcRenderer.invoke('dgo:local-open'),        // this computer's office, at its first-admin page if any
    openFolder: () => ipcRenderer.invoke('dgo:local-open-folder'),   // the office's own folder, in the file manager
    usage: () => ipcRenderer.invoke('dgo:local-usage'),      // what the office here uses, as last measured (ui/usage.html)
    measure: () => ipcRenderer.invoke('dgo:local-measure'),  // …measured now: the office's own account, up to a minute
  },
  on: (event, cb) => {
    if (EVENTS.has(event)) ipcRenderer.on(`dgo:${event}`, (_e, data) => cb(data));
  },
});
