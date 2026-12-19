/* Voice notes: press and hold (or tap to start / tap to stop) to record up to 3 minutes; sent with the message. */
(function () {
  "use strict";
  var box = document.querySelector(".voice-note"), btn = document.getElementById("vn-rec"),
      status = document.getElementById("vn-status"), input = document.getElementById("vn-file");
  if (!box || !btn || !window.MediaRecorder || !navigator.mediaDevices || !window.DataTransfer) return;
  box.hidden = false;
  var rec = null, chunks = [], timer = null, started = 0, MAX = 180;
  function stop() { if (rec && rec.state === "recording") rec.stop(); }
  function start() {
    if (rec && rec.state === "recording") return stop();
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      chunks = [];
      var type = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg"].find(function (t) { return MediaRecorder.isTypeSupported(t); }) || "";
      rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      rec.ondataavailable = function (e) { if (e.data.size) chunks.push(e.data); };
      rec.onstop = function () {
        clearInterval(timer);
        stream.getTracks().forEach(function (t) { t.stop(); });
        var blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
        var ext = (rec.mimeType || "").indexOf("mp4") >= 0 ? "m4a" : (rec.mimeType || "").indexOf("ogg") >= 0 ? "ogg" : "webm";
        var dt = new DataTransfer();
        dt.items.add(new File([blob], "voice-note." + ext, { type: blob.type }));
        input.files = dt.files;
        btn.textContent = "🎙 Record again";
        status.textContent = "Voice note ready (" + Math.round((Date.now() - started) / 1000) + "s). Press Send.";
      };
      rec.start();
      started = Date.now();
      btn.textContent = "⏹ Stop";
      timer = setInterval(function () {
        var s = Math.round((Date.now() - started) / 1000);
        status.textContent = "Recording… " + s + "s";
        if (s >= MAX) stop();
      }, 500);
    }, function () { status.textContent = "Allow the microphone to record voice notes."; });
  }
  btn.addEventListener("click", start);
})();
