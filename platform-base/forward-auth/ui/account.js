// The account and members pages' two touches (account.go, DGO-2843), with no script inside the page itself: an
// invitation's link is selected whole when its field is pressed, and removing a person is asked first — in the
// words the form carries (data-confirm), which the page's template escaped.
'use strict';
(function () {
  for (const input of document.querySelectorAll('.xn-link input')) {
    input.addEventListener('focus', () => input.select());
  }
  for (const form of document.querySelectorAll('form[data-confirm]')) {
    form.addEventListener('submit', (e) => {
      if (!window.confirm(form.getAttribute('data-confirm'))) e.preventDefault();
    });
  }
})();
