#!/usr/bin/env python3
"""llm.py — use this office's Ollama, or a linked office's, from the shell (DGO-1254): `./dgo ollama <verb>`.

    generate "<prompt>" -m <model> [--system "…"] [--max N] [--think]   one answer to one prompt (POST /api/generate)
    chat     "<message>" -m <model> [--system "…"] [--max N] [--think]  one turn of a chat           (POST /api/chat)
    embed    "<text>" -m <model>                                       the text's vector             (POST /api/embed)
    show     <model>                                                   what the model is             (POST /api/show)
    unload   <model>                                                   out of memory now             (keep_alive 0)
    bench    <model> [--runs N] [--max N] [--threads N]                its speed, and the row kept   (POST /api/chat ×N)
    every verb: [--office <office>] [--json] [--timeout SEC]; a text of "-" is read from stdin

bench measures as the leaderboard's speed pass does (leaderboard/harness.py, whose prompt and number of runs it
imports): one short call first, so the load is not a speed; then the same Hebrew prompt N times (3), each with its
own first line so no run reuses another's prompt cache, 128 tokens out, temperature 0, thinking off. The rates are
Ollama's own counters, prompt_eval_count / prompt_eval_duration and eval_count / eval_duration, summed over the
runs. Each row — the office measured, the model's family · size · quantization, the rates, and what it ran on as
Ollama says it (its version, the model's size in memory and the share a GPU holds, its context) — is appended to
.state/ollama/bench.jsonl (OLLAMA_BENCH_FILE) of the office that ran it, and the model's earlier rows are said
beside it, so two machines measured from one office compare a week later.

Where it asks: this office's Ollama through its front (`ollama`, the Caddy that owns ollama:11434; the hook hands the
container in OLLAMA_FRONT) — busybox wget there, the body on stdin and then a file in the container (`--post-file`:
never an argument, so no size limit and nothing in `ps`); an HTTP error through the front says its status only (busybox
wget passes no body); with --office, a linked office's, through `dgo remote <office> ollama <path>`
(scripts/remote.py: the link's own door and token, the body on stdin), where Ollama's own words come back. Each inner
step holds the time limit itself (busybox `timeout` in the front, remote.py --timeout), so it ends on its own; this
process waits a little longer and never kills a group (a kill of `engine.sh exec`'s group can take the office's host
daemons with it, DGO-1783).
A pull or a removal is not here: the models an office keeps are its OLLAMA_PULL list, which `./dgo ollama pull
<model>` (hooks/pull) writes, with the owner's go-ahead (apps/ollama/AGENT.md), and `./dgo ollama models` / `loaded`
read what it holds.

Exit 0 / 1 Ollama answered with an error, or did not answer / 2 usage / 3 no Ollama here (and no --office) / 130 ^C.
"""
import argparse
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
VERBS = ("generate", "chat", "embed", "show", "unload", "bench")
DEFAULT_TIMEOUT = 300.0
BENCH_TOKENS = 128                              # the leaderboard's speed pass asks for 128 tokens out
#: the request, made by the front's busybox wget: $1 the time limit, $2 the path. The body arrives on stdin and goes to a
#: file in the container (`--post-file`: never an argument, so no size limit and nothing in `ps`), removed after;
#: busybox `timeout` holds the whole call to $1 inside the container. On an HTTP error busybox wget prints only
#: «server returned error: HTTP/1.1 NNN …», never the body — that line is what comes back here.
WGET = ('f="$(mktemp)" && cat > "$f" && timeout "$1" wget -q -O - --header "Content-Type: application/json" '
        '--post-file "$f" "http://127.0.0.1:11434$2"; rc=$?; rm -f "$f"; exit $rc')
#: a GET (bench's /api/ps and /api/version): no body, the same time limit
WGET_GET = 'timeout "$1" wget -q -O - "http://127.0.0.1:11434$2"'


class Failed(Exception):
    """Ollama did not answer, or answered with an error: one sentence for the person, exit 1. `status` is the HTTP
    status Ollama answered with, when it answered."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def parse(argv, stdin=None):
    stdin = sys.stdin if stdin is None else stdin
    ap = argparse.ArgumentParser(prog="dgo ollama", add_help=True)
    ap.add_argument("verb", choices=VERBS)
    ap.add_argument("text", nargs="?", default=None, help="the prompt / message / text, or the model for show|unload")
    ap.add_argument("-m", "--model")
    ap.add_argument("--system")
    ap.add_argument("--max", type=int, metavar="N", help="at most N tokens of answer (num_predict)")
    ap.add_argument("--think", action="store_true",
                    help="let a thinking model think first (off: its tokens go to the answer)")
    ap.add_argument("--runs", type=int, metavar="N", help="bench: how many runs (the leaderboard's 3)")
    ap.add_argument("--threads", type=int, metavar="N", help="bench: num_thread for these runs (the server's own "
                                                                 "otherwise), kept with the row")
    ap.add_argument("--office")
    ap.add_argument("--json", action="store_true", help="Ollama's whole answer, as it gave it")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, metavar="SEC")
    a = ap.parse_args(argv)
    if a.verb in ("show", "unload", "bench"):
        a.model = a.model or a.text
        if not a.model:
            ap.error(f"{a.verb} needs a model: dgo ollama {a.verb} <model> (dgo ollama models lists them)")
        if a.verb == "bench" and any(n is not None and n < 1 for n in (a.runs, a.max, a.threads)):
            ap.error("bench: --runs, --max and --threads are 1 or more")
        return a
    if not a.model:
        ap.error(f"{a.verb} needs -m <model> (dgo ollama models lists them)")
    if a.text is None and stdin.isatty():
        ap.error(f'{a.verb} needs a text: dgo ollama {a.verb} "<text>" -m <model> (or "-" to read it from stdin)')
    if a.text in (None, "-"):
        a.text = stdin.read()
    if not a.text.strip():
        ap.error(f"{a.verb}: nothing to send")
    return a


def request(a):
    """(path, body) of the one call a verb makes — non-streaming, so the answer is one JSON document."""
    opts = {"num_predict": a.max} if getattr(a, "max", None) else {}
    # `think`: a thinking model (qwen3) otherwise spends the budget on its reasoning and answers nothing — measured
    # on the Dell, 24 tokens of qwen3:1.7b gave an empty response; with think false, «Ready.» in 1.9 s
    if a.verb == "generate":
        body = {"model": a.model, "prompt": a.text, "stream": False, "think": bool(a.think)}
        if a.system:
            body["system"] = a.system
    elif a.verb == "chat":
        msgs = ([{"role": "system", "content": a.system}] if a.system else []) + [{"role": "user", "content": a.text}]
        body = {"model": a.model, "messages": msgs, "stream": False, "think": bool(a.think)}
    elif a.verb == "embed":
        return "/api/embed", {"model": a.model, "input": a.text}
    elif a.verb == "show":
        return "/api/show", {"model": a.model}
    else:                                       # unload: a generate with no prompt and keep_alive 0
        return "/api/generate", {"model": a.model, "keep_alive": 0}
    if opts:
        body["options"] = opts
    return ("/api/generate" if a.verb == "generate" else "/api/chat"), body


def wget_status(said):
    """The HTTP status in busybox wget's «server returned error: HTTP/1.1 NNN …», or None."""
    import re
    m = re.search(r"HTTP/\d(?:\.\d)?\s+(\d{3})", said)
    return int(m.group(1)) if m else None


def call(path, body, office, timeout, run=subprocess.run):
    """Ollama's answer to POST <path> (a GET when body is None) as a dict — here through the front, or through the
    link to <office>."""
    data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    if office:
        argv = [sys.executable, str(REPO / "scripts" / "remote.py"), office, "ollama", path,
                *(["-d", "@-"] if body is not None else []), "--json", "--timeout", str(timeout)]
        p = run(argv, input=data, capture_output=True, timeout=timeout + 60)
        out, err = p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
        try:
            env = json.loads(out)
        except ValueError:
            said = (err or out or "").strip().splitlines()
            raise Failed(f"the ollama of {office} was not reached: {said[-1] if said else 'no answer'}")
        status, text = env.get("status"), env.get("body") or ""
    else:
        front = os.environ.get("OLLAMA_FRONT", "")
        if not front:
            raise Failed("no ollama on this office — `./dgo apps enable ollama && ./dgo run`, or --office <office>")
        p = run(["docker", "exec", "-i", front, "sh", "-c", WGET if body is not None else WGET_GET, "wget",
                 str(max(1, int(timeout))), path], input=data, capture_output=True, timeout=timeout + 30)
        text = (p.stdout or b"").decode("utf-8", "replace")
        if p.returncode != 0 or not text.strip():
            said = (p.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            line = said[-1] if said else ""
            status = wget_status(line)
            if status == 404:                # on these endpoints Ollama's 404 is a model it does not hold
                raise Failed("no such model on this office (`./dgo ollama models` lists them) — HTTP 404", status)
            if status is not None:
                raise Failed(f"ollama answered HTTP {status} (busybox wget passes no more of its answer; asked "
                             f"with --office from another office, Ollama's own words come back)", status)
            if p.returncode in (124, 143):
                raise Failed(f"ollama did not answer in {int(timeout)} s")
            raise Failed(f"ollama on this office did not answer: {line or 'no answer'}"
                         + (f" (exit {p.returncode})" if p.returncode else ""))
        status = 200
    try:
        answer = json.loads(text) if text.strip() else {}
    except ValueError:
        answer = {"error": text.strip()[:300]}
    if not isinstance(answer, dict):
        answer = {"error": text.strip()[:300]}
    if status != 200 or "error" in answer:
        raise Failed(f"ollama: {answer.get('error') or text.strip()[:300] or 'no answer'}"
                     + (f" (HTTP {status})" if status not in (200, None) else ""),
                     status if isinstance(status, int) else None)
    return answer


def refuses_think(message):
    """Ollama's words for a model (or a server) that takes no `think`."""
    m = message.lower()
    return "think" in m and ("support" in m or "unknown" in m or "invalid" in m)


def bench_file():
    """Where this office keeps its bench rows: its own `.state/`, beside project-pln's outbox."""
    return pathlib.Path(os.environ.get("OLLAMA_BENCH_FILE") or REPO / ".state" / "ollama" / "bench.jsonl")


def speed_method():
    """(prompt, runs) of the leaderboard's speed pass, read from its harness so the two never measure apart."""
    spec = importlib.util.spec_from_file_location(
        "ollama_leaderboard_harness", pathlib.Path(__file__).resolve().parent / "leaderboard" / "harness.py")
    harness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(harness)
    return harness.SPEED_PROMPT, harness.SPEED_RUNS


def bench(a, run=subprocess.run):
    """The model's speed on the office asked (module docstring): the row, kept, with the model's earlier rows under
    `before`. Nothing is kept unless every run answered with its counters."""
    prompt, runs = speed_method()
    runs, tokens = a.runs or runs, a.max or BENCH_TOKENS
    d = call("/api/show", {"model": a.model}, a.office, a.timeout, run=run).get("details") or {}
    opts = {"temperature": 0, "seed": 0}
    if a.threads:
        opts["num_thread"] = a.threads

    def ask(text, n):
        body = {"model": a.model, "messages": [{"role": "user", "content": text}], "stream": False, "think": False,
                "options": {**opts, "num_predict": n}}
        t0 = time.monotonic()
        r = call("/api/chat", body, a.office, a.timeout, run=run)
        r["_wall"] = time.monotonic() - t0
        return r

    warm = ask("שלום", 4)                       # load it first: the load is not a speed
    done = [ask(f"({k + 1}/{runs}, {time.time():.0f})\n" + prompt, tokens) for k in range(runs)]
    counters = ("prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
    if not all(r.get(k) for r in done for k in counters):   # one run without them would skew the sums
        raise Failed(f"ollama answered {a.model} without its counters (eval_count / eval_duration): no speed to keep")
    # what it ran on, read while the model is still in memory: Ollama's version, the model's size there, how much of
    # it a GPU holds, its context — a read that fails leaves its field empty and never costs the row
    # — briefly (a link that drops after the runs must not hold a good row for minutes), and the second read is not
    # tried once the first could not reach the office
    extra, brief = (Failed, subprocess.TimeoutExpired, OSError), min(a.timeout, 30.0)
    version = None
    try:
        loaded = [m for m in call("/api/ps", None, a.office, brief, run=run).get("models") or []
                  if isinstance(m, dict)
                  and (a.model in (m.get("name"), m.get("model")) or m.get("name") == a.model + ":latest")]
        try:
            version = call("/api/version", None, a.office, brief, run=run).get("version")
        except extra:
            pass
    except extra:
        loaded = []
    mem = loaded[0] if loaded else {}
    vram = mem.get("size_vram")
    secs = lambda r, k: (r.get(k) or 0) / 1e9                                       # noqa: E731
    pt, ps = sum(r["prompt_eval_count"] for r in done), sum(secs(r, "prompt_eval_duration") for r in done)
    gt, gs = sum(r["eval_count"] for r in done), sum(secs(r, "eval_duration") for r in done)
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "office": a.office or os.environ.get("OLLAMA_OFFICE") or "local", "model": a.model,
           "family": d.get("family"), "size": d.get("parameter_size"), "quant": d.get("quantization_level"),
           "runs": runs, "tokens": tokens, "threads": a.threads,
           "prompt_tokens": pt, "prompt_s": round(ps, 3), "prompt_tps": round(pt / ps, 1),
           "gen_tokens": gt, "gen_s": round(gs, 3), "gen_tps": round(gt / gs, 2),
           "gen_tps_runs": [round(r["eval_count"] / secs(r, "eval_duration"), 2) for r in done],
           # not streamed: before its first token a warm model reads the prompt (and loads, if it was swapped out)
           "first_token_s": round(sum(secs(r, "prompt_eval_duration") + secs(r, "load_duration") for r in done)
                                  / runs, 2),
           "load_s": round(secs(warm, "load_duration"), 2),
           "wall_s": round(sum(r["_wall"] for r in done), 2),
           "ollama": version, "memory_bytes": mem.get("size"), "context": mem.get("context_length"),
           # a share only when Ollama said one: an absent size_vram is unknown, not «all on the CPU»
           "gpu_share": round(vram / mem["size"], 2) if mem.get("size") and isinstance(vram, (int, float)) else None}
    path = bench_file()
    before = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                old = json.loads(line)
            except ValueError:
                continue
            if isinstance(old, dict) and old.get("model") == a.model:
                before.append(old)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {**row, "before": before[-5:]}


def say_bench(row):
    """The lines a person reads for one bench."""
    per = " · ".join(f"{x:g}" for x in row["gen_tps_runs"])
    lines = [f"{row['model']} on {row['office']}: {row['family'] or '?'} · {row['size'] or '?'} · {row['quant'] or '?'}"
             f" — {row['runs']} run{'s' if row['runs'] != 1 else ''} of {row['tokens']} tokens, the leaderboard's Hebrew "
             f"prompt, thinking off"
             + (f", {row['threads']} threads" if row["threads"] else ""),
             f"  generation  {row['gen_tps']:g} tokens/s  (runs {per})",
             f"  prompt      {row['prompt_tps']:g} tokens/s  ({row['prompt_tokens'] // row['runs']} tokens a run: "
             f"the first token after {row['first_token_s']:g} s)",
             f"  load        {row['load_s']:g} s on the first call (not counted)"]
    ran = [f"ollama {row['ollama']}" if row.get("ollama") else "",
           f"{row['memory_bytes'] / 1e9:.1f} GB in memory" if row.get("memory_bytes") else "",
           f"{round(row['gpu_share'] * 100)}% GPU" if row.get("gpu_share") is not None else "",
           f"context {row['context']}" if row.get("context") else ""]
    if any(ran):
        lines.append("  ran on      " + " · ".join(x for x in ran if x))
    lines.append(f"  kept in {bench_file()}")
    if row["before"]:
        lines.append("  this model before:")
        lines += [f"    {o.get('office')}  {o.get('at')}  generation {o.get('gen_tps')} tokens/s  prompt "
                  f"{o.get('prompt_tps')} tokens/s" + (f"  ({o['threads']} threads)" if o.get("threads") else "")
                  for o in row["before"]]
    return lines


def say(verb, model, answer):
    """The lines a person reads for one answer."""
    if verb == "bench":
        return say_bench(answer)
    if verb in ("generate", "chat"):
        text = str(answer.get("response", "") if verb == "generate"
                   else (answer.get("message") or {}).get("content", "")).strip()
        if text:
            return [text]
        why = "it stopped at --max" if answer.get("done_reason") == "length" else "the model said nothing"
        return [f"({model} answered no text: {why}; a larger --max, or without --think)"]
    if verb == "embed":
        vecs = answer.get("embeddings") or []
        v = vecs[0] if vecs else []
        head = ", ".join(f"{x:.4f}" for x in v[:4])
        return [f"{model}: {len(v)} dimensions [{head}{', …' if len(v) > 4 else ''}]"]
    if verb == "show":
        d, info = answer.get("details") or {}, answer.get("model_info") or {}
        ctx = next((v for k, v in info.items() if k.endswith(".context_length")), None)
        return [f"{model}: {d.get('family') or '?'} · {d.get('parameter_size') or '?'} · "
                f"{d.get('quantization_level') or '?'}" + (f" · context {ctx}" if ctx else "")]
    if answer.get("done") or answer.get("done_reason") == "unload":
        return [f"{model}: out of memory now"]
    return [f"{model}: {json.dumps(answer, ensure_ascii=False)[:300]}"]


def answer_of(a, run, err):
    """Ollama's answer to the verb — bench's row, or the one call (asked again without `think` if it is refused)."""
    if a.verb == "bench":
        return bench(a, run=run)
    path, body = request(a)
    try:
        return call(path, body, a.office, a.timeout, run=run)
    except Failed as e:
        # Ollama's words (through the link), or — through the front, whose wget passes no words — its 400
        # — and only when think was asked for: Ollama refuses `think: true`, never `think: false`
        local_400 = not a.office and e.status == 400
        if body.get("think") is not True or not (refuses_think(str(e)) or local_400):
            raise
        print(f"({a.model} takes no `think`: asked again without it)", file=err)
        body.pop("think")
        return call(path, body, a.office, a.timeout, run=run)


def main(argv, run=subprocess.run, out=sys.stdout, err=sys.stderr, stdin=None):
    try:
        a = parse(argv, stdin)
    except SystemExit as e:
        return 2 if e.code not in (0, None) else 0
    except KeyboardInterrupt:                  # ^C while the text was being read from stdin
        print("stopped", file=err)
        return 130
    try:
        answer = answer_of(a, run, err)
    except Failed as e:
        print(str(e), file=err)
        return 3 if (not a.office and not os.environ.get("OLLAMA_FRONT")) else 1
    except subprocess.TimeoutExpired:
        print(f"ollama did not answer in {int(a.timeout)} s", file=err)
        return 1
    except OSError as e:
        print(f"ollama could not be asked: {e.strerror or e}", file=err)
        return 1
    except KeyboardInterrupt:
        print("stopped", file=err)
        return 130
    if a.json:
        print(json.dumps(answer, ensure_ascii=False), file=out)
    else:
        for line in say(a.verb, a.model, answer):
            print(line, file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
