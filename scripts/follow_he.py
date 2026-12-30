"""follow_he.py — the Hebrew body of the follow's notices (DGO-4762, from DGO-3313).

follow.sh writes each notice with a Hebrew title and an English body: the body is also its log line and the key that
tells a text once. A Hebrew office showed that body as it was. post_notice asks here, at the moment it posts: the
English body goes in as `body_en`, the Hebrew one as `body`. Names, commits, file lists and a tool's own error stay as
they are. A body no row matches (a commit's subject, say) is returned unchanged; test_follow_he.py holds that every
sentence of follow.sh has its row.
"""
import re

# (the English body, whole, as follow.sh renders it; the Hebrew, its groups by number)
ROWS = [(re.compile(a, re.S), b) for a, b in [
    (r"back to normal: every service (\S+) (\S+) runs is on its code", r"חזר לתקינות: כל השירותים רצים על הקוד של \1 \2."),
    (r"back to normal: (.*)", r"חזר לתקינות: \1"),
    (r"Still open: (.*) \(dgo follow status; once put right by hand: dgo follow clear services\)\.",
     r"עדיין פתוח: \1. לפרטים: dgo follow status. אחרי תיקון ידני: dgo follow clear services."),
    (r"No (\S+) job of (\S+) has waited for a runner longer than (\d+) min any more\.",
     r"אין יותר בדיקה של \2 (\1) שמחכה למריץ יותר מ-\3 דקות."),
    (r"(\d+) (\S+) run\(s\) of (\S+) have a job waiting for a runner, the oldest \((\S+)\) since (.*?) UTC(?:; offline: (.*?))?\. "
     r"Until a runner takes them, no office can take anything newer than \S+'s last green commit\.",
     lambda m: f"{m[1]} הרצות {m[2]} של {m[3]} מחכות למריץ, הישנה שבהן ({m[4]}) מאז {m[5]} UTC"
               + (f"; לא מחוברים: {m[6]}" if m[6] else "")
               + f". עד שמריץ ייקח אותן, אף לשכה לא תוכל לקחת גרסה חדשה מהקומיט הירוק האחרון של {m[3]}."),
    (r"After taking (.*?), what the version added is not up: (.*?)\.(?: Fallen too: (.*?),? ?\.)? The take is merged; a session must look\.",
     lambda m: f"אחרי העדכון ל-{m[1]}, מה שהגרסה הוסיפה לא עלה: {m[2]}." + (f" נפלו גם: {m[3]}." if m[3] else "")
               + " העדכון כבר מוזג; סשן צריך לבדוק."),
    (r"(\S+) was held from (.*?) for a quiet moment that never came \((.*)\)\. After (.*?) it was brought up on its new code "
     r"though its app was at work: backed up first, and every session it cut was resumed\.",
     r"\1 חיכה מאז \2 לרגע שקט שלא הגיע (\3). אחרי \4 הוא הועלה על הקוד החדש אף שהיישום היה בעבודה: קודם נלקח גיבוי, וכל סשן שנקטע חודש."),
    (r"(\S+) has been held since (.*?): its app is at work \((.*)\)\. follow brings it up at the first quiet cycle \(an app that "
     r"backs up and resumes its own sessions goes after (.*?): this one ships no such hooks, or that go did not bring it up\); "
     r"DGO_RECREATE_BUSY=1 brings it up now, and cuts what runs there\.",
     r"\1 מחכה מאז \2, כי היישום שלו בעבודה (\3). הוא יועלה בסבב השקט הראשון. יישום שמגבה ומחדש את הסשנים שלו בעצמו מועלה אחרי \4; "
     r"ליישום הזה אין מנגנון כזה, או שהניסיון לא הצליח. DGO_RECREATE_BUSY=1 מעלה אותו עכשיו, וקוטע את מה שרץ בו."),
    (r"(\S+) is held no more: it was brought up on its new code\.", r"\1 כבר לא מחכה: הוא הועלה על הקוד החדש."),
    (r"The Windows drive (\S+): holds this distro's disk \(ext4\.vhdx\), and its free space is under the floor of (\S+) GiB "
     r"\(DGO_DISK_MIN_GB\) even after the dangling images and the build cache were given back: no take builds here until it is freed\. "
     r"What frees it: (.*)\.",
     r"כונן \1: של Windows מחזיק את הדיסק של הלשכה (ext4.vhdx), והמקום הפנוי בו קטן מהסף של \2 ג׳יגה (DGO_DISK_MIN_GB), גם אחרי "
     r"שפונו תמונות יתומות ומטמון הבנייה. שום עדכון לא ייבנה כאן עד שיתפנה מקום. מה מפנה: \3."),
    (r"Free space is under the floor of (\S+) GiB \(DGO_DISK_MIN_GB\) even after the dangling images and the build cache were given "
     r"back: no take builds here until space is freed\. What holds it: \./dgo machine storage\.",
     r"המקום הפנוי קטן מהסף של \1 ג׳יגה (DGO_DISK_MIN_GB), גם אחרי שפונו תמונות יתומות ומטמון הבנייה. שום עדכון לא ייבנה כאן עד "
     r"שיתפנה מקום. מה תופס אותו: ./dgo machine storage."),
    (r"After taking (.*?), (.*) run images older than their sources and building them again failed \((.*?)\): the code is merged, "
     r"and those services run the code from before it\. A later take that rebuilds them closes this; once put right by hand: "
     r"dgo follow clear services\.",
     r"אחרי העדכון ל-\1, השירותים \2 רצים על תמונות ישנות מהקוד, ובנייה חוזרת שלהן נכשלה (\3). הקוד מוזג, והשירותים האלה רצים על "
     r"הקוד שלפניו. עדכון הבא שיבנה אותם יסגור את זה. אחרי תיקון ידני: dgo follow clear services."),
    (r"(.*) mount their code as a folder the last take changed, and recreating them failed again \((.*?)\): they run the code from "
     r"before it until recreated\.",
     r"העדכון האחרון שינה את תיקיית הקוד של \1, ויצירתם מחדש נכשלה שוב (\2). עד שייווצרו מחדש הם רצים על הקוד הקודם."),
    (r"Recreating (.*), whose code is mounted as a folder the last take changed, left: (.*)\. A session must look\.",
     r"העדכון האחרון שינה את תיקיית הקוד של \1. אחרי יצירתם מחדש, אלה לא תקינים: \2. סשן צריך לבדוק."),
    (r"After taking (.*?), the services whose code is mounted as a folder could not be checked \((.*?)\): one may run the code from "
     r"before the take\. A session must look, and then: dgo follow clear services\.",
     r"אחרי העדכון ל-\1 לא היה אפשר לבדוק את השירותים שהקוד שלהם מותקן כתיקייה (\2). ייתכן שאחד מהם רץ על הקוד הקודם. סשן צריך "
     r"לבדוק, ואז: dgo follow clear services."),
    (r"After taking (.*?), building the old images again and recreating the services whose code is mounted as a folder were stopped "
     r"three times \((.*?)\): some may run the code from before the take\. A session must look, and then: dgo follow clear services\.",
     r"אחרי העדכון ל-\1, בניית התמונות הישנות ויצירת השירותים שהקוד שלהם מותקן כתיקייה נקטעו שלוש פעמים (\2). ייתכן שחלקם רצים על "
     r"הקוד הקודם. סשן צריך לבדוק, ואז: dgo follow clear services."),
    (r"held: (.*)\. While it holds, no follow cycle fetches, merges, takes or rebuilds anything of (\S+); the heal goes on\. "
     r"`dgo follow status` shows it, and `dgo follow release` ends it( before its time)?\.",
     lambda m: f"בהשהיה: {m[1]}. כל עוד היא בתוקף, שום סבב לא מוריד, ממזג או בונה דבר מ-{m[2]}; הריפוי העצמי ממשיך. "
               f"`dgo follow status` מציג אותה, ו-`dgo follow release` מסיים אותה{' לפני הזמן' if m[3] else ''}."),
    (r"hold ended: (.*)\. The follow cycles take (\S+) again\.", r"ההשהיה הסתיימה: \1. הסבבים שוב לוקחים את \2."),
    (r"Since (.*?), every follow cycle was put off\. The last reason is in `dgo follow status` and data/follow/log\.",
     r"מאז \1 כל סבב עדכון נדחה. הסיבה האחרונה מופיעה ב-`dgo follow status` וב-data/follow/log."),
    (r"The take of (\S+) into (\S+) was not finished: a commit landed on top of it meanwhile, which nothing checked, so nothing was "
     r"pushed or rolled back\. A session must check \S+, then run `dgo follow clear`\.",
     r"העדכון ל-\1 בענף \2 לא הסתיים: בינתיים נכנס מעליו קומיט שלא נבדק, ולכן שום דבר לא נדחף ולא הוחזר. סשן צריך לבדוק את \2 "
     r"ואז להריץ `dgo follow clear`."),
    (r"Taking (\S+) into (\S+) left the office unhealthy \((.*)\), and going back to (\S+) was refused by git \(local changes in the "
     r"files it moves(?:: (.*?))?\)\. Each cycle tries again; a session can look at `git status`\.",
     lambda m: f"אחרי העדכון ל-{m[1]} בענף {m[2]} הלשכה לא תקינה ({m[3]}), ו-git סירב לחזור ל-{m[4]} בגלל שינויים מקומיים בקבצים"
               + (f": {m[5]}" if m[5] else "") + ". כל סבב מנסה שוב; סשן יכול לבדוק ב-`git status`."),
    (r"(\S+) left the office unhealthy \((.*)\), so (\S+) is back at (\S+?)(, healthy again|; still not healthy: (.*?) ?\(dgo run exit "
     r"(\d*)\)| \(dgo run exit (\d*)\))\. It is not taken again until a newer one is green\. Logs: data/follow/\.",
     lambda m: f"אחרי העדכון ל-{m[1]} הלשכה לא הייתה תקינה ({m[2]}), ולכן {m[3]} חזר ל-{m[4]}"
               + (", והלשכה שוב תקינה" if m[5] == ", healthy again" else
                  f" (dgo run הסתיים בקוד {m[8]})" if m[8] is not None else
                  "; עדיין לא תקין" + (f": {m[6].rstrip(', ')}" if m[6].strip(", ") else "") + f" (dgo run הסתיים בקוד {m[7]})")
               + ". הגרסה הזאת לא תילקח שוב עד שתהיה חדשה ממנה שעברה את הבדיקות. יומנים: data/follow/."),
    (r"Taking (\S+) (\S+) into (\S+), platform\.state\.yaml conflicted: this office's own was kept, whole, and \S+'s changes to it "
     r"were not taken \((git diff .*?)\)\. A session looks when the version needs them\.",
     r"בעדכון ל-\1 \2 בענף \3 הייתה התנגשות ב-platform.state.yaml. הקובץ של הלשכה נשמר בשלמותו, והשינויים של \1 בו לא נלקחו (\4). "
     r"סשן יבדוק אותם כשהגרסה תצטרך אותם."),
    (r"Merging (\S+) (\S+) into (\S+) conflicts in (.*?)\s*— aborted; \S+ is unchanged\. A session must merge it by hand\.",
     r"במיזוג של \1 \2 לתוך \3 יש התנגשות בקבצים: \4. המיזוג בוטל, ו-\3 לא השתנה. סשן צריך למזג ידנית."),
    (r"Taking the core and (.*) of (\S+) into (\S+): (.*)\. Nothing moved; \S+ is unchanged\. «עדכן הכל» takes it as a merge, where a "
     r"session can settle it\.",
     r"לקיחת הליבה ו-\1 של \2 לתוך \3: \4. שום דבר לא זז, ו-\3 לא השתנה. «עדכן הכל» לוקח את הגרסה כמיזוג, וסשן יכול ליישב אותו."),
    (r"The index of (\S+) holds staged changes \((.*?)\s*\), touched within (\d+) h; a merge would refuse\. Commit or unstage them; "
     r"nothing was merged\.",
     r"בענף \1 יש שינויים מוכנים לקומיט (\2), מ-\3 השעות האחרונות, והם ימנעו מיזוג. צריך להכניס אותם לקומיט או להוציא מההכנה. "
     r"שום דבר לא מוזג."),
    (r"Uncommitted changes here in: (.*) — (\S+) (\S+) changes them too, and they were touched within (\d+) h\. Commit or drop them "
     r"on (\S+); nothing was merged\.",
     r"יש כאן שינויים שלא נכנסו לקומיט: \1. גם \2 \3 משנה את הקבצים האלה, והם נערכו ב-\4 השעות האחרונות. צריך להכניס אותם לקומיט "
     r"בענף \5 או לוותר עליהם. שום דבר לא מוזג."),
    (r"(\S+) (\S+) adds (.*?)\s*which already exist here, untracked or ignored\. Move them away; nothing was merged\.",
     r"\1 \2 מוסיף קבצים שכבר קיימים כאן מחוץ ל-git: \3. צריך להזיז אותם. שום דבר לא מוזג."),
    (r"(\d+) file\(s\) changed here and left \(carried by (\S+), or untouched for (\d+) h or more\) were kept in commit (\S+) on (\S+) "
     r"before taking (.*?): (.*)\. Nothing was lost; a session can look at them there\.",
     r"\1 קבצים שהשתנו כאן ונשארו (קיימים גם ב-\2, או שלא נגעו בהם \3 שעות ויותר) נשמרו בקומיט \4 בענף \5 לפני העדכון ל-\6: \7. "
     r"שום דבר לא אבד; סשן יכול לראות אותם שם."),
    (r"Merging (\S+) (\S+) into (\S+) conflicted(?: in (.*?))?, and `git merge --abort` failed: the checkout is mid-merge\. A session "
     r"must finish or abort it, then run `dgo follow clear`\.",
     lambda m: f"במיזוג של {m[1]} {m[2]} לתוך {m[3]} הייתה התנגשות" + (f" בקבצים: {m[4]}" if m[4] else "")
               + ", וגם `git merge --abort` נכשל: הקוד נשאר באמצע מיזוג. סשן צריך לסיים או לבטל אותו, ואז להריץ `dgo follow clear`."),
    (r"Merging (\S+) (\S+) into (\S+) was refused before it started: (.*?)\s*Nothing was merged\.",
     r"git סירב להתחיל את המיזוג של \1 \2 לתוך \3: \4. שום דבר לא מוזג."),
    (r"Merged with (.*?), platform\.state\.yaml cannot be parsed\. Nothing ran; (\S+) is back at (\S+)\. A session must merge it by hand\.",
     r"אחרי המיזוג עם \1 אי אפשר לקרוא את platform.state.yaml. שום דבר לא רץ, ו-\2 חזר ל-\3. סשן צריך למזג ידנית."),
    (r"(\S+) (\S+) would change which apps this office runs \((?:on: (.*?))?(?:off: (.*?))?\)\. That is this office's decision, not a "
     r"merge's: nothing ran, (\S+) is back at (\S+)\. A session must take it by hand\.",
     lambda m: f"{m[1]} {m[2]} היה משנה אילו יישומים רצים בלשכה ("
               + "; ".join(x for x in (m[3] and f"נדלקים: {m[3].strip()}", m[4] and f"נכבים: {m[4].strip()}") if x)
               + f"). זו החלטה של הלשכה ולא של מיזוג: שום דבר לא רץ, ו-{m[5]} חזר ל-{m[6]}. סשן צריך לקחת את העדכון ידנית."),
    (r"(\S+) (\S+) no longer declares what an app here uses: (.*?)\. Nothing ran; (\S+) is back at (\S+)\. A session must mend that app "
     r"on .*The next cycle tries again\.",
     r"\1 \2 כבר לא מצהיר על שם שיישום כאן משתמש בו: \3. שום דבר לא רץ, ו-\4 חזר ל-\5. סשן צריך לתקן את היישום בענף \4 כך שיהיה שלם "
     r"בגרסה הזאת ובחדשה (להצהיר על השם ב-compose שלו), ואחרי שהגרסה תיכנס להעביר אותו לשם שהחליף: מאז הנתונים נשמרים תחת השם החדש. "
     r"הסבב הבא ינסה שוב."),
    (r"The take of (.*?) was NOT run: the scoped backup before it could not be taken \((\S+) says where\)\. Nothing was recreated, and "
     r"(\S+) is back at (\S+)\. The next cycle tries again\.",
     r"העדכון ל-\1 לא בוצע, כי לא היה אפשר לקחת את הגיבוי שלפניו (הפרטים ב-\2). שום שירות לא נוצר מחדש, ו-\3 חזר ל-\4. הסבב הבא "
     r"ינסה שוב."),
    (r"The scoped backup before taking (\S+) could not be taken, and going back to (\S+) was refused by git\. Nothing was recreated\. A "
     r"session must look at `git status` and `dgo follow clear`\.",
     r"לא היה אפשר לקחת גיבוי לפני העדכון ל-\1, ו-git סירב לחזור ל-\2. שום שירות לא נוצר מחדש. סשן צריך לבדוק ב-`git status` "
     r"ואז להריץ `dgo follow clear`."),
    (r"After taking (.*?), recreating the services whose code is mounted as a folder the take changed failed \((.*?)\): they run the "
     r"code from before it; the next cycle tries again\.",
     r"אחרי העדכון ל-\1 נכשלה יצירה מחדש של השירותים שתיקיית הקוד שלהם השתנתה (\2). הם רצים על הקוד הקודם, והסבב הבא ינסה שוב."),
    (r"After taking (.*?), recreating the services whose code is mounted as a folder the take changed left: (.*)\. The take is merged; "
     r"a session must look\.",
     r"אחרי העדכון ל-\1 נוצרו מחדש השירותים שתיקיית הקוד שלהם השתנתה, ואלה לא תקינים: \2. העדכון כבר מוזג; סשן צריך לבדוק."),
    (r"(\S+) took (\S+) (\S+) \((.*)\), but pushing it(?: through (.*?))? was refused; the next cycle pushes again\.",
     lambda m: f"{m[1]} עודכן ל-{m[2]} {m[3]} ({m[4]}), אבל הדחיפה שלו" + (f" דרך {m[5]}" if m[5] else "")
               + " נדחתה. הסבב הבא ידחוף שוב."),
    (r"DGO_FOLLOW=(\S+) is declared, but the office's own branch \(DGO_BRANCH\) is not: nothing is merged without it\.",
     r"DGO_FOLLOW=\1 מוצהר, אבל הענף של הלשכה (DGO_BRANCH) לא. בלעדיו שום דבר לא ממוזג."),
    (r"The checkout is on (\S+), not (\S+) \(DGO_BRANCH\)\. Nothing was merged\.",
     r"הקוד נמצא על הענף \1 ולא על \2 (DGO_BRANCH). שום דבר לא מוזג."),
    (r"DGO_FOLLOW_VIA names «(.*?)»: an office's own path is (\S+), starting with /\. Nothing was fetched\.",
     r"ב-DGO_FOLLOW_VIA כתוב «\1». הנתיב של לשכה הוא \2, והוא מתחיל ב-/. שום דבר לא הורד."),
    (r"DGO_FOLLOW_VIA=(.*?) is declared, but not the path of the repository on its git app \(DGO_FOLLOW_VIA_PATH=(\S+), or (\S+) for "
     r"one office\)\. Nothing was fetched\.",
     r"DGO_FOLLOW_VIA=\1 מוצהר, אבל הנתיב של המאגר ביישום ה-git שלו חסר (DGO_FOLLOW_VIA_PATH=\2, או \3 ללשכה אחת). שום דבר לא הורד."),
    (r"(\S+) here and (\S+) have each moved since they last met\. A session must join them; nothing was merged\.",
     r"הענף \1 כאן ו-\2 התקדמו כל אחד לכיוון שלו. סשן צריך לאחד אותם. שום דבר לא מוזג."),
]]


def hebrew(body):
    """The Hebrew of a notice's English body; the body itself when no row knows it."""
    text = body.strip()
    for pattern, he in ROWS:
        m = pattern.fullmatch(text)
        if m:
            return he(m) if callable(he) else m.expand(he)
    return body


# The titles follow.sh keeps say «המשרד»; the word people read is «הלשכה» (DGO-3947).
TITLES = [("המשרד מעודכן שוב", "הלשכה שוב מעודכנת"), ("המשרד התעדכן ל", "הלשכה התעדכנה ל"),
          ("המשרד מתעדכן שוב לבד", "הלשכה שוב מתעדכנת לבד"), ("המשרד לא התעדכן מ", "הלשכה לא התעדכנה מ"),
          ("המשרד עודכן אבל", "הלשכה עודכנה, אבל"), ("המשרד לא על הענף שלו", "הלשכה לא על הענף שלה"),
          ("הענף של המשרד", "הענף של הלשכה")]


def notice(n):
    """The notice as follow.sh built it, with the Hebrew body, the English one kept as its twin."""
    for old, new in TITLES:
        n["title"] = n["title"].replace(old, new)
    he = hebrew(n["body"])
    if he != n["body"]:
        n.setdefault("body_en", n["body"])
        n["body"] = he
    return n
