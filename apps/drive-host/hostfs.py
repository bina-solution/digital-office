"""hostfs — a real folder of the computer as a drive of «קבצים» (protocol `drive_host`, DGO-2683).

The owner, 2026-11-28: «the entire host main directory and the dgo folder within it should be accessible in
drive … a full files app of the dgo os». One adapter per declared drive (app.json `engine.profiles`): its
root is the folder mounted at /roots/<drive id> — `dgo`, the DGO folder (the checkout), and `host`, the
host's main directory. There is no index: the folder IS the drive, read when asked.

IDS. A file's or a folder's id is its path relative to the root, urlsafe-base64 with a `p` before it (the
root is ''). Never an absolute path, never a path of the container: an id names a place inside its own
root and nothing else, and a rename or a move gives the item a new id (the folder changed, not an index).

THE GUARDS, each checked here on every op and held by test_engine.py:
  * no path leaves its root — a `..` segment is refused, every path is resolved (symlinks included) and
    one whose target is outside the root is refused; a link that leaves is not even listed;
  * a SECRET is listed by its name, and its bytes are never served, searched or pictured: `.env` and
    `.env.*` (not `.env.ex` / `.env.example`), `*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`, `.ssh/`,
    `*credentials*.json`, and the vault's folder `data/connections/` of the DGO folder. A secret is not
    renamed, moved or trashed from here either: `.env` going to the trash takes the office down;
  * a READ-ONLY zone is listed and read, never written into or out of: `.git/`, `data/`, `.generated/` of
    the DGO folder — the live state of running services. Through the host's main directory the DGO folder
    is found by identity (the same folder as /roots/dgo), wherever it sits under it, and neither it nor a
    folder that holds it is renamed, moved or trashed (that would move the running office);
  * the trash never deletes: an item goes to `<root>/.dgo-trash/<UTC date>/<its path>`, recorded in
    `.dgo-trash/.manifest.jsonl`; that folder is hidden from every listing and is the drive's trash view.
"""
import base64
import fcntl
import fnmatch
import json
import os
import re
import secrets as _secrets
import shutil
import time
import unicodedata
from datetime import datetime, timezone

import media
from opsupport import AdapterError

ROOTS_DIR = os.environ.get("DRIVE_HOST_ROOTS", "/roots")
#: the DGO folder: the drive that IS it, and the folder another drive finds it by (its identity)
DGO_DRIVE = "dgo"
TRASH = ".dgo-trash"
MANIFEST = ".manifest.jsonl"
PART = ".dgo-upload-"
PROTOCOL = "drive_host"

SECRET_NAMES = ("*.pem", "*.key", "id_rsa*", "id_ed25519*", "*credentials*.json")
SECRET_DIRS = (".ssh",)
ENV_OK = (".env.ex", ".env.example")
#: relative to the DGO folder
SECRET_ZONES = ("data/connections",)
READONLY_ZONES = (".git", "data", ".generated")
#: the system label the screen already reads: an item an app keeps (no rename, move or trash offered)
ZONE_LABEL = "DGO"

SEARCH_BUDGET_S = float(os.environ.get("DRIVE_HOST_SEARCH_SECONDS", "8"))
SEARCH_MAX_ENTRIES = int(os.environ.get("DRIVE_HOST_SEARCH_ENTRIES", "200000"))
THUMB_MAX_BYTES = 50 * 1024 * 1024
_THUMBABLE = ("image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp")


# ── ids ─────────────────────────────────────────────────────────────────────────────
def fid_of(rel):
    return "" if not rel else "p" + base64.urlsafe_b64encode(rel.encode("utf-8")).decode("ascii").rstrip("=")


def rel_of(fid):
    """The relative path an id names, refused when it is not one of ours or climbs."""
    fid = str(fid or "")
    if fid in ("", "root"):
        return ""
    if not fid.startswith("p") or len(fid) > 8192:
        raise AdapterError("מזהה לא מוכר בכונן הזה", 404)
    body = fid[1:]
    try:
        # strict: a character outside the alphabet is not skipped (it would turn `p%%%` into the root)
        rel = base64.b64decode(body + "=" * (-len(body) % 4), altchars=b"-_", validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise AdapterError("מזהה לא מוכר בכונן הזה", 404)
    if not rel:
        raise AdapterError("מזהה לא מוכר בכונן הזה", 404)
    return clean_rel(rel)


def clean_rel(rel):
    """'a/b/c' — never absolute, never `..`, never a NUL. `.` and empty segments are dropped."""
    rel = str(rel or "")
    if "\x00" in rel:
        raise AdapterError("נתיב לא תקין", 400)
    segs = [s for s in rel.replace("\\", "/").split("/") if s not in ("", ".")]
    if ".." in segs:
        raise AdapterError("נתיב אינו יכול להכיל ..", 400)
    return "/".join(segs)


def clean_name(name):
    """A new name: NFC, trimmed, never a path."""
    n = unicodedata.normalize("NFC", str(name or "")).strip()
    if not n or n in (".", ".."):
        raise AdapterError("שם ריק אינו שם", 400)
    if "/" in n or "\\" in n or "\x00" in n:
        raise AdapterError("שם אינו יכול להכיל / או \\", 400)
    if len(n.encode("utf-8")) > 255:
        raise AdapterError("השם ארוך מדי", 400)
    return n


def _own(path):
    """A file or folder this engine makes belongs to whoever owns the folder it is made in. The container runs as root,
    and a root-owned file in an office's checkout breaks its own git (G94) and every later write of the office's user;
    so what is made takes its parent's owner. Where the engine is not root (or the mount ignores owners: /mnt/c) this
    changes nothing."""
    if os.geteuid() != 0:
        return
    try:
        st = os.stat(os.path.dirname(os.path.abspath(path)))
        cur = os.lstat(path)
        if (cur.st_uid, cur.st_gid) != (st.st_uid, st.st_gid):
            os.lchown(path, st.st_uid, st.st_gid)
    except OSError:
        pass


def _utc16(ts):
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError, TypeError):
        return ""


def _inside(real, root):
    return real == root or real.startswith(root.rstrip("/") + "/")


def _dgo_identity():
    try:
        st = os.stat(os.path.join(ROOTS_DIR, DGO_DRIVE))
        return st.st_dev, st.st_ino
    except OSError:
        return None


def _mounts():
    """{mount point: (device, the path inside its filesystem)} of this container — /proc/self/mountinfo."""
    out = {}
    unesc = lambda s: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)  # noqa: E731
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                p = line.split()
                if len(p) > 4:
                    out[unesc(p[4])] = (p[2], unesc(p[3]))
    except OSError:
        pass
    return out


_DGO_AT = {}
SEARCH_DGO_DIRS = 3000


def dgo_location(root, real_root):
    """Where the DGO folder sits inside `root` ('' = it is the root), or None when it is not there — found once
    per process: from the mounts (the same filesystem, one path under the other), then confirmed by identity,
    else by a bounded walk of the top levels comparing identity."""
    if real_root in _DGO_AT:
        return _DGO_AT[real_root]
    ident, found = _dgo_identity(), None
    if ident:
        m = _mounts()
        a, b = m.get(root), m.get(os.path.join(ROOTS_DIR, DGO_DRIVE))
        if a and b and a[0] == b[0] and (b[1] == a[1] or b[1].startswith(a[1].rstrip("/") + "/")):
            cand = os.path.relpath(b[1], a[1]).replace(os.sep, "/")
            cand = "" if cand == "." else cand
            try:
                st = os.stat(os.path.join(real_root, cand))
                found = cand if (st.st_dev, st.st_ino) == ident else None
            except OSError:
                found = None
        if found is None:
            queue, seen, t0 = [("", 0)], 0, time.time()
            while queue and seen < SEARCH_DGO_DIRS and time.time() - t0 < 3:
                rel, depth = queue.pop(0)
                try:
                    st = os.stat(os.path.join(real_root, rel) if rel else real_root)
                except OSError:
                    continue
                seen += 1
                if (st.st_dev, st.st_ino) == ident:
                    found = rel
                    break
                if depth >= 4:
                    continue
                try:
                    with os.scandir(os.path.join(real_root, rel) if rel else real_root) as it:
                        for e in it:
                            if e.is_dir(follow_symlinks=False) and e.name != TRASH:
                                queue.append((f"{rel}/{e.name}" if rel else e.name, depth + 1))
                except OSError:
                    continue
    _DGO_AT[real_root] = found
    return found


def secret_name(name):
    n = (name or "").lower()
    if n == ".env" or (n.startswith(".env.") and n not in ENV_OK):
        return True
    return any(fnmatch.fnmatchcase(n, p) for p in SECRET_NAMES)


class HostDrive:
    """One declared drive: its root, its name, and every op of the drive interface the screen asks."""

    protocol = PROTOCOL

    def __init__(self, drive_id, label=None, roots_dir=None):
        self.drive_id = drive_id
        self.profile_id = drive_id
        self.label = label or drive_id
        self.root = os.path.join(roots_dir or ROOTS_DIR, drive_id)
        self.real_root = os.path.realpath(self.root)
        self.is_dgo = drive_id == DGO_DRIVE
        self._dgo_id = None if self.is_dgo else _dgo_identity()
        # where the DGO folder sits in this root (None: not found — then each path is asked by identity)
        self._dgo_at = "" if self.is_dgo else dgo_location(self.root, self.real_root)
        self._not_dgo = set()

    # ── where a path is, and what it is ─────────────────────────────────────────────
    def _place(self, rel, must_exist=True):
        """(absolute path, its real relative path) — refused when it leaves the root (a symlink anywhere in
        it included) or, with `must_exist`, when nothing is there."""
        rel = clean_rel(rel)
        path = os.path.join(self.root, rel) if rel else self.root
        real = os.path.realpath(path)
        if not _inside(real, self.real_root):
            raise AdapterError("הנתיב מוביל אל מחוץ לכונן — הגישה נחסמה", 403)
        if must_exist and not os.path.exists(path):
            raise AdapterError("הפריט אינו קיים", 404)
        real_rel = os.path.relpath(real, self.real_root)
        return path, ("" if real_rel == "." else real_rel.replace(os.sep, "/"))

    def _dgo_rel(self, real_rel):
        """The path relative to the DGO folder when it is inside it, else None. The DGO drive is the folder;
        another drive finds it by identity (the same device and inode as /roots/dgo) — once found, kept."""
        if self.is_dgo:
            return real_rel
        if self._dgo_at is not None:
            at = self._dgo_at
            if not at:
                return real_rel
            if real_rel == at or real_rel.startswith(at + "/"):
                return real_rel[len(at) + 1:]
            return None
        if self._dgo_id is None:
            return None
        parts = real_rel.split("/") if real_rel else []
        for i in range(0, len(parts) + 1):
            pre = "/".join(parts[:i])
            if pre in self._not_dgo:
                continue
            try:
                st = os.stat(os.path.join(self.real_root, *parts[:i]))
            except OSError:
                return None
            if (st.st_dev, st.st_ino) == self._dgo_id:
                self._dgo_at = pre
                return "/".join(parts[i:])
            if len(self._not_dgo) > 200000:
                self._not_dgo.clear()
            self._not_dgo.add(pre)              # each folder is asked once: a listing stays one stat a row
        return None

    def _is_secret(self, rel, real_rel=None):
        for r in {rel, real_rel if real_rel is not None else rel}:
            segs = r.split("/") if r else []
            if any(s.lower() in SECRET_DIRS for s in segs[:-1]) or (segs and secret_name(segs[-1])):
                return True
            d = self._dgo_rel(r)
            if d is not None and any(d == z or d.startswith(z + "/") for z in SECRET_ZONES):
                return True
        return False

    def _secret_dir(self, rel):
        """A folder whose contents are all secret (`.ssh/`, the vault's folder)."""
        segs = rel.split("/") if rel else []
        if any(s.lower() in SECRET_DIRS for s in segs):
            return True
        d = self._dgo_rel(rel)
        return d is not None and any(d == z or d.startswith(z + "/") for z in SECRET_ZONES)

    def _readonly(self, real_rel):
        d = self._dgo_rel(real_rel)
        return d is not None and bool(d) and d.split("/")[0] in READONLY_ZONES

    def _own_trash(self, rel):
        """Inside this drive's own trash (`<root>/.dgo-trash/…`): what trash and restore write."""
        return bool(rel) and rel.split("/")[0] == TRASH

    def _hidden(self, rel):
        """This drive's trash — or the DGO folder's, seen through the host's main directory."""
        if self._own_trash(rel):
            return True
        d = self._dgo_rel(rel) if rel else None
        return bool(d) and d.split("/")[0] == TRASH

    def _writable(self, rel, what="לשנות"):
        """The checks of every write: not the root, not the trash, not a read-only zone, not a secret."""
        path, real_rel = self._place(rel, must_exist=False)
        if self._hidden(rel) or self._hidden(real_rel):
            raise AdapterError("האשפה של הכונן נכתבת רק בהעברה לאשפה ובשחזור ממנה", 403)
        if self._readonly(real_rel):
            raise AdapterError(f"זהו אזור לקריאה בלבד (מצב חי של שירותים פועלים) — אי אפשר {what} כאן", 403)
        if self._is_secret(rel, real_rel) or self._secret_dir(real_rel):
            raise AdapterError(f"זהו קובץ סודי — אי אפשר {what} אותו מכאן", 403)
        return path, real_rel

    def _movable(self, rel, what):
        """A source of rename, move or trash: writable, and neither the DGO folder nor a folder that holds it —
        moving `Desktop` from the host's main directory would move the running office with it."""
        path, real_rel = self._writable(rel, what)
        if not self.is_dgo and self._dgo_id is not None:
            self._dgo_rel(real_rel)                         # finds the DGO folder by identity if it is this path
            at = self._dgo_at
            refuse = f"התיקייה הזו מחזיקה את תיקיית DGO של הלשכה הפועלת — אי אפשר {what} אותה"
            if at is not None:
                if not real_rel or real_rel == at or at.startswith(real_rel + "/"):
                    raise AdapterError(refuse, 403)
            elif os.path.isdir(path) and not os.path.islink(path) and self._may_hold_dgo(path):
                raise AdapterError(refuse, 403)              # where it sits is not known: a folder that may hold it stays
        return path, real_rel

    def _may_hold_dgo(self, path, limit=5000):
        """Is the DGO folder somewhere under `path` — or is `path` too large to tell (then: it may)?"""
        queue, seen = [path], 0
        while queue:
            cur = queue.pop()
            seen += 1
            if seen > limit:
                return True
            try:
                st = os.stat(cur)
                if (st.st_dev, st.st_ino) == self._dgo_id:
                    return True
                with os.scandir(cur) as it:
                    queue += [e.path for e in it if e.is_dir(follow_symlinks=False)]
            except OSError:
                continue
        return False

    def _writable_folder(self, folder_rel, what="לכתוב"):
        path, real_rel = self._writable(folder_rel, what) if folder_rel else (self.root, "")
        if folder_rel and self._readonly(real_rel):
            raise AdapterError(f"זהו אזור לקריאה בלבד — אי אפשר {what} כאן", 403)
        if not os.path.isdir(path):
            raise AdapterError("תיקיית היעד אינה קיימת", 404)
        return path

    # ── rows ────────────────────────────────────────────────────────────────────────
    def _flags(self, rel, real_rel, row):
        if self._readonly(real_rel):
            row["readonly"] = True
            row["system"] = ZONE_LABEL
        if self._is_secret(rel, real_rel) or self._secret_dir(real_rel):
            row["secret"] = True
            row["system"] = ZONE_LABEL
        return row

    def _file_row(self, rel, st, real_rel=None):
        name = rel.rsplit("/", 1)[-1]
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        row = {"id": fid_of(rel), "name": name, "folder": fid_of(parent), "size": int(st.st_size),
               "mime": media.mime_for(name), "created": _utc16(st.st_mtime), "link": "",
               "starred": False, "opened": "", "md5": "", "owner": self.label, "owner_id": self.drive_id,
               "mine": True, "shared": []}
        return self._flags(rel, real_rel if real_rel is not None else rel, row)

    def _folder_row(self, rel, st=None, real_rel=None):
        name = rel.rsplit("/", 1)[-1] if rel else self.label
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        row = {"id": fid_of(rel), "name": name, "parent": fid_of(parent) or None, "count": None,
               "last": _utc16(st.st_mtime) if st else None, "system": None, "starred": False,
               "lazy": True, "owner": self.label, "owner_id": self.drive_id, "mine": True}
        return self._flags(rel, real_rel if real_rel is not None else rel, row)

    def _entries(self, folder_rel):
        """[(rel, real_rel, stat, is_dir)] of a folder, each inside the root; what cannot be read is left out."""
        path, real_rel = self._place(folder_rel)
        if not os.path.isdir(path):
            raise AdapterError("התיקייה אינה קיימת", 404)
        out = []
        # a trash lives at a root: this drive's, or the DGO folder's when this folder is it
        trash_here = not folder_rel or self._dgo_rel(real_rel) == ""
        try:
            it = os.scandir(path)
        except PermissionError:
            raise AdapterError("אין הרשאה לקרוא את התיקייה הזו", 403)
        except OSError:
            raise AdapterError("התיקייה אינה זמינה", 404)
        with it:
            for e in it:
                name = e.name
                try:
                    name.encode("utf-8")
                except UnicodeEncodeError:
                    continue                               # a name no page can show, nor any id carry
                if (trash_here and name == TRASH) or name.startswith(PART):
                    continue
                rel = f"{folder_rel}/{name}" if folder_rel else name
                try:
                    if e.is_symlink():
                        real = os.path.realpath(e.path)
                        if not _inside(real, self.real_root):
                            continue                       # a link out of the root is not shown at all
                        r_rel = os.path.relpath(real, self.real_root).replace(os.sep, "/")
                        r_rel = "" if r_rel == "." else r_rel
                    else:
                        r_rel = f"{real_rel}/{name}" if real_rel else name
                    st = e.stat()
                    is_dir = e.is_dir()
                except OSError:
                    continue
                out.append((rel, r_rel, st, is_dir))
        return out

    # ── readiness ───────────────────────────────────────────────────────────────────
    def probe(self):
        if not os.path.isdir(self.root):
            return f"התיקייה של הכונן «{self.label}» אינה מחוברת לשירות"
        if not os.access(self.root, os.R_OK | os.X_OK):
            return f"אין הרשאה לקרוא את התיקייה של «{self.label}»"
        return None

    # ── folders ─────────────────────────────────────────────────────────────────────
    def folders(self):
        """The root's own folders, each `lazy`: what is inside one comes when it is opened (subfolders)."""
        return [self._folder_row(rel, st, r_rel) for rel, r_rel, st, d in self._entries("") if d]

    def subfolders(self, fid, trail=False):
        """The folders directly inside `fid`; with `trail`, the folders above it too (the chain from the top
        down to `fid` itself), so a page opened deep in the tree can draw its path."""
        rel = rel_of(fid)
        if self._hidden(rel):
            raise AdapterError("הפריט אינו קיים", 404)
        out = [self._folder_row(r, st, rr) for r, rr, st, d in self._entries(rel) if d]
        if trail and rel:
            segs = rel.split("/")
            for i in range(1, len(segs) + 1):
                up = "/".join(segs[:i])
                p, rr = self._place(up)
                try:
                    st = os.stat(p)
                except OSError:
                    st = None
                out.append(self._folder_row(up, st, rr))
        return out

    def create_folder(self, name, parent="", system=None):
        name = clean_name(name)
        prel = rel_of(parent)
        self._writable_folder(prel, "ליצור תיקייה")
        rel = f"{prel}/{name}" if prel else name
        path, _r = self._writable(rel, "ליצור")
        if os.path.lexists(path):
            raise AdapterError(f"כבר יש פריט בשם «{name}» בתיקייה הזו", 409)
        os.mkdir(path)
        _own(path)
        return {"id": fid_of(rel), "name": name, "parent": fid_of(prel) or None, "system": None}

    # ── paths ───────────────────────────────────────────────────────────────────────
    def _split(self, path):
        return clean_rel(unicodedata.normalize("NFC", str(path or "")))

    def resolve_path(self, path):
        rel = self._split(path)
        if self._hidden(rel):
            return None
        try:
            p, rr = self._place(rel)
        except AdapterError as e:
            if e.status == 404:
                return None
            raise
        if os.path.isdir(p):
            return ("folder", {"id": fid_of(rel), "name": rel.rsplit("/", 1)[-1] if rel else "", "path": "/" + rel})
        return ("file", self._file_row(rel, os.stat(p), rr))

    def ensure_path(self, path, system=None):
        rel = self._split(path)
        cur = ""
        for seg in (rel.split("/") if rel else []):
            nxt = f"{cur}/{clean_name(seg)}" if cur else clean_name(seg)
            p, _rr = self._place(nxt, must_exist=False)
            if not os.path.isdir(p):
                if os.path.lexists(p):
                    raise AdapterError(f"«{seg}» הוא קובץ, לא תיקייה", 409)
                self._writable(nxt, "ליצור תיקייה")
                try:
                    os.mkdir(p)
                    _own(p)
                except FileExistsError:
                    pass
            cur = nxt
        return fid_of(cur)

    def path_of(self, folder):
        return "/" + rel_of(folder)

    def free_name(self, folder, name):
        frel = rel_of(folder)
        base, _r = self._place(frel)
        if not os.path.lexists(os.path.join(base, name)):
            return name
        stem, dot, ext = name.rpartition(".")
        stem, ext = (stem, "." + ext) if dot and stem else (name, "")
        n = 2
        while os.path.lexists(os.path.join(base, f"{stem} ({n}){ext}")):
            n += 1
        return f"{stem} ({n}){ext}"

    # ── items ───────────────────────────────────────────────────────────────────────
    def files(self, folder="", trashed=False, view="", created_after=None, limit=1000, offset=0):
        """A folder's files, newest first; the trash's files with `trashed`."""
        lim, off = max(1, min(int(limit or 1000), 5000)), max(0, int(offset or 0))
        if trashed:
            rows = [r for r in self._trash_rows() if r["kind"] == "file"]
            return rows[off:off + lim]
        rel = rel_of(folder)
        if self._hidden(rel):
            raise AdapterError("הפריט אינו קיים", 404)
        rows = [self._file_row(r, st, rr) for r, rr, st, d in self._entries(rel) if not d]
        rows.sort(key=lambda x: x["created"], reverse=True)
        if created_after:
            cut = str(created_after).replace("T", " ")[:16]
            rows = [x for x in rows if x["created"] >= cut]
        return rows[off:off + lim]

    def _file(self, fid):
        rel = rel_of(fid)
        try:
            p, rr = self._place(rel)
        except AdapterError as e:
            if e.status == 404:
                return None
            raise
        if not rel or os.path.isdir(p):
            return None
        row = self._file_row(rel, os.stat(p), rr)
        if self._hidden(rel):
            row["trashed"] = True
        return row

    def views(self):
        return []

    def storage(self):
        """The disk the drive is on (used of total), and what its trash holds."""
        out = {}
        try:
            du = shutil.disk_usage(self.root)
            out.update(used=int(du.used), limit=int(du.total), free=int(du.free),
                       percent=round(100.0 * du.used / max(1, du.total), 2))
        except OSError:
            out.update(used=0)
        n = size = 0
        t = os.path.join(self.root, TRASH)
        for dp, dn, fn in os.walk(t):
            for f in fn:
                if f == MANIFEST and dp == t:
                    continue
                try:
                    size += os.lstat(os.path.join(dp, f)).st_size
                    n += 1
                except OSError:
                    pass
            if n > 100000:
                break
        out.update(trash_files=n, trash_used=size)
        return out

    # ── search: by name, never into a secret, never a secret ────────────────────────
    _search_cache = {}

    def _walk_search(self, term):
        key = (self.drive_id, term)
        hit = self._search_cache.get(key)
        if hit and hit[0] > time.time():
            return hit[1], hit[2]
        want = unicodedata.normalize("NFC", term).casefold()
        files, folders = [], []
        queue, seen, t0 = [""], 0, time.time()
        while queue and seen < SEARCH_MAX_ENTRIES and time.time() - t0 < SEARCH_BUDGET_S:
            cur = queue.pop(0)
            try:
                entries = self._entries(cur)
            except AdapterError:
                continue
            for rel, rr, st, is_dir in entries:
                seen += 1
                if self._is_secret(rel, rr) or self._secret_dir(rr):
                    continue
                name = rel.rsplit("/", 1)[-1]
                match = want in unicodedata.normalize("NFC", name).casefold()
                if is_dir:
                    if name != ".git" and not os.path.islink(os.path.join(self.root, rel)):
                        queue.append(rel)          # a link is shown, not walked twice; a repository's insides are not names
                    if match:
                        folders.append(self._folder_row(rel, st, rr))
                elif match:
                    files.append(self._file_row(rel, st, rr))
        files.sort(key=lambda x: x["created"], reverse=True)
        self._search_cache.clear()
        self._search_cache[key] = (time.time() + 10, files, folders)
        return files, folders

    def search(self, term, limit=200):
        return self._walk_search(str(term or ""))[0][:int(limit)]

    def search_folders(self, term, limit=50):
        return self._walk_search(str(term or ""))[1][:int(limit)]

    # ── changes: rename, move ───────────────────────────────────────────────────────
    def rename(self, fid, name):
        rel = rel_of(fid)
        if not rel:
            raise AdapterError("אי אפשר לשנות את שם הכונן עצמו", 403)
        name = clean_name(name)
        src, _rr = self._movable(rel, "לשנות את שמו של")
        if not os.path.lexists(src):
            raise AdapterError("הפריט אינו קיים", 404)
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        new_rel = f"{parent}/{name}" if parent else name
        if new_rel == rel:
            return 1
        dst, _r = self._writable(new_rel, "לתת את השם")
        if os.path.lexists(dst) and not _same(src, dst):        # a case-only rename on a Windows disk is one file
            raise AdapterError(f"כבר יש פריט בשם «{name}» בתיקייה הזו", 409)
        os.rename(src, dst)
        return 1

    def move(self, ids, to):
        to_rel = rel_of(to)
        dest = self._writable_folder(to_rel, "להעביר")
        moved = 0
        for fid in [i for i in ([ids] if isinstance(ids, str) else list(ids or [])) if i]:
            rel = rel_of(fid)
            if not rel:
                raise AdapterError("אי אפשר להעביר את הכונן עצמו", 403)
            src, _rr = self._movable(rel, "להעביר")
            if not os.path.lexists(src):
                raise AdapterError("הפריט אינו קיים", 404)
            if os.path.isdir(src) and (to_rel == rel or to_rel.startswith(rel + "/")):
                raise AdapterError("אי אפשר להעביר תיקייה לתוך עצמה", 409)
            name = rel.rsplit("/", 1)[-1]
            if (rel.rsplit("/", 1)[0] if "/" in rel else "") == to_rel:
                continue                                   # already there
            name = self.free_name(to, name)
            new_rel = f"{to_rel}/{name}" if to_rel else name
            self._writable(new_rel, "להעביר")
            _move(src, os.path.join(dest, name))
            moved += 1
        return moved

    # ── the trash: a folder of the drive, never a delete ────────────────────────────
    def _trash_dir(self):
        return os.path.join(self.root, TRASH)

    def _manifest(self, mode="r"):
        if not os.path.isdir(self._trash_dir()):
            os.makedirs(self._trash_dir(), exist_ok=True)
            _own(self._trash_dir())
        f = open(os.path.join(self._trash_dir(), MANIFEST), mode, encoding="utf-8")
        if mode != "r":
            _own(os.path.join(self._trash_dir(), MANIFEST))
        return f

    def _manifest_rows(self):
        try:
            with self._manifest("r") as f:
                _lock(f, fcntl.LOCK_SH)
                return [json.loads(line) for line in f if line.strip()]
        except (OSError, ValueError):
            return []

    def _trash_rows(self):
        out = []
        for m in self._manifest_rows():
            rel = f"{TRASH}/{m.get('to') or ''}"
            p = os.path.join(self.root, rel)
            if not m.get("to") or not os.path.lexists(p):
                continue
            try:
                st = os.lstat(p)
            except OSError:
                continue
            frm = m.get("from") or ""
            parent = frm.rsplit("/", 1)[0] if "/" in frm else ""
            if m.get("kind") == "folder":
                row = self._folder_row(rel, st)
                row.update(parent=fid_of(parent) or None, trashed=True, lazy=False, original="/" + frm)
            else:
                row = self._file_row(rel, st)
                row.update(folder=fid_of(parent), trashed=True, original="/" + frm)
            row["name"] = frm.rsplit("/", 1)[-1] or row["name"]
            row["last"] = row["created"] = _utc16(m.get("at") or st.st_mtime)
            row["kind"] = m.get("kind") or "file"
            out.append(row)
        out.sort(key=lambda r: r["created"], reverse=True)
        return out

    def trashed_folders(self):
        return [r for r in self._trash_rows() if r["kind"] == "folder"]

    def trash(self, ids, restore=False):
        ids = [i for i in ([ids] if isinstance(ids, str) else list(ids or [])) if i]
        return self._restore(ids) if restore else self._to_trash(ids)

    def _to_trash(self, ids):
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        n = 0
        for fid in ids:
            rel = rel_of(fid)
            if not rel:
                raise AdapterError("אי אפשר להעביר את הכונן עצמו לאשפה", 403)
            src, _rr = self._movable(rel, "להעביר לאשפה")
            if not os.path.lexists(src):
                continue
            kind = "folder" if os.path.isdir(src) and not os.path.islink(src) else "file"
            to = f"{day}/{rel}"
            dst = os.path.join(self._trash_dir(), to)
            if os.path.lexists(dst):
                stem, dot, ext = to.rpartition(".")
                stem, ext = (stem, "." + ext) if dot and "/" not in ext and stem else (to, "")
                k = 2
                while os.path.lexists(os.path.join(self._trash_dir(), f"{stem} ({k}){ext}")):
                    k += 1
                to = f"{stem} ({k}){ext}"
                dst = os.path.join(self._trash_dir(), to)
            if not os.path.isdir(os.path.dirname(dst)):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                _own(os.path.dirname(dst))
            _move(src, dst)
            with self._manifest("a") as f:
                _lock(f, fcntl.LOCK_EX)
                f.write(json.dumps({"to": to, "from": rel, "kind": kind, "at": time.time()}, ensure_ascii=False) + "\n")
            n += 1
        return n

    def _restore(self, ids):
        wanted = set()
        for fid in ids:
            rel = rel_of(fid)
            if not self._own_trash(rel) or rel == TRASH:
                raise AdapterError("אפשר לשחזר רק פריט שבאשפה", 400)
            wanted.add(rel[len(TRASH) + 1:])
        n = 0
        with self._manifest("a+") as f:
            _lock(f, fcntl.LOCK_EX)
            f.seek(0)
            rows = [json.loads(line) for line in f if line.strip()]
            keep = []
            for m in rows:
                if m.get("to") not in wanted:
                    keep.append(m)
                    continue
                src = os.path.join(self._trash_dir(), m["to"])
                frm = m.get("from") or ""
                parent = frm.rsplit("/", 1)[0] if "/" in frm else ""
                if not os.path.lexists(src):
                    continue
                self._writable(frm, "לשחזר")
                pdir, _r = self._place(parent, must_exist=False)
                if not os.path.isdir(pdir):
                    os.makedirs(pdir, exist_ok=True)
                    _own(pdir)
                name = self.free_name(fid_of(parent), frm.rsplit("/", 1)[-1])
                _move(src, os.path.join(pdir, name))
                n += 1
            f.seek(0)
            f.truncate()
            for m in keep:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")
        return n

    # ── bytes in ────────────────────────────────────────────────────────────────────
    def store_file(self, src, size, md5, name, mime, folder="", oid=None):
        """Stream one file into `folder` under a name not taken (an existing file is never overwritten):
        written beside it under a hidden part name, then renamed into place once whole."""
        name = clean_name(name)
        frel = rel_of(folder)
        dest = self._writable_folder(frel, "להעלות קבצים")
        part = os.path.join(dest, f"{PART}{_secrets.token_hex(6)}.part")
        got = 0
        try:
            with open(part, "xb") as out:
                while True:
                    buf = src.read(1 << 20)
                    if not buf:
                        break
                    out.write(buf)
                    got += len(buf)
            if size is not None and int(size) and got != int(size):
                raise AdapterError("הקובץ לא הגיע בשלמותו — לא נשמר", 400)
            final = self.free_name(folder, name)
            os.rename(part, os.path.join(dest, final))
            _own(os.path.join(dest, final))
        except BaseException:
            try:
                os.unlink(part)
            except OSError:
                pass
            raise
        rel = f"{frel}/{final}" if frel else final
        return self._file(fid_of(rel))

    def upload(self, folder, filename, mime, data):
        import io
        data = data or b""
        return self.store_file(io.BytesIO(data), len(data), "", filename, mime, folder)

    # ── bytes out ───────────────────────────────────────────────────────────────────
    def _readable(self, fid):
        rel = rel_of(fid)
        p, rr = self._place(rel)
        if not rel or os.path.isdir(p):
            raise AdapterError("זו תיקייה, לא קובץ", 404)
        if self._is_secret(rel, rr) or self._secret_dir(rr):
            raise AdapterError("זהו קובץ סודי — תוכנו אינו מוצג", 403)
        return rel, p

    def content(self, fid, range_header=None, want="inline"):
        rel, p = self._readable(fid)
        try:
            fh = open(p, "rb")
        except PermissionError:
            raise AdapterError("אין הרשאה לקרוא את הקובץ", 403)
        except OSError:
            raise AdapterError("הקובץ אינו זמין", 404)
        st = os.fstat(fh.fileno())
        size = st.st_size
        name = rel.rsplit("/", 1)[-1]
        hdrs = media.serve_headers(name, media.mime_for(name), want, etag=f"{size:x}-{st.st_mtime_ns:x}")
        start, end, status = 0, size - 1, 200
        rng = parse_range(range_header, size) if size else None
        if rng == "bad":
            fh.close()
            return 416, {**hdrs, "Content-Range": f"bytes */{size}", "Content-Length": "0"}, iter([b""])
        if rng:
            start, end = rng
            status = 206
            hdrs["Content-Range"] = f"bytes {start}-{end}/{size}"
        hdrs["Content-Length"] = str(max(0, end - start + 1))
        return status, hdrs, _chunks(fh, start, end - start + 1)

    def thumb(self, item, size):
        try:
            rel, p = self._readable((item or {}).get("id") or "")
        except AdapterError:
            return None
        if media.mime_for(rel) not in _THUMBABLE or os.path.getsize(p) > THUMB_MAX_BYTES:
            return None
        try:
            import io

            from PIL import Image
            with Image.open(p) as im:
                im.thumbnail((int(size or 256), int(size or 256)))
                out = io.BytesIO()
                im.convert("RGB").save(out, "WEBP", quality=80)
                return out.getvalue(), "image/webp"
        except Exception:                               # noqa: BLE001 — no picture is an answer
            return None


def parse_range(header, size):
    """(start, end) of a single `bytes=` range, None when there is none, "bad" when it cannot be served."""
    h = (header or "").strip()
    if not h.startswith("bytes=") or "," in h:
        return None
    a, _, b = h[6:].strip().partition("-")
    try:
        if a == "":
            n = int(b)
            if n <= 0:
                return "bad"
            return max(0, size - n), size - 1
        start = int(a)
        end = int(b) if b else size - 1
    except ValueError:
        return None
    if start >= size or start > end:
        return "bad"
    return start, min(end, size - 1)


def _chunks(fh, start, length):
    try:
        fh.seek(start)
        left = length
        while left > 0:
            buf = fh.read(min(65536, left))
            if not buf:
                break
            left -= len(buf)
            yield buf
    finally:
        fh.close()


def _lock(f, how):
    """An advisory lock on the trash's record, where the filesystem has them (a Windows disk may not)."""
    try:
        fcntl.flock(f, how)
    except OSError:
        pass


def _same(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _move(src, dst):
    try:
        os.rename(src, dst)
    except OSError as e:
        if e.errno != 18:                                # EXDEV: another filesystem under the same root
            raise
        shutil.move(src, dst)
