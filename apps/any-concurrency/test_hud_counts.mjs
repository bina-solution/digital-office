#!/usr/bin/env node
/* test_hud_counts.mjs — «רץ עכשיו» counts running work, never a work item's state.
 *
 *     node apps/any-concurrency/test_hud_counts.mjs
 *
 * Seen on the HP (2026-11-28, DGO-2657, C25): «רץ עכשיו» read 388, and 305 of them were Plane items «בתהליך», one
 * open `plane` span each. `hudCounts()` (static/index.html) leaves them out and counts them for «משימות בעבודה».
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const DIR = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(DIR, "static", "index.html"), "utf8");
const grab = (re, what) => {
  const m = src.match(re);
  if (!m) { console.log(`FAIL  ${what} is not in static/index.html`); process.exit(1); }
  return m[0];
};
const hudCounts = new Function("w", "now", [
  grab(/const WORK_SRC=[^\n]*\n/, "WORK_SRC"),
  grab(/function hudCounts\(w,now\)\{[\s\S]*?\n\}/, "hudCounts"),
  "return hudCounts(w,now);",
].join("\n"));

const NOW = Date.UTC(2026, 10, 28, 11, 5), DAY = 864e5;
const span = (src, status, ageDays) => ({ src, status, s: NOW - ageDays * DAY });
const spans = [
  span("bina_claude", "running", 0.1), span("browser42", "running", 0.2), span("docker", "running", 3),
  span("docker", "success", 0.1), span("plane", "success", 9),
  span("plane", "running", 0.5), span("plane", "running", 3), span("plane", "running", 12), span("plane", "running", 40),
];
let failed = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
};
check("work items are not «רץ עכשיו»; two of four are older than a week", hudCounts(spans, NOW),
      { run: 3, work: 4, workOld: 2 });
check("nothing in progress: both tiles are zero", hudCounts(spans.filter(s => s.status !== "running"), NOW),
      { run: 0, work: 0, workOld: 0 });
process.exit(failed ? 1 : 0);
