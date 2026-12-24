/* TOKLAK guided tour: a few bubbles pointing at the real buttons. Starts from "Show me around"
   (any [data-tour-start]) or ?tour=1; Skip/finish is remembered so it doesn't come back by itself. */
(function () {
  var me = document.getElementById("tour-js");
  var markUrl = me && me.getAttribute("data-mark");
  function csrf() {
    var el = document.querySelector("[name=csrfmiddlewaretoken]");
    if (el) return el.value;
    var m = document.cookie.match(/csrftoken=([^;]+)/);
    return m ? m[1] : "";
  }
  function mark(what) {
    if (!markUrl) return;
    var body = new FormData(); body.append("what", what); body.append("csrfmiddlewaretoken", csrf());
    if (navigator.sendBeacon && navigator.sendBeacon(markUrl, body)) return;  // survives leaving the page
    fetch(markUrl, {method: "POST", body: body, credentials: "same-origin",
      headers: {"X-CSRFToken": csrf(), "X-Requested-With": "fetch"}});
  }
  var STEPS = [
    [".sidebar", "This is your menu. It shows every page your role can open, grouped by area."],
    ["#briefing", "Each morning your briefing lists what needs attention today, with a button for each."],
    ["a[aria-label=Notifications]", "The bell shows your notifications: messages, approvals, reminders."],
    ["#ai-fab", "Ask Omega anything, by typing or tapping the microphone, in any language. Omega can also do jobs for you, and you always press Confirm first."],
    [".omega-tips", "On many pages Omega suggests what it can do there. Tap a suggestion to try it."],
    ["#help-btn", "Help: everything Omega can do, ready-made prompts, and this tour again."],
    [".topbar-user", "Your profile: photo, password and two-step sign-in."]
  ];
  var i = 0, steps = [], box, ring;
  function visible(el) { return el && el.offsetParent !== null && el.getBoundingClientRect().width > 0; }
  function end(done) {
    if (box) box.remove();
    if (ring) ring.remove();
    box = ring = null;
    mark("tour_done");
    var w = document.getElementById("onboarding-welcome");
    if (w && done) w.remove();
  }
  function show() {
    if (i >= steps.length) { end(true); return; }
    var el = steps[i][0], r = el.getBoundingClientRect();
    el.scrollIntoView({block: "nearest", behavior: "smooth"});
    r = el.getBoundingClientRect();
    ring.style.cssText = "top:" + (r.top - 6) + "px;left:" + (r.left - 6) + "px;width:" + (r.width + 12) +
      "px;height:" + (r.height + 12) + "px";
    box.querySelector(".tour-text").textContent = steps[i][1];
    box.querySelector(".tour-count").textContent = (i + 1) + " of " + steps.length;
    box.querySelector(".tour-next").textContent = i === steps.length - 1 ? "Done" : "Next";
    var top = r.bottom + 12, left = Math.min(Math.max(8, r.left), window.innerWidth - 330);
    if (top + 170 > window.innerHeight) top = Math.max(8, r.top - 180);
    if (r.height > window.innerHeight * 0.6) { top = 80; left = Math.min(r.right + 12, window.innerWidth - 330); }
    box.style.top = top + "px"; box.style.left = left + "px";
    box.querySelector(".tour-next").focus();
  }
  function start() {
    steps = STEPS.map(function (s) { return [document.querySelector(s[0]), s[1]]; })
      .filter(function (s) { return visible(s[0]); });
    if (!steps.length) return;
    i = 0;
    ring = document.createElement("div"); ring.className = "tour-ring";
    box = document.createElement("div"); box.className = "tour-box"; box.setAttribute("role", "dialog");
    box.innerHTML = '<div class="tour-text"></div><div class="tour-actions"><span class="tour-count small muted"></span>' +
      '<button type="button" class="btn btn-sm tour-skip">Skip</button>' +
      '<button type="button" class="btn btn-sm btn-primary tour-next">Next</button></div>';
    document.body.appendChild(ring); document.body.appendChild(box);
    box.querySelector(".tour-skip").onclick = function () { end(false); };
    box.querySelector(".tour-next").onclick = function () { i += 1; show(); };
    document.addEventListener("keydown", function esc(e) {
      if (e.key === "Escape" && box) { end(false); document.removeEventListener("keydown", esc); }
    });
    show();
  }
  document.addEventListener("click", function (e) {
    var t = e.target.closest && e.target.closest("[data-tour-start]");
    if (t) { e.preventDefault(); start(); return; }
    var d = e.target.closest && e.target.closest("[data-onboarding-done]");
    if (d) mark("welcomed");
  });
  if (/[?&]tour=1\b/.test(location.search)) window.addEventListener("load", function () { setTimeout(start, 300); });
})();
