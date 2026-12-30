# Operating «מכונה» (the `machine` app)

The office machine's numbers: CPU, memory, disk, the containers and their use, what can be cleaned,
and the power policy. Its screen is inside «מחשבים», so it has no tile of its own. The `/a/machine/`
door stays: the console's power card and `dgo computers herd` read it. It reads the host through a
read-only mount of `/` and the docker socket.

## From inside the office network (`http://machine:8080`)

```bash
GET /api/overview            # the host and its containers: CPU, memory, disk, per-container use; `follow`: why this
                             # office took, or did not take, a version (at, result, detail, verified, failed_target)
GET /api/storage             # what holds the disk: images, volumes, build cache
GET /api/cleanup/options     # what cleanup could free, and which actions this office allows
GET /api/power               # the power policy, and the host's own power facts
POST /api/cleanup/<action>   # docker_prune_keep_rollback[?dry_run=1] | docker_container_prune |
                             # docker_image_prune_dangling | docker_image_prune_all | docker_builder_prune_all
PUT /api/power/policy        # {lock|lid: {ac|battery: run|sleep}, battery_floor: 5–90, thermal_guard}
GET /api/storage/index       # every byte of the disks (DGO-4071): per disk the sum against df and what was not
                             # measured, and why; `?nodes=1` adds every node. `node/<id>`, `history` too
POST /api/storage/scan       # measure again (`?full=1`: no cache): 202, or 409 while one runs
POST /api/storage/plan|apply # {"nodes": [ids]}: plan does nothing; apply is a job, refused whole (403) if one is
```

The index (storage_index.py, storage-rules.yaml) walks as root at nice 19, nightly and on demand, and
takes C: from Windows' own survey, never from a walk of /mnt/c. On WSL an apply measures C: again after
the guest's trim, up to 7 minutes after its last item. Over a link, reads go through computers'
herd; an apply goes only through the serving DGO's computers (dgo-security.md §3.11), and this route
refuses `x-dgo-office`.

Over a link: `./dgo remote <office> machine /api/overview`. From the shell, the same reads:
`./dgo machine overview|storage|index|cleanup-options|power`; they change nothing. The Mac's own engine
has `./dgo engine power status`.

## Rules

- Reading is free, and it is how you check load and disk before a build.
- **It tells the office's notices**, once each, and a recovery ends each (proof: `test_*_alarm.py`,
  `test_disk_fault.py`, in the machine image):
  - `machine-disk`: the disk at 80%; said again under 20, 10, 5 and 2 GB.
  - `machine-memory`: free memory under 5% for a minute, an error under 2%; closes at 10%.
  - `machine-crash-<name>`: a container that restarted six times within 15 minutes; closes once it stood ten.
  - `machine-fault-<mount>`: the kernel locked a disk to read-only, or counted an error on it (ext2/3/4).
- **The declared cleanup is on by default on every office**: `./dgo machine prune` says what it would
  remove and what it keeps and why; `--apply` does it (`docker_prune_keep_rollback`, prune.py, DGO-2874).
  - It removes the stopped containers nobody starts again: a `docker run` left behind, or a
    `compose run` one-off. It never removes a compose service's stopped container, because that one is
    asleep on demand, held, or a finished one-shot, and the waker only starts containers.
  - It then removes the build cache and every image no container uses, except each app's newest
    rollback tag (`<repo>:previous`, which app-update and self-update write, and the hand-made
    `rollback-…`, `pre-dgo…`) and what was built in the last hour. Nothing is forced, so the engine
    refuses an image a container holds.
  - It is the owner's standing yes (DGO-2737, msg 3125): run it when the disk needs room, and do not
    ask him. `--apply` waits while the heavy-work slot is held or cannot be read — except by the job
    that asks: `--held-by=<pid>@<host>` must be exactly the pid and host on the slot's holder line.
  - A heavy job under its disk floor runs it by itself, after the dangling images and the build cache
    above its cap, and before it warns or is refused (lib.sh disk_admit, DGO-3625, msg 5676).
  - `-docker_prune_keep_rollback` in `MACHINE_CLEANUP_ALLOWED_ACTIONS` turns it off for that office.
- **The other cleanups prune the whole engine**: every stopped container, every unused image with the
  rollback tags (`docker_image_prune_all`), or the build cache.
  - Each answers 403 unless the action is in `MACHINE_CLEANUP_ALLOWED_ACTIONS`, which is empty by
    default.
  - Never add one of them to that list or run one without the owner's words.
- **The power policy decides whether the machine may sleep.** On the Mac, the power agent enforces
  it: "sleep" lets the lid put the Mac to sleep, and a sleeping Mac freezes its engine and every
  agent on it.
  - The default is "run". Never set "sleep" unless the owner asks.
- **Storage apply does only what the index offers.** Never offered: anything in use (mounted, open,
  written in the last 24 h, named by a recipe, a memory, a schedule or a locked worktree), protected,
  or of an item that is open, closed under 7 days, or of a state Plane did not give. Only
  `sessions_archive` goes on in a folder being written, and takes its old files only. Each folder is
  looked at again just before it goes, and a look that cannot see refuses the whole job.
  `MACHINE_STORAGE_ACTIONS=-dir_remove` turns an action off.
- Nothing here powers off or reboots the host.

## Traps

- The whole host root is readable from this container. Read what the task needs and nothing more.
- `app.json` declares 384M but the compose allows 640M. The apps screen's room check reads
  `app.json`.
- The VM host facts (`data/power/host.json`) are ignored once they are 15 minutes old.

Gates: G27 (the shared screen blocks).
