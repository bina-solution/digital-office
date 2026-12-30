// acts.mjs — a sentence that says one plain thing for the phone to do (DGO-4438; the owner: «שים לב שפעם הבאה שאני
// מבקש שיר זה צריך לקרות בפחות משלוש שניות»).
//
// «תנגן את הנני של זושא», said to Azaria at a press, needs no thinking: it is one act of one app. The bar on the phone
// asks (POST /ui/hear/act), and does it itself, on the phone it stands on. A model first reading the conversation, then
// finding the phone, then asking it across two offices is what took the seconds.
//
// It is strict on purpose. An act done wrongly costs him more than a slow answer, so whatever is not plain — a second
// request in the sentence, a time, a place only he knows («לאמא»), a player that is not the phone's — is null, and goes
// to Azaria as every word does. Nothing here sends, calls or pays: those are never plain.
//
// → { app, act, q } as `POST /a/phone/api/use` takes it (apps/phone/core/use.go), or { app, act: "open" }; `say` is what
//   the bar writes when it is done.

const APPS = [
  ["music", "מיוזיק", /^(?:יוטיוב מיוזיק|יו טיוב מיוזיק|מיוזיק|youtube music|yt music)$/i],
  ["youtube", "יוטיוב", /^(?:יוטיוב|יו טיוב|youtube)$/i],
  ["waze", "וויז", /^(?:ו?ווי[יי]?ז|וייז|waze)$/i],
  ["maps", "מפות", /^(?:גוגל מפות|גוגל מפס|מפות|מפס|המפות|google maps|maps)$/i],
  ["chrome", "דפדפן", /^(?:ה?דפדפן|כרום|chrome)$/i],
  ["ramilevy", "רמי לוי", /^(?:רמי לוי|rami levy)$/i],
  ["sms", "הודעות", /^(?:ה?הודעות|סמס|messages)$/i],
];

// The verb as he says it, and as the speech service writes it: «תנגן» at the very start of a sound is often heard «לנגן».
// said around the request, never part of it
const HELLO = /^(?:(?:היי|הי|אהלן|שלום|תקשיב|hey|hi)\s+)?(?:עזריה|azaria)\s+|^(?:בבקשה|please)\s+/i;
const PLEASE = /\s+(?:בבקשה|תודה|עכשיו|please|now)$/i;
// one more thing asked in the same breath, a condition, a time, a place that is not this phone: his to think about, not
// ours. Any word that opens like «ותשלח» or «ושלח» counts: a song that holds one goes to him, which costs a moment; a
// request swallowed costs him the message he thinks was sent
const MORE = /\s(?:ואחר|ואז|וגם|ואל|ולא|ואם|ו[תש][א-ת]{2,}|אבל|אם|רק|כש[א-ת]+|and|but|then|if)(?:\s|$)/i;
const HOUR = "אחת|שתיים|שתים|שלוש|ארבע|חמש|שש|שבע|שמונה|תשע|עשר|רבע|חצי";
const LATER = new RegExp(`(?:^|\\s)(?:בשעה|מחר|מחרתיים|היום|הלילה|הערב|בערב|בבוקר|בצהריים|אחרי|לפני|בעוד|עוד\\s+\\S+\\s+(?:דקות|שעות)|בשבת|ב(?:${HOUR})|לא\\s+עכשיו|tomorrow|later|tonight)(?:\\s|$)|\\d{1,2}:\\d{2}|(?:^|\\s)ב-?\\d{1,2}(?:\\s|$)`, "i");
const ELSEWHERE = /\s(?:במחשב|ברמקול|ברמקולים|בסלון|בטלוויזיה|במטבח|בספוטיפיי|בספוטיפי|ביוטיוב|on spotify|on youtube|on the computer)(?:\s|$)/i;
// something of his own, or something said before: «ששלחתי לך», «שלי»
const HIS = /(?:^|\s)(?:ש[א-ת]{2,}(?:תי|ת|נו)|שלי|שלנו|שלך|my|our)(?:\s|$)/i;
// heard, but no song
const NOSONG = /(?:^|\s)ה?(?:הודעה|הודעת|הודעות|הקלטה|הקלטת|הקלטות|תשובה|רדיו|פודקאסט|פלייליסט|תזכורת|סרטון|סרט|חדשות|podcast|radio|playlist|message)(?:\s|$)/i;
// said with «ל», but no place on a map
const NOPLACE = /^ה?(?:לקוח|דף|עמוד|כתובת|מסך|הגדרות|קובץ|תיקייה|תיקיה|שיחה|משימה|מקום|יישום|אתר|חבר|חברה|חברים|יעד|settings|page)(?:\s|$)|\sאת\s|\s(?:הבא|הבאה|האחרון|האחרונה|הקודם|הקודמת)$/i;
// words that point at something said before, or at nothing in particular
const VAGUE = /^(?:את\s+)?(?:זה|זאת|אותו|אותה|אותם|משהו.*|כלום|הכל|הכול|שוב|עוד.*|מוזיקה|מוסיקה|שיר|שירים|השיר|(?:ה?שיר\s+)?(?:הזה|האחרון|הקודם|הבא|אחר)|something.*|music|it|that|this)$/i;
const MINE = /^(?:ה?בית(?:י|נו)?|ה?בית\s+של.*|ה?ביתה|הבית שלי|ה?עבודה|ה?משרד|ה?לשכה|אמא.*|אבא.*|סבא.*|סבתא.*|אח(?:י|ותי).*|אשתי.*|בעלי.*|ה?הורים.*|פגישה.*|ה?פגישה.*|ה?אירוע.*|ה?תור.*|ה?חתונה.*|שם|לשם|אליו|אליה|אליהם|פה|כאן|home|work|there|here)$/i;

const PLAY = /^(?:תנגן|נגן|לנגן|ינגן|תנגני|נגני|play)\s+(?:לי\s+|me\s+)?(.+)$/i;
const MISHEARD = /^אינן\s+(?:לי\s+)?((?:שיר(?:ים)?\s+של|את\s+השיר(?:ים)?)\s+.+)$/;     // «תנגן» as the fast model wrote it (2026-12-27); before anything else the word is his
const PUT = /^(?:תשים|שים|לשים|תפעיל|הפעל|להפעיל|תשמיע|השמע|להשמיע)\s+(?:לי\s+)?((?:את\s+)?ה?שיר\s+.+)$/i;     // «תפעיל את האור» is not a song
const GO = /^(?:(?:תנווט|נווט|לנווט|ניווט|navigate)\s+(?:(?:אותי|לי|אותנו|me|us)\s+)?|(?:קח|תיקח|take)\s+(?:אותי|אותנו|me|us)\s+)(?:(?:עם|ב)\s*-?(וויז|ווייז|waze|מפות|גוגל מפות)\s+)?(?:(?:אל|to)\s+|ל(?!י(?:\s|$))-?\s*)(.+)$/i;
const VIA = /\s+(?:עם\s+|ב-?|with\s+)(וויז|ווייז|waze|מפות|גוגל מפות|google maps)$/i;
const OPEN = /^(?:תפתח|תפתחי|יפתח|פתח|לפתוח|open)\s+(?:לי\s+)?(?:את\s+)?(?:ה?יישום\s+|ה?אפליקציי?ת?\s+)?(.+)$/i;
const KEYS = [
  ["pause", /^(?:תעצור|עצור|לעצור|תפסיק|להפסיק|הפסק|תשהה|pause|stop)\s+(?:את\s+)?(?:ה?(?:מוזיקה|מוסיקה|שיר|נגינה|ניגון)|the music)$/i, "המוזיקה נעצרה", "The music is paused"],
  ["resume", /^(?:תמשיך|המשך|להמשיך|resume|continue)\s+(?:(?:לנגן|את)\s+)?(?:את\s+)?(?:ה?(?:מוזיקה|מוסיקה|שיר|נגינה|ניגון)|the music)$/i, "המוזיקה ממשיכה", "The music goes on"],
  ["next", /^(?:(?:תעביר|עבור|תעבור)\s+(?:ל|את\s+ה)?-?שיר(?:\s+הבא)?|ה?שיר\s+הבא|next song)$/i, "השיר הבא", "The next song"],
  ["previous", /^(?:(?:תחזור|חזור)\s+לשיר\s+הקודם|ה?שיר\s+הקודם|previous song)$/i, "השיר הקודם", "The previous song"],
];

const he = (h, e) => ({ he: h, en: e });

// his words with what is said around them taken off, or "" when they are not one plain request
function plainOf(said) {
  if (String(said || "").length > 200) return "";                   // a long one is a story, whatever it opens with
  let t = String(said || "").replace(/[‎‏‪-‮⁦-⁩]/g, "").replace(/["״“”„]/g, "")
    .replace(/\s+/g, " ").trim();
  if (/\?\s*$/.test(t) || /\n/.test(String(said || "").trim())) return "";
  t = t.replace(/^[\s,.!-]+|[\s,.!-]+$/g, "").replace(/^((?:היי |הי |שלום )?עזריה)[,.!]+\s*/i, "$1 ");
  for (let was = ""; was !== t;) { was = t; t = t.replace(HELLO, "").replace(PLEASE, "").trim(); }
  return !t || t.length > 120 || MORE.test(` ${t}`) || LATER.test(t) ? "" : t;
}

// «אל תעצור», «שלא תעצור», «אין צורך»; «אל דיזנגוף» is «to»
const NOT = /(?:^|\s)(?:אל\s+ת[א-ת]+|ש?לא|בלי|אין\s+(?:צורך|טעם|סיבה)|don'?t|do not|not|never|no need)(?=\s|$)/i;
const ONE_WORD = /^(?:עצור|תעצור|תעצרי|סטופ|פאוז|נקסט|הבא|stop|pause|next)$/i;
/** May the bar do by itself what somebody else (instant.mjs) understood in these words? The same lines this file draws for
 *  itself: what is not plain here is not plain because another reader was sure of it. */
export function mayDo(said, { app, act, q = "" }) {
  const t = plainOf(said); if (!t || NOT.test(q ? t.replace(q, " ") : t)) return false;
  if (app === "music" && act === "play") return q.length > 1 && ![VAGUE, HIS, NOSONG].some((re) => re.test(q)) && !ELSEWHERE.test(` ${t}`);
  if (app === "waze" || app === "maps") return q.length > 1 && ![MINE, HIS, NOPLACE, VAGUE].some((re) => re.test(q));
  return app === "music" && !ELSEWHERE.test(` ${t}`) && (/\s/.test(t) || ONE_WORD.test(t));
}

/** @returns {{app: string, act: string, q: string, say: {he: string, en: string}} | null} */
export function actOf(said) {
  const t = plainOf(said); if (!t) return null;

  for (const [act, re, h, e] of KEYS) if (re.test(t)) return { app: "music", act, q: "", say: he(h, e) };

  let m = PLAY.exec(t) || MISHEARD.exec(t) || PUT.exec(t);
  if (m) {
    let q = m[1].replace(/\s+(?:ב-?(?:יוטיוב\s+)?מיוזיק|on yt music)$/i, "").replace(/^את\s+/, "");
    if (VAGUE.test(q) || HIS.test(q) || NOSONG.test(q) || ELSEWHERE.test(` ${q}`)) return null;
    q = q.replace(/^(?:השיר(?:ים)?\s+(?:של\s+)?|שיר(?:ים)?\s+של\s+)/, "").replace(/^the song\s+/i, "").trim();
    if (q.length < 2 || VAGUE.test(q)) return null;
    return { app: "music", act: "play", q, say: he(`מנגן: ${q}`, `Playing: ${q}`) };
  }

  m = GO.exec(t);
  if (m) {
    let q = m[2], by = m[1] || "";
    const via = VIA.exec(q);
    if (via) { by = via[1]; q = q.slice(0, via.index); }
    q = q.trim();
    if (q.length < 2 || MINE.test(q) || HIS.test(q) || NOPLACE.test(q) || VAGUE.test(q)) return null;
    return { app: /מפות|maps/i.test(by) ? "maps" : "waze", act: "go", q, say: he(`מנווט: ${q}`, `Navigating to ${q}`) };
  }

  m = OPEN.exec(t);
  if (m) {
    const app = APPS.find(([, , re]) => re.test(m[1].trim()));
    return app ? { app: app[0], act: "open", q: "", say: he(`${app[1]} נפתח`, "Opened") } : null;
  }
  return null;
}
