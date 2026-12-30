#!/usr/bin/env python3
"""gen_osdo.py — /open-source-digital-office.html of digital-office.co.il, Hebrew and English (BS-76, msg 9347).

The owner: «... in digital-office.co.il and digitaloffice.org.il web providing the emerging solution as real premium one
click free local software running everywhere». The page answers the search «open source digital office»; the essay behind it,
in 70 languages, is bina-solutions.co.il/en/open-source-digital-office/. The chrome is the sibling page's
(open-source-business-software.html), so a change of the site's header or footer is taken by running this again.
What is live, opening and next is context/private/docs/bina-net.md's; change a status there first, then here.

    python3 digital-office/website/open-source/gen_osdo.py      # writes the two pages into ../site"""
import html
import json
import re
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "site"
WWW, SLUG, DAY = "https://www.digital-office.co.il", "open-source-digital-office.html", "2026-12-29"
NET, ESSAY = "https://dgo-cloud.bina-solutions.digital-office.co.il", "https://bina-solutions.co.il"
e = html.escape

T = {
 "en": dict(
  title="Open source digital office: free, local, one click | DGO",
  desc="The Digital Office (DGO) is an open source digital office for your business: one installer for Windows, Mac and Linux, free, on your own computers.",
  crumb="Open source digital office", home="The Digital Office", eyebrow="Free · Open source, AGPL v3 · Version 0.4.6",
  h1="The open source<br>digital office", lead="One installer turns a computer you already own into the office of your business: tasks, documents, customers, mail, files, chat, automations and an AI agent, on one screen. The software is free, the code is open, and the data stays with you.",
  c1="Download free", c2="Try it in the browser", trust=["Windows, Mac and Linux", "Android in beta", "No limited edition"],
  what=("What it means", "What is an open source digital office?", "It is software with public code that a business installs on computers it controls, to run its daily work in one place. The phrase is used for three kinds of software, and they answer different needs."),
  kinds=(["Kind", "What it is for", "Examples"], [
    ["Office suite", "Writing documents, spreadsheets and presentations", "LibreOffice, GenOffice"],
    ["Self-hosted workplace tool", "Files, calls and calendars, or project management, on your own server", "Nextcloud, OpenProject"],
    ["<strong>Digital office</strong>", "<strong>Running the business itself: the invoice, the customer, the task and the message in one place, with an agent that works across them</strong>", "<strong>The Digital Office (DGO)</strong>"]]),
  one=("One click", "From nothing to a working office", "", [
    ("1. Download one file", "One installer for Windows 10 and 11, macOS 13 and later, and Linux. 84 to 118 MB."),
    ("2. Open it", "Windows and macOS ask you to confirm the first time, because the installer is not commercially signed yet. The download page shows how."),
    ("3. Sign in once", "Every app opens from one screen in the browser. On a Linux server, the whole installation is one command.")]),
  grow=("On your hardware", "It fits the computer it is on, and grows with you", "Start with one computer. Add another when you need it.", [
    ("live", "One computer", "Every app gets a share of the processor that fits the machine, and the person at the screen goes before background work."),
    ("live", "Several computers", "A laptop, a desktop and a server join into one office. An app that runs on one opens from the others."),
    ("live", "A server you rent", "A small server with 2 cores and 8 GB of memory runs an office."),
    ("next", "Overflow by itself", "Work that moves to rented capacity when your own computers are full. Not built yet.")]),
  acct=("Bina Net", "One account for what you do not own", "Your office is yours without any account. Bina Net is for the rest: the resources registered in your name, in one place.", ["What", "How it works", "Status"], [
    ("Your account", "A person at Bina approves it. A gift of 10 Zooz every week.", "live"), ("Access keys", "Each with a weekly budget that you set.", "live"),
    ("AI models", "Several models through one key.", "opening"), ("A managed office on a cloud server", "Built. There is a waiting list, and no payment is taken yet.", "opening"),
    ("Zooz", "Bina's credit unit, in trial: one Zooz pays for one shekel of Bina's services. It is not an investment.", "opening"),
    ("Storage with backup", "Planned.", "next"), ("GPU by the hour", "Planned.", "next"), ("Property in Sky City", "A place in the 3D city where an office and its agents are seen at work. Planned.", "next")], "Open a Bina Net account"),
  status=dict(live="Live", opening="Opening", next="Next"),
  faq=("Questions", "Before you install", [
    ("Is it really free?", "Yes. The software costs nothing when you install it yourself, with every app and no limited edition. You pay only for what costs money in the real world: a computer or a server, a domain name, and a paid AI model if you choose one."),
    ("Is all of it open source?", "The code of the Digital Office is open under the GNU AGPL v3, and so are most of the projects it runs. The exception is n8n, the automation tool: it is fair-code under the Sustainable Use License."),
    ("Does it replace LibreOffice or Microsoft Office?", "No. Those write documents, spreadsheets and presentations. The Digital Office runs the work around them: customers, incoming invoices, tasks, mail and messages. They work well side by side."),
    ("Where is my data?", "On the computers you choose. Incoming documents are read on your own computer, and AI models can run locally."),
    ("What is not ready yet?", "The version is 0.4.6. The Android app is a beta and there is no iPhone version. The interface is in Hebrew and English, and invoices follow Israeli rules. Automatic overflow to rented capacity, storage and GPU by the hour are planned.")]),
  essay=("The idea in depth", "Why every small business now needs this", "The essay behind the product: one working day, the numbers, and what exists today. In 70 languages, with infographics.", "Read the essay"),
  band=("Begin with the computer in front of you", "Free, open source, and yours."), other=("he", "עברית")),
 "he": dict(
  title="לשכה דיגיטלית בקוד פתוח: חינם, מקומית, בלחיצה | DGO",
  desc="הלשכה הדיגיטלית (DGO) היא לשכה דיגיטלית בקוד פתוח לעסק: קובץ התקנה אחד לווינדוס, למק וללינוקס, חינם, על המחשבים שלכם.",
  crumb="לשכה דיגיטלית בקוד פתוח", home="הלשכה הדיגיטלית", eyebrow="חינם · קוד פתוח, AGPL v3 · גרסה 0.4.6",
  h1="לשכה דיגיטלית<br>בקוד פתוח", lead="קובץ התקנה אחד הופך מחשב שכבר יש לכם ללשכה של העסק: משימות, מסמכים, לקוחות, מייל, קבצים, צ'אט, אוטומציות וסוכן בינה מלאכותית, במסך אחד. התוכנה חינם, הקוד פתוח, והמידע נשאר אצלכם.",
  c1="להורדה חינם", c2="לנסות בדפדפן", trust=["ווינדוס, מק ולינוקס", "אנדרואיד בגרסת ניסיון", "בלי גרסה מוגבלת"],
  what=("מה זה אומר", "מהי לשכה דיגיטלית בקוד פתוח?", "תוכנה שהקוד שלה גלוי, ושהעסק מתקין על מחשבים שבשליטתו כדי לנהל במקום אחד את העבודה של כל יום. בביטוי הזה משתמשים לשלושה סוגים של תוכנה, וכל אחד עונה על צורך אחר."),
  kinds=(["סוג", "למה הוא משמש", "דוגמאות"], [
    ["חבילת מסמכים", "כתיבת מסמכים, גיליונות ומצגות", "LibreOffice, GenOffice"],
    ["כלי עבודה בשרת עצמי", "קבצים, שיחות ויומן, או ניהול פרויקטים, על שרת משלכם", "Nextcloud, OpenProject"],
    ["<strong>לשכה דיגיטלית</strong>", "<strong>ניהול העסק עצמו: החשבונית, הלקוח, המשימה וההודעה במקום אחד, עם סוכן שעובד עם כולם</strong>", "<strong>הלשכה הדיגיטלית (DGO)</strong>"]]),
  one=("בלחיצה אחת", "מאפס ללשכה עובדת", "", [
    ("1. מורידים קובץ אחד", "קובץ התקנה אחד לווינדוס 10 ו-11, למק מגרסה 13 וללינוקס. בין 84 ל-118 מגה-בייט."),
    ("2. פותחים אותו", "ווינדוס ומק מבקשים אישור בפעם הראשונה, כי קובץ ההתקנה עוד לא חתום מסחרית. בדף ההורדה מוסבר איך."),
    ("3. נכנסים פעם אחת", "כל היישומים נפתחים ממסך אחד בדפדפן. בשרת לינוקס כל ההתקנה היא פקודה אחת.")]),
  grow=("על המחשבים שלכם", "מתאימה את עצמה למחשב, וגדלה איתכם", "מתחילים במחשב אחד, ומוסיפים עוד אחד כשצריך.", [
    ("live", "מחשב אחד", "כל יישום מקבל חלק מהמעבד שמתאים למחשב, ומי שיושב מול המסך קודם לעבודה שברקע."),
    ("live", "כמה מחשבים", "מחשב נייד, מחשב שולחני ושרת מתחברים ללשכה אחת. יישום שרץ על אחד נפתח מהאחרים."),
    ("live", "שרת ששוכרים", "שרת קטן עם 2 ליבות ו-8 ג'יגה-בייט זיכרון מריץ לשכה."),
    ("next", "גלישה מעצמה", "עבודה שעוברת לשרתים שכורים כשהמחשבים שלכם מלאים. עוד לא נבנה.")]),
  acct=("בינה נט", "חשבון אחד לכל מה שאין לכם", "הלשכה שלכם גם בלי שום חשבון. בינה נט הוא בשביל השאר: המשאבים שרשומים על שמכם, במקום אחד.", ["מה", "איך זה עובד", "מצב"], [
    ("החשבון שלכם", "אדם בבינה מאשר אותו. מתנה של 10 זוז בכל שבוע.", "live"), ("מפתחות גישה", "לכל מפתח תקציב שבועי שאתם קובעים.", "live"),
    ("מודלים של בינה מלאכותית", "כמה מודלים דרך מפתח אחד.", "opening"), ("לשכה מנוהלת על שרת בענן", "בנויה. יש רשימת המתנה, ועוד לא גובים תשלום.", "opening"),
    ("זוז", "יחידת הזיכוי של בינה, בניסיון: זוז אחד משלם על שקל אחד של שירותי בינה. זו אינה השקעה.", "opening"),
    ("אחסון עם גיבוי", "מתוכנן.", "next"), ("מעבד גרפי לפי שעה", "מתוכנן.", "next"), ("נכס בסקיי סיטי", "מקום בעיר התלת-ממדית שבה רואים לשכה ואת הסוכנים שלה בעבודה. מתוכנן.", "next")], "לפתיחת חשבון בינה נט"),
  status=dict(live="פעיל", opening="נפתח", next="בהמשך"),
  faq=("שאלות", "לפני שמתקינים", [
    ("זה באמת חינם?", "כן. התוכנה לא עולה כסף בהתקנה עצמית, עם כל היישומים ובלי גרסה מוגבלת. משלמים רק על מה שעולה כסף בעולם: מחשב או שרת, דומיין, ומודל בינה מלאכותית בתשלום אם בוחרים בו."),
    ("הכול שם קוד פתוח?", "הקוד של הלשכה הדיגיטלית פתוח ברישיון GNU AGPL v3, וכך גם רוב הפרויקטים שהיא מריצה. היוצא מן הכלל הוא n8n, כלי האוטומציות: הוא fair-code ברישיון Sustainable Use License."),
    ("זה מחליף את LibreOffice או את אופיס?", "לא. הם כותבים מסמכים, גיליונות ומצגות. הלשכה הדיגיטלית מנהלת את העבודה שמסביב: לקוחות, חשבוניות נכנסות, משימות, מייל והודעות. הם עובדים יפה זה לצד זה."),
    ("איפה המידע שלי?", "על המחשבים שבחרתם. מסמכים נכנסים נקראים על המחשב שלכם, ומודלים של בינה מלאכותית יכולים לרוץ מקומית."),
    ("מה עוד לא מוכן?", "הגרסה היא 0.4.6. היישום לאנדרואיד הוא גרסת ניסיון, ואין גרסה לאייפון. הממשק בעברית ובאנגלית, והחשבוניות לפי הכללים בישראל. גלישה אוטומטית לשרתים שכורים, אחסון ומעבד גרפי לפי שעה מתוכננים.")]),
  essay=("הרעיון לעומק", "למה כל עסק קטן צריך את זה עכשיו", "המאמר שמאחורי המוצר: יום עבודה אחד, המספרים, ומה קיים היום. ב-70 שפות, עם אינפוגרפיקה.", "לקריאת המאמר"),
  band=("מתחילים במחשב שמולכם", "חינם, בקוד פתוח, ושלכם."), other=("en", "English")),
}
CSS = """<style>.osd-st{display:inline-block;padding:2px 12px;border-radius:999px;font-size:.8rem;font-weight:700;white-space:nowrap;border:1.5px solid var(--green-d);color:var(--green-d)}.osd-st.live{background:var(--green-d);color:#fff}.osd-st.next{border-style:dashed;border-color:var(--muted-2);color:var(--muted)}
.osd-grow{align-items:end}.osd-grow .card{display:flex;flex-direction:column;gap:10px;align-items:flex-start}.osd-grow .next{background:none;border-style:dashed;box-shadow:none}.osd-t table{display:table}.osd-t td,.osd-t th{vertical-align:middle}
@media(min-width:900px){.osd-grow{grid-template-columns:repeat(4,1fr)}.osd-grow .card{min-height:calc(230px + var(--i)*26px)}}@media(max-width:640px){.osd-t td,.osd-t th{padding-inline:10px;font-size:.88rem}}</style>"""


def head_of(k, title, text):
    return f'<div class="sec-head"><div class="kicker">{k}</div><h2>{title}</h2>' + (f"<p>{text}</p>" if text else "") + "</div>"


def main_of(t, p):
    st = lambda s: f'<span class="osd-st {s}">{t["status"][s]}</span>'
    row = lambda cells, tag="td": "<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>"
    kh, kr = t["kinds"]
    a = t["acct"]
    essay = f"{ESSAY}/{'en/' if p else ''}open-source-digital-office/"
    return f"""<main>

<section class="hero">
  <div class="wrap">
    <div>
      <div class="eyebrow"><span class="dot"></span> {t["eyebrow"]}</div>
      <h1>{t["h1"]}</h1>
      <p class="lead">{t["lead"]}</p>
      <div class="cta"><a class="btn btn-light" href="{p}/download.html">{t["c1"]}</a><a class="btn btn-outline-light" href="{p}/demo.html">{t["c2"]}</a></div>
      <div class="trust">{"".join(f"<span>{x}</span>" for x in t["trust"])}</div>
    </div>
    <div class="hero-shot"><div class="bar"><i></i><i></i><i></i></div><img src="/assets/demo-still-1200.webp" srcset="/assets/demo-still-480.webp 480w, /assets/demo-still-800.webp 800w, /assets/demo-still-1200.webp 1200w" sizes="(max-width:900px) 92vw, 520px" alt="{t["home"]}" width="1200" height="750" style="width:100%;height:auto"></div>
  </div>
</section>

<section><div class="wrap">{head_of(*t["what"])}
  <div class="osd-t"><table><thead>{row(kh, "th")}</thead><tbody>{"".join(row(r) for r in kr)}</tbody></table></div>
</div></section>

<section class="alt"><div class="wrap">{head_of(*t["one"][:3])}
  <div class="grid g3">{"".join(f'<div class="card"><h3>{h}</h3><p>{x}</p></div>' for h, x in t["one"][3])}</div>
</div></section>

<section><div class="wrap">{head_of(*t["grow"][:3])}
  <div class="grid osd-grow">{"".join(f'<div class="card {s}" style="--i:{i}"><h3>{h}</h3><p>{x}</p>{st(s)}</div>' for i, (s, h, x) in enumerate(t["grow"][3]))}</div>
</div></section>

<section class="alt"><div class="wrap">{head_of(*a[:3])}
  <div class="osd-t"><table><thead>{row(a[3], "th")}</thead><tbody>{"".join(row([f"<strong>{h}</strong>", x, st(s)]) for h, x, s in a[4])}</tbody></table></div>
  <p style="margin-top:22px"><a class="btn btn-primary" href="{NET}">{a[5]}</a></p>
</div></section>

<section><div class="wrap narrow">{head_of(t["faq"][0], t["faq"][1], "")}
  <div class="faq">{"".join(f"<details><summary>{q}</summary><p>{x}</p></details>" for q, x in t["faq"][2])}</div>
</div></section>

<section class="alt"><div class="wrap">{head_of(*t["essay"][:3])}<p><a class="btn btn-primary" href="{essay}">{t["essay"][3]}</a></p></div></section>

<section><div class="wrap cta-band"><div><h2>{t["band"][0]}</h2><p>{t["band"][1]}</p></div><div class="cta"><a class="btn btn-light" href="{p}/download.html">{t["c1"]}</a></div></div></section>

"""


def build(lang):
    t, p = T[lang], "/en" if lang == "en" else ""
    s = (SITE / p.strip("/") / "open-source-business-software.html").read_text("utf-8")
    url, he, en = f"{WWW}{p}/{SLUG}", f"{WWW}/{SLUG}", f"{WWW}/en/{SLUG}"
    s = s[:s.index("<main")] + main_of(t, p) + s[s.index("</main>"):]
    s = s.replace("open-source-business-software.html", SLUG)
    s = re.sub(r"<title>.*?</title>", f"<title>{e(t['title'])}</title>", s, count=1, flags=re.S)
    s = re.sub(r'<meta name="keywords"[^>]*>\n?', "", s)
    for a, k, v in (("name", "description", t["desc"]), ("property", "og:title", t["title"]), ("property", "og:description", t["desc"])):
        s, n = re.subn(rf'<meta {a}="{k}"([^>]*?)content="[^"]*"', lambda m: f'<meta {a}="{k}" content="{e(v)}"', s, count=1)
        assert n == 1, k
    # the Hebrew sibling declares no language twin at all, so both pages say theirs here
    s = re.sub(r'<link rel="alternate" hreflang=[^>]*>\n?', "", s)
    s = re.sub(r'(<link rel="canonical"[^>]*>)', lambda m: m[1] + "".join(
        f'\n<link rel="alternate" hreflang="{h}" href="{u}">' for h, u in (("he", he), ("en", en), ("x-default", en))), s, count=1)
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": t["home"], "item": f"{WWW}{p}/"}, {"@type": "ListItem", "position": 2, "name": t["crumb"], "item": url}]}
    faq = {"@context": "https://schema.org", "@type": "FAQPage", "inLanguage": lang, "dateModified": DAY, "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": x}} for q, x in [(t["what"][1], t["what"][2]), *t["faq"][2]]]}
    lds = list(re.finditer(r'(?s)<script type="application/ld\+json">.*?</script>', s))
    assert len(lds) == 3, "the sibling page's data blocks changed"
    ld = lambda o: f'<script type="application/ld+json">{json.dumps(o, ensure_ascii=False)}</script>'
    s = s[:lds[1].start()] + ld(crumbs) + "\n" + ld(faq) + s[lds[2].end():]
    s = s.replace("</head>", CSS + "\n</head>", 1)
    assert s.count('rel="alternate"') == 3 and "business-software" not in s
    (SITE / p.strip("/") / SLUG).write_text(s, "utf-8")
    print(lang, len(s), "→", (SITE / p.strip("/") / SLUG).relative_to(SITE.parents[2]))


for lang in T:
    build(lang)
