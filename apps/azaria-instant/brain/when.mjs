// when.mjs — a time as a person says it → the time a reminder or an event is set for (DGO-4571). Rules, never a model: a
// clock that is guessed wakes him at the wrong hour. What is not plain is null, and he is asked.
//
//   whenOf("מחר בשבע", now) → {at: "2026-12-29T07:00", said: "מחר ב־07:00"}   · in {in: 20} minutes from now: «+20m»
//
// An hour with no part of the day: 1–6 is the afternoon, unless he said morning or night; an hour that has already passed
// today is tomorrow's.
const N = { אחת: 1, אחד: 1, שתיים: 2, שתים: 2, שניים: 2, שתי: 2, שני: 2, שלוש: 3, שלושה: 3, ארבע: 4, ארבעה: 4, חמש: 5, חמישה: 5, שש: 6, שישה: 6, שבע: 7, שבעה: 7, שמונה: 8, תשע: 9, תשעה: 9, עשר: 10, עשרה: 10,
  "אחת עשרה": 11, "שתים עשרה": 12, "שתיים עשרה": 12, "חמש עשרה": 15, עשרים: 20, "עשרים וחמש": 25, שלושים: 30, ארבעים: 40, "ארבעים וחמש": 45, חמישים: 50 };
const NUM = `(\\d{1,3}|${Object.keys(N).sort((a, b) => b.length - a.length).join("|")})`;
const DAYS = { ראשון: 0, שני: 1, שלישי: 2, רביעי: 3, חמישי: 4, שישי: 5, שבת: 6 };
const num = (s) => (/^\d+$/.test(s) ? +s : N[s]);
const two = (n) => String(n).padStart(2, "0");

export function whenOf(text, now = new Date()) {
  const s = ` ${String(text || "").replace(/[\u0591-\u05c7]/g, "").replace(/[-־]/g, " ").replace(/\s+/g, " ").toLowerCase()} `;
  // from now: «בעוד עשרים דקות», «עוד רבע שעה», «בעוד שעה וחצי», «in ten minutes»
  const after = (m) => { const d = new Date(now.getTime() + m * 60000); return { in: m, at: stamp(d), said: m < 60 ? `בעוד ${m} דקות` : m % 60 ? `ב־${clock(d)}` : m === 60 ? "בעוד שעה" : m === 120 ? "בעוד שעתיים" : `בעוד ${m / 60} שעות` }; };
  let m;
  // a day these rules do not know, or a thing that comes again and again: he is asked
  if (/שבוע|חודש|שנה|שנים|\d{1,2}[./]\d{1,2}[./]| \d{1,2}[/]\d{1,2} | \d{1,2}\.\d |(?:^| )(?:ב|ל)?(?:ינואר|פברואר|מרץ|אפריל|מאי|יוני|יולי|אוגוסט|ספטמבר|אוקטובר|נובמבר|דצמבר)(?: |$)| כל (?:יום|בוקר|ערב|לילה|שעה|שבת)|week|month|every |(?:sun|mon|tues|wednes|thurs|fri|satur)day| days? /.test(s)) return null;
  if ((m = new RegExp(`(?:בעוד|עוד) (שעתיים|שעה|${NUM} שעות) ו ?${NUM} (?:דק|$)`).exec(s))) return after((m[1] === "שעה" ? 60 : m[1] === "שעתיים" ? 120 : 60 * num(m[2])) + num(m[3]));
  if ((m = new RegExp(`(?:בעוד|עוד) ${NUM} דק`).exec(s))) return after(num(m[1]));
  if ((m = /(?:בעוד|עוד) (רבע שעה|חצי שעה|שלושת רבעי שעה|שעתיים|שעה)( וחצי| ורבע)? /.exec(s))) return after({ "רבע שעה": 15, "חצי שעה": 30, "שלושת רבעי שעה": 45, שעתיים: 120, שעה: 60 }[m[1]] + (m[2] ? (m[2] === " וחצי" ? 30 : 15) : 0));
  if ((m = new RegExp(`(?:בעוד|עוד) ${NUM} שעות`).exec(s))) return after(60 * num(m[1]));
  if ((m = /in (\d{1,3}|a|an|ten|five|twenty|half an) (minute|min|hour)/.exec(s))) return after((({ a: 1, an: 1, ten: 10, five: 5, twenty: 20, "half an": 0.5 })[m[1]] ?? +m[1]) * (m[2] === "hour" ? 60 : 1));
  // the day
  let day = 0, named = false;
  if ((m = new RegExp(`(?:בעוד|עוד) (יומיים|יום|${NUM} ימים) `).exec(s))) { day = m[1] === "יומיים" ? 2 : m[1] === "יום" ? 1 : num(m[2]); named = true; } else if (/ (?:בעוד|עוד) .*(?:ימים|יום|שעות|שעה|דקות|דקה|שניות) /.test(s)) return null;      // «בעוד כמה ימים»
  else if (/ (?:ב)?מחרתיים /.test(s)) { day = 2; named = true; } else if (/ (?:ל)?מחר | tomorrow /.test(s)) { day = 1; named = true; } else if (/ (?:היום|הערב|הלילה|today|tonight) /.test(s)) named = true;
  else if ((m = / (?:ב)?(?:יום )(ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת) | (?:ב)(שבת|שישי|ראשון|שלישי|רביעי|חמישי) /.exec(s))) { day = (DAYS[m[1] || m[2]] - now.getDay() + 7) % 7; named = true; if (!day) day = -7; }
  // the hour
  const late = / (?:ב)?(?:ערב|הערב|לילה|הלילה|tonight) | pm |אחר הצהריים|אחרי הצהריים|אחה/.test(s), early = / (?:ב|לפנות )?(?:בוקר|morning) | am /.test(s), noon = / (?:ב)?צהריים /.test(s) && !/אח/.test(s);
  let h = -1, min = 0, plain = false;
  if ((m = /(?:^| )(?:ב|ל|at )? ?(\d{1,2})[:.](\d\d) /.exec(s))) { h = +m[1]; min = +m[2]; plain = h > 12 || m[1][0] === "0"; }
  else if ((m = / (\d{1,2}) ?(am|pm) /.exec(s))) { h = +m[1] % 12 + (m[2] === "pm" ? 12 : 0); plain = true; }
  else if ((m = new RegExp(` (רבע|עשרה|עשרים|חמישה) ל${NUM} `).exec(s))) { h = num(m[2]) - 1; min = { רבע: 45, עשרה: 50, עשרים: 40, חמישה: 55 }[m[1]]; if (h < 1) h = 12; }
  else if ((m = new RegExp(` (?:בשעה |ב|ל|at )${NUM}( וחצי| ורבע| ועשרה| ועשרים| וחמישה| ועשר דקות)? `).exec(s)) && num(m[1]) <= 24) { h = num(m[1]); min = { " וחצי": 30, " ורבע": 15, " ועשרה": 10, " ועשר דקות": 10, " ועשרים": 20, " וחמישה": 5 }[m[2]] || 0; plain = h > 12; }
  if (h < 0 && !named && !early && !late && !noon) return null;
  if (h < 0) { if (early) h = 8; else if (noon) h = 12; else if (/הלילה|לילה|tonight/.test(s)) h = 21; else if (late) h = 19; else return null; plain = true; }   // «מחר בבוקר»: a day with no hour and no part of it is not a time
  if (h > 24 || min > 59) return null;
  if (!plain) { if (late && h < 12) h += h === 12 ? 0 : 12; else if (late && h === 12) h = 24; else if (noon && h < 6) h += 12; else if (!early && h >= 1 && h <= 6) h += 12; }
  const at = new Date(now.getFullYear(), now.getMonth(), now.getDate() + Math.max(day, 0), h, min);
  if (day === -7) { if (at <= now) at.setDate(at.getDate() + 7); }
  else if (!named && at <= now) { if (!plain && !early && !late && h < 12 && new Date(at.getTime() + 12 * 3600000) > now) at.setHours(h + 12); else at.setDate(at.getDate() + 1); }
  if (at <= now) return null;                              // «היום בשבע» at nine: he is asked, never guessed
  const days = Math.round((new Date(at.getFullYear(), at.getMonth(), at.getDate()) - new Date(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
  return { at: stamp(at), said: `${["היום", "מחר", "מחרתיים"][days] || `ביום ${Object.keys(DAYS)[at.getDay()]}`} ב־${clock(at)}` };
}
const clock = (d) => `${two(d.getHours())}:${two(d.getMinutes())}`;
const stamp = (d) => `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T${clock(d)}`;
