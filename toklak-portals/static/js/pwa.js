/* Registers the service worker and offers "Install app" where the browser allows it. */
(function () {
  "use strict";
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () { navigator.serviceWorker.register("/sw.js").catch(function () {}); });
  }
  var deferred = null;
  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferred = e;
    var btn = document.getElementById("install-app");
    if (btn) btn.hidden = false;
  });
  document.addEventListener("click", function (e) {
    if (!e.target.closest || !e.target.closest("#install-app") || !deferred) return;
    deferred.prompt();
    deferred.userChoice.finally(function () { deferred = null; e.target.closest("#install-app").hidden = true; });
  });
})();
