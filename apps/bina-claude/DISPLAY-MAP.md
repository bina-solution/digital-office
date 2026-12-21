# The Claude Desktop window, part by part, and the office's hand on each (DGO-2869)

The owner, msg 3189 (2026-12-04, with a photo of a lane's brief resting unsent on the New page): «נראה שעדיין יש
עבודה בכל הנוגע לשליטה מלאה בקלוד דסקטופ אתה חייב למפות הכל ולבנות את זה בצורה הכי דינמית ולהוכיח עם סרטון של
שליטה מלאה בכל הרכיבי תצוגה שלהם ולעבור על זה בצורה ביקורתית עד שמושלם».

This is that map. Every row was measured by [`desktop/drive`](desktop/drive)'s eyes, never written from memory: on
the HP's own window (1216×754, claude-desktop 4.4212.0, signed in as the Exampleu account) on 2026-12-04, and the film
on the Dell's, the herd's heavy computer (1024×768, claude-desktop **6.28899.6**, its own account), on 2026-12-05. The
HP's shape library named 22 kinds of icon on the newer app unchanged; what it drew differently was learned from its
own screen. The composer's menus in depth (models, efforts, modes, files) are in [COMPOSER-MAP.md](COMPOSER-MAP.md).

## The door: what the owner sees, read and acted on

The app has no API for its screen, and while it runs its view opens no accessibility tree and no debugging port to a
program. Measured: the accessibility bus's `IsEnabled`/`ScreenReaderEnabled` set at runtime register nothing (both put
back to false); `--remote-debugging-port` works only from the app's start, which ends every running turn, and the app
lists it among its «dangerous switches», turning Claude in Chrome's pairing off for that launch (on 4.4212.0 it refuses
to start at all with one; every door a program could use is in [REVERSE-MAP.md](REVERSE-MAP.md)). So the driver reads
the window the way the owner does:

| Step | How | Cost on the HP |
|---|---|---|
| the window | the window manager's list (`_NET_CLIENT_LIST`), class `com.anthropic.claude`, role `browser-window`, title «Claude» first | ms |
| its pixels | `xwd -root`, cropped to the window (a menu the app draws as its own window is in it) | 0.1 s |
| its parts | its own 1-px lines: the sidebar's column, the panel's column, the header's rule, the composer's box | 0.5 s |
| its words | tesseract, Hebrew + English, at 2×, one thread; only the parts whose pixels changed since the last look | 1–4 s |
| its icons | ink no word explains, in icon-sized shapes, named by a 46-shape library measured here (`GLYPHS`) | 0.3 s |
| its state | the app's own words and icons, each read only in the part where it shows (STATES) | — |

Every act looks before and after and answers what appeared and what went; every look keeps a shot
(`/config/.bina-claude-eyes/`, the newest 60).

```
./dgo bina-claude screen look [--json]                       the page, its state, every word and icon, by part
./dgo bina-claude screen click "<words or icon>" [--in <part>] [--nth N]
./dgo bina-claude screen double|right|hover|scroll-up|scroll-down "<…>" [--in <part>] [--by N]
./dgo bina-claude screen key <keys…>                         e.g. ctrl+shift+m, Escape, ctrl+a BackSpace
echo "<text>" | ./dgo bina-claude screen write               into the focused field, through the clipboard, unsent
./dgo bina-claude screen wait "<words>" [--gone] [--for S]
./dgo bina-claude screen glyphs                              the shapes with no name yet (to learn one)
```

The same verbs are `drive look|click|…` inside the desktop container. A press holds the driver's lock, as every
`new`/`send` does; a look takes none.

### What the hand never does by itself (`--force` asks for it)

| Refused | Why |
|---|---|
| icon `close`, icon `minimize` | the app's window goes, and with it every running turn's screen |
| icon `stop` (composer, or a background task in the panel) | stops a running turn |
| Esc while the page shows a running turn (`turn-running`) | Esc stops it |
| Return, Enter | sends what the composer holds: `drive new`/`send` do that, with their read-back |
| Ctrl+Q, Alt+F4, Ctrl+W | quit or close the app |
| «Update available», «Restart», «Quit» | the app restarts: every running turn ends |
| «Delete», «Archive», «Sign out», «Log out» | not taken back by a later act |

Not pressed in the walk on purpose, and why: «What's new» (opens a page outside the app), the **Worktree** box (it
changes where every lane's next session starts), the panel's **Remote Control** switch (it is the session's own).

## The parts and their elements (the HP's window)

| Part | Where it is found | Elements read today (words · `icons`) |
|---|---|---|
| sidebar | left of the full-height line (x 419) | `menu` `sidebar` `back` `forward` `chat` `code` · New · `search` Search · `projects` Projects Beta · `artifacts` Artifacts · `scheduled` Scheduled · `on-call` On-call · `customize` Customize · `more` More · «MyDGO · /home/owner» `chevron-down` · the sessions (titles; `dot` blue = unread, grey = read; `warning` = a session that waits; `more` on the row under the pointer) · Update available `arrow-right` · the account «person16@example.com · דוגמה» `chevron-down` |
| header | above the main column's rule (y 44), to the window's right edge | New page: «New session» · What's new · `terminal` `browser` `folder`. Session page: its title `chevron-down` · `tasks` `terminal` `diff` `browser` `folder` `more` · `share` Share. Both: `minimize` `maximize` `close` |
| main | between the header, the panel and the composer | New page: the folder card «MyDGO ✓» `folder` `check` · Choose environment `chevron-down` · «Turn on Worktree — Session running here» · «Continue uncommitted work — N files» · «Waiting <a session>» · the caution banner. Session page: the transcript (`chevron-right` on each folded step) |
| panel | right of the second full-height line (x 896), session pages only | Environment · `computer` This computer Save · `folder` MyDGO · /home/owner · `branch` hp-dgo · `remote` Remote Control `toggle` (blue = on) · Context `chevron-right` N% · Connectors `chevron-right` N connected · Changes `diff` +N −N Commit changes · Background tasks (each with `stop`) · Outputs |
| composer | the main column's last box, from its top line down | `add` · the box (hint «Describe a task or ask a question» / «Type / for commands» / «Ctrl+Enter to queue») · `send` (only with text) · `stop` (only in a turn) · `mic` · the footer: New page `computer` This computer `chevron-down` · `folder` MyDGO `chevron-down` · Worktree; both: «Opus 5.5 Extra» · «Bypass permissions» · `context` ring (its tone: the share of the window used) |

## States

| State | The app's words or icon | Read in | Seen on 2026-12-04 |
|---|---|---|---|
| `new-page` | «Describe a task or ask a question» | composer | yes |
| `caution` | «Use caution before running this prompt … Only part of the prompt fits in the box» | main, New page only | yes (a `?q=` link's prompt) |
| `turn-running` | icon `stop`, or the hint «… to queue» | composer | yes |
| `session-waiting` | «Waiting <a session's title>» card | main, New page only | yes |
| `usage-limit` | «Approaching 5-hour limit · Resets at 7:10 PM · Keep working ✕», then «Over 90% of your 5-hour limit used» | the strip just above the composer | yes (from 17:52 IL) |
| `update` | «Update available →» | sidebar | yes |
| `waiting-stream`, `couldnt-start`, `permission` («Allow once») | the app's words | composer and the strip above it | not today: named from the owner's earlier reports, unproven |
| `trust`, `crash`, `signed-out` | «Trust this workspace», «Claude keeps crashing», «Continue with Google» | anywhere | not today |
| `reverify` | «Sign in again to verify your device · Not now · Sign in» | anywhere | yes, on the Dell (2026-12-05 10:31 IL) |
| `disconnected` | «Your computer is no longer connected to this session · New session», in the composer's place | composer and the strip above it | yes, on the Dell |

A transcript that quotes any of these words is not a state: each is read only in its own part (this session's own
transcript quoted «Use caution…» and «Ctrl+Enter to queue» while it worked).

The page kinds: `new` (the header's «New session», or the composer's hint), `chat` (the `chat` switch: its sidebar's
«Meetings», which Code's has not — its greeting hint is grey, and OCR loses grey hints), and `session` (the header's
first words are its title).

## What the walks taught (the critical pass)

- **A badge is not part of its icon.** From Chat, the `code` switch wears an orange unread badge at its corner; read
  as one shape with it, it matched nothing, and the first walk ran nine steps in Chat. A coloured part never joins a
  dark one now.
- **A pressed icon is another look.** `diff` with its pane shown, `code` seen from Chat: each is a row of its own in
  the library (48 rows; two names still differ by 27 cells at least, so no shape is near two names).
- **The window is shared.** Other sessions' sends move it between steps: the walk checks the page before each step
  (the app's own log) and comes back, and holds the driver's lock one step at a time with a gap after it — held for a
  whole segment, it starved the office's own sends.
- **A leftover is the walker's to close.** A walk cut in the middle left the search dialog over the owner's screen;
  each segment starts with Esc now (allowed: no turn runs on the New page).
- **The Dell's newer app hides its session from a program.** No process of claude-desktop 6.28899.6 shows
  `DBUS_SESSION_BUS_ADDRESS` with `GNOME_KEYRING_CONTROL`, so the driver refuses to hand it a `claude://` link (a link
  without them signs the app out, DGO-1684). The film moves between pages as a person does instead: «New» in the
  sidebar, a session's own row. A `drive new`/`send` of this driver on that version refuses the same way.

## The unsent prompt of msg 3189: what it was, and what changed

- **The photo**: the New page holding lane-2's brief (token `lane-fda4c8fda88a`) under «Use caution…», unsent. The
  session that started at 13:21Z carries another token (`lane-d15cd3dcd94c`): the photo is an earlier, refused start.
- **«the Claude window is not on the display»** (13:07:44Z, 13:10:54Z, each 12 s after a link): `xdotool search
  --name '^Claude$'` answered NOTHING for 0.3 s while the window stayed mapped and named «Claude» (sampled every
  0.1 s) — the search walks every window and dies on the hand-off instance's short-lived ones. Now: the window
  manager's own list, by class and role.
- **«the composer the link filled did not give the text back»** (six starts, 12:30–13:06Z): a link fills the box
  without focusing it, and with the focus outside, Ctrl+A copies the whole page (measured: a Delete then removed
  nothing). Now the link path clicks into the box between the two halves of its patience, and the refusal says what
  the copy gave (never the words: they may be someone's draft).
- **the text that rested**: every refusal after a link left the driver's own text in the box for whoever looked. Now
  `take_back` clears it when the box gives back exactly that text — a draft of anyone else's never equals it.

## The walk (the video's steps, measured)

Each step of the film is a `drive` verb on the Dell's window (2026-12-05 10:23–10:35 IL, 74 steps, 11½ minutes; the
film plays it twice as fast). Its answer — what it found, where, and what the window showed after — is the step's row,
copied from the film's own log (`tour.jsonl`). The words «appeared» are every new word in the window, the other
sessions' included: the sidebar of a working office moves.

What did not go as written, and why (the film's captions say the same):
- 29–30 «folder»: the Dell's New page has no Files button while no folder is chosen — not on the window, not pressed.
- 50–51: refused by design (`close`, «Update available»).
- 53 → 54: opening the session brought «Sign in again to verify your device» (now the state `reverify`); the next Esc
  is its «Not now». «Sign in» is guarded: the sign-in is the owner's, from the desktop tile.
- 68 «Opus»: not there to find. The session could not reach its computer, and the composer, chip and all, gave way
  to «Your computer is no longer connected to this session · New session» (the film shows the chip at 4:06, before
  the card replaced it). The driver's «not on the window» was right; the card is the state `disconnected` now.
- 70–71: the walk's own pick of rows took the account row, and «…» opened the sidebar's More (Scheduled · Edit
  sidebar), not the row's menu.

| # | step | found as | part | the act | what the window showed after (measured) |
|---|---|---|---|---|---|
| 1 | go to New | words «New» | sidebar | `click` | the window changed nothing in words |
| 2 | clean start | — | — | `key Escape` | the window changed nothing in words |
| 3 | look: the New page | — | — | `look` | read: new page «New session», 30 words, 24 icons, states new-page, update |
| 4 | click This computer | words «G This computer» | composer | `click` | appeared: «0 running» · «Add SSH connection...» · «Chooses based on repository» · «Claude DGO» · «Cloud» |
| 5 | Esc closes it | — | — | `key Escape` | appeared: «Choose environment» · «[Describe a task or ask a question» · «בם Choose a folder to work in‏» |
| 6 | click Choose a folder | words «בם Choose a folder to work in‏» | main | `click` | appeared: «Claude.» · «Describe a task or ask a question» · «Not now» · «Restart Claude» · «Set the akadmins mail to solomonb» |
| 7 | Esc closes it | — | — | `key Escape` | appeared: «Choose a folder to work in» · «Choose environment» · «Set the akadmins mail to solomonbo» · «Exampleu: Azaria answers in פיתוח'‎ 1227» · «[Describe a task or ask a question» |
| 8 | click Choose environment | words «Choose environment» | main | `click` | appeared: «0 running» · «Chooses based on repository» · «Claude DGO» · «Cloud» · «Default» |
| 9 | Esc closes it | — | — | `key Escape` | appeared: «Start from scratch» · «[Describe a task or ask a question» · «computer» · «בם Choose a folder to work in‏» |
| 10 | click Opus | words «Opus 5.5 Extra» | composer | `click` | appeared: «Buy credits» · «Effort» · «Enable fast mode» · «Extra» · «Fable 5.2» |
| 11 | hover Effort | words «Effort» | main | `hover` | appeared: «(5 Start from scratch» · «3.5* or more usage» · «High» · «Higher effort means more thorough» · «Low» |
| 12 | Esc closes it | — | — | `key Escape` | appeared: «Start from scratch» · «[Describe a task or ask a question» · «בם Choose a folder to work in‏» |
| 13 | Esc again | — | — | `key Escape` | the window changed nothing in words |
| 14 | click Auto | words «Auto» | composer | `click` | appeared: «Accept edits» · «Always ask before making changes» · «Automatically accept all file edits» · «Bypass permissions» · «Claude can modify or delete files» |
| 15 | Esc closes it | — | — | `key Escape` | the window changed nothing in words |
| 16 | click add | icon `add` | composer | `click` | appeared: «Add files or photos» · «Auto» · «Plugins» · «[4] Slash commands» · «ctri+U» |
| 17 | Esc closes it | — | — | `key Escape` | appeared: «מה קורה an?‏ ההתקדמות כלכך א» |
| 18 | click the box | words «Describe a task or ask a question» | composer | `click` | the window changed nothing in words |
| 19 | write Hebrew | — | — | `write` | appeared: «send» · «שלום -- בדיקה של ,DGO-2869‏ לא נשלר/» |
| 20 | look: send arrow | — | — | `look` | read: new page «New session», 30 words, 26 icons, states update |
| 21 | select all | — | — | `key ctrl+a` | appeared: «שלום — בדיקה של ,DGO-2869‏ לא נשלרן» |
| 22 | erase | — | — | `key BackSpace` | appeared: «[Describe a task or ask a question» |
| 23 | go to New | words «New» | sidebar | `click` | appeared: «Exampleu: Azaria answers in פיתוח'‎» · «מה קורה למה ההתקדמות כלכך א» |
| 24 | clean start | — | — | `key Escape` | the window changed nothing in words |
| 25 | click terminal | icon `terminal` | header | `click` | appeared: «Exampleu: Azaria answers in פיתוח'‎ 1227» · «מה קורה an?‏ ההתקדמות כלכך א» |
| 26 | click terminal again | icon `terminal` | header | `click` | appeared: «בם Choose a folder to work in‏» |
| 27 | click browser | icon `browser` | header | `click` | appeared: «Browse the web» · «Describe a task or ask» · «G This comp...» · «New tab» · «Start fro...» |
| 28 | click browser again | icon `browser` | header | `click` | appeared: «Describe a task or ask a question» · «G This computer» · «Start from scratch» |
| 29 | click folder | — | header | `click` | **not-found**: «folder» is not on the window (header); nothing was pressed |
| 30 | click folder again | — | header | `click` | **not-found**: «folder» is not on the window (header); nothing was pressed |
| 31 | hover What's new | words «What's new» | header | `hover` | appeared: «Describe a task or ask a question» |
| 32 | click chat | icon `chat` | sidebar | `click` | appeared: «Describe a task or ask a question» · «Exampleu: Azaria answers in פיתוח'‎» · «מה קורה למה ההתקדמות כלכך א» |
| 33 | look: Chat | — | — | `look` | read: chat page «», 26 words, 18 icons, states update |
| 34 | click code | icon `code` | sidebar | `click` | appeared: «Avoiding tollways in Waze» · «How can I help you today?» |
| 35 | click Search | icon `search` | sidebar | `click` | appeared: «All» · «Close» · «Code» · «Compose» · «Esc» |
| 36 | write a search | — | — | `write` | appeared: «Telegram group bot commands menu» |
| 37 | Esc | — | — | `key Escape` | appeared: «5 Plugins» · «Auto» · «Beta» · «CT) Example shop < Ultra» · «Choose environment» |
| 38 | click Projects | icon `projects` | sidebar | `click` | appeared: «Projects» · «נראה שיש פקק ממש גדול בקבוצו» |
| 39 | click Artifacts | icon `artifacts` | sidebar | `click` | the window changed nothing in words |
| 40 | click Plugins | words «5 Plugins» | sidebar | `click` | appeared: «Plugins» · «Set the akadmins mail to solomonbo!» · «more» · «נראה שיש פקק ממש גדול בקבוצר» |
| 41 | click New | words «New» | sidebar | `click` | appeared: «Set the akadmins mail to solomonbo» |
| 42 | click sidebar icon | icon `sidebar` | sidebar | `click` | the window changed nothing in words |
| 43 | click sidebar icon again | icon `sidebar` | header | `click` | appeared: «5 Plugins» · «Artifacts» · «Beta» · «CT) Example shop < Ultra» · «More» |
| 44 | click menu | icon `menu` | sidebar | `click` | appeared: «Edit» · «File» · «Help» · «View» · «jeta» |
| 45 | Esc | — | — | `key Escape` | appeared: «5 Plugins» · «Artifacts» · «Beta» · «New» · «Oo Projects» |
| 46 | click account | words «CT) Example shop < Ultra» | sidebar | `click` | appeared: «(ז] Example shop - Ultra‏» · «Ce Get apps and extensions» · «Help» · «Language» · «Log out» |
| 47 | Esc | — | — | `key Escape` | appeared: «Placement: org apps to the HP (Azari:» · «Set the akadmins mail to solomonbo» · «Example shop - ultra» · «Update available» · «Exampleu: Azaria answers in פיתוח'‎» |
| 48 | scroll sessions down | words «נראה שיש פקק ממש גדול בקבוצר» | sidebar | `scroll-down` | appeared: «BINA Solutions site publish» · «DGO-1382: restore digital-office hom» · «DGO-1886 transcriptions in מקביל'‎ כל» · «DGO-1924 Examplex office on their own 5» · «MyDGO» |
| 49 | scroll sessions up | words «אוקי מה המצב מבחינת פגישות» | sidebar | `scroll-up` | appeared: «5 Plugins» · «Artifacts» · «Beta» · «More» · «New» |
| 50 | guard: close | icon `close` | header | `click` | **danger**: «close» closes the app's window; nothing was pressed (--force asks for it) |
| 51 | guard: update | words «Update available» | sidebar | `click` | **danger**: «Update available» installs the app's update and restarts it: every running turn ends; nothing was pressed |
| 52 | go to New | words «New» | sidebar | `click` | appeared: «CT) Example shop < Ultra» · «[Describe a task or ask a question» |
| 53 | open a session | words «נראה שיש פקק ממש גדול בקבוצר» | sidebar | `click` | appeared: «נראה שיש פקק ממש גדול בקבוצה» |
| 54 | clean start | — | — | `key Escape` | appeared: «5 Plugins» · «Artifacts» · «Beta» · «CT) Example shop < Ultra» · «Environment» |
| 55 | look: a session page | — | — | `look` | read: session page «נראה שיש פקק ממש גדול בקבוצה שלנו אנחנו מקבלי...», 48 words, 29 icons, states update |
| 56 | click title menu | icon `chevron-down` | header | `click` | appeared: «Archive» · «Continue as new project» · «Copy link» · «Copy session ID» · «Delete» |
| 57 | Esc | — | — | `key Escape` | appeared: «Environment» · «Remote Control» · «remote» · «ולא ביקשת לתקן. ON‏ תגיד >תתק[4, אתחיל» · «חדש במקום זה עם 523 התורות.» |
| 58 | click tasks | icon `tasks` | header | `click` | appeared: «Desktop‏ Claude משתמש ב-4.4 מתוך 5 GB‏ שהוקצו לו. רצים בו 11 סשנים במקביל,» · «HP-n עמוס מעבר לקיבולת: עומס 35 על 6 ליבות,‎ swap-n כמעט מלא )5 מתוך‎ 6 -/,(GB» · «You can keep working in Claude Code on your computer, or start a» · «Your computer is no longer connected to this session» · «new session.» |
| 59 | click tasks again | icon `tasks` | header | `click` | appeared: «Environment» · «Not connected» · «Remote Control» · «You can keep working in Claude Code on your» · «Your computer is no longer connected to» |
| 60 | click diff | icon `diff` | header | `click` | appeared: «Code on your computer, or start a» · «No changes to show» · «You can keep working in Claude» · «Your computer is no longer» · «connected to this session» |
| 61 | click diff again | icon `diff` | header | `click` | appeared: «Environment» · «Not connected» · «Remote Control» · «You can keep working in Claude Code on your» · «Your computer is no longer connected to» |
| 62 | click more | icon `more` | header | `click` | appeared: «Background tasks» |
| 63 | Esc | — | — | `key Escape` | appeared: «Environment» |
| 64 | click Share | icon `share` | header | `click` | appeared: «Anyone with the link can view» · «Don't share personal information or third-party content without permission,» · «Only you have access» · «Private» · «Public» |
| 65 | Esc | — | — | `key Escape` | appeared: «5 Plugins» · «Artifacts» · «Beta» · «Environment» · «Hook re-prompted Claude» |
| 66 | scroll the transcript up | words «מסעיפים 1 ו-2.» | main | `scroll-up` | appeared: «(relay) מוסר הודעה רק כשהסשן‎ Azaria»» · «1 (17:37): אחרי 27 דק'» · «2599 )16:51(: נמסרה אחרי 58 דק'» · «2616 )17:51 ,601₪5ח): עדיין לא נמסרה,» · «5 דקי» |
| 67 | scroll the transcript down | words «(relay) מוסר הודעה רק כשהסשן‎ Azaria»» | main | `scroll-down` | appeared: «Hook re-prompted Claude» · «ההודעה לנתיב פנוי, ולפתוח לעונה סשן» · «הוא ישלח אישור קבלה מיד ויעביר את» · «ולא ביקשת לתקן. ON‏ תגיד >תתק[4, אתחיל» · «חדש במקום זה עם 523 התורות.» |
| 68 | click model | — | composer | `click` | **not-found**: «Opus» is not on the window (composer); nothing was pressed |
| 69 | Esc | — | — | `key Escape` | the window changed nothing in words |
| 70 | hover a session row | words «ס Example shop < Ultra‏» | sidebar | `hover` | appeared: «eo Example shop Ultra» · «מה זה אומר ? למה כל ישום צריך ר» · «מה קורה למה ההתקדמות כלכך א» · «נראה שיש פקק ממש גדול בקבוצה» |
| 71 | click the row's more | icon `more` | sidebar | `click` | appeared: «CT) Example shop < Ultra» · «Edit sidebar...» · «Projects» · «Scheduled» · «scheduled» |
| 72 | Esc | — | — | `key Escape` | appeared: «Oo Projects» · «ההודעה לנתיב פנוי, ולפתוח לעונה סשן» · «חדש במקום זה עם 523 התורות.» · «כדי לשח רר זיכרון.» · «להעביר את תיקיית הלשכה מכונן 6:» |
| 73 | go to New | words «New» | sidebar | `click` | appeared: «Auto» · «Choose environment» · «G This computer» · «New session» · «Opus 5.5 Extra» |
| 74 | look: back where it began | — | — | `look` | read: new page «New session», 30 words, 24 icons, states new-page, update |

The film: [claude-desktop-full-control-DGO-2869.mp4](https://console.bina-solutions.digital-office.co.il/go/drive.hp-laptop/file/d/1REDACTEDdrivexxxxxxxxxxx0002/view)
(the office drive, `/בדיקות/DGO-2869/`, 5:46, 1024×768, captions in Hebrew; md5 f86c966cada6419d972f047724efd16c).
