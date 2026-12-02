#!/usr/bin/env python3
"""apps/meet — a recording made ELSEWHERE (a Zoom meeting, a phone's recorder) becomes a meeting of this office.

DGO-2364 (the owner, 2026-11-24: «…זום דסקטופ בלשכה … והאוטומציה לסנכרן הכל לתוך פגישות לשכה»; exu107 [12:39]:
«כל פעם שתהיה פגישה בזום זה אוטומטי יעלה לפה גם הסרטון גם התמלול»).

A meeting, to «פגישות», is one folder in the recorder's store (start/server.py `recordings()`):

    recordings/<session>/<room>_<yyyy-mm-dd-hh-mm-ss>.mp4      the video (FILE_RE takes only .mp4)
    recordings/<session>/<room>_<yyyy-mm-dd-hh-mm-ss>.ogg      its sound, 16 kHz mono Opus (jibri/finalize.sh)
    recordings/<session>/metadata.json                         its presence means «finished»

Everything after that is meet's own work and is not done here: the workflow takes a finished recording that has no
item and makes both transcripts, the MEET item and the page. This tool only PLACES.

HOW IT PLACES (the second reader of this file, 2026-11-24: two runs at once took each other's files, and a run cut
in the middle left a video with no metadata — «still recording» for ever). The whole meeting is built in a PRIVATE
folder beside the store (<store>/../.meet-import/stage-…, the same disk): the video, the sound, the note,
`metadata.json`, the owner set. Then ONE rename puts it in the store. So the store only ever holds finished meetings
of this tool; a run that fails, or is killed, leaves at most its own stage (swept after a day). ONE IMPORT AT A TIME
on a recorder (a lock beside the store): a second is told to ask again, and then finds the first one «already».

ONE RECORDING IS ONE MEETING. The folder's name is the recording's identity: the source's own id when it has one
(`zoom-<hash of zoom:<uuid>>`), else its bytes (`import-<hash of the bytes>`, whatever the source was called). And the
bytes are asked about in both cases — every imported meeting keeps its file's sha256 in its note — so a file brought
by hand and the same file brought later by the automation, or the other way round, are one meeting.

THE RECORDER COMES FIRST (the second and third readers). This runs inside the recorder's container and shares its
CPU budget and its disk, and a recorder starved of CPU writes zeros into a live meeting's sound (finalize.sh, exf103);
`nice` does not help under a CPU quota. So nothing is imported while a meeting is being recorded — asked of Jibri
itself and of the store — and every program here is WATCHED while it runs: a meeting that begins, a cancel (the
caller took its file back), or a disk come down to the recorder's reserve stops it within seconds, and nothing is
placed (`--even-while-recording` overrides the first, knowingly). Every ffmpeg decodes and encodes on one thread, a
picture is never encoded larger than the recorder's own 1280 wide, and room on the disk is asked for first.

It runs INSIDE the recorder's container (meet-jibri: it owns the store and has ffmpeg), handed to python on stdin by
`hooks/import`, so it needs nothing baked into an image and fits a meet older than the one it was written beside.
It depends on the store's layout alone. One JSON line comes out, always: {"ok", "state", …}; a refusal says why
(`later: true` when asking again later is the whole answer). `--ask` places nothing: it answers whether these words
would be taken NOW (the room, the time, the recorder free, room on the disk for `--size` bytes) — or that the
recording is held already — and the hook asks it before it streams a file anywhere.
"""
import argparse
import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import quote, unquote

try:
    import fcntl
except ImportError:                                # not on Windows; the tool runs in the recorder's Linux container
    fcntl = None

STORE = os.environ.get("MEET_IMPORT_STORE", "/storage/recordings")
FINALIZE = os.environ.get("JIBRI_FINALIZE_RECORDING_SCRIPT_PATH", "/usr/local/bin/meet-finalize.sh")
JIBRI_HEALTH = os.environ.get("MEET_JIBRI_HEALTH", "http://127.0.0.1:2222/jibri/api/v1.0/health")   # the image's own
# the rules start/server.py reads a recording by — kept equal to it by test_import.py
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
ROOM_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")          # FLOW_ROOM_RE: a room «קדימה» can give a page
SOURCE_RE = re.compile(r"^[a-z][a-z0-9]{0,15}$")
IMPORTED_RE = re.compile(r"^[a-z][a-z0-9]{0,15}-[0-9a-f]{40}$")  # the folders this door names (Jibri's are UUIDs)
HELD_RE = re.compile(r"^(?P<room>.+)_(?P<d>\d{4}-\d{2}-\d{2})-(?P<H>\d{2})-(?P<M>\d{2})-\d{2}\.mp4$")
WHEN_FORMS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d-%H-%M-%S")
OGG_ARGS = ["-vn", "-ac", "1", "-ar", "16000", "-c:a", "libopus", "-b:a", "32k", "-f", "ogg"]      # finalize.sh's own
POLITE = ["nice", "-n", "15"]                    # a courtesy to the recorder's other work; the guard is the watch
ONE_THREAD = ["-threads", "1"]                   # before every -i (that input's decoder) AND after the last (the encoder)
FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-filter_threads", "1"]
FIT = "scale=trunc(min(1280\\,iw)/2)*2:-2"       # never wider than the recorder's own 1280, and even sides for libx264
SOUND_KEPT = ("aac", "mp3")                      # a sound a browser plays inside an mp4
STALE_STAGE_SECONDS = 24 * 3600
RECORDING_NOW_SECONDS = 120
WATCH_SECONDS = 5
DISK_RESERVE = 256 * 1024 * 1024                 # what stays free for the recorder's own next meeting, whatever is asked
STAGE_DIR = ".meet-import"
LOCK_NAME = ".lock"


class Refused(Exception):
    """A reason, in words, why nothing was placed. `later`: nothing is wrong with the recording — ask again later."""

    def __init__(self, why, later=False):
        super().__init__(why)
        self.later = later


class Parser(argparse.ArgumentParser):
    def error(self, message):                      # a missing --room is a refusal like any other: one JSON line
        raise Refused("the command is not whole: %s" % message)


def run(cmd, timeout=3600, watch=None):
    """A program of the container: (exit code, its words). `watch`, asked every WATCH_SECONDS while it runs, returns
    a Refused to stop it (the program is killed, the Refused raised). Tests replace this one function."""
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT)
        started = time.time()
        try:
            while True:
                try:
                    p.wait(timeout=WATCH_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    pass
                stop = watch() if watch else None
                if stop is not None:
                    raise stop
                if time.time() - started > timeout:
                    raise Refused("a step took longer than %d minutes — nothing was placed" % (timeout // 60))
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        out.seek(0)
        return p.returncode, out.read().decode("utf-8", "replace")


def last_line(out):
    return (out.strip().splitlines() or ["no answer"])[-1][:160]


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def parse_when(text):
    for form in WHEN_FORMS:
        try:
            return datetime.strptime((text or "").strip(), form)
        except ValueError:
            pass
    raise Refused("the meeting's time is not a time I read: «%s» — write it as 2026-11-24T10:00" % text)


def session_for(source, source_id, file_sha):
    """The folder a recording lives in — its identity. With the source's own id: «<source>-<hash of source:id>». With
    none the bytes are the identity whatever the source was called: «import-<hash of the bytes>»."""
    if source_id:
        return "%s-%s" % (source, hashlib.sha256(("%s:%s" % (source, source_id)).encode("utf-8")).hexdigest()[:40])
    return "import-%s" % hashlib.sha256(("bytes:%s" % file_sha).encode("utf-8")).hexdigest()[:40]


def held(store, session):
    """A FINISHED meeting in this folder, as it is held: its file, room, time and who opened it — or None. A folder
    with a metadata.json and no video is not a meeting «פגישות» lists, so it is not «already there» either."""
    folder = os.path.join(store, session)
    try:
        with open(os.path.join(folder, "metadata.json"), encoding="utf-8") as f:
            meta = json.load(f)
        name = next(iter(sorted(n for n in os.listdir(folder) if n.endswith(".mp4"))), "")
    except (OSError, ValueError):
        return None
    if not name:
        return None
    m = HELD_RE.match(name)
    opener = (meta.get("initiator") or {}).get("id") if isinstance(meta, dict) and isinstance(meta.get("initiator"), dict) else None
    return {"session": session, "file": name, "room": unquote(m.group("room")) if m else "",
            "started": "%s %s:%s" % (m.group("d"), m.group("H"), m.group("M")) if m else "", "held_by": opener or ""}


def find_by_sha(store, file_sha):
    """The same BYTES, already a finished meeting of this door under any name: its note carries the file's sha256.
    Only the folders this door names are read (a Jibri session or a `meet move` unit is not one), and a note that is
    not small JSON is passed by."""
    try:
        sessions = sorted(n for n in os.listdir(store) if IMPORTED_RE.fullmatch(n))
    except OSError:
        return None
    for session in sessions:
        folder = os.path.join(store, session)
        try:
            notes = [n for n in os.listdir(folder) if n.endswith(".import.json")]
        except OSError:
            continue
        for n in notes:
            try:
                p = os.path.join(folder, n)
                if os.path.getsize(p) > 65536:
                    continue
                with open(p, encoding="utf-8") as f:
                    same = (json.load(f) or {}).get("sha256") == file_sha
            except (OSError, ValueError, AttributeError):
                continue
            got = held(store, session) if same else None
            if got:
                return got
    return None


def jibri_busy():
    """Jibri's own word: True while it records (BUSY), False when IDLE, None when it cannot be asked."""
    if not JIBRI_HEALTH:
        return None
    try:
        with urllib.request.urlopen(JIBRI_HEALTH, timeout=3) as r:
            status = (json.loads(r.read(65536).decode("utf-8")) or {}).get("status") or {}
        return str(status.get("busyStatus") or "").upper() == "BUSY"
    except urllib.error.HTTPError as e:            # Jibri answered, and not with its health: read what it said, and
        e.read(2048)                               # fall back to the store's own sign
        return None
    except (urllib.error.URLError, OSError, ValueError, AttributeError):    # no answer, or not its JSON
        return None


def recording_now(store):
    """Is the recorder recording a meeting this minute? Jibri says so (it is BUSY from the moment a recording is
    asked for, before a byte is written), or the store does: a folder with a video, no metadata.json, touched just now.
    One folder that cannot be read (moved away mid-look) never hides another that is being recorded."""
    if jibri_busy():
        return True
    now = time.time()
    try:
        sessions = os.listdir(store)
    except OSError:
        return False
    for session in sessions:
        folder = os.path.join(store, session)
        try:
            if not os.path.isdir(folder) or os.path.isfile(os.path.join(folder, "metadata.json")):
                continue
            for n in os.listdir(folder):
                if n.endswith(".mp4") and now - os.stat(os.path.join(folder, n)).st_mtime < RECORDING_NOW_SECONDS:
                    return True
        except OSError:
            continue
    return False


def probe(path):
    """What the file holds: {"video", "audio", "duration", "vcodec", "acodec", "keeps"}. A cover picture (an m4a's
    album art) is not a video. `keeps`: the file can stay as its own bytes — H.264 with a sound a browser plays, in an
    mp4 that is not QuickTime's (.mov, .3gp and .m4a answer the same format name as .mp4, so the codecs and the file's
    own brand are asked: an iPhone's HEVC .MOV, or a camera's AMR sound, would list in «פגישות» and not play)."""
    rc, out = run(["ffprobe", "-v", "error", "-show_entries",
                   "stream=codec_type,codec_name:stream_disposition=attached_pic:format=duration,format_name:format_tags=major_brand",
                   "-of", "json", path], 120)
    if rc != 0:
        raise Refused("the file cannot be read as sound or video (ffprobe: %s)" % last_line(out))
    try:
        info = json.loads(out)
    except ValueError:
        raise Refused("the file cannot be read as sound or video")
    streams = [s for s in info.get("streams") or [] if isinstance(s, dict)]
    pictures = [s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")]
    sounds = [s for s in streams if s.get("codec_type") == "audio"]
    vcodec = str(pictures[0].get("codec_name") or "") if pictures else ""
    acodec = str(sounds[0].get("codec_name") or "") if sounds else ""
    fmt = info.get("format") or {}
    try:
        duration = float(fmt.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    brand = str((fmt.get("tags") or {}).get("major_brand") or "").strip().lower()
    mp4 = "mp4" in str(fmt.get("format_name") or "").split(",") and not brand.startswith("qt")
    return {"video": bool(pictures), "audio": bool(sounds), "duration": duration, "vcodec": vcodec, "acodec": acodec,
            "keeps": bool(pictures) and mp4 and vcodec == "h264" and acodec in SOUND_KEPT}


def beside_the_store(path, stage_root):
    """Is this file one of this door's own incoming copies (the hook's `in.…`, a puller's download)? Those sit on the
    store's disk and belong to nobody else, so the meeting TAKES the file itself — one more name for its bytes —
    instead of a second copy. A file handed over from there is the meeting's from then on: its caller may remove its
    own name for it, and must never write into it again."""
    try:
        return os.path.dirname(os.path.realpath(path)) == os.path.realpath(stage_root)
    except OSError:
        return False


def make_video(src, dst, info, link=False, watch=None):
    """The meeting's .mp4. H.264 with a playable sound in an mp4 stays byte for byte (and, when the file is this door's
    own incoming copy, is not even copied). H.264 in another wrapper, or with another sound, is re-wrapped: the
    picture untouched, the sound made AAC. Any other picture is encoded, at most 1280 wide. Sound alone gets a still,
    dark picture exactly as long as the sound, because «פגישות» lists a meeting by its .mp4."""
    if info["keeps"]:
        if link:
            try:
                os.link(src, dst)
                os.chmod(dst, 0o644)               # mktemp made it 0600; a meeting's video is read by «פגישות»
                return
            except OSError:
                pass                               # another disk after all: a copy
        shutil.copyfile(src, dst)
        return
    tail = ["-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", "-f", "mp4", dst]
    if info["video"] and info.get("vcodec") == "h264":
        cmd = FFMPEG + ONE_THREAD + ["-i", src] + ONE_THREAD + ["-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy"] + tail
    elif info["video"]:
        cmd = FFMPEG + ONE_THREAD + ["-i", src] + ONE_THREAD + ["-map", "0:v:0", "-map", "0:a:0", "-vf", FIT, "-c:v", "libx264",
                                                               "-preset", "veryfast", "-pix_fmt", "yuv420p"] + tail
    else:
        # The picture ends WITH the sound, by the sound's own length: `-shortest` alone let a one-frame-a-second picture
        # run a minute past it (an 8-second sound came out a 70-second video on the recorder's real ffmpeg, vps1), and
        # beside `-t` it dropped the picture of a one-second sound altogether (vps1, the fourth proof). So: the length
        # when it is known, `-shortest` only when it is not.
        length = ["-t", "%.3f" % info["duration"]] if info.get("duration", 0) > 0 else ["-shortest"]
        cmd = FFMPEG + ["-f", "lavfi"] + ONE_THREAD + ["-i", "color=c=black:s=320x180:r=1"] + ONE_THREAD + ["-i", src] + \
            ONE_THREAD + length + ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-tune", "stillimage",
                                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", "-f", "mp4", dst]
    rc, out = run(POLITE + cmd, watch=watch)
    if rc != 0 or not os.path.isfile(dst) or os.path.getsize(dst) == 0:
        raise Refused("the video could not be written (ffmpeg: %s)" % last_line(out))


def make_sound(folder, video, watch=None):
    """The .ogg beside the video: the office's own finalize script when the container has it (it also writes the
    silence note), else — or when it made no sound — the same ffmpeg line. Refuses when no sound came out."""
    audio = video[:-4] + ".ogg"
    if FINALIZE and os.path.isfile(FINALIZE):
        run(POLITE + ["sh", FINALIZE, folder], watch=watch)
    if not (os.path.isfile(audio) and os.path.getsize(audio) > 0):
        rc, out = run(POLITE + FFMPEG + ONE_THREAD + ["-i", video] + ONE_THREAD + OGG_ARGS + [audio + ".part"], watch=watch)
        if rc != 0 or not os.path.isfile(audio + ".part") or os.path.getsize(audio + ".part") == 0:
            raise Refused("no sound could be read from the recording (ffmpeg: %s)" % last_line(out))
        os.replace(audio + ".part", audio)
    # the «holes» note is the recorder's own alarm — a recorder starved of CPU writes exact zeros. In a recording made
    # elsewhere, exact zeros are just everyone muted; kept, it would tell the owner «ההקלטה נפגעה» of a healthy file
    holes = video[:-4] + ".holes.json"
    if os.path.exists(holes):
        os.unlink(holes)
    return audio


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())


def to_disk(path):
    """Before the placing: what is about to be called a finished meeting is on the disk, not in a cache a power cut
    empties (a metadata.json beside a short video would be a «finished» half of a meeting)."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def own_as_store(store, folder):
    """The store's owner owns what goes into it (the recorder runs as its own user; this tool may run as root)."""
    st = os.stat(store)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        for name in os.listdir(folder):
            os.chown(os.path.join(folder, name), st.st_uid, st.st_gid)
        os.chown(folder, st.st_uid, st.st_gid)


def stage_root_of(store):
    """The folder beside the store where this door builds: made once, and the STORE'S owner's from then on — whoever
    ran first (root, by `docker exec`) must not keep the next run, as the recorder's own user, out of it."""
    root = os.path.join(os.path.dirname(store), STAGE_DIR)
    os.makedirs(root, exist_ok=True)
    try:
        st, mine = os.stat(store), os.stat(root)
        if hasattr(os, "geteuid") and os.geteuid() == 0 and (mine.st_uid, mine.st_gid) != (st.st_uid, st.st_gid):
            os.chown(root, st.st_uid, st.st_gid)
    except OSError:
        pass
    return root


def lock(stage_root, keep):
    """ONE IMPORT AT A TIME on this recorder. `keep`: take it and return the open file (held until it is closed, or
    the process ends); else only ask whether another run holds it (nothing is made if the lock file is not there).
    Refuses, «ask again later», when another run holds it."""
    path = os.path.join(stage_root, LOCK_NAME)
    if fcntl is None or (not keep and not os.path.exists(path)):
        return None
    f = open(path, "a+")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise Refused("another import is running on the recorder now — ask again when it ends", later=True)
    if keep:
        return f
    f.close()
    return None


def sweep_stale(stage_root):
    """What killed runs left, a day old or more: only this door's own names — a stage folder («stage-…») and an
    incoming copy of a file («in.…», hooks/import). Anything else in the folder is not ours and is left. One entry
    that cannot be removed never keeps the rest. Asked FIRST, by every run, so that what a recreated recorder left
    is never the reason the next import is refused room."""
    try:
        names = os.listdir(stage_root)
    except OSError:
        return
    for n in names:
        p = os.path.join(stage_root, n)
        try:
            if time.time() - os.lstat(p).st_mtime <= STALE_STAGE_SECONDS:
                continue
            if n.startswith("stage-") and os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p, ignore_errors=True)
            elif n.startswith("in.") and os.path.isfile(p) and not os.path.islink(p):
                os.unlink(p)
        except OSError:
            continue


def words(args):
    """The words of the command, read and refused in one place — a room «קדימה» can give a page, a time, a source."""
    room = (args.room or "").strip()
    if not ROOM_RE.fullmatch(room):
        raise Refused("a room's name is small Latin letters, digits, dot, dash or underscore, up to 63, starting with a "
                      "letter or a digit: «%s» is not" % room)
    source = (args.source or "import").strip().lower()
    if not SOURCE_RE.fullmatch(source):
        raise Refused("the source's name is one short word in small Latin letters: «%s» is not" % source)
    when = parse_when(args.when)
    store = (args.store or "").rstrip("/")
    if not os.path.isdir(store):
        raise Refused("the recorder's store is not here (%s)" % store)
    return room, source, when, store


def recorder_is_free(store, args):
    if not args.even_while_recording and recording_now(store):
        raise Refused("the recorder is recording a meeting now — an import shares its CPU and its disk, so nothing is "
                      "brought in until the meeting ends; ask again then", later=True)


def room_on_disk(folder, extra):
    """Refuses unless `extra` bytes can be written beside the store AND the recorder's own reserve stays free."""
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return                                     # a disk that cannot be asked is not a reason to refuse
    if free < extra + DISK_RESERVE:
        raise Refused("not enough room on the recorder's disk: %d MB are free, this needs %d MB and %d MB stay for the "
                      "recorder's own next meeting" % (free >> 20, extra >> 20, DISK_RESERVE >> 20))


def watcher(store, src, args):
    """What stops a run that is under way: a meeting that began, the caller taking its file back, the disk come down to
    the recorder's reserve."""
    def stop():
        if not args.even_while_recording and recording_now(store):
            return Refused("a meeting began on the recorder while this ran — it was stopped and nothing was placed; ask "
                           "again when the meeting ends", later=True)
        if not os.path.isfile(src):
            return Refused("the import was cancelled while it ran (its file is gone) — nothing was placed")
        try:
            if shutil.disk_usage(os.path.dirname(store)).free < DISK_RESERVE:
                return Refused("the recorder's disk came down to its reserve while this ran — nothing was placed")
        except OSError:
            pass
        return None
    return stop


def ask(args):
    """Would these words be taken NOW? Nothing is read of the file and nothing new is written: the hook asks this
    before it streams a file into the container (`--size`: the file's bytes; twice that is asked of the disk, for a
    file that has to be converted). A recording named by its id and held already is said so — nothing to stream."""
    room, source, when, store = words(args)
    source_id = (args.source_id or "").strip()
    answer = {"room": room, "started": when.strftime("%Y-%m-%d %H:%M"), "source": source}
    if source_id:
        got = held(store, session_for(source, source_id, ""))
        if got:
            return dict(answer, ok=True, state="already", **got)
    try:
        size = max(0, int(args.size or 0))
    except ValueError:
        raise Refused("--size is a number of bytes")
    stage_root = os.path.join(os.path.dirname(store), STAGE_DIR)
    if os.path.isdir(stage_root):
        sweep_stale(stage_root)
        lock(stage_root, keep=False)
    recorder_is_free(store, args)
    room_on_disk(os.path.dirname(store), 2 * size)
    return dict(answer, ok=True, state="may-import")


def place(args):
    src = args.file or ""
    if not os.path.isfile(src) or os.path.getsize(src) == 0:
        raise Refused("there is no such file, or it is empty")
    room, source, when, store = words(args)
    source_id = (args.source_id or "").strip()
    opener = (args.initiator or "").strip() or "import:%s" % source
    stage_root = os.path.join(os.path.dirname(store), STAGE_DIR)
    if beside_the_store(src, stage_root) and not args.dry_run:
        os.utime(src, None)                        # handed over from beside the store: «now», so no sweep takes it, and
    if os.path.isdir(stage_root):                  # the meeting's video (the same inode) is «now» as a copy would be
        sweep_stale(stage_root)
    held_lock = None if args.dry_run else lock(stage_root_of(store), keep=True)
    try:
        return build(args, src, room, source, source_id, when, store, opener, stage_root)
    finally:
        if held_lock is not None:
            held_lock.close()


def build(args, src, room, source, source_id, when, store, opener, stage_root):
    file_sha = sha256_of(src)
    session = session_for(source, source_id, file_sha)
    assert SESSION_RE.fullmatch(session), session
    folder = os.path.join(store, session)
    name = "%s_%s.mp4" % (quote(room, safe=""), when.strftime("%Y-%m-%d-%H-%M-%S"))
    answer = {"session": session, "file": name, "room": room, "started": when.strftime("%Y-%m-%d %H:%M"), "source": source}

    got = held(store, session) or find_by_sha(store, file_sha)
    if got:                                        # finished once already: the same recording is the same meeting
        return dict(answer, ok=True, state="already", **got)
    if os.path.isdir(folder) and os.listdir(folder):
        raise Refused("the folder %s is in the store and is not a finished meeting of this tool — nothing was written" % session)
    info = probe(src)
    if not info["audio"]:
        raise Refused("the file has no sound — there is nothing of a meeting to transcribe")
    recorder_is_free(store, args)
    link = info["keeps"] and beside_the_store(src, stage_root)
    room_on_disk(os.path.dirname(store), 0 if link else (1 if info["keeps"] else 2) * os.path.getsize(src))
    if args.dry_run:
        return dict(answer, ok=True, state="would-import", video=info["video"], duration=round(info["duration"], 1),
                    bytes=os.path.getsize(src), converts=not info["keeps"])
    stage = tempfile.mkdtemp(prefix="stage-", dir=stage_root)       # this run's own; nobody else writes here
    watch = watcher(store, src, args)
    try:
        video = os.path.join(stage, name)
        make_video(src, video, info, link=link, watch=watch)
        audio = make_sound(stage, video, watch=watch)
        people = [p.strip() for p in re.split(r"[,;\n]", args.who or "") if p.strip()][:40]
        note = {"kind": source, "id": source_id or None, "title": (args.title or "").strip() or None,
                "host": (args.host or "").strip() or None, "original_name": os.path.basename(args.original or src),
                "sha256": file_sha, "sound_only": not info["video"], "duration": round(info["duration"], 1),
                "imported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        write_json(video[:-4] + ".import.json", note)
        # who opened it, as meet records it. A test names one of MEET_QUIET_INITIATORS (`qa-host`): meet then hands
        # the recording to no workflow and opens no item for it (DGO-959)
        write_json(os.path.join(stage, "metadata.json"), {
            "meeting_url": (args.url or "").strip(), "participants": [{"name": p} for p in people],
            "initiator": {"id": opener}, "source": note})
        sizes = (os.path.getsize(video), os.path.getsize(audio))
        to_disk(video)
        to_disk(audio)
        own_as_store(store, stage)
        os.chmod(stage, 0o755)                     # mkdtemp makes it 0700; a meeting's folder is read by «פגישות»
        stop = watch()                             # the last look: a cancel, a meeting that began, the disk
        if stop is not None:
            raise stop
        try:
            os.rename(stage, folder)               # THE placing: whole, or not at all
        except OSError as e:
            if e.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                raise Refused("the finished meeting could not be put in the store (%s) — nothing was placed" % (e.strerror or e))
            got = held(store, session)             # something else placed this folder first
            if got:
                return dict(answer, ok=True, state="already", **got)
            raise Refused("the folder %s appeared in the store while this ran and is not a finished meeting — nothing "
                          "was written" % session)
        try:
            to_disk(store)                         # the new name itself
        except OSError:
            pass
        return dict(answer, ok=True, state="imported", bytes=sizes[0], audio=os.path.basename(audio), audio_bytes=sizes[1],
                    sound_only=not info["video"], duration=round(info["duration"], 1), held_by=opener)
    finally:
        if os.path.isdir(stage):                   # still here = it was not placed: this run's own folder, and only it
            shutil.rmtree(stage, ignore_errors=True)


def main(argv=None):
    ap = Parser(prog="meet import", add_help=False)
    ap.add_argument("--file", default="")
    ap.add_argument("--room", required=True)
    ap.add_argument("--when", required=True)
    for opt in ("--source", "--source-id", "--title", "--host", "--who", "--url", "--original", "--initiator", "--size"):
        ap.add_argument(opt, default="import" if opt == "--source" else "")
    ap.add_argument("--store", default=STORE)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--even-while-recording", action="store_true")
    ap.add_argument("--ask", action="store_true")
    try:
        args = ap.parse_args(argv)
        out = ask(args) if args.ask else place(args)
    except Refused as why:
        out = {"ok": False, "state": "refused", "why": str(why)}
        if why.later:
            out["later"] = True
    except subprocess.TimeoutExpired:
        out = {"ok": False, "state": "refused", "why": "the file could not be read in time — nothing was placed"}
    except Exception as e:                         # a full disk, a file that vanished: said, never a traceback alone
        out = {"ok": False, "state": "refused", "why": "%s: %s — nothing was placed" % (type(e).__name__, str(e)[:160])}
    print(json.dumps(out))                         # ASCII: it crosses docker exec and any old image's stdout intact
    return 0 if out.get("ok") else 3


if __name__ == "__main__":
    sys.exit(main())
