# knesset-cloud — «רשת ענן הכנסת» (KNST-14)

The network «ענן הכנסת» (knesset.cloud), served by the office: the voices of Israel — news, politics, journalists,
economy, music, podcasts, Torah, entertainment, nature, science & technology, sport — each as an account, every post
taken from its public source and linked to it. Project KNST in Plane; the owner's words on KNST-1, KNST-12, KNST-14.

## Closed, for now
- The router is `auth: sso`: only people the office signs in see it. An invitee gets a one-time sign-in link from
  `./dgo forward-auth invite <user> <email> <name>` (never `enter-link`: that signs in as the office's agent) — but
  `invite` puts the person in `people`, which opens every non-admin app of the office: on an office with business
  apps, decide the audience first (KNST-16). Every answer says `noindex` (header, meta, robots.txt).
- It stays closed until the legal review (KNST-15) clears it. Do not open it to the internet before that.

## What an account is (the legal guidance, KNST-15 reports A, B, C)
- A **source card**, built from official feeds only: YouTube's RSS, podcast RSS, site RSS, and Telegram's public
  preview (t.me/s — it has no feed; the legal review decides on it). Never a scraped web page, never a signed-in
  account, never the article itself, never a copy of a comment.
- What is kept per post: YouTube — title, date, the feed's description, views (plays through YouTube's own embed);
  Telegram — id, date, kind, link and first line only (the page shows the post, and its discussion on the post's
  page, through Telegram's official widgets); podcasts — the original audio URL and a short summary (a feed with
  `itunes:block` is skipped); sites — headline, the feed's own summary, link. Media are never copied.
- A profile says only what its sources say: their own description, their subscriber counts **with the source named**
  («N מנויים בטלגרם»). Nothing the research wrote about a person (the seed's `bio`, `popularity` are never shown), no
  rank, no auto-written line about anyone. No ✓ until an owner claims. Every page says «ענן הכנסת הוא פרויקט פרטי
  ואינו קשור לכנסת ישראל». A shared link previews the brand only.
- Each profile offers «זה אתה? קח בעלות» (POST /api/claims → `claims.jsonl`) and «זה אני — הסר את הפרופיל» (POST
  /api/removals → `removals.jsonl`, one line per removal with the account's SOURCES as `keys` — never its id, which
  is built from the rank). The API hides it at once, the page is rebuilt without it within seconds, and it is never
  collected again. With it goes what IS it: an account all of whose sources are inside that removal, or of the same
  name sharing a source (one outlet in two halls); an account that merely shares a source (two people of one podcast)
  stays, without that source. Read both files; never answer a claim by yourself. To bring a removed profile back:
  delete its line, on its owner's word only. A line that does not parse stops every collect and build (fails closed).
- Per account, in the store: `accounts/<id>/profile.json`, `posts.json`.

## Operating it
- `./dgo knesset-cloud status` — the last refresh, counts, errors.  `./dgo knesset-cloud refresh` — refresh now.
- A refresh every 6 h (KNESSET_CLOUD_REFRESH_HOURS) re-reads every feed (metadata is never older than a day).
- The accounts are `seed/profiles.json` (hall, rank, name, sources). Adding or removing a voice = editing that file,
  and the next refresh takes it (the code and the seed are mounted, there is no image to rebuild). Only public
  figures and public channels. A source that fails is reported per account in `data.json` (`errors`), never fatal.
- YouTube profiles have no bio or subscriber count: those come only from the channel page (not read) or the YouTube
  Data API, which needs a key the office does not have.
- Its floor in Sky City is `kc/floor.py`: the control room, and a room to a kind of content. It names halls and outlets
  only, never a person, and an outlet that was removed is gone from it with the next ask.

## Search: one question, for people and agents (DGO-4471)
- `./dgo knesset-cloud search <words> [-n 10] [--web] [--json]` — over the network's posts, «זרימת חדשות» and the music;
  with fewer than 5 answers of its own it asks `web-search` too, keeps what came, and notes the subject in `wanted`,
  asked again on later refreshes. It reads its sources again behind an answer when their time has come; `--status`.
- Public matter only. The office's own files and documents are the `search` app's. An account removed from the site goes
  from here within ten minutes, and the web does not bring its posts back. What is asked may reach outside engines.

## Music: «which song is this?», answered fast (DGO-4471)
- `./dgo knesset-cloud play הנני זושא` — start it on the owner's phone by its id. It takes his screen and makes a sound:
  only when he asked for that song now, never to test or to measure.
- `./dgo knesset-cloud music find <words>` — the id: from memory, the index, then YouTube Music's live search, which
  knows a song by its words too. A sure answer is learned (`music forget <words>`). «לא בטוח»: say so first.
- Names, lengths and ids only: no media, lyrics or covers. `music map` (thousands of pages) is the Dell's work.
- **Private, unlike the site**: what was asked, and the owner's listening (`music history <Takeout zip>`), are in
  `data/knesset-cloud/{music,search}`, which the site's container does not mount: never serve them or copy a line to
  the site. Between offices only `music give|take`, the public map.

## Its domain
`KNESSET_CLOUD_BASE_URL` in the serving office's `.env` names the host (knesset.cloud on the public office). The DNS
of knesset.cloud is at InterNIC (ns1/ns2.sitesdepot.com), written by `domain-internic` on the HP.
