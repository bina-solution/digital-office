// Selkies' phone keyboard (#keyboard-input-assist) on the bundle's own methods (DGO-575, msg 2508): the 13 methods
// the field runs are cut out of selkies-core's text and run on a fake field, with stand-ins for the key tables
// only, and a phone keyboard's edits are replayed. Case 3 is selkies-assist-guard.py's reason: focus that leaves in
// the middle of a word without a compositionend — on selkies 2.1.0 as shipped the remote gets «71712», guarded «712».
// Run by Dockerfile.desktop on the guarded bundle (the build fails on a red case), and by test_selkies_assist.py
// where a bundle is at hand:
//     node apps/bina-claude/desktop/test_selkies_assist.mjs [<selkies-core.js>]
// With no path it takes SELKIES_CORE. The bundle is the base image's, never this repository's, and the image's own
// copy is not read by default: inside an image built before the guard it is the unguarded one, and every G72 run
// there would be red until the rebuild. With neither (G72 anywhere) the test says NOT RUN and checks nothing.
import { existsSync, readFileSync } from "node:fs";
import assert from "node:assert/strict";

const bundle = process.argv[2] || process.env.SELKIES_CORE || "";
if (!bundle || !existsSync(bundle)) {
    console.log("NOT RUN no selkies bundle here — it is bina-claude-desktop's base image's (SELKIES_CORE=<selkies-core.js>)");
    process.exit(2);
}
const src = readFileSync(bundle, "utf8");

// A method's whole text, from its name to its closing brace, reading strings and template literals as such.
function method(name) {
    const found = src.indexOf("}" + name + "(");          // a definition follows the class's previous member
    assert.ok(found > 0, name);
    assert.equal(src.indexOf("}" + name + "(", found + 1), -1, name + " defined twice");
    const at = found + 1;
    let i = src.indexOf("{", src.indexOf(")", at)) + 1;
    const stack = ["{"];
    while (stack.length) {
        const c = src[i];
        const top = stack[stack.length - 1];
        if (top === "`") {
            if (c === "\\") i++;
            else if (c === "`") stack.pop();
            else if (c === "$" && src[i + 1] === "{") { stack.push("${"); i++; }
        } else if (top === "'" || top === '"') {
            if (c === "\\") i++;
            else if (c === top) stack.pop();
        } else if (c === "`" || c === "'" || c === '"') stack.push(c);
        else if (c === "{") stack.push("{");
        else if (c === "}") stack.pop();
        i++;
    }
    return src.slice(at, i);
}

const names = ["_guac_markEvent", "_sendMomentaryKey", "_noteChordKey", "_chordModifierHeld", "_chordEchoPending",
    "_streamTextDiff", "_sendAsCommit", "_handleMobileInput", "_assistCompositionStart", "_assistCompositionEnd",
    "_assistFocusChange", "_resetAssist", "_clearCompositionHostSoon"];
const Assist = new Function("P", "Dt", "jt", `return class {
    constructor(field, send) {
        this._EVENT_MARKER = "_selkies"; this.keyboardInputAssist = field; this.element = { tagName: "DIV" };
        this._assistTyped = ""; this._assistComposing = false; this.isComposing = false; this._pendingChord = null;
        this._lastTextInputCommit = null; this._momentaryChordMods = new Set(); this._keyDownList = {};
        this._chordKeySent = false; this.send = send;
    }
    ${names.map(method).join("\n")}
}`)({ XK_BackSpace: 0xff08 }, { lookup: (u) => u }, () => false);

// The remote, as text: «kd,<keysym>» is a key, «co,end,<text>» a commit of several characters at once.
function session() {
    const remote = { text: "" };
    const field = { value: "" };
    const s = new Assist(field, (msg) => {
        if (msg.startsWith("co,end,")) remote.text += msg.slice("co,end,".length);
        else if (msg.startsWith("kd,")) {
            const k = Number(msg.slice(3));
            remote.text = k === 0xff08 ? [...remote.text].slice(0, -1).join("") : remote.text + String.fromCodePoint(k);
        }
    });
    const ev = () => ({ target: field });
    const k = {
        composing: false,
        compose(word) {                                 // the field holds the composing word only: it becomes `word`
            if (!k.composing) { k.composing = true; s._assistCompositionStart(ev()); }
            field.value = word;
            s._handleMobileInput(ev());
        },
        // the next key: a keyboard goes on with the word the field holds before the caret
        key(ch) { k.compose(field.value + ch); },
        end() { if (k.composing) { k.composing = false; s._assistCompositionEnd(ev()); } },
        focusChange() { s._assistFocusChange(ev()); },
    };
    return { remote, field, k };
}
const tick = () => new Promise((r) => setTimeout(r, 0));

let cases = 0;
async function check(name, want, fn) {
    const { remote, field, k } = session();
    await fn(k, field);
    await tick();
    assert.equal(remote.text, want, name);
    cases++;
}

await check("1. a word composed and ended", "712", async (k) => {
    for (const ch of "712") k.key(ch);
    k.end();
});
await check("2. focus moves the way Chrome moves it — compositionend, then blur — and back, «2»", "712", async (k) => {
    for (const ch of "71") k.key(ch);
    k.end();
    k.focusChange();
    await tick();
    k.focusChange();
    k.key("2");
    k.end();
});
await check("3. focus moves in the middle of a word with no compositionend, and back, «2»", "712", async (k) => {
    for (const ch of "71") k.key(ch);
    k.focusChange();
    k.focusChange();
    k.key("2");
    k.end();
});
await check("4. autocorrect rewrites the word being composed", "the", async (k) => {
    for (const ch of "teh") k.key(ch);
    k.compose("the");
    k.end();
});

console.log(`${cases} cases ok`);
