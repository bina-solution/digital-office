// e2e.mjs — the whole way, on real Chromium: a page here, a viewer there, and hands between them.
//   node test/e2e.mjs        (inside the app's image; ./dgo dgo-browser test)
// Two Chromiums: the DGO's (started by server.mjs) and one that plays the phone. Every check reads BOTH sides.
import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Engine } from "../engine.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "dgob-"));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDasKb6QAAAABJRU5ErkJggg==", "base64");
const PAGE = `<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>דף בדיקה</title><link rel="stylesheet" href="/s.css"><meta name="viewport" content="width=device-width"></head><body>
<h1 id="h">שלום לשכה</h1><img id="im" src="/p.png" width="40" height="40">
<input id="name" placeholder="שם"><p id="echo"></p><input id="pw" type="password"><textarea id="ta"></textarea><input id="num" type="number">
<select id="sel"><option value="a">א</option><option value="b">ב</option></select><label><input id="ck" type="checkbox">מסכים</label>
<button id="b">ספירה: 0</button><a id="next" href="/second">לדף השני</a><a id="pop" href="/second" target="_blank">חלון</a><button id="al">שאלה</button>
<div id="ed" contenteditable="true">עורך</div><canvas id="cv" width="120" height="60"></canvas><iframe id="same" src="/frame" width="200" height="60"></iframe><iframe id="other" src="http://localhost:9801/other" width="200" height="60"></iframe>
<div id="shadow"></div><div style="height:2600px"></div><p id="end">הסוף</p>
<script>let n=0;b.onclick=()=>{b.textContent='ספירה: '+(++n)};name.oninput;document.getElementById('name').addEventListener('input',e=>{echo.textContent=e.target.value.toUpperCase()});
document.getElementById('name').addEventListener('keydown',e=>{if(e.key==='Enter')echo.textContent='נשלח '+e.target.value});
al.onclick=()=>{al.textContent=confirm('בטוח?')?'כן':'לא'};const g=cv.getContext('2d');g.fillStyle='rgb(200,30,30)';g.fillRect(0,0,120,60);
shadow.attachShadow({mode:'open'}).innerHTML='<b>בצל</b>';window.evil=0;</script><img src="/nope" onerror="document.title='דף בדיקה'"></body></html>`;
const seen = [], pressed = [];
let late = false, far = 0;
const pages = http.createServer((q, r) => {
  seen.push(`${q.headers.host}${q.url} ${q.headers["user-agent"]?.includes("VIEWER") ? "VIEWER" : "dgo"}`);
  const s = (t, b) => { r.writeHead(200, { "content-type": t }); r.end(b); };
  if (q.url === "/") return s("text/html; charset=utf-8", PAGE);
  if (q.url === "/second") return s("text/html; charset=utf-8", "<!doctype html><title>השני</title><h1>הדף השני</h1>");
  if (q.url === "/frame") return s("text/html; charset=utf-8", "<!doctype html><button onclick=\"this.textContent='נלחץ'\">במסגרת</button>");
  if (q.url === "/other") return s("text/html; charset=utf-8", "<!doctype html><body style='margin:0;background:#fd8'><input style='width:180px;height:44px' onfocus=\"fetch('/did?frame')\" oninput=\"fetch('/did?typed:'+this.value)\">");
  if (q.url === "/who" || q.url === "/who2") return s("text/html; charset=utf-8", `<!doctype html><title>מי</title><h1 id=w>מי פונה</h1>${q.url === "/who" ? "<iframe src=http://localhost:9801/who2></iframe>" : ""}<script>fetch('/did?${q.url}:'+[(navigator.userAgentData?.brands||[]).some(b=>b.brand==='Chromium'),/Headless/.test(navigator.userAgent)])</script>`);
  if (q.url.startsWith("/did?")) { pressed.push(decodeURIComponent(q.url.slice(5))); return s("text/plain", ""); }
  // a site that allows its pages no request of their own, as github.com does
  if (q.url === "/strict") { r.writeHead(200, { "content-type": "text/html; charset=utf-8", "content-security-policy": "default-src 'none'; img-src *; style-src *" }); return r.end("<!doctype html><title>קשוח</title><h1>קשוח</h1><img id=im src=/strict.png>"); }
  if (q.url === "/busy") return s("text/html; charset=utf-8", "<!doctype html><title>עסוק</title><h1>עסוק</h1><button id=b onclick=\"this.textContent='נלחץ'\">לחיצה</button><script>setTimeout(()=>{fetch('/did?busy');setTimeout(()=>{for(const e=Date.now()+5000;Date.now()<e;);},300)},2500)</script>");
  // a page that is slow to end: its style comes after 3 s, and what holds its end after 9
  if (q.url === "/late") return s("text/html; charset=utf-8", "<!doctype html><title>איטי</title><link rel=stylesheet href=/late.css><h1>איטי</h1><script src=/late.js></script><p>סוף</p>");
  // its style is another site's, and the first asking fails; one more never comes
  if (q.url === "/far") return s("text/html; charset=utf-8", "<!doctype html><title>רחוק</title><link rel=stylesheet href=http://localhost:9801/far.css><link rel=stylesheet href=/gone.css><h1>רחוק</h1>");
  if (q.url === "/far.css") { r.writeHead(far++ === 1 ? 503 : 200, { "content-type": "text/css", "cache-control": "no-store" }); return r.end("h1{color:rgb(1,102,51)}"); }
  if (q.url === "/late.css") return void setTimeout(() => s("text/css", "h1{color:rgb(1,102,51)}"), 3000);
  if (q.url === "/late.js") return void setTimeout(() => { late = true; s("text/javascript", ""); }, 9000);
  // pictures: on the screen, far below it, in a closed menu, and far below in a shadow root and in a <picture>
  if (q.url === "/long") return s("text/html; charset=utf-8", "<!doctype html><title>ארוך</title><img id=top src=/a.png><button id=m onclick=\"menu.style.display='block'\">תפריט</button><div id=menu style='display:none'><img id=in src=/b.png></div><div style='height:9000px'></div><img id=deep src=/c.png><picture><source srcset=/d.png><img id=pic src=/nope.png></picture><div id=sh></div><script>sh.attachShadow({mode:'open'}).innerHTML='<img id=dark src=/e.png>';setTimeout(()=>{deep.src='/f.png';const i=new Image(1,1);i.id='late';i.style.cssText='position:absolute;top:60px;width:30px;height:30px';i.src='/a.png';document.body.append(i);setTimeout(()=>{i.src='/b.png'},1)},300)</script>");
  if (/^\/([a-f]|strict)\.png$/.test(q.url)) return s("image/png", PNG);
  if (q.url === "/s.css") return s("text/css", "h1{color:rgb(1,102,51);background:url(/p.png)}");
  if (q.url === "/p.png") return s("image/png", PNG);
  r.writeHead(404); r.end();
});
await new Promise((r) => pages.listen(9800, r));
const twin = http.createServer((q, r) => pages.emit("request", q, r)); await new Promise((r) => twin.listen(9801, r));

// the console between them, as a linked DGO sees it: no upgrade, and no stream lives long
let cuts = 0, lag = 0;
http.createServer((q, r) => {
  const up = http.request({ host: "127.0.0.1", port: 9790, path: q.url, method: q.method, headers: { ...q.headers, "x-forwarded-host": q.headers.host } }, (a) => {
    r.writeHead(a.statusCode, a.headers); a.on("data", (d) => setTimeout(() => r.write(d), lag)); a.on("end", () => setTimeout(() => r.end(), lag));
    if (/event-stream/.test(a.headers["content-type"] || "")) setTimeout(() => { cuts++; a.destroy(); r.destroy(); }, 3000);
  });
  up.on("error", () => r.destroy()); q.pipe(up);
}).listen(9791);

const env = { ...process.env, PORT: "9790", DATA: path.join(tmp, "data"), PROFILE: path.join(tmp, "p1"), DGO_BROWSER_PEERS: "127.0.0.1", DGO_BROWSER_ALLOW: "127.0.0.1:9800,localhost:9801,127.0.0.1:9802", DGO_BROWSER_SOCKET: path.join(tmp, "s.sock") };
const own = (p, method = "GET") => new Promise((yes, no) => http.request({ socketPath: env.DGO_BROWSER_SOCKET, path: p, method }, async (r) => { let s = ""; for await (const c of r) s += c; yes(s); }).on("error", no).end());
fs.mkdirSync(env.DATA, { recursive: true });
const server = spawn(process.execPath, [path.join(HERE, "../server.mjs")], { env, stdio: ["ignore", "inherit", "inherit"] });
const see = new Engine({ profile: path.join(tmp, "p2"), args: ["--user-agent=VIEWER"], log() {} });
let good = 0, bad = 0, js = async () => "the viewer never opened";
const errors = [];
const ok = (name, yes, said = "") => { if (yes) good++; else bad++; console.log(`${yes ? "ok  " : "FAIL"}  ${name}${yes ? "" : `   → ${said}`}`); };
// The waits are long because the machine may be busy; a check that holds returns at once.
const until = async (fn, ms = 20000) => { let v; for (const end = Date.now() + ms; Date.now() < end; await wait(60)) { try { v = await fn(); } catch (e) { v = undefined; } if (v) return v; } return v; };

try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch("http://127.0.0.1:9790/healthz")).ok) break; } catch { await wait(100); } }
  await see.start();
  const { targetId } = await see.send("Target.createTarget", { url: "about:blank" });
  const { sessionId: S } = await see.send("Target.attachToTarget", { targetId, flatten: true });
  const c = (m, p) => see.send(m, p, S);
  see.on("event", (m, p) => { if (m === "Runtime.exceptionThrown") errors.push(p.exceptionDetails.exception?.description || p.exceptionDetails.text); if (m === "Log.entryAdded" && p.entry.level === "error") errors.push(p.entry.text + " " + (p.entry.url || "")); });
  await Promise.all([c("Page.enable"), c("Runtime.enable"), c("Log.enable"), c("Emulation.setDeviceMetricsOverride", { width: 390, height: 780, deviceScaleFactor: 2, mobile: true })]);
  js = async (e) => { const r = await c("Runtime.evaluate", { expression: e, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || "js"); return r.result.value; };
  const F = "document.querySelector('#page iframe').contentDocument";
  const there = (sel, get = "textContent") => js(`(${F}.querySelector(${JSON.stringify(sel)})||{}).${get}`);
  const spot = (sel, inner = "") => js(`(()=>{const f=document.querySelector('#page iframe').getBoundingClientRect();let d=${F},x=f.left,y=f.top;${inner ? `const g=d.querySelector(${JSON.stringify(inner)});g.scrollIntoView({block:'center'});const b=g.getBoundingClientRect();x+=b.left+g.clientLeft;y+=b.top+g.clientTop;d=g.contentDocument;` : ""}const e=d.querySelector(${JSON.stringify(sel)});${inner ? "" : "e.scrollIntoView({block:'center'});"}const r=e.getBoundingClientRect();return [x+r.left+r.width/2,y+r.top+r.height/2]})()`);
  const press = async (sel, inner) => { const [x, y] = await spot(sel, inner); await wait(120); for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) await c("Input.dispatchMouseEvent", { type, x, y, ...(type === "mouseMoved" ? {} : { button: "left", clickCount: 1 }) }); };
  const type = async (s) => { for (const ch of s) await c("Input.insertText", { text: ch }); };
  const key = async (k, code) => { for (const t of ["rawKeyDown", "keyUp"]) await c("Input.dispatchKeyEvent", { type: t, key: k, code: k, windowsVirtualKeyCode: code }); };

  await c("Page.navigate", { url: "http://127.0.0.1:9790/" });
  ok("the screen opens and the browser wakes", await until(() => js("!document.getElementById('card').hidden && /לאן/.test(document.getElementById('card').textContent)"), 45000), await js("document.getElementById('card').textContent"));
  const t0 = Date.now();
  await js("(()=>{const u=document.getElementById('url');u.focus();u.value='http://127.0.0.1:9800/';document.getElementById('where').requestSubmit()})()");
  ok("the page arrives as HTML", await until(async () => (await there("#h")) === "שלום לשכה", 45000), await js("document.getElementById('card').textContent"));
  console.log(`      ${Date.now() - t0} ms from the address to a readable page`);
  ok("its style came with it", (await js(`getComputedStyle(${F}.querySelector('#h')).color`)) === "rgb(1, 102, 51)");
  ok("its picture came through the DGO", await until(() => js(`${F}.querySelector('#im').naturalWidth===2`)), await there("#im", "src"));
  ok("no script came with it", await js(`${F}.querySelectorAll('script').length===0 && document.querySelector('#page iframe').getAttribute('sandbox')==='allow-same-origin' && typeof document.querySelector('#page iframe').contentWindow.evil==='undefined'`));
  ok("it is laid out at the phone's width", (await js(`${F}.documentElement.clientWidth`)) === 390, await js(`${F}.documentElement.clientWidth`));
  await press("#b"); await wait(150); await press("#b");
  ok("a press works the real page", await until(async () => (await there("#b")) === "ספירה: 2"), await there("#b"));
  await press("#name"); await type("shalom שלום");
  ok("letters land in order, in both languages", await until(async () => (await there("#echo")) === "SHALOM שלום"), await there("#echo"));
  for (let i = 0; i < 5; i++) await key("Backspace", 8);
  ok("backspace takes back what was typed", await until(async () => (await there("#echo")) === "SHALOM"), await there("#echo"));
  await key("Enter", 13);
  ok("Enter reaches the page", await until(async () => /^נשלח/.test(await there("#echo"))), await there("#echo"));
  await press("#ta"); await type("שורה"); await press("#num"); await type("42");
  ok("a text area and a number", (await until(async () => (await there("#ta", "value")) === "שורה" && (await there("#num", "value")) === "42")), `${await there("#ta", "value")}|${await there("#num", "value")}`);
  await press("#pw"); await type("sod123"); await wait(500);
  ok("a password is typed and never streamed", (await there("#pw", "value")) === "sod123" && !(await js("JSON.stringify(window.__pw||'')")).includes("sod"), await there("#pw", "value"));
  await press("#ck");
  ok("a checkbox", await until(() => there("#ck", "checked")));
  await js(`(()=>{const s=${F}.querySelector('#sel');s.selectedIndex=1;s.dispatchEvent(new Event('change',{bubbles:true}))})()`); await wait(400);
  ok("a choice from a list", (await there("#sel", "value")) === "b");
  await press("#ed"); await type("X");
  ok("a rich editor", await until(async () => /X/.test(await there("#ed"))), await there("#ed"));
  ok("a canvas arrives as a picture of its place", await until(() => js(`(()=>{const c=${F}.querySelector('#cv');c.scrollIntoView({block:'center'});const p=c.getContext('2d').getImageData(c.width/2,c.height/2,1,1).data;return p[0]>170&&p[1]<70})()`), 25000), await js(`(()=>{const c=${F}.querySelector('#cv');return c.width+'x'+c.height+' '+[...c.getContext('2d').getImageData(c.width/2,c.height/2,1,1).data]})()`));
  ok("a shadow root", await js(`(${F}.querySelector('#shadow').shadowRoot||{textContent:''}).textContent==='בצל'`));
  await press("button", "#same");
  ok("a press inside a frame of the same site", await until(async () => (await js(`${F}.querySelector('#same').contentDocument.body.textContent`)) === "נלחץ"), await js(`${F}.querySelector('#same').contentDocument.body.textContent`));
  // a frame of another site is a picture of its place: pressed by the place, written in by the keys
  const paint = `(()=>{const f=${F}.querySelector('#other'),c=f&&f.contentDocument.querySelector('canvas');return c?c.toDataURL().length:0})()`;
  await js(`${F}.querySelector('#other').scrollIntoView({block:'center'})`);
  const before = await until(() => js(paint), 25000);
  ok("a frame of another site is a picture, and none of its text came", before > 500 && !(await js(`${F}.querySelector('#other').contentDocument.body.textContent`)), before);
  { const [x, y] = await js(`(()=>{const a=document.querySelector('#page iframe').getBoundingClientRect(),b=${F}.querySelector('#other').getBoundingClientRect();return [a.left+b.left+22,a.top+b.top+22]})()`);
    for (const type of ["mousePressed", "mouseReleased"]) await c("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 }); }
  ok("a press inside it works", await until(() => pressed.includes("frame"), 20000), pressed.join());
  ok("its field asks for the keyboard", await until(() => js("document.activeElement.id==='keys'"), 20000), await js("document.activeElement.id"));
  await type("hi"); await key("Backspace", 8);
  ok("…and letters land in it", await until(() => pressed.includes("typed:h"), 20000), pressed.join());
  await js(`${F}.defaultView.scrollTo(0,1800)`); await wait(700);
  ok("scrolling is this side's, and stays", Math.abs(await js(`${F}.defaultView.scrollY`) - 1800) < 3, await js(`${F}.defaultView.scrollY`));
  await press("#al"); await until(() => js("document.querySelector('#shelf [data-id=ask]')!=null"));
  await js("[...document.querySelectorAll('#shelf button')][0].click()");
  ok("the page's own question is asked here", await until(async () => (await there("#al")) === "כן"), await there("#al"));
  await press("#next");
  ok("a link moves on", await until(async () => (await js(`${F}.body.textContent`)).includes("הדף השני")));
  ok("the address follows", (await js("document.getElementById('url').value")).endsWith("/second"));
  await until(() => js("!document.getElementById('back').disabled")); await js("document.getElementById('back').click()");
  ok("back", await until(async () => (await there("#h")) === "שלום לשכה"));
  await press("#pop");
  ok("a new window is a tab, and the viewer follows", await until(async () => (await js("document.getElementById('count').textContent")) === "2" && (await js(`${F}.body.textContent`)).includes("השני")));
  await js("document.getElementById('mode').click()");
  ok("the whole page as a picture, when asked", await until(() => js("document.getElementById('picture').width>300")), await js("document.getElementById('picture').width"));
  await js("document.getElementById('mode').click()");
  const tab = await js("new URL(location.href).searchParams.get('tab')");
  await c("Page.navigate", { url: "http://127.0.0.1:9790/?url=" + encodeURIComponent("http://127.0.0.1:9800/") });
  ok("a link opens an address, in the tab that already shows it", await until(async () => (await there("#h")) === "שלום לשכה") && (await js("document.getElementById('count').textContent")) === "2");
  await c("Page.navigate", { url: `http://127.0.0.1:9790/?tab=${tab}` });
  ok("a link to a tab opens that tab", await until(async () => (await js(`${F}.body.textContent`)).includes("השני")) && (await js("location.search")) === `?tab=${tab}`);
  // the line a linked DGO gets: a stream, cut every few seconds here as the console cuts it every 55
  await c("Page.navigate", { url: "http://127.0.0.1:9791/?stream=1" });
  await until(() => js(`${F}.querySelector('h1')!=null`), 25000);
  await js("(()=>{const u=document.getElementById('url');u.focus();u.value='http://127.0.0.1:9800/';document.getElementById('where').requestSubmit()})()");
  ok("without a socket, the page arrives too", await until(async () => (await there("#h")) === "שלום לשכה", 25000), await js("document.getElementById('card').textContent"));
  ok("the screen that was left holds nothing", await until(async () => JSON.parse(await own("/v1/status")).viewers === 1, 8000), await own("/v1/status"));
  await js(`${F}.documentElement.setAttribute('data-same','1')`);
  await press("#name"); await type("abc"); await wait(3500); await type("def");
  ok("…and goes on after the stream is cut, on the same page", await until(async () => (await there("#echo")) === "ABCDEF" && cuts > 0 && (await js(`${F}.documentElement.hasAttribute('data-same')`))), `${await there("#echo")} cuts=${cuts} same=${await js(`${F}.documentElement.hasAttribute('data-same')`)}`);
  // on a slow line the page says back a focus of a moment ago: the caret stays where the hand put it last
  await until(() => js("!!window.dgo")); lag = 700;
  await press("#num"); await type("7"); await press("#pw"); await wait(500); await type("so"); await wait(500); await type("d9"); await wait(900); lag = 0;
  ok("on a slow line, letters stay in the field that was pressed last", await until(async () => (await there("#pw", "value")) === "sod9" && (await there("#num", "value")) === "7", 6000), `${await there("#pw", "value")}|${await there("#num", "value")}`);
  const inner = await own("/v1/text?url=" + encodeURIComponent("http://127.0.0.1:9790/"), "POST");
  ok("a page cannot reach this server, nor the DGO around it", !/לאן|dgo/i.test(inner), inner.slice(0, 200));
  ok("the CLI's verbs answer on their own socket only", /"awake":true/.test(await own("/v1/status")) && (await fetch("http://127.0.0.1:9790/v1/status")).status === 404);
  const direct = seen.filter((s) => s.endsWith("VIEWER"));
  ok("the viewer asked no site for anything", direct.length === 0, direct.join(" "));
  const st = await js("window.dgo"); console.log(`      ${st.events} events, ${(st.bytes / 1024).toFixed(0)} KB in all`);
  await c("Page.navigate", { url: "http://127.0.0.1:9790/?url=" + encodeURIComponent("http://127.0.0.1:9800/strict") });
  ok("a picture of a site with a strict policy comes too", await until(() => js(`${F}.querySelector('#im').naturalWidth===2`)), await js(`${F}.querySelector('#im')?.src`));
  await c("Page.navigate", { url: "http://127.0.0.1:9790/?url=" + encodeURIComponent("http://127.0.0.1:9800/late") });
  const worn = await until(() => js(`(()=>{const h=${F}.querySelector('h1');return h&&h.textContent==='איטי'&&getComputedStyle(h).color})()`)), early = !late;
  ok("a slow page is shown before its end, and dressed", early && worn === "rgb(1, 102, 51)", `${worn} early=${early}`);
  ok("…and the rest of it follows", await until(async () => (await js(`${F}.body.textContent`)).includes("סוף")));
  await c("Page.navigate", { url: "http://127.0.0.1:9790/?url=" + encodeURIComponent("http://127.0.0.1:9800/far") });
  const seenAs = await until(() => js(`(()=>{const f=document.querySelector('#page iframe'),h=f&&f.contentDocument.querySelector('h1');return h&&h.textContent==='רחוק'&&getComputedStyle(f).visibility==='visible'&&getComputedStyle(h).color})()`));
  ok("a page whose style failed at first is seen when it is dressed", seenAs === "rgb(1, 102, 51)" && far > 2, `${seenAs} asked=${far}`);
  await c("Page.navigate", { url: "http://127.0.0.1:9790/?url=" + encodeURIComponent("http://127.0.0.1:9800/busy") });
  await until(async () => (await there("#b")) === "לחיצה" && pressed.includes("busy")); await wait(700); await press("#b"); await wait(900);
  ok("a press on a busy page is seen to be on its way", await js("!document.getElementById('work').hidden") && (await there("#b")) === "לחיצה", await there("#b"));
  ok("…and lands when the page is free", await until(async () => (await there("#b")) === "נלחץ" && js("document.getElementById('work').hidden")), await there("#b"));
  // pictures are asked for as the eye comes near them, wherever they are
  await c("Page.navigate", { url: "http://127.0.0.1:9790/?url=" + encodeURIComponent("http://127.0.0.1:9800/long") });
  const pics = () => js(`(()=>{const d=${F},s=d.querySelector('#sh').shadowRoot;return ['#top','#in','#deep','#pic'].map(q=>d.querySelector(q)).concat(s.querySelector('#dark')).map(i=>i.naturalWidth===2?new URL(i.currentSrc).searchParams.get('u').slice(-5,-4):'-').join('')})()`);
  await until(async () => (await pics())[0] === "a"); await wait(1500);
  ok("a picture on the screen comes, and one that is far or hidden is not asked for", (await pics()) === "a----", await pics());
  const last = () => js(`(()=>{const i=${F}.querySelector('#late');return i&&i.naturalWidth===2?new URL(i.currentSrc).searchParams.get('u').slice(-5):''})()`);
  ok("…one that changed as it was put there shows its last address, though it says it is a dot", await until(async () => (await last()) === "b.png"), await last());
  await press("#m"); ok("…one in a menu comes when the menu opens", await until(async () => (await pics()) === "ab---"), await pics());
  await js(`${F}.scrollingElement.scrollTo(0,99999)`);
  ok("…and the far ones when they are scrolled to, at the address they have now", await until(async () => (await pics()) === "abfde"), await pics());
  // the page and a frame of another site in it are given one name, whole
  await c("Page.navigate", { url: "http://127.0.0.1:9790/?url=" + encodeURIComponent("http://127.0.0.1:9800/who") });
  ok("a site is given one whole name, in a frame too", await until(async () => pressed.includes("/who:true,false") && pressed.includes("/who2:true,false")), pressed.filter((x) => x.startsWith("/who")).join(" "));
  // nobody serves it yet: that is said, at the address that was asked for, and asking again asks for the same one
  await c("Page.navigate", { url: "http://127.0.0.1:9790/?url=" + encodeURIComponent("http://127.0.0.1:9802/later") });
  const card = () => js("(()=>{const c=document.getElementById('card');return c.hidden?'':c.textContent})()"), shut = /הדף לא נפתח/;
  await until(async () => shut.test(await card())); await wait(2000);
  const said = `${await card()} | ${await js("document.getElementById('url').value")}`;
  ok("a site that does not open says so, at the address that was asked for", shut.test(said) && said.endsWith("127.0.0.1:9802/later"), said);
  const slow = http.createServer((q, r) => { r.writeHead(200, { "content-type": "text/html; charset=utf-8" }); r.end("<!doctype html><title>x</title><h1 id=l>נפתח</h1>"); }).listen(9802);
  await js("document.querySelector('#card button').click()");
  ok("…and opens when it is asked again", await until(async () => (await there("#l")) === "נפתח" && !(await card())), await card());
  slow.closeAllConnections(); slow.close();
  await c("Page.navigate", { url: "http://127.0.0.1:9791/?lang=en" });
  ok("an English DGO reads it in English, left to right", await until(async () => (await js("document.getElementById('back')?.title+'|'+document.documentElement.dir+'|'+document.title")) === "Back|ltr|DGO browser"), await js("document.getElementById('back')?.title+'|'+document.title"));
  const noise = errors.filter((e) => !/404/.test(e) && !/INCOMPLETE_CHUNKED_ENCODING \S+\/ev\?/.test(e));      // the cut this test makes itself
  ok("nothing broke in the viewer", noise.length === 0, noise.slice(0, 4).join(" | ").slice(0, 700));
  const shot = await c("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(process.env.SHOT || path.join(tmp, "shot.png"), Buffer.from(shot.data, "base64"));
} catch (e) {
  bad++; console.log("FAIL  " + e.stack);
  console.log("      the DGO's side:", await own("/v1/status").catch(String), "\n      asked of the sites:", seen.join(" · "),
    "\n      the viewer:", await js("JSON.stringify(window.dgo)+' '+document.getElementById('page').innerHTML.slice(0,300)").catch(String), "\n      its errors:", errors.join(" | ").slice(0, 1500));
}
console.log(`${good} passed, ${bad} failed`);
server.kill("SIGTERM"); await see.stop().catch(() => {});
await new Promise((r) => { server.once("exit", r); setTimeout(r, 8000); });
fs.rmSync(tmp, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 });
process.exit(bad ? 1 : 0);
