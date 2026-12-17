# The new logo, 2026-12 (DGO-2994)

The owner's decision (meetings bs114 and bs115, 2026-12-05):

- Keep today's «i0» 1:1: its colours, line widths and corners.
- The i's dot, gap and body become one white line of the same length, with no gap, in the body's colour.
- The whole mark turns 90°, so the line lies at the bottom («נראה כמו לפטופ»).
- Azaria's mark is the same line, standing. It becomes a stickman, with loops for loading, waiting, 404 and «oops».

Nothing here replaces a live file. The switch is two patches and one command, run only on his yes (msgs 2850, 3606).

## What is here

| file | what it does |
|---|---|
| `logo.py` | Measures today's `platform-base/bina-ui/brand/logo.svg` and draws everything from those numbers: the new SVGs, the rig, the six loops (CSS/SVG and GIF from the same keyframes) and `measure.json`. |
| `build_page.py` + `page.src.html` | The examples page: one file with data: URIs. It goes to the drive's `/מיתוג/` and to an artifact. |
| `apply.py` | Finds every copy of today's mark, mechanically. Vectors are found by `git grep` of the 0's first point; split Python literals are included; `digital-office/brand/io/` (the study) is skipped. A raster icon counts as a copy when its mean difference from today's render at its own size is at most 10 of 255. The copies scored at most 2.6, and every other icon scored at least 53.7. It writes the new mark only into make-patch.sh's throwaway copy (`/tmp/logo-switch.*`), keeps a file's CRLF, an icon's own sizes, and puts a JPEG on white. `context/` (notes) and `legacy/` are never rewritten. |
| `make-patch.sh` | Builds the two patches from the office's HEAD (or `BASE=<commit>`) in a throwaway `/tmp` copy. The live tree is only read. G27 and G82 run before and after each patch and are compared as a difference. The patches carry full result hashes, and the four outputs are written to the given folder only when the whole run succeeded. |
| `apply-logo.sh` | The one step: `office`, `all` or `azaria`. It refuses when it is not on hp-dgo, when a target file has uncommitted changes, or when the patches do not apply (one all-or-nothing `git apply`). Then it checks that the lints changed nothing and no copy of today's mark is left, that every file is exactly the patch's result, and commits by path. Any failure after the apply is undone with `git apply -R`. Proven on copies of 33342a5ae and 730fa8adf: the commit, both refusals, the undo, `--no-commit`. |
| `wall.py` + `wall-layout.json` | The logo wall behind the sign-in card (`platform-base/bina-ui/brand/bina-wall.svg` and its four copies). It keeps the owner's wall of DGO-1501, with each tile's polarity, box side and corner read exactly from the old file into `wall-layout.json`. Since msg 3960 («מיקס מהשתיים») each box keeps the old wall's own shape: 24 squares, 62 rounded boxes and 14 discs. The new mark is drawn from `measure.json` at the owner's ratios: 75% of a square, 50% in a disc, and in between for a rounded box. `svg <out> square` draws the all-square wall of the first switch, and `two` draws squares and discs only. Pure Python. |
| `svg/`, `anim/`, `png/`, `measure.json` | The outputs of `logo.py`. `svg/today-logo.svg` is today's file, kept for the comparison. |

## The measurement (today's file)

- **The module.** u = 71.25 px: every stroke and every gap.
- **Tile and corners.** The tile is 12.53 u with corners of 22.0 %. Stroke ends are 0.27 u.
- **The placement rule.** Ink medians sit on the tile's centre (from `digital-office/brand/io/tools/oldstyle.py`). It reproduces today's dot within 0.004 px, so the new mark is placed by the same rule.
- **Why not a plain turn.** A plain 90° turn of the picture would leave the ink 0.13 u left and 0.25 u low, which is −9.5 and +18.0 px of 892.86.
- **The new mark.** The line is 6 × 1 u at the bottom. The screen is 6 × 4 u with a 4 × 2 u hole, and the apps bar is 2 × 1 u in mint. The bounding box is 286.25–713.75 × 287.17–714.67.
- **Azaria.** The same line, 1 × 6 u, centred on the same tile.
- **The character.**
  - Every stroke is 1 u, ends are 0.27 u, and the joints are round.
  - The head is the i's dot.
  - He stands 7.5 u tall. Closed, he is exactly Azaria's 1 × 6 u line.

## Regenerate, re-make, apply

```
py -3.12 logo.py --root <checkout> --out .             # or python3 (needs Pillow)
py -3.12 build_page.py --root <checkout> --plan <dir with the patches> --out logo-examples.html
bash make-patch.sh <notes dir>                         # in WSL, as owner: patches from HEAD (never into this folder)
bash <notes dir>/apply-logo.sh all                     # his yes: the logo + Azaria, one commit on hp-dgo
```
