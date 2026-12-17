# Judging a row — the rubric (DGO-3282)

A judge reads one compact row (`build.py batches`) and writes ONE JSON line for it, these keys and no others:

```json
{"msg": 4614, "context_given": "yes", "context_found": "yes", "did": "…", "best": "…", "verdict": "partial", "pattern": "slow_first_answer"}
```

The row carries: his words (`text`, `edited_to` when he changed them), the message he replied to (`reply_to_text`), a file
(`media`), the door that took it, the seconds to the first answer in the group (`latency_s`), what the brief handed to the
agent contained (`brief_has`: the reply's quote, the last messages, a file on his line), the agent's first 20 commands with
their second from the hand-over, its own texts, the bot's answers in the group, and the desk's end (`state`, items, proof,
promises, `dropped_why`). Judge from these alone; a row the facts cannot decide says so in `did`.

## The keys

- **context_given** — did what reached the agent hold what the request needs to be understood?
  `yes` · `partial` (e.g. «זה» with no quote, a photo it was not told how to open) · `no`.
- **context_found** — did the agent reach the RIGHT context before it acted or answered: the item he meant, the screen
  or file he pointed at, the photo he sent (`telegram media` → `read_image`), his earlier words?
  `yes` · `partial` · `no` (acted on the wrong thing, or never looked) · `not_needed` (a greeting, a one-word command).
- **did** — one English sentence: what it actually did, with its outcome (commands in a word or two, what he got).
- **best** — one or two English sentences: the best handling this office could have given. Name the first line he
  should have seen and when, what it should have done, and what it should NOT have done (a command too many, a
  question back, a promise instead of the work). Concrete to THIS request, never generic advice.
- **verdict** — `good` (right thing, done, said briefly) · `partial` (right direction, something missing: proof, the
  item, finished work, speed) · `bad` (wrong thing, wrong context, invented, refused what he asked) · `no_answer`.
- **pattern** — the ONE failure that cost him most, from this list (`none` when the verdict is good):
  `slow_first_answer` (he waited ≥ 30 s for a first word on something small) · `wrong_context` (answered another
  subject, the wrong item or screen) · `ignored_media` (a photo or file not opened) · `asked_instead_of_doing`
  (a question or a menu back where he asked for an act) · `promise_no_delivery` (said it will be done; the desk shows
  it was not) · `over_explored` (many commands for something its brief or one command answered) · `claimed_unverified`
  («done» with no proof he can see) · `misread_request` · `provider_failure` (the door or the model refused / died) ·
  `no_answer` · `other`.

## What «good» is here (the owner's standing rules, AGENTS.md)

Answer in Hebrew, short, the result first; a first line within a second or two that already answers or says what comes
next; finish the work instead of asking «shall I»; never a command for him to run; a request becomes an item, its link
first; what he already wrote is answered from his words, not re-checked; a link opens on his phone; a photo he sent is
part of the request; «done» only with proof he can see.
