// sites.mjs — real sites, all the way to the viewer: node test/sites.mjs <address> … (needs the internet)
// For each: how long until it can be read, and how much of the page's text the viewer shows.
import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { Engine } from "../engine.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "sites-"));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const MAX = Number(process.env.MAX_MS || 45000);
const env = { ...process.env, PORT: "9790", DATA: path.join(tmp, "data"), PROFILE: path.join(tmp, "p1"), DGO_BROWSER_PEERS: "127.0.0.1", DGO_BROWSER_SOCKET: path.join(tmp, "s") };
fs.mkdirSync(env.DATA, { recursive: true });
const own = (p, method = "GET") => new Promise((yes, no) => http.request({ socketPath: env.DGO_BROWSER_SOCKET, path: p, method }, async (r) => { let s = ""; for await (const c of r) s += c; yes(s); }).on("error", no).end());
const server = spawn(process.execPath, [path.join(HERE, "../server.mjs")], { env, stdio: ["ignore", "inherit", "inherit"] });
const see = new Engine({ profile: path.join(tmp, "p2"), args: [], log() {} });
let bad = 0;
try {
  for (let i = 0; i < 100; i++) { try { if ((await fetch("http://127.0.0.1:9790/healthz")).ok) break; } catch { await wait(100); } }
  await see.start();
  const { targetId } = await see.send("Target.createTarget", { url: "about:blank" });
  const { sessionId: S } = await see.send("Target.attachToTarget", { targetId, flatten: true });
  const c = (m, p) => see.send(m, p, S);
  const errors = [];
  see.on("event", (m, p) => { if (m === "Runtime.exceptionThrown") errors.push(p.exceptionDetails.exception?.description || p.exceptionDetails.text); });
  await Promise.all([c("Page.enable"), c("Runtime.enable"), c("Emulation.setDeviceMetricsOverride", { width: 390, height: 780, deviceScaleFactor: 2, mobile: true }), c("Emulation.setTouchEmulationEnabled", { enabled: true })]);
  const js = async (e) => (await c("Runtime.evaluate", { expression: e, returnByValue: true, awaitPromise: true })).result?.value;
  const letters = `(()=>{const f=document.querySelector('#page iframe');const b=f&&f.contentDocument&&f.contentDocument.body;return b?b.innerText.replace(/\\s+/g,'').length:0})()`;
  let k = 0;
  for (const site of process.argv.slice(2)) {
    const t0 = Date.now(); errors.length = 0; let first = 0, n = 0, last = -1, same = 0, there = 0, id = "";
    await c("Page.navigate", { url: `http://127.0.0.1:9790/?url=${encodeURIComponent(site)}` });
    while (Date.now() - t0 < MAX) {
      n = await js(letters).catch(() => 0) || 0;
      if (n > 200 && !first) first = Date.now() - t0;
      same = n === last ? same + 1 : 0; last = n;
      // still for a moment, and everything the page holds is here
      if (same >= 6 && same % 6 === 0) {
        id = (JSON.parse(await own("/v1/tabs")).at(-1) || {}).id;
        there = String(await own(`/v1/text/${id}`, "POST").catch(() => "")).replace(/\s+/g, "").length;
        if (first && n > there * 0.8) break;
      }
      await wait(250);
    }
    const whole = Date.now() - t0;
    const st = (await js("window.dgo")) || {};
    const pics = JSON.parse((await js(`(()=>{const d=document.querySelector('#page iframe')?.contentDocument;const i=d?[...d.images].filter((x)=>x.src&&x.complete):[];const b=i.filter((x)=>!x.naturalWidth);return JSON.stringify([i.length,b.length,b[0]?decodeURIComponent(b[0].src).slice(0,200):""])})()`)) || "[0,0]");
    const shot = await c("Page.captureScreenshot", { format: "png" }).catch(() => null);
    if (shot && process.env.OUT) fs.writeFileSync(path.join(process.env.OUT, `site-${++k}.png`), Buffer.from(shot.data, "base64"));
    const good = first > 0 && n > there * 0.8; if (!good) bad++;
    console.log(`${good ? "ok  " : "FAIL"}  ${new URL(site).host}  readable ${first || "never"} ms, settled ${whole} ms · ${n} letters here, ${there} there · ${pics[1]} of ${pics[0]} pictures broken ${pics[2] || ""} · ${st.events} events, ${((st.bytes || 0) / 1024) | 0} KB · card «${await js("(document.getElementById('card').hidden?'':document.getElementById('card').textContent)")}»${errors.length ? ` · ${errors.length} errors: ${errors[0].slice(0, 300)}` : ""}`);
  }
} catch (e) { bad++; console.log("FAIL  " + e.message); }
server.kill("SIGTERM"); await see.stop().catch(() => {}); await wait(1500);
fs.rmSync(tmp, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });
process.exit(bad ? 1 : 0);
