#!/usr/bin/env node
// phone-fit — nothing on Azaria's screen sticks out, at any phone width or text size (DGO-2575).
//
//   node apps/azaria/tools/phone-fit.mjs                       every width × every text size × every state
//   node apps/azaria/tools/phone-fit.mjs --widths 384 --scales 1 --shots DIR      one profile, with its pictures
//   node apps/azaria/tools/phone-fit.mjs --self-test           the scan, on pages built to fail and to pass
//
// The owner, msg 1751 (2026-11-25), on the simulation of this item: the send button ran off the composer's edge, half
// of it outside the box — «אתה חייב שזה יהיה ברמה הכי גבוה במקור ושדברים כאלה לא יוכלו לקרות». The cause was a
// structure, not a width: the composer's grid sized its one column to the bar's widest content (a grid item's minimum
// is its content), so two pills that would not shrink pushed send out at the start. This check is the "cannot happen".
//
// WHAT IT RUNS. The REAL screen (apps/azaria/web, read from the checkout) in this machine's Chromium at the phone
// profile (Pixel 7's Chrome-on-Android string, touch, 2× pixels), against a stand-in /ui door with the longest things
// the screen meets: a long Hebrew title and an English one, a Claude conversation on «בלי הרשאות» with «אקסטרה», two
// files with long names, an unbroken link in a message, a Claude conversation that is working, an Azaria conversation
// on a long local model name, a new conversation, the list, and the two Claude menus (the older models open).
// Widths 256–412 CSS px: 256 is 384 at Chrome's page zoom of 150% (Android's large text, the zoom form), 320 is the
// narrowest phone in use. Text ×1–×2: every font size the stylesheet names is multiplied (Android's large text, the
// text form — this Chromium's own autosizer does not scale a mobile page in headless mode, measured 2026-11-25).
//
// WHAT IT SCANS, per state: every rendered element (not display:none, not visibility:hidden, not inside an SVG) and
// every piece of text. A finding is
//   · page   — the page itself scrolls sideways;
//   · screen — an element past the viewport's left or right edge;
//   · box    — an element past the box of an ancestor, sideways or (inside the nearest vertical scroller) up/down;
//   · text   — text past its own box where nothing clips it.
// A sideways scroller BY DESIGN ends the climb sideways — code (`.md pre`) and a table (`.md .tbl`) keep their lines
// and scroll inside their own box; that box must still fit. Every other scroller (the thread, the list, a sheet) scrolls
// up and down only, and anything wider than it is a finding. A state with fewer than 40 elements, or without what it
// opens (send, the sheet, the list), FAILS: a scan of nothing is not a pass.
//
// Not covered: markdown (the screen's vendor markdown-it is fetched at the image build, so answers here are its plain
// fallback), the desktop widths (the phone is what broke), and a real phone's own font (the text sizes cover a wider one).
// Exit 0 when every scan is clean, 1 on a finding or a scan of nothing, 2 when it cannot run (no Chromium).

import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const UA = "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Mobile Safari/537.36";
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : d; };
const WEB = path.resolve(arg("--web", path.join(HERE, "..", "web")));
const WIDTHS = arg("--widths", "256,320,360,384,412,1024").split(",").map(Number);
const SCALES = arg("--scales", "1,1.3,1.6,2").split(",").map(Number);
const SHOTS = arg("--shots", "");
const HEIGHT = Number(arg("--height", "844"));
// --lang en: the screen as an office in that language serves it — `<html lang dir>` and `<meta name="bina-lang">`, which
// the door writes into the page from the office's locale.json (adapter/ui.mjs pageHTML, DGO-3321). Without it, the page
// as the file has it (Hebrew).
const LANG = arg("--lang", "");
const LANG_DIR = { he: "rtl", en: "ltr" };
if (LANG && !LANG_DIR[LANG]) { console.error(`phone-fit: --lang ${LANG}: the office has he and en`); process.exit(2); }
const SIDEWAYS = [".md pre", ".md .tbl"];

// ── the stand-in door: what Azaria's /ui door answers, with the longest things the screen meets ─────────────────────
const DOOR = String.raw`(() => {
  const now = () => new Date().toISOString();
  const claude = (id, title, more) => ({ id, engine: "claude", app: "bina-claude", app_key: null, title, running: false, updated_at: now(), turns: 2,
    model: { provider: "anthropic", model: "claude-opus-5-5" }, model_label: "Opus 5.5", preset: "claude-desktop", effort: "xhigh", permissions: "bypassPermissions", ...more });
  // each Claude conversation with the ring beside its run mode (DGO-2575): one under 80%, one past it
  const rows = [
    claude("local_fit1", "חיבורים ומפתחות איטיים בכל המשרדים, והקישור למשבצת הסופית של ה-SMS", { context: { used: 412003, window: 1000000 } }),
    claude("local_fit2", "Fix the SMS tile link and prove it with screenshots on every phone we have", { running: true, model: { provider: "anthropic", model: "claude-sonnet-5-5" }, effort: "max", permissions: "acceptEdits", context: { used: 950000, window: 1000000 } }),
    { id: "az_fit3", engine: "azaria", title: "סיכום יומי של כל הפריטים הפתוחים בלוח המשרד, לפי אחראי", running: false, updated_at: now(), turns: 3,
      model: { provider: "ollama", model: "qwen3-coder-30b-a3b-instruct-q4_K_M" }, model_label: "qwen3-coder-30b-a3b-instruct-q4_K_M" },
    // working, with one message going in and three that wait (DGO-3521)
    { id: "az_fit4", engine: "azaria", title: "ארבע הודעות בתור", running: true, updated_at: now(), turns: 1, model: { provider: "ollama", model: "qwen3" }, model_label: "qwen3",
      queue: 4, queue_items: [{ id: "q1", placement: "steering", text: "תעצור את הבנייה של וינדוס ותתחיל מאנדרואיד, זה דחוף יותר עכשיו", files: 0 },
        { id: "q2", placement: "queued", text: "ואחרי זה תבדוק למה הקישור " + "https://examplex.digital-office.co.il/a/azaria/sessions/".repeat(2) + " לא נפתח", files: 2 },
        { id: "q3", placement: "queued", text: "", files: 1 }, { id: "q4", placement: "queued", text: "ותעדכן אותי", files: 0 }] },
  ];
  const LINK = "https://examplex.digital-office.co.il/a/azaria/sessions/local_fit1/messages?limit=400&app=bina-claude&from=the-owners-phone";
  const events = {
    local_fit1: [{ type: "turn.start", seq: 1 }, { type: "user", seq: 2, text: "ותתקן פה ותתן לי את הקישור למשבצת הסופית שעובדת " + LINK },
                 { type: "assistant", seq: 3, text: "הקישור: " + LINK + " — והמשבצת עובדת." }, { type: "turn.end", seq: 4, reason: "done" }],
    local_fit2: [{ type: "turn.start", seq: 1 }, { type: "user", seq: 2, text: "Fix the SMS tile link" }],
    az_fit4: [{ type: "turn.start", seq: 1 }, { type: "user", seq: 2, text: "תבנה את הגרסה" }],
    az_fit3: [{ type: "turn.start", seq: 1 }, { type: "user", seq: 2, text: "סכם לי את היום" },
              // a step of each shape, opened (DGO-4001): a long command that failed on a long line, an edit, forty lines
              { type: "tool.call", seq: 21, id: "t1", name: "Bash", args: { command: "cd /workspace/office && ./dgo project-pln tasks list --mine --state started --json | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))'" } },
              { type: "tool.result", seq: 22, id: "t1", ok: false, text: "json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0) " + "/workspace/office/apps/project-pln/hooks/tasks:".repeat(6) + "\nהפקודה נכשלה" },
              { type: "tool.call", seq: 23, id: "t2", name: "Edit", args: { file_path: "/workspace/office/apps/azaria/web/a-long-folder-name/app.css", old_string: ".tools li{display:flex;gap:8px;align-items:center;color:var(--muted)}", new_string: ".tools li{display:block}" } },
              { type: "tool.result", seq: 24, id: "t2", ok: true, text: "The file has been updated." },
              { type: "tool.call", seq: 25, id: "t3", name: "Bash", args: { command: "seq 40" } },
              { type: "tool.result", seq: 26, id: "t3", ok: true, text: Array.from({ length: 40 }, (_, i) => String(i + 1)).join("\n") }, { type: "assistant", seq: 3, text: "שלושה פריטים פתוחים." }, { type: "turn.end", seq: 4, reason: "done" }],
  };
  const claudes = [{ id: "bina-claude", key: "", title: null, declared: true, installed: true, signed_in: true, active: 0, catalog: null,
                     composer: { model: "claude-opus-5-5", effort: "xhigh", mode: "bypassPermissions" } }];
  // the Claude Desktops of LINKED offices (msg 3367): seen on the new conversation's screen, opened on their own office
  const remote_claudes = [
    { id: "bina-claude.portable-ubuntu", key: "", title: null, declared: true, installed: true, signed_in: true, remote: true, office: "portable-ubuntu", office_name: "הדל הישן" },
    { id: "bina-claude.exampleu", key: "", title: null, declared: true, installed: true, signed_in: false, remote: true, office: "exampleu", office_name: "דוגמה ראשי" },
  ];
  const azaria = { default: { provider: "ollama", model: "qwen3-coder-30b-a3b-instruct-q4_K_M", label: "qwen3-coder-30b-a3b-instruct-q4_K_M" }, groups: [] };
  const say = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }));
  const real = window.fetch.bind(window);
  window.fetch = async (u, o = {}) => {
    const url = new URL(String(u), document.baseURI), p = url.pathname.replace(/^.*\/ui\//, ""), m = (o.method || "GET").toUpperCase();
    if (!/\/ui\//.test(url.pathname)) return real(u, o);
    if (p === "sessions" && m === "GET") return say({ sessions: rows.map((r) => ({ ...r, updated_at: now() })), engines: {} });
    if (p === "models") return say({ azaria, claude: claudes[0], claudes, remote_claudes, computers: {} });
    if (p === "providers") return say({ cloud: [], local: [], claude: claudes[0], claudes, remote_claudes, keys_read: true });
    const mm = /^sessions\/([^/]+)\/messages$/.exec(p);
    if (mm && m === "GET") { const id = decodeURIComponent(mm[1]); const r = rows.find((x) => x.id === id);
      return say({ id, engine: r ? r.engine : "claude", app: r && r.app, events: (events[id] || []).map((e) => ({ ...e, at: now() })), more: false,
                   ...(r && r.context ? { context: r.context } : {}) }); }
    return say(m === "POST" ? { accepted: true } : {});
  };
  window.EventSource = class { constructor() { this.readyState = 1; } addEventListener() {} close() {} };
})();`;

// ── in the page: reach a state, then scan it ───────────────────────────────────────────────────────────────────────
const PAGE = String.raw`
window.__fit = (() => {
  const SIDEWAYS = __SIDEWAYS__;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (fn, what, ms = 6000) => { const t = Date.now(); for (;;) { const v = fn(); if (v) return v; if (Date.now() - t > ms) throw new Error("not reached: " + what); await sleep(60); } };
  // a word of the screen in the language it is shown in (its runtime's L; a page without one is Hebrew)
  const say = (he, en) => (typeof window.L === "function" ? window.L(he, en) : he);
  const name = (el) => {
    const one = (e) => e.tagName.toLowerCase() + (e.id ? "#" + e.id : "") + [...e.classList].slice(0, 2).map((c) => "." + c).join("") + (e.dataset && e.dataset.act ? '[data-act="' + e.dataset.act + '"]' : "");
    const out = [one(el)];
    for (let p = el.parentElement, i = 0; p && p !== document.body && i < 2; p = p.parentElement, i++) out.unshift(one(p));
    return out.join(" > ");
  };
  const shown = (el) => { const cs = getComputedStyle(el); return cs.visibility !== "hidden" && cs.visibility !== "collapse" && el.getClientRects().length > 0; };
  const clipsX = (cs) => cs.overflowX !== "visible";
  const scrollsY = (cs) => cs.overflowY === "auto" || cs.overflowY === "scroll";
  const sideways = (el) => SIDEWAYS.some((s) => el.matches(s));
  function scan() {
    const vw = document.documentElement.clientWidth, out = [], E = 0.5;
    let n = 0, texts = 0;
    const de = document.scrollingElement || document.documentElement;
    if (de.scrollWidth > vw + 1) out.push({ kind: "page", what: "the page", by: de.scrollWidth - vw, side: "sideways" });
    for (const el of document.body.querySelectorAll("*")) {
      if (el.closest("svg") && el.tagName.toLowerCase() !== "svg") continue;
      if (el.matches("script,style,template,datalist,option") || !shown(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 0.5 && r.height < 0.5) continue;
      if (el.classList.contains("sr")) continue;
      n++;
      // past the screen: what no ancestor clips (a clipped part is not drawn; the clipping box answers for itself)
      let clipped = false;
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) if (clipsX(getComputedStyle(p)) || sideways(p)) { clipped = true; break; }
      if (!clipped && (r.left < -E || r.right > vw + E)) out.push({ kind: "screen", what: name(el), by: Math.max(-r.left, r.right - vw), side: r.left < -E ? "left" : "right" });
      // the nearest ancestor whose box it leaves: sideways up to a sideways scroller, up/down up to the nearest scroller.
      // A positioned box is laid out in its containing block, not its parent: the climb jumps there.
      // inline-level (text-overflow cuts it), and a plain inline box (as tall as its font, not its line)
      const own = getComputedStyle(el), inline = /^inline/.test(own.display), plain = own.display === "inline";
      if (own.position === "fixed") continue;
      let jump = own.position === "absolute" ? el.offsetParent : null, freeX = false, stopY = false;
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        if (jump) { if (p !== jump) continue; jump = null; }
        const cs = getComputedStyle(p);
        if (cs.display === "contents") continue;
        // a scroller's content may run past it in the direction it scrolls
        if (scrollsY(cs)) stopY = true;
        const q = p.getBoundingClientRect();
        // words cut with «…» by the box that holds them are its design, not a spill
        const ellipsis = inline && clipsX(cs) && cs.textOverflow === "ellipsis";
        // an inline box is as tall as its font's ascent and descent, not its line: up/down it is the line that counts
        const dx = freeX || ellipsis || sideways(p) ? 0 : Math.max(q.left - r.left, r.right - q.right), dy = stopY || plain ? 0 : Math.max(q.top - r.top, r.bottom - q.bottom);
        if (dx > E || dy > E) { out.push({ kind: "box", what: name(el), by: Math.max(dx, dy), side: dx > E ? (q.left - r.left > E ? "left" : "right") : (q.top - r.top > E ? "top" : "bottom"), past: name(p) }); break; }
        if (ellipsis) freeX = true;
        if (sideways(p) || (stopY && freeX) || cs.position === "fixed") break;
        if (cs.position === "absolute") jump = p.offsetParent;
      }
    }
    // text past its own box where nothing clips it
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let t = walk.nextNode(); t; t = walk.nextNode()) {
      if (!t.nodeValue.trim()) continue;
      const host = t.parentElement;
      if (!host || host.closest("svg,script,style,template,textarea") || !shown(host)) continue;
      let box = host, clipped = false;
      for (; box && box !== document.body; box = box.parentElement) {
        const cs = getComputedStyle(box);
        if (clipsX(cs) || sideways(box)) { clipped = true; break; }
        if (!/^inline/.test(cs.display) || cs.display === "inline-block" || cs.display === "inline-flex" || cs.display === "inline-grid") break;
      }
      if (clipped || !box || box === document.body) continue;
      texts++;
      const rg = document.createRange(); rg.selectNodeContents(t);
      const q = box.getBoundingClientRect();
      for (const tr of rg.getClientRects()) {
        if (tr.width < 0.5) continue;
        // up/down: a line's glyphs may pass a tight line-height by a pixel or two; past that, a box too short for its words
        const dx = Math.max(q.left - tr.left, tr.right - q.right), off = Math.max(-tr.left, tr.right - vw), dy = Math.max(q.top - tr.top, tr.bottom - q.bottom);
        if (dx > 1 || off > 1 || dy > 2) {
          out.push({ kind: "text", what: name(box) + " «" + t.nodeValue.trim().slice(0, 24) + "»", by: Math.max(dx, off, dy > 2 ? dy : 0),
                     side: dx > 1 || off > 1 ? (tr.left < q.left ? "left" : "right") : (tr.top < q.top ? "top" : "bottom") });
          break;
        }
      }
    }
    // a control laid over its own container's words (placed absolutely, like a row's «⋯»): the words under it are hidden.
    // What a word shows is its part inside every box that clips it.
    const seen = (t, rc) => {
      let l = rc.left, r = rc.right, tp = rc.top, b = rc.bottom;
      for (let p = t.parentElement; p && p !== document.body; p = p.parentElement) {
        if (getComputedStyle(p).overflowX === "visible") continue;
        const q = p.getBoundingClientRect(); l = Math.max(l, q.left); r = Math.min(r, q.right); tp = Math.max(tp, q.top); b = Math.min(b, q.bottom);
      }
      return { left: l, right: r, top: tp, bottom: b };
    };
    for (const el of document.body.querySelectorAll("button,a,[role=button]")) {
      const cs = getComputedStyle(el);
      if (cs.position !== "absolute" || !shown(el) || Number(cs.opacity) === 0 || el.closest(".bs-scrim")) continue;
      const host = el.offsetParent, r = el.getBoundingClientRect();
      if (!host || r.width < 1 || r.height < 1) continue;
      const w = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
      for (let t = w.nextNode(); t; t = w.nextNode()) {
        if (!t.nodeValue.trim() || el.contains(t) || !t.parentElement || !shown(t.parentElement)) continue;
        const rg = document.createRange(); rg.selectNodeContents(t);
        const hit = [...rg.getClientRects()].map((rc) => seen(t, rc)).map((v) => Math.min(Math.min(v.right, r.right) - Math.max(v.left, r.left), Math.min(v.bottom, r.bottom) - Math.max(v.top, r.top))).find((o) => o > 1);
        if (hit) { out.push({ kind: "over", what: name(el), by: hit, side: "over «" + t.nodeValue.trim().slice(0, 24) + "»" }); break; }
      }
    }
    // a row's «⋯» must stand on its TITLE's line, never on a line of its own: a phone has no hover, and a menu drawn
    // for that reason alone stood under every title as a stray three dots (the owner, group msg 3631, his own photo)
    for (const menu of document.querySelectorAll(".rowwrap .rmenu")) {
      if (!shown(menu) || Number(getComputedStyle(menu).opacity) < 0.5) continue;
      const t = menu.closest(".rowwrap")?.querySelector(".row .t");
      if (!t) continue;
      const a = menu.getBoundingClientRect(), b = t.getBoundingClientRect();
      const off = Math.abs((a.top + a.height / 2) - (b.top + b.height / 2));
      if (off > 4) out.push({ kind: "alone", what: name(menu), by: off, side: "on a line of its own" });
    }
    // the composer bar's promise (app.css): no word is cut while its line has room — a control may end in «…» only when
    // it fills a line of its own
    for (const pill of document.querySelectorAll(".cbar .pill")) {
      if (!shown(pill) || ![...pill.querySelectorAll("span,small")].some((x) => x.scrollWidth > x.clientWidth + 0.5)) continue;
      const line = pill.parentElement.getBoundingClientRect().width, w = pill.getBoundingClientRect().width;
      if (w < line - 1) out.push({ kind: "cut", what: name(pill), by: line - w, side: "its words cut with room on the line" });
    }
    return { n, texts, findings: out.map((f) => ({ ...f, by: Math.round(f.by * 10) / 10 })) };
  }
  const click = (sel) => { const b = document.querySelector(sel); if (!b) throw new Error("no " + sel); b.click(); };
  // the office's one bottom sheet (platform-base/bina-ui/bina-sheet.js, DGO-3875): the open one, never one sliding out;
  // scanned at its top height, where its content scrolls — below it the body is a window the sheet is dragged by
  const SHEET = ".bs-scrim:not(.bs-out) > .bs";
  const closeSheet = async () => { const x = document.querySelector(SHEET + ' [data-act="close"]'); if (x) x.click(); await until(() => !document.querySelector(".bs"), "the sheet closed"); };
  // what slides (the drawer, a sheet) is measured where it lands: on a busy machine a fixed pause caught it on its way,
  // and called every row of it «past the screen» — another set of rows on every run
  const settled = () => until(() => !document.getAnimations().some((a) => a.playState === "running" && a.effect?.getComputedTiming().endTime !== Infinity), "everything that moves has arrived");
  const atTop = async () => { const s = document.querySelector(SHEET); await until(() => binaSheet.state(s.parentElement), "the sheet mounted");
    for (let i = 0; i < 3 && !s.classList.contains("bs-top"); i++) { s.querySelector(".bs-grab")?.click(); await sleep(450); }
    if (!s.classList.contains("bs-top")) throw new Error("the sheet did not reach its top"); };
  const openRow = async (id) => {
    click('[data-act="drawer"]');
    await until(() => document.querySelector('.app.drawer [data-s="' + id + '"]'), "the list");
    document.querySelector('[data-s="' + id + '"]').click();
    await until(() => new URLSearchParams(location.search).get("s") === id && document.querySelector(".composer .send") && !document.querySelector(".app.drawer"), id);
    await sleep(250);
  };
  const STATES = {
    // the owner's own (msg 1751): a Claude conversation on «בלי הרשאות», nothing attached
    "claude chat": async () => {
      await until(() => document.querySelector(".composer .send") && document.querySelector('.top .ttl b')?.textContent.includes("SMS"), "the Claude conversation");
      return ".composer .send";
    },
    "claude chat, 2 files": async () => {
      const dt = new DataTransfer();
      dt.items.add(new File(["x"], "צילום-מסך-של-המשבצת-בטלפון-של-הבעלים-2026-11-25.png", { type: "image/png" }));
      dt.items.add(new File(["x"], "the-final-sms-tile-link-and-its-proof-for-every-office.pdf", { type: "application/pdf" }));
      document.querySelector(".composer").dispatchEvent(new DragEvent("drop", { dataTransfer: dt, bubbles: true, cancelable: true }));
      await until(() => document.querySelectorAll(".fchip").length === 2, "two files on the composer");
      return ".composer .send";
    },
    "model menu, older open": async () => {
      click('[data-act="cmodel"]');
      await until(() => document.querySelector(SHEET), "the model menu");
      document.querySelectorAll(SHEET + " details").forEach((d) => { d.open = true; });
      await sleep(100); await atTop();
      return SHEET;
    },
    "mode menu": async () => { await closeSheet(); click('[data-act="cmode"]'); await until(() => document.querySelector(SHEET), "the mode menu"); await atTop(); return SHEET; },
    "the list": async () => { await closeSheet(); click('[data-act="drawer"]'); await until(() => document.querySelector(".app.drawer .row"), "the list"); await sleep(300); return ".app.drawer .row"; },
    "claude working": async () => { await closeSheet(); document.querySelector('[data-act="drawer-close"]')?.click(); await until(() => !document.querySelector(".app.drawer"), "the list closed"); await openRow("local_fit2"); return ".composer .send.stop"; },
    "azaria chat": async () => { await openRow("az_fit3"); return ".composer .send"; },
    "azaria working, 4 waiting": async () => { await openRow("az_fit4"); return "#qdock .qmore"; },
    "azaria working, all 4 shown": async () => { await openRow("az_fit4"); if (!document.querySelector("#qdock .qrow:nth-child(4)")) document.querySelector("#qdock .qmore").click(); return "#qdock .qrow:nth-child(4) .qnow"; },
    // the way he looks: the row «מה נעשה בדרך», then each step under it (DGO-4001)
    "azaria chat, steps opened": async () => {
      await openRow("az_fit3");
      const row = () => document.querySelector(".tools.work");
      await until(row, "the work row");
      if (!row().classList.contains("open")) row().querySelector("button").click();
      for (let i = 0; i < 3; i++) if (row().querySelectorAll("li.st")[i].querySelector(".stbody") === null) row().querySelectorAll("li.st .stb")[i].click();
      return ".tools.work li.st:nth-child(3) .stx .more";
    },
    "new chat": async () => { click('.top [data-act="new"]'); await until(() => document.querySelector(".top .ttl b")?.textContent === say("שיחה חדשה", "New conversation"), "a new conversation"); await sleep(200); return ".composer .send"; },
    // a phone's way into a row's actions, since the «⋯» is drawn for the open row alone (group msg 3631)
    "the list, long press": async () => {
      await closeSheet(); click('[data-act="drawer"]');
      await until(() => document.querySelector(".app.drawer .row"), "the list"); await sleep(300);
      const row = [...document.querySelectorAll(".app.drawer .row")].find((r) => r.getAttribute("aria-current") !== "true") || document.querySelector(".app.drawer .row");
      row.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, clientX: 40, clientY: 40, pointerType: "touch" }));
      await sleep(620);
      row.dispatchEvent(new PointerEvent("pointerup", { bubbles: true, clientX: 40, clientY: 40, pointerType: "touch" }));
      const menu = SHEET + '[aria-label="' + say("פעולות על השיחה", "Conversation actions") + '"]';
      await until(() => document.querySelector(menu), "the row's menu after a long press");
      await sleep(200); await atTop();
      return menu;
    },
  };
  return { scan, STATES, until, names: Object.keys(STATES),
    async run(state) { const must = await STATES[state](); await until(() => document.querySelector(must), must); await sleep(150); await settled(); return scan(); } };
})();`;

// ── a page with its font sizes multiplied: Android's large text, said in the stylesheet ──────────────────────────────
const scaled = (css, k) => k === 1 ? css : css
  .replace(/(font-size\s*:\s*)(\d*\.?\d+)px/g, (_, a, v) => `${a}${+(v * k).toFixed(2)}px`)
  .replace(/(\bfont\s*:\s*(?:[a-z-]+\s+)*)(\d*\.?\d+)px/g, (_, a, v) => `${a}${+(v * k).toFixed(2)}px`);

function serve(web) {
  const files = { css: fs.readFileSync(path.join(web, "app.css"), "utf8"), js: fs.readFileSync(path.join(web, "app.js"), "utf8"),
                  html: fs.readFileSync(path.join(web, "index.html"), "utf8") };
  let index = files.html.replace(/<script src="app\/vendor\/markdown-it\.min\.js"><\/script>/, '<script src="app/fit-door.js"></script>')
    .replace("</body>", '<script src="app/fit-page.js"></script>\n</body>');
  if (LANG) index = index.replace(/<html\b[^>]*>/i, `<html lang="${LANG}" dir="${LANG_DIR[LANG]}">`)
    .replace(/<head\b[^>]*>/i, (h) => `${h}<meta name="bina-lang" content="${LANG}" data-dir="${LANG_DIR[LANG]}">`);
  const srv = http.createServer((req, res) => {
    const u = new URL(req.url, "http://x"), m = /^\/x([\d.]+)\/(.*)$/.exec(u.pathname);
    const send = (type, body) => { res.writeHead(200, { "content-type": type, "cache-control": "no-store" }); res.end(body); };
    if (u.pathname.startsWith("/self/")) return send("text/html; charset=utf-8", SELF[u.pathname.slice(6)] || "");
    if (!m) { res.writeHead(404); return res.end(); }
    const k = Number(m[1]), f = m[2];
    if (f === "" || f === "index.html") return send("text/html; charset=utf-8", index);
    if (f === "app/app.css") return send("text/css; charset=utf-8", scaled(files.css, k));
    if (f === "app/app.js") return send("text/javascript; charset=utf-8", files.js);
    if (f === "app/fit-door.js") return send("text/javascript; charset=utf-8", DOOR);
    if (f === "app/fit-page.js") return send("text/javascript; charset=utf-8", PAGE.replace("__SIDEWAYS__", JSON.stringify(SIDEWAYS)));
    res.writeHead(404); res.end();
  });
  return new Promise((r) => srv.listen(0, "127.0.0.1", () => r(srv)));
}

// ── Chromium over its own protocol (node's WebSocket; nothing to install) ───────────────────────────────────────────
function browser() {
  // UI_CHROME_BIN: a Chromium that is not on the path (Playwright's, the capture image's — scripts/refactor/office_browser.py)
  const bin = [process.env.UI_CHROME_BIN, "chromium", "chromium-browser", "google-chrome"].find((b) => b && (fs.existsSync(b) || spawnSync("which", [b]).status === 0));
  if (!bin) return null;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "phone-fit-"));
  const ch = spawn(bin, ["--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--force-dark-mode", "--remote-debugging-port=0",
                         `--user-data-dir=${dir}`, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
  const ready = new Promise((res, rej) => {
    let buf = ""; const t = setTimeout(() => rej(new Error("Chromium did not start in 60 s")), 60000);
    ch.stderr.on("data", (d) => { buf += d; const m = /ws:\/\/\S+/.exec(buf); if (m) { clearTimeout(t); res(m[0]); } });
  });
  return { ready, close: () => { ch.kill(); setTimeout(() => { try { fs.rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }); } catch { /* a slow browser still writing: its folder stays in the temp dir, the verdict is the scan's */ } }, 500); } };
}
async function cdp(wsUrl) {
  const sock = new WebSocket(wsUrl); await new Promise((r, j) => { sock.addEventListener("open", r); sock.addEventListener("error", j); });
  let id = 0; const wait = new Map();
  sock.addEventListener("message", (e) => { const m = JSON.parse(e.data); if (m.id && wait.has(m.id)) { wait.get(m.id)(m); wait.delete(m.id); } });
  const send = (method, params = {}, sessionId) => new Promise((r, j) => { const i = ++id; wait.set(i, (m) => (m.error ? j(new Error(`${method}: ${m.error.message}`)) : r(m.result)));
    sock.send(JSON.stringify({ id: i, method, params, sessionId })); });
  return { send, close: () => sock.close() };
}
async function phone(c, width) {
  const { targetId } = await c.send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await c.send("Target.attachToTarget", { targetId, flatten: true });
  const s = (m, p) => c.send(m, p, sessionId);
  await s("Emulation.setDeviceMetricsOverride", { width, height: HEIGHT, deviceScaleFactor: 2, mobile: true });
  await s("Emulation.setUserAgentOverride", { userAgent: UA, platform: "Linux armv8l" });
  await s("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
  await s("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "dark" }] });
  await s("Runtime.enable");
  const evaluate = async (expression) => {
    const r = await s("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, timeout: 30000 });
    if (r.exceptionDetails) throw new Error((r.exceptionDetails.exception && r.exceptionDetails.exception.description) || r.exceptionDetails.text);
    return r.result.value;
  };
  const go = async (url) => { await s("Page.enable"); await s("Page.navigate", { url }); await new Promise((r) => setTimeout(r, 400)); };
  const shot = async (file) => { const { data } = await s("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(file, Buffer.from(data, "base64")); };
  return { evaluate, go, shot, close: () => c.send("Target.closeTarget", { targetId }) };
}

// ── the self-test: the defect's own shape caught, its fix passed, a scan of nothing refused ─────────────────────────
// the bar three ways: as it was (an auto column, words that will not shrink), cut to fit (shrinks into «…» with room to
// wrap), and as it ships (its own column, wrap before cutting)
const SHELL = (body) => `<!doctype html><html dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{margin:0;font:14px sans-serif}.composer{border:1px solid;border-radius:24px;padding:10px;display:grid;gap:6px;margin:0 10px}
.cbar{display:flex;align-items:center;gap:6px}.ctl{display:flex;gap:6px;flex:1 1 auto}.cgo{display:flex;gap:6px;flex:none;margin-inline-start:auto}
.pill{display:inline-flex;align-items:center;white-space:nowrap;min-height:34px;padding:0 10px}.pill span{overflow:hidden;text-overflow:ellipsis}.send{width:38px;height:38px}
.cut .composer,.fix .composer{grid-template-columns:minmax(0,1fr)}.cut .ctl{min-width:0}.cut .pill{min-width:0;flex:0 1 auto}.cut .pill span{min-width:0}
.fix .cbar{flex-wrap:wrap}.fix .ctl{flex-wrap:wrap;min-width:0}.fix .pill{max-width:100%;overflow:hidden}</style></head>
<body>${body}<script src="/x1/app/fit-page.js"></script></body></html>`;
const FILL = `<i style="display:block;height:1px"></i>`.repeat(40);
const BAR = `<div class="composer"><textarea></textarea><div class="cbar"><span class="ctl"><button class="pill"><span>Opus 5.5 · אקסטרה במצב הארוך מאוד</span></button><button class="pill"><span>בלי הרשאות בכלל לעולם</span></button></span><span class="cgo"><button class="clip">📎</button><button class="send">↑</button></span></div></div>`;
const SELF = {
  defect: SHELL(FILL + BAR),
  cut: SHELL(`<div class="cut">${FILL}${BAR}</div>`),
  fixed: SHELL(`<div class="fix">${FILL}${BAR}</div>`),
  text: SHELL(FILL + `<p style="width:120px;white-space:nowrap;margin:0 10px">טקסט ארוך שלא נשבר ויוצא מהקופסה שלו</p>`),
  tall: SHELL(FILL + `<button style="display:block;width:120px;height:30px;margin:0 10px;line-height:1.6">שלוש מילים ארוכות שנשברות לשורות</button>`),
  over: SHELL(FILL + `<div style="position:relative;margin:0 10px;padding:10px"><p style="margin:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">שם ארוך מאוד של שיחה שמגיע עד הקצה של השורה ועוד</p><button style="position:absolute;inset-inline-end:4px;top:6px;width:30px;height:30px">⋯</button></div>`),
  sideways: SHELL(FILL + `<div class="md"><pre style="overflow-x:auto;margin:0 10px">${"x".repeat(400)}</pre></div>`),
  empty: SHELL(""),
};
async function selfTest(c) {
  const p = await phone(c, 360), want = [
    ["defect", (r) => r.findings.some((f) => /button\.send/.test(f.what)), "the send button past the composer is named"],
    ["cut", (r) => r.findings.some((f) => f.kind === "cut") && !r.findings.some((f) => /send/.test(f.what)), "the bar that fits by cutting words it could wrap is named"],
    ["fixed", (r) => r.findings.length === 0, "the bar as it ships has no finding"],
    ["text", (r) => r.findings.some((f) => f.kind === "text"), "text past its own box sideways is named"],
    ["tall", (r) => r.findings.some((f) => f.kind === "text" && /top|bottom/.test(f.side)), "text past a box too short for it is named"],
    ["over", (r) => r.findings.some((f) => f.kind === "over"), "a control laid over its container's words is named"],
    ["sideways", (r) => r.findings.length === 0, "code that scrolls inside its own box is not a finding"],
    ["empty", (r) => r.n < 40, "a page of nothing is counted as nothing (the run refuses it)"],
  ];
  let ok = 0;
  for (const [page, test, what] of want) {
    await p.go(`${BASE}/self/${page}`);
    const r = await p.evaluate("window.__fit.scan()");
    const pass = test(r); ok += pass;
    console.log(`  ${pass ? "ok  " : "FAIL"} ${page}: ${what} (${r.n} elements, ${r.findings.length} finding${r.findings.length === 1 ? "" : "s"}${r.findings[0] ? `: ${r.findings[0].kind} ${r.findings[0].what}` : ""})`);
  }
  await p.close();
  console.log(`self-test: ${ok} of ${want.length}`);
  return ok === want.length;
}

let BASE = "";
async function main() {
  const b = browser();
  if (!b) { console.log("phone-fit: NOT RUN — no Chromium on this machine"); process.exit(2); }
  const srv = await serve(WEB);
  BASE = `http://127.0.0.1:${srv.address().port}`;
  const c = await cdp(await b.ready);
  let code = 0;
  try {
    if (process.argv.includes("--self-test")) { code = (await selfTest(c)) ? 0 : 1; return; }
    if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
    const found = new Map(); let scans = 0, elements = 0, texts = 0, empty = [];
    let names = [];
    for (const w of WIDTHS) for (const k of SCALES) {
      const p = await phone(c, w);
      await p.go(`${BASE}/x${k}/index.html?s=local_fit1`);
      names = await p.evaluate("new Promise((r, j) => { const t0 = Date.now(), t = () => window.__fit ? r(window.__fit.names) : Date.now() - t0 > 20000 ? j(new Error('the page did not load')) : setTimeout(t, 50); t(); })");
      for (const state of names) {
        let r;
        try { r = await p.evaluate(`window.__fit.run(${JSON.stringify(state)})`); }
        catch (e) { empty.push(`${state} at ${w}px ×${k}: ${e.message.split("\n")[0]}`); break; }
        scans++; elements += r.n; texts += r.texts;
        // (every state shows an element of its own before it is scanned; this is for a page with next to nothing on it. The
        // smallest screen — one message, the composer — is 39: it read as more while files of one conversation stood in all)
        if (r.n < 30) empty.push(`${state} at ${w}px ×${k}: ${r.n} elements`);
        for (const f of r.findings) {
          const key = `${state} · ${f.kind} · ${f.what}${f.past ? ` — past ${f.past}` : ""} (${f.side})`;
          const was = found.get(key) || { by: 0, at: new Map() };
          was.at.set(w, new Set([...(was.at.get(w) || []), k]));
          found.set(key, { by: Math.max(was.by, f.by), at: was.at });
        }
        if (SHOTS) await p.shot(path.join(SHOTS, `phone-fit-${w}-x${k}-${state.replace(/[^a-z0-9]+/gi, "-")}.png`));
      }
      await p.close();
    }
    console.log(`phone-fit: Azaria's screen (${arg("--web", "apps/azaria/web")}) at the phone profile — ${WIDTHS.length} width${WIDTHS.length === 1 ? "" : "s"} × ${SCALES.length} text size${SCALES.length === 1 ? "" : "s"} × ${names.length} states = ${scans} scans, ${elements.toLocaleString("en")} elements and ${texts.toLocaleString("en")} pieces of text checked`);
    console.log(`  widths ${WIDTHS.join(" ")} px · text ×${SCALES.join(" ×")} · states: ${names.join(" · ")}`);
    if (empty.length) { code = 1; console.log(`FAIL — ${empty.length} scan${empty.length === 1 ? "" : "s"} of nothing (a state not reached is not a pass):`); for (const e of empty) console.log(`  ${e}`); }
    if (found.size) {
      code = 1;
      console.log(`FAIL — ${found.size} thing${found.size === 1 ? "" : "s"} stick${found.size === 1 ? "s" : ""} out:`);
      const where = (at) => [...at.values()].reduce((n, s) => n + s.size, 0) === WIDTHS.length * SCALES.length ? "every width and text size"
        : [...at].map(([w, s]) => `${w}px ×${[...s].join(" ×")}`).join("; ");
      for (const [k, v] of [...found].sort((a, b) => b[1].by - a[1].by)) console.log(`  ${k}: up to ${v.by}px — ${where(v.at)}`);
    } else if (!empty.length) console.log("ok — nothing sticks out");
  } finally { c.close(); b.close(); srv.close(); process.exitCode = code; }
}
main().catch((e) => { console.error(`phone-fit: ${e.message}`); process.exit(1); });
