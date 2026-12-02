---
title: שורת הפקודה
description: כל פקודה של bbox, הפקודה של הלשכה, לפי נושא.
---

## תקציר

```bash
./dgo <פקודה> [ארגומנטים]
./dgo <אפליקציה> <פועל> [ארגומנטים]
./dgo help
```

על Windows: `dgo.cmd` במקום `./dgo`. בלי פקודה, `bbox` מראה את העזרה.

הדגל `--force` מתקבל בכל פקודה, ומדלג על שאלת האישור.

## מחזור החיים

| פקודה | מה היא עושה |
|---|---|
| `dgo run [svc...]` | מעלה את הלשכה, או רק את השירותים שנכתבו. |
| `dgo stop` | מוריד את הלשכה. הקונטיינרים יורדים, הנתונים נשמרים. |
| `dgo reset [--force]` | **מוחק את כל הנתונים.** שואל לפני כן. |
| `dgo status` | תמונת מצב: קונטיינרים, אוטומציות והרשאות. |
| `dgo context [app] [--json]` | מה הלשכה, או אפליקציה אחת, היא ועושה עכשיו: התדריך, הפקודות והמצב של כל אפליקציה, נקראים בזמן אמת. |
| `dgo computers map [--json]` | כל רשת הלשכות כמו שהיא עכשיו: כל לשכה, המחשב שלה, הקישור אליה ומה רץ בה. נקרא בזמן אמת, לא מקובץ במאגר. |
| `dgo verify [dependencies]` | בדיקת מוכנות. יוצא עם קוד שאינו אפס כשמשהו שבור. |
| `dgo logs [svc] [-f]` | יומנים של כל השירותים או של אחד. `-f` ממשיך לעקוב. |
| `dgo update <app…>` | פורס אפליקציה שנבנתה מחדש, מחכה שתהיה תקינה, וחוזר אחורה אם לא. |
| `dgo follow [--dry-run\|heal\|status\|install]` | הלשכה מעדכנת את עצמה מהענף שב-`DGO_FOLLOW`. |
| `dgo agent <verb>` | הסוכן של הלשכה מהמסוף. `dgo agent --help` מראה הכול. |
| `dgo remote [office [alias [path]]]` | האפליקציות של לשכה מקושרת. |
| `dgo via <office> <dgo args…>` | מריץ פקודת `bbox` על לשכה מקושרת. |
| `dgo dialable [-Check\|-Undo]` | האם לשכה אחרת יכולה להתקשר ללשכה הזו. |
| `dgo secrets check` | מפתחות ב-`.env` שריקים או שעדיין יש בהם ערך מתבנית. שמות בלבד. |
| `dgo secrets plan [KEY…]` | איך מחליפים כל מפתח כזה, ומי קורא אותו. לא כותב דבר. |
| `dgo secrets take KEY --from <office> [--move]` | כותב את השורה של מפתח ב-`.env` מהעותק שלשכה מקושרת נתנה ללשכה הזו דרך הקישור. `.env` מגובה קודם. מציג טביעות אצבע בלבד ולא מפעיל דבר מחדש. מפתח הצפנה דורש `--move`. |
| `dgo secrets retire [--plan] KEY…` | מוחק מ-`.env` את השורות של מפתח מת, רק כשאף דבר לא קורא אותו: לא קובץ compose, לא קוד או סקריפט במאגר, ולא קונטיינר שרץ. מפתח שנקרא נדחה, וקוראיו נמנים בשמם. `.env` מגובה קודם. שמות בלבד. `--plan` לא כותב דבר. |
| `dgo rename-address [--dry-run] <old-domain> <new-domain>` | הלשכה עברה לדומיין אחר: הכתובות של האנשים עוברות איתה. |

## העברה למחשב אחר

| פקודה | מה היא עושה |
|---|---|
| `dgo export [--mode full\|config] [--quiesce] [--out DIR]` | שומר את כל מה שאין בתיקייה: מסדי נתונים, אוטומציות, מסמכים, משתמשים. ברירת המחדל: `exports/`. |
| `dgo import [DIR]` | משחזר ארכיון לתוך התיקייה הזו. |

## המחשב

| פקודה | מה היא עושה |
|---|---|
| `dgo apparmor [status\|validate\|verify\|install\|uninstall]` | בודק את AppArmor של המחשב. `install` דורש `sudo`. |
| `dgo host-power [status\|install\|uninstall]` | מחשב נייד שמריץ לשכה: לא נרדם, לא מתחמם. `install` דורש `sudo`. |
| `dgo baseline` | בדיקה מאפס: מוחק, בונה, מעלה ובודק. |
| `dgo ui-map` | מצלם את כל המסכים לתמונה אחת. |
| `dgo flow-qa [suite…]` | מריץ כל תהליך ובודק את התוצאה. |
| `dgo seed` | ממלא נתוני הדגמה, כדי שכל מסך יראה תוכן. |

## אוטומציות (n8n)

| פקודה | מה היא עושה |
|---|---|
| `dgo n8n pull <app> [wfId ...]` | מהמערכת החיה לקוד. |
| `dgo n8n push <app> <wfId ...>` | מהקוד למערכת החיה. |
| `dgo n8n status` | מה השתנה, מה פורסם, אילו הרשאות. |
| `dgo n8n test <app> <wfId>` | מפעיל ומחזיר תוצאה. |
| `dgo n8n verify` | בודק את ההרשאות ומחזיר קישורים לחיבור מחדש. |

`dgo help` מראה את כל הפקודות של n8n.

## אפליקציות וקטלוג

| פקודה | מה היא עושה |
|---|---|
| `dgo apps list\|validate` | התוכנית של הלשכה; בדיקת ההצהרות. |
| `dgo apps enable\|disable <app>…` | מדליק או מכבה. הנתונים נשמרים תמיד. |
| `dgo catalog keygen` | יוצר מפתח חתימה ללשכה. |
| `dgo catalog build` | בונה קטלוג חתום מ-`apps/`. |
| `dgo catalog verify [ref]` | בודק את החתימה ואת כל רשומה. |
| `dgo catalog list [ref]` | הרשומות בקטלוג. |
| `dgo catalog show <id>` | מה האפליקציה תעשה, לפני ההתקנה. |
| `dgo catalog trust <key-id> <hex>` | סומך על מפתח של מפרסם. |
| `dgo app install <ref>` | מתקין לפי מזהה, כתובת או תיקייה. `--dry-run` רק מראה. |

## התקנה

| פקודה | מה היא עושה |
|---|---|
| `dgo install debian` | `git` ו-Docker על Debian או Ubuntu. |
| `dgo install windows` | הכנת WSL. מריצים דרך `dgo.cmd`, לא דרך Docker Desktop. |
| `dgo install macos` | המנוע של הלשכה על Mac, בלי הרשאות מנהל. |
| `dgo engine <verb>` | macOS בלבד: `start`, `stop`, `status`, `shell`, `socket`, `doctor`, `destroy`. |

## הפעלה ראשונה

| פקודה | מה היא עושה |
|---|---|
| `dgo onboarding` | בודק דרישות, מעלה, מחכה שהכול תקין, ובודק. בלשכה בלי n8n (וכך לשכה חדשה) הוא מחכה לה כארבע דקות ונגמר ב-«n8n REST not ready yet»: שם בודקים עם `dgo status` ו-`dgo verify`. |
| `dgo onboarding --auth-state` | רק בודק הרשאות ומחזיר קישורים לחיבור מחדש. |

## הפעלים של כל אפליקציה

```bash
./dgo <app> <verb>
```

לכל אפליקציה שיש לה תיקיית `hooks/` יש פעלים משלה. `dgo help` מראה אותם, נבנים מהקבצים עצמם. לחלק מהאפליקציות יש שם קצר ב-`app.json`.

## דוגמאות

```bash
./dgo status
./dgo logs -f
./dgo apps enable drive
./dgo drive find חשבונית
```

## ראו גם

- [האפליקציות](/he/apps)
- [לסוכנים](/he/for-agents)
