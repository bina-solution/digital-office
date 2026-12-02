# digital-office/website/ — the source of digital-office.co.il

`site/` is the product site, exactly as the world receives it: the 72 files (12,022,253 bytes) that vps1 serves for
`digital-office.co.il`, copied read-only from `/opt/bina-sites/digital-office/site/` on 2026-11-28 (C15, v040-1015,
v040-601, DGO-1310). Before that day the site existed only there: no git, edited in place, 28 hand-made copies beside
it. This folder is now its one tracked place.

Measured when it was copied (2026-11-28, 08:4x UTC):

| compared | equal | differ |
|---|---|---|
| every file here vs vps1's served directory, sha256 | 72 | 0 |
| every file here vs the sites app's cache of it (`data/sites/state/public/digital-office`) | 72 | 0 |
| every file here vs `curl https://digital-office.co.il/<path>` | 72 | 0 |
| the home: `curl -s https://digital-office.co.il/ \| sha256sum` vs `site/index.html` | `bd170e05dfc8c70b…` both | — |

The served bytes can differ from an equal file for one reason: the sites app replaces the text of every element with
`data-da` (12 on the home) by the active value of digital-assets' `/api/bundle` while it serves
(`apps/sites/public.py` `apply_assets`, and it says how many in an `X-Assets` header). On 2026-11-28 that replaced
nothing: vps1's sites app could not reach a bundle (`digital-assets` does not resolve from `sites-staging`), so every
page went out as its file. A text that is a slot is still written twice, the slot and the file
(context/private/docs/sites-content-mapping.md); drift is judged on FILES.

## Why here

The layout rule (AGENTS.md «Layout: the directory is the layer», gate G9) decides it:

- **Not `apps/sites/`.** That app is layer 3 and serves many sites: bina-solutions.co.il has its own repository, and a
  client's site never enters this one. One site's content in the app's folder would make the app carry one site's
  data. It would also break two gates: `palette-lint.py` (G82) reads every front-end file under `apps/`, and the site's
  own stylesheet names its colours, as a public site's brand may.
- **Not `apps/digital-assets/content/`.** That is the article library, Markdown that is imported and rendered. The
  site is a served tree of finished files.
- **Not a new top-level folder** (as `docs/` became for the docs site, b8da6208b). A new top-level folder changes
  AGENTS.md's Layout, an entry file that changes only as its own item (AGENTS.md, How a session works, 5).
- **Not `platform-base/`.** G9 (`layering-lint.py`) fails a base folder that names a layer-3 app, and the site names
  every app it describes (`site/apps/*.html`).
- **`digital-office/`** is the product's own workbench and not a layer: the brand the site wears (`brand/`), the
  simulation and its tooling. The page gates already set it aside as a workbench (`menu-host-lint.py`, G107), and the
  layer gates do not read it. The product site sits with the product's brand.

Left out on purpose: everything beside `site/` on vps1 (the 28 `site.bak-*`/`site.junk-*` copies, and the
`docker-compose.yml`, `nginx/`, `README.md` and `site.meta.json` that the sites app renders from its record), and the
IndexNow key: `/<key>.txt` is answered by the app from its own state (`apps/sites/indexnow.py`), not by a file. Secrets
were checked by name (no `.env`, key, token, certificate or verification file in the tree) and by content
(`tracked-secret-lint.py`, G92).

Still elsewhere: the two tools the site was once built with, `patch_heads.py` and `build_llms.py`, live in the
MacBook's gitignored `ci-artifacts/site-v2/` (the HP has no copy). They join this folder as `tools/` when they are
next used; the served files above are the truth either way.

## Keeping it one place

```bash
python3 scripts/refactor/site-copy-lint.py          # offline: the tree is here, holds no backup or dot-file, and no
                                                    # other tracked file carries one of its pages
python3 scripts/refactor/site-copy-lint.py --live   # + vps1, read only: its served files, the app's cache, the home
```

Exit 1 names every file that differs, is only on vps1, or is only here. Until the switch below, a change to the site
is made here AND on vps1 the old way (backup outside `site/`, edit, `POST /api/sites/digital-office/sync`), and the
live check proves the two are equal again.

## The switch: vps1 serves this folder (planned, NOT applied)

Not applied on 2026-11-28: it changes production during Shabbat. Chosen way: the sites app's own seed path, from vps1's
checkout of this repository (`/root/digital-office`, which follows `dgo-stable` by itself). Not chosen: the app's
`git` content type on this repository (`runtime.py` `_sync_git` shallow-clones the WHOLE repository into `<root>/src`
and serves `src`: the office's source on the public domain), and a repository of the site's own (a subtree split of
this folder, as bina-solutions-website is): a second place to keep in step.

Before: this commit is in `dgo-stable` and in vps1's checkout, and `site-copy-lint.py --live` is green.

1. **Back up first**, on vps1, outside `site/`, one archive (issues/site-deploys-keep-a-full-copy-per-change.yaml):
   `tar -C /opt/bina-sites/digital-office -czf /opt/bina-sites/digital-office/site.bak-c15-<UTC>.tgz site`, its
   sha256 and the served manifest (`find site -type f | sort | xargs sha256sum`) kept beside it, and the site's record
   (`./dgo sites show digital-office` on vps1) saved with them.
2. **The record:** `PATCH /api/sites/digital-office` with `content.seed_from` =
   `/root/digital-office/digital-office/website/site` (today `/root/bina-devops/production/digital-office-website/site`,
   an older copy of 2026-11-11). `content.type` stays `dir`, `dir` stays `site`, `public.mode` stays `office`.
3. **Seed:** `POST /api/sites/digital-office/seed` with `{"force": true}` (`runtime.seed_content`: `rsync -a` from the
   checkout into `/opt/bina-sites/digital-office/site`).
4. **Sync:** `POST /api/sites/digital-office/sync` (the app's cache, the bytes it serves).
5. **Prove:** `site-copy-lint.py --live`: served 72 equal, cache 72 equal, the home equal. `rsync -a` deletes nothing,
   so a file removed here stays served until it is removed on vps1; the check names it («only on vps1»).

From then on a change is a commit here; after vps1 takes it, steps 3–5 deploy it (running them after each follow is
its own item). Editing `/opt/bina-sites/digital-office/site/` in place ends.

**Rollback:** `PATCH` `content.seed_from` back to its old value; move the seeded `site/` aside as
`site.junk-c15-<UTC>` (nothing is deleted); `tar -C /opt/bina-sites/digital-office -xzf site.bak-c15-<UTC>.tgz`;
`POST …/sync`; compare the served manifest with the one kept in step 1.
