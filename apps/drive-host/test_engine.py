"""test_engine — the computer's folders as drives of «קבצים» (DGO-2683), on a temp folder tree.

    python3 apps/drive-host/test_engine.py        (flask + requests + Pillow: the engine's image has them)

What is held, each on real folders and files: ids are the relative path and never climb; no path leaves its
root (`..` refused, a link out of the root neither listed nor served, a folder link out refused); a secret is
listed by name and never served, searched or pictured, nor renamed, moved or trashed (`.env.ex` is served);
`.git/` `data/` `.generated/` of the DGO folder are read, never written into or out of — through the host's
main directory too, which finds the DGO folder by identity; the trash moves to `.dgo-trash/<UTC date>/<path>`,
hidden from listings, listed as the trash, restored, never deleted (no `delete`); list, open with Range,
upload (never overwriting), new folder, rename, move, search, storage; the engine: /ops, the declared drives
made in the vault at start under fixed ids (twice = once, an undeclared row removed), the accounts first and
admin-only, every op refused unless «קבצים» says an admin is acting, connect and disconnect refused. The
vault and «קבצים» are stood in; no network.
"""
import io
import json
import os
import sys
import tempfile
import types
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="drive-host-test-")
ROOTS = os.path.join(TMP, "roots")
os.environ["DRIVE_HOST_ROOTS"] = ROOTS
os.environ["DRIVE_HOST_ENGINE_PROFILES"] = json.dumps([{"id": "dgo", "display_name": "תיקיית DGO", "display_name_en": "DGO folder", "admin": True},
                                                       {"id": "host", "display_name": "התיקייה הראשית", "display_name_en": "Home folder", "admin": True}])

FAILS = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAILS.append(what)


def raises(fn, status):
    try:
        fn()
    except Exception as e:                       # noqa: BLE001
        return getattr(e, "status", None) == status
    return False


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


# ── the tree: the host's main directory holds the DGO folder; /roots/dgo is that same folder ─────────────
HOST = os.path.join(TMP, "home")
DGO = os.path.join(HOST, "Desktop", "DGO")
OUT = os.path.join(TMP, "outside")
write(os.path.join(OUT, "private.txt"), "outside the root")
write(os.path.join(DGO, "AGENTS.md"), "# the entry file")
write(os.path.join(DGO, "notes", "a.txt"), "0123456789")
write(os.path.join(DGO, "notes", "deep", "b.md"), "deep")
write(os.path.join(DGO, ".env"), "SECRET=1")
write(os.path.join(DGO, ".env.ex"), "SECRET=")
write(os.path.join(DGO, ".env.production"), "SECRET=2")
write(os.path.join(DGO, "certs", "server.pem"), "pem")
write(os.path.join(DGO, "certs", "tls.key"), "key")
write(os.path.join(DGO, "gcp-credentials.json"), "{}")
write(os.path.join(DGO, ".git", "HEAD"), "ref: refs/heads/hp-dgo")
write(os.path.join(DGO, "data", "drive", "state", "active.json"), "{}")
write(os.path.join(DGO, "data", "connections", "vault", "vault.json"), "encrypted")
write(os.path.join(DGO, ".generated", "compose.yml"), "services: {}")
write(os.path.join(HOST, ".ssh", "id_ed25519"), "private key")
write(os.path.join(HOST, ".ssh", "config"), "Host x")
write(os.path.join(HOST, "id_rsa"), "private key")
write(os.path.join(HOST, "Documents", "report.txt"), "report")
os.symlink(os.path.join(OUT, "private.txt"), os.path.join(DGO, "notes", "escape.txt"))
os.symlink(OUT, os.path.join(DGO, "outdir"))
os.symlink(os.path.join(DGO, "notes", "a.txt"), os.path.join(DGO, "inside-link.txt"))
os.makedirs(ROOTS)
os.symlink(DGO, os.path.join(ROOTS, "dgo"))
os.symlink(HOST, os.path.join(ROOTS, "host"))
try:
    from PIL import Image
    im = Image.new("RGB", (64, 48), (120, 160, 90))
    im.save(os.path.join(DGO, "pic.png"))
    os.makedirs(os.path.join(HOST, ".ssh"), exist_ok=True)
    im.save(os.path.join(HOST, ".ssh", "pic.png"))
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False

import hostfs  # noqa: E402
from hostfs import fid_of, rel_of  # noqa: E402

d = hostfs.HostDrive("dgo", "תיקיית DGO")
h = hostfs.HostDrive("host", "התיקייה הראשית")
names = lambda rows: sorted(r["name"] for r in rows)  # noqa: E731
DAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


def body(answer):
    status, hdrs, chunks = answer
    return status, hdrs, b"".join(chunks)


# ── ids ─────────────────────────────────────────────────────────────────────────────────────────────────
check(rel_of(fid_of("notes/deep/b.md")) == "notes/deep/b.md" and fid_of("") == "" and rel_of("root") == "",
      "an id is the path relative to the root, and back; the root is ''")
check(not fid_of("notes/a.txt").startswith("p/") and "/" not in fid_of("notes/a.txt"), "an id is one URL segment, never an absolute path")
check(raises(lambda: rel_of(fid_of("x") [:1] + __import__("base64").urlsafe_b64encode(b"../etc/passwd").decode()), 400),
      "an id that encodes `..` is refused")
check(raises(lambda: rel_of("zzz"), 404) and raises(lambda: rel_of("p%%%"), 404), "an id that is not ours is refused")

# ── no path leaves its root ─────────────────────────────────────────────────────────────────────────────
check(raises(lambda: d.resolve_path("/notes/../../outside/private.txt"), 400), "a path with `..` is refused")
top = d.files("")
check("escape.txt" not in names(d.files(fid_of("notes"))), "a link whose target is outside the root is not listed")
check("outdir" not in names(d.folders()), "…nor a folder link that leaves the root")
check(raises(lambda: d.content(fid_of("notes/escape.txt")), 403), "a link out of the root is refused when named directly")
check(raises(lambda: d.files(fid_of("outdir")), 403) and raises(lambda: d.subfolders(fid_of("outdir")), 403),
      "…and a folder link out of the root cannot be listed")
check(raises(lambda: d.store_file(io.BytesIO(b"x"), 1, "", "x.txt", None, fid_of("outdir")), 403),
      "…nor written into")
st, _h, b = body(d.content(fid_of("inside-link.txt")))
check(st == 200 and b == b"0123456789" and "inside-link.txt" in names(top), "a link that stays inside the root is listed and served")

# ── secrets: names only ─────────────────────────────────────────────────────────────────────────────────
rows = {r["name"]: r for r in top}
check(rows.get(".env", {}).get("secret") and rows.get(".env.production", {}).get("secret") and rows.get("gcp-credentials.json", {}).get("secret"),
      "a secret is LISTED by its name, marked secret")
for rel in (".env", ".env.production", "certs/server.pem", "certs/tls.key", "gcp-credentials.json", "data/connections/vault/vault.json"):
    check(raises(lambda rel=rel: d.content(fid_of(rel)), 403), f"…and its bytes are never served: {rel}")
for rel in (".ssh/id_ed25519", ".ssh/config", "id_rsa", "Desktop/DGO/.env", "Desktop/DGO/data/connections/vault/vault.json"):
    check(raises(lambda rel=rel: h.content(fid_of(rel)), 403), f"…nor through the host's main directory: {rel}")
st, _h, b = body(d.content(fid_of(".env.ex")))
check(st == 200 and b == b"SECRET=", "`.env.ex` is not a secret: served")
found = names(d.search("env"))
check(".env.ex" in found and ".env" not in found and ".env.production" not in found, "a secret is never a search result (`.env.ex` is)")
check(not h.search("config") and not h.search("id_ed") and not d.search("vault"), "…and a secret folder is never searched into")
check(raises(lambda: d.rename(fid_of(".env"), "old.env"), 403) and raises(lambda: d.trash([fid_of(".env")]), 403)
      and raises(lambda: d.move([fid_of("certs/server.pem")], fid_of("notes")), 403), "a secret is not renamed, trashed or moved from here")
check(raises(lambda: h.store_file(io.BytesIO(b"x"), 1, "", "k", None, fid_of(".ssh")), 403), "nothing is written into `.ssh/`")
if HAVE_PIL:
    got = d.thumb({"id": fid_of("pic.png")}, 32)
    check(bool(got and got[0] and got[1] == "image/webp"), "a picture has a thumbnail")
    check(h.thumb({"id": fid_of(".ssh/pic.png")}, 32) is None, "…a picture inside a secret folder never has one")
check(os.path.exists(os.path.join(DGO, ".env")), "the secret is still where it was")

# ── read-only zones: .git/ data/ .generated/ of the DGO folder ─────────────────────────────────────────
st, _h, b = body(d.content(fid_of("data/drive/state/active.json")))
check(st == 200 and b == b"{}", "a read-only zone is read")
check({r["name"]: r for r in d.folders()}.get("data", {}).get("readonly"), "…and listed, marked read-only")
for zone in (".git", "data", ".generated"):
    inner = {".git": ".git/HEAD", "data": "data/drive/state/active.json", ".generated": ".generated/compose.yml"}[zone]
    check(raises(lambda inner=inner: d.rename(fid_of(inner), "x"), 403), f"{zone}/: no rename inside")
    check(raises(lambda inner=inner: d.trash([fid_of(inner)]), 403), f"{zone}/: no trash out of it")
    check(raises(lambda inner=inner: d.move([fid_of(inner)], ""), 403), f"{zone}/: nothing moved out of it")
    check(raises(lambda zone=zone: d.store_file(io.BytesIO(b"x"), 1, "", "x.txt", None, fid_of(zone)), 403), f"{zone}/: no upload into it")
    check(raises(lambda zone=zone: d.move([fid_of("AGENTS.md")], fid_of(zone)), 403), f"{zone}/: nothing moved into it")
    check(raises(lambda zone=zone: d.create_folder("new", fid_of(zone)), 403), f"{zone}/: no folder made in it")
check(raises(lambda: d.trash([fid_of("data")]), 403) and raises(lambda: d.rename(fid_of(".git"), "git"), 403),
      "a zone itself is not trashed or renamed")
check(raises(lambda: h.rename(fid_of("Desktop/DGO/data/drive/state/active.json"), "x"), 403)
      and raises(lambda: h.trash([fid_of("Desktop/DGO/.git")]), 403),
      "the zones hold through the host's main directory (the DGO folder found by identity)")
st, _h, b = body(h.content(fid_of("Desktop/DGO/data/drive/state/active.json")))
check(st == 200 and b == b"{}", "…and are read through it")
check(h._dgo_at == "Desktop/DGO", "the host's main directory knows where the DGO folder sits in it (found at start)")
check(raises(lambda: h.trash([fid_of("Desktop")]), 403) and raises(lambda: h.rename(fid_of("Desktop/DGO"), "x"), 403)
      and raises(lambda: h.move([fid_of("Desktop/DGO")], fid_of("Documents")), 403)
      and os.path.isdir(DGO), "the DGO folder, and every folder that holds it, is never renamed, moved or trashed")
blind = hostfs.HostDrive("host", "x")
blind._dgo_at = None                                   # as if the start could not find it
check(raises(lambda: blind.trash([fid_of("Desktop")]), 403) and os.path.isdir(DGO),
      "…also when where it sits was not found at start (the folder is searched before it moves)")
check(h.upload(fid_of("Desktop"), "beside.txt", None, b"ok")["name"] == "beside.txt", "…and writing INTO such a folder is fine")

# ── list, open, upload, folders, rename, move, search, storage ─────────────────────────────────────────
f0 = d.folders()
check(names(f0) == sorted([".generated", ".git", "certs", "data", "notes"]) and all(r["lazy"] and r["parent"] is None for r in f0),
      "folders(): the root's own folders, each opened lazily")
sub = d.subfolders(fid_of("notes/deep"), trail=True)
check([r["name"] for r in sub] == ["notes", "deep"] and sub[1]["parent"] == fid_of("notes"),
      "subfolders(trail): the chain above a folder, for its path")
check(names(d.subfolders(fid_of("notes"))) == ["deep"], "subfolders(): the folders directly inside")
nf = d.files(fid_of("notes"))
check(names(nf) == ["a.txt"] and nf[0]["size"] == 10 and nf[0]["folder"] == fid_of("notes") and nf[0]["mime"] == "text/plain",
      "files(): a folder's files with size, folder and type")
st, hd, b = body(d.content(fid_of("notes/a.txt"), "bytes=2-5"))
check(st == 206 and b == b"2345" and hd["Content-Range"] == "bytes 2-5/10" and hd["Content-Length"] == "4", "open with Range: 206 and the bytes asked")
st, hd, b = body(d.content(fid_of("notes/a.txt"), "bytes=-3"))
check(st == 206 and b == b"789", "…a suffix range")
st, hd, _b = body(d.content(fid_of("notes/a.txt"), "bytes=50-"))
check(st == 416 and hd["Content-Range"] == "bytes */10", "…a range past the end is 416")
st, hd, b = body(d.content(fid_of("notes/a.txt")))
check(st == 200 and b == b"0123456789" and hd["X-Content-Type-Options"] == "nosniff", "open whole, with the drive's serving headers")
item = d.store_file(io.BytesIO(b"hello"), 5, "", "a.txt", "text/plain", fid_of("notes"))
check(item["name"] == "a (2).txt" and open(os.path.join(DGO, "notes", "a.txt"), "rb").read() == b"0123456789",
      "upload never overwrites: a taken name becomes «a (2).txt»")
check(open(os.path.join(DGO, "notes", "a (2).txt"), "rb").read() == b"hello", "…and the upload is stored whole")
check(raises(lambda: d.store_file(io.BytesIO(b"abc"), 10, "", "short.bin", None, fid_of("notes")), 400)
      and not [n for n in os.listdir(os.path.join(DGO, "notes")) if n.startswith("short") or n.startswith(".dgo-upload-")],
      "a short upload leaves nothing behind")
check(d.upload("", "up.txt", "text/plain", b"up")["name"] == "up.txt", "upload(bytes) into the root")
nf = d.create_folder("חדש", fid_of("notes"))
check(os.path.isdir(os.path.join(DGO, "notes", "חדש")) and nf["parent"] == fid_of("notes"), "create a folder (a Hebrew name)")
check(raises(lambda: d.create_folder("חדש", fid_of("notes")), 409), "…a taken name is 409")
check(raises(lambda: d.create_folder("../x", ""), 400), "…a name is never a path")
check(d.rename(fid_of("notes/a (2).txt"), "hello.txt") == 1 and os.path.exists(os.path.join(DGO, "notes", "hello.txt")), "rename")
check(raises(lambda: d.rename(fid_of("notes/hello.txt"), "a.txt"), 409), "…onto a taken name is 409")
check(raises(lambda: d.rename("", "x"), 403), "…the root is not renamed")
check(d.move([fid_of("notes/hello.txt")], fid_of("notes/חדש")) == 1 and os.path.exists(os.path.join(DGO, "notes", "חדש", "hello.txt")), "move a file")
check(raises(lambda: d.move([fid_of("notes")], fid_of("notes/deep")), 409), "a folder is not moved into itself")
check(d.move([fid_of("notes/deep")], "") == 1 and os.path.isdir(os.path.join(DGO, "deep")), "move a folder to the root")
hit = d.resolve_path("/notes/חדש/hello.txt")
check(hit and hit[0] == "file" and hit[1]["name"] == "hello.txt", "resolve_path: a file by its path")
check(d.resolve_path("/notes")[0] == "folder" and d.resolve_path("/nope") is None, "resolve_path: a folder, and nothing")
fid = d.ensure_path("/made/by/path")
check(os.path.isdir(os.path.join(DGO, "made", "by", "path")) and d.path_of(fid) == "/made/by/path", "ensure_path and path_of")
check(raises(lambda: d.ensure_path("/data/new"), 403), "…never into a read-only zone")
check(names(d.search("b.m")) == ["b.md"] and names(d.search_folders("חד")) == ["חדש"], "search by name, files and folders, at any depth")
check(names(h.search("report")) == ["report.txt"], "…in the host's main directory")
s = d.storage()
check(s.get("limit", 0) > 0 and s.get("used", 0) > 0 and "percent" in s, "storage: the disk's used and total")
check(d.probe() is None and hostfs.HostDrive("missing", "x").probe(), "probe: a mounted root is ready, a missing one says why")
check(d.views() == [] and not hasattr(d, "delete") and not hasattr(d, "changes_rev"), "no views it cannot answer, and no delete")

# ── the trash: a folder, never a delete ─────────────────────────────────────────────────────────────────
check(d.trash([fid_of("notes/a.txt")]) == 1, "trash a file")
check(os.path.exists(os.path.join(DGO, ".dgo-trash", DAY, "notes", "a.txt")) and not os.path.exists(os.path.join(DGO, "notes", "a.txt")),
      "…it moved to .dgo-trash/<UTC date>/<its path>")
check(".dgo-trash" not in names(d.folders()) and d.resolve_path("/.dgo-trash") is None, "the trash folder is hidden from every listing")
check(raises(lambda: d.files(fid_of(".dgo-trash")), 404), "…and is not opened as a folder")
tr = d.files("", trashed=True)
check([r["name"] for r in tr] == ["a.txt"] and tr[0]["original"] == "/notes/a.txt" and tr[0]["trashed"], "the trash view lists it, with where it was")
write(os.path.join(DGO, "notes", "a.txt"), "second")
d.trash([fid_of("notes/a.txt")])
check(os.path.exists(os.path.join(DGO, ".dgo-trash", DAY, "notes", "a (2).txt")), "the same path trashed twice the same day: «a (2).txt»")
check(d.trash([fid_of("made")]) == 1 and [r["name"] for r in d.trashed_folders()] == ["made"], "trash a folder: the trash's folders")
st, _h, b = body(d.content(tr[0]["id"]))
check(st == 200 and b == b"0123456789", "a file in the trash can still be opened")
check(d.trash([tr[0]["id"]], restore=True) == 1 and open(os.path.join(DGO, "notes", "a.txt"), "rb").read() == b"0123456789",
      "restore puts it back where it was")
check(d.trash([r["id"] for r in d.trashed_folders()], restore=True) == 1 and os.path.isdir(os.path.join(DGO, "made", "by", "path")),
      "restore a folder")
check([r["name"] for r in d.files("", trashed=True)] == ["a.txt"], "what was restored leaves the trash; the rest stays")
check(raises(lambda: d.trash([fid_of("notes/a.txt")], restore=True), 400), "only an item in the trash is restored")
check(raises(lambda: d.rename(fid_of(f".dgo-trash/{DAY}/notes/a (2).txt"), "x"), 403), "the trash is written only by trash and restore")
check(os.path.exists(os.path.join(DGO, ".dgo-trash", DAY, "notes", "a (2).txt")), "nothing was ever deleted")
check(".dgo-trash" not in names(h.subfolders(fid_of("Desktop/DGO")))
      and raises(lambda: h.rename(fid_of(f"Desktop/DGO/.dgo-trash/{DAY}/notes/a (2).txt"), "x"), 403),
      "the DGO folder's trash is hidden and kept through the host's main directory too")

# ── the engine: the protocol, the declared drives, the admin ring ──────────────────────────────────────
import connections_client as cx  # noqa: E402
import engine  # noqa: E402

VAULT = {}
CALLS = []
WHO = {"status": 200, "doc": {"ok": True, "is_admin": True}, "down": False}


class Resp:
    def __init__(self, status, doc):
        self.status_code, self._doc = status, doc
        self.content = json.dumps(doc).encode()
        self.ok = status < 400

    def json(self):
        return self._doc

    def raise_for_status(self):
        if self.status_code >= 400:
            raise engine.requests.HTTPError(str(self.status_code))


def fake_get(url, params=None, headers=None, timeout=None):
    CALLS.append(("GET", url, dict(headers or {})))
    if url.endswith("/engine/whoami"):
        if WHO["down"]:
            raise engine.requests.ConnectionError("down")
        return Resp(WHO["status"], WHO["doc"])
    proto = (params or {}).get("protocol")
    return Resp(200, {"instances": [dict(v) for v in VAULT.values() if v["protocol"] == proto]})


RACE = {"on": False}


def fake_post(url, json=None, timeout=None):
    CALLS.append(("POST", url, json))
    iid = json.get("id")
    if RACE["on"]:                                  # the other worker made it a moment ago
        VAULT[iid] = {"id": iid, "protocol": json["protocol"], "label": json["label"], "account_hint": json.get("account_hint")}
    if iid in VAULT:
        return Resp(409, {"error": f"instance {iid} already exists"})
    VAULT[iid] = {"id": iid, "protocol": json["protocol"], "label": json["label"], "account_hint": json.get("account_hint")}
    return Resp(200, {"id": iid})


def fake_patch(url, json=None, timeout=None):
    CALLS.append(("PATCH", url, json))
    iid = url.rsplit("/", 1)[-1]
    if iid not in VAULT:
        return Resp(404, {"error": "unknown instance"})
    VAULT[iid]["label"] = (json or {}).get("label")
    return Resp(200, {"ok": True, "label": VAULT[iid]["label"], "changed": True})


def fake_delete(url, timeout=None):
    CALLS.append(("DELETE", url, None))
    VAULT.pop(url.rsplit("/", 1)[-1], None)
    return Resp(200, {"ok": True})


stub = types.SimpleNamespace(get=fake_get, post=fake_post, delete=fake_delete, patch=fake_patch,
                             RequestException=engine.requests.RequestException,
                             ConnectionError=engine.requests.ConnectionError, Timeout=engine.requests.Timeout,
                             HTTPError=engine.requests.HTTPError)
cx.requests = stub
engine.requests = stub
VAULT["drive_host-old"] = {"id": "drive_host-old", "protocol": "drive_host", "label": "old", "account_hint": "old"}

rep = engine.reconcile()
check(sorted(VAULT) == ["drive_host-dgo", "drive_host-host"] and VAULT["drive_host-dgo"]["account_hint"] == "dgo"
      and VAULT["drive_host-host"]["label"] == "התיקייה הראשית", "start: both declared drives made in the vault, under fixed ids")
check(rep["removed"] == ["drive_host-old"], "…a drive_host row no longer declared is removed")
rep2 = engine.reconcile()
check(not rep2["created"] and not rep2["removed"] and sorted(rep2["kept"]) == ["dgo", "host"], "…and the second pass changes nothing")
VAULT["drive_host-host"]["account_hint"] = "elsewhere"
cx.forget()
rep3 = engine.reconcile()
check(rep3["removed"] == ["drive_host-host"] and "host" in rep3["created"] and VAULT["drive_host-host"]["account_hint"] == "host",
      "a stale row holding a drive's fixed id is removed BEFORE that drive is made again")
del VAULT["drive_host-host"]
RACE["on"] = True
cx.forget()
rep4 = engine.reconcile()
RACE["on"] = False
check("host" in rep4["created"] and not rep4["errors"] and "drive_host-host" in VAULT,
      "two workers making one drive: the taken id (409) is a made drive, not an error")
cx.forget()
# a row whose label predates a language switch follows the declared name (DGO-3868)
loc = os.path.join(TMP, "locale-rename.json")
with open(loc, "w", encoding="utf-8") as _f:
    json.dump({"active": "en"}, _f)
os.environ["OFFICE_LOCALE_FILE"] = loc
VAULT["drive_host-dgo"]["label"] = "תיקיית DGO"
rep5 = engine.reconcile()
check(VAULT["drive_host-dgo"]["label"] == "DGO folder" and VAULT["drive_host-host"]["label"] == "Home folder"
      and not rep5["created"] and sorted(rep5["kept"]) == ["dgo", "host"],
      "an English office renames its vault rows to the declared English names — no row made, none removed")
os.environ.pop("OFFICE_LOCALE_FILE", None)
VAULT["drive_host-dgo"]["label"] = "DGO folder"

c = engine.app.test_client()
ops = c.get("/ops").get_json()
check(ops["interface"] == "drive-engine.v1" and ops["protocols"] == {"drive_host": {"private": False}} and ops["routes"] == [],
      "/ops: drive-engine.v1, protocol drive_host, NOT private (never the default), no routes")
acc = c.post("/v1/accounts", json={"instances": [VAULT["drive_host-dgo"], VAULT["drive_host-host"]]}).get_json()["accounts"]
check(all(a["first"] and a["is_admin"] and a["admin_only"] and not a["default"] for a in acc)
      and [a["label"] for a in acc] == ["תיקיית DGO", "התיקייה הראשית"], "accounts: first, admin-only, never default, by their declared names")
# an English office names the drives in English (DGO-3868): the locale.json the console and every app read
_loc = os.path.join(TMP, "locale.json")
with open(_loc, "w", encoding="utf-8") as _f:
    json.dump({"active": "en"}, _f)
os.environ["OFFICE_LOCALE_FILE"] = _loc
check([d["display_name"] for d in engine.declared()] == ["DGO folder", "Home folder"],
      "an English office names the drives in English, from display_name_en")
os.environ["OFFICE_LOCALE_FILE"] = os.path.join(TMP, "no-such-locale.json")
check([d["display_name"] for d in engine.declared()] == ["תיקיית DGO", "התיקייה הראשית"],
      "no locale file: the Hebrew names, as before")
os.environ.pop("OFFICE_LOCALE_FILE", None)

WHO.update(status=200, doc={"ok": True, "is_admin": True})
engine._admin_seen.clear()
r = c.post("/v1/describe", json={"connection_id": "drive_host-dgo"})
desc = r.get_json()
check(r.status_code == 200 and desc["protocol"] == "drive_host" and "subfolders" in desc["methods"] and "trash" in desc["methods"]
      and "delete" not in desc["methods"] and "store_file" in desc["streams"] and "content" in desc["streams"],
      "describe (an admin acting): the methods it has — no delete")
r = c.post("/v1/call/files", json={"connection_id": "drive_host-dgo", "args": [fid_of("notes")]})
check(r.status_code == 200 and "a.txt" in names(r.get_json()["result"]), "a call lists a folder")
r = c.get("/v1/content", query_string={"connection_id": "drive_host-dgo", "id": fid_of("notes/a.txt")}, headers={"Range": "bytes=0-3"})
check(r.status_code == 206 and r.data == b"0123", "/v1/content streams with Range")
r = c.get("/v1/content", query_string={"connection_id": "drive_host-dgo", "id": fid_of(".env")})
check(r.status_code == 403 and r.headers.get("X-Drive-Engine-Error") and b"SECRET" not in r.data, "/v1/content of a secret: 403, marked an error")
r = c.put("/v1/store", query_string={"connection_id": "drive_host-dgo", "size": 3, "name": "put.txt", "folder": fid_of("notes")}, data=b"put")
check(r.status_code == 200 and r.get_json()["result"]["name"] == "put.txt", "/v1/store streams an upload in")
r = c.post("/v1/call/rename", json={"connection_id": "drive_host-dgo", "args": [fid_of("data/drive/state/active.json"), "x"]})
check(r.status_code == 403, "a refused op keeps its status through the protocol")

WHO.update(doc={"ok": True, "is_admin": False})
engine._admin_seen.clear()
check(c.post("/v1/describe", json={"connection_id": "drive_host-dgo"}).status_code == 403, "not an admin (the bound drive's profile): 403")
WHO.update(doc={"ok": True, "is_admin": True})
engine._admin_seen.clear()
r = c.post("/v1/call/files", json={"connection_id": "drive_host-dgo", "args": [""]}, headers={"X-Drive-Profile-Key": "user2-key"})
seen = [h for m, u, h in CALLS if u.endswith("/engine/whoami")][-1]
check(r.status_code == 200 and seen.get("X-Drive-Profile-Key") == "user2-key", "a presented key is the one asked about")
WHO.update(doc={"ok": True, "is_admin": False})
engine._admin_seen.clear()
check(c.post("/v1/call/files", json={"connection_id": "drive_host-dgo", "args": [""]},
             headers={"X-Drive-Profile-Key": "user2-key"}).status_code == 403, "a key of a profile that is not an admin: 403")
WHO.update(status=401, doc={"error": "מפתח הפרופיל אינו תקף"})
engine._admin_seen.clear()
check(c.post("/v1/describe", json={"connection_id": "drive_host-dgo"}, headers={"X-Drive-Profile-Key": "bad"}).status_code == 401,
      "an unknown key: 401")
WHO.update(down=True)
engine._admin_seen.clear()
check(c.post("/v1/describe", json={"connection_id": "drive_host-dgo"}).status_code == 503, "«קבצים» does not answer: refused (503), never assumed")
WHO.update(down=False, status=200, doc={"ok": True, "is_admin": True})
engine._admin_seen.clear()
check(c.post("/v1/connect", json={"protocol": "drive_host", "label": "x", "secret": {}}).status_code == 400
      and c.post("/v1/disconnect", json={"connection_id": "drive_host-dgo"}).status_code == 400,
      "connect and disconnect are refused: the drives are declared")
check(c.post("/v1/describe", json={"connection_id": "drive_host-nope"}).status_code == 404, "an unknown drive: 404")
r = c.post("/v1/call/files", json={"connection_id": "drive_host-dgo", "args": [""]}, headers={"X-DGO-Office": "vps1"})
check(r.status_code == 403 and "result" not in (r.get_json() or {}), "a request relayed through a link door (X-DGO-Office): refused before anything is read")
check(c.get("/v1/content", query_string={"connection_id": "drive_host-dgo", "id": fid_of("AGENTS.md")},
            headers={"X-Forwarded-For": "93.184.216.4"}).status_code == 403, "…and through the edge (X-Forwarded-For)")
check(c.get("/healthz").get_json()["drives"] == {"dgo": True, "host": True}, "/healthz says which roots are mounted")

# what the engine makes belongs to the folder's owner, never to root: a root-owned file in an office's checkout breaks
# its own git (G94) and every later write of the office's user
if os.geteuid() == 0:
    own_dir = os.path.join(d.root, "owned-by-1000")
    os.makedirs(own_dir)
    os.chown(own_dir, 1000, 1000)
    d.store_file(io.BytesIO(b"abc"), 3, "", "up.txt", None, fid_of("owned-by-1000"))
    d.create_folder("sub", fid_of("owned-by-1000"))
    d.ensure_path("/owned-by-1000/a/b")
    got = {n: (os.stat(os.path.join(own_dir, n)).st_uid, os.stat(os.path.join(own_dir, n)).st_gid)
           for n in ("up.txt", "sub", "a", "a/b")}
    check(set(got.values()) == {(1000, 1000)}, f"what the engine makes takes its folder's owner, not root's: {got}")
else:
    print("  (ownership is checked only where the engine runs as root, as it does in its container)")

print(f"\n{'FAILED ' + str(len(FAILS)) if FAILS else 'ALL PASSED'}")
sys.exit(1 if FAILS else 0)
