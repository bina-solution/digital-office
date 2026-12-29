# «קלוד קוד» — Claude Code as a provider of Azaria

Claude Code, Anthropic's own CLI (pinned, unmodified), runs headless in this app and answers Azaria on the same
contract as «קלוד דסקטופ» (agent.v1). In Azaria the owner picks «קלוד קוד» as the app conversations go to; everything
else — the relay, the groups, the phone — reaches it through her. It sits beside the desktop app, never instead of it.

## Connecting a Claude account (once, about a minute)

1. Open the «קלוד קוד» tile in the console. It shows whether it is signed in, and as whom.
2. «חבר את חשבון Claude» opens Anthropic's own sign-in page at claude.ai. Sign in there and press **Authorize**.
3. Anthropic shows a code; paste it into the screen. The screen says «מחובר» with the account, its plan and the date
   the sign-in lasts until (about 30 days; a reminder comes a week before).

This is Claude Code's own sign-in (`claude auth login --claudeai`): the code goes to the CLI and nowhere else, and the
CLI keeps its own credential, as Anthropic requires of a platform that hosts it. There is no token to copy, no
terminal, and nothing for anyone else to type.

## Choosing it in Azaria

Azaria's screen → the app picker → «קלוד קוד». From then on new conversations go to Claude Code on this account; a
conversation started in «קלוד דסקטופ» stays there.

## What keeps it working

- One process per live session, resumed by its next message after 10 idle minutes; a crash resumes once, by itself.
- A turn that hangs for 20 minutes is stopped; a process above 1.5 GB is renewed between turns.
- When the account's 5-hour limit is reached, the waiting turn continues by itself after the reset.
- Signed out, it says so on its door and in Azaria in its own words, and sends nothing.

## Commands

```
./dgo claude-code status      # up, signed in, as whom, until when
./dgo claude-code connect     # the screen's link, to sign in
./dgo claude-code sessions    # the live sessions
```

Details for agents: [AGENT.md](AGENT.md). Work item: DGO-4336.
