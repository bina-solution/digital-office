// The office's language, read as bina-lang.js reads it: ?lang, then the <meta name="bina-lang"> — the console's, at the
// start of every page it frames, or the one start-browser.sh §4b stamps from the office's registry (a linked office's
// console frames this page without one) — then this browser's last choice. noVNC's own <html lang="en"> is not the
// office's, so a page that names none stays Hebrew, as it always was. noVNC's words follow it too: §4b points
// localization.js here, and locale/he.json is viewer/novnc.he.json (DGO-4763, msg 4658).
export function officeLang() {
    const known = (v) => (typeof v === "string" && /^(he|en)$/i.test(v) ? v.toLowerCase() : "");
    let v = "";
    try { v = known(new URLSearchParams(window.location.search).get("lang")); } catch (e) { /* no location */ }
    try { v = v || known(document.querySelector('meta[name="bina-lang"]').getAttribute("content")); } catch (e) { /* no meta */ }
    try { v = v || known(window.localStorage.getItem("bina.lang")); } catch (e) { /* no storage */ }
    return v || "he";
}
export const L = (he, en) => (officeLang() === "en" ? en : he);
