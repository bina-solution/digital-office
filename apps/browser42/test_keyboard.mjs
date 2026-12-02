// The phone keyboard's typing (browser42-keyboard.js §3, DGO-575, the owner's msg 2508), run in node: the module is
// imported as the viewer imports it, beside stand-ins for noVNC's ui.js and keysym tables, on a page made of fakes,
// and a phone keyboard's edits are replayed into its field — composing, a word rewritten over the filler, a tap, a
// key noVNC sends itself, Hebrew. What the remote receives is kept as text and asserted. Run by
// test_start_browser.py (skipped where node is absent):
//     node apps/browser42/test_keyboard.mjs
import { copyFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import assert from "node:assert/strict";

const here = path.dirname(fileURLToPath(import.meta.url));
const FILLER = "\u200B";
const BACKSPACE = 0xff08;

// ── noVNC's side, as stand-ins ───────────────────────────────────────────────────────────────────────
const root = mkdtempSync(path.join(os.tmpdir(), "b42-keyboard-"));
process.on("exit", () => rmSync(root, { recursive: true, force: true }));
mkdirSync(path.join(root, "app"));
mkdirSync(path.join(root, "core", "input"), { recursive: true });
writeFileSync(path.join(root, "package.json"), '{"type": "module"}\n');
copyFileSync(path.join(here, "browser42-keyboard.js"), path.join(root, "app", "browser42-keyboard.js"));
writeFileSync(path.join(root, "app", "ui.js"), `
const UI = {
    rfb: null,
    keyInput() { globalThis.theirs.push("keyInput"); },           // noVNC's own diff: must never run
    keyboardinputReset() { document.getElementById("noVNC_keyboardinput").value = "_".repeat(99); },
    showVirtualKeyboard() { document.getElementById("noVNC_keyboardinput").focus(); },
    toggleVirtualKeyboard() {},
};
export default UI;
`);
writeFileSync(path.join(root, "core", "input", "keysym.js"),
    "export default { XK_BackSpace: 0xff08, XK_Tab: 0xff09, XK_Return: 0xff0d };\n");
// noVNC's lookup gives Latin-1 as itself and other code points as Unicode keysyms (0x01000000 + the code point)
writeFileSync(path.join(root, "core", "input", "keysymdef.js"),
    "export default { lookup(u) { return u < 0x100 ? u : 0x01000000 | u; } };\n");

// ── the page, as fakes ───────────────────────────────────────────────────────────────────────────────
class Target {
    constructor() { this.listeners = []; }
    addEventListener(type, fn, capture = false) {
        const c = capture === true || Boolean(capture && capture.capture);
        if (!this.listeners.some((l) => l.type === type && l.fn === fn && l.c === c)) this.listeners.push({ type, fn, c });
    }
    removeEventListener(type, fn, capture = false) {
        const c = capture === true || Boolean(capture && capture.capture);
        this.listeners = this.listeners.filter((l) => !(l.type === type && l.fn === fn && l.c === c));
    }
    run(e, c) {
        for (const l of [...this.listeners]) if (l.type === e.type && l.c === c) l.fn.call(this, e);
    }
}

function dispatch(target, e) {
    e.target = target;
    document.run(e, true);
    target.run(e, false);
    if (target !== document) document.run(e, false);
}

class Field extends Target {
    constructor(id) { super(); this.id = id; this.attrs = {}; this._value = ""; this.selectionStart = 0; this.selectionEnd = 0; }
    get value() { return this._value; }
    set value(v) { this._value = String(v); this.selectionStart = this.selectionEnd = this._value.length; }
    setSelectionRange(a, b) { this.selectionStart = a; this.selectionEnd = b; }
    setAttribute(name, v) { this.attrs[name] = String(v); }
    focus() {
        if (document.activeElement === this) return;
        document.activeElement = this;
        dispatch(this, { type: "focus" });
    }
    blur() {
        if (document.activeElement !== this) return;
        if (ime.composing) ime.finish();                // a browser ends the composition as the field loses focus
        document.activeElement = document.body;
        dispatch(this, { type: "blur" });
    }
}

class Elem extends Target {
    constructor(tag) { super(); this.tagName = tag; this.style = {}; this.id = ""; }
}

globalThis.HTMLCanvasElement = class extends Target {
    closest(selector) { return selector.includes("#noVNC_container") ? {} : null; }
};
const field = new Field("noVNC_keyboardinput");
const elements = { noVNC_keyboardinput: field };
const document = Object.assign(new Target(), {
    body: { appendChild(el) { elements[el.id] = el; } },
    documentElement: { classList: { contains: (c) => c === "noVNC_connected" } },
    getElementById: (id) => elements[id] || null,
    createElement: (tag) => new Elem(tag),
});
document.activeElement = document.body;
globalThis.document = document;
globalThis.window = globalThis;
globalThis.ontouchstart = null;
Object.defineProperty(globalThis, "navigator", { value: { maxTouchPoints: 5 }, configurable: true });
globalThis.theirs = [];
const tick = () => new Promise((r) => setTimeout(r, 0));

// ── the remote: what it received, as text ───────────────────────────────────────────────────────────
const remote = { text: "", keys: [] };
function received(keysym) {
    remote.keys.push(keysym);
    if (keysym === BACKSPACE) remote.text = [...remote.text].slice(0, -1).join("");
    else if (keysym === 0xff0d) remote.text += "\n";
    else if (keysym === 0xff09) remote.text += "\t";
    else remote.text += String.fromCodePoint(keysym >= 0x01000000 ? keysym & 0xffffff : keysym);
}
const typedChars = () => remote.keys.filter((k) => k !== BACKSPACE)
    .map((k) => String.fromCodePoint(k >= 0x01000000 ? k & 0xffffff : k)).join("");

// ── a phone keyboard: Android's composing region, as Gboard drives it through Chrome ─────────────────
function keyboardOn(f, emit) {
    const k = {
        composing: false, start: 0, end: 0,
        edit(start, end, text, inputType, isComposing) {
            emit({ type: "beforeinput", inputType, data: text, isComposing });
            f._value = f._value.slice(0, start) + text + f._value.slice(end);
            f.selectionStart = f.selectionEnd = start + text.length;
            emit({ type: "input", inputType, data: text, isComposing });
        },
        // setComposingText: the composing region becomes `text` (a new word starts at the caret)
        compose(text) {
            if (!k.composing) {
                k.composing = true;
                k.start = k.end = f.selectionStart;
                emit({ type: "compositionstart" });
            }
            k.edit(k.start, k.end, text, "insertCompositionText", true);
            k.end = k.start + text.length;
        },
        // setComposingRegion over text already in the field, then a new text for it: a suggestion or an autocorrection
        rewrite(start, end, text) {
            if (!k.composing) {
                k.composing = true;
                emit({ type: "compositionstart" });
            }
            k.start = start;
            k.end = end;
            k.compose(text);
        },
        finish() {
            if (!k.composing) return;
            k.composing = false;
            emit({ type: "compositionend" });
        },
        commit(text) {                                  // commitText outside a composition: a space, a symbol, an emoji
            const at = f.selectionStart;
            k.edit(at, at, text, "insertText", false);
        },
        backspace() {
            const at = f.selectionStart;
            if (at > 0) k.edit(at - 1, at, "", "deleteContentBackward", false);
        },
    };
    return k;
}
const ime = keyboardOn(field, (e) => dispatch(field, e));

// noVNC 1.6's keyInput(), restated: the field's old value against its new one, from the first difference on.
function novncWay(edits) {
    const f = { _value: "_".repeat(99), selectionStart: 99, selectionEnd: 99 };
    let last = f._value;
    let out = "";
    const k = keyboardOn(f, (e) => {
        if (e.type !== "input") return;
        const now = f._value;
        let inputs = now.length - last.length;
        let backs = inputs < 0 ? -inputs : 0;
        for (let i = 0; i < Math.min(now.length, last.length); i++) {
            if (now[i] !== last[i]) { inputs = now.length - i; backs = last.length - i; break; }
        }
        out += "\b".repeat(backs) + now.slice(now.length - Math.max(inputs, 0));
        last = now;
    });
    edits(k, f);
    return out;
}

// ── the module, imported as the viewer imports it ────────────────────────────────────────────────────
const UI = (await import(pathToFileURL(path.join(root, "app", "ui.js")).href)).default;
UI.rfb = { sendKey: (keysym) => received(keysym) };
field.addEventListener("input", UI.keyInput);           // ui.js started first: its own handler is on the field
await import(pathToFileURL(path.join(root, "app", "browser42-keyboard.js")).href);
field.addEventListener("input", UI.keyInput);           // ui.js starting after: it adds UI.keyInput, which is ours
const b42 = globalThis.__b42keyboard;

let cases = 0;
async function check(name, fn) {
    remote.text = "";
    remote.keys = [];
    await fn();
    await tick();
    assert.ok(!typedChars().includes("_"), `${name}: a «_» went out`);
    assert.ok(!typedChars().includes(FILLER), `${name}: a filler character went out`);
    cases++;
}

await check("the module took the field", async () => {
    assert.equal(b42.typing.taken, true);
    assert.equal(field.listeners.filter((l) => l.type === "input").length, 1, "one input handler, the module's");
    for (const [name, v] of [["autocorrect", "off"], ["autocomplete", "off"], ["autocapitalize", "off"], ["spellcheck", "false"]]) {
        assert.equal(field.attrs[name], v, name);
    }
    UI.keyboardinputReset();                            // noVNC's own call at its start
    assert.equal(field.value, FILLER.repeat(32));
    field.focus();
});

await check("a word composed letter by letter goes out once", async () => {
    for (const w of ["7", "71", "712"]) ime.compose(w);
    ime.finish();
    await tick();
    assert.equal(remote.text, "712");
    assert.equal(field.value, FILLER.repeat(32), "the field starts over once the word is done");
});

await check("the owner's password, replayed: the keyboard rewrites a word it took the filler into", async () => {
    // The keyboard's word is the 8 filler characters before it and «712»; it empties that word, then writes it as
    // the 8 characters it took and «ac712». Under noVNC's own diff and «_» filler, the same edits type «_» —
    // the tail of the owner's photo, «712________ac712».
    const edits = (k, f) => {
        for (const w of ["7", "71", "712"]) k.compose(w);
        const end = f.selectionStart;
        const fill = f._value[end - 4];
        k.rewrite(end - 11, end, "");
        k.compose(fill.repeat(8) + "ac712");
        k.finish();
    };
    assert.ok(novncWay(edits).endsWith("________ac712"), "noVNC's own diff sends the filler as typed «_»");
    edits(ime, field);
    await tick();
    assert.equal(remote.text, "ac712");
    assert.equal(typedChars(), "712ac712");
});

await check("a word deleted with the filler before it takes back only the word", async () => {
    // deleteSurroundingText over the word and 8 filler characters, in one edit, then the keyboard's new word
    remote.text = "xyz";
    for (const w of ["7", "71", "712"]) ime.compose(w);
    ime.finish();
    const end = field.selectionStart;
    ime.edit(end - 11, end, "", "deleteContentBackward", false);
    ime.commit("ac712");
    await tick();
    assert.equal(remote.text, "xyzac712");
});

await check("autocorrect at the space retypes only the word", async () => {
    for (const w of ["t", "te", "teh"]) ime.compose(w);
    ime.rewrite(field.selectionStart - 3, field.selectionStart, "the");
    ime.finish();
    ime.commit(" ");
    await tick();
    assert.equal(remote.text, "the ");
});

await check("Hebrew, and an emoji as one key", async () => {
    for (const w of ["ש", "של", "שלו", "שלום"]) ime.compose(w);
    ime.finish();
    ime.commit(" ");
    ime.commit("👍");
    await tick();
    assert.equal(remote.text, "שלום 👍");
    assert.equal(remote.keys.length, 6);
});

await check("backspace past the field's text is one Backspace a press", async () => {
    remote.text = "abc";
    ime.backspace();
    ime.backspace();
    await tick();
    assert.equal(remote.text, "a");
    assert.equal(field.value, FILLER.repeat(32), "the filler is whole again after each press");
});

await check("a tap on the screen ends the word: its correction cannot retype it at the new caret", async () => {
    for (const w of ["7", "71"]) ime.compose(w);
    const canvas = new globalThis.HTMLCanvasElement();
    dispatch(canvas, { type: "touchstart", touches: [{ clientX: 50, clientY: 50 }] });
    dispatch(canvas, { type: "touchend", changedTouches: [{ clientX: 51, clientY: 50 }] });
    await tick();
    assert.equal(ime.composing, false, "the composition ended with the tap");
    assert.equal(field.value, FILLER.repeat(32));
    assert.equal(document.activeElement, field, "the keyboard stays up");
    ime.compose("2");
    ime.finish();
    await tick();
    assert.equal(remote.text, "712");
});

await check("a key noVNC sends itself starts the field over", async () => {
    for (const w of ["a", "ab"]) ime.compose(w);
    ime.finish();
    dispatch(field, { type: "keydown", key: "Enter", keyCode: 13, isComposing: false });
    await tick();
    assert.equal(field.value, FILLER.repeat(32));
    assert.equal(remote.text, "ab");
});

await check("noVNC's own diff never ran, and the diagnosis holds no typed text", async () => {
    assert.deepEqual(globalThis.theirs, []);
    const seen = JSON.stringify(b42);
    for (const word of ["712", "ac712", "שלום"]) assert.ok(!seen.includes(word), `the diagnosis shows «${word}»`);
});

console.log(`${cases} cases ok`);
