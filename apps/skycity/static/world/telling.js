/* telling.js — what is told only to one who asks: the card of a guest, once he is touched, and what Azaria shows and says when he
   takes somebody round. Brought at the first of the two, so the first screen does not wait for words nobody has asked for yet. */
const $ = (id) => document.getElementById(id);

export function telling({ T, N, ACT, GATE, people, visitors, spot, aisle, board, where, called, from, ago, world }) {
  // what he did, in words: read a page, knocked and was refused, or took a file (guests.py `did`)
  const asked = (p) => { const at = p.door ? (GATE[p.door] || GATE.edge)[0] + (p.path && p.path !== "/" ? (p.door === "signin" ? T(", בדרך ל", ", on the way to ") : " ") + "\u2066" + p.path + "\u2069" : "") : where(p); return p.did === "knock" ? T("דפק: ", "Knocked: ") + at : p.did === "file" ? T("לקח קובץ: ", "Took a file: ") + at : T("קורא: ", "Reading: ") + at; };
  function visitor(g) {
    $("talk").hidden = true;
    const st = $("card-state"); st.textContent = g.robot ? T("רובוט", "Robot") : T("אדם", "Person"); st.dataset.act = g.robot ? "read" : "write"; $("card-name").textContent = [called(g), from(g)].filter(Boolean).join(" · "); $("card-now").textContent = [{ phone: T("בטלפון", "On a phone"), tablet: T("בטאבלט", "On a tablet"), computer: T("במחשב", "On a computer"), server: T("שרת, בלי מסך", "A machine with no screen") }[g.on], (g.app ? asked({ ...g.pages[0], site: board(g).name }) : asked(g.pages[0])) + " (" + ago(g.pages[0].ago) + ")"].filter(Boolean).join(" · ");
    $("card-said").textContent = g.pages.length > 1 ? T("וגם: ", "And: ") + g.pages.slice(1, 5).map(asked).join(" · ") : ""; $("card-facts").textContent = [g.ip && T("כתובת ", "Address ") + "\u2066" + g.ip + "\u2069", g.org, !g.sure && T("אדם או רובוט: זו הערכה, לפי הכתובת ומה שנפתח.", "Person or robot is a judgement, by the address and what was opened.")].filter(Boolean).join(" · "); $("card-open").hidden = $("card-tour").hidden = true;
  }
  // where he stops on the way round, and what he says there: each is asked when he comes to it, so it is what is true then
  const longest = () => [...people.values()].filter((a) => a.home).sort((a, b) => (b.s.held || 0) - (a.s.held || 0))[0], total = () => N(world().working.length + world().more);
  const stops = [
    { to: () => [-9.4, 13.2], say: () => T(`זה חלל העבודה. ${total()} שיחות עובדות ברגע זה, וכל אחת יושבת ליד השולחן שלה.`, `This is the workspace. ${total()} conversations work right now, each at its own desk.`) },
    { to: () => { const a = longest(); return a ? aisle(a.desk) : [-1.6, 15.7]; }, say: () => { const a = longest(); return a ? T(`השולחן הכי עמוס: ${a.s.title || "שיחה מהקבוצה"}. עכשיו: ${a.s.now || ACT[a.s.act]}.`, `The fullest desk: ${a.s.title || "a conversation of the group"}. Now: ${a.s.now || ACT[a.s.act]}.`) : T("כרגע אין מי שעובד.", "Nobody works right now."); } },
    { to: () => [-17.6, 11.2], say: () => { const n = world().working.filter((s) => s.kind === "group").length; return T(`כאן אני בקבוצה: ${n ? N(n) + " יושבים סביב השולחן" : "השולחן פנוי כרגע"}.`, `Here I am in the group: ${n ? N(n) + " sit round the table" : "the table is free now"}.`); } },
    { to: () => spot("t2"), say: () => { const { people: p, robots: r } = visitors(), n = p + r; return T(n ? `וכאן האורחים: מי שנמצא עכשיו באתרים וביישומים. ${N(p)} אנשים, ${N(r)} רובוטים. השלט ליד כל אחד הוא המקום שהוא נמצא בו.` : "וכאן יושבים האורחים: מי שנמצא באתרים שלנו. כרגע אין אף אחד.", n ? `And the guests: whoever is on the sites and apps now. ${N(p)} people, ${N(r)} robots. The sign beside each is where they are.` : "And here the guests sit: whoever is on our sites. Nobody right now."); } },
    { to: () => spot("d1i"), say: () => T(`וזה חלל המנוחה: ${N(world().resting)} שיחות שהסתיימו. נגיעה באחת אומרת מה היא הייתה.`, `And this is the rest hall: ${N(world().resting)} conversations that ended. Touch one to see what it was.`) }
  ];
  return { visitor, stops };
}
