---
id: azaria.movement
title: Azaria's body — make a new movement, or refine one, as a new version
title_he: ליצור הנפשה לעזריה, ולדייק את שפת הגוף
when:
  - תוסיף הנפשה חדשה לעזריה
  - ליצור עוד הנפשות לעזריה
  - לדייק את שפת הגוף של עזריה
  - עזריה בגוף תנועה חדשה לפי ההליך
  - עזריה בגוף לדייק את התנועה כגרסה חדשה
  - התנועה של עזריה לא מתאימה למה שכתבתי
  - a new movement for Azaria's body
inputs: {}
acts: true
link: false
check: '`node apps/azaria/body/move.mjs check` says every version is as it was, `node apps/azaria/adapter/test_body.mjs` ends with "all good", and he was sent the simulation'
---
A version is never edited and never taken out: every change is a new version, last in its list.

**A movement**
1. In `apps/azaria/web/body-moves.js` find its id and add `{ v: <next>, he, en, on: "<today>", beat, keys }`. A key is `[ms, "io", {channels}]`: `sp` spine, `hd` head, `la lf` left arm and forearm, `ra rf` right, `lx rx` feet, `up` height. A limb at 0 hangs, +90 points right, 180 is up. `beat`: the ms that last one heartbeat. Leave `use` as it is until he chose.
2. A whole new movement also needs: its line in `apps/azaria/body/moves.json` (`when`, in English), its name in `NAMES` and `WHEN` of `web/body-ui.js`, and steps 6–8.
3. `node apps/azaria/body/move.mjs sheet ci-artifacts/move.html <id>`, and look at it in a browser. At 34 px it must still read: air between the lines, a raised arm 50° off the head.
4. `node apps/azaria/body/move.mjs seal`, then `for d in platform-base/console/static apps/skycity/static; do cp apps/azaria/web/body.js apps/azaria/web/body-moves.js $d/; done` and `node apps/azaria/adapter/test_body.mjs`.
5. Send him the simulation: `digital-office/sim/build-azaria-body-mock.py <a screenshot of his>`, then `./dgo drive put`. After his yes: commit, and `use` is the new version if he said so. He can go back in «הגדרות עזריה» › «עזריה בגוף».

**A way of his** (how he goes from one movement to the next)
- The same rule: before it is replaced it is written in `AzariaWays` (`web/body-moves.js`) as a version, the new one after it; the settings offer all. Its words: `WAYS` in `web/body-ui.js`. Then step 4.

**The words that call it**
6. `node apps/azaria/body/move.mjs read "<the sentence>"` says what is chosen now, how sure, and by which word.
7. Wrong? Add 20–40 ways people say it to `apps/azaria/body/hand.jsonl`, one a line: `{"role":"u","text":"…","move":"<id>","meant":"<id>","energy":3,"call":"hand"}`. For many: `node teach.mjs teach.jsonl` there. Put the sentence itself in `exam.tsv`, not in the lesson. Invented lines only, never a person's.
8. In that folder: `node train.mjs teach.jsonl hand.jsonl --epochs 7 --out ../web/body-model.js --misses`. The mark on `exam.tsv` must not go down. Then step 4.
