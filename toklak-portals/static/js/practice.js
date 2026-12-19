/* Exam practice: answered counter and an optional countdown that submits at zero. */
(function () {
  "use strict";
  var bar = document.getElementById("prac"), form = document.getElementById("prac-form");
  if (!bar || !form) return;
  var answered = document.getElementById("prac-answered"), timer = document.getElementById("prac-timer");
  var left = bar.dataset.seconds === "" ? null : parseInt(bar.dataset.seconds, 10), sent = false;
  function count() {
    var n = {};
    form.querySelectorAll("input[type=radio]:checked").forEach(function (r) { n[r.name] = 1; });
    answered.textContent = Object.keys(n).length;
  }
  function tick() {
    if (left === null || !timer) return;
    if (left <= 0) { timer.textContent = "00:00"; if (!sent) { sent = true; form.submit(); } return; }
    var m = Math.floor(left / 60), s = left % 60;
    timer.textContent = (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
    timer.classList.toggle("low", left <= 60);
    left -= 1;
    setTimeout(tick, 1000);
  }
  form.addEventListener("change", count);
  form.addEventListener("submit", function () { sent = true; });
  count();
  tick();
})();
