// The labels a person reads on the timeline are said in the DGO's language (DGO-3313).
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { officeEnv } from "./office.mjs";

for (const [active, turn] of [["en", "Turn 3"], ["he", "סבב 3"], ["", "סבב 3"]]) {
  test(`a turn's bar, the language being «${active || "unsaid"}»`, async () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "lang-"));
    try {
      if (active) {
        fs.mkdirSync(path.join(root, ".generated/registry"), { recursive: true });
        fs.writeFileSync(path.join(root, ".generated/registry/locale.json"), JSON.stringify({ active, default: "he" }));
      }
      const { execFileSync } = await import("node:child_process");
      const src = `import { L } from ${JSON.stringify(new URL("../identity.mjs", import.meta.url).href)}; process.stdout.write(L("סבב", "Turn") + " 3");`;
      const out = execFileSync(process.execPath, ["--input-type=module", "-e", src], { env: { ...process.env, ...officeEnv(root) } });
      assert.equal(String(out), turn);
    } finally { fs.rmSync(root, { recursive: true, force: true }); }
  });
}
