"""cli — cura's verbs, run by its hooks inside the cura-api container: the same doors an agent calls, no address, no key.

    slice --name <file> [--printer <name>] [--set key=value]… [--json] < model.stl     the job's id, then what came out
    gcode <job>                                                                        its G-code, on stdout
    printers [--json]        jobs [--json]

Exit codes are the office's (context/dgo/app-cli-api-standard.md §2): 0 done, 1 it failed and said why, 2 usage, 3 the
service does not answer.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("CURA_API") or "http://127.0.0.1:8080"


def fail(code: int, text: str):
    print(f"cura: {text}", file=sys.stderr)
    sys.exit(code)


def ask(method: str, path: str, params=(), body: bytes | None = None):
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": "application/octet-stream"})
    try:
        return urllib.request.urlopen(req, timeout=1500)
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read().decode("utf-8"))["error"]
        except (ValueError, KeyError, TypeError):
            said = f"HTTP {e.code}"
        fail(1, said)
    except OSError as e:
        fail(3, f"cura-api does not answer ({getattr(e, 'reason', e)})")


def data(method: str, path: str, params=(), body: bytes | None = None):
    with ask(method, path, params, body) as r:
        return json.loads(r.read().decode("utf-8"))["data"]


def clock(seconds) -> str:
    if seconds is None:
        return "—"
    m = round(seconds / 60)
    return f"{m // 60}:{m % 60:02d} h"


def told(row: dict) -> str:
    p = row["profile"]
    # a G-code flavor that does not say its filament (UltiMaker's own) is not told as «0.00 m»
    filament = f" · {row['filament_m']:.2f} m of filament" if row["filament_m"] else ""
    lines = [f"{row['printer']} · {row['layers']} layers · {clock(row['print_seconds'])}{filament}",
             f"speed {p['speed_print']:g} mm/s · nozzle {p['material_print_temperature']:g}° · bed "
             f"{p['material_bed_temperature']:g}° · layer {p['layer_height']:g} mm · infill "
             f"{p['infill_sparse_density']:g}% · {p['adhesion_type']} · supports {'on' if p['support_enable'] else 'off'}"]
    return "\n".join(lines + [f"note: {n}" for n in row["notes"]])


def usage():
    print(__doc__.strip(), file=sys.stderr)
    sys.exit(2)


def main(argv: list[str]) -> None:
    verb, rest = (argv[0], argv[1:]) if argv else ("", [])
    as_json = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if verb == "slice":
        params = []
        while rest:
            flag = rest.pop(0)
            if flag not in ("--name", "--printer", "--set") or not rest:
                fail(2, f"unknown or empty flag: {flag}")
            if flag == "--set" and "=" not in rest[0]:
                fail(2, f"--set {rest[0]}: write it as --set <setting>=<value>")
            params.append((flag[2:], rest.pop(0)))
        row = data("POST", "/api/slice", params, sys.stdin.buffer.read())
        print(row["job"])
        print(json.dumps(row, ensure_ascii=False) if as_json else told(row))
    elif verb == "gcode" and len(rest) == 1:
        with ask("GET", f"/api/jobs/{urllib.parse.quote(rest[0], safe='')}/gcode") as r:
            left = int(r.headers["Content-Length"])
            while chunk := r.read(1 << 20):
                sys.stdout.buffer.write(chunk)
                left -= len(chunk)
            sys.stdout.buffer.flush()
        if left:                                             # urllib ends a cut answer in silence
            fail(1, f"the G-code of {rest[0]} arrived {left} bytes short")
    elif verb == "printers" and not rest:
        rows = data("GET", "/api/printers")
        if as_json:
            print(json.dumps(rows, ensure_ascii=False))
        for p in [] if as_json else rows:
            print(f"{'*' if p['active'] else ' '} {p['name']}  ({p['definition']})")
        if not as_json and not rows:
            print("no printer is set up in Cura yet — open its screen («פריסה להדפסה») and add one")
    elif verb == "jobs" and not rest:
        rows = data("GET", "/api/jobs")
        if as_json:
            print(json.dumps(rows, ensure_ascii=False))
        for j in [] if as_json else rows:
            print(f"{j['job']}  {j['file']:<32} {j['printer']}  {clock(j['print_seconds'])}")
    else:
        usage()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    main(sys.argv[1:])
