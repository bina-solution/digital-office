// test_instant.mjs — «עזריה ברגע»: what one sentence becomes, and what is never done without him (DGO-4571).
//   node test_instant.mjs
import { createInstant } from "../brain/instant.mjs";
import { actOfLetter, grammarOf, promptOf } from "../brain/prompt.mjs";
import { wordsOf } from "../brain/read.mjs";
import { KEYS, readOperative } from "../brain/find.mjs";

let bad = 0; const check = (what, ok, saw = "") => { if (!ok) { bad++; console.log("✗", what, saw); } else console.log("ok", what); };
const now = () => new Date(2026, 11, 28, 16, 30);
const reads = (act, sure, got = {}, next = []) => ({ read: (_t, as) => ({ act: as || act, sure, in: got, next }) });
const run = async (reader, said, more = {}) => { const seen = []; const last = await createInstant({ reader, now, ...more }).ask(said, (e) => seen.push(e)); return { last, seen }; };

{ const { last, seen } = await run(reads("phone.play", 0.95, { song: "הנני" }), "תשמיע לי את הנני");
  check("a song is asked of the phone, with nothing to confirm", last.plan?.call.path === "/api/use" && last.plan.call.body.q === "הנני" && !last.plan.confirm, JSON.stringify(last));
  check("he moves before anything else is known", seen[0].move === "onit" && seen.length === 2, JSON.stringify(seen)); }
{ const { last } = await run(reads("phone.sms", 0.99, { to: "אמא", text: "אני מאחר" }), "תגיד לאמא שאני מאחר");
  check("a message is never sent without his tap, however sure", last.plan?.confirm === true && last.plan.who === "אמא", JSON.stringify(last)); }
{ const text = async (said, got) => (await run(reads("phone.sms", 0.9, got), said)).last.plan?.call?.body.text;
  check("what he wants said is never cut in its middle", await text("תכתבי לנועם סמס איפה אתה יא אפס", { to: "נועם", text: "איפה" }) === "איפה אתה יא אפס");
  check("…a please at its end is Azaria's", await text("תכתוב לדני אני בדרך הביתה בבקשה", { to: "דני", text: "אני בדרך" }) === "אני בדרך הביתה");
  check("…and it ends where another part begins", await text("תכתוב אני בדרך לדני", { to: "דני", text: "אני בדרך" }) === "אני בדרך"); }
{ const { last } = await run(reads("phone.sms", 0.9, { to: "אמא" }), "תשלח הודעה לאמא"); check("a message with no words is asked for", !!last.plan?.ask && !last.plan.call, JSON.stringify(last)); }
{ const { last } = await run(reads("phone.call", 0.9, { to: "054-7654321" }), "תתקשר ל054-7654321"); check("a number is not looked up", last.plan?.confirm && !last.plan.who, JSON.stringify(last)); }
{ const { last } = await run(reads("phone.remind", 0.9, { when: "מחר בשבע", text: "לקנות חלב" }), "תזכיר לי מחר בשבע לקנות חלב"); check("a reminder's time is read by rule", last.plan?.call.body.at === "2026-12-29T07:00", JSON.stringify(last)); }
{ const { last } = await run(reads("phone.remind", 0.9, { text: "לקנות חלב" }), "תזכיר לי לקנות חלב"); check("a reminder with no time is asked for, never guessed", !!last.plan?.ask && !last.plan.call, JSON.stringify(last)); }
{ const p = async (act, said, got = {}) => (await run(reads(act, 0.99, got), said)).last.plan;
  check("«don't» is never done", !(await p("music.pause", "אל תעצור את המוזיקה")) && !(await p("phone.call", "אל תנתק")) && !(await p("music.next", "don't skip this song")));
  check("…«אל» before a name is «to»", (await p("phone.call", "תתקשר אל נועם", { to: "נועם" }))?.confirm === true && !!(await p("phone.navigate", "קח אותי אל תל אביב", { to: "תל אביב" }))?.call);
  check("…and a «no» inside his own words is his", (await p("phone.sms", "תגיד לדני שאני לא בא היום", { to: "דני", text: "אני לא בא היום" }))?.confirm === true && !!(await p("phone.play", "שים לא דיברנו עוד על אהבה", { song: "לא דיברנו עוד על אהבה" })));
  check("…«do not let me forget» is a reminder", !!(await p("phone.remind", "אל תתן לי לשכוח מחר בשמונה לקנות חלב", { when: "מחר בשמונה", text: "לקנות חלב" }))?.call); }
// the reader was sure, and nobody had asked: sentences people say to Azaria that stopped the music on 2026-12-28 (DGO-4571)
{ const p = async (act, said, got = {}) => (await run(reads(act, 0.99, got), said)).last.plan, none = async (act, all, got) => { const did = []; for (const t of all) if (await p(act, t, got && got(t))) did.push(t); return did.join(" · "); };
  let did = await none("music.pause", ["תעצרי את התשלום דחוף", "תעצור שנייה, אני חוזר אליך", "עזריה תעצור את השליחה מהר", "צריך קצת שקט", "די להיום", "תעצור", "תפסיק את השירות הזה", "stop it"]); check("«stop» with no word of music is Azaria's", !did, did);
  did = await none("music.next", ["תעביר לי את זה", "זה תקוע", "קדימה קדימה", "I can't figure this out"]); check("…and so is «go on»", !did, did);
  did = await none("phone.play", ["קיבלתי את העבודה!", "hi I'm Dana", "שים לב לחשבונית", "Order some more"], (t) => ({ song: t.split(" ").pop() })); check("…and what names no song", !did, did);
  did = await none("phone.navigate", ["כמה זמן נסיעה לחיפה", "תחזית לסופש באילת", "reset my phone to factory settings", "קח איתי נשימה עמוקה"], (t) => ({ to: t.split(" ").pop() })); check("…and a question about the way", !did, did);
  check("…and a name cut out of its middle", !(await p("phone.navigate", "איך מגיעים למשרד של רואה החשבון", { to: "החשבון" })) && !(await p("phone.play", "can u put on some music for the shop", { song: "shop" })) && !!(await p("phone.navigate", "איך מגיעים למשרד של רואה החשבון", { to: "משרד של רואה החשבון" })));
  did = await none("music.pause", ["turn up the music", "תגביר את המוזיקה", "תנמיך קצת את השיר"]); check("…and louder is not «stop»", !did, did);
  did = await none("music.pause", ["למה המוזיקה נעצרה", "המוזיקה נעצרה באמצע", "תעצור את המוזיקה בסרטון"]) + await none("music.previous", ["השיר הקודם היה יותר טוב"]) + await none("music.resume", ["תמשיך עם השיר שכתבת לי"]) + await none("music.next", ["השיר הבא באלבום הוא הכי יפה"]); check("…and talk about music orders nothing", !did, did);
  did = await none("phone.play", ["בא לי לשמוע ממך עדכון"], () => ({ song: "ממך עדכון" })) + await none("phone.play", ["put on hold the payment"], () => ({ song: "hold the payment" })); check("…nor does wanting to hear him", !did, did);
  const does = async (act, said, got) => !!(await p(act, said, got))?.call; const all = [["music.pause", "די עם השיר הזה"], ["music.next", "תעבירי לשיר אחר"], ["music.pause", "תכבו את המוזיקה"], ["music.pause", "תעצרי רגע את המוזיקה יש לקוח"], ["music.next", "יאללה תעביר השיר הזה חופר"], ["music.resume", "טוב סיימתי לדבר תחזיר את השיר"], ["phone.play", "שים לי משהו של עידן רייכל", { song: "עידן רייכל" }], ["phone.play", "בא לי לשמוע חנן בן ארי", { song: "חנן בן ארי" }], ["phone.play", "put on Flowers", { song: "Flowers" }],
    ["phone.navigate", "תביאי אותי לתחנה המרכזית", { to: "תחנה המרכזית" }], ["phone.navigate", "איך מגיעים להרצל 40", { to: "הרצל 40" }], ["phone.navigate", "וויז לאשדוד", { to: "אשדוד" }]]; const lost = []; for (const x of all) if (!(await does(...x))) lost.push(x[1]); check("…and what is said in so many words is done", !lost.length, lost.join(" · ")); }
{ const { last } = await run(reads("none", 0.95), "מה דעתך על המצב"); check("what is no act goes on to Azaria", last.pass === "not-an-act"); }
{ const { last } = await run(reads("loans.summary", 0.95), "מה מצב ההלוואות"); check("an act with no door here goes on, with its operative named", last.pass === "no-door" && last.hint === "loans.summary"); }
{ const { last } = await run(reads("phone.play", 0.4, { song: "x" }), "נקסט"); check("not sure and no model: nothing is done", last.pass === "not-sure"); }
{ const words = { cards: [...KEYS, { id: "phone.play", he: "ניגון", inputs: { song: "" } }], find: () => [KEYS[2]] };
  const model = (act, warm = true) => ({ warm: () => warm, ask: async (_s, cards) => { model.cards = cards.map((c) => c.id); return act; } });
  let r = await run(reads("phone.play", 0.4, {}, ["none"]), "נקסט", { words, model: model("music.next") });
  check("not sure: the model chooses among the near ones", r.last.plan?.act === "music.next" && model.cards.join() === "phone.play,music.next", JSON.stringify(r.last));
  check("what the model alone decided waits for his tap", r.last.plan?.confirm === true);
  r = await run(reads("phone.play", 0.4, {}), "נקסט", { words, model: model("music.next", false) }); check("a model that is not lit is not waited for", r.last.pass === "not-sure");
  r = await run(reads("phone.play", 0.4, {}), "נקסט", { words, model: { warm: () => true, ask: async () => { throw new Error("gone"); } } }); check("a model that fails costs him nothing", r.last.pass === "not-sure"); }
{ const { last } = await run(reads("phone.play", 0.99, { song: "x" }), "א".repeat(300)); check("a paragraph is never one plain act", last.pass === "long"); }
{ const cards = KEYS.slice(0, 2); check("a letter is an act, and the last one is none", actOfLetter(" B", cards) === "music.resume" && actOfLetter("C", cards) === "none" && actOfLetter("?", cards) === "" && grammarOf(cards).includes("[A-C]") && promptOf("הי", cards).includes("C. none")); }
check("a phone number, an hour and an item are words of their own", wordsOf("DGO-12 ב18:30 ל054-7654321").map((w) => w.x).join(" ") === "<item> ב <hour> ל <phone>", wordsOf("DGO-12 ב18:30 ל054-7654321").map((w) => w.x).join(" "));
{ const c = readOperative('---\nid: a.b\ntitle: T\ntitle_he: ט\nwhen:\n  - "אחת"\n  - שתיים\ninputs: {q: "the word, as said", n: "how many"}\nacts: true\n---\nsteps'); check("an operative's card", c.when.join() === "אחת,שתיים" && Object.keys(c.inputs).join() === "q,n" && c.acts, JSON.stringify(c)); }
console.log(bad ? `${bad} wrong` : "all right"); process.exit(bad ? 1 : 0);
