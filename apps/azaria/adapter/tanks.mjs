// tanks.mjs — what is left at every provider Azaria works with, as tanks for the bar of Sky City (msg 9469; the owner:
// «עזריה אחראי על לייצר את הפרוטוקול הזה של לדעת כמה קרדיט נשאר»).
//
//   GET /.well-known/world.json        {"schema": "world.v1", "tanks": "/.well-known/world-tanks.json"} (apps/skycity/giving.py)
//   GET /.well-known/world-tanks.json  {"tanks": [a group per provider, and per plan]} (apps/skycity/tanks.py says its shape)
//
// Only what a provider itself says is a number here: DeepSeek's balance (the same read as GET /v1/opening/balance), and of a
// Claude subscription how much of its week and of its five hours was used, which its app hears with every answer. A provider
// that has no such word is there and says so (`in: null`); one that refuses for lack of credit has nothing left; a model that
// runs on a computer of ours has no end (`of: null`). No key and no account's name leaves this door.
const FRESH_MS = 120000;
export const WORLD = "/.well-known/world.json", TANKS = "/.well-known/world-tanks.json";
const NAMES = { "deepseek-official": "DeepSeek", anthropic: "Claude API", glm: "GLM", "glm-coding": "GLM Coding", "google-gemini": "Gemini", google: "Gemini", openai: "OpenAI", openrouter: "OpenRouter" };
const local = (id) => /ollama|local/.test(id), safe = (id) => String(id).toLowerCase().replace(/[^a-z0-9.-]+/g, "-").slice(0, 50);

/** A Claude app's plan ({five_hour, seven_day…}: status, resets_at, utilization 0…1) → its tanks. A window that was reset
 *  since its number was heard is whole again; one never heard with a number is not a measurement. */
export function planTanks(plan, now = Date.now()) {
  const out = [];
  for (const [k, id, he, en] of [["seven_day", "week", "השבוע", "This week"], ["five_hour", "hours", "חמש שעות", "Five hours"]]) {
    const w = plan && plan[k]; if (!w) continue;
    const over = w.resets_at && Date.parse(w.resets_at) < now, used = over ? 0 : w.status === "rejected" ? 1 : w.utilization;
    out.push({ k: id, he, en, unit: "percent", of: 100, in: typeof used === "number" ? Math.round((1 - Math.min(1, Math.max(0, used))) * 1000) / 10 : null, left: true });
  }
  return out;
}

/** DeepSeek's answer → dollars left, or null when it said nothing readable. */
export function dollars(b) {
  const rows = b && Array.isArray(b.balance_infos) ? b.balance_infos : []; let sum = 0, any = false;
  for (const r of rows) { const n = Number(r.total_balance); if (r.currency === "USD" && Number.isFinite(n)) { sum += n; any = true; } }
  return any ? Math.max(0, sum) : null;
}

/** `catalog()`: {routableProviders, refusingProviders?}; `balance(id)`: {status, balance}; `plans()`: [{id, name, plan}] of the
 *  Claude apps that are signed in. Each is asked at most once in FRESH_MS, and one that does not answer takes nobody with it. */
export function createTanks({ catalog, balance = null, balances = [], plans = async () => [], clock = Date.now } = {}) {
  let at = 0, last = [], going = null, most = 0;
  const quiet = (p, or) => Promise.resolve().then(p).catch(() => or);
  async function read() {
    const [cat, claude] = await Promise.all([quiet(catalog, {}), quiet(plans, [])]), refuse = new Set((cat && cat.refusingProviders) || []);
    const ids = [...new Set([...((cat && cat.routableProviders) || []), ...refuse])], out = [];
    for (const c of claude || []) {
      const holds = planTanks(c.plan, clock()), left = holds.map((h) => h.in).filter((v) => v !== null);
      out.push({ id: `plan-${safe(c.id)}`, he: c.name || "Claude", en: c.name || "Claude", s: left.some((v) => v <= 10) ? "look" : "ok", holds: holds.length ? holds : [{ k: "week", he: "השבוע", en: "This week", unit: "percent", of: 100, in: null, left: true }] });
    }
    const own = ids.filter((id) => !local(id));
    for (const id of own) {
      const name = NAMES[id] || id, one = (t, more = {}) => out.push({ id: `credit-${safe(id)}`, he: name, en: name, s: "ok", ...more, holds: [{ k: "credit", he: "קרדיט", en: "Credit", left: true, ...t }] });
      const got = balance && balances.includes(id) ? await quiet(() => balance(id), null) : null, usd = got && got.status === 200 ? dollars(got.balance) : null;
      if (usd !== null) { most = Math.max(most, usd); one({ unit: "usd", of: most || null, in: usd }, usd < 1 ? { s: "look", why: "הקרדיט נגמר", why_en: "Out of credit" } : {}); }
      else if (refuse.has(id)) one({ unit: "percent", of: 100, in: 0 }, { s: "look", why: "מסרב עכשיו: אין קרדיט", why_en: "Refuses now: no credit" });
      else one({ unit: "percent", of: 100, in: null }, { s: "quiet", why: "מחובר, לא מוסר כמה נשאר", why_en: "Connected, does not say how much is left" });
    }
    const home = ids.filter(local);
    if (home.length) out.push({ id: "local-models", he: "מודלים מקומיים", en: "Local models", s: "ok", why: "רצים על המחשבים שלנו", why_en: "They run on our own computers", holds: [{ k: "credit", he: "ללא הגבלה", en: "No limit", unit: "percent", of: null, in: null, left: true }] });
    return out;
  }
  async function tanks() {
    if (clock() - at > FRESH_MS || !last.length) { going ||= read().then((v) => { last = v; at = clock(); }).finally(() => { going = null; }); if (!last.length) await going; }
    return { tanks: last };
  }
  return { tanks, world: () => ({ schema: "world.v1", tanks: TANKS }) };
}
