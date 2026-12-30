# Films and sound in «דפדפן DGO»

The detail behind the line in [AGENT.md](AGENT.md). A film is not pictured and not coded again: the viewer's machine
plays what the page was given.

- A player that feeds the browser pieces (MediaSource: YouTube, most news sites) is tapped in `page/media.js`. The
  pieces are kept by number in `film.mjs` `Reel` (40 MB a film, the start always; eight films a tab and 160 MB for all
  tabs, the longest untouched goes first), so whoever comes in the middle builds the same film; the viewer
  (`static/media.js`) asks `/m` for what comes after the last it has.
- A film with an address of its own comes through `/m` by range, with the browser's own cookies, by the one road out.
- What each player does (playing, where, how loud) is told every time it is not where it should be, and the one here
  follows it. A player that shows the browser's own buttons works both ways.
- When the page is built again here (someone else comes, a slow line) the same player is put into its new place. Where
  nothing was kept from, its place shows the picture until the film is back.
- A film or a voice note the page holds whole (`blob:`, `data:`) goes out once, only if it is played.
- In a frame of another site only this runs, never the recorder, and Runtime is not turned on there (a page can tell).
  So its way out is given again after each page there (`#open`), and what the frame said before it came waits for it.
- The page is told it can play only what the viewer's machine can too (`can`), so an iPhone is not sent a film it has no
  eyes for.
- Copy-protected films, a film made in a worker with no other way, and a live call stay a picture without sound.
- `test/film.mjs` is the proof, on Chromium and, with `WEBKIT=<MiniBrowser>`, on WebKit (which needs a sound card to
  keep time: `pulseaudio` in the test's container).
