// The door starts: server.mjs run as the container runs it, on a free port with an empty home, answers /v1/health.
// A name used and never imported passes `node --check` and every test of one part, and ends the door at its start (DGO-4806).
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const port = await new Promise((done) => { const s = createServer().listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => done(p)); }); });
const home = mkdtempSync(join(tmpdir(), "azaria-starts-"));
writeFileSync(join(home, "api-token"), "a-token-of-this-test");
// No deployment name (nothing here may stop a container), and no address of the office: every service is a closed port.
const shut = "http://127.0.0.1:9";
const child = spawn(process.execPath, [process.argv[2] || join(here, "server.mjs")], { cwd: home, stdio: ["ignore", "pipe", "pipe"],
  env: { PATH: process.env.PATH, HOME: home, DSH_HOME: home, DSH_OFFICE_ROOT: join(here, "../../.."), DEPLOYMENT_NAME: "",
    CONNECTIONS_URL: shut, BINA_DS_ADAPTER_PORT: String(port) } });
let out = "", ended = null;
child.stdout.on("data", (b) => (out += b)); child.stderr.on("data", (b) => (out += b));
child.on("exit", (code, signal) => (ended = signal || code));
let answered = 0;
for (const until = Date.now() + 20_000; !answered && ended === null && Date.now() < until;) {
  try { answered = (await fetch(`http://127.0.0.1:${port}/v1/health`, { signal: AbortSignal.timeout(5000) })).status; }
  catch { await new Promise((r) => setTimeout(r, 150)); }
}
// …and at the office's one health address, with no token: what the container's own healthcheck asks (G134)
const healthz = answered ? await fetch(`http://127.0.0.1:${port}/healthz`, { signal: AbortSignal.timeout(5000) }).then((r) => r.status, String) : 0;
const died = ended;
if (died === null) await new Promise((r) => { child.on("exit", r); child.kill("SIGKILL"); });
rmSync(home, { recursive: true, force: true });
if (!answered) { console.error(`FAIL the door did not answer (ended: ${died})\n${out.slice(-1500)}`); process.exit(1); }
if (healthz !== 200) { console.error(`FAIL /healthz answered ${healthz}`); process.exit(1); }
console.log(`ok   the door starts and answers (${answered})\nPASS`);
