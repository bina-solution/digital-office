// test_instant_know.mjs — what the DGO knows, found in memory (DGO-4571).
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { knowledge, notesOf, passagesOf } from "../brain/know.mjs";

let bad = 0; const check = (what, ok, saw = "") => { if (!ok) { bad++; console.log("✗", what, saw); } else console.log("ok", what); };
const root = mkdtempSync(join(tmpdir(), "know-")), put = (p, t) => { mkdirSync(join(root, p, ".."), { recursive: true }); writeFileSync(join(root, p), t); };
put("apps/phone/operatives/phone.play.md", '---\nid: phone.play\ntitle: Play\ntitle_he: ניגון שיר\nwhen:\n  - תשמיע לי שיר\ninputs: {song: "s"}\nacts: true\n---\n1. `./dgo phone use music play`\n');
put("apps/esign/app.json", JSON.stringify({ title: { he: "חתימות" }, summary: { he: "חתימה דיגיטלית על מסמכים" } }));
put("vault/Apps/esign.md", "---\nx: 1\n---\n# esign\nHow a document is signed here.\n"); put("vault/00 - START HERE.md", "# התחלה\nהלשכה הדיגיטלית: מה יש כאן ואיך מתחילים.\n```\n# not a heading\n```\n");
put("vault/Office/long.md", "# ארוך\n" + "פסקה על גיבויים של הלשכה, שורה אחרי שורה.\n".repeat(80)); put("vault/.obsidian/x.md", "# סוד\nקובץ של התוכנה עצמה.\n");
const notes = notesOf(root, join(root, "vault")), k = await knowledge(notes);
check("the operatives and the vault, and not the program's own folder", notes.length === 4 && !notes.some((n) => n.id.includes("obsidian")), notes.map((n) => n.id).join());
check("an operative is found by the way it is said", k.find("תשמיע שיר")[0].id === "operative/phone.play");
check("an app whose brief is in English is found by its Hebrew words", k.find("לחתום על מסמך")[0]?.id === "note/Apps/esign", JSON.stringify(k.find("לחתום על מסמך")));
check("a long part is cut, and no more than two of one note come back", passagesOf(notes.find((n) => n.id.endsWith("long"))).length > 2 && k.find("גיבויים", 9).filter((p) => p.id.endsWith("long")).length === 2, JSON.stringify(k.find("גיבויים", 9).map((p) => p.id)));
check("a line of code that starts with # is no heading", passagesOf(notes.find((n) => n.id.includes("START"))).length === 1);
check("nothing near: nothing", k.find("qqqq").length === 0 && k.find("").length === 0);
check("what «חיפוש» is given: an id, a title, a text and a time", k.rows().every((r) => r.id && r.title && r.text && !Number.isNaN(Date.parse(r.at))));
// a sentence that comes while everything is read anew is answered in between: the reading stops for a breath, again and again
let turns = 0, reading = true; const other = () => { if (reading) { turns++; setImmediate(other); } }; setImmediate(other);
const big = await knowledge(Array.from({ length: 60 }, (_, i) => ({ ...notes.find((n) => n.id.endsWith("long")), id: `note/${i}` }))); reading = false;
check("a long reading never holds the others up", turns >= Math.floor(big.passages / 4) - 1 && turns > 20, `${turns} turns, ${big.passages} passages`);
rmSync(root, { recursive: true }); console.log(bad ? `${bad} wrong` : "all right"); process.exit(bad ? 1 : 0);
