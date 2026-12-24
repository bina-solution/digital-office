"""The ORACLE host for join's tests: apps/dgo-extend's own join_api.Hub over pair_api.Pairing, on an office with
no disk (pair_api._MemoryPorts), served on 127.0.0.1 — the Python that every office's door runs, answering the
Go joiner byte for byte.

    python3 host.py <apps/dgo-extend> <state dir> [link host]    prints «PORT <n>», then serves until killed

The door's two routes, as the carrier passes them (POST /join, GET /join/<rid>), and /ctl/* for the test only:
approve or refuse a request, mint an invite, read the host's identity and records, and tamper with the next
reply as a party in the middle would (`wg`: the cleartext WireGuard key swapped; `ct`: a byte of the seal).
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import join_api  # noqa: E402
import pair_api  # noqa: E402
import pairing  # noqa: E402

LINK = sys.argv[3] if len(sys.argv) > 3 else "link.example.org"
ports = pair_api._MemoryPorts("vps1", "vps1", 1)
hub = join_api.Hub(pair_api.Pairing(ports), Path(sys.argv[2]) / "hub.json", host=lambda: LINK,
                   requests_open=lambda: True)
tamper = {"mode": ""}


def tampered(text: str) -> str:
    mode, tamper["mode"] = tamper["mode"], ""
    if not mode or not text:
        return text
    reply = pairing.parse_reply(text)
    if mode == "wg":
        reply["identity"] = dict(reply["identity"], wg=pairing.base64.b64encode(b"\x07" * 32).decode())
    elif mode == "ct":
        ct = bytearray(pairing.base64.b64decode(reply["sealed"]["ct"]))
        ct[0] ^= 1
        reply["sealed"] = dict(reply["sealed"], ct=pairing.base64.b64encode(bytes(ct)).decode())
    return pairing.reply_text(reply)


class Door(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def answer(self, code, doc):
        raw = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def guarded(self, fn, *a):
        try:
            return self.answer(200, fn(*a))
        except join_api.PairError as e:
            return self.answer(e.status, {"error": str(e)})

    def do_POST(self):
        b = self.body()
        if self.path == "/join":
            def join(body):
                out = hub.join(body, "203.0.113.5")
                if out.get("reply"):
                    out["reply"] = tampered(out["reply"])
                return out
            return self.guarded(join, b)
        if self.path in ("/ctl/approve", "/ctl/refuse"):
            rows = [q for q in hub.pending() if q["office"] == b.get("office")]
            if not rows:
                return self.answer(404, {"error": "no pending request of " + str(b.get("office"))})
            fn = hub.approve if self.path == "/ctl/approve" else hub.refuse
            return self.guarded(fn, rows[0]["rid"])
        if self.path == "/ctl/invite":
            return self.guarded(lambda: hub.invite_create(b.get("office") or "", b.get("direction") or "both"))
        if self.path == "/ctl/tamper":
            tamper["mode"] = str(b.get("mode") or "")
            return self.answer(200, {"ok": True})
        return self.answer(404, {"error": "no such path"})

    def do_GET(self):
        if self.path.startswith("/join/"):
            out = hub.poll(self.path.rsplit("/", 1)[1], self.headers.get("X-Dgo-Poll", ""))
            if out.get("reply"):
                out["reply"] = tampered(out["reply"])
            return self.answer(404 if out.get("state") == "unknown" else 200, out)
        if self.path == "/ctl/host":
            return self.answer(200, {"identity": ports.home()["identity"], "records": ports.records})
        return self.answer(404, {"error": "no such path"})


server = ThreadingHTTPServer(("127.0.0.1", 0), Door)
print("PORT", server.server_address[1], flush=True)
server.serve_forever()
