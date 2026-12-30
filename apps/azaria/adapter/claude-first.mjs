// claude-first.mjs — one reminder in every DGO: connect «קלוד קוד» and make it Azaria's default, instead of «קלוד דסקטופ»
// (the owner, msg 9222, 2026-12-28; DGO-4636).
//
// It is Azaria's, not the app's: a DGO that takes a new version does not have «קלוד קוד» installed, and an app that is not
// there cannot ask for itself. ONE row on the notice board, under one id, that says the step that is next — install,
// sign in, choose as the default — and closes itself when the default is «קלוד קוד». It is posted when the step CHANGES,
// never on a clock (a row posted again comes back unread), and once it was reached nothing is said again: a person who
// then chooses another default chose it. Nothing here moves the default (no model or provider moves by itself).
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";

export const APP = "claude-code";
const EVERY_MS = 15 * 60 * 1000, FIRST_MS = 2 * 60 * 1000;

const TITLE = "לחבר את «קלוד קוד» ולקבוע אותו כברירת המחדל של עזריה";
const TITLE_EN = "Connect Claude Code and make it Azaria's default";
export const STEPS = {
  install: { link: "/#/m/app-management",
    body: "«קלוד קוד» מחליף את «קלוד דסקטופ» כספק של עזריה. הצעד הבא: להתקין אותו במסך «יישומים».",
    body_en: "Claude Code replaces Claude Desktop as Azaria's provider. Next: install it on the Apps screen." },
  connect: { link: `/#/m/${APP}`,
    body: "«קלוד קוד» מותקן. הצעד הבא: ללחוץ במסך שלו על «חבר את חשבון Claude». זה לוקח כ-20 שניות.",
    body_en: "Claude Code is installed. Next: press «Connect the Claude account» on its screen. It takes about 20 seconds." },
  default: { link: "/#/m/bina",
    body: "«קלוד קוד» מחובר. הצעד האחרון: לבחור בו כברירת המחדל, בהגדרות של עזריה.",
    body_en: "Claude Code is connected. Last step: choose it as the default, in Azaria's settings." },
  done: { link: "/#/m/bina", body: "«קלוד קוד» הוא ברירת המחדל של עזריה.", body_en: "Claude Code is Azaria's default." },
};

// is the app there, and signed in → "absent" | "out" | "in" | null (it did not answer: not known, nothing is said on it)
export async function probeApp(url = `http://${APP}:3091/v1/health`) {
  try {
    const r = await fetch(url, { signal: AbortSignal.timeout(8000) });
    const { login } = await r.json();
    return login && login.known ? (login.logged_in ? "in" : "out") : null;
  } catch (e) {
    return e?.cause?.code === "ENOTFOUND" ? "absent" : null;
  }
}

export async function postNotice(n, base = process.env.NOTIFICATIONS_URL || "http://notifications:8977") {
  const r = await fetch(`${base.replace(/\/+$/, "")}/api/notifications`, { method: "POST", headers: { "content-type": "application/json" },
                                                                         signal: AbortSignal.timeout(10000), body: JSON.stringify(n) });
  if (!r.ok) throw new Error(`notifications answered ${r.status}`);
}

export function createClaudeFirst({ current, home, probe = probeApp, notify = postNotice, log = () => {} }) {
  const file = path.join(home, "claude-first.json");
  const kept = () => { try { return JSON.parse(readFileSync(file, "utf8")) || {}; } catch { return {}; } };
  let absent = 0;

  async function check() {
    const { step: said } = kept();
    if (said === "done") return "done";
    const cur = current(), chosen = cur.engine === "claude" && cur.app === APP, app = await probe();
    // a container that is being replaced has no name for a moment: «not installed» is said on the second reading
    absent = app === "absent" ? absent + 1 : 0;
    const step = app === "in" ? (chosen ? "done" : "default") : app === "out" ? "connect" : absent > 1 ? "install" : null;
    if (!step || step === said) return said || null;
    if (step !== "done" || said) {                         // one that never had to be asked is not told it is done
      const { link, body, body_en } = STEPS[step];
      await notify({ source: "azaria", source_id: "claude-code-first", level: "warning", title: TITLE, title_en: TITLE_EN, body, body_en, link,
                     meta: { app: "azaria", step, ...(step === "done" ? { state: "resolved" } : {}) } });
    }
    mkdirSync(home, { recursive: true });
    writeFileSync(`${file}.tmp`, JSON.stringify({ step, at: new Date().toISOString() }) + "\n");
    renameSync(`${file}.tmp`, file);
    return step;
  }

  function start(firstMs = FIRST_MS, everyMs = EVERY_MS) {
    const run = () => check().catch((e) => log(`claude-first: ${e.message}`));
    setTimeout(run, firstMs).unref();
    setInterval(run, everyMs).unref();
  }
  return { check, start };
}
