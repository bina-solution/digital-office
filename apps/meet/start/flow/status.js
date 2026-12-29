/* «פגישות» — status.js: what is happening to a meeting, in ONE sentence and one number, and why (DGO-1325).
   The owner, 2026-11-03: «שאני אוכל לראות מה בדיוק קורה ולמה אני לא מקבל עדיין כתוביות». Pure: it reads the
   meeting as meeting.json says it (its state, and each step's state, detail, progress and expected end, which the
   server measures) and returns the words. No page, no fetch — so node tests it (apps/meet/start/test_flow_client.mjs).
   Its words are the DGO's language (DGO-3313): `L(he, en)`; with no bina-lang beside it (node) they are Hebrew.
   The palette's legend: sky = in motion · lime = it waits, look here · olive = done · violet = needs a person ·
   plum = failed. */
(function (root) {
  "use strict";
  const L = (he, en) => (root && typeof root.L === "function" ? root.L(he, en) : he);
  const EN = L("he", "en") === "en", LOC = L("he-IL", "en-US");
  const OFFICE_TZ = "Asia/Jerusalem";
  // a Hebrew DGO reads the office's wall clock; an English one is read where its reader is
  const TZ = EN ? Intl.DateTimeFormat().resolvedOptions().timeZone || OFFICE_TZ : OFFICE_TZ;
  const STEP = {
    record: L("הקלטה", "Recording"), captions: L("כתוביות חיות", "Live captions"), ivrit: L("תמלול עברי", "Hebrew transcript"),
    whisper: L("תמלול שני (Whisper)", "Second transcript (Whisper)"), speakers: L("מי אמר מה", "Who said what"),
    summary: L("נושאים · החלטות · משימות", "Topics · decisions · tasks"), review: L("בדיקה של אדם", "A person's review"),
    // the keys of a meeting processed before 2026-11-05 (its flow folder's own stages)
    first: L("עיבוד ראשון", "First processing"), best: L("תמלול מלא", "Full transcript"),
  };
  const STATE_WORD = { done: L("הושלם", "Done"), running: L("רץ עכשיו", "Running now"), waiting: L("ממתין", "Waiting"), off: L("לא פעיל", "Off"), failed: L("נכשל", "Failed") };
  // why a pass waits or is off, as the server codes it (server.py flow_stages), in the status line's words
  const WAIT_SAYS = {
    "not-sent": L("התמלול יתחיל בדקות הקרובות", "Transcription starts in the next few minutes"),
    "no-answer": L("המתמלל לא ענה — הדף שואל שוב", "The transcriber didn't answer — this page is asking again"),
    recording: L("ההקלטה נסגרת — התמלול יתחיל מיד אחריה", "The recording is closing — transcription starts right after"),
  };
  const OFF_SAYS = { quiet: L("הקלטת בדיקה — לא נשלחת לתמלול", "A test recording — not sent for transcription"), missing: L("התמלול לא נמצא אצל המתמלל", "The transcriber doesn't have this transcript") };
  // a sentence the server wrote: an English page never shows a Hebrew one (a meeting processed while the DGO spoke Hebrew)
  // …and one that names a person or a room in Hebrew is English (core.js MF.plain, the same rule)
  const plain = (s, en) => {
    s = String(s == null ? "" : s);
    const he = (s.match(/[֐-׿]/g) || []).length;
    return !EN || !he || (s.match(/[A-Za-z]/g) || []).length > he || /^[^֐-׿]*?[A-Za-z]+[^A-Za-z֐-׿]+[A-Za-z]+/.test(s) ? s : en || "";
  };
  // the speech service's models, as the status line names them
  const MODEL = { ivrit: "ivrit", whisper: "Whisper" };
  // the meeting's transcript is the office's FIRST pass (Meetings › Settings: the server marks it `main`); a server from
  // before the setting marks none, and its first pass was ivrit
  const PASS_KEYS = ["ivrit", "whisper"];
  const mainPass = (st) => st.find((x) => x.main && PASS_KEYS.includes(x.key)) || st.find((x) => x.key === "ivrit") || null;
  const otherPass = (st, main) => st.find((x) => PASS_KEYS.includes(x.key) && x !== main) || null;

  const pad = (n) => String(n).padStart(2, "0");
  // 0:12:34 or 12:34 — a length of time
  function len(t) {
    t = Math.max(0, Math.floor(+t || 0));
    const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
    return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
  }
  // 15:40 (the wall clock), with the day when it is not today
  function at(ts, now) {
    if (!ts) return "";
    const d = new Date(ts * 1000);
    let hm;
    try { hm = new Intl.DateTimeFormat("he-IL", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d); }
    catch (e) { hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`; }
    const day = (x) => { try { return new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(x); } catch (e) { return x.toDateString(); } };
    if (day(d) === day(new Date((now || Date.now() / 1000) * 1000))) return hm;
    if (day(d) === day(new Date(((now || Date.now() / 1000) + 86400) * 1000))) return L(`מחר ${hm}`, `${hm} tomorrow`);
    return `${hm} (${new Intl.DateTimeFormat(LOC, { timeZone: TZ, day: "numeric", month: EN ? "short" : "numeric" }).format(d)})`;
  }
  const num = (n) => { try { return new Intl.NumberFormat(LOC).format(+n || 0); } catch (e) { return String(+n || 0); } };
  const some = (n, one) => `${num(n)} ${one}${+n === 1 ? "" : "s"}`;        // English only: «3 tasks»

  /* the steps, as the page lists them: each with its name, its state's word, and what it says */
  function steps(info) {
    return (info.stages || []).map((x) => ({
      key: x.key, he: plain(x.label, STEP[x.key]) || STEP[x.key] || x.key, main: !!x.main, state: x.state, word: STATE_WORD[x.state] || x.state,
      // a finished speakers step lists the people: names are theirs in any language, an unnamed voice is «Speaker 1»
      detail: x.key === "speakers" && x.state === "done" ? (EN ? String(x.detail || "").replace(/דובר (\d+)/g, "Speaker $1") : x.detail || "") : plain(x.detail), why:   /* @i18n-ok */ plain(x.why), pct: x.pct == null ? null : +x.pct, eta: x.eta || null,
      since: x.since || null, done_s: x.done_s == null ? null : +x.done_s, audio_s: x.audio_s == null ? null : +x.audio_s,
      ahead: x.ahead || 0, code: x.code || "",
    }));
  }

  /* what the transcript pane says while it has no line: why, and when the lines come */
  function emptyOf(info, st, now) {
    const by = Object.fromEntries(st.map((x) => [x.key, x]));
    const cap = by.captions, iv = mainPass(st) || by.best;
    const why = cap && cap.state !== "done" && cap.state !== "running" && cap.why ? L(`בפגישה הזו לא היו כתוביות חיות: ${cap.why}.`, `This meeting had no live captions: ${cap.why}.`) : "";
    const lead = why ? why + " " : "";
    if (info.state === "before") return { title: L("הפגישה עוד לא התחילה", "The meeting hasn't started yet"), body: L("כשהיא תתחיל, מה שנאמר יופיע כאן.", "Once it starts, what is said appears here.") };
    if (info.state === "live") return { title: L("מחכים למילים הראשונות", "Waiting for the first words"), body: why || L("השורות מופיעות כאן כשמישהו מדבר.", "Lines appear here when someone speaks.") };
    if (!iv) return { title: L("אין עוד שורות בתמלול", "No transcript lines yet"), body: why };
    if (iv.state === "running") {
      const pct = num(Math.floor(iv.pct || 0));
      return { title: L("התמלול בדרך", "The transcript is on its way"),
        body: lead + L(`התמלול המלא רץ עכשיו — ${pct}%${iv.eta ? `, צפוי להסתיים בסביבות ${at(iv.eta, now)}` : ""}. השורות יופיעו כאן לבד, בלי לרענן.`,
          `The full transcript is running now — ${pct}%${iv.eta ? `, expected to finish around ${at(iv.eta, now)}` : ""}. The lines appear here by themselves, no refresh needed.`) };
    }
    if (iv.state === "waiting" && iv.code === "no-answer") {
      return { title: L("המתמלל לא ענה עכשיו", "The transcriber didn't answer just now"),
        body: lead + L("הדף שואל אותו שוב כל 15 שניות, והשורות יופיעו כאן לבד, בלי לרענן.", "This page asks it again every 15 seconds, and the lines appear here by themselves, no refresh needed.") };
    }
    if (iv.state === "waiting" && iv.code === "recording") {
      return { title: L("ההקלטה נסגרת", "The recording is closing"), body: lead + L("התמלול יתחיל מיד אחריה, והשורות יופיעו כאן לבד.", "Transcription starts right after, and the lines appear here by themselves.") };
    }
    if (iv.state === "waiting") {
      const queue = iv.ahead ? L(`ממתין בתור (לפניו ${iv.ahead === 1 ? "פגישה אחת" : `${num(iv.ahead)} פגישות`})`, `is in the queue (${some(iv.ahead, "meeting")} ahead of it)`) : L("ממתין", "is waiting");
      const when = iv.eta ? L(`, וצפוי להסתיים בסביבות ${at(iv.eta, now)}`, ` and is expected to finish around ${at(iv.eta, now)}`) : L(" ויתחיל בדקות הקרובות", " and starts in the next few minutes");
      return { title: L("התמלול ממתין", "The transcript is waiting"),
        body: lead + L(`התמלול המלא ${queue}${when}. השורות יופיעו כאן לבד, בלי לרענן.`, `The full transcript ${queue}${when}. The lines appear here by themselves, no refresh needed.`) };
    }
    if (iv.state === "failed") return { title: L("התמלול נכשל", "Transcription failed"), body: `${lead}${iv.why || iv.detail || ""}` };
    if (iv.state === "off") return { title: L("אין תמלול לפגישה הזו", "This meeting has no transcript"), body: [why, iv.why || iv.detail].filter(Boolean).join(" ") };
    return { title: L("אין עוד שורות בתמלול", "No transcript lines yet"), body: why };
  }

  /* the headline: the step that moves now wins, then what waits for a person, then what is done */
  function status(info, now) {
    now = now || Date.now() / 1000;
    const st = steps(info || {});
    const by = Object.fromEntries(st.map((x) => [x.key, x]));
    const c = (info && info.counts) || {};
    const out = { tone: "muted", icon: "clock", text: "", sub: "", num: "", pct: null, steps: st, empty: emptyOf(info || {}, st, now) };
    const set = (tone, icon, text, numText, sub, pct) => Object.assign(out, { tone, icon, text, num: numText || "", sub: sub || "", pct: pct == null ? null : pct });
    const cap = by.captions;
    const capNote = cap && cap.state === "off" && cap.why ? `${L("בלי כתוביות חיות:", "No live captions:")} ${cap.why}` : "";
    const state = (info && info.state) || "";

    if (state === "before") return set("muted", "clock", L("הפגישה עוד לא התחילה — תוקלט ותתומלל כשתתחיל", "The meeting hasn't started — it is recorded and transcribed once it does"));
    if (state === "live") {
      const since = info.started_ts ? len(now - info.started_ts) : "";
      const rec = by.record;
      const recWord = rec && rec.state === "running" ? L("מוקלטת", "recording") : rec && rec.state === "failed" ? L("ההקלטה נכשלה", "the recording failed")
        : rec && rec.state === "waiting" ? L("ההקלטה מתחילה", "the recording is starting") : L("לא מוקלטת", "not recorded");
      return set(rec && rec.state === "failed" ? "plum" : "sky", "live", `${L("בשידור", "Live")} · ${recWord}`, since, capNote || (cap && cap.state === "running" ? cap.detail : ""));
    }
    const iv = mainPass(st), wh = otherPass(st, iv), whName = wh ? MODEL[wh.key] || wh.key : "";
    const whNote = wh && wh.state === "running" ? `${whName}: ${num(Math.floor(wh.pct || 0))}%`
      : wh && wh.state === "failed" ? `${whName} ${L("נכשל", "failed")}${wh.why || wh.detail || !EN ? `: ${wh.why || wh.detail}` : ""}` : "";
    if (state === "first") {
      // the second pass is a help: only a failure of the recording or of the first pass is the meeting's headline
      const failed = st.find((x) => x.state === "failed" && (x.key === "record" || x === iv));
      if (failed) return set("plum", "alert", `${failed.he} ${L("נכשל", "failed")} — ${failed.why || failed.detail || L("בלי סיבה ידועה", "no known reason")}`, "", capNote);
      if (by.record && by.record.state === "running") return set("sky", "spin", WAIT_SAYS.recording, "", capNote);
      if (iv && iv.state === "running") {
        const of = iv.done_s != null && iv.audio_s ? `${len(iv.done_s)} ${L("מתוך", "of")} ${len(iv.audio_s)}` : "";
        return set("sky", "spin", `${L("מתמלל את הפגישה", "Transcribing the meeting")}${iv.eta ? ` · ${L("צפוי", "expected")} ~${at(iv.eta, now)}` : ""}`, `${num(Math.floor(iv.pct || 0))}%`,
          [of && `${MODEL[iv.key] || iv.key} · ${of}`, capNote].filter(Boolean).join(" · "), Math.max(0, Math.min(100, iv.pct || 0)));
      }
      if (iv && iv.state === "waiting") {
        const ahead = iv.ahead ? L(iv.ahead === 1 ? "פגישה אחת לפניה" : `${num(iv.ahead)} לפניה`, `${num(iv.ahead)} ahead of it`) : "";
        const text = iv.eta ? `${L("בתור לתמלול · צפוי", "In the transcription queue · expected")} ~${at(iv.eta, now)}` : (WAIT_SAYS[iv.code] || WAIT_SAYS["not-sent"]);
        return set("lime", "clock", text, ahead, [iv.code === "no-answer" ? "" : iv.detail, capNote].filter(Boolean).join(" · "));
      }
      if (iv && iv.state === "off") return set("lime", "alert", OFF_SAYS[iv.code] || L("אין תמלול לפגישה הזו", "This meeting has no transcript"), "", [iv.why, capNote].filter(Boolean).join(" · "));
      const lines = c.lines || 0;
      return set("violet", "user", L("התמלול מוכן — הנושאים והמשימות מחכים ל«קדימה»", "The transcript is ready — topics and tasks wait for your go-ahead"), lines ? L(`${num(lines)} שורות`, some(lines, "line")) : "", [whNote, capNote].filter(Boolean).join(" · "));
    }
    if (state === "ready") {
      const wait = c.proposed || 0;
      const sum = [c.decisions && L(`${num(c.decisions)} החלטות`, some(c.decisions, "decision")), c.tasks && L(`${num(c.tasks)} משימות`, some(c.tasks, "task")),
        c.questions && L(`${num(c.questions)} שאלות`, some(c.questions, "question"))].filter(Boolean).join(" · ");
      if (wait) return set("violet", "user", L(`מעובדת — ${wait === 1 ? "פריט אחד מחכה" : `${num(wait)} פריטים מחכים`} לאישור`, `Processed — ${some(wait, "item")} waiting for approval`), num(wait), sum);
      return set("olive", "check", L("מעובדת — הכול אושר, מחכה לבדיקה של אדם", "Processed — everything is approved, waiting for a person's review"), "", sum);
    }
    if (state === "reviewed") return set("olive", "check", L("נבדקה — התמלול, ההחלטות והמשימות סגורים", "Reviewed — the transcript, decisions and tasks are closed"), "", "");
    return set("muted", "clock", L("טוען…", "Loading…"));
  }

  const api = { status, steps, emptyOf, STEP, STATE_WORD, len, at };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (root && root.MF) { root.MF.status = status; root.MF.STEP = STEP; root.MF.STEP_STATE = STATE_WORD; root.MF.atClock = at; }
})(typeof window !== "undefined" ? window : globalThis);
