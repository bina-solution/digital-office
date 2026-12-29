# Operating `comfyui` — ComfyUI: recipes on a phone, the node editor on a computer (DGO-3696)

The owner asked for it by name (msgs 5984, 8673). A person picks a recipe, gives a picture and gets a result; on a computer
the same recipe also opens as a graph in ComfyUI's own editor, in Hebrew. Drawing from words and editing by an
instruction are «ציור» (`draw`), not here.

```bash
./dgo comfyui recipes                                       # the recipes and their options
./dgo comfyui run clean cup.jpg ground=white --out c.png    # a product alone on white | studio | none (see-through)
./dgo comfyui run up cup.png scale=4 model=fine --out b.png # ×2 or ×4, model fast | fine
./dgo comfyui status|images|job <id>|busy
```

HTTP on the network, `http://comfyui:8080`: `POST /api/run` (multipart: `recipe`, `image`, one field per option) → `202`
and a job; `GET /api/jobs/<id>` until `done` (`url`, `size`, `seconds`) or `failed` (`error`). Results are also filed in
«קבצים» under `/ציור`; a drive that is off is said in `drive`, and the result stays here.

**The engine rests.** `server.py` is always up and small; ComfyUI is its child process, started for a job or the
editor and ended after five idle minutes, an open tab or not: a press in the editor wakes it (`COMFYUI_IDLE_SECONDS`). The first job after a rest waits about 15 s more. One
job at a time, at most four in line. A job is refused while the machine has too little free memory for its recipe
(`needs_mb`): say so and try again later; do not raise the limit on a machine that swaps.

**Measured** (HP, i7-1165G7, 3 cores, 2026-12-28, a 512×512 picture):
| recipe | time | memory |
|---|---|---|
| `up`, fast (realesr-general-x4v3) | 10 s | engine about 560 MB |
| `up`, fine (RealESRGAN_x4plus) | 110 s | 1.1 GB |
| `clean` (BiRefNet at 640) | 19 s | peak 2.98 GB of the 3 GB cap, page cache included |

At 832 and at its own 1024 BiRefNet was killed at 3 GB. The fast model smooths fine texture (clay, cloth): use `fine`
there. Time grows with the picture's area.

**A new recipe** is an entry of `RECIPES` and a branch of `graph()` in `recipes.py`, its model a line of `models.txt` with its
sha256, and its measured time and memory here. What needs a strong card (one character in many scenes, video, music) is
listed in `WAITING` by name, with no button: the herd's one card is the Dell's 4 GiB, and «ציור» draws on it.

**Closed on purpose.** ComfyUI runs `--offline` (its page may reach no other site, and its paid nodes are off) and with no
custom nodes: a custom node is somebody's code run as this container. Do not install its manager. The editor is
reached only through `graph/`, behind the DGO's sign-in; another site's page cannot press its buttons
(`own_pages_only`). In the editor a person may put a model under `data/comfyui/models/<kind>/`.

**Traps.** The image has no workflow templates and no embedded docs (hundreds of MB), so the editor's «templates» is empty
and its log says a package is missing: that is meant. `graph()` writes the API format; the page hands it to the
editor through `app.loadApiJson`, a function of ComfyUI's own page: check it when `comfyui-frontend-package` moves.
