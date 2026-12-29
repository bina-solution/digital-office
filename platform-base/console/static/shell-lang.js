/* shell-lang.js — the console shell's OWN language (DGO-3003, the shell half of DGO-971).

   The office declares ONE language (`language:` in platform.state.yaml → `.generated/registry/locale.json`
   → `GET /api/language`, context/dgo/platform-language.md). The server half of that contract was landed
   long ago: the console answers the document and puts `<meta name="bina-lang">` — and now `<html lang dir>`
   — on every page it frames, so an APP learns the office's language. This file is the reader the SHELL
   itself never had: until it, the office could say "English" and the shell went on drawing Hebrew.

   Two rules, and they are the whole design:

   1. **`t(he, en)`** — a string the shell writes. Hebrew is the SOURCE, written where it is used, so a
      file that has not been translated yet reads exactly as it did and nothing is duplicated into a
      table that can drift away from the code. `en` is the second language; absent, the Hebrew stands
      (platform-language.md: "a module's Hebrew name is what an English shell shows if app.json declares
      no `en`" — the same rule, one level up).
   2. **`modName` / `modDesc` / `groupName`** — a value the COMPILER put on the tile. A tile carries four
      strings and none is declared twice: `name`/`desc` are the authored Hebrew, `name_en`/`desc_en` come
      from the app's own manifest (`title.en`, `summary.en` — reconcile.tile_en). The group headings are
      the one thing the shell translates itself: `module.group` is a closed enum, so `GROUP_EN` below owns
      their English.

   The document is fetched once per boot and CACHED for the page's life: a language is a property of the
   office, and a switch is a reload (the console's switcher reloads the shell after the write).
*/
(function () {
  "use strict";

  var DOC = { active: "he", dir: "rtl", available: [] };   // the honest default until /api/language answers
  var ready = null;

  // the group enum's English. ONE table, keyed by the authored Hebrew the compiler copies from
  // `routing[].module.group`; a group that is not one of the eight (an app declaring its own) keeps its
  // own words rather than being forced into a heading it never asked for.
  var GROUP_EN = {
    "בינה מלאכותית": "AI",
    "ניהול העסק": "The business",
    "עבודה וקבצים": "Work & files",
    "תקשורת": "Communication",
    "העסק ברשת": "The business online",
    "ניהול הלשכה": "DGO management",
    "פיתוח ואוטומציות": "Build & automation",
    "יישומים נוספים": "More apps"
  };

  function load() {
    if (ready) return ready;
    ready = fetch("/api/language", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; })
      .then(function (d) {
        if (d && typeof d.active === "string" && (d.dir === "rtl" || d.dir === "ltr")) DOC = d;
        return DOC;
      });
    return ready;
  }

  function isEn() { return DOC.active === "en"; }

  // a string the shell writes: Hebrew is the source, `en` rides beside it
  function t(he, en) { return isEn() && en != null && en !== "" ? en : he; }

  // a value the compiler put on the tile: the app's own second language when the office reads it
  function modName(m) {
    if (!m) return "";
    return isEn() && m.name_en ? m.name_en : (m.name || "");
  }
  function modDesc(m) {
    if (!m) return "";
    return isEn() && m.desc_en ? m.desc_en : (m.desc || "");
  }
  function groupName(g) { return isEn() ? (GROUP_EN[g] || g) : g; }

  // the office's name as a tile names it (`label` is `{he, en}`, or a plain string from an older peer)
  function officeName(r) {
    if (!r) return "";
    if (isEn() && typeof r.labelEn === "string" && r.labelEn) return r.labelEn;   // remoteInfo's resolved pair
    var l = r.label;
    if (l && typeof l === "object") return isEn() ? (l.en || l.he || "") : (l.he || l.en || "");
    return l || "";
  }

  // `<html lang dir>` once the document is known — the shell's own half, so a browser is told the truth
  // about the page it is showing (text direction, hyphenation, spell-check, a screen reader's voice).
  function apply() {
    var h = document.documentElement;
    if (DOC.active) h.setAttribute("lang", DOC.active);
    if (DOC.dir) h.setAttribute("dir", DOC.dir);
    h.setAttribute("data-lang", DOC.active);
    // THE STRINGS THE DOCUMENT ITSELF CARRIES (the owner, msg 4175: «למרות ש-exf זה לשכה באנגלית יש שם עדיין עברית וזה
    // בעייתי»). The <title>, the skip link, the search button and the loading line are written into index.html, so an
    // English office still showed them in Hebrew. They are marked `data-en`/`data-he` there; this swaps the text.
    document.querySelectorAll("[data-en]").forEach(function (el) {
      var want = isEn() ? el.getAttribute("data-en") : (el.getAttribute("data-he") || el.textContent);
      if (want == null) return;
      if (el.tagName === "TITLE") { document.title = want; return; }
      if (el.hasAttribute("title") && el.tagName === "BUTTON") {
        el.setAttribute("title", want);
        var span = el.querySelector("span:not(.kbd)");
        if (span) { span.textContent = want; return; }
      }
      el.textContent = want;
    });
    // …and the names an ICON button carries only in its attributes (DGO-3868: EXW's crawl found the bar's account and
    // full-screen names in Hebrew on all 22 screens of an English office — a long press and a screen reader read them).
    // `data-title-en`/`data-label-en` beside the Hebrew `title`/`aria-label`; the Hebrew is kept in `data-*-he` the first
    // time, so a switch back finds it. A button whose name follows its state (#focusBtn) is app.js's, and carries none.
    [["title", "data-title"], ["aria-label", "data-label"]].forEach(function (p) {
      document.querySelectorAll("[" + p[1] + "-en]").forEach(function (el) {
        if (!el.hasAttribute(p[1] + "-he")) el.setAttribute(p[1] + "-he", el.getAttribute(p[0]) || "");
        var want = isEn() ? el.getAttribute(p[1] + "-en") : el.getAttribute(p[1] + "-he");
        if (want) el.setAttribute(p[0], want);
      });
    });
    try { document.dispatchEvent(new CustomEvent("bina-lang", { detail: DOC })); } catch (e) { /* old browsers */ }
  }

  window.SHELL_LANG = {
    load: load, doc: function () { return DOC; }, en: isEn, t: t,
    modName: modName, modDesc: modDesc, groupName: groupName, officeName: officeName, apply: apply
  };
  // the short names app.js reads
  window.t = t;
  window.L = t;               // the name the shared question and failure words look for (bina-ui: bina-ask, bina-said)
  window.modName = modName;
  window.modDesc = modDesc;
  window.groupName = groupName;
  window.officeName = officeName;

  apply();
  load().then(apply);
})();
