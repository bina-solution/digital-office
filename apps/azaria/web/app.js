// עזריה — the screen (EXU-64). One list of every conversation (Azaria's and Claude's), one conversation,
// one composer. Data: the adapter's /ui door (adapter/ui.mjs), addressed RELATIVE to the page, so the same
// file works on azaria.<domain> and framed by the console under /a/bina/. No library, no build.
(() => {
  "use strict";
  // THE OFFICE'S LANGUAGE (context/dgo/platform-language.md, DGO-3321): every word on this screen is `L(he, en)`, the
  // runtime index.html carries, which reads the language the adapter wrote into the page (adapter/ui.mjs pageHTML);
  // dates and numbers are said in it too
  const L = window.L || ((he) => he);
  const LOC = window.BinaLang && window.BinaLang.lang === "en" ? "en-US" : "he-IL";
  const BASE = new URL(".", document.baseURI);
  const app = document.getElementById("app");
  const coarse = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;

  // ── small helpers ────────────────────────────────────────────────────────────────────────────
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ic = (n, cls = "") => `<svg class="i ${cls}" aria-hidden="true"><use href="#i-${n}"/></svg>`;
  const turnsText = (n) => (n === 1 ? L("תור אחד", "one turn") : L(`${n} תורות`, `${n} turns`));
  const callsText = (n) => (n === 1 ? L("פעולה אחת", "one action") : L(`${n} פעולות`, `${n} actions`));
  // what a conversation has cost, from the harness's costMeter projection (DGO-3507): USD is the owner's
  // account currency; the office currency rides beside it when the plugin priced it.
  const costUsd = (c) => {
    const usd = c && typeof c === "object" ? Number(c.usd) : NaN;
    return Number.isFinite(usd) && usd > 0 ? `$${usd >= 1 ? usd.toFixed(2) : usd.toFixed(4)}` : "";
  };
  const costText = (c) => {
    const usd = costUsd(c);
    if (!usd) return "";
    const local = c && typeof c.text === "string" ? c.text : "";
    return local ? `${usd} · ${local}` : usd;
  };
  async function api(path, opts = {}) {
    let r;
    try {
      r = await fetch(new URL("ui/" + path, BASE), { credentials: "same-origin", ...opts,
        headers: { ...(opts.body ? { "content-type": "application/json" } : {}), ...(opts.headers || {}) } });
    } catch { throw new Error(L("אין חיבור לעזריה כרגע. אפשר לנסות שוב.", "No connection to Azaria right now. You can try again.")); }
    const text = await r.text();
    let body = null;
    try { body = text ? JSON.parse(text) : null; } catch { body = null; }
    if (!r.ok) throw new Error((body && body.error) || L("עזריה לא ענה כרגע. אפשר לנסות שוב.", "Azaria did not answer right now. You can try again."));
    return body;
  }
  function ago(iso) {
    if (!iso) return "";
    const t = Date.parse(iso), now = Date.now(), s = (now - t) / 1000;
    if (s < 60) return L("עכשיו", "now");
    if (s < 3600) return L(`לפני ${Math.round(s / 60)} דק׳`, `${Math.round(s / 60)} min ago`);
    // today's and yesterday's rows sit under their own heading, so they say the hour
    const d = new Date(t), y = new Date(); y.setDate(y.getDate() - 1); y.setHours(0, 0, 0, 0);
    if (t >= y.getTime()) return d.toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit" });
    return d.toLocaleDateString(LOC, { day: "numeric", month: "numeric" });
  }
  // what this device remembers for the person: pinned conversations and what was already read
  const store = {
    get(k, d) { try { const v = JSON.parse(localStorage.getItem(k) || "null"); return v ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* a private window */ } },
  };
  function groupOf(s) {
    if (st.pins.has(s.id)) return "pinned";
    if (s.running || s.waiting) return "now";
    if (!s.updated_at) return "older";
    const d = new Date(s.updated_at), today = new Date();
    if (d.toDateString() === today.toDateString()) return "today";
    const y = new Date(today); y.setDate(today.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return "yesterday";
    return (Date.now() - d.getTime()) < 7 * 86400000 ? "week" : "older";
  }
  const GROUPS = { pinned: L("מוצמדות", "Pinned"), now: L("פעילות עכשיו", "Active now"), today: L("היום", "Today"), yesterday: L("אתמול", "Yesterday"),
                   week: L("השבוע", "This week"), older: L("קודם", "Earlier") };
  // finished since the person last looked at it (the Claude apps' unread dot)
  const unread = (s) => !!(st.seen && s.updated_at && !s.running && !s.waiting && s.id !== st.cur && Date.parse(s.updated_at) > (st.seen[s.id] || 0));
  function markSeen(id) {
    const s = sessionOf(id);
    if (!st.seen || !s) return;
    const t = Date.parse(s.updated_at || "") || Date.now();
    if ((st.seen[id] || 0) >= t) return;
    st.seen[id] = t;
    store.set("azaria.seen", st.seen);
  }
  function togglePin(id) {
    const on = !st.pins.has(id);
    if (on) st.pins.add(id); else st.pins.delete(id);
    store.set("azaria.pins", [...st.pins]);
    st.pop = null; render(["list", "pop"]);
    toast(on ? L("השיחה הוצמדה לראש הרשימה", "Pinned to the top of the list") : L("ההצמדה בוטלה", "Unpinned"));
  }

  // the console's address, when this screen is not already inside it: the ONE host that every office publishes
  // with a certificate of its own
  // …and the console is NEVER a label swapped out of this page's host. A page framed at a linked office's nested
  // host (`bina.hp-laptop.console.<domain>`) derived `console.hp-laptop.console.<domain>` — a name no office
  // publishes, which traefik answers with its DEFAULT CERTIFICATE and 404, so the phone showed «Your connection is
  // not private» (measured 2026-12-06, the owner's screenshot). The console's own address is the part of the host
  // that BEGINS at `console.`; only a host without one (`bina.localhost`) is a label swap.
  function consoleHost() {
    const at = location.host.indexOf("console.");
    return at >= 0 ? location.host.slice(at) : null;
  }
  function sibling(label) {
    const framed = location.pathname.startsWith("/a/");
    if (framed && label === "console") return location.origin;
    // an address that is not a name (an IP, a bare `localhost`) has no siblings to derive: stay here
    if (/^[\d.:[\]]+$/.test(location.hostname) || !location.hostname.includes(".")) return location.origin;
    if (label === "console") { const own = consoleHost(); if (own) return `${location.protocol}//${own}`; }
    return `${location.protocol}//${location.host.replace(/^[^.]+\./, `${label}.`)}`;
  }
  // The harness's full interface, by the office's ONE link form — `<console>/go/bina` — and never by a host derived
  // from the address this screen was reached on (DGO-3019, the owner's msg 3492: «פותח חלון שאין תעודת אבטחה»).
  // A derived `bina.<domain>` is a name the office does not publish, so the edge answers with traefik's default
  // certificate; the console's own host is published everywhere, and its `/go/` resolves at click time (links.py).
  const fullUi = (id) => `${sibling("console")}/go/bina${id && !id.startsWith("local_") ? `/?s=${encodeURIComponent(id)}` : ""}`;
  // the official Claude app's own tile — the first app's, or an instance's (`bina-claude-2`, DGO-1920) — by the
  // office's ONE link form, `<console>/go/<app>`, which the console resolves at click time and which survives the
  // sign-in (platform-base/console/links.py, gate G95)
  const claudeId = (app) => (/^bina-claude(-[A-Za-z0-9_.-]{1,60})?$/.test(app || "") ? app : "bina-claude");
  const officialClaude = (app) => `${sibling("console")}/go/${claudeId(app)}`;
  // Claude's sign-in INSIDE Azaria (DGO-2610; the owner, msg 1934: «אני לא אמור להכנס ליישום קלוד בכלל אפילו החיבור
  // לשם קורה דרך עזריה»): the official app's OWN screen, framed from the console's origin — its stream admits 'self'
  // and the consoles (BINA_CLAUDE_FRAME_ANCESTORS). He types his e-mail and the code into Anthropic's screen; Azaria has
  // no field of its own and never sees, keeps or passes the e-mail, the code or the token. Outside the console
  // (azaria.<domain>) that frame is refused, so there the button opens the console's Azaria, never the Claude tile.
  const inConsole = location.pathname.startsWith("/a/");
  const claudeScreen = (app) => `${location.origin}/a/${claudeId(app)}/`;
  const signinBtn = (c, cls = "btn", label = L("התחברות ל-Claude", "Sign in to Claude")) => (inConsole
    ? `<button type="button" class="${cls}" data-act="signin" data-app="${esc(claudeId(c.id))}">${ic("login", "sm")}${label}</button>`
    : `<a class="${cls}" href="${esc(`${sibling("console")}/go/bina`)}" target="${window.top !== window ? "_top" : "_blank"}" rel="noopener">${ic("login", "sm")}${label}</a>`);
  // the office's apps screen, opened on a Claude app's card (DGO-2126): where the office does not run one, its
  // own «התקן» installs it (the one place an app is installed, with its room check); where it runs one that does
  // not answer, the card says what it is (stopped, off) and offers what fits
  const installClaude = (app) => `${sibling("console")}/go/apps?app=${claudeId(app)}`;
  // what a Claude app that does not answer IS (DGO-2126, its second reader): the office does not run it (never
  // installed, turned off or archived — `declared` false), it runs it and it does not answer now (true), or that is
  // not known (null); and when even `installed` was not said, nothing is known. Every place that shows an app's state
  // reads it here, so the place card, the sheets and the footer never disagree.
  function claudeState(c) {
    if (c && c.installed) return c.signed_in ? "on" : "out";
    if (!c || typeof c.installed !== "boolean") return "unknown";
    return c.declared === false ? "absent" : c.declared === true ? "down" : "silent";
  }
  const CLAUDE_WORD = { absent: L("לא פועל בלשכה", "not running in the office"), down: L("מותקן, לא עונה כרגע", "installed, not answering right now"),
                        silent: L("לא עונה כרגע", "not answering right now"), unknown: L("לא ידוע כרגע", "not known right now") };
  // the one action that fits a Claude app that does not answer: its install, its card, or nothing
  const claudeFix = (c, cls) => {
    const s = claudeState(c);
    const why = L("מסך היישומים של הלשכה נפתח על קלוד דסקטופ", "The office's apps screen opens on Claude Desktop");
    if (s === "absent") return `<a class="btn sm" href="${esc(installClaude(c.id))}" target="${outTarget}" rel="noopener" title="${why}">${ic("plus", "sm")}${L("התקנה", "Install")}</a>`;
    if (s === "down" || s === "silent") return `<a class="btn sm ghost${cls || ""}" href="${esc(installClaude(c.id))}" target="${outTarget}" rel="noopener" title="${why}">${ic("ext", "sm")}${L("במסך היישומים", "In the apps screen")}</a>`;
    return "";
  };
  const outTarget = window.top !== window ? "_top" : "_blank";

  // ── Markdown, escaped FIRST: nothing in a reply can become markup of its own ─────────────────
  function inline(s) {
    return s
      .replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  }
  // prose between code blocks (already escaped): headings, bullets, and tables — the answers are full of them
  function prose(part) {
    const lines = part.split("\n"), out = [];
    const row = (l) => /^\s*\|.*\|\s*$/.test(l);
    const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (row(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
        let t = `<div class="tbl"><table><thead><tr>${cells(line).map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>`;
        for (i += 2; i < lines.length && row(lines[i]); i++) t += `<tr>${cells(lines[i]).map((c) => `<td>${c}</td>`).join("")}</tr>`;
        i--;
        out.push(`${t}</tbody></table></div>`);
        continue;
      }
      const h = /^#{1,4}\s+(.*)$/.exec(line);
      if (h) { out.push(`<span class="h">${inline(h[1])}</span>`); continue; }
      const b = /^(\s*)[-*]\s+(.*)$/.exec(line);
      out.push(b ? `${b[1]}• ${inline(b[2])}` : inline(line));
    }
    return out.join("\n");
  }
  // Markdown, escape-first. A code block carries its language and a copy button, as in the Claude apps.
  // Remembered by text: a long conversation re-renders on every poll, and its old answers do not change.
  // markdown-it (vendor/, pinned, `html: false` — nothing in a reply can become markup of its own): every block
  // reads in its own direction (dir=auto), a code block carries its language and a copy button, a table scrolls
  // sideways on a phone, and a link opens outside the conversation.
  const MD = (() => {
    if (typeof window.markdownit !== "function") return null;
    const md = window.markdownit({ html: false, linkify: true, breaks: true, typographer: false });
    const fence = (tokens, i) => {
      const t = tokens[i], lang = String(t.info || "").trim().split(/\s+/)[0];
      return `<div class="code"><div class="code-bar"><span>${esc(lang || L("קוד", "code"))}</span><button type="button" class="icbtn" data-codecopy="1" title="${L("העתקת הקוד", "Copy code")}" aria-label="${L("העתקת הקוד", "Copy code")}">${ic("copy", "sm")}</button></div><pre><code>${esc(t.content.replace(/\n$/, ""))}</code></pre></div>`;
    };
    md.renderer.rules.fence = fence;
    md.renderer.rules.code_block = fence;
    md.renderer.rules.table_open = () => `<div class="tbl"><table>`;
    md.renderer.rules.table_close = () => `</table></div>`;
    const linkOpen = md.renderer.rules.link_open || ((tokens, i, o, e, self) => self.renderToken(tokens, i, o));
    md.renderer.rules.link_open = (tokens, i, o, e, self) => { tokens[i].attrSet("target", "_blank"); tokens[i].attrSet("rel", "noopener"); return linkOpen(tokens, i, o, e, self); };
    md.core.ruler.push("dir_auto", (state) => {
      for (const t of state.tokens) if (/^(paragraph|heading|blockquote|bullet_list|ordered_list)_open$/.test(t.type)) t.attrSet("dir", "auto");
    });
    return md;
  })();
  const mdMemo = new Map();
  function markdown(text) {
    const hit = mdMemo.get(text);
    if (hit !== undefined) return hit;
    let html;
    try { html = MD ? MD.render(String(text || "")) : `<div class="plain">${legacyMarkdown(text)}</div>`; }
    catch { html = `<div class="plain">${legacyMarkdown(text)}</div>`; }
    if (mdMemo.size > 3000) mdMemo.clear();
    mdMemo.set(text, html);
    return html;
  }
  // the screen's own renderer, kept for a page whose vendor file did not load
  function legacyMarkdown(text) {
    const src = esc(text), out = [];
    const re = /```([^\n`]*)\n?([\s\S]*?)(?:```|$)/g;
    let last = 0, m;
    while ((m = re.exec(src)) !== null) {
      out.push(prose(src.slice(last, m.index)));
      out.push(`<div class="code"><div class="code-bar"><span>${m[1].trim() || L("קוד", "code")}</span><button type="button" class="icbtn" data-codecopy="1" title="${L("העתקת הקוד", "Copy code")}" aria-label="${L("העתקת הקוד", "Copy code")}">${ic("copy", "sm")}</button></div><pre><code>${m[2].replace(/\n$/, "")}</code></pre></div>`);
      last = re.lastIndex;
      if (last >= src.length) break;
    }
    out.push(prose(src.slice(last)));
    return out.join("");
  }

  // ── a conversation's events → what the Claude apps show ──────────────────────────────────────
  // a tool call's kind, by the tool's name; COUNTED below says each kind in words
  const TOOL_KIND = [
    [/todo|plan/i, "plan"],
    [/bash|shell|exec|command|terminal|pwsh/i, "cmd"],
    [/edit|write|patch|replace|create_file/i, "edit"],
    [/read|view|cat|open/i, "read"],
    [/grep|glob|search_files|find|ls|list/i, "grep"],
    [/web|fetch|browse|search/i, "web"],
    [/task|agent|subagent|delegate/i, "agent"],
  ];
  const toolKind = (name) => (TOOL_KIND.find(([re]) => re.test(name || "")) || [null, "tool"])[1];
  function argOf(e) {
    const a = e.input || e.args || e.arguments || {};
    if (typeof a === "string") return a.slice(0, 160);
    for (const k of ["command", "cmd", "file_path", "path", "pattern", "url", "query", "description", "prompt"]) if (typeof a[k] === "string" && a[k]) return a[k].split("\n")[0].slice(0, 160);
    const s = JSON.stringify(a);
    return s === "{}" ? "" : s.slice(0, 160);
  }
  function errOf(e) {
    const r = e.reason;
    const err = e.error || (r && typeof r === "object" && (r.error || (/error|fail/i.test(r.kind || "") ? r : null)));
    if (!err) return null;
    return [err.code, err.message].filter(Boolean).join(": ") || L("שגיאה", "Error");
  }
  // A turn the app itself injects (Claude Code's <task-notification>, <system-reminder>, a slash command's
  // <command-name>…) is one tagged block from start to end; the Claude apps do not show it as yours.
  const CONTINUED = /^\s*This session is being continued from a previous conversation/;
  const SYSTEM_MSG = /^\s*<(task-notification|system-reminder|local-command-caveat|user-memory-input|command-name|command-message|command-args|local-command-stdout|local-command-stderr|bash-input|bash-stdout|bash-stderr|user-prompt-submit-hook|tool_use_error)(\s[^>]*)?>[\s\S]*<\/\1>\s*$/i;
  // A conversation's events → BLOCKS, each with a stable key (its first event's seq), so the screen redraws only
  // the blocks that changed:
  //   u      the person's message              a      a text of an answer
  //   work   the thinking and the tool calls between two texts — ONE folded row, as Claude Code shows its work
  //   sum    the summary a carried-over conversation opens with
  //   err / warn   how a turn ended badly — an err the turn then went on from (the door continues a turn that
  //                failed on a passing fault, DGO-2758) is a quiet line, not a failure
  // A work row knows how long it took: from the event before its first step to its last one, as the chat apps
  // say «חשב 4 שנ׳».
  function toBlocks(events) {
    const out = [];
    let work = null, lastAt = NaN, failed = null;
    // The office's Stop hook sent Claude back after its answer (the Claude door says so with a `hook` event): what
    // Claude writes next is the same turn going on, not a reply to anything new (DGO-2037, the HP: every answer came
    // twice, the second one unexplained). Said once, quietly, where it goes on — and only after that event: a slash
    // command or an image-only message also leaves no message of the person's, and they are not this (second reader).
    let hooked = false;
    const goesOn = (seq) => { if (hooked) { hooked = false; work = null; out.push({ k: "cont", key: `c${seq}` }); } };
    const workAt = (seq, at) => {
      goesOn(seq);
      if (!work) { work = { k: "work", key: `w${seq}`, steps: [], from: Number.isFinite(lastAt) ? lastAt : at }; out.push(work); }
      work.to = at;
      return work;
    };
    for (const e of events || []) {
      const seq = e.seq ?? out.length;
      const at = Date.parse(e.at || "");
      if (e.type === "hook") { hooked = true; continue; }
      if (e.type === "turn.start") { hooked = false; if (failed) failed.goneOn = true; failed = null; }
      if (Number.isFinite(at) && e.type !== "retry" && e.type !== "retry.start") lastAt = at;
      if (e.type === "user") {
        if (e.source && e.source !== "user") continue;
        if (!e.text || SYSTEM_MSG.test(e.text)) continue;
        work = null; hooked = false; failed = null;
        // a conversation carried over from one that ran out of room opens with its summary: a note, not a bubble
        out.push(CONTINUED.test(e.text) ? { k: "sum", key: `s${seq}`, text: e.text } : { k: "u", key: `u${seq}`, seq: Number(seq), text: e.text });
      } else if (e.type === "assistant") {
        if (e.text && e.text.trim()) { goesOn(seq); work = null; out.push({ k: "a", key: `a${seq}`, text: e.text }); }
      } else if (e.type === "reasoning") {
        if (e.text && e.text.trim()) workAt(seq, at).steps.push({ kind: "think", text: e.text });
      } else if (e.type === "tool.call") {
        workAt(seq, at).steps.push({ kind: "tool", id: e.id, name: e.name || e.tool || "", arg: argOf(e), ok: null });
      } else if (e.type === "tool.result") {
        for (let i = out.length - 1; i >= 0; i--) {
          const t = out[i].k === "work" && out[i].steps.find((x) => x.kind === "tool" && x.id === e.id);
          if (t) { t.ok = e.ok !== false; if (out[i] === work) work.to = at; break; }
        }
      } else if (e.type === "turn.end") {
        work = null;
        const msg = errOf(e);
        const kind = typeof e.reason === "string" ? e.reason : e.reason && e.reason.kind;
        if (msg) out.push(failed = { k: "err", key: `n${seq}`, text: msg, at });
        else if (kind === "max-tokens") out.push({ k: "warn", key: `n${seq}`, text: L("התשובה נקטעה: המודל הגיע למגבלת האורך שלו.", "The answer was cut off: the model reached its length limit.") });
        else if (/cancel|interrupt|abort/i.test(kind || "")) out.push({ k: "warn", key: `n${seq}`, text: L("נעצר.", "Stopped.") });
      }
    }
    return out;
  }
  // a «work» row in words, counted as a person says it: «חשב · הריץ 3 פקודות · ערך קובץ»
  const COUNTED = {
    plan: () => L("עדכן תוכנית", "Updated the plan"),
    cmd: (n) => (n === 1 ? L("הריץ פקודה", "Ran a command") : L(`הריץ ${n} פקודות`, `Ran ${n} commands`)),
    edit: (n) => (n === 1 ? L("ערך קובץ", "Edited a file") : L(`ערך ${n} קבצים`, `Edited ${n} files`)),
    read: (n) => (n === 1 ? L("קרא קובץ", "Read a file") : L(`קרא ${n} קבצים`, `Read ${n} files`)),
    grep: () => L("חיפש בקבצים", "Searched files"),
    web: () => L("חיפש ברשת", "Searched the web"),
    agent: (n) => (n === 1 ? L("האציל לסוכן", "Delegated to an agent") : L(`האציל ל-${n} סוכנים`, `Delegated to ${n} agents`)),
    tool: (n) => (n === 1 ? L("השתמש בכלי", "Used a tool") : L(`השתמש ב-${n} כלים`, `Used ${n} tools`)),
  };
  function workLabel(b) {
    const counts = new Map();
    for (const s of b.steps) if (s.kind === "tool") { const k = toolKind(s.name); counts.set(k, (counts.get(k) || 0) + 1); }
    // THE FILE COMES FIRST (the owner, msg 2815: «למה הוא לא מתעדף את החלק הכי חשוב שזה הקובץ»). «חשב» is the model's
    // own thinking and it was unshifted in front of everything, so a row that read two files announced «חשב» first and
    // the file — the thing the owner is following — fell to third place or off the end. Files lead; thinking goes last.
    const FILE_STEPS = new Set(["read", "edit"]);
    const parts = [...counts].sort((a, b) => (FILE_STEPS.has(b[0]) ? 1 : 0) - (FILE_STEPS.has(a[0]) ? 1 : 0))
      .map(([k, n]) => COUNTED[k](n));
    if (b.steps.some((s) => s.kind === "think")) parts.push(L("חשב", "Thought"));
    const shown = parts.slice(0, 3), extra = parts.length - shown.length;
    const took = secsHe(b.to - b.from);
    return { text: (shown.join(" · ") || L("עבד", "Worked")) + (took ? ` · ${took}` : ""), extra };
  }
  // a span as the chat apps say it: «4 שנ׳», «2 דק׳ 5 שנ׳» (4s, 2m 5s); under a second says nothing
  function secsHe(ms) {
    const s = Math.round(ms / 1000);
    if (!(s >= 1)) return "";
    const sec = (n) => L(`${n} שנ׳`, `${n}s`);
    return s < 60 ? sec(s) : `${L(`${Math.floor(s / 60)} דק׳`, `${Math.floor(s / 60)}m`)}${s % 60 ? ` ${sec(s % 60)}` : ""}`;
  }

  // ── state ────────────────────────────────────────────────────────────────────────────────────
  const asked = new URLSearchParams(location.search).get("s");
  // A SHEET A LINK CAN OPEN (msg 3408: «שלח לי גם קישור להזנת apikey של ספק z ai»). The providers sheet —
  // «איפה שיחה יכולה לרוץ» — is where an API key is entered, and it had no address of its own: the owner was
  // sent a link to the app and still had to find the button, on a phone. `?pop=providers` opens it on load.
  // The two words are a WHITELIST, never a pass-through: a value out of a URL must not name any sheet it likes.
  const ASKED_SHEET = { providers: "providers", account: "account" };
  const PICK_KEY = "azaria.pick";                                    // the model chosen last, on this device
  let saved = null;
  try { const v = JSON.parse(localStorage.getItem(PICK_KEY) || "null"); if (v && (v.engine === "claude" || v.engine === "azaria")) saved = v; } catch { /* none */ }
  const st = {
    sessions: null, engines: {}, filter: "all", q: "", cur: asked ? null : "new", events: [], loadedFor: null, sig: "",
    drawer: false, pop: ASKED_SHEET[new URLSearchParams(location.search).get("pop") || ""] || null, models: null, pick: saved, sending: false, pending: null, error: "", asked,
    draft: "", drafts: {}, openTools: new Set(), busy: { list: false, thread: false },
    more: false, full: new Set(), loadingOld: false, outbox: null, popId: null,
    stream: { id: null, text: "", think: "" }, answers: {}, answering: null, editing: null, files: [],
    pins: new Set(store.get("azaria.pins", [])), seen: store.get("azaria.seen", null), providers: null, binding: null, keying: null, savingKey: false,
    // Claude's door takes a message at once and hands it to the app in the background (DGO-2044): the
    // conversations whose message is still being handed over, and the ones whose message was not sent (why, and its words)
    handing: new Set(), unsent: {},
    // …and, of those, the ones waiting in the Claude app's line (its cap of turns at once, DGO-2126): id → place
    queued: {},
    // a message the stream already showed in its conversation (the app took it; the door's hand-over is finishing),
    // and the promises (`pending-…`) that started, each → the id it goes on under
    landed: new Set(), adopted: new Map(),
    // the last event a conversation held when a message to Claude went (a «not known» note looks only past it)
    sentSeq: {},
  };
  // The message just sent shows up as a person's event with a sequence number past the last one seen when
  // it went: counted by sequence, not by how many there are, because both engines return a window of the
  // last 400 events, and the newest one pushes the oldest out.
  const lastSeq = (events) => { const e = events && events[events.length - 1]; const n = e ? Number(e.seq) : NaN; return Number.isFinite(n) ? n : -1; };
  const arrived = (events, p) => (events || []).some((e) => e.type === "user" && (!e.source || e.source === "user") && Number(e.seq) > p.seq && !SYSTEM_MSG.test(e.text || ""));
  const sessionOf = (id) => (st.sessions || []).find((s) => s.id === id) || null;
  // a Claude conversation's app (its row says it), sent with every call about it: the door then asks that app first,
  // whatever it still remembers (second reader, DGO-2036)
  const rowApp = (id) => { const s = sessionOf(id); return s && s.engine === "claude" && typeof s.app === "string" ? s.app : null; };
  const appQ = (id) => (rowApp(id) ? `&app=${encodeURIComponent(rowApp(id))}` : "");
  const appOfRow = (id) => (rowApp(id) ? { app: rowApp(id) } : {});
  const cur = () => (st.cur && st.cur !== "new" ? sessionOf(st.cur) : null);
  // Is the open conversation working? Its own events say so first-hand (a turn that started and has not
  // ended); the list's flag can lag behind a stop by a few seconds.
  function working(s) {
    if (!s) return st.sending;
    if (st.sending) return true;
    if (st.pending && st.pending.id === s.id) return true;          // sent, and its turn has not shown up yet
    if (st.handing.has(s.id)) return true;                         // still being handed to the Claude app
    if (st.loadedFor === s.id && st.events.length) {
      let start = -1, end = -1;
      st.events.forEach((e, i) => { if (e.type === "turn.start") start = i; else if (e.type === "turn.end") end = i; });
      if (start > end) {
        // an open turn — unless the list says the conversation rests AND nothing has happened for 90 s
        // (a turn that died without its end must not leave the stop button on for good)
        const last = st.events[st.events.length - 1];
        const fresh = last && last.at && Date.now() - Date.parse(last.at) < 90000;
        return !!s.running || !!fresh;
      }
      if (start >= 0 || end >= 0) return false;
    }
    return !!s.running;
  }
  // a conversation's title: the list's, else the last one its events gave it
  function titleOf(s) {
    if (s && s.title) return s.title;
    if (s && st.loadedFor === s.id) for (let i = st.events.length - 1; i >= 0; i--) if (st.events[i].type === "title" && st.events[i].title) return st.events[i].title;
    return L("שיחה ללא שם", "Untitled conversation");
  }
  // Every Claude app of the office (DGO-1920 instances: `bina-claude`, `bina-claude-2`, …), each on its own account;
  // a door from before instances says only `claude`, the first. An app named and not found is no app.
  const claudes = () => {
    const m = st.models;
    if (m && Array.isArray(m.claudes) && m.claudes.length) return m.claudes;
    return m && m.claude ? [{ id: "bina-claude", key: "", title: null, ...m.claude }] : [];
  };
  const claudeApp = (id) => { const all = claudes(); return id ? all.find((c) => c.id === id) || null : all[0] || null; };
  // The Claude Desktops of the LINKED offices — «כל הקלוד דסקטופ שיש לנו גישה אליהם» (the owner, msg 3367), the Dell's
  // among them. They are seen and opened from here, never run from this office's door: their sign-in and their token
  // are that office's. Their own screen is the console's tile of the app, by the one link form the console resolves.
  const remoteClaudes = () => (st.models && Array.isArray(st.models.remote_claudes) ? st.models.remote_claudes : []);
  const claudeOk = (id) => { const c = claudeApp(id); return !!(c && c.installed && c.signed_in); };
  // an app's {he, en} title in the office's language, the other one when that one is missing
  const titleIn = (t) => (t && typeof t === "object" ? L(t.he || t.en || "", t.en || t.he || "") : "");
  // its name on the screen: «Claude» for the first; an instance's own title («קלוד דסקטופ 2»), else «Claude 2»
  const claudeName = (id) => { const c = claudeApp(id); return !c || !c.key ? "Claude" : titleIn(c.title) || `Claude ${c.key}`; };
  // the composer's line for a Claude app that cannot take a message (DGO-2610): the sign-in inside Azaria ONLY when the
  // app is installed and signed out — never a frame of a signed-in app, of a stopped one, or before the screen has heard
  // (second reader); a stopped or absent app gets its own fix
  const claudeLine = (app) => {
    if (!st.models) return L("בודק את Claude…", "Checking Claude…");
    const c = claudeApp(app) || { id: claudeId(app) };
    const s = claudeState(c);
    if (s === "out") return `${L("Claude לא מחובר", "Claude is not signed in")} — ${signinBtn(c, "btn sm", L("התחברות כאן", "Sign in here"))}`;
    return `Claude ${CLAUDE_WORD[s] || L("לא זמין כרגע", "not available right now")} ${claudeFix(c)}`;
  };
  // What the official app's composer offers (DGO-2575, apps/bina-claude/COMPOSER-MAP.md): its models — the app's own
  // live catalog, as its Claude door reads it — each one's effort levels, and its five run modes. Until the door has
  // answered, the list measured on the app (2026-11-25) stands in, so the menus are never empty.
  const EFFORT_HE = { low: L("נמוכה", "Low"), medium: L("בינונית", "Medium"), high: L("גבוהה", "High"), xhigh: L("אקסטרה", "Extra"), max: L("מקס", "Max") };
  // a mode's name in the office's language (`name`); the app's own English name beside it in a Hebrew office (`en`)
  const MODES = [
    { id: "auto", he: "אוטומטי", en: "Auto", ds: L("Claude מחליט לבד מה דורש אישור", "Claude decides what needs approval") },
    { id: "default", he: "ידני", en: "Manual", ds: L("שואל לפני כל שינוי", "Asks before every change") },
    { id: "acceptEdits", he: "אישור עריכות", en: "Accept edits", ds: L("עריכות בקבצים מאושרות לבד", "File edits are approved by themselves") },
    { id: "plan", he: "תכנון", en: "Plan", ds: L("קודם תוכנית, ורק אחריה שינויים", "A plan first, and only then changes") },
    { id: "bypassPermissions", he: "בלי הרשאות", en: "Bypass permissions", ds: L("מאשר הכל בלי לשאול — רק כשבטוחים", "Approves everything without asking — only when sure") },
  ].map((m) => ({ ...m, name: L(m.he, m.en) }));
  const FIVE = ["low", "medium", "high", "xhigh", "max"].map((id) => ({ id, name: EFFORT_HE[id] }));
  const MEASURED = {
    models: [["claude-opus-5-5", "Opus 5.5", "medium"], ["claude-fable-5-2", "Fable 5.2", "high"], ["claude-sonnet-5-5", "Sonnet 5.5", "medium"],
             ["claude-haiku-5-5", "Haiku 5.5", "medium"]].map(([id, name, rec]) => ({ id, name, section: "main", efforts: FIVE, recommended: rec }))
      .concat([["claude-fable-5-1", "Fable 5.1"], ["claude-haiku-4-5-20251001", "Haiku 4.5"], ["claude-sonnet-5", "Sonnet 5"], ["claude-opus-5", "Opus 5"],
               ["claude-fable-5", "Fable 5"], ["claude-opus-4-8", "Opus 4.8"], ["claude-opus-4-7", "Opus 4.7"], ["claude-opus-4-6", "Opus 4.6"], ["claude-sonnet-4-6", "Sonnet 4.6"]]
        .map(([id, name]) => ({ id, name, section: "overflow", efforts: /haiku-4/.test(id) ? [] : FIVE }))),
  };
  const claudeCatalog = (app) => { const c = claudeApp(app); return (c && c.catalog && Array.isArray(c.catalog.models) && c.catalog.models.length) ? c.catalog : MEASURED; };
  const claudeModel = (app, id) => claudeCatalog(app).models.find((m) => m.id === id) || null;
  const modeOf = (id) => MODES.find((m) => m.id === id) || null;
  // the settings a NEW Claude conversation starts with: what the person chose on this device, else the app's own
  const CPICK_KEY = "azaria.claude";
  const cpickSaved = (() => { try { const v = JSON.parse(localStorage.getItem(CPICK_KEY) || "null"); return v && typeof v === "object" ? v : {}; } catch { return {}; } })();
  st.cpick = cpickSaved;   // {model, effort, mode} for the next new conversation
  st.csetting = {};        // conversation id → {model, effort, mode} on its way to the app (shown at once)
  // a Claude conversation's model, effort and mode as its row says (the app's record), or a choice on its way
  function claudeSettings(s, app) {
    if (!s) { const d = (claudeApp(app) || {}).composer || {}; return { model: st.cpick.model || d.model || null, effort: st.cpick.effort || d.effort || null, mode: st.cpick.mode || d.mode || null }; }
    const w = st.csetting[s.id] || {};
    return { model: w.model || (s.model && s.model.model) || null, effort: w.effort || s.effort || null, mode: w.mode || s.permissions || null };
  }
  const shortModel = (app, id) => (claudeModel(app, id) || {}).name || (/claude-(opus|sonnet|haiku|fable)-(\d+)-(\d+)/i.exec(id || "") || []).slice(1).join(" ").replace(/^(\w)(\w*) (\d+) (\d+)$/, (_, a, b, x, y) => `${a.toUpperCase()}${b} ${x}.${y}`) || "Claude";

  // ── the frame, built once ────────────────────────────────────────────────────────────────────
  app.innerHTML = `
    <aside class="side" id="side" aria-label="${L("השיחות", "Conversations")}">
      <div class="brand"><span class="mark mk-az" aria-hidden="true"><svg viewBox="215 215 570 570" aria-hidden="true" focusable="false"><rect class="t" x="215" y="215" width="570" height="570"/><rect class="m" x="464.38" y="286.25" width="71.25" height="427.5" rx="19.24"/></svg></span><b>${L("עזריה", "Azaria")}</b>
        <button type="button" class="icbtn only-phone" data-act="drawer-close" title="${L("סגירת הרשימה", "Close the list")}" aria-label="${L("סגירת הרשימה", "Close the list")}">${ic("x")}</button></div>
      <button type="button" class="newbtn" data-act="new" title="${L("שיחה חדשה", "New conversation")}">${ic("new", "sm")}${L("שיחה חדשה", "New conversation")}</button>
      <label class="search">${ic("search", "sm")}<input id="q" type="search" placeholder="${L("חיפוש בשיחות", "Search conversations")}" aria-label="${L("חיפוש בשיחות", "Search conversations")}" autocomplete="off"></label>
      <div class="chips" id="chips" role="group" aria-label="${L("סינון לפי מנוע", "Filter by engine")}"></div>
      <nav class="list" id="rows" aria-label="${L("רשימת השיחות", "The conversations")}"></nav>
      <div class="foot" id="foot"></div>
    </aside>
    <div class="scrim-side" data-act="drawer-close"></div>
    <section class="main">
      <header class="top" id="top"></header>
      <div id="body" class="thread"></div>
      <button type="button" class="tobottom" id="tobottom" data-act="bottom" title="${L("לסוף השיחה", "To the end of the conversation")}" aria-label="${L("לסוף השיחה", "To the end of the conversation")}" hidden>${ic("down")}</button>
      <div class="cwrap" id="cwrap"></div>
    </section>
    <div id="pop"></div>
    <svg width="0" height="0" style="position:absolute" aria-hidden="true">
      <symbol id="i-menu" viewBox="0 0 24 24"><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/></symbol>
      <symbol id="i-up" viewBox="0 0 24 24"><line x1="12" y1="19" x2="12" y2="5"/><polyline points="5 12 12 5 19 12"/></symbol>
      <symbol id="i-send" viewBox="0 0 24 24"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></symbol>
      <symbol id="i-stop" viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="1.5"/></symbol>
      <symbol id="i-search" viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></symbol>
      <symbol id="i-x" viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></symbol>
      <symbol id="i-down" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"/></symbol>
      <symbol id="i-more" viewBox="0 0 24 24"><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/></symbol>
      <symbol id="i-pin" viewBox="0 0 24 24"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></symbol>
      <symbol id="i-edit" viewBox="0 0 24 24"><path d="M17 3a2.83 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z"/></symbol>
      <symbol id="i-trash" viewBox="0 0 24 24"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></symbol>
      <symbol id="i-left" viewBox="0 0 24 24"><polyline points="15 18 9 12 15 6"/></symbol>
      <symbol id="i-term" viewBox="0 0 24 24"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></symbol>
      <symbol id="i-pen" viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></symbol>
      <symbol id="i-file" viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></symbol>
      <symbol id="i-tool" viewBox="0 0 24 24"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></symbol>
      <symbol id="i-check" viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></symbol>
      <symbol id="i-new" viewBox="0 0 24 24"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></symbol>
      <symbol id="i-ext" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></symbol>
      <symbol id="i-copy" viewBox="0 0 24 24"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></symbol>
      <symbol id="i-zap" viewBox="0 0 24 24"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></symbol>
      <symbol id="i-cpu" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2" ry="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/></symbol>
      <symbol id="i-msg" viewBox="0 0 24 24"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></symbol>
      <symbol id="i-login" viewBox="0 0 24 24"><path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><polyline points="10 17 15 12 10 7"/><line x1="15" y1="12" x2="3" y2="12"/></symbol>
      <symbol id="i-clip" viewBox="0 0 24 24"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></symbol>
      <symbol id="i-image" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></symbol>
      <symbol id="i-sliders" viewBox="0 0 24 24"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></symbol>
      <symbol id="i-plus" viewBox="0 0 24 24"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></symbol>
      <symbol id="i-key" viewBox="0 0 24 24"><circle cx="7.5" cy="15.5" r="4.5"/><path d="M10.7 12.3 21 2"/><path d="m16 7 3 3"/><path d="m19 4 2 2"/></symbol>
      <symbol id="i-shield" viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></symbol>
    </svg>`;
  const el = { side: document.getElementById("side"), chips: document.getElementById("chips"), rows: document.getElementById("rows"), foot: document.getElementById("foot"),
               top: document.getElementById("top"), body: document.getElementById("body"), cwrap: document.getElementById("cwrap"), pop: document.getElementById("pop"), q: document.getElementById("q"),
               down: document.getElementById("tobottom") };

  // ── the list ─────────────────────────────────────────────────────────────────────────────────
  // the model a conversation runs on, in words: «Opus 5.5», «DeepSeek-V4-Pro», «qwen3.5:4b · 4.2B»
  function modelOf(s) {
    if (!s || !s.model) {
      if (s && s.engine === "claude") return L("היישום הרשמי", "The official app");
      const d = st.models && st.models.azaria && st.models.azaria.default;   // a conversation not yet started runs on the default
      return d ? placeName({ engine: "azaria", provider: d.provider, model: d.model }) : "";
    }
    if (s.engine === "claude") {
      const m = /claude-(opus|sonnet|haiku|fable)-(\d+)-(\d+)/i.exec(s.model.model || "");
      return m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}` : s.model.model || "Claude";
    }
    // a local model says which computer of the office it runs on («Qwen 3.5 · 4B · Dell»), a model with more than one
    // way in its provider (placeName, DGO-3871)
    return placeName({ engine: "azaria", provider: s.model.provider, model: s.model.model }) || s.model.model || "";
  }
  function rowHTML(s) {
    const tag = s.engine === "claude" ? `<span class="eng">${esc(s.app_key ? `Claude ${s.app_key}` : "Claude")}</span>` : `<span class="eng az">${L("עזריה", "Azaria")}</span>`;
    const fresh = unread(s);
    const state = s.failed ? `<span class="dot bad"></span><span class="unsent">${s.maybe ? L("לא ידוע אם נשלח", "Not known whether sent") : L("לא נשלח", "Not sent")}</span>`
      : s.waiting ? `<span class="dot wait"></span><span class="wait">${L("ממתין לך", "Waiting for you")}</span>` : s.running ? `<span class="dot run" title="${L("עובד עכשיו", "Working now")}"></span>`
      : fresh ? `<span class="dot new" title="${L("הסתיים מאז שהסתכלת", "Finished since you last looked")}"></span>` : "";
    return `<div class="rowwrap"><button type="button" class="row${fresh ? " unread" : ""}" data-s="${esc(s.id)}" aria-current="${st.cur === s.id}" title="${esc(s.title || "")}">
      <span class="t" dir="auto">${st.pins.has(s.id) ? ic("pin", "sm pinmark") : ""}${esc(s.title || L("שיחה ללא שם", "Untitled conversation"))}</span><span class="w">${esc(ago(s.updated_at))}</span>
      <span class="m">${tag}${state}${costText(s.cost) ? `<span class="cost" title="${esc(L("מה השיחה הזאת עלתה", "What this conversation has cost"))}">${esc(costText(s.cost))}</span>` : ""}<span><bdi>${esc(modelOf(s))}</bdi></span></span></button>
      <button type="button" class="icbtn rmenu" data-act="rowmenu" data-id="${esc(s.id)}" title="${L("פעולות על השיחה", "Conversation actions")}" aria-label="${L("פעולות על השיחה", "Conversation actions")}">${ic("more", "sm")}</button></div>`;
  }
  // The list is drawn when it can be seen. On a phone it lives in the drawer (app.css: the app 760 px wide or less),
  // and drawing its hundreds of rows behind a closed drawer held the main thread after every send and every turn's
  // start and end (DGO-2758: long tasks of 1.6 s and 2.1 s between the tap and the first words). A closed drawer
  // leaves it stale and opening the drawer draws it (render); the same rows are never written twice.
  let listStale = false, listHTML = "";
  const listHidden = () => !st.drawer && app.clientWidth > 0 && app.clientWidth <= 760;
  function renderList() {
    if (listHidden()) { listStale = true; return; }
    listStale = false;
    // archived conversations leave the list and wait in their own chip, from which they come back
    const every = st.sessions || [];
    const all = every.filter((s) => !s.archived), shelf = every.filter((s) => s.archived);
    if (st.filter === "archived" && !shelf.length) st.filter = "all";
    const n = { all: all.length, azaria: all.filter((s) => s.engine === "azaria").length, claude: all.filter((s) => s.engine === "claude").length, archived: shelf.length };
    const chip = (k, t) => `<button type="button" class="chip" data-f="${k}" aria-pressed="${st.filter === k}">${t}<span class="n">${n[k]}</span></button>`;
    el.chips.innerHTML = chip("all", L("הכל", "All")) + chip("azaria", L("עזריה", "Azaria")) + chip("claude", "Claude") + (shelf.length ? chip("archived", L("ארכיון", "Archive")) : "");
    if (st.sessions === null) { el.rows.innerHTML = `<div class="skel"></div><div class="skel"></div><div class="skel"></div>`; listHTML = ""; return; }
    const q = st.q.toLowerCase();
    const pool = st.filter === "archived" ? shelf : all;
    const vis = pool.filter((s) => (st.filter === "all" || st.filter === "archived" || s.engine === st.filter) && (!q || (s.title || "").toLowerCase().includes(q)));
    let h = "";
    for (const g of Object.keys(GROUPS)) {
      const rows = vis.filter((s) => groupOf(s) === g);
      if (rows.length) h += `<div class="grp">${GROUPS[g]}</div>` + rows.map(rowHTML).join("");
    }
    // whose conversations did not come: Azaria's, and each Claude app that runs (one that is not running is no news)
    const eng = st.engines || {}, down = [];
    if (eng.azaria && !eng.azaria.ok) down.push(L("עזריה", "Azaria"));
    if (eng.claudes) { for (const [id, v] of Object.entries(eng.claudes)) if (v && !v.ok && (claudeApp(id) || {}).installed !== false) down.push(claudeName(id)); }
    else if (eng.claude && !eng.claude.ok) down.push("Claude");
    if (down.length) h += `<div class="empty">${esc(down.join(L(" ו-", " and ")))}: ${L("השיחות לא נטענו כרגע", "the conversations did not load right now")}</div>`;
    const rows = h || `<div class="empty">${st.q ? L("אין שיחה שמתאימה לחיפוש", "No conversation matches the search") : L("עדיין אין שיחות. התחילו שיחה חדשה.", "No conversations yet. Start a new one.")}</div>`;
    if (rows !== listHTML) el.rows.innerHTML = listHTML = rows;
  }
  // A phone has no hover, and a «⋯» drawn for that reason alone stood under every title as a stray three dots (the
  // owner, group msg 3631, his own photo). So the row's menu is drawn for the open row and at a desk on hover, and on a
  // phone a LONG PRESS on a row opens that same menu; the click that ends the press is swallowed, so the press does not
  // also open the conversation.
  let pressT = 0, pressX = 0, pressY = 0, pressed = false;
  const pressStop = () => { clearTimeout(pressT); pressT = 0; };
  el.rows.addEventListener("pointerdown", (e) => {
    const row = e.target.closest(".row");
    pressed = false;
    if (!row || e.target.closest(".rmenu")) return;
    pressX = e.clientX; pressY = e.clientY;
    pressT = setTimeout(() => { pressT = 0; pressed = true; st.pop = "row"; st.popId = row.dataset.s; render(["pop"]); }, 450);
  });
  // a finger that moves is a scroll, not a press
  el.rows.addEventListener("pointermove", (e) => { if (pressT && (Math.abs(e.clientX - pressX) > 8 || Math.abs(e.clientY - pressY) > 8)) pressStop(); });
  for (const ev of ["pointerup", "pointercancel", "pointerleave"]) el.rows.addEventListener(ev, pressStop);
  el.rows.addEventListener("click", (e) => { if (!pressed) return; pressed = false; e.preventDefault(); e.stopPropagation(); }, true);
  function renderFoot() {
    const all = claudes(), on = all.filter((x) => x.installed && x.signed_in).length, any = all.some((x) => x.installed);
    // none answers: not run by the office at all, or run and not answering (DGO-2126)
    const state = !st.models ? L("בודק…", "Checking…") : !any ? (all.length && all.every((x) => claudeState(x) === "absent") ? L("Claude לא פועל בלשכה", "Claude is not running in the office") : L("Claude לא עונה כרגע", "Claude is not answering right now"))
      : all.length > 1 ? L(`${on} מתוך ${all.length} יישומי Claude מחוברים`, `${on} of ${all.length} Claude apps signed in`) : on ? L("Claude מחובר", "Claude is signed in") : L("Claude לא מחובר", "Claude is not signed in");
    const dot = any ? (on ? "ok" : "wait") : "";
    el.foot.innerHTML = `
      <button type="button" class="acct" data-act="account" title="${L("Claude בתוך עזריה", "Claude inside Azaria")}">
        <span class="avatar" aria-hidden="true">${ic("msg", "sm")}</span>
        <span class="who"><b>Claude</b><small><span class="dot ${dot}"></span>${state}</small></span></button>
      <button type="button" class="acct" data-act="providers" title="${L("ספקים, מחשבים ויישומים — איפה שיחה יכולה לרוץ", "Providers, computers and apps — where a conversation can run")}">
        <span class="avatar" aria-hidden="true">${ic("sliders", "sm")}</span>
        <span class="who"><b>${L("איפה זה רץ", "Where it runs")}</b><small>${L("ספקים, מחשבים ויישומים", "Providers, computers and apps")}</small></span></button>`;
  }

  // ── the conversation ─────────────────────────────────────────────────────────────────────────
  function engineChoice() {
    // the last choice on this device, while it can still be used (Claude signed in, the provider reachable)
    const p = st.pick;
    if (p && (p.engine === "claude" ? !st.models || claudeOk(p.app) : !p.provider || routable(p.provider))) return p;
    // no choice on this device: the office's default engine (PUT /v1/engine; the owner, msg 1895: «עזריה … משתמש במה
    // שמוגדר ברירת מחדל (כרגע זה קלוד דסקטופ דרך יישום עזריה)»), while that Claude app is signed in
    const o = st.models && st.models.office_engine;
    if (o && o.engine === "claude" && claudeOk(o.app)) return { engine: "claude", app: o.app };
    const d = st.models && st.models.azaria && st.models.azaria.default;
    // a default whose provider cannot be reached (no key) gives way to the first provider that can — on the model the
    // office picks of it (`pick`, the door's model-pick.mjs: its flagship, never an open model like Gemma, DGO-3870)
    if (d && !routable(d.provider)) {
      for (const g of (st.models.azaria.groups || [])) if (routable(g.id) && (g.models || []).length) return { engine: "azaria", provider: g.id, model: g.pick || g.models[0].id };
      const c = claudes().find((x) => x.installed && x.signed_in);
      if (c) return { engine: "claude", app: c.id };
    }
    return d ? { engine: "azaria", provider: d.provider, model: d.model } : { engine: "azaria" };
  }
  // a model as a person names it — «Qwen 3.5 · 4B», «DeepSeek V4 Pro»; the id is the tooltip's
  const FAMILY = { qwen: "Qwen", lfm: "LFM", gemma: "Gemma", llama: "Llama", phi: "Phi", mistral: "Mistral", granite: "Granite" };
  function prettyModel(id) {
    const s = String(id || "");
    const m = /^([a-z]+)(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)b$/i.exec(s);  // qwen3.5:4b, lfm3:1.7b
    if (m) return `${FAMILY[m[1].toLowerCase()] || m[1]} ${m[2]} · ${m[3]}B`;
    if (/^deepseek-/i.test(s)) return s.replace(/^deepseek/i, "DeepSeek").replace(/-/g, " ").replace(/\bv(\d)/i, "V$1").replace(/\b(flash|pro|chat|reasoner)\b/gi, (w) => w[0].toUpperCase() + w.slice(1).toLowerCase());
    return "";
  }
  function modelName(choice) {
    if (!choice) return "";
    if (choice.engine === "claude") return claudeName(choice.app);
    const groups = (st.models && st.models.azaria && st.models.azaria.groups) || [];
    for (const g of groups) for (const m of g.models || []) if (g.id === choice.provider && m.id === choice.model) return shownModel(m);
    return prettyModel(choice.model) || choice.model || L("עזריה", "Azaria");
  }
  // ONE MODEL, MORE THAN ONE WAY IN (DGO-3871, msg 6480: «שיהיה ברור לאיזה ספק ההודעה הולכת כשיש כמה ספקים לאותו
  // מודל»). A gateway — OpenRouter — lists other companies' models by «author/slug» («meta/muse-glimmer-1.5»), named
  // «Meta: Muse Glimmer 1.5»; Z.ai's own route and its Coding Plan list the same GLM models. Two ids are one model when
  // they are equal without the author, a word variant («:batch») and with «.» as «-» — the group's relay says the same
  // (azaria-group relay/route.py `_model_key`), and a model with more than one way in names its provider everywhere.
  const modelKey = (id) => String(id || "").toLowerCase().split("/").pop().replace(/:[a-z]+$/, "").replace(/\./g, "-");
  const isGateway = (g) => { const ms = (g && g.models) || []; return ms.filter((m) => String(m.id).includes("/")).length * 2 > ms.length; };
  // a model as the sheet and the pill say it: «Muse Glimmer 1.5» (its company is the fold it sits in), «Qwen 3.5 · 4B»
  const shownModel = (m) => prettyModel(m.id) || String(m.name || "").replace(/^[^:/]{1,40}:\s+/, "") || m.id;
  function twoWays(choice) {
    const groups = (st.models && st.models.azaria && st.models.azaria.groups) || [], k = modelKey(choice.model);
    const g = groups.find((x) => x.id === choice.provider);
    return !!g && !isLocal(g.id) && (isGateway(g) || groups.some((x) => x.id !== g.id && !isLocal(x.id) && (x.models || []).some((m) => modelKey(m.id) === k)));
  }
  // the choice as the place it runs in: a local model names its computer («Qwen 3.5 · 4B · Dell»), a model with more
  // than one way in its provider («GLM-5.4 · GLM · Z.ai», «Muse Glimmer 1.5 · OpenRouter»)
  const placeName = (choice) => (choice && choice.engine === "azaria" && isLocal(choice.provider) ? `${modelName(choice)} · ${computerName(choice.provider)}`
    : choice && choice.engine === "azaria" && choice.provider && twoWays(choice) ? `${modelName(choice)} · ${groupName(choice.provider)}` : modelName(choice));
  // a provider the harness cannot reach (no key) is shown, and cannot be chosen
  const routable = (provider) => { const r = st.models && st.models.azaria && st.models.azaria.routableProviders; return !Array.isArray(r) || r.includes(provider); };
  // a model on a computer of the office (an Ollama, here or on a linked office: `dgo-ollama-<office>`), and that
  // computer as the link named it («Dell») — the door says it, from the registry the link wrote
  const isLocal = (provider) => /^dgo-ollama-|ollama|local/.test(provider || "");
  const computerName = (provider) => (st.models && st.models.computers && st.models.computers[provider]) || String(provider || "").replace(/^dgo-ollama-/, "");
  const groupName = (id) => { for (const g of (st.models && st.models.azaria && st.models.azaria.groups) || []) if (g.id === id) return g.name || g.id; return id; };
  // WHERE A NEW CONVERSATION RUNS (DGO-2032, the owner: «אני מתחיל שיחה ובוחר איפה זה רץ»): Azaria on a model in
  // the cloud, Azaria on a computer of the office, or the official Claude app. One card each, on the new
  // conversation's screen; the model inside a place is the composer's pill. A place that cannot run now opens
  // what it needs (a key from the secrets, the app's sign-in) instead of being a dead button.
  function places() {
    const az = st.models && st.models.azaria, d = az && az.default, ch = engineChoice();
    const groups = ((az && az.groups) || []).filter((g) => (g.models || []).length);
    const out = [];
    const cloud = groups.filter((g) => !isLocal(g.id));
    if (cloud.length) {
      // the cloud card follows the choice when it is a cloud one, else the default, else the first that can run
      const g = (ch.engine === "azaria" && ch.provider && !isLocal(ch.provider) && cloud.find((x) => x.id === ch.provider))
        || (d && cloud.find((x) => x.id === d.provider && routable(x.id))) || cloud.find((x) => routable(x.id)) || cloud[0];
      const m = ch.provider === g.id && ch.model ? ch.model : d && d.provider === g.id ? d.model : g.pick || g.models[0].id;
      out.push({ key: "cloud", pick: { engine: "azaria", provider: g.id, model: m }, icon: "zap", name: L("עזריה", "Azaria"), sub: `${g.name || g.id} · ${L("בענן", "in the cloud")}`, ok: routable(g.id) });
    }
    for (const g of groups.filter((x) => isLocal(x.id))) {
      const m = ch.provider === g.id && ch.model ? ch.model : d && d.provider === g.id ? d.model : g.pick || g.models[0].id;
      out.push({ key: g.id, pick: { engine: "azaria", provider: g.id, model: m }, icon: "cpu", name: L("עזריה", "Azaria"), sub: `${L("מקומי", "local")} · ${computerName(g.id)}`, ok: routable(g.id) });
    }
    // every Claude app of the office: the first, and each further account (DGO-1920 instances)
    for (const c of claudes()) out.push({ key: `claude:${c.id}`, pick: { engine: "claude", app: c.id }, icon: "msg", name: claudeName(c.id),
                                          sub: c.key ? L("חשבון Claude נוסף", "Another Claude account") : L("היישום הרשמי", "The official app"), ok: !!(c.installed && c.signed_in),
                                          // not run by the office at all, or run and not answering: two different things (DGO-2126)
                                          off: claudeState(c) === "absent", down: !c.installed && claudeState(c) !== "absent" });
    // …and every Claude Desktop of a LINKED office: a place to open, not one to run a conversation in from here
    for (const c of remoteClaudes()) out.push({ key: `remote:${c.id}`, open: c.id, icon: "msg", name: c.key ? `Claude ${c.key}` : "Claude",
                                                sub: c.office_name || c.office, ok: !!(c.installed && c.signed_in), installed: c.installed });
    return out;
  }
  const placeOf = (ch) => (ch.engine === "claude" ? `claude:${(claudeApp(ch.app) || claudeApp() || { id: "bina-claude" }).id}` : ch.provider && isLocal(ch.provider) ? ch.provider : "cloud");
  const selected = (p, sel) => !!p.ok && !p.open && p.key === sel;
  function placesHTML() {
    const sel = placeOf(engineChoice());
    const cards = places().map((p) => {
      // a Claude Desktop of a linked office: its own screen, on that office — the card opens it, and never pretends
      // a conversation here would run in it (msg 3367)
      if (p.open) {
        const why = p.ok ? "" : p.installed === false ? L("לא עונה כרגע", "Not answering right now") : L("לא מחובר", "Not signed in");
        return `<a class="place" href="${esc(`${sibling("console")}/go/${p.open}`)}" target="${outTarget}" rel="noopener" title="${esc(`${p.sub}: ${L("פתיחה במסך של Claude ששם", "open in that office's Claude screen")}`)}">
          ${ic(p.icon)}<span class="pn">${esc(p.name)}</span><small dir="auto">${esc(p.sub)}</small>${why ? `<em>${esc(why)}</em>` : ""}</a>`;
      }
      const why = p.ok ? "" : p.off ? L("לא פועל בלשכה", "Not running in the office") : p.down ? L("לא עונה כרגע", "Not answering right now")
        : p.key.startsWith("claude:") ? L("לא מחובר", "Not signed in") : p.icon === "cpu" ? L("לא עונה כרגע", "Not answering right now") : L("צריך מפתח", "Needs a key");
      return `<button type="button" class="place" role="radio" aria-checked="${selected(p, sel)}" ${p.ok ? `data-pick='${esc(JSON.stringify(p.pick))}'` : `data-act="providers"`} title="${esc(why || p.sub)}">
        ${ic(p.icon)}<span class="pn">${esc(p.name)}</span><small dir="auto">${esc(p.sub)}</small>${why ? `<em>${esc(why)}</em>` : ""}</button>`;
    }).join("");
    return `<div class="where" role="radiogroup" aria-label="${L("איפה השיחה תרוץ", "Where the conversation runs")}"><span class="wl">${L("איפה זה רץ", "Where it runs")}</span><div class="places">${cards}
      <button type="button" class="place add" data-act="providers" title="${L("ספקים, מחשבים ויישומים", "Providers, computers and apps")}">${ic("plus")}<span class="pn">${L("עוד מקום", "Another place")}</span><small>${L("ספק, מחשב או יישום", "A provider, computer or app")}</small></button></div></div>`;
  }
  function renderTop() {
    const s = cur();
    let ttl, sub;
    if (st.cur === "new" || !st.cur) { ttl = L("שיחה חדשה", "New conversation"); sub = `<span class="eng ${engineChoice().engine === "claude" ? "" : "az"}">${engineChoice().engine === "claude" ? "Claude" : L("עזריה", "Azaria")}</span><bdi>${esc(placeName(engineChoice()))}</bdi>`; }
    else if (!s) { ttl = L("טוען…", "Loading…"); sub = ""; }
    else {
      ttl = titleOf(s);
      sub = `${s.engine === "claude" ? `<span class="eng">${esc(s.app_key ? `Claude ${s.app_key}` : "Claude")}</span>` : `<span class="eng az">${L("עזריה", "Azaria")}</span>`}<bdi>${esc(modelOf(s))}</bdi>${s.engine === "azaria" && costText(s.cost) ? `<span class="cost" dir="ltr" title="${esc(L("מה השיחה הזאת עלתה עד עכשיו", "What this conversation has cost so far"))}">${esc(costText(s.cost))}</span>` : ""}`;
    }
    const running = working(s);
    // ONE line: the title, then what it runs on (the owner, DGO-2575: two narrow lines were one too many). Opening
    // the conversation elsewhere is in its menu (☰ → the row's actions), not an icon here.
    el.top.innerHTML = `
      <button type="button" class="icbtn only-phone" data-act="drawer" title="${L("כל השיחות", "All conversations")}" aria-label="${L("כל השיחות", "All conversations")}">${ic("menu")}</button>
      <div class="ttl"><b dir="auto">${esc(ttl)}</b>${sub ? `<small>${sub}</small>` : ""}</div>
      ${!running ? "" : s && st.queued[s.id] ? `<span class="runpill only-desk"><span class="dot wait"></span>${L("בתור", "Queued")}</span>`
        : `<span class="runpill only-desk"><span class="dot run"></span>${L("עובד", "Working")}</span>`}
      <button type="button" class="icbtn only-phone" data-act="new" title="${L("שיחה חדשה", "New conversation")}" aria-label="${L("שיחה חדשה", "New conversation")}">${ic("new")}</button>`;
  }
  // the message on its way: the person's bubble, and what is happening to it
  // the per-conversation actions each engine allows beyond pinning: Azaria's harness renames and archives
  // (it has no delete — an archived conversation waits in «ארכיון» and comes back from there); a Claude
  // conversation is renamed and archived in the official app itself
  const ROW_ACTIONS = (s) => s.engine === "azaria"
    ? `<a class="opt" href="${esc(fullUi(s.id))}" target="${outTarget}" rel="noopener">${ic("ext")}<span class="nm">${L("פתיחה בממשק המלא", "Open in the full interface")}</span><span class="ds">${L("השיחה הזאת בממשק המלא של עזריה", "This conversation in Azaria's full interface")}</span></a>
       <button type="button" class="opt" data-act="rename" data-id="${esc(s.id)}">${ic("edit")}<span class="nm">${L("שינוי שם", "Rename")}</span><span class="ds">${L("השם שמופיע ברשימה ובראש השיחה", "The name shown in the list and at the top of the conversation")}</span></button>
       <button type="button" class="opt" data-act="${s.archived ? "unarchive" : "archive"}" data-id="${esc(s.id)}">${ic("trash")}<span class="nm">${s.archived ? L("החזרה מהארכיון", "Restore from the archive") : L("העברה לארכיון", "Move to the archive")}</span><span class="ds">${s.archived ? L("השיחה תחזור לרשימה", "The conversation returns to the list") : L("השיחה יוצאת מהרשימה ונשמרת בארכיון; אפשר להחזיר אותה בכל רגע", "The conversation leaves the list and is kept in the archive; it can come back at any time")}</span></button>`
    : `<a class="opt" href="${esc(officialClaude(s.app))}" target="${outTarget}" rel="noopener">${ic("ext")}<span class="nm">${L("פתיחה ביישום הרשמי", "Open in the official app")}</span><span class="ds">${L("שינוי שם, ארכיון והרשאות של שיחת Claude נעשים שם", "A Claude conversation is renamed, archived and given permissions there")}</span></a>`;
  const outboxHTML = (o) => `<div class="msg-u" dir="auto">${esc(o.text)}</div>
    <div class="typing" role="status"><span class="dot run"></span>${o.claude ? L("שולחים ל-Claude…", "Sending to Claude…") : L("שולחים לעזריה…", "Sending to Azaria…")}</div>`;
  function renderBody() {
    if ((st.cur === "new" || !st.cur) && st.outbox && st.outbox.id === "new") {
      el.body.className = "thread";
      el.body.innerHTML = `<div class="col">${outboxHTML(st.outbox)}</div>`;
      return;
    }
    if (st.cur === "new" || !st.cur) {
      el.body.className = "hero";
      el.body.innerHTML = `<div class="hero-title"><span class="mark mk-az" aria-hidden="true"><svg viewBox="215 215 570 570" aria-hidden="true" focusable="false"><rect class="t" x="215" y="215" width="570" height="570"/><rect class="m" x="464.38" y="286.25" width="71.25" height="427.5" rx="19.24"/></svg></span><h2>${L("במה נעבוד היום?", "What shall we work on today?")}</h2></div>${placesHTML()}
        <div class="sugg"><button type="button" data-say="${L("מה פתוח ומה הבא בתור?", "What is open, and what is next?")}">${L("מה פתוח ומה הבא בתור", "What is open and what is next")}</button>
        <button type="button" data-say="${L("בדוק שהלשכה בריאה ודווח בקצרה.", "Check that the office is healthy and report briefly.")}">${L("בדוק שהלשכה בריאה", "Check the office is healthy")}</button>
        <button type="button" data-say="${L("סכם לי את מה שקרה היום בלשכה.", "Summarize what happened in the office today.")}">${L("סכם לי את היום", "Summarize my day")}</button></div>`;
      return;
    }
    el.body.className = "thread";
    if (!view.col || view.for !== st.cur || !el.body.contains(view.col)) {
      el.body.innerHTML = "";
      view.col = document.createElement("div"); view.col.className = "col";
      el.body.appendChild(view.col); view.nodes.clear(); view.for = st.cur;
    }
    const near = el.body.scrollHeight - el.body.scrollTop - el.body.clientHeight < 120;
    patchThread(threadBlocks());
    if (near || st.scrollDown) { el.body.scrollTop = el.body.scrollHeight; st.scrollDown = false; }
    el.down.hidden = el.body.scrollHeight - el.body.scrollTop - el.body.clientHeight < 240;
  }

  // ── the conversation, block by block ─────────────────────────────────────────────────────────
  // Each block is drawn once into its own node, keyed, and redrawn only when its signature changes: an open
  // row stays open, a selection stays selected, and a conversation of thousands of events stays fast while
  // its newest answer streams in.
  const view = { col: null, nodes: new Map(), for: null };
  const nodeOf = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
  const info = (key, html) => ({ k: "info", key, html });
  function patchThread(blocks) {
    const col = view.col, keep = new Set();
    let prev = null;
    for (const b of blocks) {
      const sig = sigOf(b);
      let n = view.nodes.get(b.key);
      if (!n || n.sig !== sig) {
        const fresh = nodeOf(blockHTML(b));
        if (!fresh) continue;
        fresh.dataset.key = b.key;
        if (n) n.el.replaceWith(fresh);
        n = { el: fresh, sig };
        view.nodes.set(b.key, n);
      }
      const want = prev ? prev.nextSibling : col.firstChild;
      if (n.el !== want) col.insertBefore(n.el, want);
      prev = n.el; keep.add(b.key);
    }
    for (const [k, n] of view.nodes) if (!keep.has(k)) { n.el.remove(); view.nodes.delete(k); }
  }
  const opened = (key) => st.openTools.has(`${st.cur}:${key}`);
  function sigOf(b) {
    switch (b.k) {
      case "u": return `u|${b.editable ? 1 : 0}|${b.text}`;
      case "a": return `a|${b.acts || ""}|${b.last ? 1 : 0}|${b.text}`;
      case "work": return `w|${b.live ? 1 : 0}|${opened(b.key) ? 1 : 0}|${workLabel(b).text}|${b.steps.length}|${b.steps.map((s) => (s.ok === null ? "-" : s.ok ? "+" : "x")).join("")}`;
      case "sum": return `s|${opened(b.key) ? 1 : 0}|${b.text.length}`;
      case "err": case "warn": return `${b.k}|${b.retry ? 1 : 0}|${b.goneOn ? 1 : 0}|${b.soon ? 1 : 0}|${b.on ? `${b.on.to.provider}/${b.on.to.model}` : ""}|${b.text}`;
      case "live": return `l|${b.secs}|${b.think.length}|${b.text}`;
      // the free answer's words are left out: typing in it must never redraw the card under the cursor
      case "q": return `q|${b.busy ? 1 : 0}|${JSON.stringify(b.call)}|${Object.values(st.answers[b.call.call_id] || {}).map((a) => a.selected.join("\u0001")).join("\u0002")}`;
      case "todo": return `t|${JSON.stringify(b.items)}`;
      default: return `i|${b.html}`;
    }
  }
  // why a turn failed, in words; the engine's own sentence stays one tap away
  // the failures that pass by themselves (the harness's own retry policy): the door continues such a turn once
  const PASSING = /^(TRANSPORT|SERVER|TIMEOUT|RATE_LIMIT|EMPTY_RESPONSE)\b/;
  // ONE MODEL'S OWN CEILING (DGO-3870, msg 6460): a 429 that names one model's input tokens a minute — Gemma 4 31B IT's
  // 16,000 on Examplex, under one Azaria turn — is neither a busy provider nor a quota that ran out, and it was said as
  // both. It is said as what it is, and the door goes on on the same provider's next model (server.mjs
  // goOnAfterFailure; the session's `went_on` says which). Read as the door reads it (adapter/model-pick.mjs perMinuteCap).
  function capOf(raw) {
    const t = String(raw || "");
    if (!/\b429\b|RESOURCE_EXHAUSTED|rate.?limit|quota/i.test(t) || /PerDay|per[ _-]day/i.test(t)) return null;
    if (!/InputTokensPer(?:Model)?PerMinute|input[ _-]?tokens?[ _-]?(?:count[ _-]?)?per[ _-]?minute/i.test(t)) return null;
    const ID = "([A-Za-z0-9](?:[\\w.:-]*\\w)?)";
    const id = /InputTokensPer(?:Model)?PerMinute/.exec(t), own = id ? t.slice(id.index, id.index + 600) : "";
    const line = new RegExp(`input_token_count[^,\\n]*,\\s*limit:\\s*(\\d+)(?:,\\s*model:\\s*${ID})?`).exec(t);
    const n = (/quotaValue\W+(\d+)/.exec(own) || [])[1] || (line && line[1]) || (/([\d,]+) input tokens per minute/i.exec(t) || [])[1];
    const model = (new RegExp(`"model\\W+${ID}`).exec(own) || [])[1] || (line && line[2]) || null;
    if (!model && !(id && /PerModel/.test(id[0]))) return null;
    return { cap: n ? Number(String(n).replace(/,/g, "")) || null : null, model };
  }
  // «Gemma 4 31B IT מקבל עד 16,000 טוקני קלט בדקה, וכל בקשה של עזריה שולחת לו כ־15,700 — כבר השנייה בדקה עוברת את
  // התקרה. זו תקרה של המודל, לא מכסה שנגמרה.» A request's size is the harness's measure of one request (the door's
  // record, `on`); the 429 is about what a minute added up, so without that size it says only that the minute passed it.
  function capHe(c, on) {
    const who = on && on.from ? modelName({ engine: "azaria", ...on.from }) : (c && c.model) || L("המודל", "The model");
    const cap = (on && on.cap) || (c && c.cap), size = on && on.size ? Math.round(on.size / 100) * 100 : 0;
    const n = (x) => Number(x).toLocaleString("en-US");
    const ceiling = L("זו תקרה של המודל, לא מכסה שנגמרה.", "That is the model's own ceiling, not a quota that ran out.");
    if (!cap) return `${L(`${who} מוגבל בטוקני קלט לדקה, והבקשות של עזריה עברו את התקרה שלו.`, `${who} has a cap of input tokens a minute, and Azaria's requests went over it.`)} ${ceiling}`;
    const over = !size ? L("והבקשות של עזריה עברו אותה בתוך דקה.", "and Azaria's requests went over it within a minute.")
      : size >= cap ? L(`וכל בקשה של עזריה שולחת לו כ־${n(size)} — יותר מהתקרה.`, `and each Azaria request sends it about ${n(size)} — more than the ceiling.`)
      : L(`וכל בקשה של עזריה שולחת לו כ־${n(size)} — כבר השנייה בדקה עוברת את התקרה.`, `and each Azaria request sends it about ${n(size)} — the second one in a minute is over it.`);
    return `${L(`${who} מקבל עד ${n(cap)} טוקני קלט בדקה,`, `${who} takes at most ${n(cap)} input tokens a minute,`)} ${over} ${ceiling}`;
  }
  function reasonHe(raw) {
    const t = String(raw || "");
    if (/vault:|broker\/lease|connections:8990/i.test(t)) return L("המפתח של המודל לא נקרא מהכספת של הלשכה.", "The model's key was not read from the office's vault.");
    // one model's per-minute ceiling first: its 429 may carry «401» in a number (a retry delay, a quota value)
    const cap = capOf(t);
    if (cap) return capHe(cap);
    if (/401|unauthori[sz]ed|api[ _-]?key|credential|authentication/i.test(t)) return L("ספק המודל לא קיבל את המפתח.", "The model provider did not accept the key.");
    if (/429|rate.?limit|quota|too many requests|overloaded|529/i.test(t)) return L("ספק המודל עמוס או שהמכסה נגמרה.", "The model provider is overloaded, or the quota ran out.");
    if (/timed? ?out|timeout|deadline/i.test(t)) return L("ספק המודל לא ענה בזמן.", "The model provider did not answer in time.");
    if (/context|too long|maximum.*tokens|prompt is too long/i.test(t)) return L("השיחה ארוכה מדי למודל הזה.", "The conversation is too long for this model.");
    if (/ECONNREFUSED|ENOTFOUND|unreachable|fetch failed|network|socket/i.test(t)) return L("אין חיבור לספק המודל.", "No connection to the model provider.");
    if (/transport failed|ECONNRESET/i.test(t)) return L("החיבור לספק המודל נפל באמצע.", "The connection to the model provider dropped midway.");
    return L("המודל החזיר שגיאה.", "The model returned an error.");
  }
  const STEP_IC = (name) => (/bash|shell|exec|command/i.test(name) ? "term" : /edit|write|patch|replace/i.test(name) ? "pen" : /read|view/i.test(name) ? "file" : "tool");
  // A step as a person reads it (msg 2815, DGO-2575). The row printed the tool's argument as it came, and a phone
  // cut it from the end: «/workspace/office/apps/azaria-group/AGE…» lost the one word that mattered, and every
  // command opened with «cd /workspace/office && ». So a file leads with its NAME, then the two folders above it,
  // dim — never the office's root, whatever it is called on the machine — and a command loses its leading `cd`.
  const FILE_STEP = /read|view|edit|write|patch|replace|create_file/i;
  function stepHTML(s) {
    const a = s.arg || s.name;
    if (FILE_STEP.test(s.name) && /^[~.]?\/?(?:[^\s/]+\/)+[^\s/]+$/.test(a)) {
      const parts = a.split("/").filter((p) => p && p !== "." && p !== "~"), base = parts.pop(), dir = parts.slice(-2).join("/");
      return `<span class="mono fn" dir="ltr">${esc(base)}</span>${dir ? `<span class="mono fd" dir="ltr">${esc(dir)}</span>` : ""}`;
    }
    const shown = /bash|shell|exec|command/i.test(s.name) ? a.replace(/^\s*cd\s+\S+\s*&&\s*/, "") : a;
    return `<span class="mono" dir="ltr">${esc(shown)}</span>`;
  }
  function blockHTML(b) {
    switch (b.k) {
      case "u":
        return `<div class="uwrap"><div class="msg-u" dir="auto">${esc(b.text)}</div>${b.editable ? `<div class="uacts">
          <button type="button" class="icbtn" data-edit="${b.seq}" title="${L("עריכת ההודעה — נפתחת גרסה חדשה של השיחה מהנקודה הזאת", "Edit the message — a new version of the conversation opens from this point")}" aria-label="${L("עריכת ההודעה", "Edit the message")}">${ic("edit", "sm")}</button></div>` : ""}</div>`;
      case "a":
        return `<div class="msg-a${b.last ? " last" : ""}"><div class="md" dir="auto">${markdown(b.text)}</div>${b.acts ? `<div class="acts">
          <button type="button" class="icbtn" data-copy="${b.acts}" title="${L("העתקת התשובה", "Copy the answer")}" aria-label="${L("העתקת התשובה", "Copy the answer")}">${ic("copy", "sm")}</button></div>` : ""}</div>`;
      case "work": {
        const lb = workLabel(b), open = opened(b.key);
        return `<div class="tools work${open ? " open" : ""}${b.live ? " live" : ""}"><button type="button" data-act="tools" data-key="${esc(`${st.cur}:${b.key}`)}" aria-expanded="${open}" title="${L("מה נעשה בדרך", "What was done on the way")}">${b.live ? `<span class="dot run"></span>` : ic("tool", "sm")}<span class="wl">${esc(lb.text)}</span>${lb.extra ? `<span class="plus">+${lb.extra}</span>` : ""}${ic("left", "sm chev")}</button>
          <ol>${b.steps.map((s) => s.kind === "think"
            ? `<li class="think">${ic("zap", "sm")}<div class="md" dir="auto">${markdown(s.text)}</div></li>`
            : `<li>${ic(STEP_IC(s.name), "sm")}<span class="step${s.ok === false ? " bad" : ""}" title="${esc(s.arg || s.name)}">${stepHTML(s)}</span>${s.ok === false ? `<span class="badge">${L("נכשל", "Failed")}</span>` : ""}</li>`).join("")}</ol></div>`;
      }
      case "sum": {
        const open = opened(b.key);
        return `<div class="tools sum${open ? " open" : ""}"><button type="button" data-act="tools" data-key="${esc(`${st.cur}:${b.key}`)}" aria-expanded="${open}" title="${L("הסיכום שממנו השיחה ממשיכה", "The summary the conversation goes on from")}">${ic("file", "sm")}<span class="wl">${L("ממשיך משיחה קודמת — הסיכום", "Continued from an earlier conversation — the summary")}</span>${ic("left", "sm chev")}</button>
          <div class="sumbody md" dir="auto">${markdown(b.text.replace(CONTINUED, "").replace(/^[^\n]*\n/, ""))}</div></div>`;
      }
      case "err":
        // one plain line; the engine's own sentence is one tap away (copied by «פרטים»)
        // a turn over one model's per-minute cap goes on on the provider's next model (b.on: the door's record of it)
        if (b.goneOn) return `<div class="note quiet" role="note"><span>${esc(b.on ? capHe(capOf(b.text), b.on) : reasonHe(b.text))} ${b.on ? L(`התור המשיך על ${modelName({ engine: "azaria", ...b.on.to })}.`, `The turn went on on ${modelName({ engine: "azaria", ...b.on.to })}.`) : L("עזריה ניסה שוב לבד.", "Azaria tried again by itself.")}</span></div>`;
        if (b.soon) return `<div class="note quiet" role="status"><span class="dot run"></span><span>${esc(b.on ? capHe(capOf(b.text), b.on) : reasonHe(b.text))} ${b.on ? L(`ממשיך על ${modelName({ engine: "azaria", ...b.on.to })}…`, `Going on on ${modelName({ engine: "azaria", ...b.on.to })}…`) : L("עזריה מנסה שוב לבד…", "Azaria is trying again by itself…")}</span></div>`;
        return `<div class="note err" role="alert"><span><b>${L("לא הצלחתי לענות:", "I could not answer:")}</b> ${esc(b.on ? capHe(capOf(b.text), b.on) : reasonHe(b.text))} <button type="button" class="linkish" data-act="raw" title="${esc(b.text)}">${L("פרטים", "Details")}</button></span>${b.retry ? `<button type="button" class="btn sm" data-act="retry">${ic("up", "sm")}${L("נסה שוב", "Try again")}</button>` : ""}</div>`;
      case "warn":
        return `<div class="note warn"><span>${esc(b.text)}</span>${b.retry ? `<button type="button" class="btn sm ghost" data-act="retry">${L("המשך מאיפה שנעצר", "Go on from where it stopped")}</button>` : ""}</div>`;
      case "live":
        // the model's own words from its first one: its thinking as it is written (the newest lines, faded above),
        // then the answer as it grows — as Claude and ChatGPT show a turn that is still thinking
        return `<div class="msg-a streaming">${b.think && !b.text ? `<div class="thinking" role="status"><span class="wl"><span class="dot run"></span>${L("חושב", "Thinking")}${b.secs ? ` · ${b.secs}` : "…"}</span><div class="tail" dir="auto">${esc(b.think.slice(-360))}</div></div>` : ""}${b.text ? `<div class="md" dir="auto">${markdownLive(b.text)}</div>` : ""}</div>`;
      case "q": return questionHTML(b);
      case "todo": return todoHTML(b.items);
      case "cont": return `<div class="cont" role="note">${L("המשיך בלי הודעה חדשה ממך", "Went on without a new message from you")}</div>`;
      default: return `<div class="blk">${b.html}</div>`;
    }
  }
  // the answer still being written: rendered as it grows, never remembered (it changes with every letter)
  const markdownLive = (t) => { try { return MD ? MD.render(String(t)) : `<div class="plain">${legacyMarkdown(t)}</div>`; } catch { return esc(t); } };
  // What Azaria asked (ask_user_question), answered right here: the options as buttons, a free answer beside
  // them, one send for the whole call — the harness takes one item per question.
  function questionHTML(b) {
    const ans = st.answers[b.call.call_id] || {};
    const items = (b.call.questions || []).map((q) => {
      const a = ans[q.id] || { selected: [], custom: "" };
      const opts = (q.options || []).map((o) => `<button type="button" class="qopt" data-qcall="${esc(b.call.call_id)}" data-qid="${esc(q.id)}" data-qopt="${esc(o.label)}" data-multi="${q.multiSelect ? 1 : 0}" aria-pressed="${a.selected.includes(o.label)}"><span dir="auto">${esc(o.label)}</span>${o.description ? `<small dir="auto">${esc(o.description)}</small>` : ""}</button>`).join("");
      return `<div class="qitem">${q.header ? `<span class="qh" dir="auto">${esc(q.header)}</span>` : ""}<p dir="auto">${esc(q.question)}</p>${q.detail ? `<div class="md qdetail" dir="auto">${markdown(q.detail)}</div>` : ""}
        ${opts ? `<div class="qopts" role="group">${opts}</div>` : ""}
        <input class="field qcustom" type="text" dir="auto" data-qcall="${esc(b.call.call_id)}" data-qid="${esc(q.id)}" placeholder="${opts ? L("או תשובה משלך…", "Or an answer of your own…") : L("התשובה שלך…", "Your answer…")}" value="${esc(a.custom || "")}" aria-label="${L("תשובה חופשית", "A free answer")}"></div>`;
    }).join("");
    return `<div class="qcard" role="group" aria-label="${L("עזריה שואל", "Azaria asks")}"><div class="qhead">${ic("msg", "sm")}<b>${L("עזריה שואל", "Azaria asks")}</b><span class="qstate">${L("מחכה לתשובה שלך", "Waiting for your answer")}</span></div>${items}
      <div class="btns"><button type="button" class="btn" data-act="answer" data-qcall="${esc(b.call.call_id)}" ${b.busy ? "disabled" : ""}>${b.busy ? L("שולח…", "Sending…") : L("שליחת התשובה", "Send the answer")}</button></div></div>`;
  }
  // Azaria's plan for this turn (the harness's todo list), as Claude Code shows its checklist
  function todoHTML(items) {
    const done = items.filter((t) => t.status === "completed").length;
    return `<div class="todo"><div class="qhead">${ic("check", "sm")}<b>${L("התוכנית", "The plan")}</b><span class="qstate">${L(`${done} מתוך ${items.length}`, `${done} of ${items.length}`)}</span></div>
      <ol>${items.map((t) => `<li class="${esc(t.status)}">${t.status === "completed" ? ic("check", "sm") : t.status === "in_progress" ? `<span class="dot run"></span>` : `<span class="dot"></span>`}<span dir="auto">${esc(t.content)}</span></li>`).join("")}</ol></div>`;
  }
  // everything the open conversation shows, in order: the way to its beginning, its blocks, then what is
  // happening now (the live answer, a message on its way, a question waiting for the person, the plan)
  function threadBlocks() {
    const s = cur();
    if (st.loadedFor !== st.cur) return [info("loading", `<div class="typing"><span class="dot run"></span>${L("טוען את השיחה…", "Loading the conversation…")}</div>`)];
    const out = [];
    if (st.loadingOld) out.push(info("old", `<div class="more-old" role="status"><span class="dot run"></span>${L("טוען את כל השיחה מתחילתה…", "Loading the whole conversation from its start…")}</div>`));
    else if (st.more && !st.full.has(st.cur)) out.push(info("old", `<button type="button" class="more-old" data-act="older" title="${L("טעינת כל ההודעות הקודמות של השיחה", "Load every earlier message of the conversation")}">${ic("up", "sm")}${L("הצגת כל השיחה מתחילתה", "Show the whole conversation from its start")}</button>`));
    else if (st.capped && st.full.has(st.cur)) out.push(info("old", `<div class="more-old">${L("מוצגים 3,000 האירועים האחרונים, כל מה שהדלת של Claude שומרת. השיחה כולה ביישום הרשמי.", "Showing the last 3,000 events, all that Claude's door keeps. The whole conversation is in the official app.")}</div>`));
    const blocks = toBlocks(st.events);
    const live = working(s), azaria = !!(s && s.engine === "azaria");
    // one row of actions per answer, under its last text (an answer is everything between two messages of the
    // person); the answer still being written gets none yet
    let from = 0, endA = -1, newest = -1;
    const close = (i) => { if (endA >= 0) { blocks[endA].acts = `${from}-${endA}`; newest = endA; } from = i + 1; endA = -1; };
    blocks.forEach((b, i) => { if (b.k === "u" || b.k === "sum") close(i); else if (b.k === "a") endA = i; });
    if (endA >= 0 && !(live && !(st.pending && st.pending.id === st.cur))) close(blocks.length);
    if (newest >= 0) blocks[newest].last = true;
    // a message of the person can be edited into a new version of the conversation (Azaria's fork)
    if (azaria && !live) for (const b of blocks) if (b.k === "u" && b.seq > 0) b.editable = true;
    // the work still being done, and a failed turn that can go on
    const tail = blocks[blocks.length - 1];
    // one running mark at a time: the work row runs only while nothing is streaming below it
    const streaming = st.stream.id === st.cur && !!(st.stream.text || st.stream.think);
    if (live && tail && tail.k === "work" && !streaming) tail.live = true;
    if (!live && azaria && s.can_retry && tail && (tail.k === "err" || tail.k === "warn")) tail.retry = true;
    // the door's record of a turn that went on on the provider's next model, on the failure it followed (DGO-3870)
    const on = azaria && s.went_on && s.went_on.to ? s.went_on : null;
    if (on) for (const b of blocks) if (b.k === "err" && b.key === `n${on.seq}`) b.on = on;
    // a turn that died on a passing fault is continued by the door a few seconds later (server.mjs goOnAfterFailure):
    // until then the line says so, and offers no second continuation of its own. One that died on one model's per-minute
    // cap says so only once the door has moved it (`on`): the door may not (no other model, the person chose one) —
    // then the line is the failure as it is, with «נסה שוב»
    if (tail && tail.retry && tail.k === "err" && (tail.on || PASSING.test(tail.text)) && Date.now() - tail.at < 25000) { tail.retry = false; tail.soon = true; }
    out.push(...blocks);
    if (streaming) out.push({ k: "live", key: "live", text: st.stream.text, think: st.stream.think, secs: secsHe(Date.now() - st.stream.since) });
    if (st.pending && st.pending.id === st.cur && !arrived(st.events, st.pending)) out.push(info(`p${st.pending.at}`, `<div class="uwrap"><div class="msg-u" dir="auto">${esc(st.pending.text)}</div></div>`));
    // A message the Claude app did not take: why, in the door's words (its words back in the composer). Or one it is
    // not known to have taken: the words quoted, not offered again — and no note once the conversation shows them.
    let unsent = !st.handing.has(st.cur) ? st.unsent[st.cur] : null;
    if (unsent && unsent.maybe && unsent.text && st.events.some((e) => e.type === "user" && Number(e.seq) > unsent.since
        && String(e.text || "").trim() === unsent.text.trim())) unsent = null;
    const again = unsent && unsent.dead ? (unsent.fresh ? L(" ההודעה מחכה בשיחה חדשה.", " The message is waiting in a new conversation.") : L(" כדי לנסות שוב, פתחו שיחה חדשה.", " To try again, start a new conversation.")) : "";
    if (unsent) out.push(info(`x${unsent.said}`, unsent.maybe
      ? `<div class="note warn" role="status"><b>${L("לא ידוע אם נשלח", "Not known whether sent")}</b><span>${esc(unsent.error || "")}${esc(again)}</span>${unsent.text ? `<span class="quote" dir="auto">«${esc(unsent.text.slice(0, 300))}»</span>` : ""}</div>`
      : `<div class="note err" role="alert"><b>${L("לא נשלח", "Not sent")}</b><span>${esc(unsent.error || "")}${unsent.back ? L(" ההודעה חזרה לתיבת הכתיבה.", " The message is back in the composer.") : ""}${esc(again)}</span>${!unsent.back && !unsent.fresh && unsent.text ? `<span class="quote" dir="auto">«${esc(unsent.text.slice(0, 300))}»</span>` : ""}</div>`));
    if (s && s.engine === "claude" && s.waiting) {
      // Claude waits on a person (DGO-3597). Never a link away to the official app or claude.ai/code — the owner never
      // opens them (msg 5569). A QUESTION («input needed») is answered right here: one tap on an option, which its door
      // picks on the app's card; the first is the recommended one, and the office answers with it by itself at 10 min.
      // An APPROVAL is the app's own check of a person: said, never pressed from here.
      const q = s.question, asks = s.waiting === "input needed", busy = st.answering === s.id;
      if (asks && q && (q.options || []).length) {
        const opts = q.options.map((o) => `<button type="button" class="qopt" data-act="canswer" data-opt="${esc(o.label)}" aria-pressed="${!!o.chosen}" ${busy ? "disabled" : ""}><span dir="auto">${esc(o.label)}</span>${o.description ? `<small dir="auto">${esc(o.description)}</small>` : ""}</button>`).join("");
        out.push(info(`cq${s.waiting_since || ""}`, `<div class="qcard" role="group" aria-label="${L("Claude שואל", "Claude asks")}"><div class="qhead">${ic("msg", "sm")}<b>${L("Claude שואל", "Claude asks")}</b><span class="qstate">${busy ? L("שולח את התשובה…", "Sending the answer…") : L("מחכה לתשובה שלך", "Waiting for your answer")}</span></div>
          <div class="qitem"><p dir="auto">${esc(q.question || "")}</p><div class="qopts" role="group">${opts}</div></div>
          <span class="qnote">${L("בלי תשובה תוך 10 דקות, הלשכה עונה באפשרות הראשונה.", "With no answer in 10 minutes, the office answers with the first option.")}</span></div>`));
      } else {
        out.push(info("ask", `<div class="note ask"><b>${L("ממתין", "Waiting")}</b><span>${asks
          ? L("Claude שואל שאלה. היא תופיע כאן עם האפשרויות שלה בעוד רגע; בלי תשובה תוך 10 דקות, הלשכה עונה באפשרות הראשונה, ושאלה בלי אפשרויות היא מבטלת.", "Claude is asking a question. It shows here with its options in a moment; with no answer in 10 minutes, the office answers with the first option, and cancels a question that has none.")
          : L("Claude מחכה לאישור הרשאה. אישור הוא הבדיקה של היישום עצמו, ואף סקריפט לא לוחץ עליו; אחרי 10 דקות זה נרשם בלוח ההתראות.", "Claude is waiting for a permission approval. An approval is the app's own check, and no script presses it; after 10 minutes it goes on the notice board.")}</span></div>`));
      }
    }
    if (azaria) for (const call of s.questions || []) out.push({ k: "q", key: `q${call.call_id}`, call, busy: st.answering === call.call_id });
    if (azaria && Array.isArray(s.todos) && s.todos.length && s.todos.some((t) => t.status !== "completed")) out.push({ k: "todo", key: "todo", items: s.todos });
    if (st.outbox && st.outbox.id === st.cur) {
      out.push(info(`o${st.outbox.text.length}`, `<div class="uwrap"><div class="msg-u" dir="auto">${esc(st.outbox.text)}${st.outbox.files ? `<div class="ufiles">${st.outbox.files.map((f) => `<span>${ic("file", "sm")}${esc(f)}</span>`).join("")}</div>` : ""}</div></div>`));
      out.push(info("status", `<div class="typing" role="status"><span class="dot run"></span>${st.outbox.claude ? L("שולחים ל-Claude…", "Sending to Claude…") : st.outbox.files ? L("מעלים את הקבצים ושולחים לעזריה…", "Uploading the files and sending to Azaria…") : L("שולחים לעזריה…", "Sending to Azaria…")}</div>`));
    } else if (st.handing.has(st.cur) && st.queued[st.cur]) {
      // the office's Claude runs as many turns as it may at once: this message waits its turn, and goes by itself
      const q = st.queued[st.cur];
      out.push(info(`queued${q}`, `<div class="typing" role="status"><span class="dot wait"></span>${L("בתור ל-Claude", "Queued for Claude")}${q > 1 ? ` · ${L(`מקום ${q}`, `place ${q}`)}` : ""} — ${L("ההודעה תיכנס לבד כשאחת השיחות שרצות עכשיו תסתיים", "the message goes in by itself when one of the running conversations ends")}</div>`));
    } else if (st.handing.has(st.cur)) {
      out.push(info("status", `<div class="typing" role="status"><span class="dot run"></span>${L("מעבירים ל-Claude דרך היישום הרשמי…", "Handing over to Claude through the official app…")}</div>`));
    } else if (live && !streaming && !(tail && tail.live) && !(s && s.waiting)) {
      out.push(info("status", `<div class="typing" role="status"><span class="dot run"></span>${esc(azaria ? nowHe() : L("Claude עובד…", "Claude is working…"))}</div>`));
    }
    if (!blocks.length && !st.pending && !live && !st.outbox && !unsent) out.push(info("empty", `<div class="empty">${L("אין עדיין הודעות בשיחה הזאת.", "No messages in this conversation yet.")}</div>`));
    return out;
  }
  // What Azaria is doing right now, in words, from the newest event of the open turn, with the seconds since the
  // message went — the owner saw «עזריה עובד…» for 24 s and could not tell a slow start from a stuck one, and a
  // provider failing five times in a row said nothing at all (DGO-2758)
  function nowHe() {
    let i = st.events.length - 1;
    while (i >= 0 && !["turn.start", "turn.end", "user"].includes(st.events[i].type)) i--;
    const head = st.events[i], last = st.events[st.events.length - 1];
    const started = head && head.type === "turn.start";
    const p = st.pending && st.pending.id === st.cur ? st.pending : null;
    const since = p ? p.at : started ? Date.parse(head.at || "") : NaN;
    let text = L("עזריה מתחיל", "Azaria is starting");
    if (started && last && (last.type === "retry" || last.type === "retry.start")) {
      const why = [...st.events.slice(i)].reverse().find((e) => e.type === "retry");
      const n = Number(last.attempt) || Number(why && why.attempt) || 0;
      const of = n && why && why.of ? L(` מתוך ${why.of + 1}`, ` of ${why.of + 1}`) : "";
      text = `${L("הניסיון לא הצליח", "The attempt failed")}${why && why.reason ? ` (${reasonHe(why.reason).replace(/\.$/, "")})` : ""} — ${L("מנסה שוב", "trying again")}${n ? `, ${L(`ניסיון ${n + 1}`, `attempt ${n + 1}`)}${of}` : ""}`;
    } else if (started) text = last && last.type !== "turn.start" ? L("עזריה חושב", "Azaria is thinking") : L("עזריה מכין את ההקשר", "Azaria is preparing the context");
    const took = secsHe(Date.now() - since);
    return `${text}…${took ? ` · ${took}` : ""}`;
  }
  // a turn on screen counts its seconds as they pass: one redraw of the thread a second, only while it is live or
  // a failed turn is about to go on (only changed rows are redrawn: patchThread)
  setInterval(() => {
    const s = cur();
    if (document.hidden || !s || s.engine !== "azaria" || st.loadedFor !== st.cur) return;
    const last = st.events[st.events.length - 1];
    if (working(s) || (last && last.type === "turn.end" && Date.now() - Date.parse(last.at || "") < 26000)) render(["body"]);
  }, 1000);
  // what the composer shows depends on: which conversation, its engine and model, and whether Claude can be used
  const composerKey = () => {
    const s = cur(), app = s ? s.app : engineChoice().app;
    return [st.cur, s && s.engine, modelOf(s), JSON.stringify(engineChoice()), claudeOk(app), JSON.stringify(claudeSettings(s, app)), s && st.csetting[s.id] ? 1 : 0].join("|");
  };
  // a Claude conversation's two controls, as the official app's composer has them: the model with its effort, and the run mode
  function claudeControls(s, app) {
    const c = claudeSettings(s, app), m = c.model && claudeModel(app, c.model), md = modeOf(c.mode);
    const busy = s && st.csetting[s.id] ? " busy" : "";
    const eff = c.effort ? EFFORT_HE[c.effort] || c.effort : "";
    // a going conversation also has the app's ring beside its run mode: its place is drawn here, empty, and paintContext
    // fills it in place. The mode and its ring are ONE unit (.cmodex) that wraps whole: as two items of the bar, a line
    // that just held the mode without its shield (a phone gives the shield's room to the ring) would drop the ring alone
    // onto the next line, under the model, and the bar's height would jump each time the ring came or went.
    return `<button type="button" class="pill cl${busy}" data-act="cmodel" title="${L("המודל והרמה", "Model and effort")}" aria-label="${L("המודל והרמה", "Model and effort")}">
        <span><bdi>${esc(c.model ? (m ? m.name : shortModel(app, c.model)) : L("המודל של היישום", "The app's model"))}</bdi></span>${eff ? `<small>${esc(eff)}</small>` : ""}${ic("down", "sm")}</button>
      <span class="cmodex"><button type="button" class="pill cl${busy}" data-act="cmode" title="${L("מצב הריצה", "Run mode")}" aria-label="${L("מצב הריצה", "Run mode")}">${ic("shield", "sm")}<span>${esc(md ? md.name : L("מצב", "Mode"))}</span>${ic("down", "sm")}</button>${s ? `<span class="cctx" id="cctx" role="button" tabindex="0" data-act="ctx" hidden></span>` : ""}</span>`;
  }
  // The ring beside the run mode, as the official app's composer has it (DGO-2575, COMPOSER-MAP.md «Context used»): how
  // much of its model's context window a Claude conversation uses — its last answer's input over the model's window, as
  // its app's door measured it (`context` {used, window} on its row and on every read of it). A door that does not know
  // (no answer since a compaction or a «Prompt is too long», a model the catalog does not hold, a conversation nobody
  // reads) says null, and there is no ring — never a guess, exactly as the app. The ring is full at 100%; its words say
  // the share as it is (a model switched to a smaller window can be past it). From 80% it takes the warning colour.
  const kTokens = (n) => (n >= 999500 ? `${+(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${Math.round(n / 1000)}K` : String(Math.round(n)));
  function ctxRing(c) {
    const share = c.used / c.window, pct = Math.min(100, Math.round(share * 100));
    return { pct, words: L(`חלון ההקשר: ${kTokens(c.used)} מתוך ${kTokens(c.window)} (${Math.round(share * 100)}%)`,
                           `Context window: ${kTokens(c.used)} of ${kTokens(c.window)} (${Math.round(share * 100)}%)`),
             svg: `<svg viewBox="0 0 20 20" aria-hidden="true"><circle class="trk" cx="10" cy="10" r="8"/>` +
                  `<circle class="fil" cx="10" cy="10" r="8" pathLength="100" stroke-dasharray="${pct} 100"/></svg>` };
  }
  // Filled or hidden IN PLACE from the open conversation's row — never through composerKey, so a new number never
  // rebuilds the composer (and its box) under the person's fingers. Nothing for Azaria's conversations, a new one, or null.
  function paintContext() {
    const box = document.getElementById("cctx");
    if (!box) return;
    const s = cur(), c = s && s.engine === "claude" ? s.context : null;
    const ok = !!(c && Number.isFinite(c.used) && c.used >= 0 && Number.isFinite(c.window) && c.window > 0);
    const key = ok ? `${c.used}/${c.window}` : "";
    if (box.dataset.k === key) return;                               // the same number: the page is left alone
    box.dataset.k = key;
    box.hidden = !ok;
    // the run mode beside it: on a phone its shield gives the ring its room (app.css), so the bar keeps its one line
    if (box.previousElementSibling) box.previousElementSibling.classList.toggle("withctx", ok);
    if (!ok) { box.innerHTML = ""; box.removeAttribute("title"); box.removeAttribute("aria-label"); box.classList.remove("hi"); return; }
    const r = ctxRing(c);
    box.innerHTML = r.svg;
    box.title = r.words;
    box.setAttribute("aria-label", r.words);
    box.classList.toggle("hi", r.pct >= 80);
  }
  function renderComposer() {
    st.ckey = composerKey();
    const s = cur();
    const isNew = st.cur === "new" || !st.cur;
    const choice = isNew ? engineChoice() : null;
    const claudeSide = isNew ? choice.engine === "claude" : s && s.engine === "claude";
    const blocked = claudeSide && !claudeOk(isNew ? choice.app : s && s.app);
    // a Claude conversation — new or going — has the official app's two controls (model + effort, run mode, DGO-2575);
    // a new conversation of Azaria's picks where it runs; a going one of Azaria's switches its model here
    const pill = claudeSide ? claudeControls(isNew ? null : s, isNew ? choice.app : s && s.app)
      : isNew
        ? `<button type="button" class="pill" data-act="models" title="${L("בחירת המודל לשיחה", "Choose the conversation's model")}">${ic(isLocal(choice.provider) ? "cpu" : "zap", "sm")}<span><bdi>${esc(placeName(choice))}</bdi></span>${ic("down", "sm")}</button>`
        : `<button type="button" class="pill" data-act="switch-model" title="${L("החלפת המודל של השיחה הזאת", "Switch this conversation's model")}">${ic(/ollama|local/.test((s && s.model && s.model.provider) || (st.models && st.models.azaria && st.models.azaria.default && st.models.azaria.default.provider) || "") ? "cpu" : "zap", "sm")}<span><bdi>${esc(modelOf(s) || L("עזריה", "Azaria"))}</bdi></span>${ic("down", "sm")}</button>`;
    // files and images go with a message to either engine: the paperclip beside send, a paste, a drop
    const files = st.files.length ? `<div class="fchips">${st.files.map((f, i) => `<span class="fchip">${ic(/^image\//.test(f.type) ? "image" : "file", "sm")}<bdi>${esc(f.name)}</bdi><button type="button" class="icbtn" data-unfile="${i}" title="${L("הסרת הקובץ", "Remove the file")}" aria-label="${L("הסרת הקובץ", "Remove the file")}">${ic("x", "sm")}</button></span>`).join("")}</div>` : "";
    const editing = st.editing && st.editing.id === st.cur ? `<div class="editing">${ic("edit", "sm")}<span>${L("עריכת הודעה — תיפתח גרסה חדשה של השיחה מהנקודה הזאת, והמקורית תישאר", "Editing a message — a new version of the conversation opens from this point, and the original stays")}</span><button type="button" class="linkish" data-act="cancel-edit">${L("ביטול", "Cancel")}</button></div>` : "";
    const hint = isNew ? (claudeSide ? L(`כתבו ל-${claudeName(choice.app)}…`, `Write to ${claudeName(choice.app)}…`) : L("כתבו לעזריה…", "Write to Azaria…"))
      : claudeSide ? L("השיבו ל-Claude…", "Reply to Claude…") : L("השיבו לעזריה…", "Reply to Azaria…");
    el.cwrap.innerHTML = `<div class="col">
      ${blocked ? `<span class="limit">${claudeLine(isNew ? choice.app : s && s.app)}</span>` : ""}${editing}
      <div class="qdock" id="qdock" hidden></div>
      <div class="composer">${files}<textarea id="box" rows="1" placeholder="${esc(hint)}" aria-label="${L("ההודעה", "The message")}" ${blocked ? "disabled" : ""}></textarea>
        <div class="cbar"><span class="ctl">${pill}</span><span class="cgo">
          <button type="button" class="icbtn clip" data-act="attach" title="${L("צירוף קבצים או תמונות", "Attach files or images")}" aria-label="${L("צירוף קבצים או תמונות", "Attach files or images")}" ${blocked ? "disabled" : ""}>${ic("clip")}</button><input type="file" id="files" multiple hidden>
          <button type="button" class="send stop" id="stop" data-act="stop" title="${L("עצירה", "Stop")}" aria-label="${L("עצירה", "Stop")}" hidden>${ic("stop")}</button>
          <button type="button" class="steerbtn" id="steer" data-act="steer" title="${L("הפרעה — לשלוח את ההודעה לריצה הנוכחית עכשיו", "Steer — send the message into the running step now")}" aria-label="${L("הפרעה", "Steer")}" hidden>${ic("zap", "sm")}<span>${L("הפרעה", "Steer")}</span></button>
          <button type="button" class="send" id="send" title="${L("שליחה", "Send")}" aria-label="${L("שליחה", "Send")}" disabled>${ic("up")}</button></span></div></div>
      </div>`;
    const box = document.getElementById("box");
    box.value = st.draft || "";
    box.addEventListener("input", () => { st.draft = box.value; autosize(box); updateSend(); });
    if (!blocked) {
      const picker = document.getElementById("files");
      picker.addEventListener("change", () => { addFiles(picker.files); picker.value = ""; });
      // an image pasted into the message is attached, as in the Claude apps
      box.addEventListener("paste", (e) => {
        const got = [...((e.clipboardData && e.clipboardData.files) || [])];
        if (got.length) { e.preventDefault(); addFiles(got); }
      });
      const comp = el.cwrap.querySelector(".composer");
      comp.addEventListener("dragover", (e) => { e.preventDefault(); comp.classList.add("drop"); });
      comp.addEventListener("dragleave", () => comp.classList.remove("drop"));
      comp.addEventListener("drop", (e) => { e.preventDefault(); comp.classList.remove("drop"); addFiles((e.dataTransfer && e.dataTransfer.files) || []); });
    }
    box.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !coarse && !e.isComposing) {
        e.preventDefault();
        const s = cur();
        // Ctrl/Cmd+Enter while Azaria works: a steer into the running turn (DGO-3502); plain Enter goes to the queue
        if ((e.ctrlKey || e.metaKey) && working(s) && s && s.engine === "azaria") return send(undefined, "steer");
        if (!working(s) || (s && (s.engine === "azaria" || s.engine === "claude"))) send();   // either takes it into its queue
      }
    });
    autosize(box);
    updateSend();
    paintContext();
  }
  // up to ten files of up to 25MB each go with one message
  function addFiles(list) {
    const room = 10 - st.files.length;
    const got = [...list].slice(0, Math.max(0, room));
    const big = got.filter((f) => f.size > 25 * 1024 * 1024);
    st.files.push(...got.filter((f) => f.size <= 25 * 1024 * 1024));
    if (big.length) toast(big.length === 1 ? L(`הקובץ ${big[0].name} גדול מ-25MB ולא צורף`, `The file ${big[0].name} is larger than 25MB and was not attached`)
      : L(`${big.length} קבצים גדולים מ-25MB ולא צורפו`, `${big.length} files are larger than 25MB and were not attached`));
    else if (list.length > got.length) toast(L("עד עשרה קבצים בהודעה אחת", "Up to ten files in one message"));
    render(["composer"]);
    document.getElementById("box")?.focus();
  }
  function autosize(box) { box.style.height = "auto"; box.style.height = Math.min(box.scrollHeight, 200) + "px"; }
  function updateSend() {
    const btn = document.getElementById("send");
    if (!btn) return;
    const s = cur();
    const running = working(s);
    const text = !!(st.draft || "").trim();
    const azaria = !!(s && s.engine === "azaria");
    // while a session works, a written message goes to its queue (DGO-2873, msg 3210): Azaria's harness reads it
    // after the current turn, and the Claude door keeps it in its line until the turn ends. And «הפרעה» (DGO-3502)
    // sends it straight into the running turn — the harness's own `steer`; a Claude app has no mid-turn steering,
    // so only Azaria's conversation offers it. Stop has its own button, so every choice stays while words are typed.
    const queue = running && !st.sending && s && (azaria || s.engine === "claude") && text;
    const SEND = L("שליחה", "Send"), STOP = L("עצירה", "Stop");
    if (queue) setSend(btn, "send queue", false, s.engine === "claude" ? L("לתור — ייכנס כש-Claude מסיים את התור הנוכחי", "To the queue — it goes in when Claude finishes the current turn")
      : L("לתור — עזריה יקרא את זה אחרי התור הנוכחי", "To the queue — Azaria reads it after the current turn"), L("שליחה לתור", "Send to the queue"), "up", "send");
    // a message still being handed to the Claude app: nothing to send yet, and the next message waits until this one is in
    else if (s && st.handing.has(s.id)) setSend(btn, "send", true, st.queued[s.id] ? L("ההודעה בתור ל-Claude — אפשר לשלוח כשהיא נכנסת", "The message is queued for Claude — you can send once it is in")
      : L("ההודעה נמסרת ל-Claude — אפשר לשלוח כשהיא נכנסת", "The message is being handed to Claude — you can send once it is in"), SEND, "up", "send");
    else if (running) setSend(btn, "send", true, L("לתור — כתבו הודעה", "To the queue — write a message"), SEND, "up", "send");
    else setSend(btn, "send", !text && !st.files.length, SEND, SEND, "up", "send");
    const stop = document.getElementById("stop");
    if (stop) {
      const handing = !!(s && (st.handing.has(s.id) || st.landed.has(s.id)));
      stop.hidden = !running;
      stop.disabled = handing || st.sending;
      stop.title = handing ? L("עוד רגע אפשר לעצור", "You can stop in a moment") : STOP;
      if (stop.getAttribute("aria-label") !== STOP) stop.setAttribute("aria-label", STOP);
    }
    const steer = document.getElementById("steer");
    if (steer) {
      const can = running && !st.sending && azaria && text;
      steer.hidden = !can;
      steer.disabled = !can;
    }
    paintQueue();
  }
  // The messages waiting in Azaria's queue (DGO-3502), above the composer: each says what it holds, and can be sent
  // into the running turn now («עכשיו» — `session/updateQueue` steer) or taken out. Filled IN PLACE from the open
  // conversation's row (`queue_items`, the adapter's live control stream), so a list refresh never rebuilds the box.
  function paintQueue() {
    const box = document.getElementById("qdock");
    if (!box) return;
    const s = cur();
    const items = s && Array.isArray(s.queue_items) ? s.queue_items : [];
    const key = items.map((q) => `${q.id}:${q.placement}:${q.text || ""}:${q.files || 0}`).join("|");
    if (box.dataset.k === key) return;
    box.dataset.k = key;
    box.hidden = !items.length;
    if (!items.length) { box.innerHTML = ""; return; }
    box.innerHTML = `<div class="qdock-in" role="list" aria-label="${esc(L("ההודעות בתור", "Messages in the queue"))}">
      <div class="qhd"><span class="dot wait"></span><span>${L("בתור", "Queued")} · ${items.length}</span></div>
      ${items.map((q) => {
        const steering = q.placement === "steering";
        const words = q.text || (q.files ? L(`${q.files} קובץ מצורף`, q.files === 1 ? "1 attached file" : `${q.files} attached files`) : "");
        // a local echo, or a message the harness already moved into its inbox for the next turn (DGO-3920): shown, with
        // no «now»/«remove» — those act on the harness's queue, which no longer holds it
        const local = String(q.id || "").startsWith("local-") || q.placement === "next-turn" || q.placement === "next-step";
        return `<div class="qrow" role="listitem" data-qid="${esc(q.id)}">
          <span class="qtext" dir="auto">${esc(words)}</span>
          ${steering ? `<span class="qnow-mark">${L("נכנסת לריצה", "Entering the run")}</span>`
            : local ? "" : `<button type="button" class="qnow" data-act="qsteer" data-qid="${esc(q.id)}" title="${L("הפרעה — הכנס את ההודעה לריצה שרצה עכשיו", "Steer — put the message into the run now")}">${ic("zap", "sm")}<span>${L("עכשיו", "Now")}</span></button>
              <button type="button" class="icbtn qdel" data-act="qremove" data-qid="${esc(q.id)}" title="${L("הסרה מהתור", "Remove from the queue")}" aria-label="${L("הסרה מהתור", "Remove from the queue")}">${ic("x", "sm")}</button>`}
        </div>`;
      }).join("")}</div>`;
  }
  // The button in one of its states, written only where it changes: every render ends in updateSend, and rewriting
  // the icon under a finger that was tapping it detached the touched icon — the tap was lost and the message stayed
  // in the composer (DGO-2758, measured on the phone profile)
  function setSend(btn, cls, disabled, title, label, icon, act) {
    if (btn.className !== cls) btn.className = cls;
    if (btn.disabled !== disabled) btn.disabled = disabled;
    if (btn.title !== title) btn.title = title;
    if (btn.getAttribute("aria-label") !== label) btn.setAttribute("aria-label", label);
    if (btn.dataset.icon !== icon) { btn.innerHTML = ic(icon); btn.dataset.icon = icon; }
    if (btn.dataset.act !== act) btn.dataset.act = act;
  }

  // ── sheets ───────────────────────────────────────────────────────────────────────────────────
  const closeX = () => `<button type="button" class="icbtn" data-act="close" title="${L("סגירה", "Close")}" aria-label="${L("סגירה", "Close")}">${ic("x")}</button>`;
  function renderPop() {
    if (!st.pop) { el.pop.innerHTML = ""; return; }
    if (st.pop === "signin") {
      // the official app's own sign-in screen, framed (DGO-2610). Drawn once per opening: a render of the rest of the
      // screen must not reload the stream under his fingers while he types the code.
      const id = claudeId(st.popId), frame = el.pop.querySelector("iframe.claude-signin");
      if (frame && frame.dataset.app === id) return;
      el.pop.innerHTML = `<div class="scrim" data-act="close"><div class="sheet" role="dialog" aria-modal="true" aria-label="${L("התחברות ל-Claude", "Sign in to Claude")}">
        <h3>${ic("login", "sm")}${L(`התחברות ל-${esc(claudeName(id))}`, `Sign in to ${esc(claudeName(id))}`)}<span class="sp"></span>${closeX()}</h3>
        <p class="why">${L("המסך של יישום Claude הרשמי: «Continue with email», המייל, ואת הקוד מהקישור שבמייל מקלידים כאן. עזריה לא רואה ולא שומר אף אחד מהם, והמסך נסגר לבד כשהחיבור מצליח.",
                          "The official Claude app's own screen: «Continue with email», the e-mail, and the code from the link in that e-mail are typed here. Azaria neither sees nor keeps any of them, and the screen closes by itself once the sign-in succeeds.")}</p>
        <iframe class="claude-signin" data-app="${esc(id)}" src="${esc(claudeScreen(id))}" title="${L("המסך של יישום Claude הרשמי", "The official Claude app's screen")}" style="display:block;width:100%;height:min(56vh,600px);border:0;border-radius:12px" allow="clipboard-read; clipboard-write; autoplay; fullscreen"></iframe>
      </div></div>`;
      return;
    }
    if (st.pop === "rename") {
      const s = sessionOf(st.popId);
      if (!s) { st.pop = null; el.pop.innerHTML = ""; return; }
      el.pop.innerHTML = `<div class="scrim" data-act="close"><div class="sheet small" role="dialog" aria-modal="true" aria-label="${L("שינוי שם השיחה", "Rename the conversation")}">
        <h3>${ic("edit", "sm")}${L("שינוי שם", "Rename")}<span class="sp"></span>${closeX()}</h3>
        <input id="rename-box" class="field" type="text" dir="auto" maxlength="120" value="${esc(s.title || "")}" aria-label="${L("שם השיחה", "The conversation's name")}">
        <div class="btns"><button type="button" class="btn" data-act="rename-save">${L("שמירה", "Save")}</button><button type="button" class="btn ghost" data-act="close">${L("ביטול", "Cancel")}</button></div>
      </div></div>`;
      const box = document.getElementById("rename-box");
      box.focus(); box.select();
      box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); renameSave(); } });
      return;
    }
    if (st.pop === "row") {
      // one conversation's actions, as in the Claude apps' per-chat menu
      const s = sessionOf(st.popId);
      if (!s) { st.pop = null; el.pop.innerHTML = ""; return; }
      const pinned = st.pins.has(s.id);
      el.pop.innerHTML = `<div class="scrim" data-act="close"><div class="sheet small" role="dialog" aria-modal="true" aria-label="${L("פעולות על השיחה", "Conversation actions")}">
        <h3><span class="ttl1" dir="auto">${esc(s.title || L("שיחה ללא שם", "Untitled conversation"))}</span><span class="sp"></span>${closeX()}</h3>
        <button type="button" class="opt" data-pin="${esc(s.id)}">${ic("pin")}<span class="nm">${pinned ? L("ביטול ההצמדה", "Unpin") : L("הצמדה לראש הרשימה", "Pin to the top of the list")}</span><span class="ds">${pinned ? L("השיחה תחזור למקומה לפי הזמן", "The conversation goes back to its place by time") : L("השיחה תופיע תמיד למעלה, במכשיר הזה", "The conversation always shows at the top, on this device")}</span></button>
        ${ROW_ACTIONS(s)}
      </div></div>`;
      el.pop.querySelector(".opt")?.focus();
      return;
    }
    if (st.pop === "models") {
      // for a new conversation (the next one's engine and model), or for THIS Azaria conversation, mid-way
      const conv = st.popId ? sessionOf(st.popId) : null;
      const dflt = st.models && st.models.azaria && st.models.azaria.default;
      const ch = conv ? { engine: "azaria", ...((conv.model && conv.model.provider) ? { provider: conv.model.provider, model: conv.model.model } : (dflt || {})) } : engineChoice();
      // ONE FOLD A CONNECTED PROVIDER, ITS MODELS ONE LINE EACH (DGO-3871, msg 6480: «הכל יהיה מאורגן כל הספקים המחוברים
      // וכל המודלים שלהם כרגע התצוגה שם מרגישה לי קצת מפוזרת»). It was one flat list: every model of every provider in
      // two lines, the second a blurb guessed from its id. Now: the direct providers in the catalog's order, a gateway
      // after them — inside it a fold a company («Meta», «OpenAI»), OpenRouter serving hundreds — the office's computers,
      // then the Claude apps; the fold that holds the choice open; a search once there are more than a dozen models.
      const groups = ((st.models && st.models.azaria && st.models.azaria.groups) || []).filter((g) => (g.models || []).length);
      const order = [...groups.filter((g) => !isLocal(g.id) && !isGateway(g)), ...groups.filter((g) => !isLocal(g.id) && isGateway(g)), ...groups.filter((g) => isLocal(g.id))];
      const cs = conv ? [] : claudes(), chosen = ch.engine === "claude" ? (claudeApp(ch.app) || claudeApp() || {}).id : null;
      const total = groups.reduce((n, g) => n + g.models.length, 0) + cs.length, all = total <= 12;
      const dm = st.models && st.models.azaria && st.models.azaria.default;
      const row = (g, m, open) => {
        const on = ch.engine === "azaria" && ch.provider === g.id && ch.model === m.id;
        const mark = dm && dm.provider === g.id && dm.model === m.id ? `<small>${L("ברירת המחדל", "the default")}</small>` : "";
        return `<button type="button" class="opt c" role="radio" aria-checked="${on}" ${open ? "" : "disabled"} title="${esc(m.id)}" data-find="${esc(`${shownModel(m)} ${m.name || ""} ${m.id} ${g.name || g.id}`.toLowerCase())}" data-pick='${esc(JSON.stringify({ engine: "azaria", provider: g.id, model: m.id }))}'>
          <span class="nm" dir="auto">${esc(shownModel(m))}${mark}</span>${ic("check", "ck")}</button>`;
      };
      const fold = (cls, icon, name, n, body, opened, note = "") => `<details class="${cls}"${opened ? " open" : ""} data-open="${opened ? 1 : 0}">
        <summary>${icon}<span class="pn" dir="auto">${name}</span><span class="n" aria-label="${n} ${L("מודלים", "models")}">${n}</span><span class="sp"></span>${note}${ic("down", "sm chev")}</summary><div class="in">${body}</div></details>`;
      let body = "";
      for (const g of order) {
        const local = isLocal(g.id), open = routable(g.id), holds = ch.engine === "azaria" && ch.provider === g.id;
        const name = esc(local ? L(`מודל מקומי · ${computerName(g.id)}`, `local model · ${computerName(g.id)}`) : g.name || g.id);
        const note = open ? "" : `<small class="note">${L("אין מפתח", "No key")}</small>`;
        let rows;
        if (isGateway(g)) {
          // a fold a company, by the name the catalog gives it («Meta: Muse Glimmer 1.5» → Meta), in its letters' order
          const by = new Map();
          for (const m of g.models) {
            const co = /^([^:/]{1,40}):\s/.exec(m.name || "")?.[1] || String(m.id).split("/")[0];
            if (!by.has(co)) by.set(co, []);
            by.get(co).push(m);
          }
          const cos = [...by.keys()].sort((a, b) => a.localeCompare(b, "en", { sensitivity: "base" }));
          rows = cos.map((co) => {
            const ms = by.get(co).sort((a, b) => shownModel(a).localeCompare(shownModel(b), "en", { numeric: true }));
            return fold("co", "", esc(co), ms.length, ms.map((m) => row(g, m, open)).join(""), holds && ms.some((m) => m.id === ch.model));
          }).join("");
        } else rows = g.models.map((m) => row(g, m, open)).join("");
        body += fold("prov", ic(local ? "cpu" : "zap", "sm"), name, g.models.length, rows, all || holds, note);
      }
      // each Claude app of the office, on its own account (DGO-1920 instances)
      if (cs.length) body += fold("prov", ic("msg", "sm"), `Claude · ${L("ביישום הרשמי", "in the official app")}`, cs.length, cs.map((c) => `<button type="button" class="opt c" role="radio" aria-checked="${chosen === c.id}" data-find="${esc(`claude ${claudeName(c.id)}`.toLowerCase())}" data-pick='${esc(JSON.stringify({ engine: "claude", app: c.id }))}' ${c.installed && c.signed_in ? "" : "disabled"}>
          <span class="nm" dir="auto">${esc(claudeName(c.id))}${!c.installed ? `<small>${L("לא פועל בלשכה", "Not running in the office")}</small>` : !c.signed_in ? `<small>${L("לא מחובר", "Not signed in")}</small>` : ""}</span>${ic("check", "ck")}</button>`).join(""), all || ch.engine === "claude");
      el.pop.innerHTML = `<div class="scrim" data-act="close"><div class="sheet" role="dialog" aria-modal="true" aria-label="${L("בחירת המודל", "Choose the model")}">
        <h3>${ic("zap", "sm")}${conv ? L("המודל של השיחה הזאת", "This conversation's model") : L("המודל לשיחה חדשה", "The model for a new conversation")}<span class="sp"></span>${closeX()}</h3>
        ${all ? "" : `<label class="search">${ic("search", "sm")}<input id="model-find" type="search" dir="auto" autocomplete="off" placeholder="${L("חיפוש מודל או ספק", "Find a model or a provider")}" aria-label="${L("חיפוש מודל או ספק", "Find a model or a provider")}"></label>`}
        <div class="provs" role="radiogroup" aria-label="${L("המודלים", "The models")}">${body}</div>
        <p class="empty" id="model-none" hidden>${L("אין מודל כזה בספקים המחוברים.", "No such model in the connected providers.")}</p>
        <p class="why">${conv ? L("מהתשובה הבאה, השיחה הזאת עונה מהמודל שנבחר. מה שכבר נכתב נשאר.", "From the next answer on, this conversation answers from the chosen model. What was written stays.")
          : L("הבחירה נשמרת במכשיר הזה לשיחות הבאות.", "The choice is kept on this device for the next conversations.")}</p>
        <div class="btns"><button type="button" class="btn ghost sm" data-act="providers" title="${L("הספקים, המפתחות והמחשבים של הלשכה", "The office's providers, keys and computers")}">${ic("key", "sm")}${L("ספק נוסף או מפתח", "Another provider or a key")}</button></div>
      </div></div>`;
      const find = document.getElementById("model-find");
      if (find) find.addEventListener("input", () => findModel(find.value));
      (el.pop.querySelector('[aria-checked="true"]:not([disabled])') || el.pop.querySelector(".opt:not([disabled])"))?.focus();
      return;
    }
    if (st.pop === "cmodel" || st.pop === "cmode") {
      // the official app's model menu and mode menu, for one Claude conversation or the next new one (DGO-2575)
      const s = st.popId ? sessionOf(st.popId) : null, app = s ? s.app : engineChoice().app;
      const c = claudeSettings(s, app), cat = claudeCatalog(app);
      const when = s ? L("מהתשובה הבאה של השיחה הזאת. מה שכבר נכתב נשאר.", "From this conversation's next answer. What was written stays.")
        : L("הבחירה נשמרת במכשיר הזה לשיחות Claude הבאות.", "The choice is kept on this device for the next Claude conversations.");
      const set = (patch) => esc(JSON.stringify(patch));
      const x = closeX();
      const fresh = s ? "" : L(" · שיחה חדשה", " · new conversation");
      let h;
      if (st.pop === "cmode") {
        h = `<div class="scrim" data-act="close"><div class="sheet" role="dialog" aria-modal="true" aria-label="${L("מצב הריצה", "Run mode")}">
          <h3>${ic("shield", "sm")}${L("מצב הריצה", "Run mode")}${fresh}<span class="sp"></span>${x}</h3><div role="radiogroup" aria-label="${L("מצבי הריצה", "The run modes")}" style="display:contents">`;
        // in a Hebrew office the app's own English name rides beside the mode's, as the app shows it
        for (const md of MODES) h += `<button type="button" class="opt${md.id === "bypassPermissions" ? " warn" : ""}" role="radio" aria-checked="${c.mode === md.id}" data-cset='${set({ mode: md.id })}'>
            ${ic(md.id === "plan" ? "pen" : md.id === "acceptEdits" ? "edit" : "shield")}<span class="nm">${esc(md.name)}${md.name !== md.en ? ` <small dir="ltr">${esc(md.en)}</small>` : ""}</span>${ic("check", "ck")}<span class="ds">${esc(md.ds)}</span></button>`;
        h += `</div><p class="why">${s ? L("חל מיד על השיחה הזאת, כמו ביישום.", "Applies to this conversation at once, as in the app.") : when}</p></div></div>`;
      } else {
        const m = c.model && claudeModel(app, c.model), efforts = (m && m.efforts && m.efforts.length ? m.efforts : FIVE);
        // one compact row a model, as the app's menu has them; the effort right under them; the older models folded
        // a NEW conversation starts on the app's own model and effort (its New page is not driven for them yet): shown,
        // and switched from its first message on — its run mode is set before that message
        const off = s ? "" : " disabled";
        const row = (mm) => `<button type="button" class="opt c" role="radio" aria-checked="${c.model === mm.id}" data-cset='${set({ model: mm.id })}'${off}>
            ${ic("msg")}<span class="nm" dir="ltr">${esc(mm.name)}</span>${ic("check", "ck")}</button>`;
        const main = cat.models.filter((mm) => mm.section !== "overflow"), more = cat.models.filter((mm) => mm.section === "overflow");
        h = `<div class="scrim" data-act="close"><div class="sheet" role="dialog" aria-modal="true" aria-label="${L("המודל והרמה", "Model and effort")}">
          <h3>${ic("zap", "sm")}${L("המודל והרמה", "Model and effort")}${fresh}<span class="sp"></span>${x}</h3>
          <div role="radiogroup" aria-label="${L("המודל", "The model")}" style="display:contents">${main.map(row).join("")}</div>
          <div class="ogrp">${L("רמה", "Effort")}${m && m.recommended ? ` · ${L(`מומלצת ל־${esc(m.name)}`, `recommended for ${esc(m.name)}`)}: ${esc(EFFORT_HE[m.recommended] || m.recommended)}` : ""}</div>
          <div class="seg" role="radiogroup" aria-label="${L("הרמה", "The effort")}">${efforts.map((e) => `<button type="button" role="radio" aria-checked="${c.effort === e.id}" data-cset='${set({ effort: e.id })}'${m && m.recommended === e.id ? ` class="rec" title="${L("מומלץ", "Recommended")}"` : ""}${off}>${esc(EFFORT_HE[e.id] || e.name || e.id)}</button>`).join("")}</div>
          ${s ? "" : `<p class="why">${L("שיחה חדשה מתחילה על המודל והרמה של היישום; מההודעה הראשונה אפשר להחליף אותם כאן.", "A new conversation starts on the app's model and effort; from its first message they can be switched here.")}</p>`}
          <p class="why">${L("רמה גבוהה יותר: תשובה יסודית יותר, אבל איטית יותר ומנצלת את המכסה מהר יותר. «מקס» — פי 3.5 ויותר.", "A higher effort: a more thorough answer, but slower, and it uses the quota faster. «Max» — 3.5 times and more.")}</p>
          ${more.length ? `<details class="more"${more.some((mm) => mm.id === c.model) ? " open" : ""}><summary>${L("עוד מודלים", "More models")}<span class="sp"></span>${ic("down", "sm")}</summary><div role="radiogroup" aria-label="${L("עוד מודלים", "More models")}">${more.map(row).join("")}</div></details>` : ""}
          <div class="ogrp">${L("ביישום עצמו", "In the app itself")}</div>
          <div class="opt c info">${ic("zap")}<span class="nm">${L("מצב מהיר", "Fast mode")}</span><span class="ds">${L("דורש קרדיט שימוש בחשבון Claude — מופעל בתפריט המודל של היישום", "Needs usage credit on the Claude account — turned on in the app's model menu")}</span></div>
          <div class="opt c info">${ic("tool")}<span class="nm" dir="ltr">Ultracode</span><span class="ds">${L("משימה גדולה בין כמה סוכנים — מופעל בתפריט הרמה של היישום", "A large task across several agents — turned on in the app's effort menu")}</span></div>
          <p class="why">${when}</p></div></div>`;
      }
      el.pop.innerHTML = h;
      (el.pop.querySelector('[aria-checked="true"]') || el.pop.querySelector(".opt"))?.focus();
      return;
    }
    if (st.pop === "providers") {
      // every place a conversation can run, what each one is doing now, and the one thing it needs (DGO-2036)
      const p = st.providers;
      let h = `<div class="scrim" data-act="close"><div class="sheet" role="dialog" aria-modal="true" aria-label="${L("איפה שיחה יכולה לרוץ", "Where a conversation can run")}">
        <h3>${ic("sliders", "sm")}${L("איפה שיחה יכולה לרוץ", "Where a conversation can run")}<span class="sp"></span>${closeX()}</h3>`;
      if (!p) h += `<div class="typing" role="status"><span class="dot run"></span>${L("בודק ספקים, מחשבים ויישומים…", "Checking providers, computers and apps…")}</div>`;
      else {
        h += `<div class="ogrp">${L("בענן · עזריה על מודל של ספק", "In the cloud · Azaria on a provider's model")}</div>`;
        if (p.failed) h += `<p class="why">${L("לא ידוע כרגע: עזריה לא ענה על הספקים. אפשר לפתוח את הדף שוב בעוד רגע.", "Not known right now: Azaria did not answer about the providers. You can open this page again in a moment.")}</p>`;
        for (const c of p.cloud || []) {
          // the KEY decides what is offered (second reader, DGO-2036): a provider with a working key is never offered
          // the vault — the pointer would replace that key — and what was not read is «unknown», never «not connected»
          const known = p.keys_read !== false && c.configured !== null && c.configured !== undefined;
          const state = !known ? L("לא ידוע כרגע", "Not known right now")
            : c.configured ? (c.vault ? L("מחובר · המפתח מהסודות של הלשכה", "Connected · the key from the office's secrets") : L("מחובר · מפתח שהוגדר בממשק המלא", "Connected · a key set in the full interface"))
            : c.vault ? L("מחובר לסודות, אבל אין בהם מפתח", "Connected to the secrets, but they hold no key") : L("לא מחובר", "Not connected");
          // EVERY row can take a new key, here, from a phone through the hub (msg 2577, DGO-2753): «עדכון המפתח» opens a
          // field under the row, and the key goes from it straight into the office's secrets (saveKey). «חיבור מהסודות»
          // stays for a provider with no key whose secrets may already hold one; the secrets' own screen is not linked
          // any more — the hub does not open it on a phone.
          const bind = known && !c.configured && !c.vault
            ? `<button type="button" class="btn sm ghost" data-act="bind-key" data-id="${esc(c.id)}" ${st.binding === c.id ? "disabled" : ""}>${ic("key", "sm")}${st.binding === c.id ? L("מחבר…", "Connecting…") : L("חיבור מהסודות", "Connect from the secrets")}</button>` : "";
          const keyBtn = st.keying === c.id ? ""
            : `<button type="button" class="btn sm" data-act="key-open" data-id="${esc(c.id)}">${ic("key", "sm")}${known && !c.configured ? L("הוספת מפתח", "Add a key") : L("עדכון המפתח", "Update the key")}</button>`;
          h += `<div class="prow"><span class="pic">${ic("zap")}</span><span class="pt"><b>${esc(c.name)}</b><small><span class="dot ${known && c.configured ? "ok" : known && c.vault ? "wait" : ""}"></span>${esc(state)}${c.routable && c.models ? ` · ${L(`${c.models} מודלים`, `${c.models} models`)}` : ""}</small></span>${bind}${keyBtn}</div>`;
          if (st.keying === c.id) h += `<div class="keyrow"><input id="key-box" class="field" type="password" dir="ltr" autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="512" aria-label="${L(`המפתח החדש של ${esc(c.name)}`, `The new key for ${esc(c.name)}`)}" placeholder="${L(`מדביקים כאן את המפתח של ${esc(c.name)}`, `Paste the key for ${esc(c.name)} here`)}">
            <div class="btns"><button type="button" class="btn sm" data-act="key-save" data-id="${esc(c.id)}" ${st.savingKey ? "disabled" : ""}>${st.savingKey ? L("שומר…", "Saving…") : L("שמירה", "Save")}</button><button type="button" class="btn sm ghost" data-act="key-cancel">${L("ביטול", "Cancel")}</button></div>
            <p class="why">${L(`המפתח נשמר ישר בסודות של הלשכה, ו-${esc(c.name)} עובד איתו מעכשיו. הוא לא מוצג שוב.`, `The key goes straight into the office's secrets, and ${esc(c.name)} works with it from now on. It is not shown again.`)}</p></div>`;
        }
        h += `<div class="ogrp">${L("על המחשבים של הלשכה · מודל מקומי, פרטי ובלי עלות", "On the office's computers · a local model, private and free")}</div>`;
        if (p.failed) h += `<p class="why">${L("לא ידוע כרגע.", "Not known right now.")}</p>`;
        else if (!(p.local || []).length) h += `<p class="why">${L("עוד אין מחשב עם מודל מקומי. «מודלים מקומיים» שמותקנים על אחד המחשבים של הלשכה מופיעים כאן מעצמם, עם כל המודלים שלהם.", "No computer has a local model yet. «Local models» installed on one of the office's computers show up here by themselves, with all their models.")}</p>`;
        for (const l of p.local || []) {
          const names = l.models.slice(0, 3).map((m) => prettyModel(m) || m).join(", ");
          h += `<div class="prow"><span class="pic">${ic("cpu")}</span><span class="pt"><b><bdi>${esc(l.computer.name)}</bdi></b><small><span class="dot ${l.routable ? "ok" : "wait"}"></span>${l.routable ? (l.models.length === 1 ? L("מודל אחד", "one model") : L(`${l.models.length} מודלים`, `${l.models.length} models`)) : L("לא עונה כרגע", "not answering right now")}${names ? ` · <bdi>${esc(names)}</bdi>` : ""}</small></span></div>`;
        }
        // each Claude app of the office: the first, and every further account
        const apps = Array.isArray(p.claudes) && p.claudes.length ? p.claudes : [{ id: "bina-claude", key: "", ...(p.claude || {}) }];
        // …SAID AT THE TOP, NOT ONLY BELOW THE FOLD (msg 3367/3368: «לא מראה לי את כל הקלוד דסקטופ שיש לנו גישה
        // אליהם»). Every Claude Desktop the office can reach is in this group, but the group stands after four
        // cloud providers, so on a phone it is off the screen — and a screen that HAS them read as one that does
        // not. The count of the ones that answer goes on the header, where the eye lands first.
        const reach = (p.claudes || []).filter((c) => c.installed && c.signed_in).length
          + (Array.isArray(p.remote_claudes) ? p.remote_claudes.filter((c) => c.installed && c.signed_in).length : 0);
        h += `<div class="ogrp">${L("יישומים", "Apps")}${reach ? ` · <bdi>${reach}</bdi> ${L("מחוברים", "signed in")}` : ""}</div>`;
        for (const c of apps) {
          // the app's state and the one action that fits it (claudeState above, DGO-2126)
          const busy = c.active ? ` · ${Number(c.active) === 1 ? L("שיחה אחת עובדת עכשיו", "one conversation working now") : L(`${Number(c.active)} שיחות עובדות עכשיו`, `${Number(c.active)} conversations working now`)}` : "";
          const state = c.installed ? (c.signed_in ? `${L("מחובר · מנוי Claude", "Signed in · Claude subscription")}${busy}` : L("מותקן, לא מחובר", "Installed, not signed in"))
            : CLAUDE_WORD[claudeState(c)];
          const act = c.installed ? (c.signed_in ? `<a class="btn sm ghost" href="${esc(officialClaude(c.id))}" target="${outTarget}" rel="noopener">${ic("ext", "sm")}${L("פתיחה", "Open")}</a>`
            : signinBtn(c, "btn sm ghost", L("התחברות", "Sign in"))) : claudeFix(c);
          h += `<div class="prow"><span class="pic">${ic("msg")}</span><span class="pt"><b dir="auto">${esc(c.key ? (titleIn(c.title) || `Claude ${c.key}`) : "Claude")}</b><small><span class="dot ${c.installed ? (c.signed_in ? "ok" : "wait") : ""}"></span>${state}</small></span>
          ${act}</div>`;
        }
        // …and every Claude Desktop of a LINKED office (msg 3367): its state as its own door answers it, and its screen
        const remote = Array.isArray(p.remote_claudes) ? p.remote_claudes : [];
        if (remote.length) {
          h += `<div class="ogrp">${L("Claude בלשכות המקושרות · פתיחה במסך של אותה לשכה", "Claude in the linked offices · opens on that office's screen")}</div>`;
          for (const c of remote) {
            const who = esc(c.office_name || c.office);
            const state = !c.installed ? L("לא עונה כרגע", "Not answering right now") : c.signed_in ? L(`מחובר · חשבון Claude של ${who}`, `Signed in · ${who}'s Claude account`) : L("מותקן, לא מחובר", "Installed, not signed in");
            h += `<div class="prow"><span class="pic">${ic("msg")}</span><span class="pt"><b dir="auto">${esc(c.key ? `Claude ${c.key}` : "Claude")}</b><small dir="auto"><span class="dot ${c.installed ? (c.signed_in ? "ok" : "wait") : ""}"></span>${state}</small></span>
              <a class="btn sm ghost" href="${esc(`${sibling("console")}/go/${c.id}`)}" target="${outTarget}" rel="noopener">${ic("ext", "sm")}${L("פתיחה", "Open")}</a></div>`;
          }
        }
        h += `<p class="why">${L("מפתח לא עובר במסך הזה: הוא נשמר ב«סודות» של הלשכה, ועזריה קורא אותו משם בכל בקשה. כל הגדרות המודלים — ב", "A key does not pass through this screen: it is kept in the office's «Secrets», and Azaria reads it from there on every request. Every model setting is in the ")}<a href="${esc(fullUi(null))}" target="${outTarget}" rel="noopener">${L("ממשק המלא", "full interface")}</a>.</p>`;
      }
      el.pop.innerHTML = h + `</div></div>`;
      const kb = document.getElementById("key-box");
      if (kb) { kb.focus(); kb.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); saveKey(st.keying); } }); }
      else el.pop.querySelector(".btn,.icbtn")?.focus();
      return;
    }
    if (st.pop === "account") {
      // one block per Claude app of the office — each its own account, its own sign-in in its own official app
      const apps = claudes().length ? claudes() : [{ id: "bina-claude", key: "", installed: false, signed_in: false, active: 0 }];
      const blocks = apps.map((c) => {
        const n = (st.sessions || []).filter((s) => s.engine === "claude" && (s.app || "bina-claude") === c.id).length;
        return `${apps.length > 1 ? `<div class="ogrp" dir="auto">${esc(claudeName(c.id))}</div>` : ""}<div class="facts">
          <div><small>${L("מצב", "State")}</small><span>${c.installed ? (c.signed_in ? `<span class="dot ok"></span>${L("מחובר", "Signed in")}` : `<span class="dot wait"></span>${L("לא מחובר", "Not signed in")}`) : CLAUDE_WORD[claudeState(c)]}</span></div>
          <div><small>${L("איפה רץ", "Runs in")}</small><span>${L("יישום Claude הרשמי", "The official Claude app")}</span></div>
          <div><small>${L("שיחות", "Conversations")}</small><span>${n}</span></div>
          <div><small>${L("עובדות עכשיו", "Working now")}</small><span>${esc(Number(c.active) || 0)}</span></div>
        </div>
        <div class="btns">${c.installed ? (c.signed_in ? `<a class="btn ghost" href="${esc(officialClaude(c.id))}" target="${outTarget}" rel="noopener">${ic("ext", "sm")}${L("פתיחת היישום הרשמי", "Open the official app")}</a>` : signinBtn(c)) : claudeFix(c)}</div>`;
      }).join("");
      el.pop.innerHTML = `<div class="scrim" data-act="close"><div class="sheet" role="dialog" aria-modal="true" aria-label="${L("Claude בתוך עזריה", "Claude inside Azaria")}">
        <h3>${ic("msg", "sm")}${L("Claude בתוך עזריה", "Claude inside Azaria")}<span class="sp"></span>${closeX()}</h3>
        ${blocks}
        <p class="why">${L("הכניסה ל-Claude נעשית במסך של Anthropic עצמה, בתוך יישום Claude הרשמי של הלשכה — פעם אחת לכל יישום, וכל יישום על חשבון משלו. עזריה מציג את השיחות ושולח אליהן, ולא שומר סיסמה, קוד או טוקן. הודעה שנשלחת כאן נספרת במנוי של אותו חשבון.",
                          "Claude is signed in to on Anthropic's own screen, inside the office's official Claude app — once per app, and each app on an account of its own. Azaria shows the conversations and sends to them, and keeps no password, code or token. A message sent here counts toward that account's subscription.")}</p>
      </div></div>`;
    }
  }

  // ── render all, keep what the person is doing ────────────────────────────────────────────────
  function render(parts = "all") {
    app.classList.toggle("drawer", st.drawer);
    if (parts === "all" || parts.includes("list") || (st.drawer && listStale)) { renderList(); renderFoot(); }
    if (parts === "all" || parts.includes("top")) renderTop();
    if (parts === "all" || parts.includes("body")) renderBody();
    if (parts === "all" || parts.includes("composer")) renderComposer();
    if (parts === "all" || parts.includes("pop")) renderPop();
    updateSend();
  }
  let toastT;
  function toast(msg) {
    app.querySelector(".toast")?.remove();
    const t = document.createElement("div"); t.className = "toast"; t.setAttribute("role", "status"); t.textContent = msg; app.appendChild(t);
    clearTimeout(toastT); toastT = setTimeout(() => t.remove(), 2600);
  }
  function setUrl() {
    try {
      const u = new URL(location.href);
      if (st.cur && st.cur !== "new") u.searchParams.set("s", st.cur); else u.searchParams.delete("s");
      if (u.href !== location.href) history.replaceState(null, "", u.href);
    } catch { /* a URL we may not rewrite */ }
  }
  function open(id) {
    // each conversation keeps its own unsent text
    st.drafts[st.cur || "new"] = st.draft;
    closeStream();
    // a Claude conversation not started yet (`pending-…`) has nothing to load: it shows at once. So does one this
    // screen has just started: its message stays where it is and it streams from its first event, while its history
    // is read beside it (DGO-2758: the message gave way to «טוען את השיחה…», and the first words waited for that read)
    const fresh = !!(st.pending && st.pending.id === id);
    st.cur = id; st.drawer = false; st.events = []; st.loadedFor = id.startsWith("pending-") || fresh ? id : null; st.sig = ""; st.scrollDown = true; st.more = false;
    st.stream = { id: null, text: "", think: "" }; st.editing = null;
    if (id !== "new") markSeen(id);
    st.draft = st.drafts[id] || "";
    setUrl(); render();
    if (fresh) openStream(id);
    if (id !== "new") loadThread(id);
    if (!coarse) document.getElementById("box")?.focus();
  }

  // ── data ─────────────────────────────────────────────────────────────────────────────────────
  async function loadList() {
    if (st.busy.list) return;                                        // one request in flight at a time
    st.busy.list = true;
    try {
      const r = await api("sessions");
      const opened = cur();
      // a promise that started is never listed again under its own id (a list asked before it started can come after)
      st.sessions = (r.sessions || []).filter((s) => !st.adopted.has(s.id)); st.engines = r.engines || {};
      // a conversation started from a promise of this screen (`from`) takes over its pin, draft and place, open or not
      for (const s of [...st.sessions]) if (s.from && !st.adopted.has(s.from)) adopt(s.from, s.id);
      // the ring (DGO-2575): the list's `context` is current only while the door's parser is — someone follows the
      // conversation (its stream) or has just read it. While this screen's own stream is down, its reads keep the
      // number (paintContext, in loadThread): a list that says nothing then is a parser gone quiet between two reads,
      // and it does not take the ring away. A read that says null (a compaction) does.
      const ctx = opened && opened.engine === "claude" ? opened.context : null;
      if (ctx && !(live.id === opened.id && live.ok)) { const row = sessionOf(opened.id); if (row && row.engine === "claude" && !row.context) row.context = ctx; }
      // The open conversation stays on the list while the Claude app starts it: its promise (`pending-…`) leaves the
      // list once the app has started it, and its own read then says the id it goes on under — asked now. The row of
      // one just started stays too while the app's list is slow to name it (else the screen loses the conversation).
      const keep = opened && !sessionOf(opened.id) && !st.adopted.has(opened.id)
        && ((opened.id.startsWith("pending-") && (st.handing.has(opened.id) || st.unsent[opened.id])) || Date.now() - (opened.adoptedAt || 0) < 120000);
      if (keep) {
        st.sessions = [opened, ...st.sessions];
        if (opened.id.startsWith("pending-")) loadThread(opened.id);
      }
      if (st.seen === null) {                                        // the first visit on this device: all read
        st.seen = Object.fromEntries(st.sessions.map((s) => [s.id, Date.parse(s.updated_at || "") || 0]));
        store.set("azaria.seen", st.seen);
      }
      if (st.cur && st.cur !== "new" && !document.hidden) markSeen(st.cur);
      // (a page reloaded while a Claude conversation was being started opens it: its read says what it became)
      if (st.asked) { const a = st.asked; st.asked = null; if (sessionOf(a) || a.startsWith("pending-")) open(a); else { st.cur = "new"; setUrl(); render(); } return; }
      // the composer names the conversation's model: when the list brings the real one (a new conversation's
      // row is first written here, then the engine's own), it follows — never under the person's fingers
      const typing = document.activeElement && document.activeElement.id === "box";
      render(!typing && composerKey() !== st.ckey ? ["list", "top", "composer"] : ["list", "top"]);
      if (cur()) updateSend();
      paintContext();                                               // the ring follows the list in place, typing or not
    } catch (e) {
      if (st.sessions === null) { st.sessions = []; st.engines = { azaria: { ok: false, error: e.message } }; render(["list"]); }
    } finally { st.busy.list = false; }
  }
  // while the sign-in sheet is open, the app's own state is read every 3 s (its /v1/health login, through the models
  // answer); the moment it says signed in, the sheet closes and the composer opens. Nothing of the sign-in passes here.
  let signinWatch = null;
  function watchSignin() {
    clearInterval(signinWatch);
    let busy = false;                   // one read at a time; none while the tab is hidden (he is reading his e-mail)
    signinWatch = setInterval(async () => {
      if (st.pop !== "signin") { clearInterval(signinWatch); signinWatch = null; return; }
      if (busy || document.hidden) return;
      busy = true;
      try { await loadModels(); } finally { busy = false; }
      if (st.pop === "signin" && claudeOk(st.popId)) {
        clearInterval(signinWatch); signinWatch = null;
        st.pop = null; render(["pop", "top", "composer"]); toast(L("Claude מחובר", "Claude is signed in"));
      }
    }, 3000);
  }

  async function loadModels() {
    try {
      st.models = await api("models");
      // the composer follows what can be used now (Claude signed in or out, a provider's key), but a
      // background refresh never rebuilds it under the person's fingers; a new conversation's places follow too
      const typing = document.activeElement && document.activeElement.id === "box";
      const places = st.cur === "new" || !st.cur ? ["body"] : [];
      render(typing ? ["list", "top", ...places] : ["list", "top", "composer", ...places]);
    } catch { /* the next pass */ }
  }
  // where a conversation can run, read when the sheet opens (it asks the harness and the Claude app)
  async function loadProviders() {
    try { st.providers = await api("providers"); }
    // not read: «unknown», never an empty «no» (second reader) — the Claude apps are known from the models anyway
    catch (e) { if (!st.providers) st.providers = { failed: true, cloud: [], local: [], claudes: claudes() }; toast(e.message); }
    if (st.pop === "providers") render(["pop"]);
  }
  // a provider's key, from the office's secrets: the harness reads it there from the next request on
  // A new key for a provider (msg 2577, DGO-2753): read from its field once, the field emptied at once, and sent only
  // in a POST body to Azaria's own door, which writes it into the office's secrets — never kept here, in an address,
  // or in the page again. The row then says where the key lives.
  async function saveKey(id) {
    const kb = document.getElementById("key-box");
    const key = kb ? kb.value.trim() : "";
    if (!id || !key || st.savingKey) return;
    kb.value = "";
    st.savingKey = true; render(["pop"]);
    try {
      await api(`providers/${encodeURIComponent(id)}/key`, { method: "POST", body: JSON.stringify({ key }) });
      st.keying = null; toast(L("המפתח נשמר בסודות של הלשכה", "The key is saved in the office's secrets"));
    } catch (e) { toast(e.message); }
    st.savingKey = false;
    await Promise.all([loadProviders(), loadModels()]);
  }
  async function bindKey(id) {
    st.binding = id; render(["pop"]);
    try { await api(`providers/${encodeURIComponent(id)}/vault`, { method: "POST", body: "{}" }); toast(L("המפתח נלקח מהסודות של הלשכה", "The key was taken from the office's secrets")); }
    catch (e) { toast(e.message); }
    st.binding = null;
    await Promise.all([loadProviders(), loadModels()]);
  }
  // A Claude conversation opened here before the app started it (`pending-…`) goes on under the id the app gave
  // it: its row, its place on the screen, the message on its way, its unsent words and its pin follow (DGO-2044).
  function adopt(pid, real) {
    st.adopted.set(pid, real);
    if (st.landed.delete(pid)) st.landed.add(real);
    if (pid in st.sentSeq) { st.sentSeq[real] = st.sentSeq[pid]; delete st.sentSeq[pid]; }
    if (st.sessions) {
      const known = st.sessions.some((s) => s.id === real);
      st.sessions = known ? st.sessions.filter((s) => s.id !== pid)
        : st.sessions.map((s) => (s.id === pid ? { ...s, id: real, adoptedAt: Date.now(), sending: false, failed: false } : s));
    }
    if (st.pending && st.pending.id === pid) st.pending.id = real;
    if (st.handing.delete(pid)) st.handing.add(real);
    delete st.queued[pid];                                           // started: it waits in no line any more
    delete st.unsent[pid];
    if (st.drafts[pid] !== undefined) { if (!st.drafts[real]) st.drafts[real] = st.drafts[pid]; delete st.drafts[pid]; }
    if (st.pins.has(pid)) { st.pins.delete(pid); st.pins.add(real); store.set("azaria.pins", [...st.pins]); }
    if (st.cur !== pid) return render(["list"]);
    closeStream();
    st.cur = real; st.loadedFor = real; st.events = []; st.sig = ""; setUrl(); markSeen(real);
    render(["body", "top", "list"]);
    loadThread(real);
  }
  // What Claude's door says about the message it is handing to the app: still going, or not sent — then why, and
  // the words go back to the composer they left (unless the person is already writing something else there).
  // Answers whether that changed what the conversation shows.
  function told(id, r) {
    const now = () => `${st.handing.has(id)}:${st.queued[id] || 0}:${st.unsent[id] ? st.unsent[id].at : ""}`;
    const before = now();
    // still on its way — unless the stream already showed it in the conversation (the app took it)
    if (r.sending && !st.landed.has(id)) st.handing.add(id);
    else { st.handing.delete(id); if (!r.sending) st.landed.delete(id); }
    // waiting in the Claude app's line: its place, said instead of «handing over» until the line sends it
    if (st.handing.has(id) && Number(r.queued) > 0) st.queued[id] = Number(r.queued); else delete st.queued[id];
    const f = r.failed && typeof r.failed === "object" ? r.failed : null;
    const said = f ? `${!!f.maybe}|${f.error}` : "";                  // the same verdict read again is not said again
    if (!f) delete st.unsent[id];
    else if (!(st.unsent[id] && st.unsent[id].said === said)) {
      // the words: the door's, or (after a restart of the door) the ones this screen sent, or said before
      const text = String(f.text || (st.pending && st.pending.id === id ? st.pending.text : "") || (st.unsent[id] && st.unsent[id].text) || "");
      // the message is looked for only past what the conversation held when it went
      const since = id in st.sentSeq ? st.sentSeq[id] : st.pending && st.pending.id === id ? st.pending.seq : st.unsent[id] ? st.unsent[id].since : -1;
      if (st.pending && st.pending.id === id) st.pending = null;
      const row = sessionOf(id);                                     // nothing runs: the row says so before the list comes back
      if (row) Object.assign(row, { running: false, ...(id.startsWith("pending-") ? { failed: true, maybe: !!f.maybe } : {}) });
      // A conversation the app never started and can no longer start (its start may have sent, or the app forgot
      // it) is not tried again here: the words wait in a new conversation instead (sure) or stay quoted (maybe).
      const dead = id.startsWith("pending-") && (!!f.maybe || f.code === "no-session");
      // Not sent: the words go back to the composer they left. Not KNOWN whether sent: they stay out of it (sending
      // them again could repeat the message in the conversation); the note says so, and quotes them.
      let back = false, fresh = false;
      if (!f.maybe && text) {
        if (dead) { if (!st.drafts.new) { st.drafts.new = text; fresh = true; } }
        else if (st.cur === id) { if (!(st.draft || "").trim()) { st.draft = text; back = true; render(["composer"]); } }
        else if (!st.drafts[id]) { st.drafts[id] = text; back = true; }
      }
      st.unsent[id] = { error: String(f.error || L("ההודעה לא נשלחה.", "The message was not sent.")), at: f.at, said, back, fresh, dead, maybe: !!f.maybe, text, since };
      toast(st.unsent[id].error);
    }
    return now() !== before;
  }
  // A conversation opens on its last 400 events (fast); «כל השיחה» reads it whole, from its first message,
  // and from then on only its tail is asked for and merged by sequence — a poll never re-reads thousands.
  async function loadThread(id, all = false) {
    if (st.busy.thread === id && !all) return;                      // this conversation is already asked for
    st.busy.thread = id;
    const whole = all || st.full.has(id);
    const tailOnly = whole && !all && st.loadedFor === id && st.events.length > 0;
    try {
      const r = await api(`sessions/${encodeURIComponent(id)}/messages?limit=${tailOnly ? 200 : whole ? "all" : 400}${appQ(id)}`);
      if (st.cur !== id) return;                                      // the person moved on
      if (typeof r.resolved === "string" && r.resolved && r.resolved !== id) { st.busy.thread = false; return adopt(id, r.resolved); }
      const news = told(id, r);
      // the context its door measured as it read it (DGO-2575): on its row, and the ring painted in place
      if ("context" in r) { const row = sessionOf(id); if (row) row.context = r.context; paintContext(); }
      // the app could not be read, but the door said what happened to the message: what is shown stays
      if (!Array.isArray(r.events)) { if (st.loadedFor !== id) st.loadedFor = id; render(["body"]); updateSend(); return; }
      let events = r.events || [];
      if (tailOnly) {
        const first = Number(events.length ? events[0].seq : NaN);
        if (!events.length) events = st.events;
        else if (Number.isFinite(first) && first <= lastSeq(st.events)) events = st.events.filter((e) => Number(e.seq) < first).concat(events);
        else { st.busy.thread = false; return loadThread(id, true); }   // more happened than a tail holds
      } else if (st.loadedFor === id && st.events.length) {
        // A read asked before the stream brought newer events must not take them away (the person's own message
        // would vanish until the next read — the second reader): what the screen holds past the read stays. Only
        // when both count alike: the screen holds the read's last event under the same number (a parser rebuilt
        // after a quiet while numbers anew — then the read is taken whole) — or the conversation is the one this
        // screen just started, which streamed from its first event while it was read (open): one log, merged by number.
        const ours = !!(st.pending && st.pending.id === id);
        const top = lastSeq(events), last = events[events.length - 1], same = st.events.find((e) => Number(e.seq) === top);
        if (ours || (same && last && same.type === last.type && (same.at || "") === (last.at || ""))) events = events.concat(st.events.filter((e) => Number(e.seq) > top));
      }
      if (whole) st.full.add(id);
      st.more = !whole && !!r.more;
      if (!tailOnly) st.capped = !!r.capped;
      const last = events[events.length - 1];
      // what changed is the count, the last event, and how far its text has grown — not the whole JSON
      const sig = `${events.length}:${last ? last.seq ?? last.at ?? "" : ""}:${last && last.text ? last.text.length : 0}`;
      const changed = sig !== st.sig || st.loadedFor !== id || news;
      st.events = events; st.loadedFor = id; st.sig = sig;
      const p = st.pending;
      if (p && p.id === id && arrived(events, p) && st.handing.delete(id)) { st.landed.add(id); updateSend(); }
      // the bubble goes when the message is in — or three minutes on, unless it is still on its way (a line holds it)
      if (p && p.id === id && (arrived(events, p) || (Date.now() - p.at > 180000 && !st.handing.has(id)))) st.pending = null;
      if (changed && all) {
        // earlier messages arrive ABOVE the reader: the place on the screen stays where it was
        const fromBottom = el.body.scrollHeight - el.body.scrollTop;
        render(["body", "top"]);
        el.body.scrollTop = el.body.scrollHeight - fromBottom;
      } else if (changed) render(news ? ["body", "top", "list"] : ["body", "top"]);
      updateSend();
      // from here the conversation streams: one stream for the open conversation, from its last event
      if (st.cur === id && live.id !== id) openStream(id);
    } catch (e) {
      if (st.cur === id && st.loadedFor !== id) { st.loadedFor = id; st.events = []; render(["body"]); toast(`${L("השיחה לא נטענה", "The conversation did not load")}: ${e.message}`); }
      else if (all && st.cur === id) toast(e.message);
    } finally { if (st.busy.thread === id) st.busy.thread = false; }
  }
  // ── live: the open conversation streams (no re-reading every few seconds) ────────────────────
  // Azaria's door sends its durable events and, while an answer is written, its text as it comes (`delta`);
  // Claude's door sends each event as the app writes it. Reconnects from the last event it holds.
  const DURABLE = ["user", "assistant", "reasoning", "tool.call", "tool.result", "turn.start", "turn.end", "step.start", "step.end", "title", "inbox", "hook", "retry", "retry.start"];
  const live = { es: null, id: null, ok: false, tries: 0, timer: null };
  let painting = 0;
  function paint() {
    if (painting) return;
    painting = requestAnimationFrame(() => {
      painting = 0;
      const p = st.pending;
      // the message is in the conversation: the app took it (the door's hand-over is only finishing)
      if (p && p.id === st.cur && arrived(st.events, p)) { if (st.handing.delete(p.id)) st.landed.add(p.id); st.pending = null; }
      if (st.loadedFor === st.cur) render(["body", "top"]);
      updateSend();
    });
  }
  function closeStream() {
    clearTimeout(live.timer);
    if (live.es) live.es.close();
    Object.assign(live, { es: null, id: null, ok: false });
  }
  function openStream(id) {
    closeStream();
    // a Claude conversation the app has not started yet has nothing to stream: its read (every 2.5 s while its
    // message is handed over) says when it starts, and under which id
    if (typeof EventSource !== "function" || !id || id === "new" || id.startsWith("pending-")) return;
    const es = new EventSource(new URL(`ui/sessions/${encodeURIComponent(id)}/stream?since=${lastSeq(st.events)}${appQ(id)}`, BASE));
    Object.assign(live, { es, id });
    const mine = () => live.es === es && st.cur === id && st.loadedFor === id;
    const parse = (ev) => { try { return JSON.parse(ev.data); } catch { return null; } };
    // events past the last one held, each once, in order. One harness event can come as several (an answer's
    // thinking, its text and its tool calls share one number), so the last number is taken again for a kind not yet
    // held under it: taking only higher numbers dropped the answer that followed its thinking, and the turn ended on
    // «חשב ›» alone — the owner's screenshot (DGO-2758)
    const heldAt = (e, n) => {
      for (let i = st.events.length - 1; i >= 0 && Number(st.events[i].seq) === n; i--) {
        const x = st.events[i];
        if (x.type === e.type && (x.id || "") === (e.id || "")) return true;
      }
      return false;
    };
    const take = (list) => {
      let added = false;
      for (const e of list) {
        const n = Number(e && e.seq), top = lastSeq(st.events);
        if (!e || !Number.isFinite(n) || n < top || (n === top && heldAt(e, n))) continue;
        st.events.push(e); added = true;
      }
      return added;
    };
    es.onopen = () => { if (live.es === es) { live.ok = true; live.tries = 0; } };
    es.addEventListener("snapshot", (ev) => { const d = parse(ev); if (mine() && d && take(d.events || [])) paint(); });
    for (const t of DURABLE) es.addEventListener(t, (ev) => {
      const e = parse(ev);
      if (!mine() || !e) return;
      if (e.seq === undefined && ev.lastEventId) e.seq = Number(ev.lastEventId);
      if (!take([e])) return;
      // the durable text replaces the streamed one; a turn's edges move the list (running, unread)
      if (e.type === "assistant") st.stream.text = "";
      if (e.type === "reasoning") st.stream.think = "";
      if (e.type === "turn.start" || e.type === "turn.end") setTimeout(loadList, 300);
      paint();
    });
    es.addEventListener("attempt.start", () => { if (mine()) st.stream = { id, text: "", think: "", since: Date.now() }; });
    es.addEventListener("delta", (ev) => {
      const d = parse(ev);
      if (!mine() || !d) return;
      if (st.stream.id !== id) st.stream = { id, text: "", think: "", since: Date.now() };
      if (d.kind === "text") st.stream.text += d.text || "";
      else if (d.kind === "reasoning") st.stream.think += d.text || "";
      paint();
    });
    es.addEventListener("attempt.end", () => { if (mine()) { st.stream = { id, text: "", think: "" }; paint(); } });
    const lost = () => {
      if (live.es !== es) return;
      es.close(); Object.assign(live, { es: null, ok: false });
      live.timer = setTimeout(() => { if (st.cur === id && st.loadedFor === id) openStream(id); }, Math.min(15000, 1000 * 2 ** live.tries++));
    };
    es.onerror = lost;
    es.addEventListener("end", lost);
  }

  // the answer to what Azaria asked: one item per question (a choice, or words of the person's own)
  async function answerQuestion(callId) {
    const s = cur(), call = s && (s.questions || []).find((q) => q.call_id === callId);
    if (!call) return;
    const given = st.answers[callId] || {};
    const answers = call.questions.map((q) => ({ id: q.id, selected: (given[q.id] && given[q.id].selected) || [], custom: (given[q.id] && given[q.id].custom) || "" }));
    if (answers.some((a) => !a.selected.length && !a.custom.trim())) return toast(L("חסרה תשובה לאחת השאלות", "One of the questions has no answer"));
    st.answering = callId; render(["body"]);
    try {
      await api(`sessions/${encodeURIComponent(s.id)}/answer`, { method: "POST", body: JSON.stringify({ call_id: callId, answers }) });
      s.questions = (s.questions || []).filter((q) => q.call_id !== callId);
      if (!s.questions.length) s.waiting = null;
      delete st.answers[callId]; s.running = true;
      toast(L("התשובה נשלחה לעזריה", "The answer was sent to Azaria"));
    } catch (e) { toast(e.message); }
    st.answering = null; render(["body", "list", "top"]);
  }

  // the answer to what a Claude conversation asks (DGO-3597): the option tapped, picked on the app's card by its door
  async function answerClaude(option) {
    const s = cur();
    if (!s || !option || st.answering) return;
    st.answering = s.id; render(["body"]);
    try {
      await api(`sessions/${encodeURIComponent(s.id)}/answer`, { method: "POST", body: JSON.stringify({ option, app: s.app }) });
      s.waiting = null; s.question = null; s.running = true;
      toast(L(`נענה: «${option}»`, `Answered: «${option}»`));
    } catch (e) { toast(e.message); }
    st.answering = null; render(["body", "list", "top"]);
  }

  // the model sheet's search (DGO-3871): every word must be in a model's name, id or provider; a fold with nothing
  // left hides, one with a match opens; an empty search puts every fold back as the sheet opened it
  function findModel(text) {
    const words = String(text || "").toLowerCase().split(/\s+/).filter(Boolean);
    const box = el.pop.querySelector(".provs");
    if (!box) return;
    for (const o of box.querySelectorAll(".opt[data-find]")) o.hidden = !words.every((w) => o.dataset.find.includes(w));
    for (const d of [...box.querySelectorAll("details.co"), ...box.querySelectorAll("details.prov")]) {
      const any = !!d.querySelector(".opt[data-find]:not([hidden])");
      d.hidden = !!words.length && !any;
      d.open = words.length ? any : d.dataset.open === "1";
    }
    const none = document.getElementById("model-none");
    if (none) none.hidden = !words.length || !!box.querySelector(".opt[data-find]:not([hidden])");
  }

  // a conversation's name and its place on the shelf — Azaria's harness keeps both; the list follows at once
  async function renameSave() {
    const id = st.popId, s = sessionOf(id), input = document.getElementById("rename-box");
    const title = (input && input.value || "").trim();
    if (!s || !title || title === s.title) { st.pop = null; return render(["pop"]); }
    try {
      await api(`sessions/${encodeURIComponent(id)}/rename`, { method: "POST", body: JSON.stringify({ title }) });
      s.title = title; st.pop = null; render(["list", "top", "pop"]); toast(L("השם נשמר", "The name is saved"));
    } catch (e) { toast(e.message); }
  }
  async function shelve(id, on) {
    const s = sessionOf(id);
    if (!s) return;
    try {
      await api(`sessions/${encodeURIComponent(id)}/${on ? "archive" : "unarchive"}`, { method: "POST", body: "{}" });
      s.archived = on; st.pop = null;
      if (on && st.cur === id) open("new"); else render(["list", "pop"]);
      toast(on ? L("השיחה הועברה לארכיון. אפשר להחזיר אותה מ«ארכיון».", "The conversation moved to the archive. It can come back from «Archive».")
        : L("השיחה חזרה לרשימה", "The conversation is back in the list"));
    } catch (e) { toast(e.message); }
  }
  async function loadOlder() {
    const id = st.cur;
    if (!id || id === "new" || st.loadingOld || st.full.has(id)) return;
    st.loadingOld = true; render(["body"]);
    await loadThread(id, true);
    st.loadingOld = false;
    if (st.cur === id) { const keep = el.body.scrollHeight - el.body.scrollTop; render(["body"]); el.body.scrollTop = el.body.scrollHeight - keep; }
  }
  function composerBlocked() {
    const s = cur(), isNew = st.cur === "new" || !st.cur;
    return (isNew ? engineChoice().engine === "claude" : !!(s && s.engine === "claude")) && !claudeOk(isNew ? engineChoice().app : s && s.app);
  }
  // the files attached in the composer, uploaded to the conversation (Azaria's, or Claude's: its door hands them to the
  // official app's own «add files») → their receipts
  async function uploadAll(id, files, app) {
    const receipts = [], via = app || rowApp(id);
    for (const f of files) {
      const r = await api(`sessions/${encodeURIComponent(id)}/upload?${new URLSearchParams({ name: f.name || "file", type: f.type || "", ...(via ? { app: via } : {}) })}`,
        { method: "POST", body: f, headers: { "content-type": "application/octet-stream" } });
      if (r && r.receipt) receipts.push(r.receipt);
    }
    return receipts;
  }
  const TZ = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { return ""; } })();
  async function send(text, mode) {
    text = (text ?? st.draft ?? "").trim();
    const files = st.files.slice();
    if ((!text && !files.length) || st.sending) return;
    if (composerBlocked()) return toast(L("Claude לא זמין לשיחה הזאת כרגע — הסיבה, ומה עושים, מעל שורת הכתיבה", "Claude is not available for this conversation right now — why, and what to do, is above the composer"));
    // the conversation this message belongs to, fixed now: the person may open another one while it goes
    const id = st.cur && st.cur !== "new" ? st.cur : "new";
    const seq = id !== "new" && st.loadedFor === id ? lastSeq(st.events) : -1;
    // working right now? a message sent into a working Azaria conversation goes to its queue (DGO-3502)
    const wasLive = id !== "new" && !!(sessionOf(id) && working(sessionOf(id)));
    const here = () => (id === "new" ? st.cur === "new" || !st.cur : st.cur === id);
    // An edited message is a new version of the conversation from that point (the original stays as it was).
    const editing = st.editing && st.editing.id === id ? st.editing : null;
    // Shown at once: the message, and what is happening to it (the owner, EXU-64 07:41: «אני שולח ולא קורה כלום
    // לכמה דקות»; 19.11: «זה אמור להיות מילי שניות»). Claude's door takes it in milliseconds and hands it to the
    // app's own screen in the background, which takes seconds; the conversation then says how that went.
    // a NEW conversation's engine is the office's default once the screen knows it: a first message sent before the
    // models answer came would open on Azaria's own model (second reader, msg 1895), so that answer is asked for first
    if (id === "new" && !st.models) await loadModels();
    const toClaude = id === "new" ? engineChoice().engine === "claude" : (sessionOf(id) || {}).engine === "claude";
    // the app takes one message of a conversation at a time: the next waits in the composer, not lost
    if (toClaude && id !== "new" && st.handing.has(id)) return toast(L("ההודעה הקודמת עוד נמסרת ל-Claude. אפשר לשלוח כשהיא נכנסת.", "The previous message is still being handed to Claude. You can send once it is in."));
    // a conversation the app can no longer start: the words go from a new one
    if (toClaude && st.unsent[id] && st.unsent[id].dead) {
      return toast(st.unsent[id].maybe ? L("לא ידוע אם השיחה הזאת נפתחה ביישום Claude — בדקו ברשימה, או פתחו שיחה חדשה.", "It is not known whether this conversation opened in the Claude app — check the list, or start a new conversation.")
                                       : L("השיחה הזאת לא נפתחה ביישום Claude — פתחו שיחה חדשה.", "This conversation did not open in the Claude app — start a new conversation."));
    }
    st.sending = true; st.outbox = { id, text, claude: toClaude, files: files.length ? files.map((f) => f.name) : null };
    if (here()) { st.draft = ""; st.files = []; st.scrollDown = true; render(["body", "composer"]); }
    updateSend();
    try {
      if (editing) {
        const r = await api(`sessions/${encodeURIComponent(id)}/edit`, { method: "POST", body: JSON.stringify({ seq: editing.seq, text, tz: TZ }) });
        st.editing = null; st.outbox = null; st.sending = false;
        if (r && r.id) {
          st.pending = { id: r.id, text, seq: -1, at: Date.now() };
          const from = sessionOf(id);
          st.sessions = [{ id: r.id, engine: "azaria", title: (from && from.title) || text.slice(0, 60), running: true, updated_at: new Date().toISOString(),
                           model: from && from.model, model_label: from && from.model_label }, ...(st.sessions || [])];
          if (here()) open(r.id);
          toast(L("נפתחה גרסה חדשה של השיחה מההודעה הזאת; המקורית נשארה כמו שהייתה", "A new version of the conversation opened from this message; the original stayed as it was"));
        }
      } else if (id === "new") {
        const ch = engineChoice();
        // the model goes with the message whenever it is not the office's default (a choice, or a fallback)
        const d = st.models && st.models.azaria && st.models.azaria.default;
        const own = ch.provider && !(d && d.provider === ch.provider && d.model === ch.model);
        const model = own ? { model: { provider: ch.provider, model: ch.model } } : {};
        let r;
        // a new Claude conversation carries the model, effort and mode chosen for it (none: the app's own composer settings)
        const cset = Object.fromEntries(Object.entries(st.cpick).filter(([, v]) => v !== undefined && v !== null && v !== ""));
        if (ch.engine === "claude" && !files.length) r = await api("sessions", { method: "POST", body: JSON.stringify({ engine: "claude", text, ...cset, ...(ch.app ? { app: ch.app } : {}) }) });
        else if (ch.engine === "claude") {
          // files first, as for Azaria: the door opens the conversation's promise, takes the files, then the message
          r = await api("sessions", { method: "POST", body: JSON.stringify({ engine: "claude", hold: true, ...cset, ...(ch.app ? { app: ch.app } : {}) }) });
          const receipts = await uploadAll(r.id, files, ch.app);
          await api(`sessions/${encodeURIComponent(r.id)}/messages`, { method: "POST", body: JSON.stringify({ text, receipts, tz: TZ, ...(ch.app ? { app: ch.app } : {}) }) });
          r = { ...r, pending: true };
        } else if (!files.length) r = await api("sessions", { method: "POST", body: JSON.stringify({ engine: "azaria", text, tz: TZ, ...model }) });
        else {
          // files first: the conversation is opened without a message, they are uploaded to it, then they go
          r = await api("sessions", { method: "POST", body: JSON.stringify({ engine: "azaria", hold: true, ...model }) });
          const receipts = await uploadAll(r.id, files);
          await api(`sessions/${encodeURIComponent(r.id)}/messages`, { method: "POST", body: JSON.stringify({ text, receipts, tz: TZ }) });
        }
        const wasHere = here();
        st.drafts.new = ""; st.outbox = null; st.sending = false;
        if (r && r.id) {
          st.pending = { id: r.id, text: text || files.map((f) => f.name).join(", "), seq: -1, at: Date.now() };
          // the row carries the model it was started on, so the bar and the composer agree from the first moment
          // …and, for Claude, the app it runs in (its tag, its tile, its sign-in state). `adoptedAt`: the list keeps it
          // while the door's list is slow to name it (loadList) — without it the bar said «טוען…» and the screen took
          // the conversation for no engine's (DGO-2758)
          const app = ch.engine === "claude" ? claudeApp(r.app || ch.app) || claudeApp() : null;
          st.sessions = [{ id: r.id, engine: ch.engine, title: (text || files[0].name).slice(0, 60), running: true, updated_at: new Date().toISOString(), adoptedAt: Date.now(),
                           ...(app ? { app: app.id, app_key: app.key || null } : {}),
                           model: ch.provider ? { provider: ch.provider, model: ch.model } : null, model_label: modelName(ch) }, ...(st.sessions || [])];
          if (r.pending) { st.handing.add(r.id); st.sentSeq[r.id] = -1; } // Claude: opened at once, its message on its way
          if (wasHere) open(r.id); else render(["list"]);
        }
      } else {
        const receipts = files.length ? await uploadAll(id, files) : [];
        const steerNow = mode === "steer";
        const r = await api(`sessions/${encodeURIComponent(id)}/messages`, { method: "POST", body: JSON.stringify({ text, receipts, tz: TZ, ...(steerNow ? { mode: "steer" } : {}), ...appOfRow(id) }) });
        st.drafts[id] = ""; st.outbox = null; st.sending = false;
        const s = sessionOf(id);
        // into a working Azaria conversation the words wait in its queue (DGO-3502): the queue dock shows them with
        // «עכשיו» and «הסרה», not the conversation as if they were already read. A steer enters the running turn.
        const queuedNow = !steerNow && wasLive && s && s.engine === "azaria";
        if (queuedNow) s.queue_items = [...(s.queue_items || []), { id: `local-${Date.now()}`, placement: "queued", text, files: receipts.length }];
        else st.pending = { id, text, seq, at: Date.now() };
        if (s) { s.running = true; s.failed = false; }
        // Claude's door took it at once; the app gets it in the background (and a conversation opened here may
        // have started meanwhile: the answer names the id it goes on under)
        if (r && r.background) {
          st.handing.add(id); st.landed.delete(id); delete st.unsent[id]; st.sentSeq[id] = seq;
          if (typeof r.id === "string" && r.id && r.id !== id) adopt(id, r.id);
        }
        if (here()) { st.scrollDown = true; render(["body", "composer", "top"]); } else render(["list"]);
      }
      setTimeout(loadList, 800);
    } catch (e) {
      // nothing went: the words go back to the composer they left, and the door says why — in Hebrew
      st.outbox = null; st.sending = false;
      if (here()) { if (!st.draft) st.draft = text; if (!st.files.length) st.files = files; render(["body", "composer"]); }
      else if (!st.drafts[id]) st.drafts[id] = text;
      toast(e.message);
    }
    st.outbox = null; st.sending = false; updateSend();
  }
  // A choice in the model or mode menu (DGO-2575). For the next new conversation it is kept on this device and goes with
  // its first message; for a going one, Claude's door makes it in the official app — the same menus, the owner's own
  // gestures — and answers with what the app's record now says, which is what the composer then shows.
  async function claudeSet(patch, close) {
    const id = st.popId;
    if (close) st.pop = null;
    if (!id) {
      st.cpick = { ...st.cpick, ...patch };
      try { localStorage.setItem(CPICK_KEY, JSON.stringify(st.cpick)); } catch { /* a private window */ }
      return render(["pop", "composer"]);
    }
    const s = sessionOf(id);
    if (!s) return render(["pop"]);
    if (id.startsWith("pending-")) { toast(L("אפשר לשנות ברגע שהשיחה נפתחת ביישום", "It can change once the conversation opens in the app")); return render(["pop"]); }
    if (st.csetting[id]) { toast(L("השינוי הקודם עוד נעשה ביישום — רגע", "The previous change is still being made in the app — a moment")); return render(["pop"]); }
    if (working(s)) { toast(L("Claude עובד עכשיו — אפשר לשנות כשהוא מסיים, או לעצור אותו", "Claude is working now — change it when it finishes, or stop it")); return render(["pop"]); }
    st.csetting[id] = { ...patch };
    render(["pop", "composer"]);
    try {
      const route = "mode" in patch ? "mode" : "model";
      const r = await api(`sessions/${encodeURIComponent(id)}/${route}`, { method: "POST", body: JSON.stringify({ ...patch, ...appOfRow(id) }) });
      if (r && r.model) s.model = { provider: "anthropic", model: r.model };
      if (r && r.effort) s.effort = r.effort;
      if (r && r.mode) s.permissions = r.mode;
      const md = r && r.mode && modeOf(r.mode);
      toast(md ? `${L("מצב הריצה", "Run mode")}: ${md.name}` : `${L("מהתשובה הבאה", "From the next answer")}: ${shortModel(s.app, s.model && s.model.model)}${s.effort ? ` · ${EFFORT_HE[s.effort] || s.effort}` : ""}`);
    } catch (e) { toast(e.message); }
    delete st.csetting[id];
    render(["pop", "composer", "top", "list"]);
  }
  // One message waiting in Azaria's queue (DGO-3502): send it into the running turn now (`steer`), or take it out.
  async function queueAct(itemId, action) {
    const id = st.cur;
    if (!id || id === "new") return;
    try {
      await api(`sessions/${encodeURIComponent(id)}/queue`, { method: "POST", body: JSON.stringify({ item_id: itemId, action }) });
      const s = sessionOf(id);
      if (s && Array.isArray(s.queue_items)) s.queue_items = s.queue_items.filter((q) => q.id !== itemId);
      paintQueue();
      if (action === "steer") toast(L("ההודעה נכנסת לריצה עכשיו", "The message is going into the run now"));
      setTimeout(loadList, 500);
    } catch (e) { toast(e.message); setTimeout(loadList, 800); }
  }

  async function stop() {
    const id = st.cur; if (!id || id === "new") return;
    if (st.handing.has(id)) return toast(L("ההודעה עוד נמסרת ל-Claude — אפשר לעצור כשהיא נכנסת.", "The message is still being handed to Claude — you can stop once it is in."));
    try { await api(`sessions/${encodeURIComponent(id)}/cancel`, { method: "POST", body: JSON.stringify(appOfRow(id)) }); toast(L("נעצר", "Stopped")); setTimeout(loadList, 600); }
    catch (e) { toast(`${L("לא נעצר", "Not stopped")}: ${e.message}`); }
  }

  // ── what the person does ─────────────────────────────────────────────────────────────────────
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-act],[data-s],[data-f],[data-pick],[data-say],[data-copy],[data-codecopy],[data-pin],[data-edit],[data-unfile],[data-qopt],[data-cset]");
    if (!b) return;
    if (b.dataset.cset) {
      let patch = null; try { patch = JSON.parse(b.dataset.cset); } catch { /* a button this page wrote */ }
      if (patch) return claudeSet(patch, !("effort" in patch));   // the effort row keeps the sheet open, as the app's submenu
      return;
    }
    if (b.dataset.s) return open(b.dataset.s);
    if (b.dataset.f) { st.filter = b.dataset.f; return render(["list"]); }
    if (b.dataset.say) return send(b.dataset.say);
    if (b.dataset.pick && st.pop === "models" && st.popId) {
      // this conversation's model, switched mid-way (the harness answers the next turn on it)
      let pick = null; try { pick = JSON.parse(b.dataset.pick); } catch { /* a button this page wrote */ }
      const id = st.popId, s = sessionOf(id);
      st.pop = null; render(["pop"]);
      if (!pick || !s) return;
      try {
        await api(`sessions/${encodeURIComponent(id)}/model`, { method: "POST", body: JSON.stringify({ provider: pick.provider, model: pick.model }) });
        s.model = { provider: pick.provider, model: pick.model };
        render(["list", "top", "composer"]); toast(`${L("מהתשובה הבאה", "From the next answer")}: ${placeName({ engine: "azaria", provider: pick.provider, model: pick.model })}`);
      } catch (e) { toast(e.message); }
      return;
    }
    if (b.dataset.pick) {
      try { st.pick = JSON.parse(b.dataset.pick); } catch { /* a button this page wrote */ }
      try { localStorage.setItem(PICK_KEY, JSON.stringify(st.pick)); } catch { /* a private window */ }
      st.pop = null; return render(["top", "composer", "pop", ...(st.cur === "new" || !st.cur ? ["body"] : [])]);
    }
    if (b.dataset.edit) {
      // a sent message back in the composer; sending it opens a new version of the conversation from there
      const seq = Number(b.dataset.edit), u = toBlocks(st.events).find((x) => x.k === "u" && x.seq === seq);
      if (!u) return;
      st.editing = { id: st.cur, seq }; st.draft = u.text; st.files = [];
      render(["composer"]);
      const box = document.getElementById("box"); box?.focus(); box?.setSelectionRange(box.value.length, box.value.length);
      return;
    }
    if (b.dataset.unfile !== undefined) { st.files.splice(Number(b.dataset.unfile), 1); render(["composer"]); return; }
    if (b.dataset.qopt !== undefined) {
      // one option of a question: a single choice replaces, a multiple one toggles
      const call = b.dataset.qcall, qid = b.dataset.qid, label = b.dataset.qopt;
      const all = (st.answers[call] = st.answers[call] || {});
      const a = (all[qid] = all[qid] || { selected: [], custom: "" });
      if (b.dataset.multi === "1") a.selected = a.selected.includes(label) ? a.selected.filter((x) => x !== label) : [...a.selected, label];
      else a.selected = a.selected[0] === label ? [] : [label];
      return render(["body"]);
    }
    if (b.dataset.codecopy) {
      const code = b.closest(".code")?.querySelector("code")?.textContent || "";
      try { await navigator.clipboard.writeText(code); toast(L("הקוד הועתק", "The code is copied")); } catch { toast(L("ההעתקה לא אושרה בדפדפן", "The browser did not allow the copy")); }
      return;
    }
    if (b.dataset.pin) { togglePin(b.dataset.pin); return; }
    if (b.dataset.copy !== undefined) {
      // the whole answer: every text of it, without the tool runs between them
      const [a0, a1] = b.dataset.copy.split("-").map(Number);
      const text = toBlocks(st.events).slice(a0, a1 + 1).filter((x) => x.k === "a").map((x) => x.text.trim()).join("\n\n");
      try { await navigator.clipboard.writeText(text); toast(L("התשובה הועתקה", "The answer is copied")); } catch { toast(L("ההעתקה לא אושרה בדפדפן", "The browser did not allow the copy")); }
      return;
    }
    const a = b.dataset.act;
    if (a === "close") { if (e.target !== b && !e.target.closest(".icbtn")) return; st.pop = null; return render(["pop"]); }
    if (a === "tools") {
      // remembered in the state, so a refresh of the conversation keeps what the person opened
      const k = b.dataset.key, on = !st.openTools.has(k);
      if (on) st.openTools.add(k); else st.openTools.delete(k);
      b.parentElement.classList.toggle("open", on); b.setAttribute("aria-expanded", String(on));
      return;
    }
    if (a === "older") return loadOlder();
    if (a === "attach") { document.getElementById("files")?.click(); return; }
    if (a === "cancel-edit") { st.editing = null; st.draft = ""; return render(["composer"]); }
    if (a === "raw") {
      try { await navigator.clipboard.writeText(b.title || ""); toast(L("פרטי השגיאה הועתקו", "The error's details are copied")); } catch { toast(b.title || ""); }
      return;
    }
    if (a === "retry") {
      const id = st.cur;
      try {
        await api(`sessions/${encodeURIComponent(id)}/retry`, { method: "POST", body: "{}" });
        const s = sessionOf(id); if (s) { s.running = true; s.can_retry = false; }
        st.scrollDown = true; render(["body", "top"]); toast(L("ממשיך מאיפה שנעצר", "Going on from where it stopped"));
      } catch (err) { toast(err.message); }
      return;
    }
    if (a === "answer") return answerQuestion(b.dataset.qcall);
    if (a === "canswer") return answerClaude(b.dataset.opt);
    if (a === "drawer") { st.drawer = true; return render([]); }
    if (a === "drawer-close") { st.drawer = false; return render([]); }
    if (a === "new") return open("new");
    if (a === "models") { st.pop = "models"; st.popId = null; return render(["pop"]); }
    if (a === "account") { st.pop = "account"; st.drawer = false; return render(["pop"]); }
    if (a === "signin") { st.pop = "signin"; st.popId = claudeId(b.dataset.app); st.drawer = false; render(["pop"]); return watchSignin(); }
    if (a === "providers") { st.pop = "providers"; st.popId = null; st.drawer = false; render(["pop"]); return loadProviders(); }
    if (a === "bind-key") return bindKey(b.dataset.id);
    if (a === "key-open") { st.keying = b.dataset.id; return render(["pop"]); }
    if (a === "key-cancel") { st.keying = null; return render(["pop"]); }
    if (a === "key-save") return saveKey(b.dataset.id);
    if (a === "rowmenu") { st.pop = "row"; st.popId = b.dataset.id; return render(["pop"]); }
    if (a === "rename") { st.pop = "rename"; st.popId = b.dataset.id; return render(["pop"]); }
    if (a === "rename-save") return renameSave();
    if (a === "archive" || a === "unarchive") return shelve(b.dataset.id, a === "archive");
    if (a === "switch-model") { st.pop = "models"; st.popId = st.cur; return render(["pop"]); }
    if (a === "cmodel" || a === "cmode") { st.pop = a; st.popId = st.cur && st.cur !== "new" ? st.cur : null; return render(["pop"]); }
    if (a === "ctx") { const s = cur(), c = s && s.context; if (c && c.window > 0) toast(ctxRing(c).words); return; }   // a phone has no hover
    if (a === "bottom") { el.body.scrollTo({ top: el.body.scrollHeight, behavior: "smooth" }); return; }
    if (a === "send") return send();
    if (a === "steer") return send(undefined, "steer");
    if (a === "stop") return stop();
    if (a === "qsteer") return queueAct(b.dataset.qid, "steer");
    if (a === "qremove") return queueAct(b.dataset.qid, "remove");
  });
  el.q.addEventListener("input", () => { st.q = el.q.value.trim(); renderList(); });
  // a free answer to Azaria's question is kept as it is typed, without redrawing the card under the cursor
  el.body.addEventListener("input", (e) => {
    const t = e.target;
    if (!t.classList || !t.classList.contains("qcustom")) return;
    const all = (st.answers[t.dataset.qcall] = st.answers[t.dataset.qcall] || {});
    (all[t.dataset.qid] = all[t.dataset.qid] || { selected: [], custom: "" }).custom = t.value;
  });
  // reading up to the first message on the screen asks for the rest of the conversation, as a chat app does
  // and reading back up shows the way down again, as the Claude apps do
  el.body.addEventListener("scroll", () => {
    if (el.body.scrollTop < 80 && st.more && !st.loadingOld) loadOlder();
    el.down.hidden = el.body.className !== "thread" || el.body.scrollHeight - el.body.scrollTop - el.body.clientHeight < 240;
  }, { passive: true });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && (st.pop || st.drawer)) { st.pop = null; st.drawer = false; render(["pop"]); }
  });

  // ── live: the list often, the open conversation fast while it works ──────────────────────────
  let tick = 0;
  setInterval(() => {
    if (document.hidden) return;                                     // a hidden tab asks nothing
    tick++;
    const s = cur();
    const busy = working(s) || (st.sessions || []).some((x) => x.running);
    if ((busy && tick % 2 === 0) || tick % 4 === 0) loadList();      // 5 s while anything works, 10 s at rest
    // the open conversation streams; reading it again is the safety net while its stream is down, and once a
    // minute otherwise (an event a reconnect could have missed)
    const streaming = s && live.id === s.id && live.ok;
    // a message being handed to the Claude app is followed by its read every tick, stream or not: only the read
    // says what became of it (the second reader: on a 60 s tick «מעבירים…» outlived the answer)
    if (s && (st.handing.has(s.id) || st.landed.has(s.id) || (!streaming && (working(s) || s.running)))) loadThread(s.id);
    else if (s && tick % (streaming ? 24 : 8) === 0) loadThread(s.id);
    if (tick % 24 === 0) loadModels();
  }, 2500);
  // a phone that slept dropped its stream: back on the screen, the list and the conversation catch up
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    loadList();
    const s = cur();
    if (s) { loadThread(s.id); if (!live.es) openStream(s.id); }
  });

  render();
  app.removeAttribute("aria-busy");
  loadList();
  loadModels();
  // A SHEET A LINK OPENED READS ITS OWN DATA (msg 3408). `?pop=providers` drew the sheet and left it on
  // «בודק ספקים, מחשבים ויישומים…» forever, because the read only happened when a person PRESSED the button —
  // a link that lands there showed an endless spinner and none of the rows, which is the worst shape of the
  // very thing he asked for («קישור להזנת apikey»). The sheet the URL opened reads now, on boot.
  if (st.pop === "providers") loadProviders();
})();
