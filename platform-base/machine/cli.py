"""cli — «מכונה», the office machine's numbers, for agents and for the person at the server's shell. Reads only.

The hooks pipe THIS file into the machine container (`dcx exec -T machine python - <verb> <
platform-base/machine/cli.py`), so it runs from the checkout with no image rebuild, and talks to the
service's own API on 127.0.0.1.

    overview                 CPU, memory, disk and every container's use — check this before a build
    storage                  what holds the disk: images, volumes, build cache
    index                    EVERY byte of every disk (storage_index.py, DGO-4071): per disk its bar, the sum against
                             df and what was not measured and why, and what a cleanup could free, its risk and what is
                             kept (`POST /api/storage/scan` measures again; the nodes: `/api/storage/index?nodes=1`)
    cleanup-options          what a cleanup could free, and which actions this office allows
    power                    the power policy, and the host's own power facts
    week [days]              the record of the last days (default 7): who used the CPU, in core-hours, the load per
                             hour, and the minutes the load stood over 2x the cores (history.py, DGO-2227)

The declared cleanup has its own verb, `./dgo machine prune [--apply]` (prune.py, DGO-2874). The other cleanups (each
prunes the whole engine) and changing the power policy (whether the Mac may sleep) stay on the screen and the API, on
the owner's words (AGENT.md).
"""
import json
import sys
import urllib.error
import urllib.request

API = "http://127.0.0.1:8080"
ROUTES = {"overview": "/api/overview", "storage": "/api/storage", "cleanup-options": "/api/cleanup/options",
          "power": "/api/power", "week": "/api/history/week", "index": "/api/storage/index"}


def main(argv):
    path = ROUTES.get(argv[0] if argv else "")
    if not path:
        sys.exit(__doc__)
    if path == "/api/history/week":
        try:
            days = float(argv[1]) if len(argv) > 1 else 7.0
        except ValueError:
            sys.exit("machine: week [days] — days is a number")
        path += f"?days={days:g}"
    try:
        with urllib.request.urlopen(API + path, timeout=120) as r:
            data = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read() or b"{}").get("detail")
        except (ValueError, AttributeError):
            said = None
        sys.exit(f"machine: {said or e.reason} (HTTP {e.code})")
    except (urllib.error.URLError, TimeoutError, OSError) as e:      # a read timeout too, not a traceback
        sys.exit(f"machine: the service does not answer on {API} ({getattr(e, 'reason', e)})")
    except ValueError:
        sys.exit("machine: the answer was not JSON")
    if path in ("/api/storage", "/api/storage/index") and isinstance(data, dict) and not data.get("generated_at"):
        # the disk is measured in the background (app.py): a cold service has no measurement yet
        print("machine: the disk is being measured now — ask again in a minute; this answer is empty, "
              "not a clean disk", file=sys.stderr)
    print(json.dumps(data, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
