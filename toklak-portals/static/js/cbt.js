/* CBT page: countdown (the server holds the real deadline), autosave of each
 * answer, and a count of how often the student leaves the page. */
(function () {
  "use strict";
  var bar = document.getElementById("cbt"), form = document.getElementById("cbt-form");
  if (!bar || !form) return;
  var left = parseInt(bar.dataset.seconds, 10) || 0, lost = 0, submitted = false;
  var timer = document.getElementById("cbt-timer"), answered = document.getElementById("cbt-answered");
  function count() {
    var names = {};
    form.querySelectorAll("input[type=radio]:checked").forEach(function (r) { names[r.name] = 1; });
    answered.textContent = Object.keys(names).length;
  }
  function finish() { if (!submitted) { submitted = true; form.submit(); } }
  function tick() {
    if (left <= 0) { timer.textContent = "00:00"; finish(); return; }
    var m = Math.floor(left / 60), s = left % 60;
    timer.textContent = (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
    timer.classList.toggle("low", left <= 60);
    left -= 1;
    setTimeout(tick, 1000);
  }
  function save(q, pos) {
    fetch(bar.dataset.save, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": bar.dataset.csrf },
      body: JSON.stringify({ q: q, pos: pos, focus_lost: lost })
    }).then(function (r) { return r.json(); }).then(function (res) {
      if (res && res.done) { submitted = true; location.href = location.href.replace(/my-tests\/\d+\/take\/$/, "my-tests/"); }
    }).catch(function () { /* the final submit also carries every answer */ });
  }
  form.addEventListener("change", function (e) {
    if (e.target.type === "radio") { count(); save(parseInt(e.target.name.slice(1), 10), parseInt(e.target.value, 10)); }
  });
  form.addEventListener("submit", function () { submitted = true; });
  document.addEventListener("visibilitychange", function () { if (document.hidden) lost += 1; });
  count();
  tick();
})();
