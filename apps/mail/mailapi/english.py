"""english — what the mail service says in Hebrew, in English, for an office whose language is English (DGO-3868).

Only the keys that carry a sentence of ours (SAYS) are put through the table, and whole two answers that are all ours: the
setup checklist and the list of providers. A subject, a sender, a label's or a mailbox's name is never in it. mailboxd's
refusals come through here too (it answers mailapi only). The engine is said.py; test_english.py reads the sources and
fails on a sentence it lacks.
"""
from __future__ import annotations

import os

import said

REGISTRY = os.environ.get("DGO_REGISTRY_DIR") or "/registry"
SAYS = ("error", "detail", "hint", "reason", "warning")

_AAAA, _AAAA_EN = "(נגזר מרשומת ה-AAAA)", "(taken from the AAAA record)"
# a record that is right and not yet everywhere (mailsetup._propagating_detail), with its time in it
_RIGHT = "הרשומה מוגדרת נכון — חלק משרתי ה-DNS בעולם עדיין מחזירים את הערך הקודם מהמטמון שלהם. אין מה לתקן ואין צורך לפרסם שוב."
_RIGHT_EN = ("The record is set correctly — some of the world's DNS servers still answer the previous value from their cache. "
             "There is nothing to fix and no need to publish again.")

SAID = [
    # service.py, adapters.py, connections_api.py, connections_client.py, local_app.py, mailboxes.py
    ("שרת הדואר המקומי עדיין ללא פרופיל — האתחול טרם הושלם", "The local mail server has no profile yet — its start has not finished"),
    ("לתיבת דואר מקומית אין מצב מושהה. להפסקת גישה — סובב את הסיסמה או מחק את הפרופיל (הדואר נשמר).",
     "A local mailbox cannot be suspended. To stop access, change the password or delete the profile (the mail is kept)."),
    ("תיבת דואר מקומית", "Local mailbox"),
    ("שרת הדואר שמובנה במערכת. מחבר את התיבה הקיימת לקריאה — יצירת כתובת חדשה נעשית במסך „הוספת כתובת דואר בחברה”.",
     "The mail server built into the system. Connects the existing mailbox for reading — a new address is made on the "
     "screen “Add a company email address”."),
    ("מובנה — לא נדרש חיבור", "Built in — nothing to connect"),
    ("קריאת דואר, חיפוש, תוויות ושליחה בתוך התיבה המקומית.", "Read mail, search, label and send within the local mailbox."),
    ("החשבון שלך ב־Google. הדואר נשאר ב־Gmail; המערכת עובדת עליו ישירות דרך IMAP.",
     "Your Google account. The mail stays in Gmail; the system works on it directly over IMAP."),
    ("התחברות עם Google", "Sign in with Google"),
    ("קריאה, חיפוש, תוויות ושליחה בחשבון שתאשר.", "Read, search, label and send in the account you approve."),
    ("נפתח חלון של Google. אחרי האישור החשבון נבדק ונפתח כאן — גם ה־Gmail וגם ה־Drive שלו. אפשר לסגור את החלון בכל שלב: לא ייווצר חיבור.",
     "A Google window opens. After you approve, the account is checked and opens here — both its Gmail and its Drive. You "
     "can close the window at any step: no connection is made."),
    ("סיסמת יישום", "App password"),
    ("קריאה, חיפוש, תוויות ושליחה — בלי חלון אישור.", "Read, search, label and send — without a consent window."),
    ("דורש אימות דו־שלבי פעיל בחשבון Google, ואז יצירת סיסמת יישום בת 16 תווים. הזן את כתובת המייל המלאה ואת הסיסמה שנוצרה.",
     "Needs 2-step verification turned on in the Google account, then an app password of 16 characters. Enter the full "
     "email address and the password you made."),
    ("החשבון שנבחר ({}) אינו קיים יותר. בחר חשבון אחר או חבר אותו מחדש.",
     "The chosen account ({}) no longer exists. Choose another account or connect it again."),
    ("לא ניתן לאמת את החשבון שנבחר ({}): {}", "The chosen account cannot be verified ({}): {}"),
    ("אין עדיין חשבון דואר מוגדר בפריסה הזו — פרופילי שרת הדואר המקומי נוצרים ברקע. (no mail profile exists yet: the engine bootstrap has not completed a pass)",
     "No mail account is set up here yet — the local mail server's profiles are being made in the background. (no mail "
     "profile exists yet: the engine bootstrap has not completed a pass)"),
    ("חיבור שאינו זמין", "A connection that is not available"),
    ("חשבון של שרת הדואר המקומי נוצר במסך תיבות הדואר, לא כאן — יצירת תיבה יוצרת גם את החיבור שלה.",
     "An account of the local mail server is made on the mailboxes screen, not here — making a mailbox makes its "
     "connection too."),
    ("זהו פרופיל של שרת הדואר המקומי. הסרה נעשית במסך תיבות הדואר (מחיקת התיבה מסירה גם את החיבור); התיבה עצמה נשמרת על הדיסק.",
     "This is a profile of the local mail server. It is removed on the mailboxes screen (deleting the mailbox removes the "
     "connection too); the mailbox itself is kept on the disk."),
    ("שרת הדואר דחה את ההודעה. עותק נשמר בתיבה.", "The mail server refused the message. A copy was kept in the mailbox."),
    ("התקבל אצל שרת הדואר להעברה. מסירה סופית מתועדת ביומן הדואר.",
     "The mail server took the message to pass on. The final delivery is written in the mail log."),
    ("שירות תיבות הדואר אינו זמין", "The mailboxes service is not available"),
    # flowtell.py
    ("נשלח מייל · {} נמענים", "Mail sent · {} recipients"),
    ("נשלח מייל", "Mail sent"),
    ("שליחת מייל נכשלה", "Sending mail failed"),
    ("הודעה נשמרה בתיבה", "A message was saved in the mailbox"),
    ("שמירת הודעה בתיבה נכשלה", "Saving a message in the mailbox failed"),
    # mailsetup.py
    *[(_RIGHT + f" מטמוני DNS מתרעננים לכל היותר בתוך ה-TTL של הרשומה (כאן {he}); בדרך כלל דקות עד שעות ספורות." + aaaa,
       _RIGHT_EN + f" DNS caches refresh at most within the record's TTL (here {en}); usually minutes to a few hours." + aaaa_en)
      for he, en in (("{} שניות", "{} seconds"), ("כ-{} דקות", "about {} minutes"), ("כ-{} שעות", "about {} hours"))
      for aaaa, aaaa_en in (("", ""), (" " + _AAAA, " " + _AAAA_EN))],
    (_RIGHT + " מטמוני DNS מתרעננים לכל היותר בתוך ה-TTL של הרשומה — בדרך כלל דקות עד שעות ספורות.",
     _RIGHT_EN + " DNS caches refresh at most within the record's TTL — usually minutes to a few hours."),
    ("תיבת הדואר המקומית", "The local mailbox"),
    ("השרת המקומי עונה ותיבת הדואר פעילה.", "The local server answers and the mailbox works."),
    ("שרת הדואר המקומי אינו עונה: {}", "The local mail server does not answer: {}"),
    ("לא ידוע", "unknown"),
    ("בדוק שהשירות mailserver רץ ותקין.", "Check that the mailserver service is running and healthy."),
    ("תיבות דואר בדומיין", "Mailboxes at the domain"),
    ("קיימת תיבת דואר אחת. הוספת תיבה נוספת אינה דורשת שום שינוי ב-DNS — הרשומות של הדומיין כבר מכסות כל כתובת בו.",
     "There is one mailbox. Adding another needs no change in DNS — the domain's records already cover every address in it."),
    ("קיימות {} תיבות דואר. הוספת תיבה נוספת אינה דורשת שום שינוי ב-DNS — הרשומות של הדומיין כבר מכסות כל כתובת בו.",
     "There are {} mailboxes. Adding another needs no change in DNS — the domain's records already cover every address in it."),
    ("לא ניתן לקרוא את רשימת התיבות כרגע.", "The list of mailboxes cannot be read right now."),
    ("לא הוגדרה אף תיבת דואר.", "No mailbox is set up."),
    ("שירות ניהול התיבות (mailboxd) אינו עונה.", "The mailboxes service (mailboxd) does not answer."),
    ("הוסף תיבה במסך ניהול תיבות הדואר.", "Add a mailbox on the mailboxes screen."),
    ("מפתח החתימה (DKIM)", "The signing key (DKIM)"),
    ("לא נוצר מפתח חתימה עבור {}. השירות ישלח דואר לא חתום, שסביר שייחסם.",
     "No signing key was made for {}. The service will send unsigned mail, which is likely to be blocked."),
    ("הפעל מחדש את שירות המייל — המפתח נוצר אוטומטית באתחול.", "Restart the mail service — the key is made automatically when it starts."),
    ("קיים מפתח חתימה פרטי עבור {} (מזהה: {}).", "There is a private signing key for {} (selector: {})."),
    ("דואר ציבורי", "Public mail"),
    ("ההתקנה משתמשת בדומיין מקומי ({}), ולכן אינה יכולה לקבל או לשלוח דואר מהאינטרנט. כל השאר עובד: דואר פנימי, חיפוש, תוויות ואוטומציות.",
     "This installation uses a local domain ({}), so it cannot receive or send mail over the internet. Everything else "
     "works: internal mail, search, labels and automations."),
    ("כדי לפתוח דואר ציבורי, הגדר MAIL_DOMAIN ו-MAIL_FQDN לדומיין אמיתי ופרסם את הרשומות.",
     "To open public mail, set MAIL_DOMAIN and MAIL_FQDN to a real domain and publish the records."),
    ("רשומת MX", "MX record"),
    ("לא ניתן לבדוק: {}", "Cannot be checked: {}"),
    ("שרתי דואר אחרים שולחים אליך לפי רשומה זו.", "Other mail servers send to you by this record."),
    ("כתובת השרת (A)", "The server's address (A)"),
    ("לא ידועה כתובת ה-IP הציבורית של השרת.", "The server's public IP address is not known."),
    ("הגדר MAIL_PUBLIC_IP בקובץ הסביבה.", "Set MAIL_PUBLIC_IP in the environment file."),
    ("השם {} חייב להצביע על שרת זה.", "The name {} must point to this server."),
    ("רשומת SPF", "SPF record"),
    ("השרת מורשה לשלוח בשם הדומיין.", "The server is allowed to send in the domain's name."),
    ("קיימת רשומת SPF שאינה כוללת את השרת הזה.", "There is an SPF record, and it does not include this server."),
    ("ללא SPF, נמענים רבים יסמנו את הדואר כספאם.", "Without SPF, many recipients will mark the mail as spam."),
    ("פרסום מפתח DKIM", "DKIM key published"),
    ("המפתח שפורסם תואם למפתח שבו השרת חותם.", "The published key matches the key the server signs with."),
    ("המפתח שפורסם אינו תואם למפתח של השרת — כל החתימות ייכשלו.",
     "The published key does not match the server's key — every signature will fail."),
    ("המפתח קיים בשרת אך טרם פורסם ב-DNS, ולכן החתימה אינה נבדקת.",
     "The key is on the server but not yet published in DNS, so the signature cannot be checked."),
    ("פרסום מפתח DKIM — {}", "DKIM key published — {}"),
    ("לא נוצר מפתח חתימה עבור {}, ולכן דואר שנשלח ממנו יוצא לא חתום.",
     "No signing key was made for {}, so mail sent from it goes out unsigned."),
    ("הרץ מחדש את היישום (dgo update mail) — mailserver-init יוצר את המפתח באתחול, לכל דומיין שהלשכה משרתת.",
     "Run the app again (dgo update mail) — mailserver-init makes the key when it starts, for every domain the DGO serves."),
    ("המפתח שפורסם תואם למפתח שבו השרת חותם על דואר מ-{}.", "The published key matches the key the server signs mail from {} with."),
    ("המפתח שפורסם אינו תואם למפתח של השרת — כל החתימות מדומיין זה ייכשלו.",
     "The published key does not match the server's key — every signature from this domain will fail."),
    ("המפתח קיים בשרת אך טרם פורסם ב-DNS, ולכן דואר מ-{} יוצא עם חתימה שאיש אינו יכול לאמת — וזה מה שדוחף אותו לספאם.",
     "The key is on the server but not yet published in DNS, so mail from {} goes out with a signature nobody can verify — "
     "which is what pushes it into spam."),
    ("רשומת DMARC", "DMARC record"),
    ("מגדירה מה יעשה נמען כאשר בדיקה נכשלת, ומשפרת את אמון השולח.",
     "Says what a recipient does when a check fails, and raises the trust in the sender."),
    ("לא ניתן לבדוק את השם ההפוך: {}", "The reverse name cannot be checked: {}"),
    ("שם הפוך תקין — גורם מרכזי באמון מול Gmail.", "The reverse name is right — a main part of Gmail's trust."),
    ("השם ההפוך אינו תואם לשם השרת; חלק מהנמענים ידחו את הדואר.",
     "The reverse name does not match the server's name; some recipients will refuse the mail."),
    ("לא הוגדר שם הפוך לכתובת השרת.", "No reverse name is set for the server's address."),
    ("שם הפוך (PTR)", "Reverse name (PTR)"),
    ("נקבע אצל ספק השרת (Hostinger/VPS) בהגדרות ה-rDNS של הכתובת, ולא אצל רשם הדומיין.",
     "Set at the server's provider (Hostinger/VPS), in the address's rDNS settings, not at the domain registrar."),
    ("שליחה ב-IPv6", "Sending over IPv6"),
    ("השרת מוגדר לשלוח גם ב-IPv6, אך כתובת ה-IPv6 שלו אינה ידועה — לא ניתן לאמת PTR ו-SPF עבורה.",
     "The server is set to send over IPv6 too, but its IPv6 address is not known — its PTR and SPF cannot be verified."),
    ("הגדר MAIL_PUBLIC_IP6, או החזר את השליחה ל-IPv4 בלבד (MAIL_INET_PROTOCOLS=ipv4).",
     "Set MAIL_PUBLIC_IP6, or return sending to IPv4 only (MAIL_INET_PROTOCOLS=ipv4)."),
    ("לא ניתן לבדוק את השם ההפוך ל-IPv6: {}", "The reverse name for IPv6 cannot be checked: {}"),
    ("שם הפוך תקין גם ב-IPv6.", "The reverse name is right over IPv6 too."),
    ("השם ההפוך של כתובת ה-IPv6 אינו תואם לשם השרת — Gmail דוחה דואר IPv6 כזה, ולא רק מסמן אותו כספאם.",
     "The IPv6 address's reverse name does not match the server's name — Gmail refuses such IPv6 mail, it does not only "
     "mark it as spam."),
    ("לא הוגדר שם הפוך לכתובת ה-IPv6.", "No reverse name is set for the IPv6 address."),
    (_AAAA, _AAAA_EN),
    ("שם הפוך ל-IPv6 (PTR)", "Reverse name for IPv6 (PTR)"),
    ("נקבע אצל ספק השרת ב-rDNS של כתובת ה-IPv6 — רשומה נפרדת מזו של ה-IPv4. אם אין גישה להגדיר אותה, החזר את השליחה ל-IPv4 בלבד (MAIL_INET_PROTOCOLS=ipv4).",
     "Set at the server's provider, in the IPv6 address's rDNS — a record apart from the IPv4 one. If you cannot set it, "
     "return sending to IPv4 only (MAIL_INET_PROTOCOLS=ipv4)."),
    ("SPF עבור IPv6", "SPF for IPv6"),
    ("כתובת ה-IPv6 מורשית לשלוח בשם הדומיין.", "The IPv6 address is allowed to send in the domain's name."),
    ("רשומת ה-SPF אינה מכסה את כתובת ה-IPv6 של השרת. מנגנוני mx/a מכסים IPv6 רק אם פורסמה רשומת AAAA.",
     "The SPF record does not cover the server's IPv6 address. The mx/a mechanisms cover IPv6 only when an AAAA record is "
     "published."),
    ("שרת ה-SMTP מגיב", "The SMTP server answers"),
    ("Postfix מאזין ומקבל חיבורים בתוך המערכת.", "Postfix listens and takes connections inside the system."),
    ("שירות ה-mailserver אינו עונה על פורט 25.", "The mailserver service does not answer on port 25."),
    ("יציאה לאינטרנט (פורט 25)", "Way out to the internet (port 25)"),
    ("נדרש כדי לשלוח דואר לשרתים אחרים.", "Needed to send mail to other servers."),
    ("הרשת חוסמת יציאה בפורט 25 — לא ניתן לשלוח דואר החוצה. ספקי ענן רבים חוסמים זאת כברירת מחדל.",
     "The network blocks port 25 on the way out — mail cannot be sent outside. Many cloud providers block it by default."),
    ("בקש מספק השרת לפתוח יציאה בפורט 25, או השתמש ב-relay חיצוני.",
     "Ask the server's provider to open port 25 on the way out, or use an outside relay."),
    # profiles.py
    ("ניהול תיבות דואר מחייב לפעול כפרופיל של שרת הדואר המקומי. בחר חשבון מקומי בסרגל החשבונות ונסה שוב.",
     "Managing mailboxes takes a profile of the local mail server. Choose a local account in the accounts bar and try again."),
    ("הפרופיל {} אינו מנהל ואינו רשאי לנהל פרופילים אחרים.", "The profile {} is not an administrator and may not manage other profiles."),
    ("{} הוא המנהל האחרון — הורדתו יהפוך את ניהול הפרופילים לבלתי נגיש.",
     "{} is the last administrator — taking the role away would leave nobody able to manage the profiles."),
    ("{} הוא המנהל האחרון — מחיקתו יהפוך את ניהול הפרופילים לבלתי נגיש.",
     "{} is the last administrator — deleting it would leave nobody able to manage the profiles."),
    ("שם תיבה נדרש", "A mailbox name is needed"),
    ("מזהה חשבון הלשכה אינו תקין", "The DGO account's id is not valid"),
    ("התיבה שלך נוצרת ברגע זה. נסו שוב בעוד רגע.", "Your mailbox is being made right now. Try again in a moment."),
    ("התיבה של החשבון הזה הוסרה, ואינה נוצרת מחדש מעצמה.", "This account's mailbox was removed, and is not made again by itself."),
    ("שם המשתמש {} אינו יכול להיות כתובת מייל, ולא נוצרה תיבה", "The user name {} cannot be an email address, and no mailbox was made"),
    ("הכתובת {} כבר שייכת לתיבה אחרת בלשכה. היא לא נמסרת לחשבון אחר, ולא נוצרה תיבה",
     "The address {} already belongs to another mailbox in the DGO. It is not given to another account, and no mailbox was made"),
    ("הכתובת {} כבר קיימת בשרת הדואר. היא לא נמסרת לחשבון אחר, ולא נוצרה תיבה",
     "The address {} already exists on the mail server. It is not given to another account, and no mailbox was made"),
    ("התיבה {} נוצרה, והחיבור אליה יושלם בפתיחה הבאה", "The mailbox {} was made, and its connection will be finished the next time it opens"),
    ("המייל עודכן אך לא ניתן היה לעדכן את הכספת — הפרופיל ייתוקן בריצה הבאה",
     "The mailbox was updated, but the vault could not be — the profile will be repaired on the next run"),
    ("שם תצוגה ריק", "The display name is empty"),
    # mailboxd.py, which mailapi hands on word for word
    ("הסיסמה קצרה מדי — לפחות {} תווים", "The password is too short — at least {} characters"),
    ("אין תיבה כזאת", "There is no such mailbox"),
    ("הצפנת הסיסמה נכשלה", "Encrypting the password failed"),
    # one domain, or a few: the «או» between them is ours only here (alone, it would be a word of a person's label)
    *[("הדומיין {} אינו של השרת הזה — תיבות נוצרות כאן רק ב-" + " או ".join(["{}"] * n),
       "The domain {} is not this server's — mailboxes are made here only at " + " or ".join(["{}"] * n)) for n in range(1, 6)],
    ("שם תיבה לא תקין — אותיות לטיניות קטנות, ספרות, נקודה, מקף וקו תחתון; בקצוות אות או ספרה",
     "The mailbox name is not valid — small Latin letters, digits, dots, hyphens and underscores; a letter or a digit at each end"),
    ("התיבה כבר קיימת", "The mailbox already exists"),
    ("לכתובת {} נשמר דואר של תיבה קודמת, ולכן היא לא נוצרת מחדש לחשבון אחר",
     "The mail of a previous mailbox is kept for the address {}, so it is not made again for another account"),
    ("לא נמחק — לא הוגדר מי התיבה הראשית (LOCALMAIL_USER), ולכן אי אפשר לוודא שהמחיקה בטוחה",
     "Not deleted — the main mailbox is not set (LOCALMAIL_USER), so there is no way to know that deleting is safe"),
    ("מגדירים את LOCALMAIL_USER ב-.env ומנסים שוב", "Set LOCALMAIL_USER in .env and try again"),
    ("התיבה הראשית אינה נמחקת", "The main mailbox is not deleted"),
    ("זה החשבון שבו יישום הדואר מתחבר לשרת; כדי להעבירו משנים את LOCALMAIL_USER ב-.env",
     "This is the account the mail app signs in to the server with; to move it, change LOCALMAIL_USER in .env"),
]


english = said.table(SAID)


def on() -> bool:
    return said.office_language(REGISTRY) == "en"


def words(v):
    """Words of ours: all of `v`, in English on an English office."""
    return said.walk(v, english) if on() else v


def answer(v):
    """A JSON answer: the values under SAYS in English on an English office, everything else as it was written."""
    return _answer(v) if on() else v


def _answer(v):
    if isinstance(v, dict):
        return {k: said.walk(x, english) if k in SAYS else _answer(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_answer(x) for x in v]
    return v
