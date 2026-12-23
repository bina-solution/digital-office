# Operating «עדכונים» (the `updates` app)

The one app that owns every update of a DGO (DGO-3844, the owner's voice msg 6333). A version is published on
the public repository (`bina-solution/digital-office`), and the DGO updates through this app, like everyone.
Nothing about the internal line (dgo-stable, follow.sh) is part of it: that is ours alone.

Step 1 READS; step 2 holds the ONE choice about the newest release. Installing it is follow's (scripts/follow.sh,
release_gate): one engine, never a second — a patch of the version that runs here is taken by itself, a new version
by the choice («all», «chosen» apps a stage at a time, «later»), with the backup, the run, the health watch and the
rollback the take already has. Step 3 is the door: a service on every office (on unless its state says otherwise),
and azaria-group's card «עדכונים» reads the facts and writes the choice through it instead of GitHub's API. A manual
rollback and the channels come next, each landed and proven before the path it replaces retires.

## The door (`http://updates:8971`, the office network only)

- `GET /api/updates` → `{facts, choice}`: what the host's last `check` wrote (`data/updates/facts.json`).
- `POST /api/updates/choice` `{version, choice, apps, by}` → the record, or 409 with why, as `choose` refuses.

No git and no network in its container (a stock image, this folder read-only): it decides on the facts the host's
check read — follow runs it at each client cycle's end, through that cycle's source; the line never does.
Facts over 3 h old (or dated ahead) are no answer: the door refuses a choice on them, and the card reads GitHub
and keeps its own record, as before. `/api/` answers under the name `updates` only (421: DNS rebinding); a POST
is JSON only (no page sends one without a preflight). A root-made `data/updates` goes to the checkout's owner.

## From the shell

```bash
./dgo updates status [--json]     # what runs here, and what the last check found on this DGO's channel
./dgo updates check  [--json]     # ask the public repository now (git ls-remote; fetches the newest release
                                  # into refs/dgo-updates/tags/, nothing else moves). Exit 2: it did not answer
./dgo updates apps   [--version vX.Y.Z] [--from vX.Y.Z] [--json]
                                  # what that version changes: core files, each base part, each app (the split
                                  # release.json publishes). Exit 3: nothing to compare yet
./dgo updates history [--json]    # the public releases known here, newest first, and the installs recorded
./dgo updates choose vX.Y.Z all | later | chosen --apps <id>… [--by <who>]
                                  # the choice about the newest release; follow takes it at its next cycle
                                  # (`dgo follow` runs one now). Exit 4: refused, with why (this DGO follows the
                                  # line, not the newest, not newer than what runs, an app the version does not change)
./dgo updates choice [--json]     # the choice recorded, or none
```

Only a DGO that follows the public main (`DGO_FOLLOW=main`, a client) can choose, and only about the newest
release vX.Y.Z (asked of the public repository at that moment). `choose` refuses what follow would never read: on
the line (the HP, the Dell, vps1), an rc, «later» for a patch (taken by itself), «chosen» for a patch of a version
that runs whole. For the version being taken, this choice stands over the card's when it is the later of the two,
over release.auto, and where there is no azaria-group or it does not answer; with none, all is as before.

## What «installed» means

- **A release, as published**: HEAD is the release's commit. This is what a client DGO should be.
- **A release plus its own commits**: the release is under HEAD, with N commits of the DGO's own on top (a merge
  is not counted). A version is installed as it is and never merged over them, so each moves once: a product fix
  upstream, an app of its own to its own repository, a setting to `.env`. The count is a finding, said every time.
- **Through the line**: a DGO of ours. A release's «Public-copy-of» commit is under HEAD, so it holds that
  release's content.
- **Unknown**: none of these, said as that. **Not read**: git did not answer in time, said as that; a count git
  did not give is «not counted», never 0.

A release is told by its object, not its name. The check keeps each tag with the object the public repository
lists, and a ref here counts as that release only when it holds that object. The line's own tags therefore never
count, even one that shares a public tag's name.

## Settings (`.env`)

- `DGO_UPDATES_CHANNEL`: `stable` (the default, vX.Y.Z) or `preview` (also vX.Y.Z-rc.N).
- `DGO_UPDATES_SOURCE`: a remote's name or an address, only to point at a copy of the public repository.

## Where it keeps things

- `data/updates/state.json`: the last check (when, each tag with its object, the newest on the channel, an
  error in words). A check that fails keeps the last good answer beside its error (`ok_at` says when that was).
- `data/updates/facts.json`: the check's answer as decided on — what runs here, the newest release, when it was
  published, and what it changes here app by app in release.json's shape (an app it removes marked «removed»).
- `data/updates/choice.json`: the one choice (`version`, `choice`, `apps`, `at`, `by`), mode 0644 — the shape
  azaria-group's card writes in its own data (DGO-3510), read by follow as `dgo updates choice --json`.
- `refs/dgo-updates/tags/<tag>`: the newest release's objects, so `apps` can compare it. `refs/tags`, HEAD,
  the branch and the working tree are never touched.

The source's address is never printed (the git door's path names a connection), only the repository's name.
