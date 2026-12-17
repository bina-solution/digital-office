#!/usr/bin/env python3
"""The desktop app's icons — what a computer shows for the office once the app is installed (DGO-1972).

    python3 packaging/desktop/scripts/app_icons.py [--chromium PATH]

Writes two PNGs into build/icons/, the mark as it is — the rounded tile on nothing:

  icon-512.png   electron-builder makes every system's icon from it: the Windows .ico (the Start menu, the
                 taskbar, the installer), the macOS .icns (Applications, the Dock) and the Linux launcher's
  icon-192.png   the window's, the tray's and a notice's icon at run time (src/main.js iconPath)

…and the Windows installer's two pictures into build/ (DGO-3530, the owner's msg 5207: «בסגנון של אפליקציות
רשמיות»), BMPs of the sizes NSIS's pages are drawn for (electron-builder.yml installerSidebar/installerHeader):

  installerSidebar.bmp   164×314, beside the asking page and the done page: the mark on its own tile's colour
  installerHeader.bmp    150×57, above the progress page: the mark on the page's white

Rendered by Chromium headless from the office's mark, platform-base/bina-ui/brand/favicon.svg, and for the two
pictures the palette's own tokens (platform-base/bina-ui/theme-tokens.css, by name), so the colours stay the
owner's (2026-11-15, DGO-1908) and nothing here names one (G82). Run it again whenever the mark or the palette
changes; test/icons.test.mjs and test/installer.test.mjs check the sizes.
"""
import argparse
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = pathlib.Path(__file__).resolve().parent
BRAND = HERE.parents[2] / "platform-base" / "bina-ui"
MARK = BRAND / "brand" / "favicon.svg"
TOKENS = BRAND / "theme-tokens.css"
BUILD = HERE.parent / "build"
OUT = BUILD / "icons"

#: (file, side in px)
ICONS = (("icon-192.png", 192), ("icon-512.png", 512))
#: (file, width, height, the ground's token, the mark's side, the mark's top) — the mark centred across
INSTALLER = (("installerSidebar.bmp", 164, 314, "--mark-tile", 112, 72),
             ("installerHeader.bmp", 150, 57, "--surface", 41, 8))


def page(svg: str, side: int) -> str:
    return (f"<!doctype html><meta charset=utf-8><style>html,body{{margin:0;background:transparent}}"
            f"svg{{display:block;width:{side}px;height:{side}px}}</style>{svg}")


def picture(svg: str, w: int, h: int, ground: str, side: int, top: int) -> str:
    return (f'<!doctype html><html data-theme="light"><meta charset=utf-8>'
            f'<link rel="stylesheet" href="{TOKENS.as_uri()}">'
            f"<style>html,body{{margin:0;width:{w}px;height:{h}px;overflow:hidden;background:var({ground})}}"
            f"svg{{display:block;position:absolute;width:{side}px;height:{side}px;top:{top}px;"
            f"left:{(w - side) // 2}px}}</style>{svg}</html>")


def png_size(path: pathlib.Path):
    head = path.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def png_rows(path: pathlib.Path):
    """Chromium's screenshot as rows of (r, g, b): 8-bit RGB or RGBA, not interlaced — what it writes."""
    data = path.read_bytes()
    pos, idat, w, h, kind = 8, b"", 0, 0, 0
    while pos < len(data):
        n, tag = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if tag == b"IHDR":
            w, h, depth, kind, _, _, lace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or kind not in (2, 6) or lace:
                raise ValueError(f"{path.name}: a PNG of depth {depth}, colour type {kind}, interlace {lace}")
        elif tag == b"IDAT":
            idat += body
        pos += 12 + n
    px = 4 if kind == 6 else 3
    raw, stride, rows, prev = zlib.decompress(idat), w * px, [], bytearray(w * px)
    for y in range(h):
        f, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - px] if i >= px else 0
            b, c = prev[i], prev[i - px] if i >= px else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[x * px:x * px + 3]) for x in range(w)])
        prev = line
    return rows


def write_bmp(rows, path: pathlib.Path) -> None:
    """24-bit, uncompressed, bottom-up: the BMP NSIS loads for its pages."""
    h, w = len(rows), len(rows[0])
    pad = (4 - (w * 3) % 4) % 4
    pixels = b"".join(bytes(v for r, g, b in row for v in (b, g, r)) + b"\0" * pad for row in reversed(rows))
    head = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
    path.write_bytes(b"BM" + struct.pack("<IHHI", 14 + len(head) + len(pixels), 0, 0, 14 + len(head)) + head + pixels)


def bmp_size(path: pathlib.Path):
    head = path.read_bytes()[:30]
    if head[:2] != b"BM":
        return None
    return struct.unpack("<ii", head[18:26])


def draw(chromium: str, html: pathlib.Path, w: int, h: int, shot: pathlib.Path) -> str:
    run = subprocess.run([chromium, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                          "--force-device-scale-factor=1", "--default-background-color=00000000",
                          "--allow-file-access-from-files", f"--window-size={w},{h}", f"--screenshot={shot}",
                          html.as_uri()], capture_output=True, text=True, timeout=120)
    if run.returncode != 0 or not shot.is_file():
        return f"{chromium} drew no {shot.name} (exit {run.returncode})\n{run.stderr[-2000:]}"
    if png_size(shot) != (w, h):
        return f"{shot.name} came out {png_size(shot)}, not {w}x{h}"
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--chromium", default=shutil.which("chromium") or shutil.which("google-chrome") or "chromium")
    a = ap.parse_args()
    svg = MARK.read_text(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for name, side in ICONS:
            html = pathlib.Path(tmp) / f"{name}.html"
            html.write_text(page(svg, side), encoding="utf-8")
            shot = pathlib.Path(tmp) / name
            err = draw(a.chromium, html, side, side, shot)
            if err:
                print(f"app_icons: {err}", file=sys.stderr)
                return 1
            shutil.copyfile(shot, OUT / name)
            print(f"app_icons: {OUT / name} {side}x{side}")
        for name, w, h, ground, side, top in INSTALLER:
            html = pathlib.Path(tmp) / f"{name}.html"
            html.write_text(picture(svg, w, h, ground, side, top), encoding="utf-8")
            shot = pathlib.Path(tmp) / f"{name}.png"
            err = draw(a.chromium, html, w, h, shot)
            if err:
                print(f"app_icons: {err}", file=sys.stderr)
                return 1
            write_bmp(png_rows(shot), BUILD / name)
            if bmp_size(BUILD / name) != (w, h):
                print(f"app_icons: {name} came out {bmp_size(BUILD / name)}, not {w}x{h}", file=sys.stderr)
                return 1
            print(f"app_icons: {BUILD / name} {w}x{h}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
