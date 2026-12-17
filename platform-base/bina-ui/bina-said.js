/* ═══════════════════════════════════════════════════════════════════════════════════════════════
   bina-said.js — what a failed request is CALLED when the service sent no sentence of its own.

   Every screen has a request helper, and eight of them ended the same way:

       body.error || "HTTP " + r.status

   A service that is down is exactly the service that cannot send a sentence, so that is when the
   owner read «HTTP 502» — the wire's word for it — in red, on a Hebrew screen. Two screens said
   «תשובה שאינה JSON»; three more printed whatever `fetch` throws ("Failed to fetch"). Measured
   2026-10-07: 20 places in 8 files. A status is not something a person can act on; what happened is.

   USE:
       const r = await fetch(url, opt).catch(binaNoAnswer);     // never rejects: status 0 = nothing answered
       const body = await r.json().catch(() => ({}));
       if (!r.ok) throw new Error(body.error || binaSaid(r.status));

   The service's own sentence always wins. The status still reaches whoever debugs: it is in the
   browser's network panel, where it belongs.

   COPIED, NOT LINKED (see bina-page.css for why): every screen carries this block verbatim and
   gate G27 fails the build when a copy stops matching. Edit HERE, then:

       python3 scripts/refactor/theme-token-lint.py --fix
   ═══════════════════════════════════════════════════════════════════════════════════════════════ */
/* @bina-said:start */
// (in the office's language: the page's `L` from the bina-lang runtime when it has one, else the Hebrew — DGO-3313)
var binaSaid = (status) => ((L) => (!status ? L("אין תשובה מהשירות", "The service did not answer")
  : status < 300 ? L("התשובה אינה מה שהמסך ציפה לו — רענן את הדף", "The response wasn't what this page expected — refresh the page")
  : status === 401 ? L("הכניסה פגה — רענן את הדף", "Your sign-in expired — refresh the page")
  : status === 403 ? L("אין הרשאה לפעולה הזאת", "You don't have permission to do this")
  : status === 404 ? L("השירות לא מכיר את הבקשה הזאת", "The service doesn't recognize this request")
  : status > 501 && status < 505 ? L("השירות אינו זמין כרגע", "The service is not available right now")
  : status >= 500 ? L("השירות נתקל בשגיאה", "The service ran into an error")
  : L("הבקשה נדחתה", "The request was refused")))(
    (typeof window !== "undefined" && typeof window.L === "function") ? window.L : (he) => he);
// a request that could not even be sent answers like one that was refused, with status 0
var binaNoAnswer = () => ({ ok: false, status: 0, json: async () => ({}), text: async () => "" });
/* @bina-said:end */
