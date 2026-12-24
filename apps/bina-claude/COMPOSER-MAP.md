# What the official Claude app offers, and what Azaria's Claude chat has (DGO-2575)

The owner, msg 1652 (Examplex → Azaria → a Claude chat): «תמפה כל מה שקלוד מציע לעזריה, חייב שכל אפשרות
תתאפשר בעזריה». This is that map. Measured 2026-11-25 on the HP's own Claude Desktop (the app `bina-claude`
drives), by opening each menu once and closing it again with nothing chosen. The model list is the app's live
catalog (`~/.claude/cache/model-catalog/*-ccd.json`, surface `ccd`), not a list typed here.

How the door reaches the app is unchanged: the app has no local API (its `claude://code/new` link takes only
`q`, `folder`, `environment`, `runner_pool`; no model, effort or mode). Everything below goes through the
owner's own gestures, run by [`desktop/drive`](desktop/drive), and is confirmed in the app's own record of the
session (`local_*.json`: `model`, `effort`, `permissionMode`, `fastMode`), never assumed.

## The composer

| Claude Desktop | In the app | Azaria before | Azaria after DGO-2575 | How the door does it |
|---|---|---|---|---|
| Write, send (Enter) | text box | yes | yes | `send` (paste, Return) |
| Stop the turn | stop button | yes | yes | `cancel` (Esc into the running turn only) |
| **Add files or photos** | `+` → first item, Ctrl+U, paste, drop | no («צרפו באפליקציה הרשמית») | 📎 beside send, paste, drop; up to 10 files of 25MB | upload to the door → the app's file chooser (Ctrl+U) |
| Add folder | `+` → Add folder | no | listed, on the app's screen | the app asks «Trust this workspace?»: that click is the owner's (README) |
| Slash commands | `/` in the box, `+` → Slash commands | text that starts with `/` goes as typed | the same | the app reads `/…` from the pasted text |
| Plugins | `+` → Plugins › | no | listed, on the app's screen | — |
| Dictation | mic | the phone keyboard's mic | the same | — |
| **Model** | model button: Opus 5.5 · Fable 5.2 · Sonnet 5.5 · Haiku 5.5 (keys 1–4), More models › (Fable 5.1, Haiku 4.5, Sonnet 5, Opus 5, Fable 5, Opus 4.8, Opus 4.7, Opus 4.6, Sonnet 4.6) | a fixed label «Claude Opus 5.5» | a menu: the four, and «more models» | model button → the item |
| **Effort** | model button → Effort ›: Low · Medium (recommended) · High · Extra · Max (3.5× usage) | no | in the same menu, one row of five | model button → Effort › → the item |
| Ultracode | model button → Effort › → switch | no | listed in the same menu, «in the app» | next: the switch's state is not in the app's record, so a change could not be confirmed |
| Fast mode | model button → Enable fast mode (needs usage credits; this account has none: «Buy credits») | no | listed in the same menu, «in the app» | next: on an account with credits |
| **Run mode** | mode button: Auto · Manual · Accept edits · Plan · Bypass permissions (keys 1–5) | no | a menu of the five, each with what it means | mode button → the key |
| Context used | ring beside the mode | no | a ring beside the run mode (the app's own rule: the last answer's input + cache read + cache write; a compaction or «Prompt is too long» → unknown), over the catalog's runtime.max_input_tokens (Opus/Sonnet 4.6 at Claude Code's own 200K: their 1M is opt-in, `[1m]`); nothing when unknown, as in the app; its words «חלון ההקשר: 412K מתוך 1M (41%)»; on a phone it takes the mode's shield's room, so the bar keeps its one line | the door's transcript parser, one number, no new read: `context` {used, window} in a session's summary and on every read of its messages — a number only while someone reads or follows it (another caller's list says null) |

A NEW conversation: its run mode is set on the app's New page before the first Return (Ctrl+Shift+M works on any
page), and its model (DGO-3491) and effort (DGO-3976) are chosen there by name, through the app's accessibility tree,
and read back from the button. The app itself keeps the effort **per signed-in account** and starts a new account on
the model's recommended level, Medium (measured 2026-12-22: the DGO changed account at 02:47 and every session after it
opened on Medium), so the door never leaves it to the app: README, «A new session's model and effort».

Measured 2026-12-22 on the HP: the button reads «Model: Opus 5.5 Medium»; its menu has one item «Effort
Medium»; under it the radio items «Low», «Medium Recommended», «High», «Extra», «Max 3.5× or more usage», and
«Ultracode …», never touched. The menu is drawn ~1.7 s after the press, and more than 6 s after it on a loaded machine.

Which models stand in the menu itself and which under «More models» changes with no new version of the app: its catalog
(`~/.claude/cache/model-catalog/*-ccd.json`) was read anew at 16:24Z that day, and the menu became «Opus 5.6» (greyed),
«Fable 5.2», «Sonnet 5.6» (greyed), «Haiku 5.5», with «Opus 5.5» and «Sonnet 5.5» no longer in it, while the catalog's `section`
still said `main` for both. So the list is asked, never the catalog (`desktop/tree` `_model_item`), and no key 1–4 is used.

## The conversation

| Claude Desktop | In the app | Azaria before | Azaria after DGO-2575 |
|---|---|---|---|
| Title and model in the header | title bar | two narrow lines | one line: title · model · engine |
| Open in the app | title menu → Open in › | an icon in the header | in the conversation's menu (☰) |
| Rename · Archive · Delete · Fork | title menu | Azaria's only; Claude's «in the app» | Claude's: next item (the door answers 501 today) |
| Output style · Transcript view · Share · Continue in cloud | title menu | no | next item |
| Waiting for an answer or an approval | a card in the conversation | «ממתין לך» + a link to the app | the same (answering from Azaria: next item) |
| Tasks, terminal, diff, browser, files | the header's icons | no | next item |
| Environment: computer, folder, branch, Remote Control | the side pane | no | next item |

## Where it lives

- The screen: `apps/azaria/web/app.js` (`renderTop`, `renderComposer`, the `cmodel` and `cmode` sheets, the ring's
  `paintContext`), `app.css`.
- Azaria's door: `apps/azaria/adapter/ui.mjs` passes a Claude conversation's `model`, `mode` and files to the
  Claude door of the app that runs it, and its `context` back to the screen.
- The Claude door: `apps/bina-claude/adapter/server.mjs` — `GET /v1/models` (the app's live catalog, each model's
  `window`), `GET /v1/permissions` (the five modes), `effort`, `permissions` and `context` in a session's summary
  (`context` also on `GET /v1/sessions/:id/messages`; its rule is `contextStep` in `adapter/records.mjs`).
