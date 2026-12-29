/* «מורנינג» — the screen (DGO-4051): what the business's account at morning holds, and what was prepared from here.
 * It only shows: a document is prepared and issued by Azaria or by the accounting app, on a person's yes.
 * Routes, kept in the app's own address: ROOT (the documents) · ROOT tab/<clients|expenses|prepared>. */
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
(function () {
  "use strict";
  const ROOT = window.MORNING_ROOT, $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const L = (he, en) => (window.BinaLang ? window.BinaLang.pick(he, en) : he);
  const TABS = [["documents", "מסמכים", "Documents"], ["clients", "לקוחות", "Customers"], ["expenses", "הוצאות", "Expenses"], ["prepared", "הוכנו כאן", "Prepared"]];
  const STATE = { open: ["wait", "פתוח", "Open"], closed: ["ok", "סגור", "Closed"], cancelled: ["", "בוטל", "Cancelled"], cancels: ["", "מבטל", "Cancels"],
    prepared: ["wait", "ממתין לאישור", "Waits for a yes"], issuing: ["wait", "נשלח עכשיו", "Being sent"], issued: ["ok", "הופק", "Issued"], refused: ["bad", "נדחה", "Refused"],
    unverified: ["bad", "אין תשובה, צריך לבדוק", "No answer: check it"], not_created: ["", "לא נוצר", "Not created"], expired: ["", "פג", "Expired"], withdrawn: ["", "בוטל", "Withdrawn"] };
  const TYPE_EN = { QUOTE: "Quote", ORDER: "Order", SHIPMENT: "Delivery note", RETURN_NOTE: "Return note", PAYMENT_REQUEST: "Payment request", INVOICE: "Tax invoice", INVOICE_RECEIPT: "Invoice and receipt",
    CREDIT_NOTE: "Credit note", RECEIPT: "Receipt" };
  const type = (d) => L(d.type_he, TYPE_EN[d.type] || d.type_he);
  const chip = (s) => { const [c, he, en] = STATE[s] || ["", s, s]; return `<span class="mg-chip ${c}">${esc(L(he, en))}</span>`; };
  const money = (v, cur) => (v == null ? "" : `<span class="num">${esc(Number(v).toLocaleString("he-IL", { minimumFractionDigits: 2, maximumFractionDigits: 2 }))} ${!cur || cur === "ILS" ? "₪" : esc(cur)}</span>`);
  const day = (s) => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(s || ""); return m ? `<span class="num">${m[3]}.${m[2]}.${m[1]}</span>` : ""; };
  const parts = (...xs) => xs.filter(Boolean).join(" · ");
  const row = (title, under, end, act = "") => `<li><div><b>${title}</b><small>${under}</small></div><div class="mg-end">${end}</div>${act}</li>`;
  const ROWS = {
    documents: (d) => row(`${esc(type(d))} <span class="num">${esc(d.number)}</span>`, parts(esc(d.client.name || ""), day(d.date), d.allocation ? L("הקצאה ", "Allocation ") + `<span class="num">${esc(d.allocation)}</span>` : ""), `<strong>${money(d.total, d.currency)}</strong>${chip(d.status)}`),
    clients: (c) => row(esc(c.name), parts(c.tax_id ? `<span class="num">${esc(c.tax_id)}</span>` : L("בלי מספר עוסק", "No tax id"), esc((c.emails || []).join(", ")), esc(c.phone || "")), c.active === false ? chip("cancelled") : ""),
    expenses: (e) => row(esc(e.supplier || e.description || L("הוצאה", "Expense")), parts(day(e.date), esc(e.number || ""), e.supplier ? esc(e.description) : ""), `<strong>${money(e.total, e.currency)}</strong>`),
    prepared: (r) => row(`${esc(type(r.document))}${r.number ? ` <span class="num">${esc(r.number)}</span>` : ""}`, parts(esc((r.document.client || {}).name || ""), day(r.at), r.approved_by ? L("אישור: ", "Approved: ") + esc(r.approved_by) : "", r.state === "refused" ? esc(String(r.error || "").replace(/^[a-z_]+: /, "")) : ""),
      `<strong>${money(r.document.total, r.document.currency)}</strong>${chip(r.state)}${r.preview ? ` <a href="${esc(ROOT + r.preview.slice(1))}" target="_blank" rel="noopener">PDF</a>` : ""}`, r.state === "unverified" ? `<button type="button" class="mg-do" data-verify="${esc(r.id)}">${L("לבדוק עכשיו", "Check now")}</button>` : ""),
  };
  const NONE = { documents: ["אין מסמכים בחשבון.", "The account has no documents."], clients: ["אין לקוחות בחשבון.", "The account has no customers."], expenses: ["אין הוצאות בחשבון.", "The account has no expenses."],
    prepared: ["עוד לא הוכן מכאן מסמך. מבקשים מעזריה, והיא מראה אותו לאישור לפני שהוא נוצר.", "No document was prepared from here yet. Ask Azaria; she shows it for a yes before it is created."] };
  const trouble = (html) => { $("trouble").innerHTML = html || ""; $("trouble").hidden = !html; };
  async function ask(path, body) {
    const r = await fetch(ROOT + "api/" + path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}).catch(window.binaNoAnswer || binaNoAnswer), b = await r.json().catch(() => ({}));
    if (!r.ok || !b.ok) throw Object.assign(new Error(b.error || binaSaid(r.status)), { state: b.state });
    return b.data;
  }
  const said = (e) => (e.state === "credential_missing"
    ? L("החשבון עוד לא מחובר. המפתח של מורנינג נכנס פעם אחת ב", "The account is not connected yet. morning's key is typed once in ") + `<a href="/#/m/connections" target="_top">${L("חיבורים ומפתחות", "Connections")}</a>.`
    : e.state === "auth_failed" ? L("מורנינג לא קיבל את המפתח. בודקים אותו ב", "morning refused the key. Check it in ") + `<a href="/#/m/connections" target="_top">${L("חיבורים ומפתחות", "Connections")}</a>.`
    : e.state === "unreachable" || e.state === "vault_unreachable" ? L("אין תשובה כרגע. אפשר לנסות שוב בעוד רגע.", "No answer right now. Try again in a moment.") : esc(e.message));
  const tabNow = () => { const m = /\/tab\/([a-z]+)\/?$/.exec(location.pathname); return m && ROWS[m[1]] ? m[1] : "documents"; };
  let turn = 0;
  async function show(page) {
    const tab = tabNow(), mine = page > 1 ? turn : ++turn, view = $("view");
    $("tabs").innerHTML = TABS.map(([id, he, en]) => `<button type="button" role="tab" data-tab="${id}" aria-selected="${id === tab}">${esc(L(he, en))}</button>`).join("");
    if (page === 1) { trouble(""); view.innerHTML = `<div class="pg-card"><div class="pg-empty">${L("טוען…", "Loading…")}</div></div>`; }
    try {
      const d = await ask(`${tab}?n=25&page=${page}`);
      if (mine !== turn) return;
      const html = d.rows.map(ROWS[tab]).join("");
      if (page === 1) view.innerHTML = `<div class="pg-card">${html ? `<ul class="mg-list">${html}</ul>` : `<div class="pg-empty">${L(...NONE[tab])}</div>`}</div>`;
      else view.querySelector(".mg-list").insertAdjacentHTML("beforeend", html);
      const old = view.querySelector(".mg-more"), have = view.querySelectorAll(".mg-list li").length;
      if (old) old.remove();
      if (d.total > have && d.rows.length) {
        view.querySelector(".pg-card").insertAdjacentHTML("beforeend", `<button type="button" class="mg-more">${L("עוד", "More")} (<span class="num">${have} / ${d.total}</span>)</button>`);
        view.querySelector(".mg-more").onclick = (e) => { e.target.closest("button").disabled = true; show(page + 1); };
      }
    } catch (e) {
      if (mine !== turn) return;
      if (page === 1) view.innerHTML = "";
      trouble(said(e));
      const more = view.querySelector(".mg-more");
      if (more) more.disabled = false;
    }
  }
  async function head() {
    try {
      const s = await ask("status"), el = $("stage");
      el.hidden = false;
      el.className = "mg-chip " + (s.environment === "sandbox" ? "wait" : s.check.ok ? "ok" : "bad");
      el.textContent = s.environment === "sandbox" ? L("חשבון ניסיון", "Trial account") : s.check.ok ? L("מחובר", "Connected") : L("לא מחובר", "Not connected");
    } catch (e) { /* the list below says what is wrong */ }
  }
  $("tabs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-tab]");
    if (!b) return;
    history.pushState(null, "", ROOT + (b.dataset.tab === "documents" ? "" : "tab/" + b.dataset.tab));
    show(1);
  });
  // a document that was sent and got no answer: morning's own list is asked whether it is there; nothing is sent again
  $("view").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-verify]");
    if (!b) return;
    b.disabled = true;
    try { await ask("verify", { prepared: b.dataset.verify }); show(1); }
    catch (err) {
      b.disabled = false;
      trouble(err.state === "too_soon" ? L("המסמך עוד לא מופיע במורנינג. בודקים שוב בעוד שתי דקות.", "morning does not list the document yet. Check again in two minutes.")
        : err.state === "ambiguous" ? L("יש במורנינג מסמך דומה, ואי אפשר לדעת אם זה הוא. צריך להסתכל בחשבון עצמו.", "morning lists one like it, and it cannot be told whether it is this one. Look in the account itself.") : said(err));
    }
  });
  window.addEventListener("popstate", () => show(1));
  if (window.BinaLang && window.BinaLang.onChange) window.BinaLang.onChange(() => { head(); show(1); });
  head(); show(1);
})();
