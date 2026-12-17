/* «פגישות» — settings.js: the meetings' settings (…/flow/?v=settings). The owner, 2026-11-21: «ברירת מחדל התמלול
   בלשכה הזאת יהיה באנגלית ואז גם בעברית … צריך שיהיה אפשר לנהל את זה ביישום פגישות > הגדרות». One card: which
   languages every recording is transcribed in, and in which order — the first is the meeting's transcript (its item in
   Plane waits for it and shows it first, the meeting's page is made of it), the second comes after it and sits beside
   it — and what the live captions follow. The server keeps it (GET/POST flow/api/settings, start/server.py
   transcription()); the recordings' workflow reads it on every run. Nothing is translated (DGO-955). */
(() => {
  "use strict";
  const MF = window.MF;

  MF.Settings = function Settings(app) {
    const { esc, ic } = MF;
    let dead = false, doc = null, pick = null, saving = false;
    document.title = "הגדרות · פגישות";
    app.innerHTML = `<div class="pg mf-settings">
      <header class="pg-head">
        <div><h1>הגדרות</h1><div class="pg-sub">איך המשרד מתמלל את הפגישות שלו</div></div>
        <div class="pg-actions"><a class="btn ghost sm" href="${esc(MF.url("flow/"))}" data-go>${ic("back")}<span>לפגישות</span></a></div>
      </header>
      <div class="mf-settings-body"><div class="mf-loading" role="status"><span class="mf-spin"></span><span>טוען…</span></div></div>
    </div>`;
    const body = app.querySelector(".mf-settings-body");

    // a language's model: two of one model cannot both run (the workflow keeps one memory slot per model)
    const langs = () => (doc && doc.choices && doc.choices.languages) || [];
    const lang = (code) => langs().find((l) => l.code === code) || { code, he: code, name: code, model: "" };
    const MODEL = { whisper: "Whisper", ivrit: "ivrit.ai" };
    const seconds = (first) => langs().filter((l) => l.slot !== lang(first).slot);

    async function load() {
      try { doc = await MF.api("flow/api/settings"); }
      catch (e) {
        body.innerHTML = `<div class="callout warn"><b>ההגדרות לא נטענו</b><p>${esc(e.message)}</p><button class="btn sm" type="button" data-retry>לנסות שוב</button></div>`;
        body.querySelector("[data-retry]").onclick = load; return;
      }
      if (dead) return;
      const t = doc.transcription || {};
      const codes = (t.passes || []).map((p) => p.code);
      pick = { first: codes[0] || "en", second: codes[1] || "", captions: t.captions || "primary" };
      render();
    }

    function seg(name, label, options, value) {
      return `<div class="mf-set-row"><span class="mf-set-l" id="mf-set-${name}">${label}</span>
        <div class="mf-seg" role="radiogroup" aria-labelledby="mf-set-${name}">${options.map(([v, h, title]) =>
          `<button type="button" role="radio" data-set="${name}" data-v="${esc(v)}" aria-checked="${v === value}"${title ? ` title="${esc(title)}"` : ""}>${h}</button>`).join("")}</div></div>`;
    }

    function render() {
      const t = doc.transcription || {};
      const firstOpts = langs().map((l) => [l.code, esc(l.he), `${l.name} · ${MODEL[l.model] || l.model}`]);
      const secOpts = [["", "בלי", "רק השפה הראשונה"]].concat(seconds(pick.first).map((l) => [l.code, esc(l.he), `${l.name} · ${MODEL[l.model] || l.model}`]));
      if (pick.second && !secOpts.some(([v]) => v === pick.second)) pick.second = "";
      const order = [pick.first, pick.second].filter(Boolean).map(lang);
      const by = t.source === "stored" ? `נבחר${t.by ? ` על ידי ${esc(t.by)}` : ""}${t.at ? ` · ${esc(MF.ago(t.at))}` : ""}`
        : t.source === "office" ? "ברירת המחדל של המשרד — עוד לא נבחר כאן" : "ברירת המחדל של המערכת — עוד לא נבחר כאן";
      const now = (t.passes || []).map((p) => p.code).join(",");
      const changed = order.map((l) => l.code).join(",") !== now || pick.captions !== t.captions;
      body.innerHTML = `
        ${t.store !== "ok" ? `<div class="callout warn"><b>האחסון של הפגישות לא ענה</b><p>מוצגת ההגדרה שהמשרד עובד לפיה עכשיו; אפשר לשמור כשהוא יענה.</p></div>` : ""}
        <form class="pg-card mf-set" novalidate>
          <h2>תמלול ההקלטות</h2>
          <p class="muted small">כל פגישה מוקלטת מתומללת כאן במשרד, בלי לשלוח את הקול החוצה ובלי לתרגם. השפה הראשונה היא התמלול של הפגישה: הפריט שלה ב-Plane מחכה לה ומציג אותה ראשונה, ודף הפגישה בנוי ממנה. השפה השנייה מתומללת אחריה ומצטרפת לאותו פריט.</p>
          ${seg("first", "שפה ראשונה", firstOpts, pick.first)}
          ${seg("second", "שפה שנייה", secOpts, pick.second)}
          ${seg("captions", "כתוביות חיות", [["primary", "בשפה הראשונה", "הכתוביות בזמן הפגישה, בשפה הראשונה"], ["auto", "כפי שנאמר", "כל קטע של 30 שניות בשפה שזוהתה בו"]], pick.captions)}
          <ol class="mf-set-order" aria-label="סדר התמלול">${order.map((l, i) => `<li><span class="n">${i + 1}</span><b>${esc(l.he)}</b><span class="muted small" dir="ltr">${esc(l.name)} · ${esc(MODEL[l.model] || l.model)}</span>${i === 0 ? '<span class="mf-tag">התמלול של הפגישה</span>' : ""}</li>`).join("")}</ol>
          <p class="muted small">חל על הקלטות חדשות. הקלטות שכבר תומללו נשארות כמו שהן.</p>
          <footer class="mf-set-foot">
            <button class="btn" type="submit"${changed && !saving && t.store === "ok" ? "" : " disabled"}>${saving ? "שומר…" : "שמירה"}</button>
            ${order.length === 2 ? `<button class="btn ghost" type="button" data-swap title="השפה השנייה תהיה הראשונה">${ic("refresh")}<span>החלפת הסדר</span></button>` : ""}
            <output class="muted small" aria-live="polite">${by}</output>
          </footer>
        </form>`;
    }

    body.addEventListener("click", (e) => {
      const b = e.target.closest("[data-set]");
      if (b && pick) { pick[b.dataset.set] = b.dataset.v; render(); return; }
      if (e.target.closest("[data-swap]") && pick && pick.second) { pick = Object.assign(pick, { first: pick.second, second: pick.first }); render(); }
    });
    body.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!pick || saving) return;
      saving = true; render();
      try {
        doc = await MF.api("flow/api/settings", { method: "POST", body: { transcription: { passes: [pick.first, pick.second].filter(Boolean), captions: pick.captions } } });
        MF.tell("ההגדרות נשמרו — הקלטות חדשות יתומללו כך", "ok");
      } catch (err) {
        MF.tell(err.message || "ההגדרות לא נשמרו", "bad");
      }
      saving = false;
      if (!dead) load();
    });

    load();
    return { destroy() { dead = true; } };
  };
})();
