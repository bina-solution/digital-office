# design — «עיצוב», the design of every product and app of the DGO

What it is FOR: a change to how something looks is made HERE first, on the live screen itself, and only then in the code.
Every product (הלשכה `dgo`, עזריה `azaria`) and every app that is on has a project; a project holds its screens as they
are in the product now, on a phone and on a desktop, and what was drawn for it before (simulations, brand, motion).

A design is the live screen + the list of changes over it. The screen is a real page (HTML and CSS), never a picture.
Taking the screens again from the product never loses a change: it is laid over the new screen.

## When the owner asks for a change of a screen
1. `./dgo design list` · `show <project>` — the screen's name is `<screen>/<phone|desktop>`.
2. `./dgo design find <project> <screen> "<words | .class | #id>"` — the part, and its path (`sel`).
3. Change it: `set … <sel> <css property> <value> --note "<what, in Hebrew>"`, `text`, `hide`, `html`, or `css` for several
   parts (`'*'` = every screen of the project). He sees it within seconds. A few proposals = `copy` the screen, change each.
4. Send him the link of the screen: every change prints it, and `link <project> [<screen>]` does.
5. Once he says yes: build it in the app's own code, prove it live, then `done <project> <id>…` and
   `capture <project> --screens` — the design shows the product again.
A simulation or a poster made elsewhere goes in too: `put <project> "<name>" <file>`.

## What there is
- `capture [<project>…] [--screens|--files] [--only <screen>]` — take them now (a browser, 1.3 GB; one at a time).
  By itself: what a person asked on the screen within half a minute, and every project once, 03:00–05:00.
- `changes <project> [<screen>] [--state open|sent|done|undone]`, `undo`, `redo`, `copy`, `rename`, `plan`, `flow`.
- Declared: `apps/design/projects/<id>.json` (a product: sections, screens with their steps, files), `projects/apps.json`
  (apps of other DGOs, what is skipped, old drawings), and `apps/<app>/design.json` beside an app's code for more
  screens of it: `{"screens": [{"id", "section", "name", "tile", "states": [{"id", "name", "steps": [{"click": "…"}]}]}]}`.
  Every app that is on has its main screen and its tabs with no line at all.

## Traps
- Colours are variables (`var(--accent)`), never numbers: a number does not follow the dark ground.
- The camera only reads: from its first press on, a request that is not a GET is refused. A screen that needs a write to
  show itself is not reached; declare a state that does not.
- The screens show what a manager sees, real data included: only a manager opens the app. Never send a picture of one out
  of the DGO without looking at it.
- `sent` = Azaria was asked to build it; it is not in the product until `done`.
- A change whose part is gone from today's screen is shown as lost («החלק לא נמצא») and is laid on nothing.
