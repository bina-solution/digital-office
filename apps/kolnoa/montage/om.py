"""om — the office's driver of OpenMontage, inside its container (the hooks call it; so does an agent).

    om.py status                          what the studio can do now: upstream ref, tools, every paid engine and its state
    om.py pipelines                       upstream's production pipelines, one line each
    om.py renders [--json]                the finished videos in /work/renders, measured
    om.py capture <script.json> <name>    a browser recording (Playwright) → /work/captures/<name>.mp4
    om.py render <props.json> <name> [--composition Explainer] [--size WxH] [--gif WIDTH]
                                          a Remotion render of upstream's composer → /work/renders/<name>.mp4 (+ .gif);
                                          a /work/… clip the props name is staged under the composer's public/ first
    om.py stitch <spec.json> <name>       parts (renders, captures) joined: trimmed, scaled, faded, labelled → one
                                          film in /work/renders (+ a GIF), with the same measured record

Upstream stays as published in /opt/openmontage; this file only calls it. Every render writes <name>.json beside the
video: what it is, how long it took, and its measures (ffprobe), so a report quotes the file and not a guess.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

UP = Path("/opt/openmontage")
DGO = Path("/opt/dgo")
WORK = Path(os.environ.get("OM_WORK", "/work"))
RENDERS, CAPTURES = WORK / "renders", WORK / "captures"


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def probe(path: Path) -> dict:
    """ffprobe's measures of one file: duration, size, frame size, fps, codec, audio or not."""
    r = sh(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    if r.returncode:
        return {"error": r.stderr.strip()[-300:]}
    d = json.loads(r.stdout)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    return {
        "bytes": path.stat().st_size,
        "seconds": round(float(d.get("format", {}).get("duration") or 0), 2),
        "width": v.get("width"), "height": v.get("height"),
        "fps": round(float(num) / float(den or 1), 2) if float(den or 1) else None,
        "codec": v.get("codec_name"),
        "audio": any(s.get("codec_type") == "audio" for s in d.get("streams", [])),
    }


def providers() -> dict:
    p = json.loads((DGO / "providers.json").read_text(encoding="utf-8"))
    for e in p["paid"]:
        # a key in the environment is reported, never used to switch an engine on: the switch is the owner's
        e["key_present"] = any(os.environ.get(k) for k in e["env"])
    return p


def pipelines() -> list:
    out = []
    for f in sorted((UP / "pipeline_defs").glob("*.yaml")):
        desc = ""
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.startswith("description:"):
                desc = line.split(":", 1)[1].strip().strip(">").strip().strip('"')
                break
        if not desc:   # a folded description: its first line follows
            lines = f.read_text(encoding="utf-8").splitlines()
            i = next((n for n, l in enumerate(lines) if l.startswith("description:")), None)
            desc = lines[i + 1].strip() if i is not None and i + 1 < len(lines) else ""
        out.append({"id": f.stem, "description": desc})
    return out


MEASURED: dict = {}                       # (a file, when it was written) → its measures, for as long as the server lives


def renders() -> list:
    out = []
    for f in sorted(RENDERS.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
        side = f.with_suffix(".json")
        try:
            meta = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
        except (OSError, ValueError):   # a record being written, or broken: the video is still listed
            meta = {}
        if "measures" not in meta:         # a master's record holds none: measured once, not at every look at the list
            key = (f.name, f.stat().st_mtime_ns)
            meta["measures"] = MEASURED.get(key) or probe(f)
            if "error" not in meta["measures"]:            # what failed now is measured again at the next look
                MEASURED[key] = meta["measures"]
        meta["file"] = f.name
        meta["gif"] = f.with_suffix(".gif").name if f.with_suffix(".gif").exists() else None
        meta["at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(f.stat().st_mtime))
        out.append(meta)
    return out


def status() -> dict:
    ver = lambda c: (sh(c).stdout or "").strip().splitlines()[0] if shutil.which(c[0]) else None
    du = shutil.disk_usage(WORK)
    return {
        "upstream": (UP / ".upstream-ref").read_text().strip() if (UP / ".upstream-ref").exists() else None,
        "python": sys.version.split()[0], "node": ver(["node", "--version"]),
        "ffmpeg": ver(["ffmpeg", "-version"]),
        "work": {"path": str(WORK), "free_gb": round(du.free / 2**30, 1), "used_pct": round(100 * du.used / du.total)},
        "providers": providers(), "pipelines": len(pipelines()), "renders": len(list(RENDERS.glob("*.mp4"))),
    }


def capture(script: str, name: str) -> int:
    CAPTURES.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    r = subprocess.run(["node", str(DGO / "capture.mjs"), script, str(CAPTURES / f"{name}.mp4")], cwd=str(DGO))
    if r.returncode:
        return r.returncode
    m = probe(CAPTURES / f"{name}.mp4")
    print(json.dumps({"capture": f"{name}.mp4", "took_s": round(time.time() - t0, 1), "measures": m}, ensure_ascii=False))
    return 0


MEDIA_KEYS = ("source", "backgroundVideo", "backgroundImage", "src", "videoSrc")


def stage(props: dict, name: str) -> dict:
    """Every /work/… file the props name, copied under the composer's public/ (as upstream's video_compose stages its
    media), and the path rewritten to its staticFile name: a render then reads its clips over Remotion's own server."""
    pub = UP / "remotion-composer" / "public" / "work" / name
    if pub.exists():
        shutil.rmtree(pub)

    def visit(node):
        if isinstance(node, dict):
            for k, v in node.items():
                src = Path(v).resolve() if k in MEDIA_KEYS and isinstance(v, str) and v.startswith("/") else None
                if src is not None and src.is_relative_to(WORK.resolve()) and src.is_file():
                    dst = pub / src.relative_to(WORK.resolve())
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    node[k] = str(dst.relative_to(UP / "remotion-composer" / "public"))
                else:
                    visit(v)
        elif isinstance(node, list):
            for v in node:
                visit(v)
    visit(props)
    return props


def render(props: str, name: str, composition: str = "Explainer", gif: int = 0, size: str = "") -> int:
    RENDERS.mkdir(parents=True, exist_ok=True)
    out = RENDERS / f"{name}.mp4"
    conc = os.environ.get("REMOTION_CONCURRENCY", "2")
    staged = Path(props).with_suffix(".staged.json")
    staged.write_text(json.dumps(stage(json.loads(Path(props).read_text(encoding="utf-8")), name), ensure_ascii=False),
                      encoding="utf-8")
    cmd = ["npx", "remotion", "render", "src/index.tsx", composition, str(out), "--props", str(staged.resolve()),
           "--codec", "h264", "--crf", "18", f"--concurrency={conc}"]
    if size:   # WxH: the composition's frame for this render (Explainer is 1920×1080; 1080x1920 is a phone's)
        w, _, h = size.partition("x")
        cmd += [f"--width={int(w)}", f"--height={int(h)}"]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, cwd=str(UP / "remotion-composer"))
    finally:
        # Remotion copies the whole of public/ into each bundle: a clip left staged would ride along in every render
        shutil.rmtree(UP / "remotion-composer" / "public" / "work" / name, ignore_errors=True)
    took = round(time.time() - t0, 1)
    if r.returncode or not out.exists():
        print(f"[kolnoa] render failed ({r.returncode}) after {took}s", file=sys.stderr)
        return r.returncode or 1
    meta = {"name": name, "composition": composition, "props": str(props), "render_s": took,
            "concurrency": int(conc), "upstream": status()["upstream"], "paid_calls": 0, "measures": probe(out)}
    if gif:
        g = out.with_suffix(".gif")
        vf = f"fps=12,scale={gif}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=160[p];[b][p]paletteuse=dither=sierra2_4a"
        rg = sh(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-vf", vf, "-loop", "0", str(g)])
        if rg.returncode == 0:
            meta["gif"] = probe(g)
    try:
        meta.update(json.loads(Path(props).read_text(encoding="utf-8")).get("dgo", {}))
    except Exception:
        pass
    tmp = out.with_suffix(".json.tmp")   # whole or not at all: the screen reads the record while a render writes it
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, out.with_suffix(".json"))
    print(json.dumps(meta, ensure_ascii=False))
    return 0


# Latin and Hebrew glyphs both (Noto Sans Bold has no Hebrew); a Hebrew label still needs drawtext's text shaping
# (libfribidi) for its order — check a frame
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def stitch(spec_path: str, name: str) -> int:
    """Parts (renders, captures) joined into one film: each trimmed, scaled to the film's frame, faded in and out, its
    labels drawn as pills, then one encode — and a GIF if asked. For footage that must stay exactly as filmed: upstream's
    video cut lays a vignette over every clip (Explainer's <Vignette />), which greys a light UI.

    spec: {"size": "1080x1920", "fade": 0.25, "gif": 300,
           "label": {"size": 26, "fg": "#fbfcfc", "bg": "#1b5e4a", "x": 28, "y": 64, "band_size": 50},
           "parts": [{"src": "/work/…mp4", "from": 0.2, "to": 7.0,
                      "inset": {"scale": 0.86, "top": 56, "radius": 40, "bg": "#1b5e4a"},
                      "labels": [{"text": "…", "from": 0, "to": 1.7}]}],
           "dgo": {"title": …, "ref": …}}

    A part with "inset" is a screen on a ground: scaled to `scale` of the frame, its corners rounded, on `bg`, and its
    labels written centred in the band under it — they cover nothing of the screen. Without it the part fills the frame
    and its labels are pills over it, at x/y in the part's own pixels. Parts dip into each other through `fade_color`
    (the label ground, the brand's, unless said). The film is picture only: a part's sound is not carried."""
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    RENDERS.mkdir(parents=True, exist_ok=True)
    tmp = Path(spec_path).parent / f".stitch-{name}"
    tmp.mkdir(exist_ok=True)
    try:
        return _stitch(spec, name, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _stitch(spec: dict, name: str, tmp: Path) -> int:
    out = RENDERS / f"{name}.mp4"
    w, _, h = spec.get("size", "1080x1920").partition("x")
    W, H = int(w), int(h)
    fade = float(spec.get("fade", 0.25))
    lab = {"size": 26, "fg": "#fbfcfc", "bg": "#1b5e4a", "x": 28, "y": 64, "band_size": 50, **spec.get("label", {})}
    fc = spec.get("fade_color", lab["bg"])
    args, chains, k = [], [], 0   # k: the next input's index (a mask is an input too)

    def text(i, j, l):
        tf = tmp / f"l{i}-{j}.txt"   # the text from a file: no escaping of a comma or a colon in a filter graph
        tf.write_text(l["text"], encoding="utf-8")
        # expansion=none: a «40%» or a backslash is printed as written, not read as drawtext's own syntax
        return f"textfile={tf}:expansion=none:enable='between(t,{l.get('from', 0)},{l.get('to', 1e9)})'"

    def fades(span):
        d = min(fade, span / 2)   # a part shorter than two fades: each takes half of it
        return [f"fade=t=in:st=0:d={d:.3f}:color={fc}", f"fade=t=out:st={max(0.0, span - d):.3f}:d={d:.3f}:color={fc}"]

    for i, p in enumerate(spec["parts"]):
        src = Path(p["src"]).resolve()
        if not src.is_relative_to(WORK.resolve()) or not src.is_file():
            print(f"[kolnoa] stitch: {p['src']} is not a file of the store", file=sys.stderr)
            return 2
        args += ["-i", str(src)]
        vi, k = k, k + 1
        dur = float(probe(src).get("seconds") or 0)
        if not dur:
            print(f"[kolnoa] stitch: {p['src']} has no length ffprobe can read", file=sys.stderr)
            return 2
        a = float(p.get("from", 0))
        b = min(float(p.get("to", dur)), dur)   # past its end a part would fade out after its last frame
        f = [f"trim={a}:{b}", "setpts=PTS-STARTPTS"]
        ins = p.get("inset")
        if ins:
            s, bg = float(ins.get("scale", 0.86)), ins.get("bg", lab["bg"])
            iw, ih = int(W * s) // 2 * 2, int(H * s) // 2 * 2
            x0, y0, r = (W - iw) // 2, int(ins.get("top", 56)), int(ins.get("radius", 40))
            # the rounded corners: one frame of `bg` that is opaque only outside the screen's rounded rectangle,
            # laid over every frame (one geq frame, not one per frame)
            c = bg.lstrip("#")
            mask = tmp / f"mask{i}.png"
            geq = (f"r={int(c[0:2], 16)}:g={int(c[2:4], 16)}:b={int(c[4:6], 16)}:"
                   f"a='255*gt(hypot(X-clip(X,{x0 + r},{x0 + iw - r}),Y-clip(Y,{y0 + r},{y0 + ih - r})),{r})'")
            mk = sh(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:d=1",
                     "-vf", f"format=rgba,geq={geq}", "-frames:v", "1", str(mask)])
            if mk.returncode:
                print(f"[kolnoa] stitch: the inset mask failed: {mk.stderr.strip()[-300:]}", file=sys.stderr)
                return 1
            args += ["-loop", "1", "-i", str(mask)]
            mi, k = k, k + 1
            f += [f"scale={iw}:{ih}:flags=lanczos", "setsar=1", f"pad={W}:{H}:{x0}:{y0}:color={bg}"]
            chains.append(f"[{vi}:v]{','.join(f)}[p{i}]")
            f = [f"[p{i}][{mi}:v]overlay=0:0:shortest=1"]
            band = y0 + ih + (H - y0 - ih) // 2   # the labels' line: the middle of the band under the screen
            for j, l in enumerate(p.get("labels", [])):
                f.append(f"drawtext=fontfile={FONT}:{text(i, j, l)}:fontsize={lab['band_size']}:fontcolor={lab['fg']}"
                         f":x=(w-text_w)/2:y={band}-text_h/2")
            f += ["fps=30", "format=yuv420p", *fades(b - a)]
            chains.append(f"{','.join(f)}[v{i}]")
            continue
        for j, l in enumerate(p.get("labels", [])):
            f.append(f"drawtext=fontfile={FONT}:{text(i, j, l)}:fontsize={lab['size']}:fontcolor={lab['fg']}"
                     f":box=1:boxcolor={lab['bg']}@0.88:boxborderw={lab['size'] // 2}:x={lab['x']}:y={lab['y']}")
        f += [f"scale={W}:{H}:flags=lanczos", "setsar=1", "fps=30", "format=yuv420p", *fades(b - a)]
        chains.append(f"[{vi}:v]{','.join(f)}[v{i}]")
    n = len(spec["parts"])
    graph = ";".join(chains) + ";" + "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[out]"
    t0 = time.time()
    part = tmp / f"{name}.mp4"   # whole or not at all: a failed encode never replaces (or sits beside) a good film
    r = sh(["ffmpeg", "-y", "-v", "error", *args, "-filter_complex", graph, "-map", "[out]", "-c:v", "libx264",
            "-crf", "18", "-preset", "medium", "-movflags", "+faststart", str(part)])
    if r.returncode or not part.exists():
        print(f"[kolnoa] stitch failed: {r.stderr.strip()[-600:]}", file=sys.stderr)
        return 1
    shutil.move(str(part), str(out))
    meta = {"name": name, "stitched": [p["src"] for p in spec["parts"]], "render_s": round(time.time() - t0, 1),
            "upstream": status()["upstream"], "paid_calls": 0, "measures": probe(out), **spec.get("dgo", {})}
    if spec.get("gif"):
        g = out.with_suffix(".gif")
        vf = (f"fps={spec.get('gif_fps', 10)},scale={int(spec['gif'])}:-1:flags=lanczos,split[a][b];"
              f"[a]palettegen=max_colors={spec.get('gif_colors', 96)}:stats_mode=diff[p];"
              "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle")
        if sh(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-vf", vf, "-loop", "0", str(g)]).returncode == 0:
            meta["gif"] = probe(g)
    side = out.with_suffix(".json.tmp")
    side.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(side, out.with_suffix(".json"))
    print(json.dumps(meta, ensure_ascii=False))
    return 0


def main(argv) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    verb, rest = argv[0], argv[1:]
    as_json = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if verb == "status":
        s = status()
        if as_json:
            print(json.dumps(s, ensure_ascii=False))
            return 0
        print(f"upstream {s['upstream']}  python {s['python']}  node {s['node']}")
        print(f"{s['ffmpeg']}")
        print(f"store {s['work']['path']}: {s['work']['free_gb']} GB free ({s['work']['used_pct']}% used)")
        print(f"{s['pipelines']} pipelines, {s['renders']} renders")
        print("free: " + ", ".join(e["id"] for e in s["providers"]["free"]))
        for e in s["providers"]["paid"]:
            print(f"  {e['state']:>3}  {e['id']:<11} {e['en']}" + ("  (a key is present; still off)" if e["key_present"] else ""))
        return 0
    if verb == "pipelines":
        p = pipelines()
        print(json.dumps(p, ensure_ascii=False) if as_json else "\n".join(f"{x['id']:<22} {x['description'][:100]}" for x in p))
        return 0
    if verb == "renders":
        rs = renders()
        if as_json:
            print(json.dumps(rs, ensure_ascii=False))
        else:
            for x in rs:
                m = x.get("measures", {})
                print(f"{x['file']:<40} {m.get('seconds')}s {m.get('width')}x{m.get('height')} {round((m.get('bytes') or 0)/1e6, 2)} MB"
                      f"  render {x.get('render_s', '?')}s  {x.get('ref', '')}")
        return 0
    if verb == "capture" and len(rest) == 2:
        return capture(*rest)
    if verb == "stitch" and len(rest) == 2:
        return stitch(*rest)
    if verb == "render" and len(rest) >= 2:
        comp, gif, size, pos, i = "Explainer", 0, "", [], 0
        while i < len(rest):
            if rest[i] == "--composition":
                comp, i = rest[i + 1], i + 2
            elif rest[i] == "--gif":
                gif, i = int(rest[i + 1]), i + 2
            elif rest[i] == "--size":
                size, i = rest[i + 1], i + 2
            else:
                pos.append(rest[i]); i += 1
        return render(pos[0], pos[1], comp, gif, size)
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
