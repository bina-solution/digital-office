#!/usr/bin/env python3
"""The article «תשתית בינה מלאכותית בעברית מא׳ עד ת׳» (DGO-3856), approved by the owner on 2026-12-29 (msg 9322).

It wears the frame of a live page (israeli-ai-companies.html: head, style, header, footer) with its own words.
  python3 gen.py           → ../site/hebrew-ai-infrastructure.html, the page the site serves
  python3 gen.py --alone F → one file that opens anywhere (fonts inside, links to the live site)
Every number is from its source in «מקורות», or measured here: apps/hear/asr/catalog.json, apps/voice/AGENT.md,
apps/digital-assets/content/leaderboard/published.json."""
import base64
import html
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
SITE = HERE.parent / "site"
BASE = (SITE / "israeli-ai-companies.html").read_text()
URL = "https://www.digital-office.co.il/hebrew-ai-infrastructure.html"
TITLE = "תשתית בינה מלאכותית בעברית, מא׳ עד ת׳"
DESC = ("מה צריך כדי לבנות מערכת בינה מלאכותית שעובדת בעברית: מודל שפה, תמלול, דיבור, קריאת מסמכים, חיפוש, סוכנים "
        "ופרטיות. מה פתוח, מה הרישיון, ומה הראו המדידות.")

FAQ = [
    ("מהו מודל התמלול הפתוח המדויק ביותר בעברית?",
     "לפי הלוח של ivrit.ai, המודל whisper-large-v3 שלהם: 5.1% מילים שגויות בפודקאסט ו-7.2% בהודעות קוליות. גרסת turbo "
     "קרובה מאוד (5.3% ו-7.1%) וקטנה בחצי. שניהם ברישיון Apache-2.0."),
    ("אפשר להריץ בינה מלאכותית בעברית בלי ענן?",
     "כן. תמלול ודיבור בעברית הרצנו על מעבד רגיל, בלי כרטיס מסך. מודל שפה גדול דורש כרטיס מסך חזק או שרת, "
     "ולכן רבים משלבים: שמע ומסמכים נשארים אצלם, ומודל השפה בענן."),
    ("איזה מודל שפה פתוח מתאים לעברית?",
     "DictaLM 3.0 אומן בעיקר על עברית והוביל את המודלים הפתוחים בטריוויה ישראלית. בממוצע שש המשימות של הלוח העברי, "
     "Mistral Large, ‏Gemma 4 31B ו-Jamba Large היו מעט מעליו. הלוח הועבר לארכיון במאי 2026, ולכן כדאי לבדוק על הטקסטים שלכם."),
    ("אפשר לסמוך על קריאה אוטומטית של כתב יד בעברית?",
     "עוד לא לבד. במדידה של ivrit.ai גם המודלים הטובים טעו בערך ב-35%–40% מהתווים. בטופס בכתב יד, אדם צריך לאשר."),
]

LETTERS = [
    ("א", "אחזור", "מציאת הקטעים הנכונים במסמכים שלכם לפני שהמודל עונה. בלעדיו הוא עונה מהזיכרון."),
    ("ב", "בדיקות", "עשרים דוגמאות אמיתיות שלכם, עם התשובה הנכונה, שוות יותר מכל לוח תוצאות."),
    ("ג", "גודל המודל", "מספר הפרמטרים. קובע כמה זיכרון צריך, ולא תמיד כמה המודל טוב בעברית."),
    ("ד", "דיבור", "הפיכת טקסט לקול. בעברית הקושי הוא התנועות, שלא כתובות."),
    ("ה", "הזיה", "תשובה בטוחה ולא נכונה. מצמצמים אותה כשדורשים מקור לכל טענה."),
    ("ו", "וקטורים", "ייצוג של משפט במספרים, כדי שחיפוש ימצא לפי משמעות ולא רק לפי מילה."),
    ("ז", "זמן אמת", "תמלול שמופיע תוך כדי דיבור. דורש מודל זורם, ובדרך כלל קטן יותר."),
    ("ח", "חומרה", "מעבד מספיק לתמלול ולדיבור. מודל שפה גדול צריך כרטיס מסך."),
    ("ט", "טוקנים", "החתיכות שהמודל קורא, ושלפיהן משלמים. כדאי למדוד כמה טוקנים עולה טקסט עברי שלכם."),
    ("י", "ימין לשמאל", "שורה שמערבת עברית, אנגלית ומספרים מתהפכת אם המסך לא מפריד ביניהם."),
    ("כ", "כתב יד", "עדיין החוליה החלשה: גם מודל טוב טועה ביותר משליש מהתווים."),
    ("ל", "לוח תוצאות", "השוואה פומבית בין מודלים. בודקים מתי עודכן, ומי לא נמדד בו."),
    ("מ", "מודל שפה", "המנוע שמבין וכותב. אפשר להחליף אותו אם בניתם את השאר נכון."),
    ("נ", "ניקוד", "מה שהמחשב צריך להשלים לבד כדי לומר «סֵפֶר» ולא «סָפַר»."),
    ("ס", "סוכן", "מודל שמותר לו לבצע פעולות: לפתוח משימה, לשלוח מייל, לרשום הוצאה."),
    ("ע", "ענן", "המודלים החזקים ביותר, והנתונים יוצאים החוצה. מחליטים לכל סוג מידע בנפרד."),
    ("פ", "פרטיות", "מה נשמר, איפה, ולכמה זמן. ההקלטה עצמה היא מידע אישי."),
    ("צ", "ציטוט", "כל תשובה מצביעה על המסמך שממנו היא באה, ואפשר לפתוח אותו."),
    ("ק", "קריאת מסמכים", "מתמונה או מ-PDF לשדות: ספק, תאריך, סכום, מספר הקצאה."),
    ("ר", "רישיון", "«פתוח» לא תמיד אומר מותר לעסק. קוראים אותו לפני שבונים."),
    ("ש", "שיעור שגיאה", "כמה מילים מתוך מאה יצאו שגויות בתמלול (WER). נמוך יותר טוב יותר."),
    ("ת", "תמלול", "הפיכת דיבור לטקסט. היום זה התחום הבשל ביותר בקוד פתוח בעברית."),
]


def table(head, rows):
    h = "".join(f"<th>{c}</th>" for c in head)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="scroll"><table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>'


def a(url, text):
    return f'<a href="{url}" rel="noopener">{text}</a>'


BODY = f"""
<section><div class="wrap narrow prose">
  <p style="color:var(--muted);font-size:.9rem"><a href="/">הלשכה הדיגיטלית</a> › {TITLE}</p>
  <div class="sec-head"><div class="kicker">מדריך · דצמבר 2026</div>
  <h1 style="font-size:clamp(1.8rem,3.4vw,2.4rem)">{TITLE}</h1>
  <p>רוב הכלים נבנו לאנגלית, ובעברית הם נשברים במקומות אחרים: תנועות שלא כתובות, מילים עם תחיליות, שורות שמתהפכות.
  כאן כל השכבות שצריך כדי לבנות מערכת שעובדת בעברית, מה פתוח בכל אחת, ומה הראו המדידות. חלק מהמספרים פורסמו וחלק
  מדדנו בעצמנו, וליד כל טבלת מדידות כתוב מאיפה הם.</p></div>

  <h2>במשפט אחד לכל שכבה</h2>
  {table(["השכבה", "מה המצב בעברית", "הבחירה הפתוחה"], [
      ["תמלול", "בשל. רץ על מעבד רגיל, המדויק לא בזמן אמת", "Whisper של ivrit.ai"],
      ["דיבור", "טוב. השירותים בתשלום מובילים", "BlueTTS"],
      ["מודל שפה", "הענן חזק יותר להתרשמותנו, הפתוח מתקדם", "DictaLM 3.0, ‏Gemma 4"],
      ["מסמך מודפס", "שימושי, עם בדיקה של הסכומים. אין מדידה פומבית", "Tesseract"],
      ["כתב יד", "עוד לא אמין", "אין. אדם מאשר"],
      ["חיפוש במסמכים", "עובד, אין מדידה פומבית רחבה", "multilingual-e5, ‏NeoDictaBERT"],
  ])}

  <h2>1. תמלול: מדיבור לטקסט</h2>
  <p>כאן קוד פתוח ישראלי עומד ליד השירותים המסחריים. ארגון ivrit.ai כיוונן את Whisper לעברית, וכמעט חתך בחצי את
  השגיאות של המודל המקורי.</p>
  {table(["מודל", "גודל", "פודקאסט", "הודעות קוליות", "רישיון"], [
      ["ivrit.ai large-v3", "3.1GB", "5.1%", "7.2%", "Apache-2.0"],
      ["ivrit.ai turbo", "1.6GB", "5.3%", "7.1%", "Apache-2.0"],
      ["ivrit.ai Zipformer, זורם", "72MB", "5.3%", "8.8%", "CC-BY-4.0"],
      ["Whisper turbo המקורי", "1.6GB", "8.4%", "12.8%", "MIT"],
      ["Whisper large-v3 המקורי", "3.1GB", "9.8%", "13.2%", "MIT"],
      ["Soniox, שירות ענן", "—", "4.8%", "9.0%", "מסחרי"],
  ])}
  <p class="src">אחוז המילים השגויות, נמוך יותר טוב יותר. המקור: הלוח של ivrit.ai.</p>
  <p><b>מה מדדנו אצלנו:</b> על מחשב נייד מ-2015, בליבה אחת, מודל turbo צריך בערך פי ארבעה מאורך ההקלטה. ה-Zipformer
  הקטן מהיר שם פי 3.4 מההקלטה עצמה: דקה של דיבור מוכנה בכ-18 שניות. לכן מי שמחכה למילים שלו מקבל את הקטן, ופגישה מוקלטת הולכת לגדול.</p>
  <p><b>איפה זה נשבר:</b> במשפטים מוויקיפדיה (המבחן FLEURS), מלאים בשמות ובמונחים, מודלי ivrit.ai טועים
  ב-17%–23% מהמילים, ו-Whisper המקורי ב-26%–29%. אם התחום שלכם מלא
  מונחים, תנו למנוע רשימה של השמות הצפויים.</p>

  <h2>2. דיבור: מטקסט לקול</h2>
  <p>בעברית כותבים בלי ניקוד, אז לפני שמדברים צריך לנחש את התנועות. זו עבודה של רכיב נפרד, והוא שקובע אם הקול
  נשמע ישראלי או מוזר.</p>
  <ul>
    <li><b>בתשלום:</b> בזירת ההצבעה העיוורת של ivrit.ai הובילו Gemini 3.1 Flash TTS, ‏Deepdub ו-ElevenLabs v3. היו רק
    כ-200 הצבעות לכל אחד מהשלושה, ולכן הפערים בצמרת קטנים.</li>
    <li><b>פתוח:</b> Blue V2 היה המודל הפתוח היחיד בזירה, במקום התשיעי, מעל המודלים של OpenAI שנמדדו שם.</li>
    <li><b>מה מדדנו:</b> הרצנו את BlueTTS 2.5, גרסה חדשה יותר שלא דורגה בזירה, על מעבד בלבד. משפט קצר מוכן ב-0.6–0.7 שניות. נתנו למנוע התמלול להקשיב
    ל-97 מילים שהוא אמר, ושלוש מהן נשמעו לא נכון.</li>
  </ul>
  <p><b>לפני שמשכפלים קול של אדם:</b> צריך הסכמה שלו בכתב. ובודקים גם על מה הקול אומן: הקוד של
  BlueTTS הוא ברישיון MIT, אבל את תנאי הקולות שלו צריך לברר בנפרד, וחלק מהקולות הפתוחים בעברית
  נבנו מהקלטות שמותרות לשימוש לא מסחרי בלבד.</p>

  <h2>3. מודל השפה</h2>
  <p>להתרשמותנו, מודלי הענן הגדולים כותבים ומבינים עברית היטב, אבל לא מצאנו להם מדידה פומבית בעברית. מודל פתוח בוחרים כשהמידע לא יכול לצאת, או כשצריך לדעת שהמודל לא
  יוחלף מתחת לידיים.</p>
  {table(["מודל שאפשר להוריד", "ממוצע שש משימות", "רישיון"], [
      ["Mistral Large 2407", "75.7", "למחקר בלבד, לא לעסק"],
      ["Gemma 4 31B", "74.3", "Apache-2.0"],
      ["Jamba Large 1.6", "73.4", "רישיון של AI21, לקרוא לפני שימוש"],
      ["DictaLM 3.0 24B", "72.5", "Apache-2.0"],
      ["Gemma 4 E4B", "60.7", "Apache-2.0"],
      ["DictaLM 3.0 1.7B", "51.5", "Apache-2.0"],
  ])}
  <p class="src">גבוה יותר טוב יותר. מבחר מהלוח, לא כולו. המקור: הלוח העברי של דיקטה ומפא״ת, שהועבר לארכיון ב-15 במאי 2026.
  GPT, ‏Claude ו-Gemini לא נמדדו בו.</p>
  <p>DictaLM 3.0 אומן בעיקר על עברית, ובשאלות על ישראל הוא הוביל את הלוח עם 82.7. יש לו גם גרסת 12B, אבל היא בנויה על
  מודל של NVIDIA וכפופה לרישיון שלה. חלון ההקשר של כל המשפחה הוא 65 אלף טוקנים.</p>

  <h2>4. קריאת מסמכים</h2>
  <p>חשבונית מודפסת, קבלה מקומטת וטופס בכתב יד הם שלוש בעיות שונות.</p>
  <ul>
    <li><b>מודפס:</b> ל-Tesseract יש קבצי עברית רשמיים והוא רץ בכל מקום. מודל ראייה מחזיר גם את מבנה הטבלה, אבל
    הוא יכול להמציא מספר שלא היה שם. לא מצאנו השוואה פומבית טובה ביניהם על מסמכים עסקיים בעברית.</li>
    <li><b>כתב יד:</b> במדידה של ivrit.ai גם המודלים הטובים טעו בכ-35%–40% מהתווים.</li>
    <li><b>הכלל שמציל אתכם:</b> בודקים חשבון. סכום לפני מע״מ ועוד מע״מ חייב להיות שווה לסך הכול, ומספר עוסק חייב לעבור
    ספרת ביקורת. מה שלא מסתדר הולך לאדם.</li>
  </ul>

  <h2>5. חיפוש במסמכים שלכם</h2>
  <p>המילה «ולכשהגענו» לא תימצא בחיפוש רגיל של «הגענו». לכן משלבים שניים: חיפוש לפי משמעות, וחיפוש לפי מילה מדויקת
  לשמות, למספרי חשבונית ולסעיפי חוזה.</p>
  <p>שתי נקודות פתיחה פתוחות הן multilingual-e5, ברישיון MIT, ו-NeoDictaBERT של דיקטה. לפי המאמר של דיקטה, באתגר
  האחזור הלאומי (NDCG@20) המודל שלה קיבל 0.404, ו-multilingual-e5-base קיבל 0.397. זה הפרש קטן, אז קודם מודדים על עשרים שאלות אמיתיות שלכם ורק אז בוחרים. אצל NeoDictaBERT יש לברר את
  הרישיון: מה שכתוב בעמוד המודל ומה שכתוב במאמר לא תואמים.</p>

  <h2>6. סוכנים שעושים את העבודה</h2>
  <p>סוכן הוא מודל עם הרשאות. בעברית נוספות לו שתי בעיות קטנות: שמות של אנשים ועסקים נכתבים בכמה צורות, ופנייה בלשון
  זכר או נקבה. לכן הוא צריך לזהות לקוח לפי מספר או כתובת ולא לפי שם, ולנסח בלי להניח מין.</p>
  <p>שלושה גבולות שכדאי לקבוע מהיום הראשון: מה הוא עושה לבד, מה הוא מכין ומחכה לאישור, ומה אסור לו. שליחת כסף ומחיקה
  תמיד בקבוצה השנייה או השלישית.</p>

  <h2>7. המסך</h2>
  <p>מערכת יכולה להיות מצוינת ולהיראות שבורה. שורה עברית שמתחילה בשם אנגלי, כמו «Dana Levi שלחה 3 קבצים», מתהפכת
  כשהמסך מחליט על הכיוון לפי האות הראשונה. בדפדפן קובעים <code>dir="rtl"</code> לטקסט שידוע שהוא עברי, ועוטפים שם או מספר
  שבא מבחוץ ב-<code>&lt;bdi&gt;</code>. בודקים את זה בטלפון אמיתי, כי שם רואים
  את זה קודם.</p>

  <h2>8. איפה זה רץ ומי רואה</h2>
  {table(["", "אצלכם", "בענן"], [
      ["מתאים ל", "הקלטות, מסמכים אישיים, תיקים", "ניסוח, ניתוח מורכב, קוד"],
      ["מה צריך", "מעבד רגיל לתמלול ולדיבור, כרטיס מסך למודל גדול", "חשבון ותקציב"],
      ["הסיכון", "אתם אחראים לגיבוי ולעדכון", "המידע יוצא, והמחיר משתנה"],
  ])}
  <p>רוב הארגונים מגיעים לשילוב. ההחלטה היא לכל סוג מידע בנפרד, ולא לכל המערכת יחד.</p>

  <h2>מאיפה מתחילים</h2>
  <div class="grid g2">
    <div class="card"><h3>חברת תוכנה</h3><p>שימו שכבה אחת בין המוצר למודל, כדי שאפשר יהיה להחליף אותו. בנו אוסף בדיקות
    בעברית לפני התכונה הראשונה.</p></div>
    <div class="card"><h3>ארגון</h3><p>מיינו קודם את המידע: מה מותר שיצא ומה לא. התחילו מתמלול ישיבות, הוא בשל ואפשר
    להשאיר אותו בפנים.</p></div>
    <div class="card"><h3>עסק</h3><p>בחרו עבודה אחת שחוזרת כל שבוע, למשל קליטת חשבוניות. מדדו כמה זמן היא לוקחת היום,
    ושוב אחרי חודש.</p></div>
    <div class="card"><h3>יוצרי תוכן</h3><p>כתוביות אוטומטיות בעברית הן הרווח המיידי. קריינות מלאכותית עובדת לטיוטה. לפני
    פרסום, מקשיבים לה עד הסוף.</p></div>
  </div>

  <h2>המילון: מא׳ עד ת׳</h2>
  <dl class="az">{"".join(f'<div><dt><b aria-hidden="true">{l}</b>{html.escape(t)}</dt><dd>{html.escape(d)}</dd></div>' for l, t, d in LETTERS)}</dl>

  <h2>ומה איתנו</h2>
  <p>הלשכה הדיגיטלית היא מערכת בקוד פתוח שמריצה אצלכם חלק מהשכבות האלה: תמלול בעברית, קליטת חשבוניות, ו<a
  href="/azaria.html">עזריה</a>, סוכן שעובד בתוך היישומים של העסק. אפשר לבחור את המודל, בענן או אצלכם.
  <a href="/download.html">הורדה והתקנה</a>.</p>

  <h2 id="faq">שאלות נפוצות</h2>
  {"".join(f"<h3>{q}</h3><p>{t}</p>" for q, t in FAQ)}

  <h2>מקורות</h2>
  <ul style="font-size:.95rem">
    <li>{a("https://huggingface.co/spaces/ivrit-ai/hebrew-transcription-leaderboard", "ivrit.ai — לוח התמלול בעברית")}</li>
    <li>{a("https://ivrit-ai-tts-arena-hebrew.hf.space/leaderboard", "ivrit.ai — זירת הדיבור בעברית")}</li>
    <li>{a("https://huggingface.co/spaces/ivrit-ai/hebrew-handwriting-ocr-leaderboard", "ivrit.ai — קריאת כתב יד בעברית")}</li>
    <li>{a("https://huggingface.co/spaces/hebrew-llm-leaderboard/leaderboard", "דיקטה ומפא״ת — לוח מודלי השפה בעברית")} (בארכיון)</li>
    <li>{a("https://arxiv.org/abs/2602.02104", "דיקטה — המאמר על DictaLM 3.0")} · {a("https://arxiv.org/abs/2510.20386", "המאמר על NeoDictaBERT")}</li>
    <li>{a("https://github.com/tesseract-ocr/tessdata_best", "Tesseract — קבצי השפה, כולל עברית")}</li>
    <li>המדידות שלנו: נובמבר–דצמבר 2026, מעבד בלבד. תמלול על מחשב נייד מ-2015, דיבור על שרת בענן.</li>
  </ul>
</div></section>
"""

CSS = """
.scroll{overflow-x:auto;margin:0 0 1em}
.src{font-size:.88rem;color:var(--muted)}
.az{display:grid;grid-template-columns:repeat(2,1fr);gap:12px;margin:0}
.az>div{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.az dt{font-weight:700;display:flex;align-items:center;gap:10px;margin-bottom:4px}
.az dt b{flex:none;width:34px;height:34px;border-radius:9px;display:grid;place-items:center;background:#e6f4ee;color:var(--green-dd);font-size:1.15rem}
.az dd{margin:0;color:var(--muted);font-size:.97rem}
.prose .grid{margin-bottom:1em}
@media (max-width:640px){.az{grid-template-columns:1fr}.scroll table{font-size:.88rem}.scroll th,.scroll td{padding:9px 9px}}
"""


def ld(obj):
    return f'<script type="application/ld+json">{json.dumps(obj, ensure_ascii=False)}</script>'


def page() -> str:
    head, rest = BASE.split("</style>", 1)
    old_title = re.search(r"<title>(.*?)</title>", head).group(1)
    full = f"{TITLE} | הלשכה הדיגיטלית DGO"
    head = head.replace(old_title, full).replace("israeli-ai-companies.html", "hebrew-ai-infrastructure.html")
    head = re.sub(r'(<meta (?:name="description"|property="og:description") content=")[^"]*', lambda m: m[1] + DESC, head)
    head = re.sub(r'(<meta property="og:title" content=")[^"]*', lambda m: m[1] + full, head)
    head = re.sub(r'(<meta name="keywords" content=")[^"]*', lambda m: m[1] + "בינה מלאכותית בעברית, תמלול בעברית, "
                  "מודל שפה בעברית, DictaLM, ivrit.ai, דיבור סינתטי בעברית, OCR בעברית, סוכן AI בעברית", head)
    head = re.sub(r'<link rel="alternate"[^>]*>', "", head)       # no English page yet
    org = re.search(r'<script type="application/ld\+json">\{"@context":"https://schema.org","@graph".*?</script>', rest).group(0)
    top = rest[rest.index("<body>"):rest.index("<main>") + 6]
    foot = rest[rest.index("</main>"):]
    foot = foot.replace("israeli-ai-companies.html\" hreflang", "hebrew-ai-infrastructure.html\" hreflang")
    data = [
        {"@context": "https://schema.org", "@type": "Article", "headline": TITLE, "description": DESC, "inLanguage": "he",
         "datePublished": "2026-12-29", "url": URL, "author": {"@id": "https://www.digital-office.co.il/#org"},
         "publisher": {"@id": "https://www.digital-office.co.il/#org"}},
        {"@context": "https://schema.org", "@type": "FAQPage", "inLanguage": "he", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": t}} for q, t in FAQ]},
    ]
    return head + CSS + "</style>\n" + org + "\n" + "\n".join(map(ld, data)) + "\n</head>\n" + top + BODY + foot


def alone(s: str) -> str:
    s = re.sub(r"<link rel=\"(?:preload|icon|apple-touch-icon)\"[^>]*>", "", s)
    s = re.sub(r"url\(/assets/fonts/([^)]+)\)", lambda m: "url(data:font/woff2;base64," + base64.b64encode(
        (SITE / "assets/fonts" / m[1]).read_bytes()).decode() + ")", s)
    s = re.sub(r"<script[^>]*src=[^>]*></script>", "", s)
    return re.sub(r'(href|src)="/(?!/)', r'\1="https://www.digital-office.co.il/', s)


if __name__ == "__main__":
    out = page()
    (SITE / "hebrew-ai-infrastructure.html").write_text(out)
    if len(sys.argv) > 2 and sys.argv[1] == "--alone":
        p = pathlib.Path(sys.argv[2])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(alone(out))
    print(len(out), "bytes,", len(re.sub(r"<[^>]+>", " ", BODY).split()), "words")
