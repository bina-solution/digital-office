"use strict";
// The screen of «מוזיקה»: a few presses become the English description the model was trained on; a person reads and presses
// Hebrew only. A phone shows one half at a time, a wide screen both. Paths are relative: the console serves it under /a/.
const PICK = {
  use: ["לאיזה סרטון", [["עסקי", "for a short business video"], ["מוצר", "for a product showcase"], ["אירוע", "for a celebration event film"], ["הדרכה", "background for a tutorial, unobtrusive"]]],
  mood: ["אווירה", [["אופטימי", "warm, upbeat, optimistic", 104], ["רגוע", "calm, gentle, relaxed", 78], ["אנרגטי", "energetic, driving, exciting", 126], ["רציני", "serious, cinematic, confident", 90]]],
  inst: ["כלים", [["גיטרה", "clean electric guitar, soft drums, light bass"], ["פסנתר", "piano, soft strings, light percussion"], ["אלקטרוני", "modern synthesizers, electronic beat, deep bass"], ["תזמורת", "orchestral strings, brass, timpani"]]],
  flow: ["איך זה מתקדם", [["אחיד", "steady groove throughout"], ["מתחיל בשקט ומתגבר", "starts quietly and gradually builds up"]]],
  len: ["אורך", [["15 שניות", 15], ["20 שניות", 20], ["30 שניות", 30], ["60 שניות", 60]]]};
const S = {tab: "new", use: 0, mood: 0, inst: 0, flow: 0, len: 1, jobs: [], bad: "", playing: "", lost: false};
const $ = id => document.getElementById(id);
const esc = t => String(t).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
const wide = matchMedia("(min-width:1000px)"), player = $("player");
const PLAY = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5l12 7-12 7z"/></svg>';
const STOP = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>';
const live = j => j.status === "waiting" || j.status === "making";
const chosen = k => PICK[k][1][S[k]];

async function get(url, doc) {
  const r = await fetch(url, doc && {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(doc)}).catch(() => null);
  if (r && r.ok) return r.json();
  throw new Error(r && r.status === 429 ? "כבר ממתינים בתור שמונה קטעים. אפשר לנסות שוב כשאחד מהם יסתיים."
    : r && r.status === 503 ? "המחשב עמוס כרגע ואין מספיק זיכרון פנוי. אפשר לנסות שוב בעוד כמה דקות." : "היישום לא ענה כרגע. אפשר לנסות שוב בעוד רגע.");
}
const form = () => Object.entries(PICK).map(([k, [title, all]]) => `<div class="opt" role="group" aria-label="${title}"><h2>${title}</h2><div class="chips">${all.map((o, i) =>
  `<button data-k="${k}" data-i="${i}" aria-pressed="${S[k] === i}">${o[0]}</button>`).join("")}</div></div>`).join("")
  + `${S.bad ? `<p class="say" role="alert">${esc(S.bad)}</p>` : ""}<button class="btn" data-make>ליצור קטע</button>
  <p class="muted sm">הקטע מקורי ובלי שירה, ונוצר על המחשב שלכם תוך ${guess()}. לפעמים הוא מסתיים לפני האורך שנבחר. מותר להשתמש בו גם בסרטון שמתפרסם.</p>`;
const mins = s => s < 90 ? "כדקה" : `כ־${Math.round(s / 60)} דקות`;
// how long it will take, by the last piece made here; before the first one, an estimate (AGENT.md)
const guess = () => { const j = S.jobs.find(x => x.status === "done"); return mins((j ? j.made_seconds / j.seconds : 45) * chosen("len")[1]); };
const about = j => j.status === "waiting" ? "ממתין בתור" : j.status === "making" ? "נוצר עכשיו. אפשר לצאת, הקטע יישמר" : j.status === "failed" ? "לא הצליח. אפשר ליצור שוב"
  : `נוצר תוך ${mins(j.made_seconds)}`;
const card = j => `<div class="p">${j.status === "done"
    ? `<button class="go" data-play="${j.id}" aria-label="${S.playing === j.id ? "לעצור" : "להשמיע"}: ${esc(j.title)}">${S.playing === j.id ? STOP : PLAY}</button>` : `<span class="go off">${PLAY}</span>`}
  <span><b>${esc(j.title || "קטע")}</b><span class="muted sm">${Math.round(j.length || j.seconds)} שניות · ${about(j)}</span></span>
  ${j.status === "done" ? `<a class="x" href="jobs/${j.id}/audio" download="music-${j.id}.wav">לשמור</a>` : live(j) ? `<button class="x" data-stop="${j.id}">לעצור</button>` : "<span></span>"}
  ${j.status === "making" ? `<span class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${j.percent}" aria-label="התקדמות"><i style="width:${j.percent}%"></i></span>` : ""}</div>`;
const list = () => { const all = S.jobs.filter(j => j.status !== "cancelled");
  return `<h2>הקטעים שלי</h2>${S.lost ? '<p class="say" role="alert">היישום לא ענה כרגע. הרשימה תתעדכן כשיחזור.</p>' : ""}${all.map(card).join("") || '<p class="muted">כאן יופיעו הקטעים שתיצרו.</p>'}`; };
let was = [];
function draw() {
  const at = document.activeElement && {...document.activeElement.dataset};
  for (const b of document.querySelectorAll("[data-tab]")) b.setAttribute("aria-pressed", b.dataset.tab === S.tab);
  $("new").hidden = !wide.matches && S.tab !== "new"; $("mine").hidden = !wide.matches && S.tab !== "mine";
  const now = [form(), list()];
  if (now[0] === was[0] && now[1] === was[1]) return;
  was = now;
  [$("new").innerHTML, $("mine").innerHTML] = now;
  // the parts were written anew: the key a keyboard stands on is given back
  const keys = at ? Object.entries(at) : [];
  if (keys.length) { const b = [...document.querySelectorAll("button")].find(x => keys.every(([k, v]) => x.dataset[k] === v)); if (b) b.focus({preventScroll: true}); }
}
let timer;
async function look() {
  clearTimeout(timer);
  try { S.jobs = (await get("jobs")).jobs; S.lost = false; } catch (e) { S.lost = true; }
  draw();
  timer = setTimeout(look, S.lost || S.jobs.some(live) ? 3000 : 20000);
}
async function make() {
  S.bad = "";
  const mood = chosen("mood"), title = ["use", "mood", "inst"].map(k => chosen(k)[0]).join(" · ");
  const caption = `Instrumental background music ${chosen("use")[1]}. ${mood[1]}. ${chosen("inst")[1]}. ${chosen("flow")[1]}. Clean modern production.`;
  try { await get("make", {caption, title, seconds: chosen("len")[1], bpm: mood[2]}); S.tab = "mine"; scrollTo(0, 0); }
  catch (e) { S.bad = e.message; }
  await look();
}
function play(id) {
  if (S.playing === id) player.pause();
  else { player.src = `jobs/${id}/audio`; S.playing = id; player.play().catch(() => { if (S.playing === id) { S.playing = ""; draw(); } }); }
}
for (const e of ["pause", "ended", "error"]) player.addEventListener(e, () => { if (e !== "pause" || player.paused) S.playing = ""; draw(); });
document.addEventListener("click", async e => {
  const b = e.target.closest("button"); if (!b) return;
  const d = b.dataset;
  if (d.k) S[d.k] = +d.i;
  else if (d.tab) S.tab = d.tab;
  else if (d.play) play(d.play);
  else if ("make" in d) { b.disabled = true; was = []; return make(); }
  else if (d.stop) { b.disabled = true; was = []; await get(`cancel?id=${d.stop}`, {}).catch(() => 0); return look(); }
  draw();
});
wide.addEventListener("change", draw);
document.addEventListener("visibilitychange", () => { if (!document.hidden) look(); });
draw(); look();
