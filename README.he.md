<div dir="rtl">

<img src=".github/media/dgo-logo.png" width="96" height="96" alt="DGO">

# הלשכה הדיגיטלית · DGO — the digital office

**הלשכה הדיגיטלית (DGO) מבית בינה סולושנס: מערכת הפעלה אחת לאנשים ולסוכנים, שנבנתה כדי שסוכן יוכל לעשות את העבודה
של העסק לבד ובצורה מאובטחת, על מחשבים שבבעלותכם או שאתם שוכרים — ובה דואר, מסמכים והאוטומציות שלהם, פגישות,
פרויקטים, קבצים, צ׳אט וסוכן AI. קוד פתוח, מותקן אצלכם, בעברית מהיסוד. [digital-office.co.il](https://digital-office.co.il)**

‏[English](README.md) · [דיונים (Discussions)](https://github.com/bina-solution/digital-office/discussions) · [לתרום](.github/CONTRIBUTING.he.md) · [אבטחה](.github/SECURITY.md) · AGPL-3.0

הלשכה הדיגיטלית מריצה את הלשכה של עסק קטן על מחשבים שבבעלותו או שהוא שוכר — שרת, מחשב נייד או Mac. כמעט כל יישום
הוא קונטיינר, כל המערכת נבנית מהצהרות, ופקודה אחת מרימה אותה. המידע של הלשכה נשאר על המחשבים האלה; סוכן ה-AI מדבר עם ספק המודל
שאת המפתח שלו נתתם לו. המסכים בעברית ומימין לשמאל, ויש גם אנגלית מובנית (`./dgo lang en`).

**מצב:** גרסה 0.4 — מוקדמת, ובשימוש יומיומי אצל העסקים שבונים אותה ואצל הלקוחות הראשונים. היא משתנה מהר.
(אין קשר לשירות הממשלתי שנקרא באותו שם.)

## מה מקבלים

| | |
|---|---|
| **מסך ראשי אחד** | הקונסולה: כל יישומי הלשכה מאחורי כניסה אחת, במחשב ובטלפון |
| **דואר** | הדואר של הלשכה, עם תוויות וכללים |
| **מסמכים נכנסים** | חשבוניות וקבלות שנקראות ב-OCR, ממוינות ומתויקות באוטומציות |
| **אוטומציות** | תהליכי n8n, שנשמרים במאגר כקוד |
| **פגישות** | פגישות וידאו (Jitsi) עם הקלטות ותמלול |
| **פרויקטים** | לוח פרויקטים (Plane) עם משימות ומודולים |
| **קבצים** | כונן משותף, ולצידו Google Drive |
| **צ׳אט** | הצ׳אט של הלשכה, עם WhatsApp ו-Telegram דרך החיבורים שלה |
| **סוכן AI** | סוכן שעובד בתוך הלשכה, עם הכלים שלה — ודפדפן שהוא יודע להפעיל |
| **לשכות מקושרות** | לשכות מתחברות זו לזו בקישור מוצפן ומשאילות זו לזו יישומים, בלי לפתוח אותם לאינטרנט |

**[קטלוג היישומים](apps/README.md)** מפרט את כל היישומים של הגרסה הזו, כל אחד מתוך המניפסט שלו; בתיקייה של כל יישום כתוב מה הוא
(`app.json`) ואיך מפעילים אותו (`AGENT.md`).

## התקנה

**היישום — הורדה, הדרך הרשמית:** ב-[digital-office.co.il/download.html](https://digital-office.co.il/download.html) נמצאים
היישום האחרון למחשב (Windows, macOS ו-Linux) והיישום לאנדרואיד (גרסת ניסיון), עם הגודל, טביעת ה-SHA-256 והוראות
ההתקנה של כל קובץ. כדי להריץ את הלשכה עצמה על שרת, משתמשים בפקודה שלהלן.

**בפקודה אחת** (Debian/Ubuntu ו-macOS; ב-Windows הפקודה מסבירה את ההכנה ב-WSL):

```bash
curl -fsSL https://digital-office.co.il/install.sh | bash
```

**מתוך עותק של המאגר**, בשרת Debian או Ubuntu:

```bash
git clone https://github.com/bina-solution/digital-office
cd digital-office
./debian-install.sh       # Docker and its compose plugin, and a .env from .env.ex
./dgo run                # compile the office, then bring it up
```

לפני `dgo run`, הגדירו ב-`.env` את הדומיין, את שם העסק ואת שאר הערכים. אם סקריפט ההתקנה הוסיף אתכם לקבוצת `docker`,
התנתקו והתחברו מחדש קודם.

**בלי דומיין — מחשב נייד, או מבט ראשון:** בלי `.env`, והלשכה יוצרת לעצמה אחד מקומי:

```bash
DGO_LOCAL=1 ./debian-install.sh   # no .env
./dgo run                        # a local office, every app at <name>.localhost
```

מחשב שכבר הריץ לשכה ואיבד את ה-`.env` שלו לא מקבל חדש: סודות חדשים לא היו פותחים את המידע שכבר נמצא שם.

- ב-**macOS:** משכפלים ומריצים `./dgo run` — הפקודה מקימה מנוע משלה וכותבת `.env` מקומי; הלשכה בכתובת
  `http://console.localhost:8080` ([packaging/macos.md](packaging/macos.md)).
- ב-**Windows:** פעם אחת לכל מחשב, מ-PowerShell כמנהל מערכת: `wsl --install -d Ubuntu`, הפעלה מחדש, ופתיחה של Ubuntu
  פעם אחת. אחר כך משכפלים לתיקייה בכונן `C:`, ומתוכה מריצים `dgo.cmd install windows` (ייתכן שיבקש `wsl --shutdown`
  אחד והרצה שנייה), ואז `dgo.cmd run` ([context/dgo/running-on-wsl.md](context/dgo/running-on-wsl.md)).
- עם **Claude Code:** `/plugin marketplace add bina-solution/digital-office`, ואחריו
  `/plugin install digital-office@digital-office`, והסוכן מתקין את הלשכה בשבילכם.

**מה המחשב צריך:** לשכה של כ-60 קונטיינרים, עם אתרים ציבוריים והקלטות פגישות, רצה על 2 מעבדים ו-8GB זיכרון עם swap,
ותופסת כ-44GB דיסק לאימג׳ים של Docker ולמידע. גם Mac עם Apple Silicon ו-8GB מריץ לשכה מקומית. פחות יישומים צריכים
פחות ([context/dgo/running-the-stack.md](context/dgo/running-the-stack.md)).

## השעה הראשונה

1. **הופכים למנהלים.** ההרצה הראשונה של `./dgo run` מדפיסה שורה אחת,
   `[forward-auth] first run: open <sign-in address>/setup?code=…`. פתחו אותה לפני כל אחד אחר: בוחרים שם וסיסמה של
   12 תווים לפחות, ונהיים המנהלים הראשונים של הלשכה. הקישור מפסיק לעבוד ברגע שיש מנהל.
2. **פותחים את הקונסולה** — `http://console.localhost` (ב-Mac עם `:8080`), או כתובת הקונסולה של הדומיין שלכם
   (`CONSOLE_BASE_URL` ב-`.env`).
3. **נותנים לסוכן מודל.** ב«סודות» מוסיפים מפתח של ספק המודל שבחרתם; הסוכן משתמש בו.
4. **מדליקים מה שצריך:** `./dgo apps enable <app>`, או במסך מנהל היישומים.

ביום-יום: `./dgo status` מראה מה רץ; `./dgo stop` מוריד את הלשכה ושומר את המידע; `git pull` ואחריו `./dgo run`
מביאים גרסה חדשה; `./dgo export` ו-`./dgo import` מעבירים את כל הלשכה למחשב אחר.

## איך זה בנוי

- **הצהרות, לא סקריפטים.** כל יישום הוא תיקייה: המניפסט שלו (`apps/<app>/app.json`), וכשהוא מריץ שירות — קובץ
  ה-compose שלו. המהדר (`platform/manager/reconcile.py`) קורא אותם יחד עם הבחירות של הלשכה (`platform.state.yaml`)
  ובונה את מה שרץ לתוך `.generated/`; הפקודה `dgo` מיישרת את Docker לפיו.
- **ליבה שכל לשכה מקבלת** (`platform-base/`): הקונסולה, הכניסה (authentik), השער (Traefik), מסדי הנתונים Postgres
  ו-Redis, מנהל היישומים, כספת ההרשאות, ההתראות והאבטחה.
- **יישומים שהלשכה בוחרת** (`apps/`): לכל אחד מסך, API ו-CLI משלו (`./dgo <app> …`), לפי תקן אחד
  ([context/dgo/app-cli-api-standard.md](context/dgo/app-cli-api-standard.md)).
- **מראה אחד.** כל המסכים בנויים ממערכת עיצוב אחת — פלטה אחת, מימין לשמאל קודם.
- **שואלים את הלשכה, לא מסמך.** הפקודה `./dgo context [app]` אומרת מה הלשכה וכל יישום הם ועושים עכשיו;
  הפקודה `./dgo computers map` מציירת את כל רשת הלשכות המקושרות, בזמן אמת.

לא מריצים `docker compose` ישירות: השירותים נבנים לתוך `.generated/`, ולכן `docker compose up` לבד לא מרים כלום.
משתמשים ב-`./dgo`, או ב-`./scripts/dc` ל-compose עצמו. הפקודה `./dgo help` מפרטת כל פקודה.

## לתרום

מתחילים ב-[CONTRIBUTING.he.md](.github/CONTRIBUTING.he.md) וב-[AGENTS.md](AGENTS.md) — קובץ הכניסה הקצר לאנשים ולסוכני קוד.
המדריך [context/dgo/build-your-first-app.md](context/dgo/build-your-first-app.md) מראה איך כותבים יישום,
והתיקייה `scripts/refactor/` מחזיקה את השערים שכל שינוי עובר. על בעיית אבטחה מדווחים בפרטיות:
[.github/SECURITY.md](.github/SECURITY.md).

## רישיון

DGO — הלשכה הדיגיטלית. ‏Copyright (C) 2023 Bina Solutions.

זו תוכנה חופשית: מותר להפיץ אותה ולשנות אותה לפי תנאי GNU Affero General Public License, כפי שפורסם על ידי
Free Software Foundation, בגרסה 3 של הרישיון או (לבחירתכם) בכל גרסה מאוחרת יותר.

התוכנה מופצת בתקווה שתועיל, אבל בלי שום אחריות, אפילו לא האחריות המשתמעת לסחירות או להתאמה למטרה מסוימת. הפרטים
ב-GNU Affero General Public License. עותק של הרישיון נמצא ב-[LICENSE](LICENSE); אם לא קיבלתם אותו, ראו
<https://www.gnu.org/licenses/>.

לרכיבים של צד שלישי נשארים הרישיונות שלהם: ראו [NOTICE.md](NOTICE.md) ו-[LICENSES/](LICENSES/).

זה תרגום לא רשמי. הנוסח המחייב הוא הנוסח האנגלי שב-[LICENSE](LICENSE).

</div>
