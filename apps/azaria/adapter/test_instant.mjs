// test_instant.mjs — what of «עזריה ברגע» the phone's bar does by itself (DGO-4571).
import { createInstantAsk } from "./instant.mjs";
import { createHear } from "./hear.mjs";

let bad = 0; const check = (what, ok, saw = "") => { if (!ok) { bad++; console.log("✗", what, JSON.stringify(saw)); } else console.log("ok", what); };
const says = (last, ms = 0) => async (_u, o) => { await new Promise((ok, no) => { const t = setTimeout(ok, ms); o.signal.addEventListener("abort", () => { clearTimeout(t); no(new Error("late")); }); }); return new Response(`{"move":"onit","ms":1}\n${JSON.stringify(last)}\n`); };
const ask = (last, ms, more = {}) => createInstantAsk({ url: "http://i", token: "t", fetch: says(last, ms), ...more });
const say = { he: "x", en: "x" }, use = (body) => ({ app: "phone", method: "POST", path: "/api/use", body });

let a = await ask({ plan: { act: "phone.play", say, call: use({ app: "music", act: "play", q: "עומר אדם" }) } })("שים משהו של עומר אדם");
check("a song is the phone's to play", a && a.app === "music" && a.act === "play" && a.q === "עומר אדם" && a.say.he === "x", a);
check("a message waits for his tap: not the bar's", await ask({ plan: { say, confirm: true, call: { app: "phone", path: "/api/sms/send", body: {} } } })("x") === null);
check("what the model alone decided waits too", await ask({ plan: { say, confirm: true, call: use({ app: "music", act: "next", q: "" }) } })("x") === null);
check("a question back is Azaria's", await ask({ plan: { ask: say } })("x") === null);
check("another app's door is not the phone's", await ask({ plan: { say, call: { app: "search", path: "/api/search" } } })("x") === null);
check("what it passes on goes to Azaria", await ask({ pass: "not-sure", hint: "phone.play" })("x") === null);
check("late is no answer", await ask({ plan: { say, call: use({}) } }, 300, { waitMs: 40 })("x") === null);
check("no such app here: nothing is asked", await createInstantAsk({ url: "", token: "", fetch: () => { throw new Error("asked"); } })("x") === null);
for (const [said, body] of [["אל תעצור את המוזיקה", { app: "music", act: "pause", q: "" }], ["די", { app: "music", act: "pause", q: "" }], ["שלא תעצור את המוזיקה", { app: "music", act: "pause", q: "" }], ["אין צורך לעצור את המוזיקה", { app: "music", act: "pause", q: "" }], ["תנגן שיר ברמקול בסלון", { app: "music", act: "play", q: "בסלון" }], ["תנווט לאמא", { app: "waze", act: "go", q: "אמא" }],
  ["קח אותי לפגישה", { app: "waze", act: "go", q: "פגישה" }], ["תנווט הביתה", { app: "waze", act: "go", q: "הביתה" }], ["שים עומר אדם ותשלח לדני הודעה", { app: "music", act: "play", q: "עומר אדם" }], ["שים עומר אדם מחר בבוקר", { app: "music", act: "play", q: "עומר אדם" }], ["תעלה את הווליום", { app: "volume", act: "up", q: "" }]])
  check(`not the bar's, however sure: ${said}`, await ask({ plan: { say, call: use(body) } })(said) === null);
for (const [said, body] of [["נקסט", { app: "music", act: "next", q: "" }], ["די עם המוזיקה", { app: "music", act: "pause", q: "" }], ["קח אותי לנתבג", { app: "waze", act: "go", q: "נתבג" }], ["בוא ניסע אל תל אביב", { app: "waze", act: "go", q: "תל אביב" }], ["שים לי לא דיברנו עוד על אהבה", { app: "music", act: "play", q: "לא דיברנו עוד על אהבה" }]])
  check(`the bar's: ${said}`, (await ask({ plan: { say, call: use(body) } })(said))?.act === body.act);
const seen = []; const hear = createHear({ url: "http://x", log: () => {}, send() {}, upload() {}, words: {}, every: () => () => {}, instant: async (t) => { seen.push(t); return { app: "music", act: "next", q: "" }; } });
check("the rules answer first, and «ברגע» is not asked", (await hear.meant("תנגן את הנני של זושא"))?.act === "play" && seen.length === 0, seen);
check("what they do not know is asked of it", (await hear.meant("בוא נתקדם לשיר אחר"))?.act === "next" && seen.length === 1, seen);
console.log(bad ? `${bad} wrong` : "all right"); process.exit(bad ? 1 : 0);
