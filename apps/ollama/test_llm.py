"""test_llm.py — `./dgo ollama generate|chat|embed|show|unload|bench` (llm.py, DGO-1254, DGO-3099) against a faked
transport.

    python3 apps/ollama/test_llm.py

What is asked: each verb makes ONE non-streamed call with the body Ollama's API names (generate and chat with think
false unless --think, --max as num_predict, --system; embed's input; show's model; unload = keep_alive 0), through
this office's front — the request script run in the front's container, the body on nc's stdin and never an argument,
its Content-Length in BYTES (Hebrew is two) — or with --office through scripts/remote.py; the answer is said in a
line (an empty answer says why); --json is Ollama's whole answer; Ollama's own error comes back from either path;
a docker exec that fails, a link that does not answer and a timeout are one sentence and exit 1, never a success;
no Ollama here and no --office is exit 3; a model that refuses `think` is asked once more without it, and the person
is told; a missing model or text — or a text expected from a terminal — is exit 2.
bench: what the model is (show), one warm-up call, then the leaderboard's own prompt N times with a first line of its
own, 128 tokens, temperature 0, thinking off (--threads as num_thread); the rates are Ollama's counters summed over
the runs; the row is kept with the office measured and said beside the same model's earlier rows only; a run that
fails or answers without counters keeps nothing.
"""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm  # noqa: E402


def ok(body):
    """What the front's wget gives back for a 200: the body on stdout."""
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def wget_error(status, reason="X"):
    """What busybox wget says for an HTTP error: one line on stderr, no body, exit 1."""
    return subprocess.CompletedProcess([], 1, b"", f"wget: server returned error: HTTP/1.1 {status} {reason}\n".encode())


class Transport:
    """A fake subprocess.run: records each call and answers from a queue. Local answers are raw HTTP (bytes) or a
    CompletedProcess; remote answers are (status, Ollama answer)."""

    def __init__(self, *answers, local=False):
        self.answers, self.local, self.calls = list(answers), local, []

    def __call__(self, argv, input=None, capture_output=True, timeout=None):
        self.calls.append((argv, json.loads(input.decode("utf-8")) if input else None))   # None: a GET
        a = self.answers.pop(0)
        if isinstance(a, subprocess.CompletedProcess):
            return a
        if self.local:
            return subprocess.CompletedProcess(argv, 0, a, b"")
        status, body = a
        text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        env = {"url": "http://ollama.x:9003/x", "method": "POST", "status": status, "body": text}
        return subprocess.CompletedProcess(argv, 0, json.dumps(env).encode(), b"")


class Stdin(io.StringIO):
    def __init__(self, text="", tty=False):
        super().__init__(text)
        self.tty = tty

    def isatty(self):
        return self.tty


def run(argv, transport, front="", stdin="", tty=False):
    out, err = io.StringIO(), io.StringIO()
    old = os.environ.get("OLLAMA_FRONT")
    os.environ["OLLAMA_FRONT"] = front
    try:
        with contextlib.redirect_stderr(err):
            rc = llm.main(argv, run=transport, out=out, err=err, stdin=Stdin(stdin, tty))
    finally:
        if old is None:
            os.environ.pop("OLLAMA_FRONT", None)
        else:
            os.environ["OLLAMA_FRONT"] = old
    return rc, out.getvalue(), err.getvalue()


class Requests(unittest.TestCase):
    def test_generate_through_the_link(self):
        t = Transport((200, {"response": "Ready.", "done": True, "done_reason": "stop"}))
        rc, out, _ = run(["generate", "Say ready", "-m", "qwen3:1.7b", "--max", "12", "--office", "dell"], t)
        self.assertEqual((rc, out), (0, "Ready.\n"))
        argv, body = t.calls[0]
        self.assertEqual(argv[2:7], ["dell", "ollama", "/api/generate", "-d", "@-"])   # the body on stdin
        self.assertEqual(body, {"model": "qwen3:1.7b", "prompt": "Say ready", "stream": False, "think": False,
                                "options": {"num_predict": 12}})

    def test_chat_with_a_system_line_and_think_on(self):
        t = Transport((200, {"message": {"role": "assistant", "content": "שלום"}, "done": True}))
        rc, out, _ = run(["chat", "היי", "-m", "m", "--system", "ענה בעברית", "--think", "--office", "dell"], t)
        self.assertEqual((rc, out), (0, "שלום\n"))
        body = t.calls[0][1]
        self.assertEqual(body["messages"], [{"role": "system", "content": "ענה בעברית"}, {"role": "user", "content": "היי"}])
        self.assertIs(body["think"], True)

    def test_embed_show_unload(self):
        t = Transport((200, {"embeddings": [[0.1, -0.2, 0.3, 0.4, 0.5]]}))
        rc, out, _ = run(["embed", "text", "-m", "m", "--office", "dell"], t)
        self.assertEqual(t.calls[0][1], {"model": "m", "input": "text"})
        self.assertIn("5 dimensions [0.1000, -0.2000, 0.3000, 0.4000, …]", out)
        t = Transport((200, {"details": {"family": "qwen3", "parameter_size": "2.0B", "quantization_level": "Q4_K_M"},
                             "model_info": {"qwen3.context_length": 40960}}))
        rc, out, _ = run(["show", "qwen3:1.7b", "--office", "dell"], t)
        self.assertEqual(out, "qwen3:1.7b: qwen3 · 2.0B · Q4_K_M · context 40960\n")
        t = Transport((200, {"model": "m", "done": True, "done_reason": "unload"}))
        rc, out, _ = run(["unload", "m", "--office", "dell"], t)
        self.assertEqual((rc, out), (0, "m: out of memory now\n"))
        self.assertEqual(t.calls[0][1], {"model": "m", "keep_alive": 0})

    def test_through_this_offices_front(self):
        t = Transport(ok({"response": "ok", "done": True}), local=True)
        rc, out, _ = run(["generate", "שלום", "-m", "m"], t, front="ollama-screen-local")
        self.assertEqual((rc, out), (0, "ok\n"))
        argv, body = t.calls[0]
        self.assertEqual(argv[:5], ["docker", "exec", "-i", "ollama-screen-local", "sh"])
        self.assertEqual(argv[-1], "/api/generate")
        self.assertNotIn("שלום", " ".join(argv))                    # the prompt travels on stdin

    def test_the_request_script_itself(self):
        """The real WGET script under sh, with a stand-in wget and timeout: the limit reaches timeout, the body reaches
        wget as a FILE (byte-exact: quotes, $(id), backticks, Hebrew, a newline) and never as an argument, and the
        file is gone afterwards."""
        with tempfile.TemporaryDirectory() as d:
            tmp = pathlib.Path(d) / "tmp"
            tmp.mkdir()
            (pathlib.Path(d) / "timeout").write_text(f'#!/bin/sh\necho "$1" > "{d}/limit"\nshift\nexec "$@"\n')
            (pathlib.Path(d) / "wget").write_text(
                f'#!/bin/sh\nprintf "%s\\n" "$@" > "{d}/args"\n'
                'while [ $# -gt 0 ]; do [ "$1" = --post-file ] && cp "$2" "' + d + '/posted"; shift; done\n'
                'printf "{}"\n')
            for f in ("timeout", "wget"):
                (pathlib.Path(d) / f).chmod(0o755)
            body = json.dumps({"prompt": 'a "quote", $(id) `x` and עברית\nline'}, ensure_ascii=False).encode("utf-8")
            p = subprocess.run(["sh", "-c", llm.WGET, "wget", "9", "/api/generate"], input=body, capture_output=True,
                               env={**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "TMPDIR": str(tmp)})
            self.assertEqual((p.returncode, p.stdout), (0, b"{}"), p.stderr)
            self.assertEqual(pathlib.Path(d, "limit").read_text().strip(), "9")
            args = pathlib.Path(d, "args").read_text()
            self.assertIn("http://127.0.0.1:11434/api/generate", args)
            self.assertNotIn("עברית", args)
            self.assertEqual(pathlib.Path(d, "posted").read_bytes(), body)
            self.assertEqual(list(tmp.iterdir()), [])               # the body's file is removed

    def test_a_prompt_from_stdin_and_json(self):
        t = Transport((200, {"response": "x", "done": True, "eval_count": 3}))
        rc, out, _ = run(["generate", "-", "-m", "m", "--json", "--office", "dell"], t, stdin="from stdin\n")
        self.assertEqual(t.calls[0][1]["prompt"], "from stdin\n")
        self.assertEqual(json.loads(out)["eval_count"], 3)


class Answers(unittest.TestCase):
    def test_an_empty_answer_says_why(self):
        t = Transport((200, {"response": "", "done": True, "done_reason": "length"}))
        rc, out, _ = run(["generate", "hi", "-m", "qwen3:1.7b", "--think", "--office", "dell"], t)
        self.assertEqual(rc, 0)
        self.assertIn("answered no text: it stopped at --max", out)

    def test_ollamas_error_through_the_link(self):
        t = Transport((404, '{"error":"model \\"nope\\" not found, try pulling it first"}'))
        rc, out, err = run(["show", "nope", "--office", "dell"], t)
        self.assertEqual((rc, out), (1, ""))
        self.assertIn('model "nope" not found', err)
        self.assertIn("HTTP 404", err)

    def test_an_http_error_through_the_front_says_its_status(self):
        rc, _, err = run(["generate", "hi", "-m", "big"], Transport(wget_error(500), local=True),
                         front="ollama-screen-local")
        self.assertEqual(rc, 1)
        self.assertIn("HTTP 500", err)
        self.assertIn("--office", err)                               # where its words can be read

    def test_a_timeout_inside_the_front(self):
        t = Transport(subprocess.CompletedProcess([], 124, b"", b""), local=True)
        rc, _, err = run(["show", "m", "--timeout", "5"], t, front="ollama-screen-local")
        self.assertEqual(rc, 1)
        self.assertIn("did not answer in 5 s", err)

    def test_a_failed_docker_exec_is_never_a_success(self):
        dead = subprocess.CompletedProcess([], 1, b"", b"Error response from daemon: container abc is not running\n")
        for verb in (["generate", "hi", "-m", "m"], ["show", "m"], ["unload", "m"], ["embed", "x", "-m", "m"]):
            rc, out, err = run(verb, Transport(dead, local=True), front="ollama-screen-local")
            self.assertEqual((rc, out), (1, ""), verb)
            self.assertIn("is not running", err)

    def test_a_link_that_does_not_answer(self):
        def dead(argv, **_k):
            return subprocess.CompletedProcess(argv, 3, b"", b"the link to dell is down\n")
        rc, _, err = run(["show", "m", "--office", "dell"], dead)
        self.assertEqual(rc, 1)
        self.assertIn("the link to dell is down", err)

    def test_no_ollama_here_and_no_office_is_exit_3(self):
        rc, _, err = run(["show", "m"], Transport())
        self.assertEqual(rc, 3)
        self.assertIn("--office", err)

    def test_a_model_that_refuses_think_is_asked_without_it_on_both_paths(self):
        refusal = {"error": '"m" does not support thinking'}
        for t, front, office in ((Transport((400, refusal), (200, {"response": "ok", "done": True})), "", ["--office", "d"]),
                                 (Transport(wget_error(400, "Bad Request"), ok({"response": "ok", "done": True}), local=True),
                                  "ollama-screen-local", [])):
            rc, out, err = run(["generate", "hi", "-m", "m", "--think", *office], t, front=front)
            self.assertEqual((rc, out), (0, "ok\n"))
            self.assertIs(t.calls[0][1]["think"], True)
            self.assertNotIn("think", t.calls[1][1])
            self.assertIn("takes no `think`", err)

    def test_a_400_with_think_off_is_not_retried(self):
        """Ollama refuses `think: true` only: a 400 for think false (an embedding model asked to generate) is the
        answer, said once, with no word about thinking."""
        t = Transport(wget_error(400, "Bad Request"), local=True)
        rc, _, err = run(["generate", "hi", "-m", "nomic-embed-text"], t, front="ollama-screen-local")
        self.assertEqual((rc, len(t.calls)), (1, 1))
        self.assertNotIn("think", err)

    def test_a_local_404_is_no_such_model(self):
        rc, _, err = run(["show", "nope"], Transport(wget_error(404, "Not Found"), local=True), front="ollama-screen-local")
        self.assertEqual(rc, 1)
        self.assertIn("no such model on this office", err)

    def test_a_not_found_naming_think_is_not_retried(self):
        t = Transport((404, {"error": 'model "deepthink" not found'}))
        rc, _, _ = run(["generate", "hi", "-m", "deepthink", "--office", "d"], t)
        self.assertEqual((rc, len(t.calls)), (1, 1))

    def test_a_timeout_is_one_sentence(self):
        def slow(argv, **_k):
            raise subprocess.TimeoutExpired(argv, 1)
        rc, _, err = run(["show", "m", "--office", "dell", "--timeout", "1"], slow)
        self.assertEqual(rc, 1)
        self.assertIn("did not answer in 1 s", err)

    def test_wgets_error_line(self):
        self.assertEqual(llm.wget_status("wget: server returned error: HTTP/1.1 404 Not Found"), 404)
        self.assertIsNone(llm.wget_status("wget: can't connect to remote host (127.0.0.1): Connection refused"))


SHOW = {"details": {"family": "qwen35", "parameter_size": "4.7B", "quantization_level": "Q4_K_M"}}
PS = {"models": [{"name": "other:1b", "size": 1}, {"name": "qwen3.5:4b", "model": "qwen3.5:4b", "size": 3_700_000_000,
                                                   "size_vram": 925_000_000, "context_length": 32768}]}
VERSION = {"version": "0.40.6"}


def counted(prompt_n, prompt_ms, gen_n, gen_ms, load_ms=0):
    """A chat answer with Ollama's counters (durations in nanoseconds, as it gives them)."""
    return {"message": {"role": "assistant", "content": "x"}, "done": True, "prompt_eval_count": prompt_n,
            "prompt_eval_duration": prompt_ms * 10 ** 6, "eval_count": gen_n, "eval_duration": gen_ms * 10 ** 6,
            "load_duration": load_ms * 10 ** 6}


class Bench(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.file = pathlib.Path(self.dir.name) / "state" / "bench.jsonl"
        self.old = os.environ.get("OLLAMA_BENCH_FILE")
        os.environ["OLLAMA_BENCH_FILE"] = str(self.file)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("OLLAMA_BENCH_FILE", None)
        else:
            os.environ["OLLAMA_BENCH_FILE"] = self.old
        self.dir.cleanup()

    def rows(self):
        lines = self.file.read_text(encoding="utf-8").splitlines() if self.file.exists() else []
        return [json.loads(x) for x in lines if x.startswith("{")]

    def test_through_the_link_as_the_leaderboard_measures(self):
        prompt, _ = llm.speed_method()
        t = Transport((200, SHOW), (200, counted(3, 50, 4, 300, load_ms=4200)),
                      (200, counted(200, 1000, 128, 8000)), (200, counted(200, 1000, 128, 8000)),
                      (200, counted(200, 1000, 128, 16000)), (200, PS), (200, VERSION))
        rc, out, _ = run(["bench", "qwen3.5:4b", "--office", "examplen"], t)
        self.assertEqual(rc, 0, out)
        paths = [c[0][4] for c in t.calls]
        self.assertEqual(paths, ["/api/show", "/api/chat", "/api/chat", "/api/chat", "/api/chat", "/api/ps",
                                 "/api/version"])
        for argv, body in t.calls[5:]:                                  # the two reads are GETs: no body, no -d
            self.assertIsNone(body)
            self.assertNotIn("-d", argv)
        warm, runs = t.calls[1][1], [c[1] for c in t.calls[2:5]]
        self.assertEqual((warm["messages"][0]["content"], warm["options"]["num_predict"]), ("שלום", 4))
        for k, body in enumerate(runs, 1):
            text = body["messages"][0]["content"]
            self.assertTrue(text.startswith(f"({k}/3, ") and text.endswith(prompt), text[:40])
            self.assertEqual(body["options"], {"temperature": 0, "seed": 0, "num_predict": 128})
            self.assertIs(body["think"], False)
            self.assertIs(body["stream"], False)
        [row] = self.rows()
        self.assertEqual((row["office"], row["model"], row["family"], row["size"], row["quant"]),
                         ("examplen", "qwen3.5:4b", "qwen35", "4.7B", "Q4_K_M"))
        self.assertEqual((row["prompt_tokens"], row["gen_tokens"]), (600, 384))
        self.assertEqual(row["prompt_tps"], 200.0)                     # 600 tokens in 3 s
        self.assertEqual(row["gen_tps"], 12.0)                         # summed: 384 tokens in 32 s, not a mean of rates
        self.assertEqual(row["gen_tps_runs"], [16.0, 16.0, 8.0])
        self.assertEqual((row["first_token_s"], row["load_s"]), (1.0, 4.2))
        self.assertIn("generation  12 tokens/s  (runs 16 · 16 · 8)", out)
        self.assertIn("prompt      200 tokens/s  (200 tokens a run: the first token after 1 s)", out)
        self.assertEqual((row["ollama"], row["memory_bytes"], row["gpu_share"], row["context"]),
                         ("0.40.6", 3_700_000_000, 0.25, 32768))                  # this model's line of /api/ps
        self.assertIn("ran on      ollama 0.40.6 · 3.7 GB in memory · 25% GPU · context 32768", out)
        self.assertNotIn("before", self.file.read_text(encoding="utf-8"))

    def test_the_same_models_earlier_rows_are_said_beside_it(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("\n".join(json.dumps(r) for r in (
            {"office": "portable-ubuntu", "at": "2026-12-01T10:00:00Z", "model": "m", "gen_tps": 6.1, "prompt_tps": 90},
            {"office": "dell", "at": "2026-12-02T10:00:00Z", "model": "other", "gen_tps": 1, "prompt_tps": 1})) + "\nnot json\n")
        # the reads of what it ran on fail (an older Ollama, a link that drops): the row is kept, those fields empty
        t = Transport((200, SHOW), (200, counted(1, 1, 1, 1)), (200, counted(100, 1000, 10, 1000)),
                      (404, "404 page not found"), (500, {"error": "x"}))
        rc, out, _ = run(["bench", "m", "--runs", "1", "--office", "examplen", "--json"], t)
        self.assertEqual(rc, 0)
        got = json.loads(out)
        self.assertEqual([b["office"] for b in got["before"]], ["portable-ubuntu"])
        self.assertEqual((got["ollama"], got["memory_bytes"], got["gpu_share"], got["context"]), (None,) * 4)
        # nor when they time out: the runs have answered, the row is kept; the reads are brief (30 s, not the runs'
        # 300), and the second is not tried once the first could not reach the office
        asked = []
        def slow_reads(answers):
            t = Transport(*answers)
            def run_(argv, **k):
                if argv[4] in ("/api/ps", "/api/version"):
                    asked.append((argv[4], argv[argv.index("--timeout") + 1]))
                    raise subprocess.TimeoutExpired(argv, 1)
                return t(argv, **k)
            return run_
        rc, out, _ = run(["bench", "m", "--runs", "1", "--office", "examplen", "--json"],
                         slow_reads([(200, SHOW), (200, counted(1, 1, 1, 1)), (200, counted(100, 1000, 10, 1000))]))
        self.assertEqual((rc, json.loads(out)["ollama"]), (0, None))
        self.assertEqual(asked, [("/api/ps", "30.0")])
        # a model line without size_vram: its GPU share is unknown, never «0% GPU»
        rc, out, _ = run(["bench", "m", "--runs", "1", "--office", "examplen", "--json"],
                         Transport((200, SHOW), (200, counted(1, 1, 1, 1)), (200, counted(100, 1000, 10, 1000)),
                                   (200, {"models": [{"name": "m:latest", "size": 5_000_000_000}]}), (200, VERSION)))
        got = json.loads(out)
        self.assertEqual((got["memory_bytes"], got["gpu_share"], got["ollama"]), (5_000_000_000, None, "0.40.6"))
        # a model asked without its tag is /api/ps's «m:latest»; all of it on the CPU is 0% GPU, said
        ps = {"models": [{"name": "m:latest", "size": 2_000_000_000, "size_vram": 0, "context_length": 4096}]}
        rc, out, _ = run(["bench", "m", "--runs", "1", "--office", "examplen"],
                         Transport((200, SHOW), (200, counted(1, 1, 1, 1)), (200, counted(100, 1000, 10, 1000)),
                                   (200, ps), (200, VERSION)))
        self.assertIn("ran on      ollama 0.40.6 · 2.0 GB in memory · 0% GPU · context 4096", out)
        self.assertIn("this model before:", out)
        self.assertIn("portable-ubuntu  2026-12-01T10:00:00Z  generation 6.1 tokens/s", out)
        self.assertNotIn("2026-12-02", out)                             # another model's row is not this one's past
        self.assertEqual(len([r for r in self.rows() if r.get("model") == "m"]), 5)   # the seeded one and 4 benches

    def test_threads_and_the_office_through_the_front(self):
        old = os.environ.get("OLLAMA_OFFICE")
        os.environ["OLLAMA_OFFICE"] = "hp"
        try:
            t = Transport(ok(SHOW), ok(counted(1, 1, 1, 1)), ok(counted(100, 500, 20, 1000)), ok(PS), ok(VERSION),
                          local=True)
            rc, out, _ = run(["bench", "m", "--runs", "1", "--threads", "6", "--max", "20"], t,
                             front="ollama-screen-hp")
        finally:
            if old is None:
                os.environ.pop("OLLAMA_OFFICE", None)
            else:
                os.environ["OLLAMA_OFFICE"] = old
        self.assertEqual(rc, 0)
        self.assertEqual(t.calls[2][1]["options"], {"temperature": 0, "seed": 0, "num_thread": 6, "num_predict": 20})
        for argv, body in t.calls[3:]:                       # through the front, a GET is the bodiless wget
            self.assertEqual((argv[6], body), (llm.WGET_GET, None))
        self.assertEqual([c[0][-1] for c in t.calls[3:]], ["/api/ps", "/api/version"])
        [row] = self.rows()
        self.assertEqual((row["office"], row["threads"], row["tokens"], row["gen_tps"]), ("hp", 6, 20, 20.0))
        self.assertIn("6 threads", out)

    def test_a_failed_run_or_no_counters_keeps_nothing(self):
        t = Transport((200, SHOW), (200, counted(1, 1, 1, 1)), (200, counted(100, 1000, 10, 1000)),
                      (500, {"error": "model runner has unexpectedly stopped"}))
        rc, _, err = run(["bench", "m", "--runs", "2", "--office", "examplen"], t)
        self.assertEqual(rc, 1)
        self.assertIn("unexpectedly stopped", err)
        t = Transport((200, SHOW), (200, {"message": {}, "done": True}), (200, {"message": {}, "done": True}))
        rc, _, err = run(["bench", "m", "--runs", "1", "--office", "examplen"], t)
        self.assertEqual(rc, 1)
        self.assertIn("without its counters", err)
        # one run of two without its durations: the sums would double the rate (the second reader's case)
        half = {"message": {}, "done": True, "prompt_eval_count": 100, "eval_count": 10}
        t = Transport((200, SHOW), (200, counted(1, 1, 1, 1)), (200, counted(100, 1000, 10, 1000)), (200, half))
        rc, _, err = run(["bench", "m", "--runs", "2", "--office", "examplen"], t)
        self.assertEqual(rc, 1)
        self.assertIn("without its counters", err)
        self.assertEqual(self.rows(), [])

    def test_a_model_the_office_does_not_hold(self):
        t = Transport((404, {"error": 'model "nope" not found, try pulling it first'}))
        rc, _, err = run(["bench", "nope", "--office", "examplen"], t)
        self.assertEqual((rc, len(t.calls)), (1, 1))
        self.assertIn("not found", err)
        self.assertEqual(self.rows(), [])


class Usage(unittest.TestCase):
    def test_missing_model_or_text(self):
        for argv in (["generate", "hi"], ["show"], ["bench"], ["bench", "m", "--runs", "0"], ["generate", "-m", "m"],
                     ["bogus"]):
            with contextlib.redirect_stderr(io.StringIO()):
                rc, _, _ = run(argv, Transport(), stdin="  ")
            self.assertEqual(rc, 2, argv)

    def test_a_text_from_a_terminal_is_asked_for_not_waited_on(self):
        rc, _, err = run(["generate", "-m", "m", "--office", "d"], Transport(), tty=True)
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
