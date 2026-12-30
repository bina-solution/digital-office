// office-effort.mjs — the thinking level of a session opened with none named (DGO-3976, msg 7139: «חייב שברמת המוצר ברירת
// מחדל מתחיל אקסטרה ואפשר לנהל הכל מעזריה»): the group's `azaria.effort`, the one setting Azaria manages and «קלוד דסקטופ»
// opens on too; empty, or the group not here: xhigh («Extra»), the product's own. Measured 2026-12-30: with none passed
// the CLI opens on its model's own recommended level, and nothing said so — 4 of the 7 processes that ran, the group's
// lanes among them. The last word read is kept on disk, so a restart whose first read fails opens on it.
import fs from "node:fs";
import path from "node:path";

const ORDER = ["max", "xhigh", "high", "medium", "low"];
export const DEFAULT_EFFORT = "xhigh";

// the level `word` on a model of the CLI's catalog: one it has not is the nearest below it, else its lowest; a model that
// takes none gets none; a model the catalog does not hold, or a catalog that lists no levels at all: the level itself
export function effortOn(word, model, models = []) {
  const want = ORDER.includes(word) ? word : DEFAULT_EFFORT, id = String(model || "default").replace(/\[1m\]$/i, "");
  if (!models.some((m) => Array.isArray(m.supportedEffortLevels) && m.supportedEffortLevels.length)) return want;
  const m = models.find((x) => x.value === id) || models.find((x) => x.resolvedModel === id);
  if (!m) return want;
  const have = m.supportedEffortLevels || [];
  return ORDER.slice(ORDER.indexOf(want)).find((e) => have.includes(e)) || ORDER.findLast((e) => have.includes(e)) || null;
}

export function createOfficeEffort({ url, stateDir, everyMs = 20000, log = () => {} }) {
  const file = path.join(stateDir, "office-effort.json"), on = !!url && url !== "off";
  let word = "", failed = false;
  if (on) try { word = String(JSON.parse(fs.readFileSync(file, "utf8")).effort || ""); } catch { /* never read yet */ }
  async function read() {
    if (!on) return;
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(5000) });
      if (!r.ok) throw new Error(`it answered ${r.status}`);
      const az = (await r.json()).azaria;
      if (!az || typeof az !== "object") throw new Error("it names no azaria settings");
      const now = ORDER.includes(az.effort) ? az.effort : "";
      failed = false;
      if (now === word) return;
      log(`new sessions open on ${now || DEFAULT_EFFORT} (was ${word || DEFAULT_EFFORT})`);
      word = now;
      fs.writeFileSync(file + ".tmp", JSON.stringify({ effort: word }));
      fs.renameSync(file + ".tmp", file);
    } catch (e) {
      if (!failed) log(`the DGO's thinking level was not read, sessions open on ${word || DEFAULT_EFFORT}: ${e.message}`);
      failed = true;
    }
  }
  if (on) { read(); setInterval(read, everyMs).unref(); }
  return { word: () => word || DEFAULT_EFFORT, read };
}
