/* kadima — the page: every figure comes from /api/state, nothing is computed twice here.
   One rule the owner gave for numbers in Hebrew (msg 3375): a figure stands on its own with
   direction:ltr in the CSS, so a phone never reorders it into a lie. */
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

(() => {
  const api = (p) => new URL(p, document.baseURI).toString();
  const $ = (id) => document.getElementById(id);
  const nf = (v, d = 0) => (v === null || v === undefined || Number.isNaN(Number(v)))
    ? "—" : Number(v).toLocaleString("he-IL", { maximumFractionDigits: d });
  // a count is never glued to a fixed plural (G89): one is said as one — «רשומה» / «רשומות», «פריט» / «פריטים»
  const one = (n, single, many) => (Number(n) === 1 ? single : `${nf(n)} ${many}`);

  const BIND = {
    memory: ["זיכרון", "הזיכרון הפנוי הוא הגבול — המכונה מריצה פחות פריטים במקביל ממה שהליבות שלה מרשות."],
    cores: ["ליבות", "הליבות פנויות מספיק; הקצב נקבע מהמחזור עצמו."],
    load: ["עומס", "העומס הקיים גובה את המרווח — כמעט לא נשאר מקום לעובד נוסף."],
  };

  let last = null;

  /* ── the address is the state (gate G83) ─────────────────────────────────────────────────────────────
     This page has ONE selection: how hard the office pulls («עצימות»). It is a place, so it is in the
     address — `/preset/<id>` under the app's mount — and the shell mirrors the frame's PATH into the
     console's address (`#/m/kadima/preset/max`). Opening such a link does what the button does (one click,
     said in the message under it); the buttons write the address back. */
  const MOUNT = (() => {
    try {
      const p = new URL(document.baseURI || location.href).pathname;
      return p.endsWith("/") ? p : p.replace(/[^/]*$/, "");
    } catch (e) { return "/"; }
  })();
  const routeOf = () => {
    const tail = location.pathname.indexOf(MOUNT) === 0 ? location.pathname.slice(MOUNT.length) : "";
    const m = decodeURIComponent(tail).match(/^preset\/([a-z0-9][a-z0-9_-]*)\/?$/i);
    return m ? m[1] : "";
  };
  const goPreset = (id, push) => {
    const want = MOUNT + (id ? "preset/" + encodeURIComponent(id) : "");
    if (location.pathname !== want) history[push ? "pushState" : "replaceState"](null, "", want);
  };
  let pending = routeOf();          // a link that arrived naming an intensity, before the page knew one

  function applyState(s) {
    last = s;
    const f = s.facts || {};
    const cap = s.capacity || {};
    const plan = s.plan || {};
    const v = s.verdict || {};

    /* ── the chip: is the machine reachable at all ── */
    const dot = $("facts-dot");
    dot.className = "dot" + (f.reachable || f.asked === false ? "" : " warn");
    const cpuPart = (f.cpu_percent === null || f.cpu_percent === undefined) ? "" : ` · CPU ${nf(f.cpu_percent)}%`;
    $("facts-text").textContent = f.reachable
      ? `המכונה עונה · ${nf(cap.cores)} ליבות · עומס ${nf(cap.load, 2)}${cpuPart} · ${nf(cap.free_mem_gb, 1)} GB פנויים`
      : (f.asked === false ? "" : "שירות המכונה לא עונה · ") + `המכשיר הזה: ${nf(cap.cores)} ליבות · ${nf(cap.free_mem_gb, 1)} GB פנויים`;

    /* ── the verdict ── */
    const vEl = $("verdict"), badge = $("v-badge");
    badge.className = "badge v-" + (v.level || "unknown");
    badge.textContent = ({ ahead: "לפני היעד", reachable: "יש מרווח", tight: "צמוד", behind: "מאחור", unknown: "לא ידוע" })[v.level] || "—";
    $("v-text").textContent = v.he || "—";
    $("v-sub").textContent = v.ratio_to_best
      ? `התקרה גבוהה פי ${nf(v.ratio_to_best, 2)} מהקצב שמותר כרגע.`
      : "";

    /* ── the figures ── */
    $("f-rate").innerHTML = `${nf(s.allowed_rate_per_hour, 1)}<small>פריטים/שעה</small>`;
    const best = Number(s.best_rate_per_hour || 0);
    const pct = best > 0 ? Math.min(100, Math.round((100 * Number(s.allowed_rate_per_hour || 0)) / best)) : 0;
    const bar = $("bar-rate");
    bar.style.width = pct + "%";
    bar.className = pct >= 85 ? "bad" : (pct >= 55 ? "warn" : "");
    const pace = s.pace || {};
    $("f-rate-note").textContent = `בפועל: ${nf(pace.items_24h)} פריטים ב-24 שעות (${nf(pace.rate_24h, 2)} לשעה) · ${nf(pace.items_1h)} בשעה האחרונה.`;

    $("f-best").innerHTML = `${nf(best, 1)}<small>פריטים/שעה</small>`;
    $("f-best-note").textContent = `בעצימות מקסימום, על ${nf(cap.parallel_items, 1)} פריטים במקביל ו-${nf(s.plan && s.plan.cycle_min)} דקות למחזור.${cap.basis === "unread" ? " העומס לא נמדד במכשיר הזה, והחישוב מניח שהוא פנוי." : ""}`;

    $("f-items").innerHTML = `${nf(plan.open_items)}<small>פריטים</small>`;
    $("f-eta").textContent = plan.eta_hours
      ? `בקצב הזה: ${nf(plan.eta_hours, 1)} שעות (${nf(plan.eta_days, 1)} ימים).`
      : plan.open_items ? "אין קצב — אין תחזית." : "עוד לא נכתב כמה פתוח.";

    const [bindHe, bindNote] = BIND[cap.binding] || ["—", ""];
    $("f-bind").textContent = bindHe;
    $("f-bind-note").textContent = bindNote;

    /* ── presets ── */
    const box = $("presets");
    box.innerHTML = "";
    (s.presets || []).forEach((p) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = p.he;
      b.title = p.note || "";
      b.setAttribute("aria-pressed", String(p.id === s.preset));
      b.onclick = () => { goPreset(p.id, true); setPreset(p.id); };
      box.appendChild(b);
    });
    const cur = (s.presets || []).find((p) => p.id === s.preset);
    $("preset-note").textContent = cur ? cur.note : "";
    // the address says the intensity the machine is on — and a link that named another one applies it once
    if (pending && pending !== s.preset && (s.presets || []).some((p) => p.id === pending)) {
      const want = pending; pending = "";
      setPreset(want);
      return;
    }
    pending = "";
    if (s.preset) goPreset(s.preset, false);

    /* ── machine limits ── */
    const lim = s.limits || {};
    const rows = [
      ["ליבות פנויות", `${nf(cap.free_cores, 2)} מתוך ${nf(cap.cores)}`,
        cap.basis === "unread" ? "לא נמדד" : (f.cpu_percent === null || f.cpu_percent === undefined) ? nf(cap.load, 2) + " עומס" : nf(f.cpu_percent) + "% תפוס"],
      ["זיכרון (GB)", nf(lim.mem_gb, 1), `${nf(cap.free_mem_gb, 1)} פנוי`],
      ["פריטים בשעה", nf(lim.items_per_hour, 1), nf(s.allowed_rate_per_hour, 1)],
    ];
    $("limits-machine").innerHTML = rows
      .map(([a, b, c]) => `<tr><td>${a}</td><td>${b}</td><td>${c}</td></tr>`)
      .join("");

    /* ── daily quotas ── */
    $("limits-daily").innerHTML = (lim.daily || []).map((d) => {
      const share = Math.min(100, Math.round((Number(d.share) || 0) * 100));
      const cls = share >= 90 ? "bad" : (share >= 70 ? "warn" : "");
      return `<tr><td>${d.service}</td><td>${nf(d.used)} ${d.unit || ""}</td>
        <td><span class="num">${nf(d.limit)}</span><div class="bar"><i class="${cls}" style="width:${share}%"></i></div></td></tr>`;
    }).join("") || `<tr><td colspan="3" class="note">לא הוגדרה מכסה.</td></tr>`;

    /* ── planning figures ── */
    $("p-need").innerHTML = `${plan.open_items ? nf(plan.target_rate_per_hour, 1) : "—"}<small>פריטים/שעה</small>`;
    $("p-machines").textContent = plan.machines_for_target ? nf(plan.machines_for_target) : "—";
    $("p-eta").textContent = plan.eta_hours ? `${nf(plan.eta_hours, 1)} ש׳` : "—";
    if (document.activeElement !== $("p-items")) $("p-items").value = Math.round(plan.open_items || 0);
    if (document.activeElement !== $("p-hours")) $("p-hours").value = Math.round(plan.hours_allowed || 0);
    if (document.activeElement !== $("p-cycle")) $("p-cycle").value = Math.round(plan.cycle_min || 0);

    /* ── fleet ── */
    const fleet = (s.fleet && s.fleet.machines) || [];
    $("fleet").innerHTML = fleet.map((m) => `<tr>
        <td>${m.name}${m.online ? "" : " · כבויה"}</td>
        <td class="num">${nf(m.cores)}</td><td class="num">${nf(m.load, 2)}</td>
        <td class="num">${nf(m.free_mem_gb, 1)} GB</td><td class="num">${nf(m.parallel_items, 1)}</td>
        <td class="num">${nf(m.items_per_hour, 1)}</td><td>${(BIND[m.binding] || ["—"])[0]}</td></tr>`).join("")
      || `<tr><td colspan="7" class="note">אין מכונות מדווחות.</td></tr>`;
    $("fleet-note").textContent = `המכונה שמריצה את הלשכה הזו: ${nf(cap.cores)} ליבות, ${nf(cap.free_mem_gb, 1)} GB פנויים.`;

    /* ── ledger ── */
    const units = (s.units || []).slice().reverse();
    $("ledger").innerHTML = units.slice(0, 12).map((u) => {
      const when = new Date(Number(u.ts) * 1000).toLocaleString("he-IL", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
      return `<tr><td class="num">${when}</td><td>${u.ref || "—"}</td><td class="num">${nf(u.minutes, 0)}</td></tr>`;
    }).join("") || `<tr><td colspan="3" class="note">הספר ריק — קצב יימדד מהפריטים שיירשמו.</td></tr>`;
    $("ledger-note").textContent = units.length
      ? `${one(units.length, "רשומה", "רשומות")}; ${one(pace.items_24h, "פריט", "פריטים")} ב-24 השעות האחרונות.`
      : "כל פריט שנסגר נרשם כאן.";
  }

  async function load() {
    try {
      const r = await fetch(api("api/state"), { headers: { accept: "application/json" } });
      if (!r.ok) throw new Error(binaSaid(r.status));
      applyState(await r.json());
    } catch (e) {
      $("v-text").textContent = `לא הצלחתי לקרוא את המצב: ${e.message}`;
      $("v-badge").className = "badge v-behind";
      $("v-badge").textContent = "שגיאה";
    }
  }

  async function post(path, body, msgEl) {
    try {
      const r = await fetch(api(path), {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json" },
        body: JSON.stringify(body),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || binaSaid(r.status));
      if (msgEl) { msgEl.className = "msg"; msgEl.textContent = "נשמר."; }
      await load();
      return j;
    } catch (e) {
      if (msgEl) { msgEl.className = "msg bad"; msgEl.textContent = `לא נשמר: ${e.message}`; }
      return null;
    }
  }

  const setPreset = (id) => post("api/preset", { preset: id }, $("preset-msg"));

  $("p-save").addEventListener("click", () => post("api/plan", {
    open_items: Number($("p-items").value),
    hours_allowed: Number($("p-hours").value),
    cycle_min: Number($("p-cycle").value),
  }, $("p-msg")));

  $("refresh").addEventListener("click", load);

  load();
  setInterval(load, 30000);
})();
