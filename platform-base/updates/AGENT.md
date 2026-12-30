# Operating «עדכונים» (the `updates` app)

The one app that owns every update of a DGO (DGO-3844, the owner's voice msg 6333). A version is published on the public
repository (`bina-solution/digital-office`), and the DGO updates through this app, like everyone. It reads what runs here
and what is offered, holds the ONE choice about the newest release and the settings of updating, and keeps what was
installed. Installing is follow's (scripts/follow.sh, release_gate): one engine, never a second. A patch of the version
that runs here is taken by itself; a new version by the choice («all», «chosen» apps, «later») or by «update without
asking» — with the backup, the health watch and the rollback every take has.

Everything about a version is here since DGO-4559. Azaria in the group only carries the offer into the group: it reads
`offer` from the door (apps/azaria-group/server/release.py), says it with a button to `/go/updates[.<office>]`, then the
choice and the version that runs, each once and as a new message (relay/release_news.py).

## The screen and the door

People open the tile «עדכונים» in the console (`/a/updates/`, admins): the status and the choice · what changes, app by
app · the history · the settings. The door, `http://updates:8971`, is on the office network only:

- `GET /api/updates` → `{facts, choice, offer, settings, lang, page}`.
- `POST /api/updates/choice` `{version, choice, apps, by}` · `POST /api/updates/settings` `{auto?, tell?, channel?}` →
  the record, or 409 with why. `adopt`: an app hands over a value it kept, taken only where nobody set it here.

No git and no network in its container: it decides on the facts the host's `check` wrote, which follow runs at the end of
each cycle. Facts over 3 h old (or dated ahead) are no answer: a choice on them is refused and the group is told nothing.
`/api/` answers under the name `updates` and the registry's own `host` for it (a linked DGO's console) only (421), JSON
only (415), and never a page of another site (403).

## From the shell

```bash
./dgo updates status [--json]     # what runs here, and what the last check found
./dgo updates check  [--json]     # ask the public repository now. Exit 2: it did not answer
./dgo updates apps   [--version vX.Y.Z] [--from vX.Y.Z] [--json]    # what it changes. Exit 3: nothing to compare
./dgo updates history [--json]    # the public releases known here, and what was installed
./dgo updates choose vX.Y.Z all | later | chosen --apps <id>… [--by <who>]
                                  # follow takes it at its next cycle (`dgo follow` runs one now). Exit 4: refused
./dgo updates choice [--json]     # the choice recorded, or none
./dgo updates settings [auto=on|off] [tell=on|off] [channel=stable|preview] [--by <who>] [--json]
```

Only a DGO that follows the public main (`DGO_FOLLOW=main`, a client) can choose, and only about the newest vX.Y.Z.
`choose` refuses what follow would never read: on the line (the HP, the Dell, vps1), an rc, «later» for a patch, «chosen»
for a patch of a version that runs whole. While nobody set `auto`, a DGO with no azaria-group takes a new version by itself.

## What «installed» means

- **A release, as published**: HEAD is the release's commit. This is what a client DGO should be.
- **A release plus its own commits**: a version is never merged over them, so each moves once: a product fix upstream,
  an app of its own to its own repository, a setting to `.env`. The count is a finding, said every time.
- **Through the line**: a DGO of ours; a release's «Public-copy-of» commit is under HEAD.
- **Unknown** (none of these) and **not read** (git did not answer in time) are said as that, never as 0.

A release is told by its object, not its name: the line's own tags never count, even one that shares a public tag's name.

## Where it keeps things (`data/updates/`)

`state.json` the last check (one that fails keeps the last good answer beside its error) · `facts.json` what the door
serves · `choice.json` · `settings.json` what a person set · `history.jsonl` a line for each version that came to run
here. In git, `refs/dgo-updates/tags/<tag>` alone — fetched, or named from
the follower's own tag (`refs/follow/tags/`, read here, never written) when that is here already; HEAD, the branch and the working tree are never touched. `.env`:
`DGO_UPDATES_CHANNEL` (while none is chosen on the screen), `DGO_UPDATES_SOURCE` (a copy of the public repository). The
source's address is never printed (the git door's path names a connection), only the repository's name.
