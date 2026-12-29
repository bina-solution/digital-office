// titles.mjs — a conversation's title in the DGO's language, whatever model it runs on (DGO-4140).
//
// The owner, msg 7789 (2026-12-24): «כותרות השיחה … צריכים להיות בשפה של הלשכה»; and msg 7810, on a conversation that
// ran on a Claude model: «גם פה הכותרת של השיחה צריכה להיות בשפת הלשכה». His list held «Greeting», «Telegram relay desk
// operations» and «You are Azaria («עזריה», always masculine»: the harness titles a conversation from its first message
// and gives up over 4 KB of it, and the official Claude app names its own conversations in English. Neither is asked to
// change. This door already draws both kinds in one list, so the title is said here, once for every engine: a title that
// is not in the DGO's language is written anew by a small model, kept in
// Azaria's home ($DSH_HOME/titles.json), and written again only when the conversation's own title changes.
//
//   say(rows)       each row's title as it should read; what has none yet keeps its own title and is asked for behind
//                   the answer, one at a time — the list never waits for it
//   own(id, title)  a person named it: that name stands, in whatever language
//
// WHAT LEAVES THE CONVERSATION. Its words go to no provider but its own: the small model is given them only for a
// conversation that runs on that same provider. For any other it gets the title alone, and a conversation on a computer
// of the DGO is never asked about at all. One the group opened for a single message is titled by that message itself,
// here, with no model: its brief holds the line («TG: … msg 7178 …», a lane's «His words (msg …): «…»»).
//
// NO PROVIDER'S REFUSAL LEAVES A TITLE BEHIND (DGO-4459, msg 8762 of 2026-12-27: «עדיין יוצר סשנים עם שם באנגלית»). The
// small model was one provider's, its balance ended (HTTP 402), and the first title that needed it stopped the whole line
// for ten minutes, each time: the group's own conversations, which need no model, never had their turn. So what is named
// here is named first and waits for no provider; a model's title is asked of the first provider that answers — the second
// (`second`: Claude, by the DGO's own sign-in) gets the title alone, and only for a conversation of the last two weeks. A
// brief whose message is in another language is a title of his words: only a provider that already has them is asked.
// Until a group's brief is named, its row says what it is, never the brief's own first words.
//
// A DGO whose providers have no opening (opening.mjs) keeps the titles as they are, and so does a language this file has
// no letters for: never a guess.
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";

const LETTERS = { he: /[\u05d0-\u05ea]/gu, en: /[a-z]/giu };
const CALLED = { he: "Hebrew", en: "English" };
const UNNAMED = { he: "הודעה מהקבוצה", en: "A message from the group" };   // @i18n-ok a brief's row until its words are read
const KEEP = 3000, PAUSE_MS = 600000, SAID = 6, WORDS = 500, SECOND_MS = 14 * 86400000;

/** Is this title in the DGO's language? Codes (DGO-123, EXW), versions, times and paths belong to no language. */
export function inLanguage(title, lang) {
  if (!LETTERS[lang]) return true;
  const words = String(title || "").replace(/\b[A-Z][A-Z0-9]+\b(?!-\d)|\b[A-Z][A-Z0-9]{1,7}-\d+\b|\bv?\d[\w.:+-]*|\S*[/\\]\S*/g, " ");
  const all = (words.match(/\p{L}/gu) || []).length, own = (words.match(LETTERS[lang]) || []).length;
  return !all || own / all >= 0.5;
}

/** The model's answer as a title: its first line, without quotes, marks or a closing full stop; "" when it is none. */
export function titleOf(text, lang) {
  const line = String(text || "").split(/\r?\n/).map((l) => l.trim()).find(Boolean) || "";
  const t = line.replace(/^[\s"'«„“”*_#`]+|[\s"'»“”*_`.]+$/gu, "").replace(/\s+/g, " ");
  return t && t.length <= 90 && inLanguage(t, lang) ? t : "";
}

const BRIEF = /^(?:You are|אתה) (?:Azaria|עזריה|the |lane-\d+ of the |עונה )/;   // @i18n-ok the relay's own briefs
// …of them, those that are surely a message of the group: with no words of his found, that is all that is known of one
const GROUPS = /^(?:You are|אתה) (?:Azaria|עזריה|lane-\d+ of the |עונה )/;      // @i18n-ok the relay's own briefs
// the run's manager, which the office opens itself (scripts/shabbat-on-start.sh): the title it is given, and the two the
// Claude app made of its brief (12-24, 12-27)
const RUN = /^(?:Run|The run|Shabbat run manager) (\d{4})-(\d\d)-(\d\d)(?= — manager|T|$)/;
const MANAGER = { he: (y, m, d) => `מנהל הריצה ${d}.${m}.${y}` };               // @i18n-ok a title in the DGO's language
// the file a message came with, as the relay's line says it after his words (relay_group.media_line): never his words
const FILES = /\s*\[(?:(אלבום)\][^\n]*|([^\]\n]{1,30})\] [^[\n]*chat_id=[^\n]*)$/;  // @i18n-ok the relay's own marker
/** The one message a conversation was opened for, when its title is only the start of its brief: its first words. */
export function requestIn(title, texts) {
  if (!BRIEF.test(String(title || ""))) return "";
  const all = (texts || []).join("\n");
  const m = /^TG: .*?\bmsg \d+ +(.+)$/m.exec(all) || /^His words \(msg [^)\n]*\): «([^»\n]+)/m.exec(all);
  const line = (m ? m[1] : "").replace(/https?:\/\/\S+/g, " ").replace(/\s+/g, " ").trim().slice(0, 400), file = FILES.exec(line);
  const words = (line.replace(FILES, "").trim() || (file && (file[1] || file[2])) || "").split(" ").filter((w) => w.length <= 60).slice(0, 7);
  while (words.join(" ").length > 60) words.pop();
  return words.join(" ").replace(/[\s.,:;…-]+$/u, "");
}

const system = (lang) => [
  `You name conversations in the list of an organization's assistant. Write one title in ${CALLED[lang]}, two to six words, that says what this conversation is about.`,
  "You are given its current title and, sometimes, the last things written in it. When only the title is given, say that title in the language asked for. A brief to the assistant («You are Azaria…») is not the subject: the request inside it is.",
  "Keep codes (DGO-123) and names of products and people as they are. Answer with the title alone: one line, no quotes, no full stop.",
].join("\n");

export function createTitles({ file, lang, ask, second = null, said, may = () => "title", clock = Date.now, log = () => {} }) {
  let by = new Map(), read = false, busy = false;
  const wanted = new Map();                                          // id → its row, in the list's order: the newest first
  const unread = new Map();                                          // a brief's id → when its words may be read again
  const foreign = new Map();                                         // a brief's id → its message, when that is in another language
  // each provider, and whose words it already has (`has`): the small model's own conversations, and Claude's
  const askers = [{ ask, has: (r) => may(r) === "words", pausedUntil: 0 },
                  ...(second ? [{ ask: second.ask, has: second.has || (() => false), late: true, pausedUntil: 0 }] : [])];

  function load() {
    if (read) return;
    read = true;
    try { by = new Map(Object.entries(JSON.parse(readFileSync(file, "utf8")).by || {})); } catch { /* none kept yet */ }
  }
  function keep(id, v) {
    by.delete(id); by.set(id, v);
    while (by.size > KEEP) by.delete(by.keys().next().value);
    try {
      mkdirSync(path.dirname(file), { recursive: true });
      writeFileSync(`${file}.new`, JSON.stringify({ v: 1, by: Object.fromEntries(by) }));
      renameSync(`${file}.new`, file);
    } catch (e) { log(`titles: not kept (${e.message})`); }
  }

  // one the group opened, named by its own message: no provider is asked, so none stands before it
  async function nameBriefs() {
    for (const [id, row] of [...wanted]) {
      if (!BRIEF.test(row.title) || clock() < (unread.get(id) || 0)) continue;
      const l = lang(), before = by.get(id);
      unread.set(id, clock() + PAUSE_MS);                            // read once: a read that failed, or held no words, is tried later
      try {
        const request = requestIn(row.title, (await said(row, true)).filter(Boolean));
        if (request && !inLanguage(request, l)) foreign.set(id, request);   // a model's to say, from the message alone
        if (!request || foreign.has(id) || by.get(id) !== before) continue;   // …or a person named it meanwhile
        keep(id, { from: row.title, lang: l, title: request });
        unread.delete(id); wanted.delete(id);
      } catch (e) { log(`titles: ${e.message}`); }
    }
  }

  // the title as the first provider that answers says it; null: none did now
  async function asked(row, title, l) {
    for (const a of askers) {
      const his = title !== row.title;                               // a brief's message: his words, not a title's
      if (clock() < a.pausedUntil || (his && !a.has(row)) || (a.late && !(clock() - Date.parse(row.updated_at) < SECOND_MS))) continue;
      // its words are read only when they are needed: a conversation is a long read, and most titles need none of it. One
      // that cannot be read is asked about by its title alone: its failure is not the provider's
      const texts = his || a.late || !a.has(row) ? [] : (await said(row, false).catch((e) => { log(`titles: ${e.message}`); return []; })).filter(Boolean);
      const written = texts.slice(-SAID).map((t) => String(t).replace(/\s+/g, " ").slice(0, WORDS));
      try {
        return titleOf(await a.ask({ system: system(l), text: JSON.stringify({ title, ...(written.length ? { written } : {}) }), max_tokens: 60 }), l);
      } catch (e) {
        // nothing is kept of a try that failed: no key, no balance, no line, no answer. It is tried later
        a.pausedUntil = clock() + PAUSE_MS;
        log(`titles: ${e.message}`);
      }
    }
    return null;
  }

  async function work() {
    if (busy) return;
    busy = true;
    try {
      const passed = new Set();                                      // none answered for it now: the next one may still be asked
      for (;;) {
        await nameBriefs();                                          // before each ask: one opened meanwhile does not wait for the rest
        const next = [...wanted].find(([id]) => !passed.has(id));
        if (!next || askers.every((a) => clock() < a.pausedUntil)) break;
        const [id, row] = next, l = lang(), before = by.get(id);
        // a group's brief whose words were not read is no title to translate; a computer's own conversation is no provider's
        const from = foreign.get(id) || (GROUPS.test(row.title) ? "" : row.title);
        const title = from && may(row) ? await asked(row, from, l) : null;
        if (title === null) { passed.add(id); continue; }
        foreign.delete(id);
        if (by.get(id) !== before) { passed.add(id); continue; }     // a person named it while the provider answered
        keep(id, { from: row.title, lang: l, title });               // "" too: asked once, it keeps its own title
        wanted.delete(id);
      }
    } finally { busy = false; }
  }

  function say(rows) {
    load();
    const l = lang();
    wanted.clear();
    const out = rows.map((r) => {
      const k = by.get(r.id), brief = BRIEF.test(String(r.title || ""));
      if (!r.title || (k && k.own === r.title) || (inLanguage(r.title, l) && !brief)) return r;
      const run = MANAGER[l] && RUN.exec(r.title);
      if (run) return { ...r, title: MANAGER[l](...run.slice(1)) };
      const plain = GROUPS.test(r.title) && UNNAMED[l] ? { ...r, title: UNNAMED[l] } : r;
      if (k && k.from === r.title && k.lang === l) return k.title ? { ...r, title: k.title } : plain;
      if ((brief || may(r)) && !String(r.id).startsWith("pending-")) wanted.set(r.id, r);
      return plain;
    });
    if (wanted.size) work().catch((e) => log(`titles: ${e.message}`));
    return out;
  }
  return { say, own: (id, title) => { load(); wanted.delete(id); keep(id, { own: title }); } };
}
