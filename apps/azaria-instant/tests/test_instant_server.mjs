// test_instant_server.mjs — «עזריה ברגע» itself, started as the container starts it, with its own weights (DGO-4571).
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

let bad = 0; const check = (what, ok, saw = "") => { if (!ok) { bad++; console.log("✗", what, saw); } else console.log("ok", what); };
const root = mkdtempSync(join(tmpdir(), "instant-")), put = (p, t) => { mkdirSync(join(root, p, ".."), { recursive: true }); writeFileSync(join(root, p), t); };
const operative = (id, he, when) => put(`office/apps/phone/operatives/${id}.md`, `---\nid: ${id}\ntitle: ${id}\ntitle_he: ${he}\nwhen:\n  - ${when}\ninputs: {}\nacts: true\n---\nsteps of ${id}\n`);
operative("phone.play", "ניגון שיר", "תשמיע לי שיר"); put("vault/00 - START HERE.md", "# התחלה\nהלשכה הדיגיטלית ומה יש בה.\n"); mkdirSync(join(root, "data"));
const port = 20000 + Math.floor(Math.random() * 20000), url = `http://127.0.0.1:${port}`; let said = "";
const p = spawn(process.execPath, [new URL("../server.mjs", import.meta.url).pathname], { env: { PATH: process.env.PATH, AZARIA_INSTANT_PORT: port, AZARIA_INSTANT_TOKEN: "t", AZARIA_INSTANT_OFFICE: join(root, "office"), AZARIA_INSTANT_VAULT: join(root, "vault"), AZARIA_INSTANT_DATA: join(root, "data"), AZARIA_INSTANT_LOOK_MS: "150" } });
for (const s of [p.stdout, p.stderr]) s.on("data", (d) => { said += d; });
const until = async (f) => { for (let i = 0; i < 400; i++) { if (await f()) return true; await new Promise((ok) => setTimeout(ok, 50)); } return false; };
const get = (path, body, token = "t") => fetch(url + path, { headers: { authorization: `Bearer ${token}` }, ...(body ? { method: "POST", body: JSON.stringify(body) } : {}) });
const lines = async (text) => (await (await get("/api/ask", { text })).text()).trim().split("\n").map((l) => JSON.parse(l));
try {
  check("it starts", await until(() => fetch(`${url}/healthz`).then((r) => r.ok, () => false)), said.slice(-400));
  check("nobody asks without its token", (await get("/api/ask", { text: "x" }, "other")).status === 401 && (await get("/api/knowledge", null, "")).status === 401);
  const song = await lines("תשמיע לי את הנני של זושא"); check("a song: how he moves, and then what to do", song[0].move === "onit" && song.at(-1).plan?.call.body.q === "הנני של זושא", JSON.stringify(song));
  const sms = await lines("תגיד לאמא שאני מאחר ברבע שעה"); check("a message waits for the tap", sms.at(-1).plan?.act === "phone.sms" && sms.at(-1).plan.confirm === true && sms.at(-1).plan.in.to === "אמא", JSON.stringify(sms));
  check("stopping a payment is no word about music", !!(await lines("תעצרי את התשלום דחוף")).at(-1).pass);
  check("what is no act goes on to Azaria", !!(await lines("מה דעתך על המצב")).at(-1).pass);
  check("words that are not JSON, and too many of them, are refused", (await fetch(`${url}/api/ask`, { method: "POST", headers: { authorization: "Bearer t" }, body: "{" })).status === 400);
  const know = async (q) => (await (await get(`/api/know?q=${encodeURIComponent(q)}`)).json()).passages.map((x) => x.id);
  check("what the DGO knows is found", (await know("הלשכה הדיגיטלית"))[0] === "note/00 - START HERE");
  for (const [id, w] of [["phone.torch", "תדליק פנס"], ["phone.sleep", "מצב שינה"]]) { operative(id, w, w); check(`an operative written now is known without a restart: ${id}`, await until(async () => (await get(`/api/know?q=${encodeURIComponent(w)}`)).ok && (await know(w))[0] === `operative/${id}`), said.slice(-300)); }
  check("«חיפוש» is given every note", (await (await get("/api/knowledge")).json()).notes.length === 4);
  const s = await (await get("/api/state")).json(); check("its state: how fast, and no word anybody said", s.asked === 4 && s.first_ms.middle !== null && !JSON.stringify(s).includes("זושא"), JSON.stringify(s).slice(0, 200));
  check("a model that is not in the list is not chosen", (await get("/api/model", { id: "nobody" })).status === 409);
} finally { p.kill(); rmSync(root, { recursive: true, force: true }); }
console.log(bad ? `${bad} wrong` : "all right"); process.exit(bad ? 1 : 0);
