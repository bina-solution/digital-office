/* test_workflow_language.mjs — the item a recording gets in Projects is in the DGO's language, and the writer still
 * finds its own sections in it (DGO-3313: an American client's Projects held «פגישה · exf106 · …»).
 *
 *     node apps/meet/tests/test_workflow_language.mjs
 *
 * It runs the workflow's own «Write the Plane item» code against a Plane kept in memory. */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const TS = fs.readFileSync(path.join(HERE, "..", "blueprint/n8n/meetRecordings01.workflow.ts"), "utf8");
const codes = [...TS.matchAll(/jsCode: `((?:\\.|[^`\\])*)`/g)].map((m) => new Function("return `" + m[1] + "`")());
const WRITER = codes.find((c) => c.startsWith("// One recording, one Plane item"));
const PLAN = codes.find((c) => c.startsWith("// One run of the recordings' pipeline"));
const HEB = /[\u0590-\u05FF]/;
let bad = 0;
const check = (name, ok, detail) => { if (!ok) bad++; console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok || !detail ? "" : `\n        ${detail}`}`); };

function plane() {
  const db = { project: { id: "p1", identifier: "MEET", name: "פגישות" }, issue: null, sent: [],
    labels: [{ id: "l1", name: "הקלטה" }, { id: "l2", name: "תומלל" }, { id: "l3", name: "אין דיבור" }] };
  const helpers = { httpRequest: async ({ method, url, body }) => {
    if (url.includes("/api/notifications")) return {};
    const p = url.split("/workspaces/bina")[1].split("?")[0];
    if (method !== "GET") db.sent.push([method, p, body]);
    if (p === "/projects/") return { results: [db.project] };
    if (p === "/projects/p1/") return Object.assign(db.project, body);
    if (p === "/projects/p1/labels/") return { results: db.labels };
    const l = /labels\/(l\d)\/$/.exec(p);
    if (l) return Object.assign(db.labels.find((x) => x.id === l[1]), body);
    if (p.endsWith("/issue-attachments/")) return method === "GET" ? [] : Promise.reject(new Error("status code 400"));
    if (method === "GET") { if (!db.issue) throw new Error("status code 404"); return structuredClone(db.issue); }
    db.issue = Object.assign(db.issue || { id: "i1", sequence_id: 7, external_id: body.external_id, external_source: body.external_source }, body);
    return structuredClone(db.issue);
  } };
  return { db, write: (src) => new Function("$getWorkflowStaticData", "$", "return (async function () {" + WRITER + "}).call(this)")
    .call({ helpers }, () => ({}), () => ({ item: { json: src } })) };
}
const base = { key: "k1", plane_api: "x", rev: 5, kind: "speech", duration: 600, order: ["en", "he"], en_language: "en", models: { en: { name: "whisper", rtf: 4 } },
  rec: { room: "exf106", started: "2026-10-28 19:16", session: "s", file: "a.mp4", audio: "a.ogg", bytes: 1, audio_bytes: 1, video_url: "https://x/y", silences: [[60, 200]] },
  en_lines: "[00:01] we said Room: and Recording", he_lines: null, he_pending: true };

for (const language of ["en", "he", null]) {
  const at = plane(), tag = `[${language}]`;
  let out = await at.write({ ...base, language });
  check(`${tag} the item was written`, out.json.issue === "MEET-7", JSON.stringify(out.json));
  const first = at.db.issue.description_html;
  if (language === "en") {
    check(`${tag} no Hebrew in the item`, !HEB.test(first + at.db.issue.name), first.replace(/[^\u0590-\u05FF ]+/g, "|").slice(0, 300));
    check(`${tag} the labels and the project are in English`, !HEB.test(at.db.project.name + at.db.labels.map((l) => l.name).join()), JSON.stringify(at.db.labels));
  } else {
    check(`${tag} the item is as it was`, first.includes("<h2>הקלטה</h2>") && at.db.issue.name.startsWith("פגישה · ") && at.db.project.name === "פגישות", first.slice(0, 200));
    check(`${tag} nothing was renamed`, !at.db.sent.some((s) => s[0] === "PATCH" && /labels|projects\/p1\/$/.test(s[1])));
  }
  check(`${tag} its labels are the recording's and the transcript's`, at.db.issue.labels.join() === "l1,l2", at.db.issue.labels.join());
  // the plan reads the pending line
  const readBack = new Function(PLAN.match(/const FAILED_MARK[^\n]*/)[0] + PLAN.match(/const HE_LOST[\s\S]*?const IN_ENGLISH[\s\S]*?\]\];/)[0]
    + "return (html) => { for (const w of IN_ENGLISH) html = html.split(w[1]).join(w[0]); return html.includes(HE_TITLE + '<p>' + PENDING_HE); };")();
  check(`${tag} the plan sees that the Hebrew transcript is still to come`, readBack(first));
  // the Hebrew pass comes back: it replaces the pending line, once, and the owner's own words stay
  at.db.issue.description_html = first.replace("</ul>", "</ul><p>my note</p>");
  out = await at.write({ ...base, language, touch: "hebrew", he_pending: false, he_lines: "[00:02] שלום לכם", models: { he: { name: "ivrit" } } });
  const then = at.db.issue.description_html;
  check(`${tag} the Hebrew transcript took the pending line's place`, out.json.touched === "hebrew" && then.includes("שלום לכם")
    && !/still being made|עוד בהכנה/.test(then) && then.split("(ivrit.ai)</h2>").length === 2, then.slice(0, 900));
  check(`${tag} what a person added stays, and so do the first transcript's words`, then.includes("my note") && then.includes("we said Room: and Recording"));
  if (language === "en") check(`${tag} only the transcript itself is in Hebrew`, !HEB.test(then.replace("שלום לכם", "")), then.replace(/[^\u0590-\u05FF ]+/g, "|").slice(0, 200));
}
// a recording that failed: read back as failed
const at = plane();
await at.write({ ...base, language: "en", kind: "silent", en_lines: null, he_pending: false, error: "התמלול נכשל בשני המודלים (ניסיונות: 3, 3)", retry: true });
check("[en] a failed recording says so in English", at.db.issue.description_html.includes("The transcription was not finished: Transcription failed in both models")
  && !HEB.test(at.db.issue.description_html), at.db.issue.description_html.slice(0, 500));
console.log(bad ? `\n${bad} failing` : "\nall passed");
process.exit(bad ? 1 : 0);
