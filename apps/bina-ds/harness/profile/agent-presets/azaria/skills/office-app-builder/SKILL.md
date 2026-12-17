---
name: office-app-builder
description: איך בונים או משנים יישום של הלשכה הדיגיטלית — איפה המסמכים, מה הדוגמאות, ומה סדר ההרמה והאימות.
whenToUse: כשמבקשים ממך לפתח, לשנות או לתקן יישום של הלשכה (apps/<id>/).
---

# בניית יישום ללשכה

## קרא קודם (בסדר הזה)

1. `context/dgo/build-your-first-app.md` — האנטומיה המלאה: app.json, compose, routing/module, SSO, חיבורים, נתונים, השערים.
2. `platform/schema/app.schema.json` — כל שדה מותר ב-app.json; `module.group` הוא רק `ראשי` / `עסק` / `תשתית` / `הגדרות`.
3. דוגמאות: `apps/hello-bina/` (המינימום), `platform-base/machine/` (FastAPI + UI בעברית עם ערכת bina-ui), `apps/drive/app.py` + `apps/drive/connections_client.py` (ניהול מופעים לפי `context/dgo/platform-service-contract.md`).
4. אייקונים לאריח: המפה `ICONS` ב-`platform-base/console/static/app.js`.

## כללים שנכשלים בשקט אם שוכחים

- `title` ו-`summary` הם `{he, en}`; שם התיקייה = `id`; host / module.id / alias ייחודיים.
- ב-UI רק כתובות יחסיות (הקונסול מגיש ב-`/a/<alias>/` ומזריק `<base href>`).
- healthcheck רק עם בינארי שקיים באימג' (python, לא curl).
- ערכת העיצוב מקובצת בתוך `static/` של היישום; אחרי העתקה `python3 scripts/refactor/theme-token-lint.py --fix`.
- `data.volumes` תואם ל-compose; `resources` קטן (128M–384M).
- מספרים, IP, נתיבים ופקודות בטקסט עברי: `direction:ltr; unicode-bidi:isolate`.

## סדר ההרמה

```bash
python3 platform/manager/reconcile.py validate
./dgo apps up <id>     # השלב האחד (DGO-3525): עולה, נכנס, תעודה, אריח, והלשכה הראשית של הבעלים
```

`dgo apps up` הוא כל «הוספת יישום» — ההפעלה של מסך היישומים עצמה: מצב, ספקים, מכולות, כניסה, onboard,
אוטומציות, ובסוף go-live — תעודה תקפה, האריח בקונסול, והאריח בלשכה הראשית (ה-hub, הטלפון של הבעלים). יישום
**חדש** שה-hub לא מקבל נרשם על ידי ההפעלה עצמה בשורת `give:` של הלשכה ב-`apps/computers/herd.yaml` — מחייבים
את השורה יחד עם היישום — וההפעלה מחכה עד שה-hub מציג אותו עם תעודה תקפה משלו. יציאה 0 רק אז, והשורה האחרונה
היא הקישור לאריח שם. בלי `dc up`, בלי restart ל-traefik או לקונסול, בלי שורת `give` ביד. יציאה 1 — השורות
שמעליה אומרות מה הבעלים היה רואה שבור; מתקנים את זה, לא מכריזים «סיימתי».

## לפני "סיימתי"

`python3 scripts/refactor/<gate>-lint.py` עבור: layering (--strict), healthcheck, image-pin, data-volumes, engine-bypass, theme-token, capability-use (--strict), memory-budget. הרשימה והרציונל: `scripts/refactor/GATES.md`. ואז בדיקה אמיתית בדפדפן: `http://console.localhost:8080` → הסרגל → היישום.

**הוכחת סיום ליישום** (DGO-3522, msg 5095): האריח בקונסול שהבעלים פותח — קישור או צילום לאריח, ושהוא נפתח שם. health, API ו-URL ישיר `/a/<alias>/` אינם הוכחה לבדם. `dgo apps up` מדפיס את הקישור לאריח בקונסול של הטלפון (קונסול ה-hub, vps1) כשורה אחרונה.

**שינוי חזותי** (מסך, עיצוב, תוכן שאנשים רואים) נגמר גם בציון יופי, בצילומי מסך ובניתוח שלך — ראו
`office-operations` § „שינוי חזותי”. זה חלק מההגדרה של „סיימתי”, לא תוספת.
