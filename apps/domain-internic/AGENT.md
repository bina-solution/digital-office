# Operating `domain-internic`

The InterNIC provider of the generic `domains` app: an **external** provider app
(context/dgo/provider-apps.md). Everything that is InterNIC's lives here and nowhere else
(`portal.py` the zone writer, `browser_ops.py` the editor, `browser_session.py`, `login.py`); `domains` finds this app
by its name and calls its domain-provider.v1 ops, and holds no InterNIC code.

It runs on the HP (`apps/computers/herd.yaml`), beside the browser signed in to InterNIC; the HP gives it to vps1 and the
MacBook (`give:`), so `./dgo domain-internic …` works from any of them.

## The four channels

```bash
./dgo domain-internic status                    # signed in? credential row? which writes are the office's? registry flags
./dgo domain-internic login                     # sign in by itself (credential + the mailed code), once
./dgo domain-internic domains                   # the account's domains, each beside its REGISTRY (RDAP)
./dgo domain-internic registry [--fresh]        # the last registry round; --fresh = one now
./dgo domain-internic registrant-verified <domain> --by "<who>: <how>"   # the registrar's verification mail was clicked
./dgo domain-internic zone digital-office.co.il # one zone, off the portal's own editor
./dgo domain-internic add-record digital-office.co.il A '*.exampleu' 93.184.216.5 [--ttl 3600] [--consent "<who>: <why>"]
./dgo domain-internic add-records <domain> 'A console.x <ip>' 'A *.console.x <ip>' … [--consent "<who>: <why>"]   # all or nothing
./dgo domain-internic verified create           # has the office seen a create succeed?
./dgo domain-internic flow                      # the last 10 events, then live
```

- **ui** the tile `/a/domain-internic/` · **cli** the verbs above (`where.sh` sends them to the office that runs the
  app) · **api** `GET /ops`, the rest in `app.py` · **flow** `dgo:flow:domain-internic` (`login.*`, `record.*`,
  `registry.*`; never a secret, a code or a cookie).

## The registry beside the panel (DGO-4364)

The panel shows InterNIC's own database, not what the world resolves. `rdap.py` reads each panel domain's RDAP record at every `domains` and daily, and flags a hold,
a nameserver set that is not the panel's, and a gTLD 12+ days old with no verification evidence
(`registry.suspended|ns_mismatch|verify_due`, then `cleared`). `.il` has no RDAP: said, never flagged. It also asks
each domain's own nameservers whether they hold it, a `.il` too: `registry.no_zone`, said once, when all of them say
no: nothing on it opens (DGO-4746). Nothing here writes to the registrar: a registrant's contact changes only with the
owner's yes. The story and the evidence rules: `apps/domain-internic/REGISTRY.md`.

## How it reaches InterNIC — the access ladder, measured

`provider.json` (`ladder`): there is no official API (DGO-1478); the portal's own routes are not observed yet
(DGO-1477); the browser is what runs, every write read back. A new rung goes beside the old one until proven live.

## Signing in by itself

- The credential is the row `domain-internic-login` in חיבורים ומפתחות (`DOMAIN_INTERNIC_USER`,
  `DOMAIN_INTERNIC_PASSWORD`). The office browser mirrors it into its own password store (`dgo b42 logins sync`,
  and at every browser start); `login` picks that login. This app never holds the password (DGO-983).
- A consent is taken only inside this container (the CLI at this office's shell); any other caller's `consented_by`
  is dropped. The first create here asks for one consent again.
- When the portal asks for an e-mailed code, `login.py` reads it through the office's mail (mail.v1) from the
  mailbox named by `DOMAIN_INTERNIC_MAIL_CONNECTION`.
- ONE attempt per call. A captcha, an unknown form, a refused password or a missing code stops with its state and
  the live view (`/a/browser42/`). Never loop a login: the registrar locks the account.
- A kept `create` (the browser was away: DGO-3209) that meets a signed-out portal signs in by itself, and the form is
  sent at most once per kept write: marked on disk before it goes. A sign-in that is refused ends every write kept
  behind it, each said in the flow (DGO-4746).

## Writes and the consent

- A write the office never saw succeed is refused (`needs_verification`) unless it carries a consent: the generic
  screen's (the signed-in person) or the CLI's `--consent "<who>: <why>"` at the office's own shell. One
  consented create that the zone READ BACK, and that changed it, makes create the office's own
  (`/data/portal-verified.json`) — from then on it runs alone.
- Written by code (`ZONE_WRITERS`): `create`, `create_set` (2–12 records in one save, all or nothing; its own first
  consent) and `update` (A, AAAA, CNAME; a consent every time). `delete` is `not_scripted` and refused by name.
- **A `*` answers only for names that do not exist.** A record at `c.b.p` under `*.p` makes `b.p` exist, and `b.p`
  with everything under it stops answering (DGO-2614). `create` refuses such a record and names what it would lose;
  `create_set` writes it together with `b.p` and `*.b.p`.
- `internic_create` re-reads the zone before the save (no read, no save) and after it, and refuses a create that
  clashes with a record there.

## Traps

- The portal is behind Imperva: only a real browser gets past its challenge page.
- The panel's paths: the domain list is `/dashboard/main` (`/domains` 404s); a zone is `/zone/<id>`, reached by
  ticking the row and clicking `zone-edit` (hidden). The click may open a NEW TAB: count tabs first, close only yours.
- A zone row is identified by its FIELD NAMES, never its position: `select[name=rectype_<n>]` AND
  `input[name=specs_<n>]` (`<n>` the TYPE's index). Every other row with a type select is a TEMPLATE, and the page's
  hidden template blocks are skipped or the save dialog's count refuses (`apps/domain-internic/PORTAL.md`).
- Its tests are the `test_*.py` beside it; some need the app's image, `test_portal_js.py` Playwright.
