/* host.js — ONE computer of the herd: its resources, its network, its storage, its SSH access.
 *
 * The owner, 2026-10-21 (DGO-890): "machine app and computers app should merge so every dgo shows his
 * computer in computers and you can see open there the resource view exact or better from what we have
 * now in machine app and network view (inbound and outbound) … all accessible from the vps".
 *
 * WHAT IS HERE. The resource view is machine's own screen, moved: the five tiles, the chart, the details,
 * the services grid, the storage and the cleanup — the same numbers, the same colours, the same words.
 * It is fed by `api/hosts/<where>/machine/api/overview`, which is THIS computer's machine service or, for
 * a linked office's computer, that office's machine through the door (apps/computers/herd.py). Where a
 * computer runs the security app and not machine (the Mac does), the same view is drawn from security's
 * own reading of the machine (`api/host/overview`, machine's shape) and the details say which one spoke.
 * The network view is that computer's security service: who came in, where it went out, its router.
 *
 * Every URL is RELATIVE (the console embeds this app at /a/computers/). `api`, `esc`, `$`, `S`, the
 * dialogs and `binaAsk`/`binaTell` are app.js's; this file adds the page and nothing global but `Host`.
 */
"use strict";

const Host = (() => {
  const T = { where: "", tab: "res", grid: null, gridFor: "", timer: 0, gen: 0, chart: null, clean: null,
              win: "24h", detail: null, dgen: 0, gIn: null, gOut: null };

  // ── words and numbers (machine's own) ────────────────────────────────────────────────────────────
  const fmtBytes = (n) => {
    if (!Number.isFinite(n) || n <= 0) return "0 B";
    const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0, v = n;
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return `${v >= 10 || i === 0 ? v.toFixed(0) : v.toFixed(1)} ${u[i]}`;
  };
  const fmtRate = (n) => fmtBytes(n) + "/s";
  const pctTxt = (n) => (Number.isFinite(n) ? `${n.toFixed(n >= 10 ? 0 : 1)}%` : "—");
  const N = (v) => `<span class="num">${esc(String(v))}</span>`;
  const ago = (s) => (s < 90 ? L(`לפני ${Math.round(s)} שנ׳`, `${Math.round(s)} s ago`) : s < 5400 ? L(`לפני ${Math.round(s / 60)} דק׳`, `${Math.round(s / 60)} min ago`) : L(`לפני ${Math.round(s / 3600)} שע׳`, `${Math.round(s / 3600)} h ago`));
  const tone = (v) => (v >= 90 ? "red" : v >= 75 ? "yellow" : "green");
  // (the `_HE` tables hold the words in the office's language — L, bina-lang.js; their keys are the data's values)
  const STATUS_HE = { running: L("פועל", "running"), exited: L("הסתיים", "exited"), created: L("נוצר", "created"), restarting: L("מופעל מחדש", "restarting"),
                      paused: L("מושהה", "paused"), dead: L("מת", "dead"), removing: L("מוסר", "removing") };
  const HEALTH_HE = { healthy: L("תקין", "healthy"), unhealthy: L("לא תקין", "unhealthy"), starting: L("מתחיל", "starting") };
  const RISK_HE = { low: L("נמוך", "low"), medium: L("בינוני", "medium"), high: L("גבוה", "high") };
  const CLEAN_HE = {
    docker_prune_keep_rollback: [L("ניקוי כל מה שאינו בשימוש — גרסת החזרה של כל יישום נשמרת", "Clean up what nothing uses — each app's rollback kept"), L("מסיר מכולות שנעצרו ונשכחו (לעולם לא של שירות), את מטמון הבנייה וכל תמונה שאף מכולה לא משתמשת בה, חוץ מתג ה-rollback האחרון של כל יישום.", "Removes stopped containers left behind (never a service's), the build cache and every image no container uses, except each app's newest rollback tag.")],
    docker_container_prune: [L("ניקוי מכולות שנעצרו", "Clean up stopped containers"), L("מסיר מכולות שכבר נעצרו. שירותים שרצים לא נפגעים.", "Removes containers that already stopped. Running services are not touched.")],
    docker_image_prune_dangling: [L("ניקוי שכבות תמונה יתומות", "Clean up orphan image layers"), L("מסיר שכבות תמונה בלי תג, שנשארו מבניות חוזרות.", "Removes untagged image layers left behind by repeated builds.")],
    docker_builder_prune_all: [L("ניקוי מטמון הבנייה", "Clean up the build cache"), L("מסיר את מטמון הבנייה. הבניות הבאות עשויות להימשך יותר.", "Removes the build cache. The next builds may take longer.")],
    docker_image_prune_all: [L("ניקוי תמונות שאינן בשימוש", "Clean up unused images"), L("מסיר תמונות שאף מכולה לא משתמשת בהן. אפשר למשוך או לבנות אותן שוב.", "Removes images no container uses. They can be pulled or built again.")],
  };
  const cleanHe = (o) => CLEAN_HE[o.id] || [o.title || o.id, o.description || ""];
  const KIND_HE = { "public": L("ציבורי", "public"), "private": L("פרטי", "private"), remote: L("לשכה מקושרת", "linked office"), auth: L("כניסה", "sign-in"),
                    door: L("דלת", "door"), none: L("ללא נתב", "no router"), link: L("קישור בין לשכות", "link between offices") };
  // a chart names no colour of its own: the palette's line steps, read where they are written
  const tok = (n) => getComputedStyle(document.documentElement).getPropertyValue("--" + n).trim();
  const colors = () => ({ cpu: tok("sky-d"), mem: tok("olive-d"), disk: tok("plum-d"), net: tok("lime-d") });
  const el = (id) => document.getElementById(id);
  const hd = (where) => (S.hd[where] = S.hd[where] || {});

  // ── reads ────────────────────────────────────────────────────────────────────────────────────────
  const read = (where, svc, path, q) => api("api/hosts/" + encodeURIComponent(where) + "/" + svc + "/" + path + (q ? "?" + q : ""));

  /** The resource view's figures: machine's own, or — where machine does not answer — security's reading
   *  of the same machine. Kept in S.hd[where] so the fleet list and this page draw one answer. */
  // A read has a time limit: a source that never answers is a source that did not answer, said as such — not a
  // page that waits on it (the Dell, 2026-11-10: «מחשבים > מחשב הזה לא מפסיק לטעון את המדדים»).
  // Above the server's own 10 s (herd.py), so its worded answer wins whenever it has one; the timer is cleared.
  const READ_LIMIT_S = 15;
  const timed = (p) => {
    let t = 0;
    const late = new Promise((done) => { t = setTimeout(() => done({ ok: false, status: 0,
      d: { error: `${binaSaid(0)} ${L(`אחרי ${READ_LIMIT_S} שניות`, `after ${READ_LIMIT_S} seconds`)}` } }), READ_LIMIT_S * 1000); });
    return Promise.race([p, late]).finally(() => clearTimeout(t));
  };
  // `res`: the resource screen's tick — the figures AND the services card, each container as the row that card
  // paints (28 KB for the HP's 104, not 113). `brief`: the fleet list's few figures and no services at all.
  async function overview(where, brief, res) {
    const h = hd(where);
    // ticks come every 5 s and a read may take longer: only the newest read of this computer writes its state
    const seq = (h.seq = (h.seq || 0) + 1);
    // an office that does not give this one its machine service (the HP to the hub — machine's writes have no fence)
    // is read from security at once, not after a 404 on every tick (DGO-2886: 115–279 ms before the HP's figure)
    const row = typeof herdComputer === "function" ? herdComputer(where) : null;
    const q = brief ? "brief=1" : res ? "res=1" : "";
    let r = row && row.gives && row.gives.machine === false
      ? { ok: false, status: 404, d: { error: L("הלשכה הזאת לא נותנת את שירות המכונה", "This office does not give its machine service") } }
      : await timed(read(where, "machine", "api/overview", q));
    let src = "machine";
    const tried = [[L("שירות המכונה", "The machine service"), r]];
    if (!r.ok && r.status !== 401 && r.status !== 403) {
      const s = await timed(read(where, "security", "api/host/overview", q));
      tried.push([L("יישום האבטחה", "The security app"), s]);
      if (s.ok) { r = s; src = "security"; }
    }
    if (h.seq !== seq) return h;                     // a newer read of this computer has started: it writes
    if (r.ok && r.d && r.d.cpu) {
      Object.assign(h, { ov: r.d, src, at: Date.now(), err: "", errs: null, since: 0 });
      if (!brief) h.full = true;
    } else {
      // which source did not answer, each in its own words, and since when (the page says it instead of a loader)
      const errs = tried.filter(([, x]) => !(x.ok && x.d && x.d.cpu)).map(([who, x]) => [who, (x.d && x.d.error) || binaSaid(x.status)]);
      Object.assign(h, { err: (r.d && r.d.error) || binaSaid(r.status), errs, since: h.since || Date.now(), at: h.at || 0 });
    }
    return h;
  }
  // the CPU's heat and who holds the heavy-work slot: the machine service's own read (api/power), beside the overview —
  // «מה רץ עכשיו ומי הריץ אותו, עומס, זיכרון וחום» (DGO-1797). A computer whose machine service does not answer
  // shows no heat and «לא נמדד», never a loader.
  async function power(where) {
    const h = hd(where);
    const seq = (h.pwSeq = (h.pwSeq || 0) + 1);      // as overview: only the newest read writes
    const row = typeof herdComputer === "function" ? herdComputer(where) : null;
    const r = row && row.gives && row.gives.machine === false ? { ok: false, status: 404 }   // not given: no 404 each tick
      : await timed(read(where, "machine", "api/power"));
    if (h.pwSeq === seq) h.pw = r.ok && r.d ? r.d : null;
    return h;
  }
  async function summary(where) {
    const h = hd(where);
    const r = await timed(read(where, "security", "api/summary", "hours=24"));   // the fleet's «בודק…» ends too
    if (r.ok && r.d && r.d.kpi) Object.assign(h, { sum: r.d, sumErr: "", sumStatus: 200, sumAt: Date.now() });
    else Object.assign(h, { sum: null, sumErr: (r.d && r.d.error) || binaSaid(r.status), sumStatus: r.status });
    return h;
  }

  // ── the page ─────────────────────────────────────────────────────────────────────────────────────
  /** `opt` is the network tab's half of the path: its window (`1h|24h|7d`) and the address opened over it. */
  function open(where, tab, opt) {
    const o = opt || {};
    const same = T.where === where;
    T.where = where;
    T.tab = tab || "res";
    T.win = WIN[o.win] ? o.win : "24h";
    T.gen++;
    clearInterval(T.timer);
    const body = el("hBody");
    if (!same || !body || body.dataset.tab !== T.tab || (T.tab === "net" && body.dataset.win !== T.win)) {
      el("vHost").innerHTML = `<div id="hNotice"></div><div id="hBody" data-tab="${esc(T.tab)}" data-win="${esc(T.win)}">${skeleton(T.tab)}</div>`;
      T.grid = null;
      T.gridFor = "";
      dropGrids();
      if (T.tab === "res") wireChart();
    }
    const was = T.detail, d = T.tab === "net" && o.detail ? o.detail : null;
    T.detail = d;
    const shown = was && d && same && was.dir === d.dir && was.ip === d.ip && el("netModal") && !el("netModal").classList.contains("hidden");
    if (d && !shown) openDetail(where, d);
    else if (!d && was) closeDetail();
    tick();
    // the resource figures move every five seconds (machine samples every ten); the rest every half minute
    T.timer = setInterval(() => { if (!document.hidden) tick(); }, T.tab === "res" ? 5000 : 30000);
  }
  function close() { clearInterval(T.timer); T.timer = 0; T.where = ""; T.gen++; if (T.detail) { T.detail = null; closeDetail(); } }

  function skeleton(tab) {
    if (tab === "net") return netSkeleton();
    if (tab === "disk") return diskSkeleton();
    if (tab === "ssh") return '<div id="hSsh"></div>';
    return resSkeleton();
  }

  async function tick() {
    const where = T.where, gen = T.gen;
    if (!where) return;
    if (T.tab === "net") {
      const got = await loadNet(where, T.win);
      if (gen === T.gen) paintNet(where, Object.assign(hd(where), got));
    } else if (T.tab === "disk") {
      const h = await overview(where, false);
      if (where === "local" && h.src === "machine" && !T.clean) {
        const r = await read("local", "machine", "api/cleanup/options");
        T.clean = r.ok && r.d ? (r.d.options || []) : [];
      }
      if (gen === T.gen) paintDisk(where, h);
    } else if (T.tab === "ssh") {
      if (gen === T.gen) paintSsh(where);
    } else {
      // the figure first, from the small read a phone takes in a fraction of a second; the services card is
      // 28 KB and lands after the numbers are already on the screen (msg 2813, DGO-2886)
      if (!hd(where).ov) {
        const [hb] = await Promise.all([overview(where, true), power(where)]);
        if (gen === T.gen && hb.ov) paintRes(where, hb, true);
      }
      const [h] = await Promise.all([overview(where, false, true), power(where)]);
      if (gen === T.gen) paintRes(where, h);
    }
    if (gen === T.gen && typeof onHostPainted === "function") onHostPainted(where);
  }

  function notice(html) { const n = el("hNotice"); if (n) n.innerHTML = html || ""; }
  function noResources(h) {
    const said = (h.errs && h.errs.length ? h.errs : [["", h.err || L("אין תשובה", "No answer")]])
      .map(([who, why]) => (who ? `<b>${esc(who)}</b>: ` : "") + esc(why)).join(" · ");   // each source in its own words
    const since = h.since ? L(" — אין תשובה מאז ", " — no answer since ") + esc(new Date(h.since).toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit" })) : "";
    return alertBox("warn", `<b>${L("המשאבים של המחשב הזה לא נקראו", "This computer's resources were not read")}${since}.</b> ` + said +
      '<div class="small">' + L("את המשאבים מספר שירות המכונה של המחשב עצמו, ואם הוא אינו פועל שם — יישום האבטחה שלו. " +
      "מחשב של לשכה מקושרת נקרא דרך הקישור, ולכן גם קישור שנפל נראה כך. הדף מנסה שוב לבד.",
      "The resources are told by the computer's own machine service, or — where it does not run — by its security app. " +
      "A linked office's computer is read through the link, so a link that fell looks like this too. The page tries again by itself.") + "</div>");
  }
  // no figure ever arrived: each one reads «לא נמדד» — the skeleton was a loader that never ended
  const UNMEASURED = `<span class="muted">${L("לא נמדד", "Not measured")}</span>`;
  function unmeasured(ids) {
    ids.forEach((id) => { const n = el(id); if (n) { n.classList.remove("skel"); n.innerHTML = UNMEASURED; } });
  }

  // ── resources (machine's screen) ─────────────────────────────────────────────────────────────────
  function resSkeleton() {
    const tile = (k, id, chip, below, extra = "") => `<div class="tile pg-kpi"><div class="thead"><div><div class="pg-kpi-k">${k}</div>` +
      `<div class="pg-kpi-v skel" id="${id}">00%</div></div><span class="chip" id="${id}Chip">${chip}</span>${extra}</div>${below}</div>`;
    return `<div class="tiles">
      ${tile(L("מעבד", "CPU"), "hCpu", L("עומס —", "load —"), '<canvas class="spark" id="hSparkCpu"></canvas>', '<span class="chip" id="hHeat" hidden></span>')}
      ${tile(L("זיכרון", "Memory"), "hMem", "—", '<canvas class="spark" id="hSparkMem"></canvas>', '<span class="chip" id="hHostMem" hidden></span>')}
      ${tile(L("אחסון", "Storage"), "hDisk", "—", '<div class="mbar"><div class="mfill" id="hDiskFill"></div></div>')}
      ${tile(L("רשת · הורדה", "Network · download"), "hNet", "—", '<canvas class="spark" id="hSparkNet"></canvas>')}
      ${tile(L("מכולות", "Containers"), "hCont", "—", '<div class="mbar"><div class="mfill" id="hContFill"></div></div>')}
    </div>
    <div class="cols cols-7-5">
      <div class="card"><h3>${L("גרף משאבים", "Resources chart")} <span class="legend" id="hLegend"></span></h3>
        <div class="chart-wrap"><canvas class="rchart" id="hChart"></canvas><div class="chart-tip" id="hTip"></div></div></div>
      <div class="card"><h3>${L("פרטי המחשב", "The computer's details")}</h3><div class="kv" id="hInfo"></div></div>
    </div>
    <div class="card"><h3><span>${L("שירותים פעילים", "Running services")}</span><span class="small muted" id="hSvcHint"></span></h3><div id="hSvc"></div></div>`;
  }

  // swap, and whether somebody sits at the computer (heavy work waits while they do): from «מכונה»'s own screen, which
  // is here now (DGO-4097)
  function swapTxt(m) {
    if (!m || m.swap_total == null) return UNMEASURED;
    if (!m.swap_total) return L("אין — מחסור בזיכרון יקפיא את המחשב", "none — short memory will freeze the computer");
    return `${N(fmtBytes(m.swap_used))} ${L("מתוך", "of")} ${N(fmtBytes(m.swap_total))}`;
  }
  function deskTxt(d) {
    if (!d || d.in_use == null) return d && d.why ? `<span title="${esc(d.why)}">${UNMEASURED}</span>` : UNMEASURED;
    const at = d.idle_s == null ? "" : ` · ${L("קלט אחרון", "last input")} ${esc(ago(d.idle_s))}`;
    return (d.in_use ? L("יושבים מול המחשב", "somebody is at it") : L("אין אף אחד", "nobody")) + at;
  }

  // the heavy-work slot (scripts/lib.sh heavy_admit), whose holder line is «<label> | pid N on <host> | since <UTC>»:
  // the label raw and LTR (it is the job's own words — «ci go-test · <commit> · run <n>»), the time in local hours
  function heavyTxt(hv) {
    if (!hv || hv.held == null) return UNMEASURED;
    if (!hv.held) return L("פנויה", "free");
    // read from the END: a label may hold « | » itself, and the server's 300-character cut drops the tail first
    const parts = String(hv.holder || "").split(" | ");
    const full = parts.length >= 3, label = full ? parts.slice(0, -2).join(" | ") : parts[0];
    const since = full ? parts[parts.length - 1] : "";
    const t = since ? new Date(since.replace(/^since /, "").replace(" UTC", "Z").replace(" ", "T")) : null;
    // a slot held since another day says the day: a stuck job is what this row is for
    const hm = t && !isNaN(t) ? t.toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit" }) : "";
    const day = hm && t.toDateString() !== new Date().toDateString() ? t.toLocaleDateString(LOC, { day: "numeric", month: "numeric" }) + " " : "";
    const at = hm ? L(" · מאז ", " · since ") + N(day + hm) : "";
    // the job's name reads; its commit and run number are a hover away, with the whole line
    const what = String(label || "?").split(" · ")[0];
    return `<span class="mono" dir="ltr" title="${esc(hv.holder)}">${esc(what)}</span>${at}`;
  }
  function setFill(id, value, state) {
    const n = el(id); if (!n) return;
    const v = Math.max(0, Math.min(100, Number(value) || 0));
    n.style.width = `${v}%`; n.className = "mfill " + (state || tone(v));
  }
  function fitCanvas(cv, cssH) {
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth || cv.parentElement.clientWidth;
    cv.width = Math.round(w * dpr); cv.height = Math.round(cssH * dpr);
    const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h: cssH };
  }
  function drawSpark(id, series, color, max) {
    const cv = el(id); if (!cv) return;
    const { ctx, w, h } = fitCanvas(cv, 34);
    ctx.clearRect(0, 0, w, h);
    if (series.length < 2) return;
    const mx = max || Math.max(1, ...series), last = series.length - 1;
    const X = (i) => 2 + i * (w - 4) / last, Y = (v) => h - 2 - (Math.max(0, Math.min(mx, v)) / mx) * (h - 5);
    ctx.beginPath(); series.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
    ctx.lineTo(X(last), h); ctx.lineTo(X(0), h); ctx.closePath(); ctx.fillStyle = color + "22"; ctx.fill();
    ctx.beginPath(); series.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
    ctx.strokeStyle = color; ctx.lineWidth = 1.5; ctx.lineJoin = "round"; ctx.stroke();
    ctx.beginPath(); ctx.arc(X(last), Y(series[last]), 2.2, 0, 7); ctx.fillStyle = color; ctx.fill();
  }
  function drawChart(history) {
    const cv = el("hChart"); if (!cv) return;
    const C = colors(), { ctx, w, h } = fitCanvas(cv, 230), padB = 18, padT = 8;
    ctx.clearRect(0, 0, w, h); ctx.direction = "ltr";
    ctx.strokeStyle = tok("line"); ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) { const y = padT + (h - padB - padT) * i / 4; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke(); }
    ctx.fillStyle = tok("muted"); ctx.font = "10px system-ui"; ctx.textAlign = "left";
    [100, 75, 50, 25, 0].forEach((p, i) => { const y = padT + (h - padB - padT) * i / 4; ctx.fillText(p + "%", 3, y + (i === 0 ? 9 : -2)); });
    const n = history.length;
    if (n < 2) { ctx.textAlign = "center"; ctx.font = "12px system-ui"; ctx.fillText(L("אוסף נתונים…", "Collecting data…"), w / 2, h / 2); T.chart = null; return; }
    const netMax = Math.max(1, ...history.map((r) => Math.max(r.rx || 0, r.tx || 0)));
    const Y = (v) => padT + (1 - Math.max(0, Math.min(100, v)) / 100) * (h - padB - padT);
    const px = (i) => 2 + i * (w - 4) / (n - 1);
    for (const [key, color] of [["cpu", C.cpu], ["mem", C.mem], ["disk", C.disk]]) {
      ctx.beginPath(); history.forEach((r, i) => (i ? ctx.lineTo(px(i), Y(r[key] || 0)) : ctx.moveTo(px(i), Y(r[key] || 0))));
      ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.lineJoin = "round"; ctx.stroke();
      if (key === "cpu") { ctx.lineTo(px(n - 1), h - padB); ctx.lineTo(px(0), h - padB); ctx.closePath(); ctx.fillStyle = color + "14"; ctx.fill(); }
    }
    ctx.setLineDash([4, 3]); ctx.beginPath();
    history.forEach((r, i) => { const y = Y((Math.max(r.rx || 0, r.tx || 0) / netMax) * 100); i ? ctx.lineTo(px(i), y) : ctx.moveTo(px(i), y); });
    ctx.strokeStyle = C.net; ctx.lineWidth = 1.5; ctx.stroke(); ctx.setLineDash([]);
    const hm = (r) => new Date(r.t * 1000).toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit" });
    ctx.fillStyle = tok("muted"); ctx.font = "10px system-ui";
    ctx.textAlign = "left"; ctx.fillText(hm(history[0]), 3, h - 4);
    ctx.textAlign = "right"; ctx.fillText(hm(history[n - 1]), w - 3, h - 4);
    T.chart = { px, n, history, h };
  }
  function wireChart() {
    const cv = el("hChart"); if (!cv) return;
    cv.addEventListener("mousemove", (ev) => {
      const tip = el("hTip");
      if (!T.chart) { tip.style.opacity = 0; return; }
      const x = ev.clientX - cv.getBoundingClientRect().left, { px, n, history } = T.chart;
      let best = 0, bd = 1e9;
      for (let i = 0; i < n; i++) { const d = Math.abs(px(i) - x); if (d < bd) { bd = d; best = i; } }
      const r = history[best];
      const t = new Date(r.t * 1000).toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      tip.innerHTML = `<b>${t}</b><span class="r">${L("מעבד", "CPU")} ${N(pctTxt(r.cpu))} · ${L("זיכרון", "memory")} ${N(pctTxt(r.mem))}</span>` +
        `<span class="r">${L("אחסון", "storage")} ${N(pctTxt(r.disk))}</span><span class="r">${L("הורדה", "down")} ${N(fmtRate(r.rx))} · ${L("העלאה", "up")} ${N(fmtRate(r.tx))}</span>`;
      tip.style.left = px(best) + "px"; tip.style.top = (T.chart.h * 0.28) + "px"; tip.style.opacity = 1;
    });
    cv.addEventListener("mouseleave", () => { el("hTip").style.opacity = 0; });
  }

  // `figuresOnly`: the first paint of the small read — the tiles and the chart, not yet the services card
  function paintRes(where, h, figuresOnly) {
    const d = h.ov;
    if (!d) { notice(noResources(h)); unmeasured(["hCpu", "hMem", "hDisk", "hNet", "hCont", "hInfo", "hSvc"]); return; }
    notice(h.err ? alertBox("warn", L("<b>הקריאה האחרונה נכשלה</b> — ", "<b>The last read failed</b> — ") + esc(h.err) + L(". מוצגים המספרים מ", ". Showing the numbers from ") + esc(ago((Date.now() - h.at) / 1000)) + ".") : "");
    document.querySelectorAll("#hBody .skel").forEach((n) => n.classList.remove("skel"));
    const C = colors(), hist = d.history || [], nr = d.net_rate || { rx: 0, tx: 0 };
    el("hCpu").innerHTML = N(pctTxt(d.cpu.percent)); el("hCpuChip").innerHTML = `${L("עומס", "load")} ${N(d.cpu.load1 ?? "—")}`;
    const pw = h.pw || {}, heat = (pw.heat || {}).pkg_c, hh = el("hHeat");
    hh.hidden = heat == null;
    if (heat != null) {
      // the heat guard's own steps (scripts/host-power.sh): it slows the CPU from 76°C, and most from 88°C
      hh.className = "chip" + (heat >= 88 ? " bad" : heat >= 76 ? " warn" : "");
      hh.innerHTML = `${L("חום", "heat")} ${N(heat + "°")}`;
      hh.title = L("החום של המעבד, מהחיישן שלו (°C)", "The CPU's heat, from its own sensor (°C)");
    }
    el("hMem").innerHTML = N(pctTxt(d.memory.percent));
    el("hMemChip").innerHTML = N(`${fmtBytes(d.memory.used)} / ${fmtBytes(d.memory.total)}`);
    const vh = d.vm_host, hm = el("hHostMem");
    hm.hidden = !vh;
    if (vh) {
      hm.className = "chip" + (vh.short ? " bad" : "");
      hm.innerHTML = `${L("המחשב:", "The computer:")} ${N(fmtBytes(vh.mem_free))} ${L("פנוי", "free")}`;
      hm.title = L(`זיכרון פנוי במחשב שמריץ את הלשכה, מתוך ${fmtBytes(vh.mem_total)} · נמדד ${ago(vh.age_s)}.`,
                   `Free memory on the computer that runs the office, of ${fmtBytes(vh.mem_total)} · measured ${ago(vh.age_s)}.`) +
        (vh.short ? L(" כמעט לא נשאר: כשהוא אוזל, הלשכה כולה מפסיקה לענות.", " Almost none is left: when it runs out, the whole office stops answering.") : "");
    }
    const disk = (d.storage || {}).root || {};
    el("hDisk").innerHTML = N(pctTxt(disk.percent)); el("hDiskChip").innerHTML = `${N(fmtBytes(disk.free))} ${L("פנוי", "free")}`; setFill("hDiskFill", disk.percent);
    el("hNet").innerHTML = N(fmtRate(nr.rx)); el("hNetChip").innerHTML = `${L("העלאה", "up")} ${N(fmtRate(nr.tx))}`;
    const dk = d.docker || {}, total = dk.containers_total || 1;
    el("hCont").innerHTML = N(`${dk.containers_running || 0}/${dk.containers_total || 0}`);
    el("hContChip").innerHTML = dk.containers_unhealthy ? `${N(dk.containers_unhealthy)} ${L("לא תקינות", "unhealthy")}` : L("כולן תקינות", "all healthy");
    el("hContChip").className = `chip ${dk.containers_unhealthy ? "bad" : "ok"}`;
    setFill("hContFill", (dk.containers_running || 0) / total * 100, dk.containers_unhealthy ? "red" : "green");
    drawChart(hist);
    el("hLegend").innerHTML = [[L("מעבד", "CPU"), C.cpu, pctTxt(d.cpu.percent)], [L("זיכרון", "Memory"), C.mem, pctTxt(d.memory.percent)],
      [L("אחסון", "Storage"), C.disk, pctTxt(disk.percent)], [L("רשת", "Network"), C.net, fmtRate(Math.max(nr.rx, nr.tx))]]
      .map(([k, c, v]) => `<span class="li"><span class="sw" style="background:${c}"></span>${k}<b>${v}</b></span>`).join("");
    drawSpark("hSparkCpu", hist.map((r) => r.cpu), C.cpu, 100);
    drawSpark("hSparkMem", hist.map((r) => r.mem), C.mem, 100);
    drawSpark("hSparkNet", hist.map((r) => Math.max(r.rx || 0, r.tx || 0)), C.net);
    const up = d.host.uptime_seconds;
    const upTxt = up ? (up >= 86400 ? `${N((up / 86400).toFixed(1))} ${L("ימים", "days")}` : `${N((up / 3600).toFixed(1))} ${L("שעות", "hours")}`) : "—";
    const c = herdComputer(where) || {};
    el("hInfo").innerHTML = [
      [L("שם מארח", "Host name"), N(d.host.hostname)], [L("מערכת הפעלה", "Operating system"), N(d.host.os)], [L("ליבה", "Kernel"), N(d.host.kernel)],
      [L("מעבד", "CPU"), `${N(d.cpu.cores)} ${L("ליבות", "cores")} · ${N(d.cpu.model || "—")}`],
      [L("עומס", "Load"), N(`${d.cpu.load1} / ${d.cpu.load5} / ${d.cpu.load15}`)], [L("זמן פעילות", "Uptime"), upTxt],
      [L("לשכה", "Office"), c.local ? L("הלשכה הזאת", "This office") : esc(herdName(c) || where)],
      [L("זיכרון החלפה (swap)", "Swap"), swapTxt(d.memory)],
      [L("ליד המחשב", "At the computer"), deskTxt(pw.desk)],
      [L("עבודה כבדה", "Heavy work"), heavyTxt(pw.heavy)],
      [L("המספרים מאת", "The numbers from"), h.src === "security" ? L("יישום האבטחה של המחשב", "the computer's security app") : L("שירות המכונה של המחשב", "the computer's machine service")],
    ].map(([k, v]) => `<div class="k">${k}</div><div class="v">${v || "—"}</div>`).join("");
    if (!figuresOnly) paintServices(where, d);
  }

  const SVC_COLS = () => {
    const eh = BinaTable.escapeHtml;
    return [
      // eight columns in 900px: the card's width at the console's, with no sideways scroll
      { key: "name", label: L("שירות", "Service"), width: 175, html: (v, r) => '<span class="svc-name" title="' + eh(r.image) + '">' + eh(v) + "</span>" },
      { key: "status", label: L("סטטוס", "Status"), width: 90, html: (v) => '<span class="status ' + eh(v) + '">' + eh(STATUS_HE[v] || v) + "</span>" },
      { key: "health", label: L("תקינות", "Health"), width: 90, html: (v) => (v ? '<span class="status ' + eh(v) + '">' + eh(HEALTH_HE[v] || v) + "</span>" : '<span class="bt-null">—</span>') },
      { key: "cpu_percent", label: L("מעבד", "CPU"), width: 110, align: "end",
        html: (v) => '<span class="num">' + pctTxt(v) + '</span><span class="minibar"><i class="' + tone(v) + '" style="width:' + Math.min(100, v) + '%"></i></span>' },
      { key: "mem_used", label: L("זיכרון", "Memory"), width: 120, align: "end",
        html: (v, r) => '<span class="pair"><span class="num">' + fmtBytes(v) + '</span><span class="small num">' + pctTxt(r.mem_pct) + "</span></span>" },
      { key: "net_total", label: L("רשת", "Network"), width: 130, align: "end",
        html: (v, r) => '<span class="small num">↓' + fmtBytes(r.net_rx) + " ↑" + fmtBytes(r.net_tx) + "</span>" },
      { key: "pids", label: L("תהליכים", "Processes"), width: 85, align: "end" },
      { key: "restart_count", label: L("הפעלות מחדש", "Restarts"), width: 100, align: "end" },
    ];
  };
  function paintServices(where, d) {
    const rows = (d.containers || []).map((c) => ({
      name: c.name, status: c.status, health: c.health || "", cpu_percent: c.cpu_percent || 0,
      mem_used: (c.memory && c.memory.used) || 0, mem_pct: (c.memory && c.memory.percent) || 0,
      net_rx: (c.net && c.net.rx) || 0, net_tx: (c.net && c.net.tx) || 0,
      net_total: ((c.net && c.net.rx) || 0) + ((c.net && c.net.tx) || 0),
      pids: c.pids || 0, restart_count: c.restart_count || 0, image: c.image || "",
    })).sort((a, b) => b.cpu_percent - a.cpu_percent);
    // one is said as one (G86): «שירות אחד», never «1 שירותים»
    el("hSvcHint").textContent = rows.length ? `${rows.length === 1 ? L("שירות אחד", "one service") : rows.length + L(" שירותים", " services")} · ${L("העמוס ביותר ראשון", "busiest first")}` : "";
    if (typeof BinaTable === "undefined") return;
    if (T.grid && T.gridFor === where) { T.grid.setData(rows); return; }
    el("hSvc").innerHTML = "";
    T.grid = BinaTable.create(el("hSvc"), {
      tableId: "computers:services", rowKey: "name", columns: SVC_COLS(), data: rows, height: 520,
      searchPlaceholder: L("סנן שירותים…", "Filter services…"),
      quickFilters: [
        { key: "running", label: STATUS_HE.running, fn: (r) => r.status === "running" },
        { key: "exited", label: STATUS_HE.exited, fn: (r) => r.status === "exited" },
        { key: "unhealthy", label: HEALTH_HE.unhealthy, fn: (r) => r.health === "unhealthy" },
      ],
      emptyText: L("אין שירותים להצגה", "No services to show"), noMatchText: L("אין שירותים תואמים לסינון", "No services match the filter"),
    });
    T.gridFor = where;
  }

  // ── network (that computer's security app) ───────────────────────────────────────────────────────
  // The owner, 2026-11-01, over vps1's empty tab: «make sure perfect full inbound and outbound overview and in
  // detail … a reliable cyber visualiser giving you full observability and control». So three depths: the
  // OVERVIEW (the figures, where it comes from, what it reaches — and what this view itself can see: a source
  // that is blind is said, never shown as an empty list), the DETAIL (every address that came in and every
  // destination that was called, in the office's grid), and ONE address opened (its requests, sign-ins and
  // flows). The window and the opened address are the path (`net/7d/in/<ip>`): a reload lands on the same
  // screen. Control — a ban, a rule, enforcement — is the security app's own, one button away.
  const WIN = { "1h": [1, L("השעה האחרונה", "the last hour"), L("שעה", "Hour")], "24h": [24, L("24 השעות האחרונות", "the last 24 hours"), L("יממה", "Day")],
                "7d": [168, L("7 הימים האחרונים", "the last 7 days"), L("שבוע", "Week")] };
  const winOf = (w) => WIN[w] || WIN["24h"];
  const LIST_LIMIT = 1000;
  const netRoute = (where, win, detail) => "c/" + where + "/net" + (win && win !== "24h" ? "/" + win : "") +
    (detail ? "/" + detail.dir + "/" + detail.ip : "");
  const fmtN = (v) => Number(v || 0).toLocaleString(LOC);
  const agoLong = (s) => (s >= 172800 ? L(`לפני ${Math.round(s / 86400)} ימים`, `${Math.round(s / 86400)} days ago`) : ago(Math.max(0, s)));
  const sinceTs = (ts) => (ts ? agoLong(Date.now() / 1000 - ts) : "—");
  const tm = (ts) => (ts ? new Date(ts * 1000).toLocaleString(LOC, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—");
  const KIND_TIP = { "public": L("אתר או שירות שפתוח לכולם", "A site or service open to everyone"), "private": L("יישום של הלשכה, מאחורי הכניסה", "An app of the office, behind the sign-in"),
                     remote: L("לשכה מקושרת שפתחה כאן יישום", "A linked office that opened an app here"), auth: L("דף הכניסה של הלשכה", "The office's sign-in page"),
                     door: L("דלת הקישור בין הלשכות", "The door of the link between offices"), none: L("כתובת שאף נתב לא מכיר — בדרך כלל סריקה", "An address no router knows — usually a scan"),
                     link: L("התנועה של הקישור בין הלשכות", "The traffic of the link between offices") };
  // what the edge calls a router is an id, not a name: the office's words for the ones that are its own
  const APP_HE = { authentik: L("הכניסה של הלשכה", "The office's sign-in"), "forward-auth": L("הכניסה של הלשכה", "The office's sign-in"),
                   "dgo-net": L("הקישור בין הלשכות", "The link between offices"), "dgo-extend-link-door": L("דלת הקישור", "The link's door"), "@host": L("המכונה עצמה", "The machine itself") };
  const appText = (a) => {
    const id = String((a && typeof a === "object" ? a.app : a) || ""), title = (a && a.title) || "";
    if (APP_HE[id]) return APP_HE[id];
    if (id.startsWith("site:")) return L("אתר · ", "Site · ") + id.slice(5);
    return (title && title !== id ? title : id) || L("ללא יישום", "No app");
  };
  // a name nobody translated stays an identifier, shown as one (mono, left to right)
  const appHtml = (a) => {
    const id = String((a && typeof a === "object" ? a.app : a) || ""), t = appText(a);
    return t === id && !APP_HE[id] ? `<span class="tok">${esc(id)}</span>` : esc(t);
  };
  const PORT_HE = { "22/tcp": "SSH", "25/tcp": L("דואר נכנס", "incoming mail"), "53/udp": "DNS", "53/tcp": "DNS", "80/tcp": L("אתרים (HTTP)", "sites (HTTP)"),
                    "443/tcp": L("אתרים (HTTPS)", "sites (HTTPS)"), "443/udp": L("אתרים (HTTP/3)", "sites (HTTP/3)"), "465/tcp": L("דואר (SMTPS)", "mail (SMTPS)"),
                    "587/tcp": L("דואר יוצא", "outgoing mail"), "993/tcp": L("תיבות דואר (IMAPS)", "mailboxes (IMAPS)"),
                    "3478/udp": L("וידאו (TURN)", "video (TURN)"), "10000/udp": L("וידאו (Meet)", "video (Meet)"), "0/icmp": L("פינג (ICMP)", "ping (ICMP)") };
  const STATE_HE = { banned: [L("חסומה", "banned"), "bad"], would: [L("הייתה נחסמת", "would be banned"), "warn"], trusted: [L("נכנסה בשם משתמש", "signed in"), "ok"],
                     allowed: [L("ברשימת ההיתר", "on the allow list"), "ok"], herd: [L("לשכה בעדר", "an office of the herd"), "ok"], own: [L("המחשב הזה", "this computer"), "ok"],
                     blocked: [L("חסום", "blocked"), "bad"] };
  // the link's door writes the OFFICE that came through it where an address would be (`macbook`): that is the
  // herd, not a stranger — and it has no address of its own to open
  const isIp = (v) => /^[0-9.]+$|:/.test(String(v || ""));
  const netState = (r) => STATE_HE[r.state] || (r.ip && !isIp(r.ip) ? [L("לשכה מקושרת", "linked office"), "ok"]
    : r.local ? [L("פנימית", "internal"), "unset"] : [L("לא מוכרת", "unknown"), "unset"]);
  const pill = ([t, cls]) => `<span class="pill ${cls}">${esc(t)}</span>`;
  const idHtml = (v) => `<span class="tok">${esc(v)}</span>`;

  function netSkeleton() {
    const [, span] = winOf(T.win);
    const k = (label, id) => `<div class="pg-kpi is-zero"><div class="pg-kpi-k">${label}</div><div class="pg-kpi-v num" id="${id}">—</div><span class="sub" id="${id}Sub"></span></div>`;
    const seg = Object.keys(WIN).map((w) => `<button type="button" role="tab" data-net-win="${w}" aria-selected="${w === T.win}" ` +
      `title="${L("הנכנסים והיוצאים של ", "What came in and went out in ")}${esc(WIN[w][1])}">${WIN[w][2]}</button>`).join("");
    const card = (title, id) => `<div class="card"><h3><span>${title}</span><span class="small muted" id="${id}Hint">${span}</span></h3>` +
      `<div id="${id}"><div class="spin">${L("טוען…", "Loading…")}</div></div></div>`;
    return `<div class="netbar"><div class="seg" role="tablist" aria-label="${L("חלון הזמן", "Time window")}">${seg}</div><span class="small muted" id="nAt"></span></div>
      <div class="pg-kpis netkpis">${k(L("בקשות נכנסות", "Incoming requests"), "nReq")}${k(L("כתובות", "Addresses"), "nAddr")}${k(L("היו נחסמות", "Would be banned"), "nWould")}` +
      `${k(L("כניסות שנכשלו", "Failed sign-ins"), "nFail")}${k(L("יעדים יוצאים", "Outbound destinations"), "nOut")}</div>
      <div class="facts netsrc" id="nSrc"></div>
      <div class="cols cols-2">${card(L("מאיפה נכנסים", "Where they come from"), "nFrom")}${card(L("מה נפתח מבחוץ", "What is opened from outside"), "nReach")}</div>
      ${card(L("מי נכנס", "Who came in"), "nIn")}${card(L("לאן יוצאים", "Where it goes out"), "nOut2")}
      <div class="card"><h3><span>${L("הרשת והנתב", "The network and the router")}</span><span class="small muted" id="nNetAt"></span></h3><div id="nNet"></div></div>`;
  }
  /** The network tab's reads for one window, RETURNED rather than written: the caller keeps them only if the
   *  screen is still the one that asked (a 24h answer arriving after the switch to 7d is dropped). */
  async function loadNet(where, win) {
    const hrs = winOf(win)[0];
    // each with the same limit as the resource reads: a read that hangs ends as «no answer», never as «טוען…» for good
    const [s, i, o, n] = await Promise.all([timed(read(where, "security", "api/summary", "hours=" + hrs)),
      timed(read(where, "security", "api/inbound", `hours=${hrs}&limit=${LIST_LIMIT}`)),
      timed(read(where, "security", "api/outbound", `hours=${hrs}&limit=${LIST_LIMIT}`)), timed(read(where, "security", "api/network"))]);
    // this tab's own window: the fleet's row keeps reading the day (`summary`), into its own fields
    const got = s.ok && s.d && s.d.kpi ? { nsum: s.d, nsumErr: "", nsumStatus: 200, nsumAt: Date.now() }
      : { nsum: null, nsumErr: (s.d && s.d.error) || binaSaid(s.status), nsumStatus: s.status };
    return Object.assign(got, {
      inb: i.ok ? (i.d.rows || []) : null, inbErr: i.ok ? "" : (i.d && i.d.error) || binaSaid(i.status),
      outb: o.ok ? (o.d.rows || []) : null, outbErr: o.ok ? "" : (o.d && o.d.error) || binaSaid(o.status),
      ports: o.ok ? (o.d.inbound_ports || []) : null, net: n.ok ? n.d : null,
    });
  }
  const REGION = typeof Intl !== "undefined" && Intl.DisplayNames ? new Intl.DisplayNames([L("he", "en")], { type: "region" }) : null;
  const country = (cc) => { try { return REGION ? REGION.of(cc) : cc; } catch (e) { return cc; } };
  const place = (r) => [r.cc ? country(r.cc) : "", r.city].filter(Boolean).join(" · ") || r.local || "";
  function miniTable(cols, rows, empty) {
    if (!rows || !rows.length) return `<div class="spin">${esc(empty)}</div>`;
    return `<table class="table"><thead><tr>${cols.map((c) => `<th>${esc(c[0])}</th>`).join("")}</tr></thead><tbody>` +
      rows.map((r) => `<tr>${cols.map((c) => `<td data-th="${esc(c[0])}"><div class="cell">${c[1](r)}</div></td>`).join("")}</tr>`).join("") +
      "</tbody></table>";
  }
  /** One bar per row, longest first — the storage view's `.pathBar`, so the two read alike. */
  function bars(rows, empty) {
    if (!rows.length) return `<div class="spin">${esc(empty)}</div>`;
    const max = Math.max(1, ...rows.map((r) => r.n || 0));
    return '<div class="netbars">' + rows.map((r) => `<div class="pathBar"><div><div class="pathName" title="${esc(r.tip || r.label)}">${r.html || esc(r.label)}</div>` +
      (r.sub ? `<div class="pathSub">${esc(r.sub)}</div>` : "") + "</div>" +
      `<div class="mbar"><div class="mfill" style="width:${(r.n || 0) / max * 100}%"></div></div><div class="num">${fmtN(r.n)}</div></div>`).join("") + "</div>";
  }
  function dropGrids(keys) {
    (keys || ["gIn", "gOut"]).forEach((key) => { if (T[key]) { try { T[key].destroy(); } catch (e) { /* its DOM is already gone */ } } T[key] = null; });
  }
  /** The office's grid in a card, created once per screen and refreshed in place — sort, search and filter survive. */
  function grid(slot, key, opts, rows) {
    const box = el(slot);
    if (T[key] && T[key + "El"] === box) { T[key].setData(rows); return; }
    if (T[key]) { try { T[key].destroy(); } catch (e) { /* replaced */ } }
    box.innerHTML = "";
    T[key] = BinaTable.create(box, Object.assign({ data: rows, height: 460 }, opts));
    T[key + "El"] = box;
  }
  function paintNet(where, h) {
    const c = herdComputer(where) || {};
    el("nAt").textContent = h.nsumAt ? L("עודכן ", "Updated ") + new Date(h.nsumAt).toLocaleTimeString(LOC) : "";
    if (!h.nsum) {
      const missing = h.nsumStatus === 404 || h.nsumStatus === 403;
      notice(alertBox(missing ? "" : "warn", missing
        ? `<b>${L("יישום האבטחה לא פועל במחשב הזה", "The security app does not run on this computer")}${c.local ? "" : L(", או שהלשכה לא נותנת אותו דרך הקישור", ", or the office does not give it through the link")}.</b> ` +
          L("את הנכנסים והיוצאים של מחשב רואה האבטחה שרצה עליו. המשאבים והאחסון מוצגים גם בלעדיה.",
            "What comes into a computer and goes out of it is seen by the security app running on it. Resources and storage show without it too.")
        : L("<b>האבטחה של המחשב לא ענתה.</b> ", "<b>The computer's security did not answer.</b> ") + esc(h.nsumErr || "")));
      dropGrids();
      el("nSrc").innerHTML = "";
      ["nFrom", "nReach", "nIn", "nOut2", "nNet"].forEach((id) => { el(id).innerHTML = `<div class="spin">${L("אין נתונים.", "No data.")}</div>`; });
      return;
    }
    notice(h.nsum.mode === "enforce" ? "" : alertBox("", L("<b>מצב צפייה.</b> האבטחה של המחשב רואה ורושמת הכול, ואינה חוסמת עד שעוברים בה לאכיפה.",
      "<b>Watch mode.</b> The computer's security sees and records everything, and blocks nothing until it is switched to enforcing.")));
    const k = h.nsum.kpi || {};
    const fig = (id, v, sub, state) => {
      const n = el(id), tile = n.parentNode;
      n.textContent = Number(v || 0).toLocaleString(LOC);
      el(id + "Sub").textContent = sub || "";
      tile.classList.toggle("is-zero", !v);
      if (v && state) tile.dataset.state = state; else delete tile.dataset.state;
    };
    const kinds = k.kinds || {};
    fig("nReq", k.requests, `${fmtN(kinds["public"])} ${L("ציבורי", "public")} · ${fmtN((kinds["private"] || 0) + (kinds.auth || 0))} ${L("פרטי", "private")}`, "running");
    fig("nAddr", k.addrs, k.countries ? `${k.countries} ${L("מדינות", "countries")}` : "", "");
    fig("nWould", (k.bans || 0) + (k.would_ban || 0), k.bans ? `${k.bans} ${L("חסומות", "banned")}` : "", "todo");
    fig("nFail", k.signin_fail, `${k.signin_ok || 0} ${L("הצליחו", "succeeded")}`, "failed");
    fig("nOut", k.out_dests, `${fmtN(k.out_conns)} ${L("חיבורים", "connections")}`, "running");
    paintSources(h.nsum);
    paintFrom(h.nsum);
    paintReach(h.nsum, h.ports || []);
    paintInGrid(where, h);
    paintOutGrid(where, h);
    paintRouter(c, h);
  }

  /** What this view can see, and what it cannot: each source the security app reads, said in one cell. */
  function paintSources(s) {
    const hl = s.health || {}, parts = hl.sensor_parts || {};
    const PART_HE = { conntrack: L("טבלת החיבורים", "the connection table"), sniffer: L("המאזין", "the listener"), journal: L("יומן המערכת", "the system journal"),
                      nft: L("חומת האש", "the firewall"), volume: L("מוני הנפח", "the volume counters") };
    const cell = (key, ok, v, tip) => `<div><div class="k">${esc(key)}</div>` +
      `<div class="v ${ok === true ? "ok" : ok === false ? "bad" : "muted"}" title="${esc(tip || v)}">${esc(v)}</div></div>`;
    const e = hl.edge || {}, a = hl.auth || {}, sn = hl.sensor || {}, g = hl.geo || {}, door = hl.door || {};
    const broken = Object.keys(parts).filter((p) => parts[p] && parts[p].ok === false);
    const geoOk = !g.error && Object.keys(g.files || {}).length > 0;
    el("nSrc").innerHTML =
      cell(L("יומן הקצה (כל בקשה נכנסת)", "The edge's log (every incoming request)"), e.ok, e.ok ? `${L("נקרא", "read")} · ${fmtN(e.parsed)} ${L("שורות", "lines")}` : e.ok === false ? L("לא נקרא", "not read") : L("לא מוגדר", "not set up"), e.error) +
      cell(L("יומן הכניסות", "The sign-in log"), a.ok, a.ok ? L("נקרא", "read") : a.ok === false ? L("לא נקרא", "not read") : L("לא מוגדר", "not set up"), a.error) +
      cell(L("החיישן במכונה (יוצא, פורטים)", "The machine's sensor (outbound, ports)"), sn.ok && !broken.length,
           !sn.ok ? L("לא מדווח", "not reporting") : broken.length ? L("חלקי · ", "partial · ") + broken.map((p) => PART_HE[p] || p).join(", ") : L("פועל · ", "running · ") + ago(sn.age_s || 0),
           broken.map((p) => (PART_HE[p] || p) + ": " + ((parts[p] || {}).error || "")).join(" · ")) +
      cell(L("מיקום הכתובות", "Where the addresses are"), geoOk ? true : g.want === "off" ? null : g.error ? false : null,
           geoOk ? (g.want === "country" ? L("מדינה", "country") : L("עיר ומדינה", "city and country")) : g.want === "off" ? L("כבוי", "off") : g.error ? L("לא זמין", "unavailable") : L("בהורדה", "downloading"), g.error) +
      cell(L("יומן דלת הקישור", "The link door's log"), door.ok, door.ok ? L("נקרא", "read") : door.ok === false ? L("לא נקרא", "not read") : L("אין דלת", "no door"), door.error) +
      cell(L("מצב", "Mode"), s.mode === "enforce" ? true : null, s.mode === "enforce" ? L("אכיפה — חוסמת", "enforcing — blocks") : L("צפייה — רושמת, לא חוסמת", "watching — records, does not block"));
  }
  function paintFrom(s) {
    const kinds = (s.kpi || {}).kinds || {};
    const byKind = Object.keys(kinds).map((x) => ({ label: KIND_HE[x] || x, tip: KIND_TIP[x] || x, n: kinds[x] })).sort((a, b) => b.n - a.n);
    const byCc = ((s.top || {}).countries || []).map((r) => ({ label: country(r.cc), tip: r.cc, sub: `${fmtN(r.addrs)} ${L("כתובות", "addresses")}`, n: r.n }));
    el("nFrom").innerHTML = `<div class="subh">${L("לפי סוג הכניסה", "By kind of entry")}</div>` + bars(byKind, L("אין בקשות בחלון הזה.", "No requests in this window.")) +
      `<div class="subh">${L("לפי מדינה", "By country")}</div>` + bars(byCc, L("אין כתובות עם מיקום בחלון הזה.", "No addresses with a location in this window."));
  }
  function paintReach(s, ports) {
    const apps = ((s.top || {}).apps || []).map((r) => ({ html: appHtml(r) + (r.office ? ` <span class="small muted">· ${esc(r.office)}</span>` : ""),
      label: appText(r), sub: `${KIND_HE[r.kind] || r.kind} · ${fmtN(r.addrs)} ${L("כתובות", "addresses")}`, n: r.n }));
    const byPort = ports.map((p) => {
      const key = p.port + "/" + p.proto;
      return { html: (PORT_HE[key] ? esc(PORT_HE[key]) + " " : "") + idHtml(p.proto === "icmp" ? "icmp" : key), label: key,
               sub: `${fmtN(p.addrs)} ${L("כתובות", "addresses")} · ${L("לאחרונה", "last")} ${sinceTs(p.last)}`, n: p.n };
    });
    el("nReach").innerHTML = `<div class="subh">${L("היישומים שנפתחו", "The apps that were opened")}</div>` + bars(apps, L("אף יישום לא נפתח בחלון הזה.", "No app was opened in this window.")) +
      `<div class="subh">${L("פורטים שקיבלו חיבור מבחוץ", "Ports that took a connection from outside")}</div>` + bars(byPort, L("החיישן לא ראה חיבור נכנס בחלון הזה.", "The sensor saw no incoming connection in this window."));
  }

  // the columns' and the detail's words (L, bina-lang.js)
  const W = { addr: L("כתובת", "Address"), state: L("מצב", "State"), place: L("מקום", "Place"), net: L("רשת", "Network"), opened: L("מה נפתח", "What was opened"),
              kind: L("סוג", "Kind"), reqs: L("בקשות", "Requests"), failed: L("נכשלו", "Failed"), last: L("לאחרונה", "Last"), conns: L("חיבורים", "Connections"),
              who: L("מי פנה", "Who called"), ports: L("פורטים", "Ports"), when: L("מתי", "When"), unknown: L("לא ידוע", "unknown"), loading: L("טוען…", "Loading…"),
              asn: L("מספר הרשת", "Network number"), what: L("מה זו", "What it is"), inet: L("כתובת באינטרנט", "an address on the internet"),
              sent: L("נשלח", "Sent"), got: L("התקבל", "Received"), port: L("פורט", "Port"), name: L("שם", "Name") };
  const IN_COLS = () => [
    { key: "ip", label: W.addr, width: 125, html: (v) => idHtml(v) },
    { key: "stateTxt", label: W.state, width: 110, html: (v, r) => pill([v, r.stateCls]) },
    { key: "placeTxt", label: W.place, width: 120 },
    { key: "org", label: W.net, width: 140 },
    { key: "appsTxt", label: W.opened, width: 170 },
    { key: "kindsTxt", label: W.kind, width: 150, hidden: true },
    { key: "n", label: W.reqs, width: 75, align: "end", html: (v) => N(fmtN(v)) },
    { key: "fails", label: W.failed, width: 60, align: "end", html: (v) => N(fmtN(v)) },
    { key: "last", label: W.last, width: 90, html: (v) => esc(sinceTs(v)) },
  ];
  function paintInGrid(where, h) {
    const [, span] = winOf(T.win);
    if (!h.inb) { dropGrids(["gIn"]); el("nIn").innerHTML = alertBox("warn", L("<b>רשימת הנכנסים לא נקראה.</b> ", "<b>The list of what came in was not read.</b> ") + esc(h.inbErr || "")); return; }
    const rows = h.inb.map((r) => {
      const [st, cls] = netState(r);
      return Object.assign({}, r, { stateTxt: st, stateCls: cls, placeTxt: place(r) || W.unknown, org: r.org || "",
        appsTxt: (r.apps || []).map(appText).join(", "), kindsTxt: (r.kinds || []).map((x) => KIND_HE[x] || x).join(", ") });
    });
    el("nInHint").textContent = span + " · " + (rows.length >= LIST_LIMIT ? L(`${fmtN(LIST_LIMIT)} הכתובות הפעילות ביותר`, `the ${fmtN(LIST_LIMIT)} busiest addresses`) : `${fmtN(rows.length)} ${L("כתובות", "addresses")}`);
    grid("nIn", "gIn", {
      tableId: "computers:net-in", rowKey: "ip", columns: IN_COLS(), searchPlaceholder: L("חיפוש כתובת, מקום, רשת או יישום…", "Search an address, place, network or app…"),
      quickFilters: [
        { key: "fails", label: L("עם כישלונות", "With failures"), fn: (r) => r.fails > 0 },
        { key: "stranger", label: L("לא מוכרות", "Unknown"), fn: (r) => r.state === "seen" && !r.local },
        { key: "would", label: L("חסומות או היו נחסמות", "Banned or would be"), fn: (r) => r.state === "would" || r.state === "banned" },
        { key: "public", label: L("לאתרים הציבוריים", "To the public sites"), fn: (r) => (r.kinds || []).indexOf("public") >= 0 },
      ],
      emptyText: L("אף כתובת לא נכנסה בחלון הזה.", "No address came in during this window."), noMatchText: L("אין כתובות תואמות לסינון", "No addresses match the filter"),
      onRowClick: (r) => go(netRoute(where, T.win, { dir: "in", ip: r.ip })),
    }, rows);
  }
  const OUT_COLS = () => [
    { key: "dstTxt", label: L("יעד", "Destination"), width: 180, html: (v, r) => (r.names && r.names.length ? `<b class="ltr">${esc(v)}</b>` : idHtml(v)) },
    { key: "dst", label: W.addr, width: 130, html: (v) => idHtml(v), hidden: true },
    { key: "placeTxt", label: W.place, width: 100 },
    { key: "org", label: W.net, width: 120 },
    { key: "appsTxt", label: W.who, width: 120, html: (v, r) => (r.apps || []).map(appHtml).join(", ") || "—" },
    { key: "portsTxt", label: W.ports, width: 90, html: (v) => idHtml(v) },
    { key: "n", label: W.conns, width: 70, align: "end", html: (v) => N(fmtN(v)) },
    { key: "bytes", label: L("נפח ↑ ↓", "Volume ↑ ↓"), width: 130, align: "end", html: (v, r) => N(`↑${fmtBytes(r.bytes_out)} ↓${fmtBytes(r.bytes_in)}`) },
    { key: "last", label: W.last, width: 85, html: (v) => esc(sinceTs(v)) },
  ];
  function paintOutGrid(where, h) {
    const [, span] = winOf(T.win);
    if (!h.outb) { dropGrids(["gOut"]); el("nOut2").innerHTML = alertBox("warn", L("<b>רשימת היוצאים לא נקראה.</b> ", "<b>The list of what went out was not read.</b> ") + esc(h.outbErr || "")); return; }
    const rows = h.outb.map((r) => Object.assign({}, r, {
      // an unnamed address is its own title; what it IS (r.local) is said once, in the place column
      dstTxt: (r.names && r.names[0]) || r.dst, placeTxt: place(r) || W.unknown, org: r.org || "",
      appsTxt: (r.apps || []).map(appText).join(", "), portsTxt: (r.ports || []).join(" "), bytes: (r.bytes_out || 0) + (r.bytes_in || 0),
    }));
    el("nOut2Hint").textContent = span + " · " + (rows.length >= LIST_LIMIT ? L(`${fmtN(LIST_LIMIT)} היעדים הפעילים ביותר`, `the ${fmtN(LIST_LIMIT)} busiest destinations`) : `${fmtN(rows.length)} ${L("יעדים", "destinations")}`);
    grid("nOut2", "gOut", {
      tableId: "computers:net-out", rowKey: "dst", columns: OUT_COLS(), searchPlaceholder: L("חיפוש שם, כתובת, רשת או יישום…", "Search a name, address, network or app…"),
      quickFilters: [
        { key: "host", label: APP_HE["@host"], fn: (r) => (r.apps || []).indexOf("@host") >= 0 },
        { key: "apps", label: L("יישומים", "Apps"), fn: (r) => (r.apps || []).some((a) => a !== "@host") },
        { key: "noname", label: L("בלי שם", "No name"), fn: (r) => !(r.names && r.names.length) },
        { key: "blocked", label: L("חסומים", "Blocked"), fn: (r) => r.state === "blocked" },
      ],
      emptyText: L("המחשב לא פנה החוצה בחלון הזה.", "The computer called nothing outside in this window."), noMatchText: L("אין יעדים תואמים לסינון", "No destinations match the filter"),
      onRowClick: (r) => go(netRoute(where, T.win, { dir: "out", ip: r.dst })),
    }, rows);
  }

  function paintRouter(c, h) {
    const f = (h.net && h.net.facts) || {};
    const routers = ((f.router || {}).routers || []);
    const fact = (k2, v) => `<div><div class="k">${esc(k2)}</div><div class="v" title="${esc(v)}">${esc(v)}</div></div>`;
    el("nNetAt").textContent = f.at ? L("עודכן ", "Updated ") + ago(Date.now() / 1000 - f.at) : "";
    el("nNet").innerHTML = `<div class="facts">` + fact(L("כתובת ציבורית", "Public address"), f.public_ip || L("לא ידועה", "unknown")) + fact(L("שער", "Gateway"), f.gateway || "—") +
      fact(L("פורטים פתוחים לכל הרשתות", "Ports open to every network"), String(((f.listen || []).filter((p) => p.scope === "all" || p.addr === "0.0.0.0" || p.addr === "::")
        .map((p) => p.port + "/" + p.proto).filter((v, i, a) => a.indexOf(v) === i).length))) +
      routers.map((r) => fact(r.role === "declared" ? L("הנתב הפיזי", "The physical router") : L("השער הראשון", "The first gateway"), `${r.ip} · ${((r.http || {}).title) || "—"} · ${L("פורטי ניהול", "admin ports")} ${(r.open || []).join(" ")}`)).join("") +
      "</div>" + (c.local ? `<div class="rowacts" style="margin-top:12px"><button type="button" class="btn ghost sm" data-open-app="security" title="${L("פתיחת יישום האבטחה של המחשב הזה — שם החסימות, הכללים והמפה", "Open this computer's security app — its bans, rules and map")}">${L("פתיחה באבטחה", "Open in Security")}</button></div>` : "");
  }

  // ── one address, opened: everything the computer's security app keeps about it ────────────────────
  async function openDetail(where, d) {
    if (!el("netModal")) return;
    const gen = ++T.dgen;
    el("netTitle").innerHTML = (d.dir === "in" ? L("כתובת שנכנסה ", "An address that came in ") : L("יעד יוצא ", "An outbound destination ")) + idHtml(d.ip);
    el("netBody").innerHTML = `<div class="spin">${W.loading}</div>`;
    openModal("netModal");
    if (!isIp(d.ip)) {
      // opened by a reload or a link, before the list was read: read it here
      let rows = hd(where).inb;
      if (!rows) {
        const got = await loadNet(where, T.win);
        if (gen !== T.dgen) return;
        rows = got.inb || [];
      }
      const row = rows.find((x) => x.ip === d.ip) || {};
      el("netBody").innerHTML = alertBox("", L(`<b>זו הלשכה ${esc(d.ip)}, שנכנסה דרך הקישור.</b> לקישור אין כתובת משלו כאן — ` +
        "את הכתובת שממנה הלשכה מתחברת רואים בתצוגת הרשת של המחשב שלה.",
        `<b>This is the office ${esc(d.ip)}, which came in through the link.</b> The link has no address of its own here — ` +
        "the address the office connects from is seen in its own computer's network view.")) +
        factsHtml([[W.reqs, fmtN(row.n)], [W.failed, fmtN(row.fails)], [W.opened, (row.apps || []).map(appText).join(", ") || "—"],
                   [W.last, sinceTs(row.last)]]);
      return;
    }
    const r = await read(where, "security", (d.dir === "in" ? "api/inbound/" : "api/outbound/") + encodeURIComponent(d.ip));
    if (gen !== T.dgen) return;
    if (!r.ok || !r.d) {
      el("netBody").innerHTML = alertBox("warn", L("<b>הפרטים של הכתובת לא נקראו.</b> ", "<b>The address's details were not read.</b> ") + esc((r.d && r.d.error) || binaSaid(r.status)));
      return;
    }
    const c = herdComputer(where) || { local: where === "local" };
    el("netBody").innerHTML = (d.dir === "in" ? inDetail(where, d.ip, r.d) : outDetail(where, d.ip, r.d)) +
      `<div class="rowacts netacts">${c.local
        ? `<button type="button" class="btn sm" data-open-app="security" title="${L("פתיחת יישום האבטחה של המחשב הזה — שם חוסמים כתובת, מוסיפים כלל ועוברים לאכיפה", "Open this computer's security app — there you ban an address, add a rule and switch to enforcing")}">${L("חסימה וכללים באבטחה", "Bans and rules in Security")}</button>`
        : `<span class="small muted">${L("חסימה וכללים — מהלשכה של המחשב עצמו, ביישום האבטחה שלה.", "Bans and rules — from the computer's own office, in its security app.")}</span>`}</div>`;
  }
  function closeDetail() {
    T.dgen++;
    if (el("netModal")) closeModal("netModal");
  }
  const factsHtml = (rows) => '<div class="facts netfacts">' + rows.map(([k2, v, raw]) =>
    `<div><div class="k">${esc(k2)}</div><div class="v" title="${raw ? "" : esc(v)}">${raw ? v : esc(v)}</div></div>`).join("") + "</div>";
  const section = (title, html) => `<div class="subh">${esc(title)}</div><div class="scrollbox">${html}</div>`;
  const VERDICT_HE = { ok: [L("הצליחה", "succeeded"), "ok"], fail: [L("נכשלה", "failed"), "bad"], out: [L("יציאה", "signed out"), "unset"] };
  const SRC_HE = { ssh: "SSH", auth: APP_HE.authentik };
  const BAN_HE = { ban: L("נחסמה", "banned"), unban: L("שוחררה", "released"), expire: L("החסימה פגה", "the ban expired") };
  const VIA_HE = { dns: L("שאילתת DNS", "a DNS query"), tls: L("שם בחיבור המוצפן", "the name in the encrypted connection"), ptr: L("רישום הפוך", "a reverse record") };

  function inDetail(where, ip, d) {
    const a = d.addr || {}, row = ((hd(where).inb) || []).find((r) => r.ip === ip) || {};
    const trustState = { "signed-in": "trusted", allowed: "allowed", herd: "herd", own: "own" }[d.trust] || "seen";
    const banState = d.ban && d.ban.active ? (d.ban.mode === "enforce" ? "banned" : "would") : "";
    const st = netState({ state: row.state || banState || trustState, local: a.local });
    const days = d.days || [], hits = d.hits || [];
    const total = days.reduce((s, x) => s + (x.n || 0), 0), fails = days.reduce((s, x) => s + (x.fails || 0), 0);
    return factsHtml([
      [W.state, pill(st), true], [W.what, a.local || W.inet], [W.place, place(a) || W.unknown], [W.net, a.org || "—"],
      [W.asn, a.asn ? "AS" + a.asn : "—"], [L("נכנסה בשם", "Signed in as"), (a.users || []).join(", ") || "—"],
      [L("בקשות · 120 יום", "Requests · 120 days"), fmtN(total)], [W.failed, fmtN(fails)], [L("נראתה לראשונה", "First seen"), tm(a.first)], [W.last, sinceTs(a.last || row.last)],
    ]) + (d.ban && d.ban.active ? alertBox(d.ban.mode === "enforce" ? "bad" : "warn",
      `<b>${d.ban.mode === "enforce" ? L("הכתובת חסומה", "The address is banned") : L("הכתובת הייתה נחסמת", "The address would be banned")}</b> — ${esc(d.ban.reason || d.ban.jail || "")}` +
      (d.ban.until ? ` · ${L("עד", "until")} ${esc(tm(d.ban.until))}` : "")) : "") +
      section(`${L("הבקשות האחרונות", "The latest requests")} (${fmtN(hits.length)})`, miniTable([
        [W.when, (x) => N(tm(x.ts))],
        [L("יישום", "App"), (x) => appHtml({ app: x.app, title: x.title }) + (x.office ? ` <span class="small muted">· ${esc(x.office)}</span>` : "")],
        [L("בקשה", "Request"), (x) => `<span class="tok" title="${esc((x.host || "") + (x.path || ""))}">${esc(((x.method || "") + " " + (x.path || "")).trim() || "—")}</span>`],
        [L("תשובה", "Answer"), (x) => (x.status ? pill([String(x.status), x.status >= 500 ? "bad" : x.status >= 400 ? "warn" : "ok"]) : "—")],
        [L("משך", "Took"), (x) => (x.ms != null ? N(Math.round(x.ms) + " ms") : "—")],
      ], hits, L("אין בקשות שמורות לכתובת הזאת — כל בקשה נשמרת שלושה ימים, והסיכום היומי 120 יום.",
                 "No requests are kept for this address — each request is kept three days, and the daily summary 120 days."))) +
      ((d.signins || []).length ? section(L("כניסות", "Sign-ins"), miniTable([
        [W.when, (x) => N(tm(x.ts))], [L("דרך", "Through"), (x) => esc(SRC_HE[x.src] || x.src || "—")],
        [L("תוצאה", "Result"), (x) => pill(VERDICT_HE[x.verdict] || [x.verdict || "—", "unset"])], [L("משתמש", "User"), (x) => (x.user ? idHtml(x.user) : "—")],
      ], d.signins, "")) : "") +
      ((d.flows || []).length ? section(L("חיבורים ברמת הרשת", "Connections at the network level"), miniTable([
        [W.last, (x) => N(tm(x.last))], [L("כיוון", "Direction"), (x) => esc(x.dir === "in" ? L("נכנס", "in") : L("יוצא", "out"))],
        [W.port, (x) => idHtml(x.port + "/" + x.proto)], [W.conns, (x) => N(fmtN(x.n))],
      ], d.flows, "")) : "") +
      ((d.ban_log || []).length ? section(L("היסטוריית חסימות", "Ban history"), miniTable([
        [W.when, (x) => N(tm(x.ts))], [L("מה קרה", "What happened"), (x) => esc(BAN_HE[x.action] || x.action || "—")],
        [L("סיבה", "Reason"), (x) => esc(x.reason || x.jail || "—")], [L("מאת", "By"), (x) => (x.by ? idHtml(x.by) : "—")],
      ], d.ban_log, "")) : "");
  }
  function outDetail(where, ip, d) {
    const a = d.addr || {}, row = ((hd(where).outb) || []).find((r) => r.dst === ip) || {};
    const flows = d.flows || [], names = d.names || [];
    const sum = (k2) => flows.reduce((s, x) => s + (x[k2] || 0), 0);
    return factsHtml([
      [W.name, (names[0] && names[0].name) || L("אין שם ידוע", "No known name")], [W.what, row.local || W.inet], [W.place, place(a) || W.unknown],
      [W.net, a.org || "—"], [W.asn, a.asn ? "AS" + a.asn : "—"], [L("חסימה", "Block"), d.blocked ? L("חסום", "blocked") : L("פתוח", "open")],
      [L("חיבורים · 60 יום", "Connections · 60 days"), fmtN(sum("n"))], [W.sent, fmtBytes(row.bytes_out || sum("bytes_out"))], [W.got, fmtBytes(row.bytes_in || sum("bytes_in"))],
      [W.last, sinceTs(row.last || (flows[0] || {}).last)],
    ]) + section(`${L("החיבורים", "The connections")} (${fmtN(flows.length)})`, miniTable([
      [W.last, (x) => N(tm(x.last))], [W.who, (x) => appHtml(x.app)],
      [W.port, (x) => { const key = x.port + "/" + x.proto; return (PORT_HE[key] ? esc(PORT_HE[key]) + " " : "") + idHtml(key); }],
      [W.conns, (x) => N(fmtN(x.n))], [W.sent, (x) => N(fmtBytes(x.bytes_out))], [W.got, (x) => N(fmtBytes(x.bytes_in))],
    ], flows, L("אין חיבורים שמורים ליעד הזה — חיבור נשמר 60 יום.", "No connections are kept for this destination — a connection is kept 60 days."))) +
      (names.length ? section(L("השמות של הכתובת", "The address's names"), miniTable([
        [W.name, (x) => `<b class="ltr">${esc(x.name)}</b>`], [L("נלמד מ", "Learned from"), (x) => esc(VIA_HE[x.via] || x.via || "—")],
        [L("פעמים", "Times"), (x) => N(fmtN(x.n))], [W.last, (x) => N(tm(x.last))],
      ], names, "")) : "");
  }
  // the opened address belongs to the path: closing it (the button, the scrim, Escape) writes the list's address back
  function detailClosed() {
    if (!T.detail || !el("netModal") || !el("netModal").classList.contains("hidden")) return;
    T.detail = null;
    T.dgen++;
    // replaced, not pushed: Back after a close goes where the list came from, not into the closed address
    showRoute(netRoute(T.where, T.win, null), true);
  }
  document.addEventListener("click", (e) => {
    const w = e.target.closest && e.target.closest("[data-net-win]");
    if (w && T.where) { go(netRoute(T.where, w.dataset.netWin, null)); return; }
    if (T.detail) setTimeout(detailClosed, 0);
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && T.detail) setTimeout(detailClosed, 0); });

  // ── storage (machine's) ──────────────────────────────────────────────────────────────────────────
  function diskSkeleton() {
    return `<div class="cols cols-7-5">
        <div class="card"><h3><span>${L("סקירת אחסון", "Storage overview")}</span><span class="small muted" id="dStamp"></span></h3><div id="dBars"><div class="spin">${W.loading}</div></div></div>
        <div class="card"><h3>${L("אחסון Docker", "Docker storage")}</h3><div class="kv" id="dDocker"></div></div>
      </div>
      <div class="card"><h3><span>${L("ניקוי אחסון", "Storage cleanup")}</span><span class="small muted" id="dCleanNote"></span></h3><div class="actions-grid" id="dClean"></div></div>`;
  }
  function paintDisk(where, h) {
    const d = h.ov;
    if (!d) { notice(noResources(h)); unmeasured(["dBars", "dDocker"]); return; }
    notice("");
    const s = d.storage || {}, tops = s.top_paths || [], max = Math.max(1, ...tops.map((p) => p.size || 0));
    el("dStamp").textContent = s.generated_at ? `${L("עודכן", "Updated")} ${new Date(s.generated_at).toLocaleTimeString(LOC)}` : "";
    el("dBars").innerHTML = tops.length ? tops.map((p) => `
      <div class="pathBar"><div><div class="pathName">${esc(p.label)}</div><div class="path">${esc(p.path || "/")}</div></div>
        <div class="mbar"><div class="mfill" style="width:${(p.size || 0) / max * 100}%"></div></div><div class="num">${fmtBytes(p.size)}</div></div>`).join("")
      : `<div class="spin">${h.src === "security" ? L("מדידת התיקיות היא של שירות המכונה, שאינו פועל במחשב הזה.", "Folders are measured by the machine service, which does not run on this computer.")
        : L("המדידה הראשונה של התיקיות רצה ברקע — היא תופיע כאן בעוד רגע.", "The first measurement of the folders runs in the background — it shows here in a moment.")}</div>`;
    const df = s.docker_df || {}, arr = (x) => (Array.isArray(x) ? x : []);
    const imageBytes = arr(df.Images).reduce((a, i) => a + (i.Size || i.VirtualSize || 0), 0);
    const volBytes = arr(df.Volumes).reduce((a, v) => a + ((v.UsageData || {}).Size || 0), 0);
    const reclaim = arr(df.Images).reduce((a, i) => a + (i.Containers === 0 ? (i.Size || i.VirtualSize || 0) : 0), 0);
    el("dDocker").innerHTML = df.error ? `<div class="v muted">${esc(df.error)}</div>` : [[L("אימג׳ים", "Images"), `${N(arr(df.Images).length)} · ${N(fmtBytes(imageBytes))}`],
      [L("כרכים", "Volumes"), `${N(arr(df.Volumes).length)} · ${N(fmtBytes(volBytes))}`], [L("מכולות", "Containers"), N(arr(df.Containers).length)],
      [L("מטמון בנייה", "Build cache"), `${N(arr(df.BuildCache).length)} ${L("רשומות", "records")}`], [L("אומדן אימג׳ים לא פעילים", "Unused images, estimated"), N(fmtBytes(reclaim))]]
      .map(([k, v]) => `<div class="k">${k}</div><div class="v">${v}</div>`).join("");
    const local = where === "local" && h.src === "machine";
    const enabled = local && d.cleanup_enabled;
    el("dCleanNote").textContent = !local ? (where === "local" ? L("שירות המכונה אינו פועל כאן", "The machine service does not run here") : L("מנקים מהלשכה של המחשב עצמו", "Cleanup is run from the computer's own office"))
      : enabled ? `${L("מותר:", "Allowed:")} ${(d.cleanup_allowed_actions || []).map((id) => cleanHe({ id })[0]).join(", ")}` : L("אין פעולות ניקוי מותרות כרגע", "No cleanup is allowed right now");
    if (!local) {
      el("dClean").innerHTML = `<div class="spin">${where === "local"
        ? L("את הניקוי מריץ שירות המכונה, והוא אינו פועל במחשב הזה — המספרים כאן הם של יישום האבטחה, שרק קורא.",
            "Cleanup is run by the machine service, which does not run on this computer — the numbers here are the security app's, which only reads.")
        : L("ניקוי הוא פעולה על המחשב עצמו, ולכן הוא נעשה מהלשכה שלו — כאן מוצג המצב בלבד.",
            "Cleanup acts on the computer itself, so it is done from its own office — here the state is shown only.")}</div>`;
      return;
    }
    el("dClean").innerHTML = (T.clean || []).map((opt) => {
      const on = Boolean(enabled && opt.enabled), [he, what] = cleanHe(opt);
      const why = enabled ? L("אינה בין הפעולות שהותרו במחשב הזה", "Not among the actions allowed on this computer") : L("פעולה זו אינה מאושרת בתצורה הנוכחית", "This action is not approved in the current setup");
      return `<div class="action"><b title="${esc(opt.id)}">${esc(he)}</b><span class="small risk-${esc(opt.risk)}">${L("סיכון", "Risk")} ${esc(RISK_HE[opt.risk] || opt.risk)}</span>
        <p>${esc(what)}</p>${on ? "" : `<p>${esc(why)}</p>`}
        <button type="button" class="btn sm" data-clean="${esc(opt.id)}" ${on ? "" : "disabled"} title="${on ? L("הרצת הניקוי עכשיו — תישאל לפני שמשהו נמחק", "Run the cleanup now — you are asked before anything is removed") : esc(why)}">${on ? L("הרצה", "Run") : L("מושבת", "Disabled")}</button></div>`;
    }).join("") || `<div class="spin">${L("אין פעולות ניקוי.", "No cleanup actions.")}</div>`;
  }
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-clean]");
    if (!b || b.disabled) return;
    const opt = (T.clean || []).find((o) => o.id === b.dataset.clean) || { id: b.dataset.clean };
    const [he, what] = cleanHe(opt);
    if (!await binaAsk({ title: L(`להריץ את «${he}»?`, `Run «${he}»?`), body: what, ok: L("הרצה", "Run"), danger: opt.risk === "high",
      facts: [[L("מחשב", "Computer"), L("המחשב הזה", "This computer")], [L("סיכון", "Risk"), RISK_HE[opt.risk] || opt.risk || "—"]] })) return;
    b.disabled = true; b.textContent = L("רץ…", "Running…");
    const r = await api("api/hosts/local/machine/cleanup/" + encodeURIComponent(opt.id), { method: "POST" });
    if (r.ok) { binaTell(L(`«${he}» הסתיים`, `«${he}» finished`), "ok"); T.clean = null; tick(); }
    else { b.disabled = false; b.textContent = L("הרצה", "Run"); binaTell((r.d && (r.d.error || r.d.detail)) || binaSaid(r.status), "bad"); }
  });
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-open-app]");
    if (!b) return;
    // the console's own address for an app: the shell is the parent frame; standalone, the app's own path
    try { if (window.top !== window && window.top.location) { window.top.location.hash = "#/m/" + b.dataset.openApp; return; } }
    catch (er) { /* a parent on another origin: fall through */ }
    location.href = "../" + b.dataset.openApp + "/";
  });

  // ── access: the computer's SSH instance, when it has one ─────────────────────────────────────────
  function paintSsh(where) {
    const c = sshOf(where);
    if (!c) {
      el("hSsh").innerHTML = alertBox("", L("<b>אין למחשב הזה גישת SSH מהלשכה.</b> " +
        "את המשאבים והרשת שלו מספרים השירותים שרצים עליו. כדי להריץ בו פקודה או לבדוק את האבטחה שלו, מוסיפים אותו כשרת ב־SSH.",
        "<b>The office has no SSH access to this computer.</b> " +
        "Its resources and network are told by the services running on it. To run a command on it or check its security, add it as an SSH server."));
      return;
    }
    const st = stateOf(c);
    // «טרמינל» here too: the office's own machine and the herd's computers live in this view, not in the fleet's rows
    const acts = (c.state === "needs_action" ? ["auth", "probe"] : c.ok ? ["exec", "term", "audit", "probe"] : ["probe", "auth"]);
    el("hSsh").innerHTML = `<div class="card"><h3><span>${L("גישה ב־SSH", "SSH access")}</span><span class="pill ${st.cls}">${esc(st.he)}</span></h3>
      <div class="facts">${[[W.addr, c.host], [L("משתמש", "User"), c.user], [W.port, String(c.port || 22)], [L("שם המארח", "Host name"), c.hostname || "—"],
        [L("מערכת", "System"), c.os || "—"], [L("עומס", "Load"), shortLoad(c.load)]].map(([k, v]) => `<div><div class="k">${esc(k)}</div><div class="v" title="${esc(v)}">${esc(v)}</div></div>`).join("")}</div>
      ${c.reason ? alertBox(c.state === "needs_action" ? "warn" : "bad", esc(c.reason) + (c.action ? `<div class="small">${esc(c.action)}</div>` : "")) : ""}
      <div class="rowacts" style="margin-top:12px">${acts.map((name, i) => `<button type="button" class="btn sm ${i ? "ghost" : ""}" data-act="${name}" data-id="${esc(c.id)}" title="${esc(ACTS[name].tip)}">${esc(ACTS[name].he)}</button>`).join("")}</div></div>`;
  }

  window.addEventListener("resize", () => { const h = S.hd[T.where]; if (T.tab === "res" && h && h.ov) drawChart(h.ov.history || []); });
  return { open, close, tick, overview, summary, T };
})();
