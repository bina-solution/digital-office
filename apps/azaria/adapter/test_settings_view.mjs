// The settings in force: each part with who set it, no value of it, and a setting that fits nothing is said (DGO-4613, r22).
// With the harness at hand (the azaria image) its own settings are read too, and none of the office's may be wrong.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { entriesOf, noticeOf, view, wrongOf } from "./settings-view.mjs";

const text = `# == @deepseek-ai/dsh-base
- id: llm
  name: '@x/llm'
# == @deepseek-ai/dsh-base, patched by @deepseek-ai/dsh-web-app, /opt/bina/harness/profile/cordis.patch.yml
- id: hmr
  name: '@x/hmr'
  disabled: true
  config:
    - id: inside
# == @deepseek-ai/dsh-base, patched by /data/dsh/profiles/bina/cordis.patch.yml
- id: routes
  disabled: !!js '!ctx.get(1)'
  config:
    apiKey: SECRET-WORD
`;
assert.deepEqual(entriesOf(text), [
  { id: "llm", name: "@x/llm", off: false, by: ["harness"] },
  { id: "hmr", name: "@x/hmr", off: true, by: ["harness", "office"] },
  { id: "routes", name: "", off: "asks", by: ["harness", "saved"] }]);

const err = 'dsh: [/p.yml] patch: entry "gone" not found\nplugin: hello\ndsh: warning: 1 entry did not activate\ndsh: [/p.yml] patch: entry "gone" not found\n';
assert.deepEqual(wrongOf(err), ['[/p.yml] patch: entry "gone" not found', "1 entry did not activate"]);
const seen = await view({ args: ["dsh", "--profile", "bina"], run: (cmd, args, _o, cb) => { assert.deepEqual([cmd, args], ["dsh", ["--profile", "bina", "--dump-config"]]); cb(null, text, err); } });
assert.equal(seen.entries.length, 3); assert.ok(!JSON.stringify(seen).includes("SECRET-WORD"));
const fell = await view({ args: ["dsh"], run: (_c, _a, _o, cb) => cb(Object.assign(new Error("Command failed: dsh"), { killed: true }), "", "") });
assert.deepEqual(fell, { wrong: [], entries: [], failed: "no answer in time" });          // too slow is not a wrong setting
const quoted = wrongOf('dsh: [/p.yml] bad value apiKey: sk-abc\ndsh: bad header "Bearer4f9a8b7c6d5e4f3a2b1c0d"\ndsh: [/opt/bina/harness/profile/agent-presets/azaria/preset.patch.yml] patch: entry "tool-x1" not found\n');
assert.deepEqual(quoted, ["[/p.yml] bad value apiKey: …", 'bad header "…"', '[/opt/bina/harness/profile/agent-presets/azaria/preset.patch.yml] patch: entry "tool-x1" not found']);
assert.equal(noticeOf([]).meta.state, "resolved"); assert.equal(noticeOf([]).source_id, noticeOf(["a"]).source_id);
assert.match(noticeOf(["a", "b"]).body, /^2 הגדרות/); assert.equal(noticeOf(["a"]).source_id, "settings-wrong");

const here = new URL("../harness/", import.meta.url).pathname, bin = "/opt/bina/harness/profile/node_modules/.bin/dsh";
assert.match(readFileSync(`${here}entrypoint.sh`, "utf8"), /> \/tmp\/dsh-config-args[^]*settings-view\.mjs --tell/);
if (existsSync(bin)) {
  // a home of its own, laid out as entrypoint.sh does, so the office's saved settings are not in it
  const home = mkdtempSync(path.join(tmpdir(), "settings-")), dir = path.join(home, "profiles", "bina"), from = "/opt/bina/harness/profile";
  mkdirSync(dir, { recursive: true });
  const presets = readdirSync(`${here}profile/agent-presets`).map((p) => `${here}profile/agent-presets/${p}/preset.patch.yml`).filter(existsSync).flatMap((p) => ["--patch", p]);
  assert.ok(presets.length >= 4, "the presets are read as entrypoint.sh gives them");
  for (const f of readdirSync(from)) if (!f.startsWith("cordis.")) symlinkSync(path.join(from, f), path.join(dir, f));
  writeFileSync(path.join(dir, "cordis.patch.yml"), "[]\n"); process.env.DSH_HOME = home;
  const real = await view({ args: [bin, "--profile", "bina", "--patch", `${here}profile/cordis.patch.yml`, ...presets] });
  rmSync(home, { recursive: true, force: true });
  assert.deepEqual(real.wrong, []);
  assert.ok(real.entries.length > 100, `${real.entries.length} entries`);
  assert.ok(real.entries.some((e) => e.id === "turn-undo" && e.by.includes("office")));
  console.log(`settings: ${real.entries.length} parts, ${real.entries.filter((e) => e.by.includes("office")).length} set by the office, none wrong`);
} else console.log("settings: the harness is not here; its own settings were not read");
console.log("test_settings_view: PASS");
