"""kolnoa/tools.py — WHERE the heavy steps run: in this process when the tool is here (the app's own image), else in
a local image that already carries it. Nothing is pulled: an image that is not on the machine is a refusal with its
name (`docker image inspect` only, never `docker pull`).

    the browser (Playwright + Chromium) and numpy/scipy  ->  KOLNOA_RENDER_IMAGE  (digital-office-sites-render:latest)
    ffmpeg (libx264, loudnorm)                           ->  KOLNOA_FFMPEG_IMAGE  (ghcr.io/jitsi/jibri:stable-11248)

Each container gets at most 2 CPUs and 2 GB (KOLNOA_CPUS / KOLNOA_MEMORY), is named kolnoa-<step>-<pid>, and sees
only the folders it needs, mounted at the same path (KOLNOA_HOST_ROOT maps this checkout to the docker host's path).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import paper

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
RENDER_IMAGE = os.environ.get("KOLNOA_RENDER_IMAGE", "digital-office-sites-render:latest")
FFMPEG_IMAGE = os.environ.get("KOLNOA_FFMPEG_IMAGE", "ghcr.io/jitsi/jibri:stable-11248")
CPUS = os.environ.get("KOLNOA_CPUS", "2")
MEMORY = os.environ.get("KOLNOA_MEMORY", "2g")
# the sound room (msg 4507): Chatterbox, phonikud, FluidSynth, whisper.cpp — built from images/audio, run on demand
AUDIO_IMAGE = os.environ.get("KOLNOA_AUDIO_IMAGE", "digital-office-kolnoa-audio:latest")
RENDER2_IMAGE = os.environ.get("KOLNOA_RENDER2_IMAGE", "digital-office-kolnoa-render:latest")
MODELS = Path(os.environ.get("KOLNOA_MODELS_DIR") or (REPO / "data/kolnoa/models"))
# how much memory each audio step's container may take, and so how much must be AVAILABLE before it starts
AUDIO_MB = {"voice": int(os.environ.get("KOLNOA_VOICE_MB", "2048")), "convert": int(os.environ.get("KOLNOA_CONVERT_MB", "1792")), "hear": int(os.environ.get("KOLNOA_HEAR_MB", "2304")),
            "music": int(os.environ.get("KOLNOA_MUSIC_MB", "1024"))}
AUDIO_MARGIN_MB = int(os.environ.get("KOLNOA_AUDIO_MARGIN_MB", "1024"))


class Refused(Exception):
    """a step that cannot run here, with the reason a person can act on"""


def host_path(p):
    """this checkout's path as the docker host sees it"""
    p = str(Path(p).resolve())
    root = os.environ.get("KOLNOA_HOST_ROOT")
    return p.replace(str(REPO), root, 1) if root else p


def have_module(*mods):
    try:
        for m in mods:
            __import__(m)
        return True
    except ImportError:
        return False


def have_image(img):
    if not shutil.which("docker"):
        return False
    r = subprocess.run(["docker", "image", "inspect", img], capture_output=True)
    return r.returncode == 0


def _docker(image, entry, args, mounts, step, memory=None, env=()):
    if not have_image(image):
        raise Refused(f"{step}: the image {image} is not on this machine (nothing is pulled — build or load it first)")
    cmd = ["docker", "run", "--rm", "--network", "none", "--cpus", CPUS, "--memory", memory or MEMORY,
           "--memory-swap", memory or MEMORY, "-u", "0", "--name", f"kolnoa-{step}-{os.getpid()}", "--entrypoint", entry]
    for e in env:
        cmd += ["-e", e]
    seen = set()
    for m, mode in mounts:
        m = str(Path(m).resolve())
        if m in seen:
            continue
        seen.add(m)
        cmd += ["-v", f"{host_path(m)}:{m}:{mode}"]
    return cmd + [image] + [str(a) for a in args]


def run(cmd, step):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).strip().splitlines()[-6:]
        raise Refused(f"{step} failed (exit {r.returncode}): " + " | ".join(tail))
    return r.stdout


def python_in_render(script, args, work, step, needs=("playwright",)):
    """run one of kolnoa's in-image scripts: here if the modules are here, else in the render image"""
    if have_module(*needs):
        return run([sys.executable, str(script)] + [str(a) for a in args], step)
    # the brand's font: the page names it by the path paper.FONT resolved, so its folder is mounted at that same path
    if paper.FONT and not paper.FONT.is_file():
        raise Refused(f"{step}: KOLNOA_BRAND_FONT {paper.FONT} is not a file")
    mounts = [(HERE, "ro")] + ([(paper.FONT.parent, "ro")] if paper.FONT else []) + [(work, "rw")]
    return run(_docker(RENDER_IMAGE, "python3", [script] + list(args), mounts, step), step)


def ffmpeg(args, work, step="encode"):
    exe = shutil.which("ffmpeg")
    if exe and os.environ.get("KOLNOA_FFMPEG_LOCAL", "1") == "1" and _has_x264(exe):
        return run([exe, "-hide_banner", "-nostdin"] + [str(a) for a in args], step)
    cmd = _docker(FFMPEG_IMAGE, "ffmpeg", ["-hide_banner", "-nostdin"] + list(args), [(work, "rw")], step)
    return run(cmd, step)


def ffmpeg_stderr(args, work, step="measure"):
    """ffmpeg whose answer is on stderr (loudnorm's measurement)"""
    exe = shutil.which("ffmpeg")
    if exe and _has_x264(exe):
        cmd = [exe, "-hide_banner", "-nostdin"] + [str(a) for a in args]
    else:
        cmd = _docker(FFMPEG_IMAGE, "ffmpeg", ["-hide_banner", "-nostdin"] + list(args), [(work, "rw")], step)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise Refused(f"{step} failed: " + " | ".join(r.stderr.strip().splitlines()[-4:]))
    return r.stderr


def _has_x264(exe):
    r = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True, text=True)
    return "libx264" in r.stdout


def mem_available_mb():
    try:
        for ln in open("/proc/meminfo", encoding="ascii"):
            if ln.startswith("MemAvailable:"):
                return int(ln.split()[1]) // 1024
    except OSError:
        pass
    return 0


def audio_admit(step):
    """an audio step starts only when the machine has its memory free NOW (brief x4504: never squeeze the others)"""
    admit()
    need = AUDIO_MB[step]
    have = mem_available_mb()
    if have < need + AUDIO_MARGIN_MB:
        raise Refused(f"{step}: needs {need} MB for its container + {AUDIO_MARGIN_MB} MB margin, the machine has {have} MB "
                      f"available now — try again when memory frees (KOLNOA_{step.upper()}_MB sets the cap)")
    return {"need_mb": need, "available_mb": have}


def python_in_audio(script, args, work, step, extra_ro=(), rw_models=False):
    """one of kolnoa's scripts inside the kolnoa-audio image: offline (--network none), the weights read-only (except
    models/derived when rw_models), a throwaway tmpfs for any cache. A WATCHDOG kills the container the moment the
    machine's MemAvailable falls under KOLNOA_MEM_FLOOR_MB: the office's own apps never pay for a voice."""
    need = audio_admit(step)
    if not (MODELS / "chatterbox").is_dir():
        raise Refused(f"{step}: no weights under {MODELS} (apps/kolnoa/DOWNLOADS.md lists them)")
    mounts = [(HERE, "ro"), (work, "rw")] + [(x, "ro") for x in extra_ro]
    cmd = _docker(AUDIO_IMAGE, "python3", [script] + list(args), mounts, step, memory=f"{AUDIO_MB[step]}m",
                  env=(f"KOLNOA_MODELS={MODELS}", "HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1", "HF_HOME=/tmp/hf",
                       f"KOLNOA_S3GEN_DTYPE={os.environ.get('KOLNOA_S3GEN_DTYPE', 'float32')}"))
    i = cmd.index(AUDIO_IMAGE)
    extra = ["-v", f"{host_path(MODELS)}:{MODELS}:ro", "--tmpfs", "/tmp/hf:size=64m"]
    if rw_models:
        (MODELS / "derived").mkdir(parents=True, exist_ok=True)
        extra += ["-v", f"{host_path(MODELS / 'derived')}:{MODELS / 'derived'}:rw"]
    cmd[i:i] = extra
    return watched(cmd, step, cmd[cmd.index("--name") + 1]), need


def watched(cmd, step, name):
    """run a container, killing it if the machine runs short of memory while it works"""
    import tempfile
    import time
    floor = int(os.environ.get("KOLNOA_MEM_FLOOR_MB", "900"))
    with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
        pr = subprocess.Popen(cmd, stdout=out, stderr=err, text=True)
        low = None
        while pr.poll() is None:
            have = mem_available_mb()
            if have and have < floor:
                low = have
                subprocess.run(["docker", "kill", name], capture_output=True)
                pr.wait()
                break
            time.sleep(1)
        out.seek(0)
        err.seek(0)
        o, e = out.read(), err.read()
    if low is not None:
        raise Refused(f"{step}: stopped — the machine fell to {low} MB available (floor {floor} MB) while it ran")
    if pr.returncode != 0:
        tail = (e or o).strip().splitlines()[-6:]
        raise Refused(f"{step} failed (exit {pr.returncode}): " + " | ".join(tail))
    return o


def capacity():
    """the machine's load and the work disk's use — a render is refused above KOLNOA_MAX_LOAD / KOLNOA_MAX_DISK"""
    try:
        load = os.getloadavg()[0]
    except OSError:
        load = 0.0
    st = shutil.disk_usage(str(REPO))
    disk = round(100 * (st.total - st.free) / st.total, 1)
    return {"load": round(load, 2), "disk_pct": disk,
            "max_load": float(os.environ.get("KOLNOA_MAX_LOAD", "8")), "max_disk": float(os.environ.get("KOLNOA_MAX_DISK", "95"))}


def admit():
    c = capacity()
    if c["load"] >= c["max_load"]:
        raise Refused(f"the machine is busy (load {c['load']} ≥ {c['max_load']}): try again later")
    if c["disk_pct"] >= c["max_disk"]:
        raise Refused(f"the disk is {c['disk_pct']}% full (≥ {c['max_disk']}%): free space first")
    return c
