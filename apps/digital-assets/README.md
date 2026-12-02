# digital-assets («זהות») + social-list (רשתות חברתיות)

**«זהות» is the one place an office defines its business** (DGO-2048, the owner: «המקום היחיד שבו
מגדירים את המשתנים העיקריים של העסק»): the names, the legal details, the contact details, the marks,
the colours, who signs, the bank, the texts, content and media. The id stays `digital-assets` (the
host, the volume, the SSO slug and the link address on every office); only its name changed.

## The identity contract — `GET /api/brand` (brand.v1)

`brand_fields.py` lists every field and the slot it comes from: `name`, `name_en`, `legal_name`,
`short_name`, `slug`, `domain`, `entity_type`, `business_number`, `signatory`, `signatory_title`,
`address`, `phone`, `whatsapp`, `email`, `website`, `tagline`, `description`, `description_long`,
`logo`, `logo_square`, `logo_mono`, `logo_reversed`, `favicon`, `color`, `color_secondary`, `color_neutral`,
`bank_name`, `bank_branch`, `bank_account`. The answer is `{brand: {field: text | {url, png, mime}},
missing: [fields with no active value], updated_at}`. Every office has these slots: the ones its
blueprint did not create are created at start (definitions only). The blueprint generator takes its
`brand` targets from the same table.

Who reads it: the ledger's documents (apitools `entities.get_business`, through `BRAND_URL`: every field
«זהות» holds wins, the row keeps a mirror, the colour becomes the house's tone family), the websites (`sites`,
the bundle) and the networks (the plan). Still to follow (DGO-2029, its lane's files): «המסמכים שלי»'s form
showing the details read-only, and esign's key name and signer pages.
`python3 apps/digital-assets/tests/test_brand.py` (in the app's image).

## The digital front

The business's whole digital front — everything it shows the world — organised once and pushed
everywhere. Two apps, one job each:

| app | owns | speaks to |
|---|---|---|
| `digital-assets` | the **slots** (identity / content / media), every **version** of every asset, the **active** choice, the **channels** the business appears on, the ledger of what was **delivered** where | `social` (social-list), `sites`, and the office's own products through `GET /api/brand` |
| `social-list` | the **accounts** on social networks (vault instances) and ONE abstract API over them, `social.v1` | each network — through the office **browser** (browser42, the default on every network) or its official **API** |

Neither holds a credential: accounts are instances in the credential plane (`connections`), exactly
like drive, mail, domains and computers.

## The model

```
blueprint ──creates──► slots ──hold──► versions ──one is──► ACTIVE ──plan──► per channel:
 (research)            identity.logo.square                              push     automated, read back
                       identity.description.short
                       content.app-store.listing                          manual   tracked, done by hand
                       media.launch-day.launch-film  (a "set")            live     products read /api/brand
                                                                          skip     + the reason
```

* **Slot** — a named, typed place for one asset, with constraints (sizes, lengths, formats), a brief,
  and **targets** (`{channel, field?}`): where it shows up, and which profile field it feeds.
* **Version** — an asset: uploaded, made by the office agent (עזריה), imported, or typed. Never lost.
* **Active** — the version that IS the business now. Changing it is the one act that propagates.
* **Channel** — a place the business appears. The owner's eight are always present (YouTube,
  GitHub, website, Facebook, Instagram, X, Discord, WhatsApp); blueprints add listings (Google
  Business Profile, Wolt, B144…) and print surfaces (signage, invoices).
* **Plan → publication** — for every target: what will happen and why, then one delivery row per
  channel, watched until it ends. `ok` means the network READ BACK the new value.
* A **more specific slot wins**: `identity.profile.x.bio` covers X's bio, so
  `identity.description.short` skips X while the specific one is set.

## The user stories, and how each one runs

1. **"Add a logo, make it the active one, and it changes on all my accounts, website and products."**
   Slot drawer → add version → *make active* → the plan (Facebook avatar, X avatar: automatic through
   the office browser · Google profile: manual, opt-in · products: live) → *publish*. Each
   network gets its own rendition (social-list cuts 400×400 for X, 1640×624 for a Facebook cover…;
   an SVG master is rendered to PNG). Verified end to end on the test network, read back.
2. **"Update the slug, the description, the name — same thing."** Same flow for text slots; a
   Hebrew and an English name are separate slots, and each channel says which language it speaks.
3. **"עזריה creates media → it shows up in the right gallery → posted by a click or by the agent."**
   `POST /api/media {slot, …}` (the agent's brief, AGENT.md, is loaded into every session when the
   app is enabled) → the unit's gallery → `POST /api/posts` or the *post* button → per channel:
   an office-browser post (or an API post where the account is connected by API).
4. **"Every text and image on the website is a slot, editable here."** The site marks them with
   `data-da="<slot key>"` (+ `-src`, `-href`, `-content`, `-alt`) — `site_kit.py` scans a page
   (mapped vs still hand-written), and applies the active values (`GET /api/bundle`) in a build
   step or through `sites`. Scanning the owner's live site today: 0 mapped, 112 to map.
5. **"Ready media blueprints — startup-tail, business-basic, basic-restaurant."** Applying one creates
   every slot; `startup-tail` dates its 59 media units from the launch day (D0).

## Blueprints and where they come from

`blueprints/*.yaml` are GENERATED by `research/build_blueprints.py` from the research appendices —
change the research (or the three small tables in the generator), regenerate, never hand-edit.

| blueprint | slots | from |
|---|---|---|
| `business-basic` | 109 slots + 20 Israeli-calendar units (holidays by Hebrew date, accessibility statement, tax-invoice header…) | `research/business-types.md` |
| `basic-restaurant` (extends basic) | +71 slots + 21 units: menus, kashrut certificate (yearly), business license, signage, Wolt/10bis/Tabit… | `research/business-types.md` |
| `startup-tail` (extends basic) | +22 startup slots + 14 phases / 59 media units, from stealth to transitions | `research/startup-patterns.md` + `umbrel.md`, `n8n.md`, `notion.md` |

The research (six scans, 2026-09-29): umbrelOS, n8n and Notion in depth (every channel, 78–88-row
timelines, 15–19 repeatable units each, the reveal sequence with day gaps); ten more product
startups for the general skeleton (Supabase, Linear, Raycast, Arc/Dia, PostHog, Cal.com, Home
Assistant, Tailscale, Plausible, Vercel); Israeli business and restaurant requirements; and every
network's profile/post specs, API coverage and terms of service (`../social-list/research/`).

### The content library (2026-10-20, DGO-819)

`blueprints/content-library.yaml` is hand-written, like the two website blueprints: DGO's SEO content
as an editorial plan — 81 items (the release news, the 35 flagship articles, tutorials, Israel guides,
comparisons and the recurring reports), each tied to its work item by `refs`. Applying it makes one
richtext slot per item and language, `content.<type>.<slug>.<lang>` (type: article, tutorial, post,
news, report). A body that has been written lives beside the blueprints,
`blueprints/content/<type>/<slug>.<lang>.md` (YAML front matter: title, excerpt, seo_title,
seo_description, tags, faq, sources… — then markdown), and applying adds it as a **draft version**:
once per content of the file (`meta.file_sha`), an edited file becomes a new draft beside the old,
and nothing is ever made active — publishing stays the owner's choice. The voice and the checklist
are `context/dgo/seo/style-guide.md`; every fact about DGO is `context/dgo/seo/facts.yaml`. Rendering a
body on the websites is DGO-685's next step (the site kit escapes text today).
`python3 apps/digital-assets/tests/test_library.py`.

## Implementation kinds (social-list)

| kind | when | what the owner does |
|---|---|---|
| `browser` | **the default, on every network** — Facebook, Instagram, X, YouTube, GitHub, Discord, WhatsApp Web — through browser42, the office's own browser | logs in ONCE in the office browser's live view; watches the first run of each write script |
| `api` | an alternative where the network has an API for the op (GitHub, Discord bot, Facebook Page, Instagram posts, X, YouTube, WhatsApp Cloud profile) | pastes a token once; verified before it is stored |

There is no "prepare and let the owner click" kind: an op without a browser script answers `no` with
the reason until its script is written. The terms of X, Discord and WhatsApp forbid automating their
sites — shown next to the network as information; the office acts at a person's pace, only on actions
the owner started.

A browser write whose script has not been watched once refuses with `needs_verification`; a login or
2FA screen stops everything with `needs_human_login`; nothing retries a challenge.

## State of the work (2026-09-29)

Verified locally, end to end (both apps running, fake vault, test network): blueprint apply,
logo/name/description propagation with read-back, per-network renditions, agent media → gallery →
post, the plan's per-channel reasons, the site kit (tests), and every screen in the browser.
**Not yet done:** deployment to the office engine (it was overloaded during this session — see the
issue), the office-browser self-test through real browser42, a watched first run of the Facebook
scripts, the `sites` write path for `data-da` (the site kit is ready; `sites` needs two endpoints),
the console reading the brand, and Hebrew translations of the English research notes (shown
collapsed today).

```bash
python3 apps/digital-assets/tests/test_site_kit.py          # the site contract
python3 apps/digital-assets/research/build_blueprints.py    # research → blueprints
```
