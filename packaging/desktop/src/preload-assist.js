// The bridge the bar's page gets when a computer's shortcut opened it (assist.js, DGO-4438) — the words the phone's sheet
// gives it (AssistActivity `DgoAssist`), and nothing else. `desktop`: no phone stands under this bar.
'use strict';
const { contextBridge, ipcRenderer } = require('electron');

const say = (verb) => (value) => ipcRenderer.send('assist:said', verb, String(value === undefined ? '' : value).slice(0, 400));
contextBridge.exposeInMainWorld('DgoAssist', {
  desktop: true, wake: () => false, ready: say('ready'), haptic: () => {}, full: say('full'), away: say('away'), close: say('close'),
});
