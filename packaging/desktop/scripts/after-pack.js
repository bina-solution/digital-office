// electron-builder's afterPack hook (electron-builder.yml `afterPack`), run before the app is signed: what Electron's
// own Info.plist brings and this app must not carry comes out (DGO-2520, 2026-11-25).
//
// - NSAppTransportSecurity.NSAllowsArbitraryLoads: switches macOS's own https rule off for the whole app. Chromium's
//   network stack does not read it, so nothing of ours needs it; the localhost exceptions Electron writes beside it stay.
//
// The Bluetooth reasons (NSBluetooth*) stay although no page uses Web Bluetooth (main.js turns the API off): a reason
// grants nothing by itself, but without one macOS ends the app on the first touch of Bluetooth instead of asking —
// and a Chromium feature other than Web Bluetooth (a phone used as a security key at a sign-in) may touch it.
'use strict';
const { execFileSync } = require('node:child_process');
const path = require('node:path');

const DROP = ['NSAppTransportSecurity.NSAllowsArbitraryLoads'];

exports.default = async function afterPack(context) {
  if (context.electronPlatformName !== 'darwin') return;
  const plist = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`, 'Contents', 'Info.plist');
  for (const key of DROP) {
    try {
      execFileSync('plutil', ['-remove', key, plist], { stdio: 'ignore' });
    } catch { /* not there in this Electron: nothing to take out */ }
  }
};
