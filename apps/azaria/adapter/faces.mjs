// faces.mjs — which model each face of Azaria answers on, in one place (DGO-4344).
//
// The owner, 2026-12-27: «יכולים לקבוע בכל רגע נתון בהגדרות על איזה מודל כל אחד מהפנים של עזריה (בסשן, בקבוצה, בווידגט,
// בלחיצה, בלייב, וכו)». The faces: `chat` (a conversation in Azaria's app), `widget` (the bubble of the console's home),
// `press` (the phone's assistant button), `group` (azaria-group), `live` (scripts/azaria-live.py) — and `default`, which
// a face follows until it is given a model of its own. One read (GET /v1/faces, `faces` of GET /ui/models) and one write
// (PUT /v1/faces, POST /ui/model) serve the settings, `dgo azaria faces` and Live's guard.
//
// A choice is {engine: "azaria", provider, model, effort?} | {engine: "claude", app, model?, effort?}; as read, a face
// that follows carries the default's own fields and `follow: true`. Where each is kept:
//   default   the harness's default model, or — on Claude — the office's engine file (engine.mjs)
//   the rest  that file's `faces`
//   group     azaria-group's own setting (azaria.model / azaria.effort), which its «/model» command writes too: this
//             file writes it through that app's API and remembers what it wrote, so a model set from the group itself is
//             read as the group's own choice. A group that follows is written again when the default changes.
import { FACES } from "./engine.mjs";

const LIVE_START = { engine: "claude", app: "bina-claude" };        // what Live opened on before anyone chose
const GROUP_LEVELS = new Set(["low", "medium", "high", "xhigh", "max"]);     // relay/efforts.py NAMES
const GROUP_LEVEL = "xhigh";                                        // …and its DEFAULT

const refuse = (status, code, message) => Object.assign(new Error(message), { status, code });

export function createFaces({ engines, rpc, setOfficeModel, apps, groupUrl = process.env.AZARIA_GROUP_URL || "http://azaria-group:8080", readMs = 3000 }) {
  const catalog = () => rpc("session/modelCatalog", {}, 20000).catch(() => null);

  async function group(method, p, body) {
    const r = await fetch(groupUrl + p, { method, signal: AbortSignal.timeout(method === "GET" ? readMs : 10000),
                                          ...(body ? { headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {}) });
    const doc = await r.json().catch(() => null);
    if (!r.ok) throw refuse(502, "group", (doc && doc.detail) || `azaria-group answered ${r.status}`);
    return doc;
  }
  // a choice as the group's setting spells it: «claude/<model>» in a Claude app, «<provider>/<model>» on the harness
  const wordOf = (c) => (c.engine === "claude" ? (c.model ? `claude/${c.model}` : "opus") : `${c.provider}/${c.model}`.toLowerCase());
  const levelFor = (c) => (GROUP_LEVELS.has(c.effort) ? c.effort : "");
  const groupWrite = (c) => {
    if (c.engine === "azaria" && !(c.provider && c.model)) throw refuse(502, "group", "the default model could not be read; nothing was changed");
    return group("POST", "/api/settings", { azaria: { model: wordOf(c), effort: levelFor(c) } });
  };

  // the group's setting as a choice. A short name («ds», «opus») is read off the group's own list of them, whose line
  // ends with the model: «DeepSeek · deepseek-flash». A word nothing here knows is given as it stands (`word`).
  function groupRead(st, def, groups, harness) {
    const az = st?.settings?.azaria;
    if (!az) return null;
    const word = String(az.model || "opus"), effort = az.effort || GROUP_LEVEL, wrote = engines.face("group");
    const is = (c) => c && wordOf(c) === word && (levelFor(c) || GROUP_LEVEL) === effort;
    if (wrote?.follow && is(def)) return { ...def, follow: true };
    if (wrote && !wrote.follow && is(wrote)) return wrote;
    const app = (wrote?.engine === "claude" && wrote.app) || engines.current().app || LIVE_START.app;
    // Azaria herself, on whatever the harness runs by default
    if (word === "off" || word === "azaria") return { engine: "azaria", ...(harness?.provider ? { provider: harness.provider, model: harness.model } : {}), word };
    if (word.startsWith("claude/")) return { engine: "claude", app, model: word.slice(7), effort };
    const line = String((st.models || []).find((m) => m.v === word)?.d || ""), cut = line.lastIndexOf(" · ");
    const [who, id] = cut < 0 ? word.split(/\/(.*)/s) : [line.slice(0, cut), line.slice(cut + 3)];
    if (who === "Claude") return { engine: "claude", app, model: id, effort };
    const holds = (g) => (g.models || []).find((m) => m.id.toLowerCase() === String(id || "").toLowerCase());
    const g = groups.find((x) => (x.id.toLowerCase() === who || x.name === who) && holds(x)) || groups.find(holds);
    return g ? { engine: "azaria", provider: g.id, model: holds(g).id, effort } : { engine: "azaria", word };
  }

  // {default, chat, widget, press, group, live}; `group` is null where the office has no group, or it does not answer
  async function read(cat) {
    const [doc, st] = await Promise.all([cat || catalog(), group("GET", "/api/status").catch(() => null)]);
    const cur = engines.current(), d = doc?.default;
    const def = cur.engine === "claude" ? cur
      : { engine: "azaria", ...(d?.provider ? { provider: d.provider, model: d.model, ...(d.reasoningEffort ? { effort: d.reasoningEffort } : {}) } : {}) };
    const own = (name) => { const f = engines.face(name) || (name === "live" ? LIVE_START : { follow: true }); return f.follow ? { ...def, follow: true } : f; };
    return { default: def, ...Object.fromEntries(FACES.map((n) => [n, n === "group" ? groupRead(st, def, doc?.groups || [], d) : own(n)])) };
  }

  // the choice asked for, checked against what the office really has
  async function checked(b) {
    if (b?.engine === "claude") {
      if (!apps().some((a) => a.id === b.app)) throw refuse(404, "no-app", `the office has no Claude app «${b.app || ""}»`);
      const has = b.model ? await engines.catalogOf(b.app) : null;    // an app that does not answer is asked at the first message
      if (has && !has.some((m) => m.id === b.model)) throw refuse(400, "model", `${b.app} offers no ${b.model}`);
      return { engine: "claude", app: b.app, ...(b.model ? { model: b.model } : {}), ...(b.effort ? { effort: b.effort } : {}) };
    }
    if (b?.engine !== "azaria" || !b.provider || !b.model) throw refuse(400, "model", "name a model: engine «azaria» with provider and model, or «claude» with app");
    const m = (await catalog())?.groups?.find((g) => g.id === b.provider)?.models?.find((x) => x.id === b.model);
    if (!m) throw refuse(400, "model", `the catalog holds no ${b.provider}/${b.model}`);
    if (b.effort && !(m.reasoning?.efforts || []).some((e) => e.id === b.effort)) throw refuse(400, "model", `${b.provider}/${b.model} has no thinking level «${b.effort}»`);
    return { engine: "azaria", provider: b.provider, model: b.model, ...(b.effort ? { effort: b.effort } : {}) };
  }

  // {face, …choice} or {face, follow: true}; no face, or «default», is the default. → what read() says after it
  async function set(b) {
    const name = String(b?.face || "default");
    if (name !== "default" && !FACES.includes(name)) throw refuse(400, "face", `face is one of default, ${FACES.join(", ")}`);
    const was = await read();
    if (name === "default") {
      const c = await checked(b);
      if (c.engine === "claude") engines.choose(c);
      else { await setOfficeModel(c); engines.choose({ engine: "azaria" }); }
      if (was.group?.follow) await groupWrite(c);
    } else {
      const c = b.follow ? { ...was.default, follow: true } : await checked(b);
      if (name === "group") {
        if (!was.group) throw refuse(502, "group", "azaria-group does not answer; nothing was changed");
        await groupWrite(c);
      }
      engines.setFace(name, c);
    }
    return read();
  }

  return { read, set };
}
