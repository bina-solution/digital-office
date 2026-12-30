#!/usr/bin/env python3
"""live_routes — one live word through every route a person has chosen for Azaria (DGO-3360; the board's row `live-probe`).

    python3 apps/azaria/tools/live_routes.py [--json]

What answers is read from the one place where it is chosen (GET /v1/faces: default, chat, widget, press, group, live), and
each different route among the faces is asked once, from inside Azaria's own container, so her token never leaves it:

  a route with an opening (GET /v1/opening)   asked for one word (POST /v1/opening, 16 tokens): a word has to come. No
                                              conversation is opened. The seconds to the first word are said.
  any other route                             its own door has to say it is well (/v1/health, no token) — a word there
                                              would open a conversation in a person's app, so none is asked, and that is said.

Exit 0: every route answered. 1: one did not (each is named, with its reason). It says «not run» and checks nothing where
Azaria does not run. It is a check of `./dgo qa`, and the board asks for it once a day (board.py ask_qa): a few tokens a route.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# asked in Azaria's container: → one JSON line {routes: [{faces, app, model, ok, how, s, why}]}
ASK = r"""
const fs = require('fs');
const base = process.env.LIVE_ROUTES_BASE || 'http://127.0.0.1:3081';
const token = process.env.AGENT_TOKEN_FILE ? fs.readFileSync(process.env.AGENT_TOKEN_FILE, 'utf8').trim() : '';
const headers = { authorization: 'Bearer ' + token, 'content-type': 'application/json' };
const get = async (u, h) => { const r = await fetch(u, { headers: h, signal: AbortSignal.timeout(30000) }); if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); };
const why = (e) => String((e && e.cause && e.cause.code) || (e && e.message) || e).slice(0, 160);
async function word(provider, model) {
  const t0 = performance.now();
  const r = await fetch(base + '/v1/opening', { method: 'POST', headers, signal: AbortSignal.timeout(40000),
    body: JSON.stringify({ provider, model, system: 'Answer with one word.', text: 'Say: ready', max_tokens: 16 }) });
  if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + (await r.text()).slice(0, 120));
  let said = '', first = null;
  for await (const part of r.body.pipeThrough(new TextDecoderStream())) {
    said += part;
    if (first === null && /event: delta/.test(said)) first = (performance.now() - t0) / 1000;
  }
  const error = /event: error\r?\ndata: (.*)/.exec(said);
  if (error) throw new Error(error[1].slice(0, 160));
  if (first === null) throw new Error('no word came');
  return first;
}
(async () => {
  const faces = await get(base + '/v1/faces', headers), opens = (await get(base + '/v1/opening', headers)).providers || [];
  const routes = new Map();
  for (const [face, c] of Object.entries(faces)) {
    if (!c) continue;
    const app = c.engine === 'claude' ? c.app : 'azaria', provider = c.engine === 'claude' ? (c.app === 'claude-code' ? 'claude' : '') : c.provider;
    const key = [app, provider, c.model].join('|');
    if (!routes.has(key)) routes.set(key, { faces: [], app, provider, model: c.model || c.word || '' });
    routes.get(key).faces.push(face);
  }
  const out = [];
  for (const r of routes.values()) {
    try {
      if (r.provider && opens.includes(r.provider)) out.push({ ...r, ok: true, how: 'word', s: +(await word(r.provider, r.model)).toFixed(2) });
      else {
        const h = r.app === 'azaria' ? await get(base + '/v1/health') : await get('http://' + r.app + ':3091/v1/health');
        out.push({ ...r, ok: h.ok === true, how: 'health', why: h.ok === true ? '' : String(h.error || h.code || 'not ok').slice(0, 160) });
      }
    } catch (e) { out.push({ ...r, ok: false, why: why(e) }); }
  }
  console.log(JSON.stringify({ routes: out }));
})().catch((e) => { console.log(JSON.stringify({ error: why(e) })); process.exit(1); });
"""


def said(route: dict) -> str:
    name = f"{', '.join(route['faces'])}: {route['app']}/{route['model'] or 'its own model'}"
    if not route["ok"]:
        return f"FAIL {name} — {route.get('why') or 'no answer'}"
    return f"ok   {name} — " + (f"its first word in {route['s']:.2f} s" if route["how"] == "word"
                                else "its door is well; no word asked (it has no opening)")


def judge(doc: dict) -> tuple[int, list[str]]:
    """(the exit, the lines) of what the container said. No route at all is no pass: nobody was asked."""
    if doc.get("error"):
        return 1, [f"FAIL Azaria's own door did not say what answers — {doc['error']}"]
    routes = doc.get("routes") or []
    if not routes:
        return 1, ["FAIL no face has a model: nothing was asked"]
    bad = [r for r in routes if not r["ok"]]
    lines = [said(r) for r in sorted(routes, key=lambda r: r["ok"], reverse=True)]
    return (1 if bad else 0), lines + ([] if bad else [f"{len(routes)} route(s) answered"])


def main() -> int:
    sys.path.insert(0, str(ROOT / "apps" / "azaria" / "board"))
    import board
    try:
        box = board.container("azaria")
        up = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", box], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"not run: no engine to ask here ({type(e).__name__})")
        return 0
    if up.stdout.strip() != "true":
        print("not run: Azaria does not run here")
        return 0
    try:
        r = subprocess.run(["docker", "exec", box, "node", "-e", ASK], capture_output=True, text=True, timeout=400)
        doc = json.loads(r.stdout.strip().splitlines()[-1])
    except (subprocess.TimeoutExpired, ValueError, IndexError) as e:
        doc = {"error": f"no answer from inside her container ({type(e).__name__})"}
    rc, lines = judge(doc)
    print(json.dumps(doc, ensure_ascii=False) if "--json" in sys.argv[1:] else "\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
