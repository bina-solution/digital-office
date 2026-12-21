#!/usr/bin/env python3
"""cli.py — «צ׳אט עם מודלים» (Open WebUI) from the command line. Runs INSIDE the engine's container.

    ./dgo ai-openwebui status [--json]
    ./dgo ai-openwebui models [--json]
    ./dgo ai-openwebui ask "<text>" [--model M] [--json]

The hooks pipe this file into the container (../where.sh), so it speaks to Open WebUI on its own loopback —
the routes its screen calls, nothing beside them. Standard library only: the image's own Python.

Every answer is {"ok": …, "state": …}. Exit 0 done, 1 refused or failed, 2 usage.
The session token this file obtains is held in a local and is never printed, returned or published.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

APP = "ai-openwebui"
API = os.environ.get("AI_OPENWEBUI_API", "http://127.0.0.1:8080").rstrip("/")
#: the office's own identity header: bridge/office_bridge.py turns the user name into the engine's account, and
#: honours THIS name from the container's loopback only — it is the engine's admin
HEADER = "X-authentik-username"
ACCOUNT = os.environ.get("AI_OPENWEBUI_CLI_ACCOUNT") or "dgo-cli"
USAGE = 'usage: ai-openwebui status | models | ask "<text>" [--model M]   (every verb: --json)'
#: flow events wait here until the answer is printed: the stream never stands between a caller and its answer
PENDING = []


def call(method, path, body=None, token=None, headers=None, timeout=20):
    """One request → (status, parsed JSON or text). status 0 = nothing answered ("timeout" when it ran out of time)."""
    h = {"Accept": "application/json"}
    h.update(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(API + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    except Exception as e:  # refused, timed out, reset: the engine is not answering
        slow = isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError)
        return 0, "timeout" if slow else type(e).__name__
    try:
        return status, json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return status, raw.decode("utf-8", "replace")[:300]


def session():
    """The CLI's own account in the engine, signed in by the office's user-name header → (token, None) or
    (None, a refusal). The bridge made the account when the store was empty; a person's is made on their first open."""
    status, body = call("POST", "/api/v1/auths/signin", {"email": "", "password": ""}, headers={HEADER: ACCOUNT})
    if status == 200 and isinstance(body, dict) and body.get("token"):
        return body["token"], None
    if status == 0:
        return None, {"ok": False, "state": "down", "detail": "the engine does not answer on %s" % API}
    detail = body.get("detail") if isinstance(body, dict) else str(body)
    return None, {"ok": False, "state": "signin_refused", "http": status, "detail": str(detail)[:200]}


def model_ids(token):
    status, body = call("GET", "/api/models", token=token, timeout=40)
    if status != 200 or not isinstance(body, dict):
        return None, {"ok": False, "state": "models_unreadable", "http": status}
    rows = [{"id": m.get("id"), "name": m.get("name") or m.get("id"), "owned_by": m.get("owned_by", "")}
            for m in body.get("data") or [] if m.get("id")]
    return rows, None


def emit(kind, title, data):
    """The flow (flow.v1) — through the office's one publisher, mounted read-only. Never raises; main() calls it
    only after the answer is printed."""
    try:
        sys.path.insert(0, "/opt/dgo")
        import flowpub
        flowpub.emit(APP, kind, title, data=data)
    except Exception:
        pass


def failed(why, model=""):
    PENDING.append(("chat.failed", "השאלה למודל %s נכשלה" % (model or "—"), {"model": model, "why": why}))


def status():
    code, body = call("GET", "/health", timeout=8)
    if code != 200 or not (isinstance(body, dict) and body.get("status") is True):
        return {"ok": False, "state": "down", "http": code}
    out = {"ok": True, "state": "up", "ollama": os.environ.get("OLLAMA_BASE_URL", ""), "sign_in": HEADER}
    code, ver = call("GET", "/api/version", timeout=8)
    if code == 200 and isinstance(ver, dict):
        out["version"] = ver.get("version", "")
    token, refusal = session()
    if refusal:
        out.update(state="up_no_session", detail=refusal.get("detail", refusal["state"]))
        return out
    rows, refusal = model_ids(token)
    if refusal:                           # the screen is up and its model list is not: said, never «up»
        out.update(state="up_models_unreadable", models=None, http=refusal.get("http"))
        return out
    out["models"] = len(rows)
    if not rows:
        out["state"] = "up_no_models"
        out["detail"] = ("no model is listed from Ollama at %s: it holds none (./dgo ollama pull <model>, on the "
                         "office that runs it) or it does not answer (./dgo ollama status)" % out["ollama"])
    return out


def models():
    token, refusal = session()
    if refusal:
        return refusal
    rows, refusal = model_ids(token)
    if refusal:
        return refusal
    return {"ok": True, "state": "listed" if rows else "no_models", "models": rows}


def ask(text, model=""):
    token, refusal = session()
    if refusal:
        failed(refusal["state"], model)
        return refusal
    model = model or os.environ.get("AI_OPENWEBUI_DEFAULT_MODEL", "")
    if not model:
        rows, refusal = model_ids(token)
        if refusal:
            failed(refusal["state"])
            return refusal
        if not rows:
            failed("no_models")
            return {"ok": False, "state": "no_models", "detail": "no model to ask: ./dgo ollama pull <model>"}
        # the office's own model first: the engine may list others (a pipeline, an arena) ahead of it
        model = ([m for m in rows if m["owned_by"] == "ollama"] or rows)[0]["id"]
    t0 = time.time()
    code, body = call("POST", "/api/chat/completions", token=token, timeout=600,
                      body={"model": model, "stream": False, "messages": [{"role": "user", "content": text}]})
    took = round(time.time() - t0, 1)
    try:
        answer = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        answer = None
    if not isinstance(answer, str):
        if isinstance(body, dict):
            detail = body.get("detail") or body.get("error") or body
        else:
            detail = body
        state = "timeout" if (code == 0 and body == "timeout") else ("refused" if code else "down")
        PENDING.append(("chat.failed", "השאלה למודל %s נכשלה" % model,
                        {"model": model, "why": state, "http": code, "seconds": took}))
        return {"ok": False, "state": state, "http": code, "model": model, "seconds": took,
                "detail": str(detail)[:300]}
    # the stream says THAT a question was answered, by which model and how fast — never the words
    PENDING.append(("chat.answered", "המודל %s ענה" % model, {"model": model, "seconds": took, "chars": len(answer)}))
    return {"ok": True, "state": "answered", "model": model, "seconds": took, "answer": answer}


def render(out):
    """What a person reads when --json is not asked."""
    if out.get("answer") is not None:
        return out["answer"]
    if "models" in out and isinstance(out["models"], list):
        return "\n".join(m["id"] for m in out["models"]) or "(no models)"
    keys = [k for k in ("state", "version", "ollama", "models", "sign_in", "model", "http", "detail") if out.get(k) is not None]
    return "  ".join("%s=%s" % (k, out[k]) for k in keys)


def main(argv):
    as_json = "--json" in argv
    args = [a for a in argv if a != "--json"]
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        return 0 if args else 2
    verb, rest = args[0], args[1:]
    if verb == "status" and not rest:
        out = status()
    elif verb == "models" and not rest:
        out = models()
    elif verb == "ask":
        model = ""
        if "--model" in rest:
            i = rest.index("--model")
            if i + 1 >= len(rest):
                print(USAGE, file=sys.stderr)
                return 2
            model = rest[i + 1]
            rest = rest[:i] + rest[i + 2:]
        unknown = [a for a in rest if a.startswith("--")]
        if unknown or len(rest) != 1 or not rest[0].strip():
            print(("unknown flag %s\n" % unknown[0] if unknown else "") + USAGE, file=sys.stderr)
            return 2
        out = ask(rest[0], model)
    else:
        print(USAGE, file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False) if as_json else render(out), flush=True)
    while PENDING:
        emit(*PENDING.pop(0))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
