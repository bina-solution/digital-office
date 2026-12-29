# product — «מוצרים», every product of the organization and everything there is to manage in it

What it is FOR: the one place a product is managed — the DGO's own («הלשכה הדיגיטלית») and Azaria («עזריה») today.
Each product has sections — בסיס (base), תמחור (pricing), מיתוג (brand), דמות (character), דפים (pages), פוסטרים
ומדיה (posters), סרטונים (films), תוכן והשקה (content) — and any section a product needs, with no code. Each section
holds items: a line of text, a file (a path in the repo or the drive), a link, or a work item (a Plane ref), each with
a state: חי `live` · טיוטה `draft` · מתוכנן `plan` · חסר `missing` (a person has to act).
**Look here FIRST** for «מה יש לנו במיתוג של עזריה», «מה חסר בתמחור», «איפה הסמליל» — and add what is made there:
a poster, a page, a film or a decision belongs in its product's section, as a pointer to where it lives.
A product holds its OWN brand (its «מיתוג» section); «זהות» (digital-assets) is the business's identity (Bina), and the
organization's name on the screen is read from it.

## How to drive it
- `./dgo product list` — the products, each with how many sections are full and its live/draft/plan/missing counts.
- `./dgo product show azaria [character]` — every item of a product (or one section), with its id and state.
- `./dgo product item add azaria posters "חבילת סטיקרים לוואטסאפ" --item BS-69 --state plan` — `--file <path>`,
  `--link <url>`, `--item <REF>`, or nothing for a line of text.
- `./dgo product item state dgo pricing מסלולים live` — by the item's id or words of its text that name one item.
- `./dgo product section add dgo "אריזה" [--what "…"]`; a declared kind by its name or `--kind character`.
- `./dgo product add kolnoa "קולנוע" --line "…"` — a new product, with its «בסיס» section.
- `./dgo product flow` — what changed, live; `--json` on every verb.

## Where things are kept
- The declarations: `apps/product/products/<id>.json` (a product) and `products/sections.json` (the kinds, and where
  a work item opens). A product that is part of the line is declared there and committed.
- What a person adds or changes is kept on the app's store (`data/product/state/catalog.json`) and laid over the
  declarations: a change survives updates; a declared item's text changed in git leaves its old state change as an
  orphan (counted in `list`), never moved to another item.
- Files stay where they live (the repo, the drive under «/מוצרים/<product>/<section>/»); work stays in Plane items.
  An item is a pointer, not a copy.

## Traps
- A change is an admin's or the CLI's; a person who is not an admin reads every product and changes nothing.
- An item's id of a declared item is a hash of its text: `show` gives it. Words that match two items are refused,
  with both ids.
- The organization's name blank on the screen means «זהות» did not answer — not that the business has no name.
- «חיפוש» finds the items (search.json) only while PRODUCT_API_TOKEN is set in `.env` (env-secrets mints it).
