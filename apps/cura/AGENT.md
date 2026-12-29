# cura — UltiMaker Cura in the office

What it is for: an STL model in, the G-code to print out. A person does it on the screen — the real Cura desktop app
in the browser (tile «פריסה להדפסה», Selkies on HTTP :3000). You do it with one command, no screen needed:

```bash
./dgo cura slice cube.stl --printer ender3v2        # → cube.gcode beside the model
./dgo cura slice cube.stl -o /tmp/a.gcode --set infill_sparse_density=20 --set support_enable=true
./dgo cura printers                                 # the printers set up in Cura; * is the one active on the screen
./dgo cura jobs                                     # the last slices;  ./dgo cura gcode <job> > again.gcode
./dgo cura flow                                     # each slice as it happens
```

- **The printer's own profile is used**, worked out as Cura does: its start/end G-code, material, speeds and the
  person's own values, within Cura's own limits. The one here is the **Creality Ender 3 V2** (235×235×250, 0.4 nozzle,
  PLA), carried from the owner's Windows Cura 5.9. `--set` changes a setting for one slice and writes nothing into the
  profile.
- **Read what it prints back** — speed, temperatures, infill, supports, time — before you hand the file over, and
  read its notes to the person. Then put the `.gcode` in «קבצים» and send it.
- It takes STL only (from FreeCAD: export as STL), refuses a print that leaves the bed or reaches its clips, and lays
  the model in the middle as it is turned: a model that must be turned or supported by eye is a job for the screen.
- From another app: `POST http://cura-api:8080/api/slice?name=cube.stl&printer=ender3v2` with the STL as the body
  (slicing.v1; the doors are at the top of `server/server.py`).

How it is built: two services on one image. `cura` is the screen and sleeps after two quiet hours; `cura-api` runs the
engine and does not. Cura's settings are formulas the engine cannot work out alone; `server/slicer.py` does what the
desktop app does and hands it the values. A `server/` change needs `cura-api` restarted.

- `data/cura/config` (`/config`) is the profile: `.local/share/cura/<version>/` and `.config/cura/<version>/`.
  Copy those in to give the office a printer somebody already tuned. `data/cura/jobs` is the last 50 slices.

Traps:
- A printer copied from another computer needs `extruders/*.extruder.cfg` too: without it Cura's screen makes the
  printer a new extruder with the factory's setup, not the person's speed and infill. `slice` finds those values and
  says so in a note — so until the file is there, the screen and `slice` can differ.
- The engine runs only from `/` and with its own libraries — its loader's path is relative, so from any other folder
  it «does not exist»: `docker exec -w / -e LD_LIBRARY_PATH=/opt/cura cura-<deployment> /opt/cura/CuraEngine help`.
- One Cura window per container: a second one fights the first. Close a stale window from the console.
- While no printer is active, Cura opens on its welcome steps and user agreement — a person's to answer, never yours.
  «Decline» closes Cura, and the tile stays empty until `./scripts/dc restart cura`. With an active printer it does
  not ask. `slice` does not depend on the screen.
