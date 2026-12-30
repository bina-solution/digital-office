// instant.mjs — what «עזריה ברגע» (the app azaria-instant, DGO-4571) understood in a sentence the rules of acts.mjs did not
// know: «שים משהו של עומר אדם», «קדימה לשיר הבא». It answers in milliseconds, and is waited for no longer than WAIT_MS:
// where it does not run, or is late, the words go to Azaria as they always did.
//
// Only what the phone does by itself, and undoes by one press, passes here: a call to its own `/api/use`. Whatever waits
// for his tap (a message, a call) or asks something back is not an act of the bar, and goes to Azaria. And the lines
// acts.mjs draws hold here too (`mayDo`): «אל תעצור», «לאמא», «ברמקול בסלון», two things in one breath.
import { mayDo } from "./acts.mjs";

const WAIT_MS = 600;

export function createInstantAsk({ url = process.env.AZARIA_INSTANT_URL || "", token = process.env.AZARIA_INSTANT_TOKEN || "", fetch: get = fetch, waitMs = WAIT_MS } = {}) {
  if (!url || !token) return async () => null;
  return async (text) => {
    if (!String(text || "").trim()) return null;
    try {
      const r = await get(`${url.replace(/\/+$/, "")}/api/ask`, { method: "POST", signal: AbortSignal.timeout(waitMs),
        headers: { "content-type": "application/json", authorization: `Bearer ${token}` }, body: JSON.stringify({ text }) });
      if (!r.ok) return null;
      const { plan } = JSON.parse((await r.text()).trim().split("\n").pop()), c = plan && plan.call;
      return c && !plan.confirm && !plan.ask && c.app === "phone" && c.path === "/api/use" && mayDo(text, c.body) ? { ...c.body, say: plan.say } : null;
    } catch { return null; }
  };
}
