/* Turns Firebase push on/off for this browser. Uses TOKLAK's own service worker (/sw.js). */
(function () {
  var card = document.getElementById("push-card");
  if (!card || !window.firebase) return;
  var cfg = JSON.parse(document.getElementById("push-config").textContent);
  var status = document.getElementById("push-status"), on = document.getElementById("push-on"), off = document.getElementById("push-off");
  function say(t) { status.textContent = t; }
  if (!("serviceWorker" in navigator) || !("Notification" in window) || !("PushManager" in window)) {
    on.disabled = true; say("This browser can't receive push notifications."); return;
  }
  firebase.initializeApp({ apiKey: cfg.apiKey, projectId: cfg.projectId, messagingSenderId: cfg.messagingSenderId, appId: cfg.appId });
  var messaging = firebase.messaging();
  function save(token, remove) {
    var fd = new FormData(); fd.append("token", token); if (remove) fd.append("remove", "1");
    return fetch(card.dataset.endpoint, { method: "POST", body: fd, credentials: "same-origin", headers: { "X-CSRFToken": card.dataset.csrf } });
  }
  function getToken() {
    return navigator.serviceWorker.register("/sw.js").then(function (reg) {
      return messaging.getToken({ vapidKey: cfg.vapidKey, serviceWorkerRegistration: reg });
    });
  }
  if (Notification.permission === "granted") { on.hidden = true; off.hidden = false; say("Push is on for this device."); }
  on.onclick = function () {
    say("Asking your browser for permission…");
    Notification.requestPermission().then(function (p) {
      if (p !== "granted") { say("Permission wasn't given. You can allow notifications in your browser settings."); return; }
      return getToken().then(function (t) { return save(t); }).then(function () {
        on.hidden = true; off.hidden = false; say("Done! Push is on for this device.");
      });
    }).catch(function (e) { say("Couldn't turn on push: " + (e && e.message ? e.message : e)); });
  };
  off.onclick = function () {
    getToken().then(function (t) { return save(t, true).then(function () { return messaging.deleteToken(); }); })
      .then(function () { off.hidden = true; on.hidden = false; say("Push is off for this device."); })
      .catch(function (e) { say("Couldn't turn off push: " + (e && e.message ? e.message : e)); });
  };
})();
