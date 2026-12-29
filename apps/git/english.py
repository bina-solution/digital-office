"""english — what the git service says in Hebrew, in English, for an office whose language is English (DGO-3868).

The catalogue of providers is written in both languages already (accounts.py, `*_en`). Here are the refusals, the reasons
an account is not ready and the notes of an action: until now the screen of an English office put a general sentence of
its own in their place. Only keys that carry a sentence of ours (SAYS) go through the table: a repository, an issue, a
comment and a commit's message are the person's own. The engine is said.py; tests/test_english.py reads the sources and
fails on a sentence it lacks.
"""
from __future__ import annotations

import os

import said

REGISTRY = os.environ.get("DGO_REGISTRY_DIR") or "/registry"
SAYS = ("error", "local_repos_error", "reason", "note", "last_error", "vault_error", "hint")

_FORGE_ONLY = [("שינוי הגדרות של מאגר נתמך", "Changing a repository's settings"), ("עריכת תגובה נתמכת", "Editing a comment"),
               ("הגדרת סוד של מאגר נתמכת", "Setting a repository's secret"), ("הגדרת נושאים (topics) של מאגר נתמכת", "Setting a repository's topics"),
               ("פרסום טיוטת release נתמך", "Publishing a draft release"), ("העלאת קובץ ל-release נתמכת", "Uploading a file to a release"),
               ("הורדת קובץ מ-release נתמכת", "Downloading a release's file"), ("הרצה חוזרת של משימות נכשלות נתמכת", "Running failed jobs again"),
               ("עצירת הרצה נתמכת", "Stopping a run"), ("הפעלת workflow נתמכת", "Starting a workflow"),
               ("חיפוש release לפי תג (כולל טיוטא) נתמך", "Finding a release by its tag (a draft too)")]

SAID = [
    # accounts.py
    ("שירות החיבורים אינו זמין", "The connections service is not available"),
    ("הוולט החזיר תשובה שאינה JSON", "The vault returned an answer that is not JSON"),
    ("לא מחובר אף חשבון Git — חבר חשבון במסך „ניהול גרסאות”.", "No Git account is connected — connect one on the screen “Version control”."),
    ("לא נבחר חשבון פעיל — בחר חשבון במסך „ניהול גרסאות”.", "No active account is chosen — choose one on the screen “Version control”."),
    ("החשבון {} אינו קיים בוולט.", "The account {} is not in the vault."),
    ("לא ניתן לקרוא את סוד החשבון מהוולט.", "The account's secret cannot be read from the vault."),
    ("קוד בלבד (clone/push) — אין API לאימות; יאומת בפעולת ה-git הראשונה.", "Code only (clone/push) — no API to check it with; it is verified by the first git action."),
    ("פורג' מקומי: {}", "Local forge: {}"),
    ("חשבון", "Account"),
    # app.py
    ("שגיאה פנימית בטיפול בבקשה — הפרטים בלוג של השירות.", "An internal error while handling the request — the details are in the service's log."),
    ("החשבון אינו מאומת", "The account is not verified"),
    ("ספק לא מוכר: {}", "Unknown provider: {}"),
    ("שיטת חיבור לא מוכרת: {}", "Unknown way to connect: {}"),
    ("חסר שדה חובה: {}", "A required field is missing: {}"),
    ("שמירת החשבון בוולט נכשלה", "Saving the account in the vault failed"),
    ("חיבור לקוד בלבד — אין API לאימות; יאומת בפעולת ה-git הראשונה.", "A connection for code only — no API to check it with; it is verified by the first git action."),
    ("חסר repo.", "repo is missing."),
    ("המאגר לא נמצא או שאין אליו גישה.", "The repository was not found, or there is no access to it."),
    ("ניהול גרסאות", "Version control"),
    ("חסרים source_account ו-repo.", "source_account and repo are missing."),
    ("הסנכרון הראשון רץ ברקע — המאגר יופיע בפורג' תוך כדי.", "The first sync runs in the background — the repository appears in the forge meanwhile."),
    ("מראה כזו אינה רשומה.", "No such mirror is listed."),
    ("הסנכרון רץ ברקע — מצב ההתקדמות ב-GET /api/mirrors.", "The sync runs in the background — its progress is at GET /api/mirrors."),
    ("צריך on=1 (השהיה) או on=0 (הפעלה) — בלי ערך אין שינוי.", "on=1 (pause) or on=0 (resume) is needed — without a value nothing changes."),
    ("התזמון הופסק — סנכרון ידני ימשיך לעבוד.", "The schedule is paused — a manual sync keeps working."),
    ("התזמון חזר לפעול.", "The schedule is back on."),
    ("החיבור הזה הוא קוד בלבד (clone/push) ואינו תומך בפעולות API.", "This connection is for code only (clone/push) and does not support API actions."),
    ("החשבון מוגדר לקריאה בלבד — הפעולה נדחתה.", "The account is set to read only — the action was refused."),
    ("חסר שדה: {}", "A field is missing: {}"),
    ("המאגר נכתב בדיוק owner/name.", "A repository is written exactly as owner/name."),
    ("מתג (has_…) הוא true או false.", "A switch (has_…) is true or false."),
    ("{} הוא טקסט שאינו ריק.", "{} is a text that is not empty."),
    ("אין מה לשנות: {}", "Nothing to change: {}"),
    ("שם הסוד: אותיות A-Z, ספרות וקו תחתון, לא ספרה בראשו, לא GITHUB_ בתחילתו, ועד 100 תווים.", "A secret's name: letters A-Z, digits and underscores, not starting with a digit or with GITHUB_, up to 100 characters."),
    ("value הוא טקסט שאינו ריק.", "value is a text that is not empty."),
    ("ערך הסוד גדול מ-48 KB, המגבלה של GitHub.", "The secret's value is larger than 48 KB, GitHub's limit."),
    ("topics היא רשימה; כל נושא באותיות a-z, ספרות ומקף, לא מקף בראשו, ועד 50 תווים.", "topics is a list; each topic in letters a-z, digits and hyphens, not starting with a hyphen, up to 50 characters."),
    ("עד {} נושאים למאגר, המגבלה של GitHub.", "Up to {} topics for a repository, GitHub's limit."),
    ("חסר שדה: content", "A field is missing: content"),
    ("חסר שדה: content_b64", "A field is missing: content_b64"),
    ("issue חייב להיות מספר", "issue must be a number"),
    ("comment חייב להיות מספר", "comment must be a number"),
    ("body חייב להיות טקסט", "body must be a text"),
    ("make_latest הוא true, false או legacy.", "make_latest is true, false or legacy."),
    ("הקובץ גדול מ-{} MB.", "The file is larger than {} MB."),
    ("שם הקובץ: אותיות לטיניות, ספרות ו- . _ + - בלבד.", "A file's name: only Latin letters, digits and . _ + -"),
    ("content_b64 אינו base64 תקין בשורה אחת (base64 -w0).", "content_b64 is not valid base64 on one line (base64 -w0)."),
    ("הקובץ ריק או גדול מ-{} MB.", "The file is empty or larger than {} MB."),
    ("replace הוא true או false.", "replace is true or false."),
    ("run הוא מספר", "run is a number"),
    ("הסנכרון רץ ברקע — מצב ההתקדמות ב-listMirrors.", "The sync runs in the background — its progress is in listMirrors."),
    ("הסוכן משתמש בכתובת הזו כמו בכל remote — הטוקן מוזרק בצד השרת ואינו נדרש.", "An agent uses this address as any remote — the token is added on the server's side and is not needed."),
    # credentials.py
    ("רכיב PyJWT חסר בתמונה — אין אפשרות להנפיק טוקן של GitHub App.", "PyJWT is missing from the image — a GitHub App token cannot be issued."),
    ("חסרים app_id או private_key של ה-GitHub App.", "The GitHub App's app_id or private_key is missing."),
    ("מפתח ה-private_key של ה-GitHub App אינו תקין (צריך PEM בפורמט RSA).", "The GitHub App's private_key is not valid (an RSA key in PEM is needed)."),
    ("לא ניתן לקרוא את רשימת ההתקנות של ה-GitHub App.", "The GitHub App's list of installations cannot be read."),
    ("ל-GitHub App אין התקנות — יש להתקין אותו על חשבון/ארגון.", "The GitHub App has no installations — install it on an account or an organization."),
    ("הנפקת טוקן ההתקנה נכשלה.", "Issuing the installation's token failed."),
    ("GitHub לא החזיר טוקן התקנה.", "GitHub returned no installation token."),
    ("טוקן התקנה זמני (שעה) — מונפק מחדש אוטומטית.", "A temporary installation token (an hour) — issued again automatically."),
    ("חידוש טוקן ה-OAuth של GitHub נכשל.", "Renewing GitHub's OAuth token failed."),
    ("חידוש ה-OAuth לא החזיר access_token.", "The OAuth renewal returned no access_token."),
    ("חידוש טוקן ה-OAuth של GitLab נכשל.", "Renewing GitLab's OAuth token failed."),
    ("חסר טוקן לחשבון הזה.", "This account has no token."),
    ("מארח Git כללי — קוד (clone/push) בלבד, בלי API.", "A general Git host — code (clone/push) only, no API."),
    ("לחשבון הפורג' המקומי אין טוקן שמור בוולט — הרץ שוב את apps/git/hooks/prepare כדי להנפיק אחד.", "The local forge's account has no token in the vault — run apps/git/hooks/prepare again to issue one."),
    ("אין תמיכה בספק {}.", "The provider {} is not supported."),
    ("בחשבון GitHub אין טוקן שמור.", "The GitHub account has no saved token."),
    ("בחשבון GitLab אין טוקן שמור.", "The GitLab account has no saved token."),
    ("Deploy token דורש גם שם משתמש וגם טוקן.", "A deploy token needs both a username and a token."),
    ("Deploy token: clone/push לפי ההרשאה שהוקצתה לו; אין גישת API.", "Deploy token: clone/push as it is allowed; no API access."),
    # mirrors.py
    ("הפורג' המקומי אינו מקור למראה — מאגר מקומי הוא פשוט מאגר מקומי.", "The local forge is not a source for a mirror — a local repository is simply a local repository."),
    ("צורת המאגר צריכה להיות owner/repo.", "A repository is written as owner/repo."),
    ("המאגר הזה כבר רשום כמראה.", "This repository is already listed as a mirror."),
    ("לא ניתן למחוק את המאגר בפורג': {}", "The repository in the forge cannot be deleted: {}"),
    ("הסרת המראה נעצרה: לא הצלחתי למחוק את המאגר בפורג' ({}).", "Removing the mirror stopped: the repository in the forge could not be deleted ({})."),
    ("שגיאה לא צפויה", "an unexpected error"),
    ("שירות החיבורים אינו זמין ({}).", "The connections service is not available ({})."),
    ("הפורג' המקומי עדיין אינו מחובר — הרץ את apps/git/hooks/prepare.", "The local forge is not connected yet — run apps/git/hooks/prepare."),
    ("חשבון הפורג' {} אינו קיים.", "The forge account {} does not exist."),
    ("סנכרון אחר של מראות רץ כעת — נסה שוב בעוד רגע.", "Another mirror sync is running now — try again in a moment."),
    ("אין מספיק מקום פנוי לסנכרון ({}MB פנויים, המינימום {}MB).", "There is not enough free space to sync ({}MB free, the minimum is {}MB)."),
    ("חשבון המקור אינו זמין: {}", "The source account is not available: {}"),
    ("חשבון הפורג' אינו זמין: {}", "The forge account is not available: {}"),
    ("המשיכה מהמקור נכשלה ({}): {}", "Fetching from the source failed ({}): {}"),
    ("ההעתקה מהפורג' לא הייתה זמינה: {}", "the copy from the forge was not available: {}"),
    ("המאגר גדול מהתקרה ({}MB מול {}MB) — המראה לא נוצרה.", "The repository is over the limit ({}MB against {}MB) — the mirror was not made."),
    ("הדחיפה לפורג' נכשלה: {}", "Pushing to the forge failed: {}"),
    ("הסנכרון חרג מהזמן שהוקצב ({}s) — המאגר כנראה גדול מדי למכונה הזו.", "The sync ran over its time ({}s) — the repository is probably too large for this machine."),
    ("כשל לא צפוי בסנכרון.", "An unexpected failure in the sync."),
    ("הסנכרון נכשל לפני שדיווח — הפרטים בלוג של השירות.", "The sync failed before it reported — the details are in the service's log."),
    ("מראה של {} ({})", "A mirror of {} ({})"),
    ("לא הצלחתי ליצור את המאגר בפורג' ({}).", "The repository could not be made in the forge ({})."),
    # bootstrap.py
    ("הפורג' דחה את הטוקן (HTTP {}).", "The forge refused the token (HTTP {})."),
    ("לא נוצר עדיין חשבון לפורג' המקומי.", "The local forge has no account yet."),
    ("הוולט לא מסר את סוד החשבון.", "The vault did not hand over the account's secret."),
    ("החשבון קיים בוולט בלי טוקן.", "The account is in the vault without a token."),
    ("לא ניתן להגיע לפורג': {}", "The forge cannot be reached: {}"),
    ("הטוקן השמור אינו עובד: {}", "The saved token does not work: {}"),
    ("לא התקבלה סיסמה.", "No password came."),
    ("אין חשבון פורג' בוולט.", "There is no forge account in the vault."),
    ("עדכון הסוד בוולט נכשל: {}", "Updating the secret in the vault failed: {}"),
    ("לא התקבל טוקן מהפורג'.", "No token came from the forge."),
    ("שמירת החשבון בוולט נכשלה: {}", "Saving the account in the vault failed: {}"),
    ("לא התקבל JSON ב-stdin.", "No JSON came on stdin."),
    ("לא ניתן להגיע לפורג'.", "The forge cannot be reached."),
    # proxy.py
    ("ספק לא מוכר בכתובת: {}", "Unknown provider in the address: {}"),
    ("החשבון {} אינו חשבון {}.", "The account {} is not a {} account."),
    ("נתיב מאגר לא תקין.", "The repository's path is not valid."),
    ("החשבון מוגדר לקריאה בלבד — דחיפה נדחתה.", "The account is set to read only — the push was refused."),
    ("לא ניתן להגיע לספק.", "The provider cannot be reached."),
    ("הספק דחה את האימות (HTTP {}) עבור {}.", "The provider refused the sign-in (HTTP {}) for {}."),
    ("אין תמיכה בספק {} בפרוקסי.", "The proxy does not support the provider {}."),
    # repoindex.py
    ("קוד בלבד (clone/push) — אין API לרשימת מאגרים", "Code only (clone/push) — no API for a list of repositories"),
    # adapters/base.py
    ("הבקשה נדחתה על ידי הספק", "The provider refused the request"),
    ("הטוקן של החשבון אינו תקף או שפג תוקפו", "The account's token is not valid, or has expired"),
    ("לטוקן אין הרשאה לפעולה הזו", "The token has no permission for this action"),
    ("לא נמצא — ייתכן שהמאגר או הפריט לא קיים, או שלטוקן אין גישה אליו", "Not found — the repository or the item may not exist, or the token has no access to it"),
    ("הפעולה חסומה כרגע על ידי הספק (למשל מיזוג שאינו אפשרי במצב הנוכחי)", "The provider blocks this action now (for example, a merge that is not possible in the present state)"),
    ("הנתונים השתנו מאז הקריאה — יש לרענן ולנסות שוב", "The data changed since it was read — refresh and try again"),
    ("התכונה מבוטלת במאגר הזה (למשל issues כבויים)", "The feature is off in this repository (for example, issues are off)"),
    ("הנתונים לא עברו ולידציה אצל הספק", "The provider did not accept the data"),
    ("חריגה ממכסת הקריאות של הספק — יש להמתין ולנסות שוב", "Over the provider's quota of calls — wait and try again"),
    ("הספק החזיר שגיאה (HTTP {})", "The provider returned an error (HTTP {})"),
    ("הטוקן נדחה על ידי הספק — יש לחדש את הטוקן ולעדכן את החשבון במסך „גיט”.", "The provider refused the token — renew it and update the account on the screen “Git”."),
    ("לטוקן אין הרשאה לפעולה הזו. בדוק את ה-scopes: GitHub צריך repo (ו-delete_repo למחיקה, Administration ליצירת מאגר ב-fine-grained); GitLab צריך api.",
     "The token has no permission for this action. Check its scopes: GitHub needs repo (and delete_repo to delete, Administration to create a repository with a fine-grained token); GitLab needs api."),
    ("לא נמצא: ייתכן שהמאגר או הפריט אינו קיים, או שהטוקן אינו מורשה אליו.", "Not found: the repository or the item may not exist, or the token is not allowed to reach it."),
    ("הספק הגביל את קצב הקריאות (rate limit) — יש להמתין מעט ולנסות שוב.", "The provider limited the rate of calls (rate limit) — wait a little and try again."),
    ("צורת המאגר צריכה להיות owner/repo (או group/subgroup/repo ב-GitLab).", "A repository is written as owner/repo (or group/subgroup/repo in GitLab)."),
    # adapters: forge, github, gitlab
    *[(f"{he} כרגע רק ב-GitHub.", f"{en} is supported only on GitHub for now.") for he, en in _FORGE_ONLY],
    ("בחשבון הפורג' המקומי אין טוקן שמור — יש להריץ שוב את apps/git/hooks/prepare כדי להנפיק טוקן, או להדביק טוקן של המשתמש במסך „גיט”.",
     "The local forge's account has no saved token — run apps/git/hooks/prepare again to issue one, or paste the user's token on the screen “Git”."),
    ("לא ניתן להגיע לפורג' בכתובת {}.", "The forge cannot be reached at {}."),
    ("הפורג' החזיר תשובה שאינה JSON.", "The forge returned an answer that is not JSON."),
    ("חשבון admin בפורג' המקומי — יכול ליצור משתמשים, ארגונים וטוקנים.", "An admin account in the local forge — it can create users, organizations and tokens."),
    ("מחיקת מאגר בפורג' היא מיידית ובלתי הפיכה.", "Deleting a repository in the forge is immediate and cannot be undone."),
    ("{} הוא תיקייה, לא קובץ.", "{} is a folder, not a file."),
    ("הקובץ {} כבר קיים במאגר — כדי לעדכן אותו צריך לקרוא אותו קודם (getFile) ולשלוח את ה-sha שקיבלת.", "The file {} is already in the repository — to update it, read it first (getFile) and send the sha you got."),
    ("התוויות שלא נמצאו ולא נוצרו: {} — ה-issue נוצר בלעדיהן.", "Labels that were not found and not created: {} — the issue was created without them."),
    ("התוויות שלא נמצאו ולא נוצרו: {}.", "Labels that were not found and not created: {}."),
    ("לא צוין מה לשנות ב-issue.", "Nothing was named to change in the issue."),
    ("ל-Forgejo אין שדה draft ביצירת PR — הטיוטא מסומנת בקידומת Draft: בשם; ה-PR נוצר ללא הקידומת.", "Forgejo has no draft field when a PR is created — a draft is marked by the prefix Draft: in its name; the PR was created without the prefix."),
    ("הטיוטא מסומנת בקידומת בשם ה-PR (אין שדה draft ב-API).", "The draft is marked by a prefix in the PR's name (the API has no draft field)."),
    ("שיטת המיזוג {} אינה מוכרת ל-Forgejo — בוצע מיזוג merge רגיל. האפשרויות: merge, squash, rebase.", "Forgejo does not know the merge method {} — a plain merge was made. The options: merge, squash, rebase."),
    ("verdict חייב להיות approve | request_changes | comment.", "verdict must be approve | request_changes | comment."),
    ("לא נמצא release לתג {}.", "No release was found for the tag {}."),
    ("התג נשאר במאגר — מחיקת release אינה מוחקת את התג.", "The tag stays in the repository — deleting a release does not delete its tag."),
    ("החיבור הזה אינו תומך ב-API (קוד בלבד).", "This connection does not support the API (code only)."),
    ("הגבלת הכתיבה של GitHub (80 בדקה, 500 בשעה) — אפשר לנסות שוב בעוד דקה אחת.", "GitHub's limit on writing (80 a minute, 500 an hour) — it can be tried again in one minute."),
    ("הגבלת הכתיבה של GitHub (80 בדקה, 500 בשעה) — אפשר לנסות שוב בעוד {} דקות.", "GitHub's limit on writing (80 a minute, 500 an hour) — it can be tried again in {} minutes."),
    ("לא ניתן להגיע ל-{}.", "{} cannot be reached."),
    ("הספק החזיר תשובה שאינה JSON.", "The provider returned an answer that is not JSON."),
    ("GitHub App: ההרשאות נקבעות בהתקנה, וטוקן ההתקנה מונפק מחדש בכל שעה.", "GitHub App: the permissions are set by the installation, and its token is issued again every hour."),
    ("המחיקה ב-GitHub מיידית ובלתי הפיכה.", "Deleting on GitHub is immediate and cannot be undone."),
    ("GitHub לא החיל: {}", "GitHub did not apply: {}"),
    ("GitHub לא החזיר את המפתח הציבורי של הסודות במאגר.", "GitHub did not return the public key of the repository's secrets."),
    ("המפתח הציבורי שהחזיר GitHub אינו מפתח Curve25519 תקף.", "The public key GitHub returned is not a valid Curve25519 key."),
    ("GitHub לא החיל את הנושאים (topics) כפי שנשלחו.", "GitHub did not apply the topics as they were sent."),
    ("לא נמצא הענף {} במאגר.", "The branch {} was not found in the repository."),
    ("התגובה נכתבה בידי {}, ולא בידי החשבון הזה — היא לא שונתה.", "The comment was written by {}, not by this account — it was not changed."),
    ("חשבון לא ידוע", "an unknown account"),
    ("לתג {} יש {} releases ({}) — לא נבחר אחד מהם.", "The tag {} has {} releases ({}) — none of them was chosen."),
    ("GitHub השאיר את ה-release של {} טיוטא.", "GitHub left the release of {} a draft."),
    ("שם הקובץ חסר או מכיל «/».", "The file's name is missing or holds «/»."),
    ("ב-release של {} כבר יש קובץ בשם {} — replace כדי להחליף.", "The release of {} already has a file named {} — use replace to replace it."),
    ("GitHub לא נתן כתובת העלאה ל-release של {}.", "GitHub gave no upload address for the release of {}."),
    ("כתובת ההעלאה של {} אינה של {}.", "The upload address of {} is not {}'s."),
    ("GitHub לא מחזיק את {} כפי שנשלח ({} בתים).", "GitHub does not hold {} as it was sent ({} bytes)."),
    ("GitHub לא קרא לקובץ החדש {}.", "GitHub did not name the new file {}."),
    ("הגבלת הכתיבה של GitHub — אפשר לנסות שוב בעוד דקה.", "GitHub's limit on writing — it can be tried again in a minute."),
    ("ב-release של {} אין קובץ בשם {}.", "The release of {} has no file named {}."),
    ("{} גדול מ-{} MB — לא דרך הפעולה הזו.", "{} is larger than {} MB — not through this action."),
    ("{} הגיע חלקי: {} מתוך {} בתים.", "{} came in part: {} of {} bytes."),
    ("חיבור ה-Deploy token מאפשר קוד (clone/push) בלבד ואינו תומך ב-API של GitLab. לפעולות API חבר טוקן אישי/קבוצה/פרויקט עם scope api.",
     "A deploy token allows code (clone/push) only and does not support GitLab's API. For API actions connect a personal, group or project token with the api scope."),
    ("טוקן של פרויקט/קבוצה: אינו יכול ליצור פרויקטים או לראות אחרים.", "A project's or a group's token: it cannot create projects or see others."),
    ("לא נמצא namespace בשם {} בחשבון הזה.", "This account has no namespace named {}."),
    ("ב-GitLab המחיקה מדורגת (30 יום כברירת מחדל) ומחיקה סופית דורשת אדמין.", "GitLab deletes in stages (30 days by default), and a final deletion takes an admin."),
    ("שיוך משתמשים ב-GitLab מחייב מזהי משתמש (assignee_ids); השיוך לא בוצע.", "Assigning people on GitLab needs their user ids (assignee_ids); nobody was assigned."),
    ("הטיוטא ב-GitLab מסומנת בקידומת Draft: בשם ה-MR.", "On GitLab a draft is marked by the prefix Draft: in the MR's name."),
    ("שיטת המיזוג ב-GitLab היא הגדרה של הפרויקט (merge_method); הבקשה לא משנה אותה.", "On GitLab the merge method is the project's setting (merge_method); the request does not change it."),
    ("אישור ה-MR ב-GitLab דורש הרשאת approvals (Premium ב-gitlab.com).", "Approving an MR on GitLab needs the approvals permission (Premium on gitlab.com)."),
    ("לחשבון אין הרשאת approvals — נרשמה תגובה במקום אישור.", "The account has no approvals permission — a comment was written in place of an approval."),
    ("אין ב-GitLab בקשת שינויים: נרשמה תגובה, והמיזוג ייחסם רק אם הפרויקט דורש אישורים.", "GitLab has no request for changes: a comment was written, and the merge is blocked only if the project requires approvals."),
    ("ל-GitLab אין release טיוטא — ה-release נוצר מפורסם.", "GitLab has no draft release — the release was created published."),
    ("ל-GitLab אין release טיוטא — ה-release נוצר מפורסם. אין סימון prerelease ב-GitLab.", "GitLab has no draft release — the release was created published. GitLab has no prerelease mark."),
    ("אין סימון prerelease ב-GitLab.", "GitLab has no prerelease mark."),
]

# the note of a repository just created, in every way the adapters put it together (createRepo)
for _md, _md_en in (("", ""), (" עם README", " with a README")):
    for _ig in ("", " וכולל .gitignore"):
        for _li in ("", " ורשיון"):
            _more = " and".join(([" .gitignore"] if _ig else []) + ([" a licence"] if _li else []))
            _tail = (f" and{_more}" if _md else f" with{_more}") if _more else ""
            SAID.append((f"המאגר נוצר{_md}{_ig}{_li}.", f"The repository was created{_md_en}{_tail}."))
            SAID.append((f"המאגר נוצר ריק{_ig}{_li}.", f"The repository was created empty{' with' + _more if _more else ''}.")) if not _md else None
            SAID.append((f"המאגר נוצר{_ig}{_li} — הוא אותחל כדי שתבניות ה-.gitignore/הרשיון יחולו, כי בלעדי אתחול הפורג' מתעלם מהן.",
                         f"The repository was created{' with' + _more if _more else ''} — it was initialized so that the .gitignore/licence "
                         "templates apply, because without that the forge ignores them.")) if not _md else None
    for _x, _x_en in (("", ""), (" וכולל רשיון", "a licence"), (" וכולל .gitignore", ".gitignore"), (" וכולל רשיון ו.gitignore", "a licence and .gitignore")):
        SAID.append((f"הפרויקט נוצר{_md}{_x}.", f"The project was created{_md_en}{(' and ' if _md else ' with ') + _x_en if _x else ''}."))
    SAID.append((f"הפרויקט נוצר{_md} — אך תבניות הרשיון/.gitignore לא נמצאו ב-GitLab ולא צורפו.",
                 f"The project was created{_md_en} — but the licence/.gitignore templates were not found on GitLab and were not added."))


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
        # an overview's `errors` is a reason per section; the index's is a list of rows, each naming its account
        return {k: said.walk(x, english) if k in SAYS or (k == "errors" and isinstance(x, dict)) else _answer(x)
                for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_answer(x) for x in v]
    return v
