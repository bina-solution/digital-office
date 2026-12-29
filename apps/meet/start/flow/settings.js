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
    const { esc, ic, L } = MF;
    let dead = false, doc = null, pick = null, saving = false;
    document.title = L("הגדרות · פגישות", "Settings · Meetings");
    app.innerHTML = `<div class="pg mf-settings">
      <header class="pg-head">
        <div><h1>${L("הגדרות", "Settings")}</h1><div class="pg-sub">${L("איך הלשכה מתמללת את הפגישות שלה", "How the DGO transcribes its meetings")}</div></div>
        <div class="pg-actions"><a class="btn ghost sm" href="${esc(MF.url("flow/"))}" data-go>${ic("back")}<span>${L("לפגישות", "Meetings")}</span></a></div>
      </header>
      <div class="mf-settings-body"><div class="mf-loading" role="status"><span class="mf-spin"></span><span>${L("טוען…", "Loading…")}</span></div></div>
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
        body.innerHTML = `<div class="callout warn"><b>${L("ההגדרות לא נטענו", "The settings didn't load")}</b><p>${esc(e.message)}</p><button class="btn sm" type="button" data-retry>${L("לנסות שוב", "Try again")}</button></div>`;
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
      // a language's name in the page's language (the server sends both), and the other thing worth knowing beside it
      const called = (l) => L(l.he, l.name), about = (l) => (called(l) === l.name ? "" : `${l.name} · `) + (MODEL[l.model] || l.model);
      const firstOpts = langs().map((l) => [l.code, esc(called(l)), about(l)]);
      const secOpts = [["", L("בלי", "None"), L("רק השפה הראשונה", "The first language only")]].concat(seconds(pick.first).map((l) => [l.code, esc(called(l)), about(l)]));
      if (pick.second && !secOpts.some(([v]) => v === pick.second)) pick.second = "";
      const order = [pick.first, pick.second].filter(Boolean).map(lang);
      const by = t.source === "stored" ? `${L("נבחר", "Chosen")}${t.by ? ` ${L("על ידי", "by")} ${esc(t.by)}` : ""}${t.at ? ` · ${esc(MF.ago(t.at))}` : ""}`
        : t.source === "office" ? L("ברירת המחדל של הלשכה — עוד לא נבחר כאן", "The DGO's default — nothing chosen here yet") : L("ברירת המחדל של המערכת — עוד לא נבחר כאן", "The system's default — nothing chosen here yet");
      const now = (t.passes || []).map((p) => p.code).join(",");
      const changed = order.map((l) => l.code).join(",") !== now || pick.captions !== t.captions;
      body.innerHTML = `
        ${t.store !== "ok" ? `<div class="callout warn"><b>${L("האחסון של הפגישות לא ענה", "The meetings' storage did not answer")}</b><p>${L("מוצגת ההגדרה שהלשכה עובדת לפיה עכשיו; אפשר לשמור כשהוא יענה.", "This is the setting the DGO works by now; you can save once it answers.")}</p></div>` : ""}
        <form class="pg-card mf-set" novalidate>
          <h2>${L("תמלול ההקלטות", "Transcribing the recordings")}</h2>
          <p class="muted small">${L("כל פגישה מוקלטת מתומללת כאן בלשכה, בלי לשלוח את הקול החוצה ובלי לתרגם. השפה הראשונה היא התמלול של הפגישה: הפריט שלה ב-Plane מחכה לה ומציג אותה ראשונה, ודף הפגישה בנוי ממנה. השפה השנייה מתומללת אחריה ומצטרפת לאותו פריט.",
            "Every recorded meeting is transcribed here in the DGO, without sending the sound out and without translating. The first language is the meeting's transcript: its Plane item waits for it and shows it first, and the meeting's page is built from it. The second language is transcribed after it and joins the same item.")}</p>
          ${seg("first", L("שפה ראשונה", "First language"), firstOpts, pick.first)}
          ${seg("second", L("שפה שנייה", "Second language"), secOpts, pick.second)}
          ${seg("captions", L("כתוביות חיות", "Live captions"), [["primary", L("בשפה הראשונה", "In the first language"), L("הכתוביות בזמן הפגישה, בשפה הראשונה", "The captions during the meeting, in the first language")], ["auto", L("כפי שנאמר", "As spoken"), L("כל קטע של 30 שניות בשפה שזוהתה בו", "Every 30-second piece in the language heard in it")]], pick.captions)}
          <ol class="mf-set-order" aria-label="${L("סדר התמלול", "The order of transcription")}">${order.map((l, i) => `<li><span class="n">${i + 1}</span><b>${esc(called(l))}</b><span class="muted small" dir="ltr">${esc(about(l))}</span>${i === 0 ? `<span class="mf-tag">${L("התמלול של הפגישה", "The meeting's transcript")}</span>` : ""}</li>`).join("")}</ol>
          <p class="muted small">${L("חל על הקלטות חדשות. הקלטות שכבר תומללו נשארות כמו שהן.", "Applies to new recordings. Those already transcribed stay as they are.")}</p>
          <footer class="mf-set-foot">
            <button class="btn" type="submit"${changed && !saving && t.store === "ok" ? "" : " disabled"}>${saving ? L("שומר…", "Saving…") : L("שמירה", "Save")}</button>
            ${order.length === 2 ? `<button class="btn ghost" type="button" data-swap title="${L("השפה השנייה תהיה הראשונה", "The second language becomes the first")}">${ic("refresh")}<span>${L("החלפת הסדר", "Swap the order")}</span></button>` : ""}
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
        MF.tell(L("ההגדרות נשמרו — הקלטות חדשות יתומללו כך", "Settings saved — new recordings will be transcribed this way"), "ok");
      } catch (err) {
        MF.tell(err.message || L("ההגדרות לא נשמרו", "The settings were not saved"), "bad");
      }
      saving = false;
      if (!dead) load();
    });

    load();
    return { destroy() { dead = true; } };
  };
})();
