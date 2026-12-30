// settings-view.mjs — the settings as they are in force, who set each, and what in them is wrong (DGO-4613, r22).
//
//   node adapter/settings-view.mjs            {"wrong": [...], "entries": [{id, name, off, by}], "machine": {…}} as JSON;
//                                             machine: the parts of the saved providers no person wrote (tools/llm-routes.mjs)
//   node adapter/settings-view.mjs --tell     the same check after a start: what is wrong goes to the office's notices
//
// The harness composes its settings from layers: its own bundles, the office's profile (in git), and the file on the
// volume that the screens and the model routes write to. It can print the outcome (`dsh --dump-config`), with the layers
// that touched each part, and it says a setting that fits nothing in one line of its log, where nobody reads it.
// Values are not given here, only names: a provider's address or key has no business in a view. A preset's own parts
// are inside its entry and are not listed one by one; what is wrong in them is said like the rest.
import { execFile } from "node:child_process";
import { readFileSync } from "node:fs";

const ARGS = process.env.DSH_CONFIG_ARGS_FILE || "/tmp/dsh-config-args", CWD = "/opt/bina/harness/profile";

/** The layer behind a path the harness names. */
export const layerOf = (from) => (/\/profiles\/[^/]+\/cordis\.(patch\.)?ya?ml$/.test(from) ? "saved" : from.startsWith("/") ? "office" : "harness");

/** The printed settings → [{id, name, off, by}], the top-level entries in their order; `by`: the layers, the last one last. */
export function entriesOf(text) {
  const out = []; let by = ["harness"], now = null;
  for (const line of text.split("\n")) {
    const head = /^# == (.*)$/.exec(line);
    if (head) { const [from, patched] = head[1].split(", patched by "); by = [...new Set([from, ...(patched ? patched.split(", ") : [])].map((x) => layerOf(x.trim())))]; now = null; continue; }
    const id = /^- id: (.+)$/.exec(line);
    if (id) { now = { id: id[1].replace(/^['"]|['"]$/g, ""), name: "", off: false, by }; out.push(now); continue; }
    if (!now) continue;
    const name = /^ {2}name: (.+)$/.exec(line), off = /^ {2}disabled: (.+)$/.exec(line);
    if (name) now.name = name[1].replace(/^['"]|['"]$/g, "");
    if (off) now.off = off[1] === "true" ? true : off[1] === "false" ? false : "asks";        // decided at the start, by a condition
  }
  return out;
}

/** What the harness complained of, one line each, without its own name before it; a value it quotes does not go on. */
export const wrongOf = (err) => [...new Set(err.split("\n").filter((l) => /^dsh: /.test(l)).map((l) => l.replace(/^dsh: (?:warning: )?/, "").trim()
  .replace(/([\w-]*(?:key|token|secret|password)[\w-]*["']?\s*[:=]\s*)\S.*$/i, "$1…").replace(/(?<![\w/.-])(?=[\w+=-]*\d)[\w+=-]{20,}(?![\w/.-])/g, "…")))];

function machineParts(file = `${process.env.DSH_HOME || "/data/dsh"}/settings-machine.json`) {
  try { return JSON.parse(readFileSync(file, "utf8")); } catch { return {}; }
}

export function view({ args = readFileSync(ARGS, "utf8").split("\n").filter(Boolean), cwd = CWD, run = execFile } = {}) {
  return new Promise((done) => run(args[0], [...args.slice(1), "--dump-config"], { cwd, timeout: 180000, maxBuffer: 16 << 20 }, (e, out, err) => {
    // not read is not wrong: on a busy machine the harness may be too slow to answer, and nobody is called for that
    if (e) done({ wrong: [], entries: [], failed: e.killed ? "no answer in time" : wrongOf(String(err || ""))[0] || `ended with ${e.code ?? "an error"}` });
    else done({ wrong: wrongOf(String(err || "")), entries: entriesOf(String(out)), machine: machineParts() });
  }));
}

/** The notice for the office: always one row, replaced by the next (`source_id`). Nothing wrong: the row that said so is
 *  closed, already read (DGO-2111). */
export function noticeOf(wrong, app = "azaria") {
  if (!wrong.length) return { source: app, source_id: "settings-wrong", level: "info", link: "/#/m/bina", meta: { state: "resolved" },
    title: "ההגדרות של עזריה תופסות", body: "כל הגדרה תואמת לרכיב קיים.", title_en: "Azaria's settings are in force", body_en: "Every setting fits a part that exists." };
  const lines = wrong.slice(0, 5).join("\n");
  return { source: app, source_id: "settings-wrong", level: "warning", link: "/#/m/bina",
    title: "עזריה: יש הגדרה שלא תופסת", body: `${wrong.length === 1 ? "הגדרה אחת" : `${wrong.length} הגדרות`} של עזריה לא תואמות לשום רכיב, ולכן אין להן השפעה:\n${lines}`,
    title_en: "Azaria: a setting has no effect", body_en: `These settings of Azaria fit no part of it, so they do nothing:\n${lines}` };
}

if (process.argv[1] && import.meta.url === new URL(`file://${process.argv[1]}`).href) {
  const v = await view();
  if (v.failed) console.error(`settings: not read — ${v.failed}`);
  if (process.argv[2] === "--tell") {
    for (const w of v.wrong) console.error(`settings: WRONG — ${w}`);
    const n = v.failed ? null : noticeOf(v.wrong, process.env.DGO_APP_ID || "azaria");
    if (n) await fetch("http://notifications:8977/api/notifications", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(n), signal: AbortSignal.timeout(10000) }).catch((e) => console.error(`settings: the notice was not sent (${e.message})`));
  } else console.log(JSON.stringify(v));
}
