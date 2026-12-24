"""cli.sh — where `./dgo hear <verb>` goes (DGO-3975): into this office's own hear when it runs here; else to the
transcriber the office declares (AZG_ASR_URL), with the same program and the audio on stdin; and only with none
declared, exit 3 — never a command for another office, which that office's checkout may not know.

    python3 apps/hear/tests/test_cli_route.py        (bash and a stub `docker`; no container, no network)
"""
import os
import pathlib
import subprocess
import tempfile
import unittest

APP = pathlib.Path(__file__).resolve().parent.parent

DOCKER = """#!/usr/bin/env bash
if [ "$1" = inspect ]; then
  case "$*" in
    *State.Running*hear-t) [ -n "${HEAR_HERE:-}" ] && echo true || exit 1 ;;
    *console-t) [ -n "${NO_CONSOLE:-}" ] && exit 1; case "$*" in *State.Running*) [ -n "${STOPPED:-}" ] && echo && exit ;; esac; echo sha256:console ;;
  esac
  exit
fi
for a in "$@"; do case "$a" in *"def main("*) echo "<program>" ;; *) echo "$a" ;; esac; done > "$SAID"
cat > "$SAID.stdin"
exit "${DOCKER_RC:-0}"
"""


class Route(unittest.TestCase):
    def ask(self, url="", **env):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "docker").write_text(DOCKER, encoding="utf-8")
            (d / "docker").chmod(0o755)
            root = d / "office"
            (root / "apps").mkdir(parents=True)
            (root / "apps" / "hear").symlink_to(APP)
            (root / "platform.state.yaml").write_text(
                "  hear:   { state: disabled, by: cli, linked: portable-ubuntu }   # why\n", encoding="utf-8")
            script = ('read_env_value() { case "$1" in DEPLOYMENT_NAME) echo t ;; AZG_ASR_URL) echo "$URL" ;; esac; }\n'
                      'REPO_ROOT="$ROOT"; . "$ROOT/apps/hear/cli.sh"; hear_cli transcribe --wait')
            r = subprocess.run(["bash", "-c", script], input="the audio", text=True, capture_output=True, timeout=60,
                               env={**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "SAID": str(d / "said"),
                                    "ROOT": str(root), "URL": url, **env})
            said = (d / "said").read_text().split("\n") if (d / "said").exists() else []
            audio = (d / "said.stdin").read_text() if said else ""
            return r.returncode, r.stderr, said, audio

    def test_its_own_hear_when_it_runs_here(self):
        rc, err, said, audio = self.ask(url="http://speech.dell:9004", HEAR_HERE="1")
        self.assertEqual((rc, said[:3], audio), (0, ["exec", "-i", "hear-t"], "the audio"))
        self.assertNotIn("speech.dell", " ".join(said) + err)

    def test_the_declared_transcriber_when_it_does_not(self):
        rc, err, said, audio = self.ask(url="http://speech.dell:9004/")
        self.assertEqual((rc, said[0], audio), (0, "run", "the audio"))
        self.assertIn("HEAR_LOCAL=http://speech.dell:9004", said)
        self.assertIn("container:console-t", said)
        self.assertEqual([x for x in said if x][-3:], ["<program>", "transcribe", "--wait"])
        self.assertIn("portable-ubuntu", err)

    def test_its_exit_code_is_the_programs(self):
        self.assertEqual(self.ask(url="http://speech.dell:9004", DOCKER_RC="1")[0], 1)

    def test_a_file_too_large_for_the_call_is_said(self):
        rc, err, _said, _ = self.ask(url="http://speech.dell:9004", DOCKER_RC="137")
        self.assertEqual(rc, 137)
        self.assertIn("512 MB", err)

    def test_none_to_ask_is_said_and_names_no_dead_command(self):
        rc, err, said, _ = self.ask()
        self.assertEqual((rc, said), (3, []))
        self.assertIn("AZG_ASR_URL", err)
        self.assertNotIn("./dgo via", err)

    def test_a_console_that_does_not_run_is_named(self):
        for how in ("NO_CONSOLE", "STOPPED"):
            rc, err, said, _ = self.ask(url="http://speech.dell:9004", **{how: "1"})
            self.assertEqual((rc, said), (3, []), how)
            self.assertIn("console-t does not run", err)
            self.assertNotIn("declares no transcriber", err)


class Upload(unittest.TestCase):
    """The audio goes out in one piece, whole, with its length said, and never as a second copy."""

    def test_the_form_arrives_whole(self):
        import http.server
        import importlib.util
        import threading
        got = {}

        class Hear(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 — the handler's own name
                got["length"], got["chunked"] = self.headers.get("Content-Length"), self.headers.get("Transfer-Encoding")
                got["type"], got["body"] = self.headers["Content-Type"], self.rfile.read(int(got["length"] or 0))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Hear)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            spec = importlib.util.spec_from_file_location("hear_cli", APP / "cli.py")
            cli = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cli)
            cli.BASE = f"http://127.0.0.1:{srv.server_address[1]}"
            audio = bytes(range(256)) * 400
            parts, ctype = cli.multipart({"language": "he", "model": None}, audio, "note.ogg")
            self.assertIs(parts[1], audio)
            self.assertEqual(cli.call("POST", "/transcribe", parts, ctype)[0], 200)
        finally:
            srv.shutdown()
        self.assertEqual((got["length"], got["chunked"]), (str(sum(map(len, parts))), None))
        head, sep, rest = got["body"].partition(b"application/octet-stream\r\n\r\n")
        boundary = ctype.split("boundary=")[1].encode()
        self.assertEqual(rest, audio + b"\r\n--" + boundary + b"--\r\n")
        self.assertIn(b'name="language"\r\n\r\nhe\r\n', head)
        self.assertNotIn(b'name="model"', head)


if __name__ == "__main__":
    unittest.main()
