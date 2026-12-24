// released.mjs — an office that goes back to a version without this app gets its agent back (DGO-4070).
//
// azaria took the agent's host port, hosts and tile over from bina-ds. An update that is rolled back past that change
// resets the checkout to a version that knows bina-ds alone and runs ITS bring-up, which removes no container it does
// not know: this one would go on holding 127.0.0.1:3081, the old agent's container would be made and never started, and
// the office would be left with an agent no address of that version leads to. No code of the new version runs after the
// reset but what is already running — so this container watches its own folder in the checkout, and when the app is
// gone from it, stops itself and its helper. A stop by hand is kept by `unless-stopped`; the next version that has the
// app starts both again. Nothing polls: the folder's own events say it (fs.watch), and one look at the start.
import { existsSync, watch } from "node:fs";
import { spawn } from "node:child_process";
import { join } from "node:path";

/** The app left the checkout: its manifest is gone while the office's own command is there (a checkout, not an empty mount). */
export const gone = (office) => (existsSync(join(office, "dgo")) || existsSync(join(office, "bbox")))   // bbox: before 0.4, until cli-108
  && !existsSync(join(office, "apps", "azaria", "app.json"));

const dockerStop = (names) => new Promise((done) => {
  const p = spawn("docker", ["stop", ...names], { stdio: ["ignore", "ignore", "inherit"] });
  p.on("error", (e) => { console.error(`released: docker did not start: ${e.message}`); done(false); });
  p.on("close", (code) => done(code === 0));
});

/** watchRelease — returns a function that ends the watch. `settle` is how long the app must be gone: a checkout that
 *  is being written removes a file and puts it back. */
export function watchRelease({ office, names, settle = 10_000, stop = dockerStop, log = console.log }) {
  let timer = null, ended = false, watcher = null;
  const look = () => {
    if (timer || ended || !gone(office)) return;
    timer = setTimeout(async () => {
      timer = null;
      if (ended || !gone(office)) return;
      log(`released: this office's version has no azaria any more — stopping ${names.join(" and ")}, so the agent it does have gets the port`);
      if (await stop(names)) { ended = true; watcher?.close(); }
    }, settle);
  };
  try {
    watcher = watch(join(office, "apps", "azaria"), look);
    watcher.on("error", (e) => log(`released: the app's folder is not watched: ${e.message}`));
  } catch (e) { log(`released: the app's folder is not watched: ${e.message}`); }
  look();
  return () => { ended = true; clearTimeout(timer); watcher?.close(); };
}

// Run by itself (entrypoint.sh): once at the start — a container that comes back on a checkout without the app does not
// serve at all — and as the watch, if the adapter that holds it has died while the harness goes on.
if (process.argv[1] && import.meta.url === new URL(`file://${process.argv[1]}`).href) {
  const office = process.env.DSH_OFFICE_ROOT || "/workspace/office", dn = process.env.DEPLOYMENT_NAME || "";
  const names = [`azaria-${dn}`, `azaria-llm-routes-${dn}`];
  if (process.argv[2] === "--once") { if (dn && gone(office)) { console.log("released: this office's version has no azaria — stopping"); await dockerStop(names); } }
  else if (dn) watchRelease({ office, names });
}
