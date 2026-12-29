#!/usr/bin/env node
/* test_azaria_bubble.mjs — the rules of the live bubble on the phone's home (DGO-3816; the owner, msg 8183).
 *
 *     node platform-base/console/test_azaria_bubble.mjs
 *
 * The shipped static/azaria-bubble.js, its rules only: which conversation goes on, how high the bubble may grow, what
 * a keyboard covers, and what of a recording is drawn and sent. How it looks and moves is read from a real browser
 * (the item's bench); that it talks only to Azaria's own page is read here from the file.
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(HERE, "static/azaria-bubble.js"), "utf8");
const box = { console }; box.globalThis = box; vm.runInNewContext(src, box);
const R = box.BinaBubble._rules, MIN = 60000, HOUR = 60 * MIN;

let bad = 0;
const eq = (got, want, name) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) bad += 1; console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); };

const now = 1e12, kept = (o) => ({ agent: "bina", id: "session-12345678", at: now - 5 * MIN, ...o });
eq(R.resume(kept(), "bina", now), "session-12345678", "a conversation of five minutes ago goes on");
eq(R.resume(kept(), "bina.hp-laptop", now), "", "a conversation of another Azaria does not");
eq([R.resume(null, "bina", now), R.resume(kept({ id: "" }), "bina", now), R.resume(kept({ id: "../x?y" }), "bina", now), R.resume(kept({ at: now + HOUR }), "bina", now)], ["", "", "", ""], "nothing kept, no name, a name that is no conversation's, or one from the future: a new one");
eq(R.resume(kept({ at: now - 60 * 24 * HOUR }), "bina", now), "", "one of two months ago is not the bubble's any more");
eq([60 * MIN, 24 * HOUR, 72 * HOUR].map((d) => (R.resume(kept({ at: now - d }), "bina", now) ? 1 : 0)).every((v, i, a) => !i || v <= a[i - 1]), true, "and the older it is, the less it goes on");
const lasts = (o) => { let h = 0; while (h < 5000 && R.resume(kept({ ...o, at: now - h * HOUR }), "bina", now)) h += 1; return h; };
eq(lasts({ working: true }) >= lasts({}), true, "one he was still working on is followed at least as long");

eq(R.roomFor(924, 200), 724, "the conversation has what is left of the screen");
eq(R.roomFor(250, 200), 120, "and is never squeezed to nothing");
eq([R.covered(924, { height: 594, offsetTop: 0 }), R.covered(924, { height: 594, offsetTop: 30 }), R.covered(594, { height: 594, offsetTop: 0 }), R.covered(924, null)], [330, 300, 0, 0], "a keyboard over the page is counted, one the page shrank for is not");
eq([R.clock(0), R.clock(9.8), R.clock(75), R.clock(600)], ["0:00", "0:09", "1:15", "10:00"], "the recording's clock");
eq([R.peaks([], 5), R.peaks([.1, .5, .2, 1], 2), R.peaks([.01, .02], 5).length], [[], [.5, 1], 2], "the sound's line keeps the loudest of each part, and draws nothing that was not heard");
eq(R.peaks([.01, .01], 2).every((v) => v < .2), true, "silence is not drawn as speech");
eq([R.spread([1, 2, 3], 4), R.spread([1, 2, 3, 4, 5, 6, 7], 4)], [[1, 2, 3], [1, 3, 5, 7]], "of a long video's pictures the first, the last and those between go");

// the camera (DGO-4359, msg 8426: «מצלמה קדמית בברירת מחדל לא סלפי והחלפה בהחלקה»)
eq(/const r = b\.rec = \{[^}]*facing: "environment"/.test(src), true, "a video starts on the main camera, never the selfie one");
eq([R.camAsk("environment", false).facingMode, R.camAsk("user", true).facingMode], [{ ideal: "environment" }, { exact: "user" }], "the first ask takes the main camera where there is one; a switch asks for the other side exactly");
const css = fs.readFileSync(path.join(HERE, "static/style.css"), "utf8");
eq([/\.hb-cam\{[^}]*scaleX\(-1\)/.test(css), /\.hb-cam\.selfie\{[^}]*scaleX\(-1\)/.test(css)], [false, true], "the picture is a mirror only for the selfie camera");
eq(/new MediaRecorder\(painted\(r\) \|\| r\.stream/.test(src) && /pointerup[\s\S]{0,300}flip\(b, r\)/.test(src), true, "the film is drawn from the picture, so a swipe that switches camera never ends it");

// the caret of an empty box (DGO-4466, msg 8775: «למה זה … מוצמד לשמאל»): on the hint's side, and there on a new line too
eq(["", " \n", "15", "054-", "054-1234567", "🙂", "?"].map(R.sideOf).join(""), "", "with no letter in it, a box is written from the page's side");
eq(["שלום", "hello", "15 דקות", "054 123 4567", "+972541234567", "*6565", "3 + 4"].filter((w) => R.sideOf(w) !== "auto"), [], "a letter gives it its language's side, and numbers that a Hebrew page would turn around keep their order");
const drawn = fs.readFileSync(path.join(HERE, "static/app.js"), "utf8").match(/<textarea class="hb-box"[^>]*>/g) || [];
eq([drawn.length, drawn.some((x) => / dir=/.test(x)), /function drawWords\(b\) \{[^}]*b\.box\.dir = sideOf\(b\.box\.value\);\s*b\.box\.style\.unicodeBidi = \/\\n\\s\*\$\/\.test\(b\.box\.value\)/.test(src), /on\(box, "input", \(\) => drawWords\(b\)\);/.test(src)], [1, false, true, true], "the box is drawn with no side of its own, and takes it — a new line with it — as he types");

// the words and the sound of a person: to Azaria's own page and to nobody else
eq((src.match(/postMessage\([^;]*"\*"/g) || []).length, 0, "nothing is posted to «any origin»");
eq(/addEventListener\("message"[\s\S]{0,400}?\.origin/.test(src), true, "a message is listened to by where it came from");
eq(/webkitSpeechRecognition|SpeechRecognition/.test(src), false, "the browser maker's speech service is never used");
const own = fs.readFileSync(path.join(HERE, "static/index.html"), "utf8");
eq(["/lineman.js", "/azaria-bubble.js", "/app.js"].map((f) => own.indexOf(`src="${f}`)).every((v, i, a) => v > 0 && (!i || v > a[i - 1])), true, "the page loads the figure, the bubble, and then the shell that mounts it");

// at a press (DGO-4357, msg 8426): the assistant's button opens this bar listening, and what was said goes by itself
const lv = (...parts) => parts.flatMap(([v, ms]) => Array(Math.round(ms / 70)).fill(v)), q = .01, sp = .3;
eq(R.finished(lv([q, 500], [sp, 1500], [q, 1700]), 70), "send", "he spoke and went quiet: it goes");
eq([R.finished(lv([q, 500], [sp, 1500], [q, 900]), 70), R.finished(lv([q, 500], [sp, 1500], [q, 900], [sp, 600], [q, 900]), 70)], ["", ""], "a breath between words is not the end");
eq(R.finished(lv([q, 500], [sp, 1500], [q, 900], [sp, 600], [q, 1700]), 70), "send", "…and the quiet after the last word is");
eq([R.finished(lv([q, 6000]), 70), R.finished(lv([q, 7100]), 70)], ["", "none"], "nobody spoke: it waits seven seconds, then says so and sends nothing");
eq(R.finished(lv([q, 500], [sp, 200], [q, 3000]), 70), "", "a click or a cough is not speech");
eq(R.finished(lv([.04, 7100]), 70), "none", "a room's own steady sound is not speech");
eq(R.finished(lv([.04, 1000], [.12, 1500], [.04, 1700]), 70), "send", "soft speech over a room's sound is");
eq([R.finished(lv([.3, 7100]), 70), R.finished(lv([.3, 1000], [.8, 1500], [.3, 1700]), 70)], ["none", "send"], "a loud room is not speech and does not hold the recording open; a voice over it is");
eq([R.finished([], 70), R.finished([.3], 0), R.finished([.3], NaN)], ["", "", ""], "nothing heard yet decides nothing");
eq(/finished\(r\.levels, r\.span \/ r\.levels\.length\)/.test(src), true, "the pace is the samples' own: a page that slept does not turn two samples into speech and quiet");
eq(typeof box.BinaBubble.press === "function" && box.BinaBubble.press({}) === false && box.BinaBubble.unsent() === false, true, "a press with no bar on the page says so, and nothing is unsent");
eq(/function press\(o\) \{[\s\S]{0,800}record\(b, "audio", \{ wait: o && o\.wake \? WAKE_MS : 0 \}\)/.test(src), true, "the press listens with the bar's own recorder; heard, not pressed, it waits before it goes");
// the sheet never becomes his app by itself (DGO-4506, msg 8855): each place where the home's bar gives way to his tile is
// answered in the sheet first, a page that did not come is said there, and a list that came without him keeps the bar
const bodyOf = (name) => src.slice(src.indexOf(`function ${name}(`), src.indexOf("\n  }\n", src.indexOf(`function ${name}(`)));
for (const [where, text] of [["a press", bodyOf("press")], ["a touch of the box", src.slice(src.indexOf('on(box, "focus"'), src.indexOf('on(box, "compositionupdate"'))]]) {
  const stays = text.indexOf("b.ctx.stays && !b.ctx.can()"), leaves = text.indexOf('b.ctx.full("")');
  eq(stays > 0 && leaves > 0 && stays < leaves, true, `${where} in the sheet is answered there before anything opens in full`);
}
eq(/b\.old = old && !b\.ctx\.stays/.test(src), true, "a page too old for the bar is never remembered as one in the sheet: the next press listens again");
// one moment's failure is not an old app (DGO-4515): the card of a link that was starting had every touch of the home's bar
// open his app in full until the console was loaded again
const bring = bodyOf("bringPage");
eq(bring.indexOf("if (old && !twice) { twice = true; root.aimFrame(f, u.href);") > 0 && bring.indexOf("if (old && !twice)") < bring.indexOf("b.old ="), true, "a page that loaded and said nothing is loaded once more before he is given up, with no step of its own for «back»");
eq(/b\.old = old && !b\.ctx\.stays \? Date\.now\(\) \+ OLD_MS : 0;/.test(src) && /const tooOld = \(b\) => b\.old > Date\.now\(\);/.test(src), true, "what it is taken for is kept a minute, never for good");
eq((src.match(/\bb\.old\b/g) || []).length, 4, "nothing reads the mark but tooOld: one read, and three places that set it");
eq(bodyOf("giveUp").indexOf("b.ctx.stays") > 0 && bodyOf("giveUp").indexOf("b.ctx.stays") < bodyOf("giveUp").indexOf("openFull(b)"), true, "a page that did not come is said in the sheet, not opened in full");
const appJs = fs.readFileSync(path.join(HERE, "static/app.js"), "utf8");
eq(/if \(!html && ASSIST_STAYS && document\.querySelector\("\.hbar"\)\)[\s\S]{0,120}\n  if \(!html\) return BinaBubble\.drop\(\);/.test(appJs), true, "a list that came without him takes no bar out of the sheet, nor what was said in it");
const shell = fs.readFileSync(path.join(HERE, "static/app.js"), "utf8");
eq(/const ASSIST = new URLSearchParams\(location\.search\)\.has\("assist"\)/.test(shell) && (shell.match(/BinaBubble\.mount\(/g) || []).length === 1 && (shell.match(/function homeBar\(/g) || []).length === 1, true, "the assistant's sheet is the home's one bar, mounted by the one mount: no second bar is written");
eq(/html\.assist body>:not\(\.hbar\):not\(\.hb-scrim\)\{display:none!important\}/.test(css) && (css.match(/^\s*\.hb-pill\{/gm) || []).length === 1, true, "in the sheet only the bar is drawn, in the one shape the bar has");

// send (DGO-4441; the owner chose the fourth, msg 8772): the camera's soft round, his line as an arrow, and it flies as it goes
const rule = (s) => (new RegExp(`^${s.replace(/[.]/g, "\\.")}\\{([^}]*)\\}`, "m").exec(css) || [])[1] || "";
const ground = (s) => (/background:([^;]+)/.exec(rule(s)) || [])[1];
eq([ground(".hb-send"), ground(".hb-send") === ground(".hb-act.hb-vid")], ["var(--olive-soft)", true], "send stands on the same ground as the camera whose place it takes");
eq([(shell.match(/\bHB_SEND\b/g) || []).length, /hb-send[^\n]*mIcon\("send"\)/.test(shell)], [3, false], "one drawing of send, on the words' button and on the recorder's");
const [, len, wait] = /\.hb-send\.go \.ic-svg\{animation:hb-fly ([\d.]+)s ([\d.]+)s/.exec(css) || [];
eq(Number((/const FLY_MS = (\d+)/.exec(src) || [])[1]), Math.round((Number(len) + Number(wait)) * 1000), "the button stays for exactly as long as its arrow flies");
eq(/prefers-reduced-motion:reduce\)\{[^\n]*\.hb-send \*\{animation:none!important\}/.test(css) && /function fly\(b\) \{\s*if \(matchMedia\("\(prefers-reduced-motion: reduce\)"\)\.matches\) return;/.test(src), true, "a person who asked for less motion gets the arrow standing, and the button goes at once");

// a phone's keyboard that writes the sent word into the empty box again (DGO-4462, seen on the owner's screen, msg 8714)
eq([R.echoed("היי", "היי", 40), R.echoed("שלומך", "שלומך", 700)], [true, true], "the word that was still being written, back whole right after it was sent, is the keyboard's");
eq([R.echoed("היי", "ה", 40), R.echoed("היי", "הייתי", 40), R.echoed("היי", "היי", 5000), R.echoed("כ", "כ", 40), R.echoed("", "", 40)], [false, false, false, false, false], "a letter, another word, the same word later on: his, and never taken out");
eq(/b\.echo = b\.word \? \{ word: b\.word, at: Date\.now\(\) \} : null;[^\n]*\n\s*b\.box\.value = "";/.test(src) && src.indexOf('on(box, "input", (e) => unecho(b, e))') < src.indexOf('on(box, "input", () => drawWords(b))') && src.includes('on(box, "input", (e) => unecho(b, e))'), true, "it is remembered before the box is emptied, and taken out before the box is drawn");
console.log(bad ? `test_azaria_bubble: ${bad} FAILED` : "test_azaria_bubble: ok"); process.exit(bad ? 1 : 0);
