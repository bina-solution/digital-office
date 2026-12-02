# Operating «קבצי המחשב» (the `drive-host` engine)

The computer's real folders as drives of «קבצים» (the generic `drive` app; apps/drive/ENGINES.md,
DGO-2683). Two drives, declared in this app's `app.json` (`engine.profiles`) and made at start — nobody
connects them:

- `dgo` «תיקיית DGO» — the DGO folder (this checkout), mounted at `/roots/dgo`;
- `host` «התיקייה הראשית» — the host's main directory that holds it (`DRIVE_HOST_ROOT` in `.env`, else the
  home of whoever runs compose), mounted at `/roots/host`.

Each is a vault row of protocol `drive_host` (`drive_host-dgo`, `drive_host-host`). They are listed FIRST
in «כוננים», for the office's admin only. They are never the default drive: apps and agents that name no
drive keep writing to the office's storage. No screen of its own: you never call it directly.

## The four channels

- **ui** — inside «קבצים»: «תיקיית DGO» and «התיקייה הראשית» under «כוננים» — browse, open, upload,
  new folder, rename, move, trash and restore, search by name, the disk's size.
- **cli** — `./dgo drive -p dgo ls /`, `./dgo drive -p host find <text>` (every `dgo drive` verb takes
  `-p`); `./dgo drive-host status` says whether the engine answers and lists its drives.
- **api** — `drive-engine.v1` at `http://drive-host:8972` («קבצים»'s, not yours). Agents and apps use
  «קבצים»'s routes with `connection_id=drive_host-dgo` (or `-host`): `http://drive:8975/api/fs?path=/…`.
- **flow** — none of its own: what happened is «קבצים»'s (`dgo:flow:drive`).

## Rules

- **Nothing leaves its root.** A path with `..`, or a link whose target is outside the drive, is refused.
- **Secrets are names only.** `.env`, `.env.*` (not `.env.ex`/`.env.example`), `*.pem`, `*.key`,
  `id_rsa*`, `id_ed25519*`, `.ssh/`, `*credentials*.json` and the vault's `data/connections/` are listed,
  never served, searched or pictured, and not renamed, moved or trashed from here.
- **Read-only zones.** `.git/`, `data/` and `.generated/` of the DGO folder (the live state of running
  services) are listed and read, never written into or out of — also through «התיקייה הראשית», which
  finds the DGO folder by identity; there the DGO folder, and every folder that holds it, is never
  renamed, moved or trashed (it would move the running office).
- **The trash never deletes.** An item goes to `<root>/.dgo-trash/<UTC date>/<its path>` (recorded in
  `.dgo-trash/.manifest.jsonl`, hidden from listings, shown as the drive's trash, restored from there).
  There is no «delete forever» on these drives; emptying `.dgo-trash` is a person's act on the computer.
- **Never give its door to another office.** A door with no tile is published only when `serve.services`
  names it; never name `drive-host` there — through it a linked office would browse this computer.
- An upload never overwrites: a taken name becomes «name (2)».
- An id is the path relative to the root (urlsafe base64, `p…`); a rename or a move gives a new id.
