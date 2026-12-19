/* Signature pad: draw with a finger or mouse; the PNG goes into a hidden field. */
(function () {
  "use strict";
  var canvas = document.getElementById("sig-pad"), field = document.getElementById("sig-data");
  if (!canvas || !field) return;
  var ctx = canvas.getContext("2d"), drawing = false, inked = false, last = null;
  function fit() {
    var ratio = Math.max(window.devicePixelRatio || 1, 1), w = canvas.offsetWidth, h = canvas.offsetHeight;
    canvas.width = w * ratio; canvas.height = h * ratio;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, w, h);
    ctx.lineWidth = 2.4; ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.strokeStyle = "#0B1220";
    inked = false; field.value = "";
  }
  function pos(e) { var r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
  canvas.addEventListener("pointerdown", function (e) { drawing = true; last = pos(e); canvas.setPointerCapture(e.pointerId); e.preventDefault(); });
  canvas.addEventListener("pointermove", function (e) {
    if (!drawing) return;
    var p = pos(e);
    ctx.beginPath(); ctx.moveTo(last.x, last.y); ctx.lineTo(p.x, p.y); ctx.stroke();
    last = p; inked = true; e.preventDefault();
  });
  function end() { if (drawing) { drawing = false; if (inked) field.value = canvas.toDataURL("image/png"); } }
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  var clear = document.getElementById("sig-clear");
  if (clear) clear.addEventListener("click", fit);
  var form = canvas.closest("form");
  if (form) form.addEventListener("submit", function (e) {
    if (!inked) { e.preventDefault(); alert("Please sign in the box with your finger."); }
  });
  window.addEventListener("resize", function () { if (!inked) fit(); });
  fit();
})();
