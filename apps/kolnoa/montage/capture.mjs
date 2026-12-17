// capture — a browser recording for a video (om.py capture <script.json> <out.mp4>).
// Not Playwright's own recordVideo (VP8 at a low bitrate, soft text): the page's frames are taken from the browser
// itself (CDP Page.startScreencast, JPEG q92) with their timestamps, and ffmpeg lays them on a constant 30 fps clock.
// Measured on Chrome Headless Shell (2026-11-30, DGO-2629): screencast frames are CSS-sized whatever the pixel ratio
// (a 540×960 page at ×2 gives 540×960 frames, rendered at ×2 and antialiased down), and they follow the WINDOW, which
// is therefore given the viewport's size. A scaled screenshot loop gave full-size frames but re-laid the page out
// under a drag (a press meant for the lock landed on another element), so it is not offered.
//
// The script (JSON):
//   { "viewport": {"width": 540, "height": 960}, "scale": 2, "mobile": true, "colorScheme": "light",
//     "locale": "he-IL", "device": "Pixel 7", "slow": 5, "touches": true,
//     "signin_file": "/work/…/link",   // optional: a one-time sign-in link, read, opened before the film, deleted
//     "resolve": "MAP *.localhost traefik-deployment",   // optional: Chromium's --host-resolver-rules — the office's
//                // own *.localhost console from inside the studio, whose browser takes them for itself (DGO-3352)
//     "steps": [ {"goto": "https://…"}, {"wait": 1200}, {"record": true}, {"click": "css or text=…"},
//                {"clickAt": [x, y]}, {"swipe": [x1, y1, x2, y2, ms]}, {"tap": [x, y]}, {"waitFor": "selector"},
//                {"press": "Escape"}, {"scroll": 400}, {"shot": "/work/…png"}, {"log": "<js expression>"},
//                {"eval": "<js>"} ] }
// Each option is explained where it is read. Coordinates and waits are CSS pixels and the page's milliseconds.
// Nothing before {"record": true} is in the film (a sign-in, a first load); without it, everything is.
// Microphone and camera are the browser's fake devices: nothing real is ever recorded.
import { chromium, devices } from "playwright";
import { readFileSync, rmSync, mkdirSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";

const [scriptPath, outPath] = process.argv.slice(2);
const s = JSON.parse(readFileSync(scriptPath, "utf8"));
const vp = s.viewport || { width: 540, height: 960 };
const scale = s.scale || 2;
// "slow": N — the page lives N times slower: its own clock (performance.now, Date.now, event times, rAF, timers —
// the Pixel demo's springs run on requestAnimationFrame and performance.now) and its CSS animations; every wait,
// swipe and timeout of the script is N times longer, and the film's clock N times faster. The screencast sends a
// frame per change at the machine's pace, so slowing the world is what makes a busy machine's film smooth.
const slow = Math.max(1, s.slow || 1);
const frames = [];
const tmp = join(dirname(outPath), `.frames-${process.pid}`);
let browser = null, recording = false, cdp = null, endT = 0;

async function fail(msg) {
  console.error(`[capture] ${msg}`);
  if (cdp && recording) await cdp.send("Page.stopScreencast").catch(() => {});
  recording = false;
  if (browser) await browser.close().catch(() => {});
  rmSync(tmp, { recursive: true, force: true });
  process.exit(1);
}

try {
  mkdirSync(tmp, { recursive: true });
  // "channel": "chromium" runs the full browser's new headless mode instead of Chrome Headless Shell
  browser = await chromium.launch({
    ...(s.channel ? { channel: s.channel } : {}),
    args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--disable-dev-shm-usage",
           `--window-size=${vp.width},${vp.height}`,   // the screencast is framed by the window (headless: 800×600)
           // "resolve": a *.localhost name is the browser's own loopback (Chromium never asks DNS for it), so the
           // office's console is reached only when the script maps it to the office's front door (DGO-3352)
           ...(typeof s.resolve === "string" && s.resolve.trim() ? [`--host-resolver-rules=${s.resolve.trim()}`] : [])],
  });
} catch (e) { await fail(`the browser did not start: ${e.message}`); }

// "device": "Pixel 7" lends that phone's user agent (a page that tells a phone from a computer by it — the office's
// Pixel demo draws a framed phone on a desktop page — sees a phone), while viewport and scale stay the script's
const ua = s.device && devices[s.device] ? devices[s.device].userAgent : undefined;
const context = await browser.newContext({
  ...(ua ? { userAgent: ua } : {}), screen: vp,
  viewport: vp, deviceScaleFactor: scale, isMobile: !!s.mobile, hasTouch: !!s.mobile,
  colorScheme: s.colorScheme || "light", locale: s.locale || "he-IL",
  permissions: ["microphone", "camera"], ignoreHTTPSErrors: !!s.insecure,
});
if (slow > 1) await context.addInitScript((k) => {
  const pn = performance.now.bind(performance), dn = Date.now, t0 = pn(), d0 = dn();
  const warp = (t) => t0 + (t - t0) / k;
  performance.now = () => warp(pn());
  Date.now = () => Math.floor(d0 + (dn() - d0) / k);   // whole milliseconds, as callers expect
  const ts = Object.getOwnPropertyDescriptor(Event.prototype, "timeStamp");   // an event's time, on the same clock
  if (ts && ts.get) Object.defineProperty(Event.prototype, "timeStamp", { configurable: true, get() { return warp(ts.get.call(this)); } });
  const raf = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = (cb) => raf(() => cb(performance.now()));
  const st = window.setTimeout.bind(window), si = window.setInterval.bind(window);
  const later = (ms) => Math.min(2147483647, (Number(ms) || 0) * k);
  window.setTimeout = (f, ms, ...a) => st(f, later(ms), ...a);
  window.setInterval = (f, ms, ...a) => si(f, later(ms), ...a);
}, slow);
// "touches": true, or {"fill": …, "ring": …} — a finger's mark in the film: a soft disc where a press is, following a
// swipe, gone on release. Its colours are the project's (it draws inside somebody else's page, where no token is);
// without them, the page's own system colours
if (s.touches) await context.addInitScript((t) => {
  addEventListener("DOMContentLoaded", () => {
    const d = document.createElement("div");
    d.style.cssText = "position:fixed;z-index:2147483647;width:44px;height:44px;margin:-22px 0 0 -22px;border-radius:50%;" +
      "opacity:0;pointer-events:none;transition:opacity .12s,transform .12s;transform:scale(.7)";
    d.style.background = t.fill || "Canvas";
    d.style.boxShadow = "0 0 0 3px " + (t.ring || "CanvasText");
    document.documentElement.appendChild(d);
    const at = (e) => { d.style.left = e.clientX + "px"; d.style.top = e.clientY + "px"; };
    addEventListener("pointerdown", (e) => { at(e); d.style.opacity = ".55"; d.style.transform = "scale(1)"; }, true);
    addEventListener("pointermove", at, true);
    addEventListener("pointerup", () => { d.style.opacity = "0"; d.style.transform = "scale(.7)"; }, true);
  });
}, typeof s.touches === "object" ? s.touches : {});
const page = await context.newPage();
const anim = await context.newCDPSession(page);
// the CSS half of slow motion, sent again after every navigation (a new document may start at the normal rate)
async function slowCss() {
  if (slow > 1) {
    await anim.send("Animation.enable").catch(() => {});
    await anim.send("Animation.setPlaybackRate", { playbackRate: 1 / slow }).catch(() => {});
  }
}
await slowCss();
const T = (ms) => ms * slow;   // a timeout in the page's time

if (s.signin_file) {
  let link = "";
  try {
    link = readFileSync(s.signin_file, "utf8").trim();
    rmSync(s.signin_file, { force: true });            // one use, then gone
    await page.goto(link, { waitUntil: "load", timeout: T(45000) });
    await slowCss();
    await page.waitForTimeout(T(1500));
  } catch (e) {
    // the link is a credential until it is used: its address is said, never its query (DGO-3352 — a refused sign-in
    // printed the whole one-time link, code and all, into the caller's output)
    // Every query in the first line goes, in whatever form the browser printed the URL (encoded, its host lowercased).
    let where = "the link";
    try { const u = new URL(link); where = `${u.protocol}//${u.host}${u.pathname}`; } catch { /* no link, or not a URL */ }
    await fail(`the sign-in failed at ${where}: ${String(e.message).split("\n")[0].replace(/\?[^\s"'<>]*/g, "?…")}`);
  }
}

async function startRecording() {
  if (recording) return;
  cdp = await context.newCDPSession(page);
  cdp.on("Page.screencastFrame", async ({ data, metadata, sessionId }) => {
    if (!recording) return;
    const f = join(tmp, `f${String(frames.length).padStart(5, "0")}.jpg`);
    try { writeFileSync(f, Buffer.from(data, "base64")); } catch { return; }
    frames.push({ f, t: metadata.timestamp ?? Date.now() / 1000 });   // CDP marks the timestamp optional
    await cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
  });
  await cdp.send("Page.startScreencast", {
    // whole pixels: CDP refuses a fractional size
    format: "jpeg", quality: 92, maxWidth: Math.round(vp.width * scale), maxHeight: Math.round(vp.height * scale),
    everyNthFrame: 1,
  });
  recording = true;
}

// {"swipe": [x1, y1, x2, y2, ms]}: a swipe as pointer events (what a phone screen's drag handlers listen to — the
// Pixel demo's lock, its edges, its sheets). Start it where the handler is: the demo's bottom edge is a zone of its own
async function swipe(x1, y1, x2, y2, ms = 350) {
  ms *= slow;
  const n = Math.max(6, Math.round(ms / 16));
  await page.mouse.move(x1, y1);
  await page.mouse.down();
  for (let i = 1; i <= n; i++) {
    const k = i / n, e = 1 - (1 - k) * (1 - k);   // ease-out, as a thumb moves
    await page.mouse.move(x1 + (x2 - x1) * e, y1 + (y2 - y1) * e);
    await page.waitForTimeout(ms / n);
  }
  await page.mouse.up();
}

try {
  const hasRecordStep = (s.steps || []).some((st) => st.record);
  if (!hasRecordStep) await startRecording();
  for (const st of s.steps || []) {
    const to = T(st.timeout || 15000);
    if (st.record) await startRecording();
    else if (st.goto) { await page.goto(st.goto, { waitUntil: "load", timeout: T(st.timeout || 45000) }); await slowCss(); }
    else if (st.wait) await page.waitForTimeout(T(st.wait));
    else if (st.waitFor) await page.waitForSelector(st.waitFor, { timeout: to });
    else if (st.click) await page.locator(st.click).first().click({ timeout: to });
    else if (st.tap) await page.touchscreen.tap(st.tap[0], st.tap[1]);
    else if (st.swipe) await swipe(...st.swipe);
    else if (st.clickAt) {   // a press held as long as a finger's, so the film sees it
      await page.mouse.move(st.clickAt[0], st.clickAt[1]);
      await page.mouse.down(); await page.waitForTimeout(T(120)); await page.mouse.up();
    }
    else if (st.press) await page.keyboard.press(st.press);
    else if (st.scroll) await page.mouse.wheel(0, st.scroll);
    else if (st.eval) await page.evaluate(st.eval);
    else if (st.shot) await page.screenshot({ path: st.shot });   // a still, to look at before filming
    else if (st.log) console.log(JSON.stringify(await page.evaluate(st.log)));   // what the page says, for the agent
  }
  endT = Date.now() / 1000;
  if (cdp) await cdp.send("Page.stopScreencast").catch(() => {});
  recording = false;
} catch (e) { await fail(`a step failed: ${e.message}`); }
await browser.close();

if (!frames.length) await fail("no frame was recorded");
// frames arrive only when the screen changes: each one is held until the next (the last until the end), in FILM time;
// six decimals, or a 60 fps screencast slowed ×5 (3.3 ms a frame) rounds every frame and the film drifts
const lines = ["ffconcat version 1.0"];
frames.forEach((fr, i) => {
  const next = i + 1 < frames.length ? frames[i + 1].t : Math.max(endT, fr.t + 0.5);
  lines.push(`file '${fr.f}'`, `duration ${Math.max(0.000001, (next - fr.t) / slow).toFixed(6)}`);
});
lines.push(`file '${frames[frames.length - 1].f}'`);
writeFileSync(join(tmp, "list.ffconcat"), lines.join("\n"));
try {
  execFileSync("ffmpeg", ["-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", join(tmp, "list.ffconcat"),
    "-vf", "fps=30,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p", "-c:v", "libx264", "-crf", "18",
    "-preset", "medium", "-movflags", "+faststart", outPath], { stdio: "inherit" });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
console.log(JSON.stringify({ frames: frames.length, seconds: +((endT - frames[0].t) / slow).toFixed(2), slow, out: outPath }));
