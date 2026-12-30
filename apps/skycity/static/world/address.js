/* address.js — the houses of the street everybody shares (DGO-4702): the card of another organisation's house, and the sheet where
   an admin gives ours its name and puts it out there. Brought when one of the two is first opened.

   A house shows from the street what its own DGO published: a name, whether it answers now, and the apps it picked for its front.
   Its door is that DGO's own console, in a tab of its own: whoever goes in signs in there, and it knows him or does not. */
import { number } from "./street.js";

const STYLE = `#card-apps > .in{ background:var(--accent); border-color:var(--accent); color:var(--accent-ink); font-weight:600; }
#address{ width:min(440px, calc(100vw - 24px)); max-height:calc(100dvh - 24px); overflow:auto; box-sizing:border-box; padding:18px; border:0; border-radius:20px; background:var(--surface); color:var(--ink); box-shadow:var(--shadow-lg); }
#address::backdrop{ background:var(--media-veil); }
#address h2{ margin:0 0 6px; margin-inline-end:48px; font-size:19px; line-height:1.3; } #address p{ margin:6px 0; } #address .soft{ color:var(--muted); font-size:14px; }
#address label{ display:block; margin-top:12px; font-weight:600; } #address input:not([type]){ display:block; width:100%; box-sizing:border-box; min-height:46px; margin-top:4px; padding:0 14px; border:1px solid var(--line); border-radius:14px; background:var(--surface-2); color:var(--ink); font:inherit; font-weight:400; font-size:16px; }
#address label.tick{ display:flex; align-items:center; gap:10px; min-height:46px; font-weight:400; overflow-wrap:anywhere; } #address .tick input{ width:22px; height:22px; flex:none; accent-color:var(--accent); }
#address details{ margin-top:12px; } #address summary{ min-height:44px; display:flex; align-items:center; font-weight:600; cursor:pointer; } #address summary::before{ content:"+"; width:1.2em; font-weight:400; } #address [open] > summary::before{ content:"–"; }
#address .names{ display:flex; flex-wrap:wrap; gap:6px; max-height:32vh; overflow:auto; } #address .names .btn{ min-height:44px; padding-inline:14px; font-size:14px; font-weight:400; } #address li{ min-height:32px; } #address ul{ margin:0; padding:0; list-style:none; }
#address .x{ position:absolute; inset-block-start:8px; inset-inline-end:8px; width:44px; height:44px; border:0; border-radius:22px; background:none; color:var(--muted); font-size:24px; cursor:pointer; }
#address :focus-visible{ outline:2px solid var(--accent); outline-offset:1px; } #address .btn:disabled{ opacity:.55; } #address [role="status"]:empty{ display:none; }`;

/* A door as the network keeps it, «<console's host>/<what Sky City is called there>»: ours, when this page stands in a console on the
   internet; and the address it opens, a path: whoever signs in there first still arrives (a `#` is lost on the way). */
const DOOR = /^(?=.{4,120}$)([a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)*\.(?!(?:localhost|local|lan|internal|home|test)\/)[a-z]{2,})\/([a-z0-9][a-z0-9.-]{0,60})$/;
export const doorOf = (l, base, here) => { const u = base === null ? null : new URL(base || l.origin), d = u && u.protocol === "https:" && !u.port ? `${u.hostname}/skycity${here}` : ""; return DOOR.test(d) ? d : ""; };
export const way = (door) => { const m = DOOR.exec(door || ""); return m && { host: m[1], href: `https://${m[1]}/go/${encodeURIComponent(m[2])}` }; };

/* What the network refused, for the person who asked: its own words are English, and are for a log. */
export const refusal = (code, T) => ({
  409: T("השם הקצר הזה כבר תפוס. כדאי לבחור אחר.", "This short name is taken. Choose another."),
  400: T("יש שם שלא מתאים. שם קצר הוא 2 עד 31 אותיות אנגליות קטנות, ספרות ומקף, ומתחיל באות.", "One of the names does not fit. A short name is 2 to 31 small English letters, digits and hyphens, and starts with a letter."),
  401: T("הרשת כבר לא מכירה את החשבון הזה. אפשר למחוק אותו כאן ולפתוח חדש.", "The network no longer knows this account. Delete it here and open a new one."),
  429: T("נפתחו מכאן יותר מדי חשבונות. אפשר לנסות שוב בעוד שעה.", "Too many accounts were opened from here. Try again in an hour."),
  503: T("הרחוב מלא כרגע.", "The street is full for now.")
}[code] || T("הרשת של סקיי סיטי לא עונה עכשיו. שום דבר לא השתנה.", "The Sky City network does not answer now. Nothing was changed."));

/* Where our house stands, in one line. */
export const standing = (s, T) => (!s.id ? T("הבית שלנו עוד לא ברחוב. אחרי פרסום, כל לשכה ברשת תראה אותו מבחוץ.", "Our house is not on the street yet. Once published, every DGO of the network sees it from outside.")
  : s.lost ? refusal(401, T)
  : !s.published ? T("הבית לא מוצג ברחוב. החשבון נשאר שלנו.", "The house is not shown on the street. The account stays ours.")
  : !s.reached ? T("הבית פורסם. הרשת לא עונה עכשיו, והלשכה תנסה שוב לבד.", "The house is published. The network does not answer now, and the DGO tries again by itself.")
  : s.open ? T("הבית עומד ברחוב: ", "The house stands on the street: ") + number(s.plot, T) + "."
  : T("הבית נשלח לרשת. הוא יעמוד ברחוב אחרי שמנהל הרשת יאשר אותו.", "The house was sent to the network. It stands on the street once the network's manager approves it."));

/* What is written in a neighbour's card. */
export const seen = (n, T, N) => { const w = way(n.door); return {
  words: !n.up ? T("הבית כאן, והלשכה לא עונה עכשיו. החלונות יידלקו כשהיא תחזור.", "The house is here, and its DGO does not answer now. The windows light up when it is back.")
    : w ? T(`נכנסים בשער של הלשכה הזו, ${w.host}. מי שיש לו שם הרשאה נכנס.`, `The way in is this DGO's own sign-in, ${w.host}. Whoever it knows goes in.`)
    : T("רואים אותה מבחוץ. היא לא נתנה דלת מכאן.", "It is seen from outside. It gave no door from here."),
  facts: [number(n.no || n.plot, T), n.apps.length > 1 ? N(n.apps.length) + T(" יישומים", " apps") : n.apps.length ? T("יישום אחד", "One app") : ""].filter(Boolean).join(" · ")
}; };

export function address({ T, N, ROOT, CONSOLE, HERE, state }) {
  const $ = (id) => document.getElementById(id), el = (tag, o = {}, ...in_) => { const e = Object.assign(document.createElement(tag), o); e.append(...in_); return e; };
  const button = (textContent, onclick, className = "btn") => el("button", { type: "button", className, textContent, onclick });
  document.head.append(el("style", { textContent: STYLE }));

  function card(n) {
    const s = $("card-state"), w = seen(n, T, N), door = n.up && way(n.door), box = $("card-apps"), key = JSON.stringify([n.id, door, n.apps]);
    $("talk").hidden = $("card-open").hidden = $("card-tour").hidden = true; s.textContent = state(n); s.dataset.act = n.up ? "tool" : "rest"; $("card-name").textContent = T(n.he, n.en); $("card-now").textContent = w.words; $("card-said").textContent = ""; $("card-facts").textContent = w.facts;
    if (box.dataset.key === key) return; box.dataset.key = key;      // it is written again every few seconds, and what a finger is on stays under it
    box.replaceChildren(...(door ? [el("a", { className: "in", href: door.href, target: "_blank", rel: "noopener noreferrer", textContent: T("להיכנס", "Go in") })] : []), ...n.apps.map((a) => el("span", { textContent: T(a.name, a.name_en) })));
  }

  let sheet = null;
  const ask = async (body) => { const r = await fetch(ROOT + "api/street", { credentials: "same-origin", cache: "no-store", ...(body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}) }), d = await r.json().catch(() => ({})); if (!r.ok || !d.ok) throw Object.assign(new Error(d.detail || r.status), { code: d.code ?? 0 }); return d; };
  const head = () => { const x = button("×", () => sheet.close(), "x"); x.setAttribute("aria-label", T("סגירה", "Close")); return [x, el("h2", { id: "address-t", textContent: T("הבית שלנו בסקיי סיטי", "Our house in Sky City") })]; };
  function draw(s) {
    const field = (words, value, more = {}) => { const i = el("input", { value: value || "", maxLength: 60, autocomplete: "off", ...more }); return [i, el("label", {}, words, i)]; };
    const [he, he_] = field(T("שם הלשכה", "The DGO's name"), s.he || s.name, { required: true }), [en, en_] = field(T("השם באנגלית", "Its name in English"), s.en, { dir: "ltr" });
    const [id, id_] = field(T("שם קצר לחשבון, באנגלית", "A short name for the account"), "", { required: true, maxLength: 31, dir: "ltr", placeholder: "my-dgo", autocapitalize: "none", spellcheck: false });
    const said = el("p"), go = el("button", { type: "submit", className: "btn primary", textContent: s.published ? T("לשמור", "Save") : T("לפרסם ברחוב", "Put it on the street") }); said.setAttribute("role", "status");
    const act = async (body) => { const all = sheet.querySelectorAll("button:not(.x)"); all.forEach((b) => { b.disabled = true; }); said.textContent = T("רגע…", "One moment…"); try { draw(await ask(body)); } catch (e) { console.warn("street:", e.message); if (e.code === 401) return draw({ ...s, lost: true }); said.textContent = refusal(e.code, T); all.forEach((b) => { b.disabled = false; }); } };
    // his door: this very console, when it is one that others can reach
    const mine = doorOf(location, CONSOLE, HERE) || s.door, tick = el("input", { type: "checkbox", checked: !!s.door }), door_ = el("label", { className: "tick" }, tick, mine ? T(`לתת לבית דלת: ${way(mine).host}. נכנס רק מי שיש לו הרשאה אצלנו.`, `Give the house a door: ${way(mine).host}. Only whoever has permission here goes in.`) : "");
    // which apps' names stand on the front: each one he picked, and no other
    const picked = new Set(s.apps), count = el("summary"), names = el("div", { className: "names" }), some = () => { count.textContent = T("יישומים על חזית הבית: ", "Apps on the front of the house: ") + N(picked.size); };
    names.append(...s.front.map((a) => { const b = button(T(a.he, a.en), () => { if (!picked.delete(a.he)) picked.add(a.he); b.setAttribute("aria-pressed", picked.has(a.he)); some(); }); b.setAttribute("aria-pressed", picked.has(a.he)); return b; })); some();
    const more = s.published && !s.lost ? button(T("להוריד מהרחוב", "Take it off the street"), () => act({ act: "hide" })) : s.id ? button(T("למחוק את החשבון", "Delete the account"), () => act({ act: "leave" })) : "";
    const form = el("form", { onsubmit: (e) => { e.preventDefault(); act({ act: "publish", id: s.id || id.value.trim(), he: he.value.trim(), en: en.value.trim(), apps: s.front.map((a) => a.he).filter((a) => picked.has(a)), door: tick.checked ? mine : "" }); } }, he_, en_, ...(s.id ? [] : [id_]),
      ...(s.front.length ? [el("details", {}, count, names)] : []), ...(mine ? [door_] : []),
      el("p", { className: "soft", textContent: T("החוצה יוצא רק מה שרואים כאן. שם או דלת שהשתנו מחכים לאישור חדש.", "Only what you see here goes out. A new name or door waits for a new approval.") }), said, el("div", { className: "acts" }, ...(s.lost ? [] : [go]), more));
    const street = s.street.length ? [el("details", {}, el("summary", { textContent: T("מי עומד ברחוב: ", "Who stands on the street: ") + N(s.street.length) }), el("ul", {}, ...s.street.map((h) => el("li", { textContent: `${h.plot} · ${T(h.he, h.en)}${h.up ? "" : T(" · לא עונה עכשיו", " · does not answer now")}` }))))] : [];
    sheet.replaceChildren(...head(), el("p", { textContent: standing(s, T) }), ...(s.id ? [el("p", { className: "soft", textContent: T("חשבון: ", "Account: ") + s.id })] : []), form, ...street);
  }
  async function open() {
    if (!sheet) { sheet = el("dialog", { id: "address" }); sheet.setAttribute("aria-labelledby", "address-t"); sheet.addEventListener("keydown", (e) => e.stopPropagation()); document.body.append(sheet); }
    sheet.replaceChildren(...head(), el("p", { textContent: T("רגע…", "One moment…") })); if (!sheet.open) sheet.showModal();
    try { draw(await ask()); } catch (e) { console.warn("street:", e.message); sheet.replaceChildren(...head(), el("p", { textContent: T("זה לא נפתח עכשיו. אפשר לנסות שוב בעוד רגע.", "This did not open now. Try again in a moment.") })); }
  }
  return { card, open };
}
