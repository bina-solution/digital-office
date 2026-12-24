---
id: telegram.status
title: The DGO's Telegram account — is it connected, why not, and which chats it listens to
title_he: מצב חשבון הטלגרם של הלשכה
when:
  - הטלגרם של הלשכה מחובר
  - מה מצב חשבון הטלגרם של הלשכה
  - למה חשבון הטלגרם מנותק
  - לאילו צ׳אטים הלשכה מקשיבה בטלגרם
  - telegram status
  - is telegram connected
inputs: {}
reaches_people: false
link: false
check: 'connected or not; when not, the reason as it is written; then the chats it listens to, by title'
---
1. `./dgo telegram status` — read only, one JSON object.
2. `connected` true: say it is connected, and as whom from `me`.
3. `connected` false: say it is NOT connected and give `reason` as it is written, in its own language. A reason that says the authorization was revoked means the account has to sign in again; this does not sign anyone in.
4. `watched` is every chat the DGO listens to: give each `title` and `kind`. An entry with `migrated_to` is the old id of a group that moved; name it once, under the new one.
5. This is the DGO's own user account. The group's bot is another channel: for the group ask the operative `group.status`, and never conclude from one about the other.
6. Never print a phone number, a code or a session. This only reads, and sends nothing.
