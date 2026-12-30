// film.mjs — what a page plays is played by the viewer's machine: moving, heard, and where the page's own player is.
//   node test/film.mjs                                  on Chromium (inside the app's image)
//   WEBKIT=<MiniBrowser> xvfb-run -a node test/film.mjs  on WebKit, the engine of every browser of an iPhone
// test/film.mp4: 12 s of ffmpeg's test picture (h264) and a tone of 440 Hz (aac), in pieces of a second; the player here gives it eight times over.
import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Reel } from "../film.mjs";
import { WebSocket } from "ws";
import { Engine } from "../engine.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url)), WEBKIT = process.env.WEBKIT || "", P = Number(process.env.AT) || 9840;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "dgof-")), FILM = fs.readFileSync(path.join(HERE, "film.mp4"));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let good = 0, bad = 0;
const ok = (name, yes, said = "") => { if (yes) good++; else bad++; console.log(`${process.uptime().toFixed(0).padStart(4)}s ${yes ? "ok  " : "FAIL"}  ${name}${yes ? "" : `   → ${typeof said === "string" ? said : JSON.stringify(said)}`}`); };
const until = async (fn, ms = 25000) => { let v; for (const end = Date.now() + ms; Date.now() < end; await wait(120)) { try { v = await fn(); } catch { v = undefined; } if (v) return v; } return v; };

// a player as sites make them: it takes the film in pieces and has a button of its own
const PIECES = `<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><title>סרט</title><h1 id="h">סרט בחתיכות</h1><button id="go" style="width:120px;height:44px">ניגון</button><button id="jump" style="width:120px;height:44px">קפיצה</button><br>
<video id="v" width="320" height="180" playsinline></video><p id="t"></p><script>const ms=new MediaSource();v.src=URL.createObjectURL(ms);
ms.onsourceopen=async()=>{const b=new Uint8Array(await(await fetch('/film.mp4')).arrayBuffer()),d=new DataView(b.buffer),cut=[0];for(let i=0;i<b.length;){const n=d.getUint32(i),k=String.fromCharCode(...b.subarray(i+4,i+8));if(k==='moof')cut.push(i);i+=n}cut.push(b.length);
const T='video/mp4; codecs="avc1.42c01e, mp4a.40.2"',s=ms.addSourceBuffer(T);for(let k=0;k<8;k++){s.timestampOffset=k*12;for(let i=0;i+1<cut.length;i++){s.appendBuffer(b.slice(cut[i],cut[i+1]));await new Promise(r=>s.addEventListener('updateend',r,{once:true}));if(!k&&i<3)await new Promise(r=>setTimeout(r,150))}}ms.endOfStream()};
go.onclick=()=>{if(v.paused)v.play();else v.pause();go.textContent=v.paused?'ניגון':'עצירה'};jump.onclick=()=>{v.currentTime=20};if(window.top!==window)setTimeout(function f(){if(v.currentTime<3)return setTimeout(f,300);v.src='/film.mp4?next';v.play()},300);setInterval(()=>{t.textContent=v.currentTime.toFixed(2)+(v.paused?' p':' r')},200)</script></html>`;
const WHOLE = `<!doctype html><html lang="he"><meta charset="utf-8"><title>קובץ</title><h1 id="h">קובץ</h1><video id="v" src="/kept.mp4" controls loop width="320" height="180"></video><button id="s" style="width:120px;height:44px">צליל</button><button id="n" style="width:120px;height:44px">הודעה</button><p id="t"></p>
<script>const a=new Audio('/kept.mp4?sound');s.onclick=()=>{a.play();s.textContent='מתנגן'};n.onclick=async()=>{a.pause();const o=new Audio(URL.createObjectURL(new Blob([await(await fetch('/kept.mp4')).arrayBuffer()],{type:'audio/mp4'})));o.play();window.o=o};setInterval(()=>{t.textContent=v.currentTime.toFixed(2)+(v.paused?' p':' r')},200)</script></html>`;
const asked = [];
const site = http.createServer((q, r) => {
  asked.push(`${q.url} ${q.headers.range || ""} ${q.headers.cookie || "no cookie"}`);
  const page = { "/": PIECES, "/whole": WHOLE, "/around": `<!doctype html><meta charset="utf-8"><title>סביב</title><h1 id="h">מסביב</h1><iframe id="f" src="http://localhost:${P + 4}/" width="360" height="340" allow="autoplay"></iframe>` }[q.url];
  if (page) { r.writeHead(200, { "content-type": "text/html; charset=utf-8", "set-cookie": "in=1; Path=/" }); return r.end(page); }
  if (!/^\/(film|kept)\.mp4/.test(q.url) || (q.url.startsWith("/kept") && !/in=1/.test(q.headers.cookie || ""))) { r.writeHead(404); return r.end(); }
  const m = /^bytes=(\d+)-(\d*)$/.exec(q.headers.range || ""), a = m ? +m[1] : 0, z = m && m[2] ? +m[2] : FILM.length - 1;
  r.writeHead(m ? 206 : 200, { "content-type": "video/mp4", "accept-ranges": "bytes", "content-length": z - a + 1, ...(m ? { "content-range": `bytes ${a}-${z}/${FILM.length}` } : {}) }); r.end(FILM.subarray(a, z + 1));
});
site.listen(P); const twin = http.createServer((q, r) => site.emit("request", q, r)).listen(P + 4);

const env = { ...process.env, PORT: String(P + 1), DATA: path.join(tmp, "data"), PROFILE: path.join(tmp, "p"), DGO_BROWSER_PEERS: "127.0.0.1", DGO_BROWSER_ALLOW: `127.0.0.1:${P},localhost:${P + 4}`, DGO_BROWSER_SOCKET: path.join(tmp, "s") };
fs.mkdirSync(env.DATA, { recursive: true });
const server = spawn(process.execPath, [path.join(HERE, "../server.mjs")], { env, stdio: ["ignore", "inherit", "inherit"] });

// ── the viewer's browser: one way to ask it and one to press, whichever it is ──
let js, tap, open, shut = async () => {};
async function chromium() {
  const e = new Engine({ profile: path.join(tmp, "v"), args: ["--autoplay-policy=document-user-activation-required"], log() {} }); await e.start();
  const { targetId } = await e.send("Target.createTarget", { url: "about:blank" }), { sessionId } = await e.send("Target.attachToTarget", { targetId, flatten: true });
  const c = (m, p) => e.send(m, p, sessionId); await c("Page.enable"); await c("Runtime.enable");
  e.on("event", (m, p) => { if (m === "Runtime.consoleAPICalled" && p.type === "warning") console.log("      the viewer:", p.args.map((a) => a.value || a.description).join(" ").slice(0, 300)); });
  open = (url) => c("Page.navigate", { url });
  js = async (body) => { const r = await c("Runtime.evaluate", { expression: `(()=>{${body}})()`, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description?.split("\n")[0]); return r.result.value; };
  tap = async (x, y) => { for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) await c("Input.dispatchMouseEvent", { type, x, y, button: type === "mouseMoved" ? "none" : "left", clickCount: 1 }); };
  shut = () => e.stop();
}
async function webkit() {
  const d = spawn("WebKitWebDriver", [`--port=${P + 2}`], { stdio: ["ignore", "ignore", "inherit"], env: { ...process.env, WEBKIT_DISABLE_COMPOSITING_MODE: "1", LIBGL_ALWAYS_SOFTWARE: "1" } });
  let sid = "";
  const wd = async (method, p, body) => { const r = await fetch(`http://127.0.0.1:${P + 2}${sid ? `/session/${sid}` : ""}${p}`, { method, signal: AbortSignal.timeout(45000), ...(body ? { body: JSON.stringify(body), headers: { "content-type": "application/json" } } : {}) }); const { value } = await r.json(); if (value && value.error) throw new Error(`${value.error}: ${value.message}`); return value; };
  const s = await until(() => wd("POST", "/session", { capabilities: { alwaysMatch: { pageLoadStrategy: "none", "webkitgtk:browserOptions": { binary: WEBKIT, args: ["--automation"] } } } }), 45000);
  sid = s.sessionId; console.log(`      ${s.capabilities.browserName} ${s.capabilities.browserVersion}`);
  open = (url) => wd("POST", "/url", { url }); js = (body) => wd("POST", "/execute/sync", { script: body, args: [] });
  tap = (x, y) => wd("POST", "/actions", { actions: [{ type: "pointer", id: "m", parameters: { pointerType: "mouse" }, actions: [{ type: "pointerMove", duration: 0, x, y }, { type: "pointerDown", button: 0 }, { type: "pause", duration: 60 }, { type: "pointerUp", button: 0 }] }] });
  shut = async () => { await wd("DELETE", "").catch(() => {}); d.kill(); };
}
const F = "document.querySelector('#page iframe').contentDocument";
const press = async (sel, fx = 0.5, fy = 0.5) => { const [x, y] = await js(`const f=document.querySelector('#page iframe').getBoundingClientRect(),b=${F}.querySelector('${sel}').getBoundingClientRect();return [Math.round(f.left+b.left+b.width*${fx}),Math.round(f.top+b.top+b.height*${fy})]`); await tap(x, y); };
// what a player here is doing; frames shown, and sound decoded, as far as this engine says
const film = (el = `${F}.querySelector('#v')`) => js(`const v=${el};if(!v)return null;const q=v.getVideoPlaybackQuality?v.getVideoPlaybackQuality():{};return {t:v.currentTime,paused:v.paused,muted:v.muted,ready:v.readyState,w:v.videoWidth,frames:q.totalVideoFrames||0,dropped:q.droppedVideoFrames||0,sound:v.webkitAudioDecodedByteCount||0,err:v.error&&v.error.message,src:v.currentSrc.slice(0,40)}`);
const there = async () => { const [, t, p] = /([\d.]+) (\w)/.exec(await js(`return ${F}.querySelector('#t').textContent`)) || []; return { t: Number(t), paused: p === "p" }; };
const go = (u) => js(`const i=document.getElementById('url');i.focus();i.value=${JSON.stringify(u)};document.getElementById('where').requestSubmit();i.blur();return 1`);
const shown = (h) => until(() => js(`return ${F}.querySelector('#h').textContent===${JSON.stringify(h)}`), 150000);

try {
  await until(async () => (await fetch(`http://127.0.0.1:${P + 1}/healthz`)).ok);
  await (WEBKIT ? webkit : chromium)();
  await open(`http://127.0.0.1:${P + 1}/?url=${encodeURIComponent(`http://127.0.0.1:${P}/`)}`);
  ok("a page with a player of its own is shown", await shown("סרט בחתיכות"));
  await wait(1000); ok("nothing is fetched for a film nobody began", (await film()).src === "", await film());
  await press("#go");
  ok("its button plays the film here", await until(async () => { const f = await film(); return f.t > 0.5 && !f.paused && f.w === 320; }), await film().catch((e) => e.message));
  // the pictures themselves are looked at, 40 times a second, and the different ones counted
  await js(`const v=${F}.querySelector('#v'),c=document.createElement('canvas');c.width=64;c.height=36;const g=c.getContext('2d',{willReadFrequently:true});window.SEEN=new Set();window.LOOKS=0;window.LOOK=setInterval(()=>{LOOKS++;g.drawImage(v,0,0,64,36);let h=0;for(const x of g.getImageData(0,0,64,36).data)h=(h*31+x)|0;SEEN.add(h)},25);return 1`);
  const a = await film(), at = Date.now(); await wait(4000); const b = await film(), pace = (b.t - a.t) / ((Date.now() - at) / 1000);
  const [seen, looks] = await js("clearInterval(LOOK);return [SEEN.size,LOOKS]"), each = seen / (b.t - a.t);
  // A browser that draws with no graphics card, on a busy machine, looks less often than the film changes; then most looks
  // must find another picture. The way it was, a photograph of the place each second, finds one in four.
  ok("…moving, not a picture now and then", pace > 0.6 && (each > 10 || seen > looks * 0.4), { pace, each, seen, looks, a, b });
  console.log(`      ${each.toFixed(1)} different pictures for each of its seconds (it was made of 25), of ${looks} looks`);
  if (!WEBKIT) ok("…and heard", b.sound > a.sound && !b.muted, b); else ok("…and not silenced", !b.muted, b);
  // up to 3 s behind it only walks faster, by 8 in 100: from there to within a second takes 25 s
  let near; ok("…where the page's own player is, within a second", await until(async () => { near = Math.abs((await film()).t - (await there()).t); return near < 1; }, 30000), near);
  // someone else comes to look: the page is built again here, and the film goes on in the same player
  const id = await js(`window.OLD=${F}.querySelector('#v');window.H=${F}.querySelector('#h');return new URL(performance.getEntriesByType('resource').map(e=>e.name).filter(n=>/m\\?t=/.test(n)).pop()).searchParams.get('t')`);
  const other = new WebSocket(`ws://127.0.0.1:${P + 1}/ws?tab=${id}&w=800&h=600&dpr=1&touch=0&can=${encodeURIComponent("mp4:avc1 mp4:aac")}`); await new Promise((y, n) => { other.onopen = y; other.onerror = n; });
  const built = await until(() => js(`const h=${F}.querySelector('#h');return h&&h!==H&&${F}.querySelector('#v')===OLD`)), t0 = (await film()).t;
  await until(async () => (await film()).t > t0 + 1.5, 10000); const on = await film();
  ok("someone else comes, and the film goes on in the same player", built && !on.paused && on.t > t0 + 1.5 && Math.abs(on.t - (await there()).t) < 2 && (await js(`return OLD.isConnected&&OLD===${F}.querySelector('#v')&&OLD.getAttribute('width')==='320'`)), { built, t0, on });
  other.close(); await wait(500);
  await press("#go");
  ok("stopped there is stopped here", await until(async () => (await film()).paused && (await there()).paused), await film());
  await press("#jump");
  ok("a jump there is a jump here", await until(async () => Math.abs((await film()).t - 20) < 0.4), await film());
  await js(`location.reload();return 1`).catch(() => {}); await wait(1500);
  ok("whoever comes in the middle is shown the film from there", await until(async () => { const f = await film(); return f.ready > 1 && Math.abs(f.t - 20) < 0.4; }, 40000), await film().catch((e) => e.message));

  await go(`http://127.0.0.1:${P}/whole`); await shown("קובץ");
  ok("a film with an address of its own waits for its button, and shows it", await until(async () => js(`return ${F}.querySelector('#v').hasAttribute('controls')`)));
  await press("#v"); await wait(300);
  const began = await until(async () => { const f = await film(); return f.t > 0.4 && !f.paused; }, 15000);
  ok("a press on the film begins it here and there", began && await until(async () => (await there()).t > 0.4), { here: await film(), there: await there() });
  ok("…fetched by its parts, with what the browser is signed in with", asked.some((x) => /^\/kept\.mp4 bytes=\d+-\S* in=1/.test(x)), asked.slice(-6));
  await js(`${F}.querySelector('#v').pause();return 1`);
  ok("this machine's own button stops the page's film too", await until(async () => (await there()).paused), await there());
  await press("#s");
  ok("a sound that is on no page is heard", await until(async () => js(`const a=document.querySelector('body>div>audio');return Boolean(a&&!a.paused&&a.currentTime>0.3)`)), await js(`return [...document.querySelectorAll('audio')].length`));

  await press("#n");
  const heard = "const a=[...document.querySelectorAll('body>div>audio')].filter(a=>!a.paused&&a.currentTime>0.3);";
  ok("a voice note the page holds whole is heard, and the sound before it is not", await until(async () => js(`${heard}return a.length===1&&/whole/.test(a[0].src)`)), await js("return [...document.querySelectorAll('audio')].map(a=>a.src.slice(-60)+a.paused+a.currentTime+(a.error&&a.error.message)).join()"));
  const first = await js("return document.getElementById('count').textContent"); await js("document.getElementById('tabs').click();return 1"); await wait(300);
  await js("[...document.querySelectorAll('#list button')].find(b=>/לשונית חדשה/.test(b.textContent+b.title)).click();return 1");
  ok("another tab is quiet", await until(async () => js(`${heard}return document.getElementById('count').textContent!=='${first}'&&a.length===0`)), first);

  await go(`http://127.0.0.1:${P}/around`); await shown("מסביב");
  const V = `${F}.querySelector('#f').contentDocument.querySelector('video')`;
  await until(() => js(`return ${F}.querySelector('#f').contentDocument.querySelector('canvas').width>100`));
  const pic = await js(`const f=document.querySelector('#page iframe').getBoundingClientRect(),b=${F}.querySelector('#f').getBoundingClientRect();return [f.left+b.left,f.top+b.top,b.width]`);
  // its button is in the picture: at the right, under the heading
  await tap(Math.round(pic[0] + pic[2] - 70), Math.round(pic[1] + 95));
  ok("a film in a frame of another site plays here, in its place", await until(async () => { const f = await film(V); return f && f.t > 0.5 && !f.paused && f.w === 320; }), await film(V).catch((e) => e.message));
  const next = await until(async () => { const f = await film(V); return f && /m\?t=/.test(f.src) && f.t > 1 && !f.paused && f.w === 320; });
  const place = await js(`const v=${V};return v&&v.isConnected&&v.getBoundingClientRect().width===320&&getComputedStyle(v).visibility`);
  ok("…and the next film of that player is seen in its place too", next && place === "visible", { place, film: await film(V).catch((e) => e.message) });

  // The page is where nothing was kept from: the player's place shows what is drawn there, and the film once it is back.
  const reel = new Reel(); reel.add("url", ["blob:lack"]); reel.add("add", [0, 'video/mp4; codecs="avc1.42c01e, mp4a.40.2"']); reel.add("put", [0, [0, 0, null, "segments"]], FILM);
  await js(`const v=window.LV=document.createElement('video');v.width=320;v.height=180;v.style.cssText='position:fixed;left:0;top:0;z-index:9999';document.body.append(v);
    const own=window.fetch,all=Uint8Array.from(atob('${(await reel.since(0, 10)).toString("base64")}'),c=>c.charCodeAt(0));
    window.fetch=(u,o)=>/blob%3Alack/.test(u)?(/&n=0&/.test(u)?Promise.resolve(new Response(all)):new Promise((_,n)=>o.signal.addEventListener('abort',()=>n(new Error('over'))))):own(u,o);
    const M=window.LM=dgoMedia({node:()=>v,swap(){},base:location.href,tab:()=>'x',say(){},quiet(){},pictured:()=>false});
    window.TELL=(ct,jumps)=>M.heard({l:[['k',ct,1,1,'blob:lack',0,1,1,1,1,jumps,0,[]]]});TELL(100,0);
    const c=document.createElement('canvas');c.width=320;c.height=180;const g=c.getContext('2d');g.fillStyle='#c00';g.fillRect(0,0,320,180);M.drawn(v,c.toDataURL());return 1`);
  const how = () => js("return {back:getComputedStyle(LV).backgroundImage.slice(0,20),buttons:LV.controls,owns:LM.owns(LV),paused:LV.paused,t:LV.currentTime}");
  const veiled = await until(async () => { const h = await how(); return /data:image/.test(h.back) && !h.buttons && !h.owns && h.paused; }, 15000), then = await how();
  if (globalThis.LOOK) await globalThis.LOOK();
  await js("TELL(2,1);return 1");
  ok("where nothing was kept the picture is shown, and the film again when it is back", veiled && await until(async () => { const h = await how(); return h.back === "none" && h.buttons && h.owns && !h.paused && h.t > 2.3; }, 15000), { then, now: await how() });
} catch (e) { ok("the way itself", false, e.stack); }
console.log(`${good} passed, ${bad} failed`);
await shut().catch(() => {}); site.close(); twin.close(); server.kill("SIGTERM"); await wait(1200);
try { fs.rmSync(tmp, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 }); } catch { /* a browser is still closing: it goes with the container */ }
process.exit(bad ? 1 : 0);
