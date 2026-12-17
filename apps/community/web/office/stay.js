// apps/community — keep a phone's browser in the community's web page. Without this, Element sends an Android or
// iOS browser that opens the page with no deep link to its mobile guide (an English page that asks to install
// Element X); its only switch is this sessionStorage key (element-web src/vector/index.ts). Loaded in <head>, before
// Element's own bundle (default.conf.template).
try { sessionStorage.setItem("skip_mobile_redirect", "true"); } catch (e) { /* no storage: nginx sends /mobile_guide/ back */ }

// For the same reason, no toast that calls a phone's browser unsupported: Element supports a browser only by its desktop
// name, and reads every phone's («Mobile Chrome», «Mobile Safari») as an unknown one however new (SupportedBrowser.ts).
// The key is the one its own «Dismiss» writes. A sign-in clears Element's storage and checks the browser right after,
// so the key is written again after each clear.
(function () {
  if (!/Android|iPhone|iPad|iPod/.test(navigator.userAgent)) return;
  function accept() { try { localStorage.setItem("mx_accepts_unsupported_browser", "true"); } catch (e) { /* the toast shows, and dismisses */ } }
  accept();
  var clear0 = Storage.prototype.clear;
  Storage.prototype.clear = function () { clear0.call(this); if (this === window.localStorage) accept(); };
})();

// No popup about a recovery key. The community's rooms are public and unencrypted, yet Element asks every new member
// to set up «גיבוי השיחות» (its toast set_up_recovery) and to turn on key storage (turn_on_key_storage). Element
// keeps both quiet for a member whose own account data says io.element.recovery {"enabled": false} and m.key_backup
// {"enabled": false} (DeviceListener); no config.json key does it (DGO-2591). So before the first request Element
// signs with a member's token, once per token, each switch the member has none of is written — a member who turns
// either on later in the settings keeps that choice. Any failure here lets Element's request go on unchanged.
(function () {
  var fetch0 = window.fetch, token = "", ready = null;
  var QUIET = { "io.element.recovery": { enabled: false }, "m.key_backup": { enabled: false } };
  function settle(api, auth) {
    var h = { Authorization: auth, "Content-Type": "application/json" };
    return fetch0(api + "/account/whoami", { headers: h }).then(function (r) { if (!r.ok) throw r.status; return r.json(); }).then(function (me) {
      if (!me.user_id) return;
      var at = api + "/user/" + encodeURIComponent(me.user_id) + "/account_data/";
      return Promise.all(Object.keys(QUIET).map(function (type) {
        return fetch0(at + type, { headers: h }).then(function (r) {
          if (r.status === 404) return fetch0(at + type, { method: "PUT", headers: h, body: JSON.stringify(QUIET[type]) });
        });
      }));
    }).catch(function () {});
  }
  window.fetch = function (input, init) {
    try {
      var url = String((input && input.url) || input), h = init && init.headers;
      var auth = h && (typeof h.get === "function" ? h.get("Authorization") : h.Authorization);
      var at = url.indexOf("/_matrix/client/");
      if (auth && at >= 0 && auth !== token) {
        token = auth;
        ready = Promise.race([settle(url.slice(0, at) + "/_matrix/client/v3", auth),
                              new Promise(function (go) { setTimeout(go, 5000); })]);   // a slow server holds Element 5 s at most
      }
      if (ready) return ready.then(function () { return fetch0.call(window, input, init); });
    } catch (e) { /* the request goes on as Element made it */ }
    return fetch0.call(window, input, init);
  };
})();
