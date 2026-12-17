# Operating `sms-019` («019sms»)

The office's client for the Israeli provider 019 (019sms.co.il): an external provider app
(context/dgo/provider-apps.md). `sms019.py` is the only file that speaks 019, `area.py` is the personal area
(its `ROUTES` is the one route table), `app.py` the service, `store.py` what is kept. Examplex calls `/api/send`
for order messages; that route's contract is fixed.

## The four channels

- **Screen** `/a/sms-019/`: סקירה, `send` (`send/bulk`, `send/campaigns`, `send/otp`), `reports` (`reports/dlr`,
  `reports/incoming`), `contacts` (`contacts/<id>`), `blocked`, `whatsapp`, `settings`, `message/<id>`.
- **Command line** (`--json` on every verb; exit 0 done, 1 refused, 2 usage or bad input, 3 not reachable):
  `./dgo 019sms status|send|history|flow|balance|campaign|report|contacts|blacklist|sender|birthday|subaccounts|whatsapp|otp|email`.
  `./dgo 019sms <verb> --help` has the arguments.
- **HTTP** at `http://sms-019:8019`: `GET /ops` lists every route. `POST /api/send {phone, text, ref?, caller?,
  idempotency_key?, test?}`, `GET /api/status|history|messages/{id}`. An answer is `{"ok", "op", "data"}`; a
  refusal also carries `state`.
- **Events** on `dgo:flow:sms-019`: `message.*`, `account.*`, `campaign.*` (sent, scheduled, test, failed,
  cancelled), `list.*`, `blacklist.*`, `sender.verify_started`, `birthday.edited`, `whatsapp.*`, `otp.*`. Counts,
  ids, masked numbers. Never a text, a code or a token.

**Every send, verification and deletion is OUTWARD: only on the owner's word.**

## Rules the server holds

- `/api/sms/send` (and WhatsApp, OTP) needs `idempotency_key` and `confirm` = the exact recipient count from
  `/api/sms/preview`. At most 500 per call. A key is spent once, whatever happened; one key for another request
  is `key_reused`.
- Removing, blocking, verifying, editing, cancelling need `confirm: true`.
- A POST must be `application/json`; with an `Origin`, its host must be `Host` or `X-Forwarded-Host` (the console
  replaces Host). Otherwise 403 `foreign_request`.
- `test: true` goes to 019's `/api/test`. WhatsApp has none: `no_test_mode`.
- `unknown`: 019 did not answer a send, which may have left. It is never sent again; its receipts decide.
- A scheduled send gets a campaign name of its own and is cancelled by that name.
- Contact lists are read and sent as explicit numbers, so the cap holds. No dynamic fields.
- The OTP code in 019's answer is dropped: not returned, kept or published. `otp validate` reads it from stdin.

## The credential

The row `sms-019-api` in «חיבורים ומפתחות»: `SMS019_USERNAME`, `SMS019_API_TOKEN`, `SMS019_SENDER` (1–11 English
letters or digits), `SMS019_PASSWORD` (optional, only with no token; undocumented by 019). Leased at each call
(`POST /api/broker/lease`), never kept, logged or returned. The owner makes the token in 019's web app. WhatsApp
uses the same token (a password is not enough). E-mail needs a separate 12-hour token and is **not set up**.

## Not built, on purpose

Signing in to 019's site; making or reading tokens; sub-account wallets and new sub-accounts; push URLs; TTS;
link shortening; international numbers; WhatsApp files, lists, buttons, carousel, typing and template campaigns.

## Sources (docs.019sms.co.il, read 2026-11-24)

`/sms/`: send-sms, get-balance, reports, cancel-campaign, contact-lists, blacklist, verify-phone,
birthday-campaigns, subscribers, errors-and-status. `/otp/`, `/whatsapp/`, `/email/`.

## Unclear in the docs (nothing guessed silently)

1. The clock of every date. `timing` is sent as Israel time; the receipts' poll pads a day.
2. Part length and billing: the part count is a GSM estimate, and says so.
3. Whether `shipment_id` is a `campaign_id`: so cancelling goes by name.
4. `dlrbyDate` (table) or `dlrByDate` (sample): the sample is sent. Same for `add_unsubscribe` in a bulk: refused.
5. How far back `blacklist` may go: the preview asks 5 years, and says when it could not read it.
6. `rmNumBL`: the only sample answers 944 (partial). 944 and 0 count as done; 946 is `addNumBL`'s success.
7. `incoming`: «1 week up to 1 year back» is read as a week's range within a year.
8. WhatsApp: which token, and a refusal's shape, are not said. `source` and `destination` go as numbers, as in the samples
   (the tables say string). Its rate limits are not enforced here.
9. `validate_otp`: `destination_type` is only in a sample, so not sent.
10. DLR status 2 is treated as pending. A sender's approval, the token's lifetime and the rate limit are undocumented.
11. Balance `type: mail`: its answer is not shown in the docs, so it is not read.
