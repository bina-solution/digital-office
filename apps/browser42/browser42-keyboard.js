// browser42-keyboard.js — typing on a phone, into a screen made of pixels (DGO-575).
//
// THE DEFECT, MEASURED. The office view is noVNC 1.6: the remote desktop is drawn as PIXELS, so
// tapping a field in it is a click on a <canvas>, and a canvas has no input to focus — the phone's
// keyboard never opens. noVNC opens it from exactly two doors, and both are one call:
//   app/ui.js  showVirtualKeyboard()  ->  focuses #noVNC_keyboardinput (inside the user's gesture)
//              toggleVirtualKeyboard()      the toolbar button #noVNC_keyboard_button calls
// and both sit inside the control bar — which noVNC ITSELF closes two seconds after connecting
// (`UI.closeControlbar`, ui.js) and which collapses to a 12px handle. On the owner's phone
// (2026-10-14, DGO-575's screenshot) the bar was collapsed, so neither door was in view: he tapped a
// field and nothing happened, with no way to ask for the keyboard.
//
// WHAT THIS ADDS — touch devices only, so the agent's own Chromium and every screenshot of it are
// unchanged (and `UI.showVirtualKeyboard()` is itself a no-op off a touch device):
//
//   1. A TAP ON THE SCREEN OPENS THE KEYBOARD. The tap is still forwarded to the remote by noVNC, so
//      it also focuses the field that was tapped; `showVirtualKeyboard()` then focuses the keyboard
//      input inside the same user gesture, which is what a browser requires before it will raise a
//      keyboard — and noVNC keeps that focus (`onfocusVirtualKeyboard` turns `rfb.focusOnClick` off),
//      so typing continues to land in the remote field.
//      A DRAG IS NOT A TAP: moving the desktop, scrolling or a long press must open nothing, so a
//      touch is classified by distance and duration before it counts.
//   2. A KEYBOARD BUTTON THAT IS NOT IN THE CONTROL BAR, so it is reachable while the bar is
//      collapsed — the same `UI.toggleVirtualKeyboard()` the toolbar's button calls, drawn under the
//      bar's own handle and hidden while the bar is open (there the toolbar's button is in view).
//   3. TYPING THAT SENDS WHAT WAS TYPED, AND NOTHING ELSE (the owner's msg 2508: «כל הזמן נכנסים לי
//      תווים שלא הקלדתי» — a Google password field reading «712________ac712»).
//      THE DEFECT, MEASURED in browser42-browser-hp: noVNC's keyboardinputReset() fills the field
//      with 99 «_» so backspace has something to delete, and keyInput() sends the difference between
//      the field's old and new value. «_» is a letter to a phone keyboard, so the keyboard takes the
//      filler into the word it is editing; when it rewrites that word (autocorrect, a suggestion, a
//      composition) the difference starts inside the filler, and the filler goes out as typed «_».
//      THE FIX. The field is filled with zero-width spaces instead (U+200B: a word break to every
//      keyboard, as Guacamole's text input does), and a filler character is never sent, whatever
//      the keyboard does with it. Each change is read against what this module sent since the field
//      was last emptied (not against the filler): the common start stays, the rest is taken back
//      with Backspace and the new rest is typed. Filler that disappears is a Backspace only when
//      the browser said it was a deletion (`beforeinput`'s inputType). The field starts over (filler
//      only) whenever no word is being composed, and when the remote's caret may have moved
//      without it — a tap on the screen, or a key noVNC sent itself (Enter, the arrows) — so a
//      correction can never reach text that is no longer at the caret. Autocorrect, autocomplete,
//      autocapitalize and spellcheck are off on the field. Hebrew and every other script go out as
//      their code points, the way noVNC's own handler sends them.
//      Why not `beforeinput` alone: for a <textarea>, getTargetRanges() is empty and composition
//      edits cannot be cancelled, so the replaced range can only be read from the value.
//      test_keyboard.mjs replays a phone keyboard's edits against this file.
//
// Injected into noVNC's viewer by start-browser.sh (4b), the same way browser-navigation.js and
// browser-clipboard.js are — see context/dgo/browser42-cli.md.

import UI from "./ui.js";
import KeyTable from "../core/input/keysym.js";
import keysyms from "../core/input/keysymdef.js";

const KEYBOARD_INPUT = "noVNC_keyboardinput";
const TAP_MAX_MS = 900;     // a tap, not a press-and-hold
const TAP_MAX_PX = 12;      // a tap, not a drag across the desktop
const FILLER = "\u200B";    // zero-width space: what backspace deletes, never a letter of a word, never sent
const FILLER_LEN = 32;      // enough for a held backspace between two starts-over
const QUIET = { autocorrect: "off", autocomplete: "off", autocapitalize: "off", spellcheck: "false" };

const isTouch = ("ontouchstart" in window) || (navigator.maxTouchPoints || 0) > 0;

// Diagnosis surface, in the shape browser-clipboard.js uses: this module's real gesture happens on
// the owner's phone, where nothing here can be observed from the server — so it reports what it did
// where a test, or his devtools console, can read it.
const state = { attached: false, isTouch, taps: 0, drags: 0, opens: 0, focused: null, lastError: null };
window.__b42keyboard = state;

// The screen itself — not the control bar, not our button. noVNC builds its canvas on connect and
// replaces it on reconnect, so this is asked of the event rather than captured at load.
function isScreen(target) {
    return target instanceof HTMLCanvasElement
        && target.closest("#noVNC_container, #noVNC_screen") !== null;
}

function openKeyboard() {
    try {
        const input = document.getElementById(KEYBOARD_INPUT);
        if (input && typing.taken && document.activeElement === input) {
            restart(input);                             // already open: the tap moved the remote's caret
        } else {
            UI.showVirtualKeyboard();                   // noVNC's own door, unchanged
            state.opens++;
        }
        state.focused = document.activeElement ? document.activeElement.id : null;
    } catch (err) {
        state.lastError = String(err);
    }
    paint();
}

// ── typing (3) ────────────────────────────────────────────────────────────────────────────────────
// What went out since the field last started over. Kept here and never in `state`: it may be a
// password. Between two keyboard edits the field's value is the filler followed by exactly this.
let sent = "";
const typing = { taken: false, filler: 0, composing: false, inputType: "", typed: 0, backspaces: 0, starts: 0 };
state.typing = typing;

function startOver(input) {
    input.value = FILLER.repeat(FILLER_LEN);
    sent = "";
    typing.filler = FILLER_LEN;
    try {
        input.setSelectionRange(FILLER_LEN, FILLER_LEN);    // the caret after the filler, where backspace finds it
    } catch (err) {
        // a field with no caret API: the keyboard puts the caret at the end itself
    }
    typing.starts++;
}

// The remote's caret is no longer where the field's text was typed. A word being composed is ended
// first — blur and focus inside the tap's own gesture, so the keyboard stays up — or the keyboard
// would go on composing it and its correction would retype the word at the new caret.
function restart(input) {
    if (typing.composing) {
        input.blur();
        input.focus();          // its focus handler starts the field over, or compositionend's does
    } else {
        startOver(input);
    }
}

function key(keysym, code) {
    UI.rfb.sendKey(keysym, code);
}

function backspace(n) {
    for (let i = 0; i < n; i++) key(KeyTable.XK_BackSpace, "Backspace");
    typing.backspaces += n;
}

function type(text) {
    for (const ch of text) {                            // by code point, so an emoji is one key
        if (ch === "\n") key(KeyTable.XK_Return, "Enter");
        else if (ch === "\t") key(KeyTable.XK_Tab, "Tab");
        else key(keysyms.lookup(ch.codePointAt(0)));
        typing.typed++;
    }
}

function onBeforeInput(e) {
    typing.inputType = e.inputType || "";
}

function onInput(e) {
    const input = e.target;
    const inputType = typing.inputType;
    typing.inputType = "";
    const composing = typing.composing || Boolean(e.isComposing);
    if (!UI.rfb) {                                      // not connected: there is no one to send it to
        if (!composing) startOver(input);
        return;
    }
    const value = input.value;
    const text = value.split(FILLER).join("");
    const filler = value.length - text.length;
    let same = 0;
    while (same < sent.length && same < text.length && sent[same] === text[same]) same++;
    const lead = same > 0 ? sent.charCodeAt(same - 1) : 0;
    if (lead >= 0xD800 && lead <= 0xDBFF) same--;      // never half a surrogate pair
    let back = [...sent.slice(same)].length;
    // Backspace past the field's text: the browser says it deleted, and only filler went — one
    // Backspace for the one press, however much filler the keyboard took. Filler that goes with
    // text, or in a rewrite, deleted nothing on the remote. (No inputType at all: a browser with no
    // beforeinput, where filler gone with the text unchanged is the best reading.)
    const deleting = inputType ? inputType.startsWith("delete") : true;
    if (deleting && text === sent && filler < typing.filler) back = 1;
    backspace(back);
    type(text.slice(same));
    sent = text;
    typing.filler = filler;
    if (!composing) startOver(input);
}

// A key noVNC's Keyboard sent itself (Enter, Tab, the arrows, a hardware keyboard's letters): it
// cancels the key, so the field never sees it, and the remote's caret may have moved without it.
function onKeyDown(e) {
    const input = e.target;
    if (!input || input.id !== KEYBOARD_INPUT) return;
    if (e.isComposing || e.keyCode === 229 || e.key === "Unidentified" || e.key === "Process") return;
    setTimeout(() => { if (!typing.composing) startOver(input); }, 0);
}

function takeTyping(input) {
    // noVNC's own handler goes, wherever ui.js is in its start: listening already, it is removed
    // here; starting later, it adds UI.keyInput, which is this one by then (an EventTarget keeps
    // one listener for a function added twice).
    const theirs = UI.keyInput;
    UI.keyInput = onInput;
    UI.keyboardinputReset = () => startOver(input);
    if (theirs && theirs !== onInput) input.removeEventListener("input", theirs);
    input.addEventListener("input", onInput);
    input.addEventListener("beforeinput", onBeforeInput);
    input.addEventListener("compositionstart", () => { typing.composing = true; });
    input.addEventListener("compositionend", () => {
        typing.composing = false;
        setTimeout(() => { if (!typing.composing) startOver(input); }, 0);
    });
    input.addEventListener("focus", () => { if (!typing.composing) startOver(input); });
    document.addEventListener("keydown", onKeyDown, true);
    for (const [name, value] of Object.entries(QUIET)) input.setAttribute(name, value);
    startOver(input);
    typing.taken = true;
}

let down = null;

function onTouchStart(e) {
    down = null;
    if (e.touches.length !== 1 || !isScreen(e.target)) return;
    const t = e.touches[0];
    down = { x: t.clientX, y: t.clientY, at: Date.now() };
}

function onTouchEnd(e) {
    const started = down;
    down = null;
    if (!started) return;
    const t = e.changedTouches && e.changedTouches[0];
    if (!t) return;
    const moved = Math.hypot(t.clientX - started.x, t.clientY - started.y);
    if (moved > TAP_MAX_PX || Date.now() - started.at > TAP_MAX_MS) {
        state.drags++;
        return;
    }
    state.taps++;
    openKeyboard();
}

// ── the button ────────────────────────────────────────────────────────────────────────────────────
// Positioned under the control bar's handle, on the same edge the bar lives on, so it reads as part
// of the viewer's own controls and covers neither the remote's window buttons (top right) nor its
// tab strip (top).
function paint() {
    const el = document.getElementById("b42kb_button");
    if (!el) return;
    const active = document.activeElement && document.activeElement.id === KEYBOARD_INPUT;
    state.focused = active ? KEYBOARD_INPUT : null;
    el.style.opacity = active ? "1" : ".7";
    el.style.background = active ? "rgba(46,125,50,.85)" : "rgba(20,20,20,.5)";
}

function syncButton() {
    const el = document.getElementById("b42kb_button");
    if (!el) return;
    const bar = document.getElementById("noVNC_control_bar");
    const connected = document.documentElement.classList.contains("noVNC_connected");
    el.style.display = (connected && !(bar && bar.classList.contains("noVNC_open"))) ? "block" : "none";
}

// The office's language, read as bina-lang.js reads it: ?lang, then the <meta name="bina-lang"> the console puts in every
// page it frames, then this browser's last choice. noVNC's own <html lang="en"> is not the office's, so a page that names
// none stays Hebrew, as it always was (EXW's English crawl read this button's two Hebrew names, DGO-3868).
function officeLang() {
    const known = (v) => (typeof v === "string" && /^(he|en)$/i.test(v) ? v.toLowerCase() : "");
    let v = "";
    try { v = known(new URLSearchParams(window.location.search).get("lang")); } catch (e) { /* no location */ }
    try { v = v || known(document.querySelector('meta[name="bina-lang"]').getAttribute("content")); } catch (e) { /* no meta */ }
    try { v = v || known(window.localStorage.getItem("bina.lang")); } catch (e) { /* no storage */ }
    return v || "he";
}
const L = (he, en) => (officeLang() === "en" ? en : he);   // the office's L(he, en), for this one vendor page

function addButton() {
    if (document.getElementById("b42kb_button")) return;
    const el = document.createElement("img");
    el.id = "b42kb_button";
    el.src = "app/images/keyboard.svg";
    el.alt = L("מקלדת", "Keyboard");
    el.title = L("מקלדת הטלפון", "Phone keyboard");
    el.style.cssText = "position:fixed;left:3px;top:50%;margin-top:32px;width:38px;height:38px;"
        + "padding:6px;box-sizing:border-box;border-radius:9px;z-index:9999;cursor:pointer;"
        + "background:rgba(20,20,20,.5);opacity:.7;-webkit-tap-highlight-color:transparent";
    el.addEventListener("click", (e) => {
        e.preventDefault();
        UI.toggleVirtualKeyboard();
        paint();
    });
    document.body.appendChild(el);
    syncButton();
}

function attach() {
    addButton();
    const input = document.getElementById(KEYBOARD_INPUT);
    if (input) {
        input.addEventListener("focus", paint);
        input.addEventListener("blur", paint);
        takeTyping(input);
    }
    // The bar can be collapsed or dragged out at any moment; whether our button belongs on screen
    // follows it rather than being decided once.
    const bar = document.getElementById("noVNC_control_bar");
    if (bar && window.MutationObserver) {
        new MutationObserver(syncButton).observe(bar, { attributes: true, attributeFilter: ["class"] });
    }
    const root = document.documentElement;
    if (root && window.MutationObserver) {
        new MutationObserver(syncButton).observe(root, { attributes: true, attributeFilter: ["class"] });
    }
    document.addEventListener("touchstart", onTouchStart, true);
    document.addEventListener("touchend", onTouchEnd, true);
    state.attached = true;
}

if (isTouch) attach();
