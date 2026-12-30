// instant.mjs — «עזריה ברגע» (DGO-4571; the owner: «מקבלים אות ראשונה ברגע ששולחים כי הכל מוכן מקומי והכי יעיל וקטן שאפשר …
// נותן משפט ועושה מה שהתבקש»). One sentence → what he sees at once, how Azaria moves, and the act itself.
//
// THREE STEPS, each only when the one before it does not settle it:
//   1. the READER (read.mjs): in memory, about a millisecond, no card and no network. Sure of it → done.
//   2. the MODEL on the graphics card (prompt.mjs): says by one letter which of the few acts the reader and the words
//      (find.mjs) named; the inputs are then cut out of his sentence by the reader, so nothing in them is made up. It is
//      asked when the reader is not sure, and only while the engine is lit and warm.
//   3. AZARIA himself: everything that is not one plain act. The sentence goes to him as every sentence does.
//
// WHAT HE SEES comes from step 1 always: `move` and `say` are out before anything is asked of anybody. Azaria's body
// stands on the same reader, so the figure turns the moment the sentence is read.
//
// WHAT IS NEVER DONE HERE: a message or a call without `confirm` (it reaches a person: he taps once), a time that is
// guessed (when.mjs: not plain → asked), a name that is guessed (`who`: looked up on the phone, several → asked).
import { whenOf } from "./when.mjs";

export const SURE = 0.8, SURE_PEOPLE = 0.6;   // under this the reader does not decide; for what he confirms by a tap, a lower one
const NUMBER = /^\+?[\d][\d\s-]{5,}$/;

// how Azaria moves for an act (the moves of web/lineman.js, as body/moves.json names them)
const MOVE = { "phone.remind": "clock", "calendar.entry": "clock", "phone.navigate": "look", "drive.find": "look", "mail.find": "look", "news.search": "look", "entities.find": "look", "phone.contacts": "look", none: "think" };
export const moveOf = (act) => MOVE[act] || "onit";

const phone = (path, body) => ({ app: "phone", method: body ? "POST" : "GET", path, ...(body ? { body } : {}) });
const find = (app, q) => ({ app: "search", method: "GET", path: `/api/search?limit=5&app=${app}&q=${encodeURIComponent(q)}` });
const he = (h, e) => ({ he: h, en: e });

// an act of the reader → {say, call} · {ask} what is missing · null: no way to do it here, Azaria does
const DO = {
  "phone.play": ({ song }) => song ? { say: he(`מנגן: ${song}`, `Playing: ${song}`), call: phone("/api/use", { app: "music", act: "play", q: song }) } : { ask: he("איזה שיר?", "Which song?") },
  "music.pause": () => ({ say: he("המוזיקה נעצרה", "The music is paused"), call: phone("/api/use", { app: "music", act: "pause", q: "" }) }),
  "music.resume": () => ({ say: he("המוזיקה ממשיכה", "The music goes on"), call: phone("/api/use", { app: "music", act: "resume", q: "" }) }),
  "music.next": () => ({ say: he("השיר הבא", "The next song"), call: phone("/api/use", { app: "music", act: "next", q: "" }) }),
  "music.previous": () => ({ say: he("השיר הקודם", "The previous song"), call: phone("/api/use", { app: "music", act: "previous", q: "" }) }),
  "phone.navigate": ({ to }) => to ? { say: he(`מנווט: ${to}`, `Navigating to ${to}`), call: phone("/api/use", { app: "waze", act: "go", q: to }) } : { ask: he("לאן?", "Where to?") },
  "phone.open": ({ app }) => app ? { say: he(`פותח: ${app}`, `Opening ${app}`), app, call: phone("/api/apps/open", { package: "" }) } : null,
  "phone.call": ({ to }, said) => /נתק|hang up/i.test(said) ? { say: he("השיחה מנותקת", "The call is ended"), call: phone("/api/call/end", {}) }
    : to ? { say: he(`להתקשר אל ${to}?`, `Call ${to}?`), confirm: true, ...(NUMBER.test(to) ? {} : { who: to }), call: phone("/api/call", { to }) } : { ask: he("למי להתקשר?", "Who should I call?") },
  "phone.sms": ({ to, text }) => !to ? { ask: he("למי לשלוח?", "Who is it for?") } : !text ? { ask: he(`מה לכתוב אל ${to}?`, `What should I write to ${to}?`) }
    : { say: he(`אל ${to}: «${text}». לשלוח?`, `To ${to}: “${text}”. Send?`), confirm: true, ...(NUMBER.test(to) ? {} : { who: to }), call: phone("/api/sms/send", { to, text }) },
  "phone.remind": ({ when, text }, said, now) => {
    if (/תזכורות|תבטל|תמחק/.test(said)) return null;
    const at = whenOf(when || said, now), what = text || (/עיר|מעורר|תקום|תקים/.test(said) ? "להתעורר" : "");
    if (!at) return { ask: he(what ? `מתי להזכיר ${what}?` : "מתי להזכיר?", "When should I remind you?") };
    return what ? { say: he(`אזכיר ${at.said}: ${what}`, `I will remind you at ${at.at.slice(11)}: ${what}`), call: phone("/api/reminders", { at: at.at, text: what }) } : { ask: he(`מה להזכיר ${at.said}?`, "What should I remind you?") };
  },
  "phone.contacts": ({ name }) => name ? { say: he(`מחפש את ${name} באנשי הקשר`, `Looking ${name} up`), call: phone("/api/contacts/find", { q: name }) } : null,
  "phone.status": () => ({ say: he("בודק את הטלפון", "Checking the phone"), call: phone("/api/status") }),
  "drive.find": ({ q }) => q ? { say: he(`מחפש בקבצים: ${q}`, `Searching the files: ${q}`), call: find("drive", q) } : null,
  "entities.find": ({ word }) => word ? { say: he(`מחפש בישויות: ${word}`, `Looking up ${word}`), call: find("entities", word) } : null,
  "tasks.show": ({ ref }) => ref ? { say: he(`פותח את ${ref.toUpperCase()}`, `Opening ${ref.toUpperCase()}`), call: find("project-pln", ref) } : null,
};

// what he wants said goes on to the end of his sentence, unless another input comes after it: «תכתוב לנועם איפה אתה» is never
// sent as «איפה». A «please» at the end is said to Azaria
const FREE = { "phone.sms": "text", "mail.send": "body" }, PLEASE = /[\s,]*(?:בבקשה|תודה|please|thanks)?[\s.!]*$/i;
export function whole(act, got, said) {
  const k = FREE[act], v = k && got[k], at = v ? said.lastIndexOf(v) : -1; if (at < 0) return got;
  const rest = said.slice(at + v.length); if (!rest.trim() || Object.entries(got).some(([o, x]) => o !== k && x && rest.includes(x))) return got;
  return { ...got, [k]: said.slice(at).replace(PLEASE, "") };
}

// «אל תעצור את המוזיקה», «אל תנתק»: whatever is asked NOT to be done is Azaria's to understand. A «לא» inside what he wants
// said or played is his own word, «אל נועם» is «to Noam», and «אל תתן לי לשכוח» is a reminder
const NOT = /(?:^|\s)(?:אל\s+ת[א-ת]+|ש?לא|בלי|אין\s+(?:צורך|טעם|סיבה)|don'?t|do not|not|never|no need)(?=\s|$)/i;
export const refused = (act, got, said) => act !== "phone.remind" && NOT.test(Object.values(got).reduce((s, v) => (v ? s.replace(v, " ") : s), said));

// WHAT IS DONE AT ONCE IS SAID IN SO MANY WORDS. A reader can be sure and wrong: «תעצור את התשלום» is no word about music, and
// «כמה זמן נסיעה לחיפה» wants an answer, not a map. So the player's keys want a word of music in the sentence, a song wants
// that or a word of hearing, and the way wants a word of going there; the rest is Azaria's. A word is whole: «שירות» is no song.
const MUSIC = /(?:^|\s)[והבלמכש]*(?:שיר(?:ים|י|ון)?|מוזיקה|מוסיקה|פלייליסט|נגן|רצועה|טראק)(?=[\s,.!?]|$)|\b(?:music|songs?|tracks?|playlist|player|album)\b/i;
const HEAR = /(?:^|\s)[ושל]*(?:ת?שמיעי?|ת?נגני?|לשמוע|לנגן)(?=\s|$)|(?:^|\s)ו?ת?שי(?:ם|מי|מו)\s+(?!לב(?:\s|$))|\b(?:play|listen to|put on(?! hold)|hear)\b/i;
const WAY = /(?:^|\s)[ושלה]*(?:ת?נווטי?|לנווט|ניווט|וויז|ווייז|גוגל מפות|מגיעים|מגיע|מגיעה|להגיע|ת?יקחי? אות(?:י|נו)|(?:קח|קחי|ת?ביאי?) אות(?:י|נו)|נוסעים|ניסע|דרך|מסלול)(?=[\s,.!?]|$)|\b(?:waze|navigate|directions|route|take (?:me|us) to|drive (?:me|us)? ?to|get to|way to)\b/i;
const HOW_LONG = /כמה (?:זמן|דקות|שעות|קילומטר|ק״מ|רחוק)|תחזית|how (?:long|far)|(?:^|\s)(?:ת?שלחי?|send)(?=\s)/i;
const WHOSE = /(?:^|\s)(?:שלי|שלך|שלנו|my|our|your)(?=\s|$)/i;      // where that is, Azaria knows
const LOUD = /ווליום|(?:^|\s)(?:ת?גבירי?|ת?נמי(?:ך|כי)|חזק|בשקט|בקול)(?=\s|$)|\b(?:volume|louder|quieter|turn (?:it )?(?:up|down))\b/i;
// a name is the whole of what was asked for: between the word that asks and the name, and after it, only small words may
// stand. «למשרד של רואה החשבון» cut to «החשבון» is another place, and «music for the shop» is no song called «shop»
const SMALL = new Set("לי לנו לו לה את ה ל אל ב של איזה איזשהו קצת משהו עכשיו רגע בבקשה תודה יאללה כבר גם אני אנחנו עזריה שיר השיר השירים שירים שירי מוזיקה אלבום האלבום זמר me us to the a an some of by from now please song songs track music album azaria hey".split(" "));
const small = (t) => (t.toLowerCase().match(/[a-z']+|[\u05d0-\u05ea]+|\d+/g) || []).every((w) => SMALL.has(w));
const entire = (re, t, v) => { const at = v ? t.lastIndexOf(v) : -1, m = at < 0 ? null : [...t.slice(0, at).matchAll(new RegExp(re.source, "gi"))].pop(); return at >= 0 && small(t.slice(m ? m.index + m[0].length : 0, at)) && small(t.slice(at + v.length)); };
const NO_NAME = /^(?:ממ(?:ך|ני|נו|כם|ה)|מה|אם|איך|למה|מתי|כש[א-ת]+|what|how|why|if|from you|your)(?=\s|$)/i;     // «לשמוע ממך עדכון» is no song
// the player's keys. Either the order stands beside the word of music («תעצרי רגע את המוזיקה יש לקוח»), and what follows does not
// make it another music («…בסרטון», «השיר שכתבת לי»); or every word is a part of the asking («די עם השיר הזה»). «למה המוזיקה
// נעצרה» and «השיר הקודם היה טוב יותר» are neither
const VERB = {
  "music.pause": /^(?:ל|ת)?(?:עצור|עצרי|עצרו|הפסיק|פסיקי?|פסיקו|כבה|כבי|כבו|כבות)$|^(?:stop|pause)$/i,
  "music.resume": /^ת?(?:משיך|משיכי|משיכו|חזיר|חזירי)$|^(?:להמשיך|להחזיר|resume|continue|unpause)$/i,
  "music.next": /^ת?(?:עביר|עבירי|עבור|עברי|דלגי?|קדם|קדמי|חליף|חליפי)$|^(?:להעביר|לעבור|לדלג|להחליף|skip)$/i,
  "music.previous": /^ת?(?:חזור|חזרי|חזיר|חזירי)$|^(?:לחזור|להחזיר)$/i,
};
const NAMED = { "music.pause": /^(?:די|מספיק|סטופ|off)$/i, "music.resume": /^המשך$/, "music.next": /^(?:הבא|הלאה|אחר|נקסט|next)$/i, "music.previous": /^(?:ה|ל)?קודם$|^(?:אחורה|previous|back)$/i };
const ANY = new Set("זה הזה הזאת זאת אותו אותה עם על נו טוב אוקיי אוקי סבבה אפשר רוצה בא לא אחד it this that ok okay can could you go on one i want".split(" "));
const key = (act) => (t) => {
  if (!MUSIC.test(t) || LOUD.test(t)) return false;
  const w = t.toLowerCase().match(/[a-z']+|[\u05d0-\u05ea]+|\d+/g) || [], song = (x) => MUSIC.test(x), order = (x) => VERB[act].test(x) || NAMED[act].test(x), little = (x) => SMALL.has(x) || ANY.has(x) || Object.values(NAMED).some((re) => re.test(x));
  if (w.some(order) && w.every((x) => order(x) || little(x) || song(x) || VERB["music.next"].test(x))) return true;
  return w.some((v, i) => VERB[act].test(v) && w.some((m, j) => {
    if (!song(m) || !w.slice(Math.min(i, j) + 1, Math.max(i, j)).every(little)) return false;
    const after = w.slice(Math.max(i, j) + 1).find((x) => !little(x)); return !after || !/^(?:ש|ב|ל|מ)[א-ת]{2,}|^(?:in|of|from|to|that|you)$/.test(after);
  }));
};
const SAID = {
  "phone.play": (t, { song }) => (MUSIC.test(t) || HEAR.test(t)) && (!song || (!NO_NAME.test(song) && entire(HEAR, t, song))),
  "phone.navigate": (t, { to }) => WAY.test(t) && !HOW_LONG.test(t) && (!to || (!WHOSE.test(to) && entire(WAY, t, to))),
  ...Object.fromEntries(Object.keys(VERB).map((k) => [k, key(k)])),
};
export const inWords = (act, said, got = {}) => !SAID[act] || SAID[act](said, got);

/**
 * @param reader  read.mjs open(weights)
 * @param words   find.mjs indexOf(cards): the acts by the words of their own `when`
 * @param model   {warm(): boolean, ask(said, cards) → an act's id, "none" or ""} — the engine on the card (engine.mjs), or null
 */
export function createInstant({ reader, words = null, model = null, now = () => new Date(), log = () => {} }) {
  const cardOf = new Map((words ? words.cards : []).map((c) => [c.id, c]));

  // the act as he sees it and as it is done; null: Azaria's
  function plan(act, got, said) { const f = DO[act]; got = whole(act, got, said); const d = f && !refused(act, got, said) ? f(got, said, now()) : null; return d ? { act, in: got, ...d } : null; }

  // the few acts the sentence may mean, for the model to choose from: the reader's own, then those whose words are near
  function nearOf(text, r) { return [...new Set([r.act, ...r.next, ...(words ? words.find(text, 3).map((c) => c.id) : [])])].filter((id) => id !== "none").slice(0, 8); }

  /** One sentence. `emit` gets each thing as it is known: {move} · {say} · {plan} · {pass}. Resolves to the last one. */
  async function ask(said, emit = () => {}) {
    const t0 = performance.now(), ms = () => +(performance.now() - t0).toFixed(1);
    const text = String(said || "").trim(), out = (e) => { const x = { ...e, ms: ms() }; emit(x); return x; };
    if (!text || text.length > 200 || /\n/.test(text)) return out({ pass: "long" });   // a paragraph is never one plain act
    const r = reader.read(text), people = r.act === "phone.sms" || r.act === "phone.call" || r.act === "mail.send";
    out({ move: moveOf(r.act) });
    if (r.act === "none" && r.sure >= SURE) return out({ pass: "not-an-act" });
    if (r.act !== "none" && r.sure >= (people ? SURE_PEOPLE : SURE)) {
      if (!inWords(r.act, text, r.in)) return out({ pass: "not-said" });      // no hint: it would send Azaria to the same mistake
      const p = plan(r.act, r.in, text); if (p) return out({ plan: { ...p, by: "reader", sure: r.sure } });
      return out({ pass: "no-door", hint: r.act });       // Azaria does it, and is told which operative it is
    }
    if (model && model.warm()) {
      const near = nearOf(text, r).map((id) => cardOf.get(id)).filter(Boolean);
      out({ say: he("רגע…", "One moment…") });
      try {
        const act = await model.ask(text, near), p = act && act !== "none" ? plan(act, reader.read(text, act).in, text) : null;
        // what the model alone decided is shown before it is done: he taps once
        if (p) return out({ plan: { ...p, ...(p.ask ? {} : { confirm: true }), by: "model" } });
        if (act) return out({ pass: act === "none" ? "not-an-act" : "no-door", ...(act === "none" ? {} : { hint: act }) });
      } catch (e) { log(`instant: the model did not answer: ${e && e.message}`); }
    }
    return out({ pass: "not-sure", hint: r.act === "none" ? undefined : r.act });
  }
  return { ask, plan, nearOf };
}
