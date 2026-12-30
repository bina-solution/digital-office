# Operating «דפדפן DGO» (the `dgo-browser` app)

The DGO's browser, rebuilt to reach a person as **HTML and not as a picture of a screen** (DGO-3042, msgs 3556 and
9232). One container, one process tree: `node` and Chromium with no display. It lives beside `browser42`, which
the agents still drive; this one has a profile of its own, so a sign-in made there is not here.

## From the shell

```bash
./dgo dgo-browser status                 # is Chromium awake, the tabs, who is looking
./dgo dgo-browser open <address>         # a tab that stays; prints its id
./dgo dgo-browser text <address|id>      # the text a person would read (an address opens and closes by itself)
./dgo dgo-browser shot <address|id> full # a picture of the page, prints the file
./dgo dgo-browser close <id> | tabs | sleep | wake
./dgo dgo-browser test                   # the rules, then the whole way on two real Chromiums
```

## A link to it

`<console>/#/m/dgo-browser/?url=<address, encoded>` opens that address for whoever presses the link: in the tab that already
shows it, or in a new one. `?tab=<id>` is a tab of his, and the screen keeps its own address on the tab it shows.

## How a page gets to a person

- `page/agent.js` runs in every page: rrweb's recorder (MIT) says the page once and then only what changes. Events go
  out over a DevTools binding, through `browser.mjs`, to the viewer's socket (or a stream, on a linked DGO).
- `static/app.js` rebuilds the page in a frame with `sandbox="allow-same-origin"` — nothing a site wrote can run in it —
  under a policy (`server.mjs` `csp`) that lets the viewer's machine ask nobody but the DGO. Pictures, fonts and styles
  come through `/r`, fetched by Chromium with its own sign-ins; only passive types are served (`rules.mjs` `passive`).
- **WebKit** (every browser on an iPhone) calls no listener in a frame where scripts are off. There the frame is allowed them,
  and a site's own stay out by three things: `clean` in `app.js`, rrweb, and the policy with a number made for each opening.
  A page can write the stream itself (its recorder lives beside the page's own code), so nothing in the stream is trusted.
  The viewer tries the last one at every opening, and shows a picture where it does not hold. `test/webkit.mjs` is the proof
  (WebKitGTK 2.54.5: 13 of 13, among them a page that forges the stream); it needs
  `webkit2gtk-driver xvfb xauth`, which the image does not carry. Not tried on an iPhone in the hand.
- **When**: at Chromium's own first paint the page goes out. A picture is asked for as it comes near the screen (`app.js`
  `hold`, `ahead`). The viewer's `window.dgo.at` says where the time went.
- Scrolling, selecting, copying, zooming and finding happen on the viewer's machine. A press goes to the element with
  the same number in the real page; typing is sent as "what changed in the field", which is one rule for a keyboard, a
  phone's suggestion, a paste and dictation.
- **Islands**: a canvas, a film that cannot be played here, or a **frame of another site** has no HTML here. The server sends pictures of that
  place alone, only while it is on the screen, and slower while nothing in it moves. A press goes to the place, and
  the keys follow when a field in it is active. The picture button shows the whole page as pixels.
- **Chromium's own sandbox**: `chromium-seccomp.json` is Docker's default profile (moby/profiles, 2026-12-29) and one rule
  more: `clone` and `unshare` for user, pid and net namespaces, and no other kind. `status` says `"sandbox": true` where it
  holds. Measured: the HP (WSL2) and vps1 (Debian 12) allow it; the Dell (Ubuntu 26.04) refuses in the host itself
  (`kernel.apparmor_restrict_unprivileged_userns=1`), and there the engine says so and goes on without it.
- **Films and sound** are not pictured and not coded again: the viewer's machine plays what the page was given. A
  player that feeds the browser pieces (MediaSource: YouTube, most news sites) is tapped in `page/media.js` and kept in
  `film.mjs` `Reel`; the viewer (`static/media.js`) asks `/m` for what it lacks. Copy-protected films, a film made in a
  worker with no other way, and a live call stay a picture without sound. How each part works, and the proof
  (`test/film.mjs`): [FILMS.md](FILMS.md).

## What it costs

A tab nobody watches is frozen after 5 s, its page is closed after `DGO_BROWSER_DISCARD_MIN` (3), and Chromium itself
exits after `DGO_BROWSER_SLEEP_MIN` (5) with nobody anywhere. The next visitor wakes it. Session cookies are kept over
that sleep in the profile (`dgo-session-cookies.json`, 0600). What it keeps is in `data/dgo-browser/`: `profile` (the
sign-ins) and `state` (the open tabs); pages it can fetch again are cached inside the container only.

## Rules

- **It acts as whoever is signed in.** Read freely; submit, buy or send only what the request names.
- Nobody comes in but the edge, the console and the link, by address (`gate.mjs`); loopback is a stranger, because the
  pages run on it. The CLI's verbs are on a unix socket (`/tmp/dgo-browser.sock`), which no page can reach.
- **Everything Chromium asks goes out through `way-out.mjs`**, which refuses an address inside the DGO after the name
  is resolved — a name, a rebinding name and a redirect alike. Never add a bypass; `DGO_BROWSER_ALLOW` is the tests'.
- **Never record a frame of another site.** rrweb's `recordCrossOriginIframes` posts that site's page to the page around
  it, which would let any page read a signed-in one (the second reader, 2026-12-29).
- What a page says over the channel is parsed and rebuilt before it goes to a viewer (`browser.mjs` `#said`): a page can
  reach the channel. A hand carries its document's number, so a letter never lands in the next page.
- A password field is masked by the recorder and its value is never sent back to a viewer. Never log an event or a hand.
- Changing `page/agent.js` or `static/app.js` changes both ends of one line: run `./dgo dgo-browser test`.
