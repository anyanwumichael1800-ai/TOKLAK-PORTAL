/* Omega voice settings: play voice samples, and record "my own voice" live. */
(function () {
  "use strict";
  var urls = document.getElementById("voice-urls");
  var player = new Audio();
  function post(url, body) {
    return fetch(url, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": urls.dataset.csrf }, body: body });
  }
  document.querySelectorAll("[data-preview]").forEach(function (b) {
    b.onclick = function (e) {
      e.preventDefault();
      var name = b.dataset.preview, old = b.textContent;
      b.textContent = "…";
      post(urls.dataset.preview.replace("NAME", name)).then(function (r) {
        if (!r.ok) throw new Error("Couldn't play that voice.");
        return r.blob();
      }).then(function (blob) {
        player.src = URL.createObjectURL(blob); return player.play();
      }).catch(function (err) { alert(err.message); }).then(function () { b.textContent = old; });
    };
  });

  var box = document.getElementById("own-voice");
  if (!box || !document.getElementById("rec-start")) return;
  var start = document.getElementById("rec-start"), stop = document.getElementById("rec-stop"),
      send = document.getElementById("rec-send"), consent = document.getElementById("rec-consent"),
      time = document.getElementById("rec-time"), status = document.getElementById("rec-status");
  var rec, chunks = [], blob = null, began = 0, seconds = 0, timer;
  var min = parseInt(box.dataset.min, 10) || 20;
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    start.disabled = true; status.textContent = "This browser can't record audio. Try Chrome, Edge or Safari.";
    return;
  }
  function ready() { send.disabled = !(blob && consent.checked && seconds >= min); }
  consent.onchange = ready;
  start.onclick = function () {
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }).then(function (stream) {
      var type = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg"].filter(function (t) { return MediaRecorder.isTypeSupported(t); })[0];
      rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      chunks = []; blob = null; ready();
      rec.ondataavailable = function (e) { if (e.data.size) chunks.push(e.data); };
      rec.onstop = function () {
        stream.getTracks().forEach(function (t) { t.stop(); });
        clearInterval(timer);
        seconds = (Date.now() - began) / 1000;
        blob = new Blob(chunks, { type: (rec.mimeType || "audio/webm").split(";")[0] });
        time.textContent = "Recorded " + Math.round(seconds) + " seconds" + (seconds < min ? " (too short: read both paragraphs)" : " ✓");
        start.hidden = false; stop.hidden = true; ready();
      };
      rec.start(); began = Date.now();
      start.hidden = true; stop.hidden = false;
      timer = setInterval(function () { time.textContent = "● Recording… " + Math.round((Date.now() - began) / 1000) + "s"; }, 500);
    }).catch(function () { status.textContent = "Please allow the microphone, then try again."; });
  };
  stop.onclick = function () { if (rec && rec.state !== "inactive") rec.stop(); };
  send.onclick = function () {
    var fd = new FormData();
    fd.append("recording", blob, "me.webm"); fd.append("seconds", String(seconds)); fd.append("consent", consent.checked ? "yes" : "");
    send.disabled = true; status.textContent = "Making your voice… this can take up to a minute.";
    post(box.dataset.url, fd).then(function (r) { return r.json(); }).then(function (res) {
      if (res.ok) { status.textContent = "Done! Omega will now talk to you in your voice."; setTimeout(function () { location.reload(); }, 1200); }
      else { status.textContent = "⚠ " + res.error; ready(); }
    }).catch(function () { status.textContent = "⚠ Couldn't reach the server."; ready(); });
  };
})();
