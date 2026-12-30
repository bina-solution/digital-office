# azaria-instant — «עזריה ברגע» (DGO-4571)

One sentence is understood on this machine in milliseconds, and what to do goes back to whoever asked. It **never acts**:
the phone, or Azaria's screen, does it. A message or a call always waits for the person's tap.

## The three steps, each only when the one before did not settle it

1. **The reader** (`brain/read.mjs`, `reader.json`, 1 MB): attention over word pieces, plain JavaScript, no card. It
   gives the act, how sure it is, the inputs cut out of the person's own sentence, and Azaria's move — the body's language
   stands on the same reading, so he turns before anything else is known.
2. **A model on the graphics card** (`brain/engine.mjs`, the part `azaria-instant-engine`): only when the reader is not sure
   and only when it is warm. It answers one letter, which of the few near acts was meant; it writes nothing.
3. **Azaria himself**: everything else. `pass` says why, and `hint` which operative it looked like.

## Use it

- `./dgo azaria-instant ask "תזכיר לי מחר בשמונה לקנות חלב"`: what it understood. Nothing is done.
- `./dgo azaria-instant know "איך מוסיפים אירוע ליומן"`: the passages nearest it, from the operatives and Obsidian.
- `./dgo azaria-instant state` · `model <id|none>`: the models are in `models.json`, each with what was measured.
- «חיפוש» finds the same notes: `./dgo search find … --app azaria-instant`.

## Change it

- **What it can do itself** is `DO` in `brain/instant.mjs`: an act → the call. An act without one goes to Azaria.
- **What it understands** are the operatives (`apps/*/operatives/*.md`) and the player's keys (`brain/find.mjs`). A new
  operative is found by its words at once, and is learnt by the reader when it is trained again:
  `node make/teach.mjs make/teach.jsonl` (a big model invents what people say; it asks only for what is missing) →
  `node make/say.mjs say.jsonl --n 130` (patterns, `say.txt`) → `node make/train.mjs make/teach.jsonl say.jsonl --epochs 10 --teach 3 --d 48 --out reader.json`.
- **What asks for nothing** is learnt too: `node make/nothing.mjs <his body's sentences>` writes such lines (`said#N`). Without
  them the reader was sure that «תעצרי את התשלום דחוף» stops the music (2026-12-28, live for an hour).
- **Being sure is not enough to act**: `inWords` in `brain/instant.mjs` wants the thing itself in the sentence, and the whole of
  the name that was cut. What does not pass goes to Azaria. A new act that is done with no tap needs its line there,
  and its near misses in `make/hard.tsv` (`tests/test_instant_nothing.mjs`).
- **The mark**: `node make/mark.mjs reader.json make/teach.jsonl`, on whole days that were never learnt from. A big model
  invented them, so it is a mark between weights and not yet what people really say. Look at «sure, of them right» first: that
  is what a person would suffer. Weights that lower it are not shipped.
- A quarter of the machine is the ceiling: the containers' limits, the engine's threads (`engine/engine.sh`), and a model that
  needs more than a quarter of the memory is shown and not run. A model slower than 2.5 seconds is let go, and `state` says so.
- What it knows is read anew when an operative or the vault changes, a few passages at a time: nobody waits for a reading.
- Tests: `node tests/test_instant*.mjs`.
