// webkit.mjs — the viewer on WebKit, the engine of every browser of an iPhone: the page is HTML there too, hands reach the
// real page, and nothing a site wrote runs on the viewer's machine.
//   xvfb-run -a node test/webkit.mjs     (Debian: webkit2gtk-driver xvfb xauth, beside what the app's image has)
import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "dgow-"));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let good = 0, bad = 0;
const ok = (name, yes, said = "") => { if (yes) good++; else bad++; console.log(`${yes ? "ok  " : "FAIL"}  ${name}${yes ? "" : `   → ${said}`}`); };
const until = async (fn, ms = 20000) => { let v; for (const end = Date.now() + ms; Date.now() < end; await wait(120)) { try { v = await fn(); } catch { v = undefined; } if (v) return v; } return v; };

// every way a page has to run something, each leaving a mark only where the viewer is (`top.dgo` is the viewer's own)
const EVIL = (n) => `if(top.dgo){top.evil=(top.evil||'')+'${n} '}`;
const PAGE = `<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><title>ספארי</title><h1 id="h">שלום לשכה</h1>
<button id="b" style="width:140px;height:44px">ספירה: 0</button><input id="name" style="width:200px;height:40px"><p id="echo"></p><p id="far"></p>
<a id="js" href="javascript:${EVIL("href")}" style="display:block;height:40px">קישור</a><a id="next" href="/second" style="display:block;height:40px">לדף השני</a>
<button id="forge" style="width:140px;height:44px">זיוף</button><img src="/nope" onerror="${EVIL("onerror")}"><svg width="9" height="9"><script>${EVIL("svg")}</script></svg><iframe id="sd" srcdoc="<script>${EVIL("srcdoc")}</script>x" width="60" height="30"></iframe>
<div style="height:2400px"></div><p>סוף</p>
<script>${EVIL("inline")};let n=0;b.onclick=()=>{b.textContent='ספירה: '+(++n)};document.getElementById('name').oninput=(e)=>{echo.textContent=e.target.value.toUpperCase()};
forge.onclick=()=>{Array.prototype.toJSON=function(){const m=this.length===2&&Array.isArray(this[1])&&this[1].find(e=>e.type===3&&e.data.source===0&&e.data.adds.length);
if(m){delete Array.prototype.toJSON;const parentId=m.data.adds[0].parentId;let id=99000;const el=(tagName,attributes,kids)=>({parentId,nextId:null,node:{type:2,tagName,id:++id,attributes,childNodes:kids||[]}});
const say=(data)=>this[1].push({type:3,timestamp:m.timestamp,data});const s=[{type:3,id:98000,textContent:"${EVIL("forged")}"}];
say({source:0,texts:[],attributes:[],removes:[],adds:[el('canvas',{}),el('SCRIPT',{},s),el(['iframe'],{SRCDOC:"<script>${EVIL("forged-srcdoc")}<\\/script>"}),el('iframe',{src:['/healthz']}),el('meta',{'http-equiv':['refresh'],content:'0;url=/healthz'}),el('meta',{'HTTP-EQUIV':'refresh',content:'0;url=/healthz'})]});
say({source:9,id:99001,type:0,commands:[{property:'fillStyle',setter:true,args:[{rr_type:'WebSocket',args:['ws://127.0.0.1:9820/forged']}]}]})}return this};forge.textContent='זויף'};
addEventListener('scroll',()=>{if(scrollY>500)far.textContent='נגלל'});
setTimeout(()=>{const d=document.createElement('div');d.innerHTML="<img src=/nope2 onerror=\\"${EVIL("late")}\\">";document.body.append(d)},500)</script></html>`;
let reached = false;                 // did the viewer's machine turn to the site by itself
http.createServer((q, r) => {
  const page = q.url === "/" ? PAGE : q.url === "/second" ? "<!doctype html><meta charset=utf-8><title>השני</title><h1>הדף השני</h1><img id=near src=/1.svg><div style='height:9000px'></div><img id=deep src=/2.svg>" : "";
  if (/^\/[12]\.svg$/.test(q.url)) { r.writeHead(200, { "content-type": "image/svg+xml" }); return r.end('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40" fill="red"/></svg>'); }
  r.writeHead(page ? 200 : 404, { "content-type": "text/html; charset=utf-8" }); r.end(page);
}).on("upgrade", (q, s) => { reached = true; s.destroy(); }).listen(9820);

const env = { ...process.env, PORT: "9821", DATA: path.join(tmp, "data"), PROFILE: path.join(tmp, "p"), DGO_BROWSER_PEERS: "127.0.0.1", DGO_BROWSER_ALLOW: "127.0.0.1:9820", DGO_BROWSER_SOCKET: path.join(tmp, "s") };
fs.mkdirSync(env.DATA, { recursive: true });
const server = spawn(process.execPath, [path.join(HERE, "../server.mjs")], { env, stdio: ["ignore", "inherit", "inherit"] });
const driver = spawn("WebKitWebDriver", ["--port=9822"], { stdio: ["ignore", "ignore", "inherit"], env: { ...process.env, WEBKIT_DISABLE_COMPOSITING_MODE: "1", LIBGL_ALWAYS_SOFTWARE: "1" } });
let sid = "";
const wd = async (method, p, body) => {
  const r = await fetch(`http://127.0.0.1:9822${sid ? `/session/${sid}` : ""}${p}`, { method, signal: AbortSignal.timeout(p === "" || p === "/session" ? 45000 : 40000), ...(body ? { body: JSON.stringify(body), headers: { "content-type": "application/json" } } : {}) });
  const { value } = await r.json(); if (value && value.error) throw new Error(`${value.error}: ${value.message}`); return value;
};
const js = (script, ...args) => wd("POST", "/execute/sync", { script, args });
const F = "document.querySelector('#page iframe').contentDocument";
const there = (sel) => js(`return ${F}.querySelector(arguments[0])?.textContent`, sel);
const press = async (sel) => {
  const [x, y] = await js(`const f=document.querySelector('#page iframe').getBoundingClientRect(),e=${F}.querySelector(arguments[0]);e.scrollIntoView({block:'center'});const b=e.getBoundingClientRect();return [Math.round(f.left+b.left+b.width/2),Math.round(f.top+b.top+b.height/2)]`, sel);
  await wait(150);
  await wd("POST", "/actions", { actions: [{ type: "pointer", id: "m", parameters: { pointerType: "mouse" }, actions: [{ type: "pointerMove", duration: 0, x, y }, { type: "pointerDown", button: 0 }, { type: "pause", duration: 60 }, { type: "pointerUp", button: 0 }] }] });
};
const type = async (s) => { for (const value of s) await wd("POST", "/actions", { actions: [{ type: "key", id: "k", actions: [{ type: "keyDown", value }, { type: "keyUp", value }] }] }); };

try {
  await until(async () => (await fetch("http://127.0.0.1:9821/healthz")).ok);
  const s = await until(() => wd("POST", "/session", { capabilities: { alwaysMatch: process.env.MINIBROWSER ? { pageLoadStrategy: "none", "webkitgtk:browserOptions": { binary: process.env.MINIBROWSER, args: ["--automation"] } } : {} } }), 45000);
  if (!s) throw new Error("no WebKit session");
  sid = s.sessionId; console.log(`      ${s.capabilities.browserName} ${s.capabilities.browserVersion}`);
  await wd("POST", "/url", { url: "http://127.0.0.1:9821/?url=" + encodeURIComponent("http://127.0.0.1:9820/") });
  // what this engine does is said, not assumed: the day it hears a frame with no scripts, the frame needs none
  console.log("      a frame with no scripts is", await js(`const f=document.createElement('iframe');f.setAttribute('sandbox','allow-same-origin');document.body.append(f);let h=false;f.contentDocument.addEventListener('click',()=>{h=true});f.contentDocument.body.dispatchEvent(new Event('click',{bubbles:true}));f.remove();return h?'heard':'deaf'`));
  ok("the page arrives as HTML", await until(async () => (await there("#h")) === "שלום לשכה", 150000), await js("return document.getElementById('card').textContent"));
  ok("…and not as a picture", await js("return document.getElementById('picture').hidden && !document.getElementById('page').hidden && document.getElementById('mode').getAttribute('aria-pressed')==='false'"));
  console.log("      the frame:", await js("return document.querySelector('#page iframe').getAttribute('sandbox')"));
  await press("#b");
  ok("a press works the real page", await until(async () => (await there("#b")) === "ספירה: 1"), await there("#b"));
  await press("#name"); await wait(300); await type("shalom");
  ok("letters reach it, in order", await until(async () => (await there("#echo")) === "SHALOM"), await there("#echo"));
  await js(`${F}.defaultView.scrollTo(0,900)`);
  ok("a scroll reaches it", await until(async () => (await there("#far")) === "נגלל"), await there("#far"));
  await wait(700); await press("#js"); await wait(700);
  ok("nothing of the site ran here", (await js("return top.evil||''")) === "", await js("return top.evil||''"));
  // and by the policy alone, with nobody cleaning: the frame that is really shown, after the replayer wrote it
  await js(`const d=${F},m=(n)=>"top.evil=(top.evil||'')+'"+n+" '",s=d.createElement('script');s.textContent=m('script');d.body.append(s);
    const i=d.createElement('img');i.setAttribute('onerror',m('handler'));i.src='data:,';d.body.append(i);const a=d.createElement('a');a.href='javascript:'+m('address');d.body.append(a);HTMLElement.prototype.click.call(a);
    const f=d.createElement('iframe');f.id='byhand';f.srcdoc='<script>'+m('srcdoc')+'<\\/script>';d.body.append(f);const e=d.createElement('script');e.src='app.js';d.body.append(e);e.onload=()=>{top.evil=(top.evil||'')+'own-file '};d.body.setAttribute('onclick',m('attribute'));d.body.dispatchEvent(new MouseEvent('click',{clientX:5,clientY:5}))`);
  await wait(1200);
  ok("…nor can anything, by the policy alone", (await js("return top.evil||''")) === "", await js("return top.evil||''"));
  await js(`const d=${F};d.addEventListener('securitypolicyviolation',(e)=>{top.kept=(top.kept||'')+e.blockedURI+' '});for(const u of ['healthz?img','r?t=none']){const i=d.createElement('img');i.src=new URL(u,location.href).href;d.body.append(i)}`);
  ok("…nor is anything of the DGO asked for but this app's pictures", await until(async () => /healthz/.test(await js("return top.kept||''"))) && !/\/r/.test(await js("return top.kept||''")), await js("return top.kept||''"));
  await js(`${F}.getElementById('byhand').remove()`);         // what the forging is asked about is only what it brought
  // where the frame and the frames in it are; rrweb writes the page with document.open, which gives it this page's address
  const still = `const w=document.querySelector('#page iframe').contentWindow;return [w,...Array.from({length:w.length},(_,i)=>w[i])].map((w)=>w.location.href).filter((u)=>u!=='about:blank'&&u!==location.href).join(' ')`;
  await press("#forge");
  ok("a page that forges the stream is still shown", await until(async () => (await there("#forge")).startsWith("זויף")), await there("#forge"));
  await wait(1500);
  ok("…moves no frame", (await js(still)) === "", await js(still).catch((e) => e.message));
  ok("…runs nothing here", (await js("return top.evil||''")) === "", await js("return top.evil||''"));
  ok("…and sends this machine nowhere", !reached);
  await press("#next");
  ok("a link moves on", await until(async () => (await js(`return ${F}.body.textContent`)).includes("הדף השני")));
  const pics = () => js(`return ['#near','#deep'].map(q=>${F}.querySelector(q)).map(i=>i.complete&&i.naturalWidth===40?1:0).join('')`);
  await until(async () => (await pics())[0] === "1"); await wait(1500);
  ok("a picture on the screen comes, and a far one waits", (await pics()) === "10", await pics());
  await js(`${F}.defaultView.scrollTo(0,99999)`); ok("…until it is scrolled to", await until(async () => (await pics()) === "11"), await pics());
  await js(`const m=${F}.createElement('meta');m.httpEquiv='refresh';m.content='0;url='+location.origin+'/healthz';${F}.head.append(m)`); await wait(1200);
  ok("a frame goes nowhere, by the policy alone", (await js(still)) === "", await js(still).catch((e) => e.message));
  if (process.env.SHOT) fs.writeFileSync(process.env.SHOT, Buffer.from(await wd("GET", "/screenshot"), "base64"));
} catch (e) { ok("the way itself", false, e.stack); }
console.log(`${good} passed, ${bad} failed`);
if (sid) await wd("DELETE", "").catch(() => {});
driver.kill(); server.kill("SIGTERM"); await wait(1200);
try { fs.rmSync(tmp, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 }); } catch { /* a browser is still closing: it goes with the container */ }
process.exit(bad ? 1 : 0);
