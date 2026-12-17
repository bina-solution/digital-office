// reveal.js — a password can be shown and hidden again, as on every sign-in page in the world (msg 1980, DGO-2632).
//
// Each password field gets an eye at its end: pressed, the password shows as text; pressed again, it is hidden. The
// field already stands in its `.xn-pw` (ui/pages.html), so the button is only ADDED beside it and the field never
// moves: a field that has the focus — the invite page's autofocus, or a tap before this script arrived — keeps it, and
// the phone's keyboard stays open. The button is made here, so without this script no button stands there doing
// nothing. Its name stays «הצגת הסיסמה» and `aria-pressed` says whether it is shown. The field is hidden again before
// its form is sent, so the browser's password manager still meets a password field. A file of this host's, never
// inline: the pages keep `script-src 'self'`. test_return.mjs's way: test_reveal.mjs runs it.
(function () {
  var A = ' width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"' +
          ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"';
  var EYE = '<svg' + A + '><path d="M2.06 12.35a1 1 0 0 1 0-.7 10.75 10.75 0 0 1 19.88 0 1 1 0 0 1 0 .7 10.75 10.75 0 0 1-19.88 0"/>' +
            '<circle cx="12" cy="12" r="3"/></svg>';
  var SHUT = '<svg' + A + '><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/>' +
             '<path d="M6.61 6.61A13.53 13.53 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/>' +
             '<path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><path d="m2 2 20 20"/></svg>';
  // the eye's words in the page's language (lang.go sets <html lang> from the office's, DGO-3313)
  var SAY = document.documentElement.lang === "en" ? { show: "Show password", hide: "Hide password" }
                                                   : { show: "הצגת הסיסמה", hide: "הסתרת הסיסמה" };
  var fields = document.querySelectorAll('.xn-pw > input[type="password"]');
  for (var i = 0; i < fields.length; i++) (function (input) {
    var eye = document.createElement("button");
    eye.type = "button";
    eye.className = "xn-reveal";
    eye.setAttribute("aria-label", SAY.show);
    function show(on) {
      input.type = on ? "text" : "password";
      eye.setAttribute("aria-pressed", on ? "true" : "false");
      eye.title = on ? SAY.hide : SAY.show;
      eye.innerHTML = on ? SHUT : EYE;
    }
    show(false);
    input.parentNode.appendChild(eye);
    input.parentNode.className += " xn-pw-eye";
    eye.addEventListener("click", function () {
      show(input.type === "password");
      input.focus();
    });
    if (input.form) input.form.addEventListener("submit", function () { show(false); });
  })(fields[i]);
})();
