/* TOKLAK on-screen assistant.
 * Sends requests to /app/ai/api/ask/, then PLAYS the returned steps on the real
 * pages (navigates, points, types, picks) so the person watches the assistant
 * work. Nothing typed here is submitted: when the walk-through ends, a Confirm
 * card appears and only "Confirm" makes the server perform the action (with its
 * own permission checks). State survives page loads via sessionStorage. */
(function () {
  "use strict";
  var dock = document.getElementById("ai-dock");
  if (!dock) return;
  var $ = function (id) { return document.getElementById(id); };
  var KEY = "toklak-ai";
  var slow = !(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  var state = load();

  function load() {
    try { return JSON.parse(sessionStorage.getItem(KEY)) || {}; } catch (e) { return {}; }
  }
  function save() {
    try { sessionStorage.setItem(KEY, JSON.stringify(state)); } catch (e) { /* storage may be blocked */ }
  }
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, slow ? ms : Math.min(ms, 60)); }); }

  // ---------------------------------------------------------------- chat panel
  function log(role, text) {
    state.log = (state.log || []).concat([{ role: role, text: text }]).slice(-40);
    save();
    render(role, text);
  }
  function render(role, text) {
    var p = document.createElement("div");
    p.className = "ai-msg ai-" + role;
    p.textContent = text;
    $("ai-log").appendChild(p);
    $("ai-log").scrollTop = $("ai-log").scrollHeight;
  }
  function open(show) {
    $("ai-panel").hidden = !show;
    $("ai-fab").hidden = show;
    state.open = show; save();
    if (show) $("ai-text").focus();
  }
  (state.log || []).forEach(function (m) { render(m.role, m.text); });
  if (state.open) open(true);
  $("ai-fab").onclick = function () { open(true); };
  if ($("ai-file")) $("ai-file").onchange = function () { $("ai-form").classList.toggle("has-file", !!this.files[0]); };
  $("ai-close").onclick = function () { open(false); };
  $("ai-new").onclick = function () {
    state = { open: true }; save(); $("ai-log").innerHTML = ""; render("assistant", "New chat. What should I do?");
  };

  function post(url, data) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": dock.dataset.csrf },
      body: JSON.stringify(data)
    }).then(function (r) { return r.json(); });
  }

  $("ai-form").onsubmit = function (e) {
    e.preventDefault();
    var text = $("ai-text").value.trim();
    var file = $("ai-file") && $("ai-file").files[0];
    if ((!text && !file) || state.busy) return;
    $("ai-text").value = "";
    log("user", (file ? "📎 " + file.name + (text ? "\n" : "") : "") + text);
    state.busy = true; save();
    var thinking = document.createElement("div");
    thinking.className = "ai-msg ai-assistant ai-thinking"; thinking.textContent = "Working…";
    $("ai-log").appendChild(thinking);
    var request;
    if (file) {
      var fd = new FormData();
      fd.append("text", text); fd.append("document", file);
      if (state.conv) fd.append("conversation", state.conv);
      $("ai-file").value = ""; $("ai-form").classList.remove("has-file");
      request = fetch(dock.dataset.ask, { method: "POST", credentials: "same-origin",
        headers: { "X-CSRFToken": dock.dataset.csrf }, body: fd }).then(function (r) { return r.json(); });
    } else {
      request = post(dock.dataset.ask, { text: text, conversation: state.conv });
    }
    request.then(function (res) {
      thinking.remove();
      state.busy = false;
      if (res.conversation) state.conv = res.conversation;
      if (res.error) { log("assistant", "⚠ " + res.error); return; }
      log("assistant", res.reply || "");
      state.queue = (res.actions || []).map(function (a) { return { id: a.id, summary: a.summary, steps: a.steps || [], i: 0 }; });
      save();
      if (res.navigate && res.navigate.charAt(0) === "/" && res.navigate.charAt(1) !== "/") {
        sayText("Opening…");
        setTimeout(function () { location.href = res.navigate; }, slow ? 600 : 50);
        return;
      }
      next();
    }).catch(function () { thinking.remove(); state.busy = false; save(); log("assistant", "⚠ Couldn't reach the server."); });
  };

  // ---------------------------------------------------------------- the walk-through
  var cursor = $("ai-cursor");
  function sayText(t) {
    if (!t) return;
    $("ai-say").textContent = t;
    cursor.hidden = false;
  }
  function find(sel) {
    if (!sel) return null;
    var parts = sel.split(",");
    for (var k = 0; k < parts.length; k++) {
      try {
        var el = document.querySelector(parts[k].trim());
        if (el && el.offsetParent !== null) return el;
      } catch (e) { /* unsupported selector: skip */ }
    }
    return null;
  }
  function moveTo(el) {
    el.scrollIntoView({ block: "center", behavior: slow ? "smooth" : "auto" });
    return sleep(350).then(function () {
      var r = el.getBoundingClientRect();
      cursor.hidden = false;
      cursor.style.transform = "translate(" + Math.round(r.left + Math.min(r.width / 2, 40)) + "px," + Math.round(r.top + r.height / 2) + "px)";
      el.classList.add("ai-highlight");
      return sleep(550).then(function () { setTimeout(function () { el.classList.remove("ai-highlight"); }, 1200); });
    });
  }
  function typeInto(el, text) {
    el.focus();
    el.value = "";
    var chars = String(text), n = chars.length, per = Math.max(8, Math.min(35, 1200 / Math.max(n, 1))), i = 0;
    return new Promise(function (done) {
      (function tick() {
        if (i >= n || !slow) { el.value = chars; el.dispatchEvent(new Event("input", { bubbles: true })); done(); return; }
        el.value += chars[i++];
        el.dispatchEvent(new Event("input", { bubbles: true }));
        setTimeout(tick, per);
      })();
    });
  }
  function choose(sel, value) {
    var el = find(sel);
    if (el && el.tagName === "SELECT") { el.value = value; el.dispatchEvent(new Event("change", { bubbles: true })); return el; }
    var name = (sel.match(/\[name=['"]?([^'"\]]+)/) || [])[1];
    var radio = name && document.querySelector("input[name='" + name + "'][value='" + value + "']");
    if (radio) { radio.checked = true; radio.dispatchEvent(new Event("change", { bubbles: true })); return radio; }
    return el;
  }
  function samePage(url) {
    var u = new URL(url, location.origin);
    return u.pathname === location.pathname && (u.search === location.search || !u.search);
  }

  function run(job) {
    var steps = job.steps;
    var chain = Promise.resolve();
    function step(s) {
      if (state.stopped) return Promise.reject("stopped");
      if (s.say) sayText(s.say);
      if (s.op === "go") {
        if (!samePage(s.url)) {
          job.i += 1; save();
          return sleep(500).then(function () { location.href = s.url; return Promise.reject("navigating"); });
        }
        return sleep(300);
      }
      if (s.op === "say") { sayText(s.text); return sleep(s.text ? 700 : 0); }
      var el = s.op === "select" ? choose(s.sel, s.value) : find(s.sel);
      if (!el) return sleep(50);
      return moveTo(el).then(function () {
        if (s.op === "type" && "value" in el) return typeInto(el, s.text);
        if (s.op === "check" && el.type === "checkbox") { el.checked = true; }
        return sleep(150);
      });
    }
    for (var k = job.i; k < steps.length; k++) {
      (function (idx) {
        chain = chain.then(function () { job.i = idx; save(); return step(steps[idx]); });
      })(k);
    }
    return chain.then(function () { job.i = steps.length; save(); });
  }

  function next() {
    var job = (state.queue || [])[0];
    if (!job) { cursor.hidden = true; return; }
    open(false);
    state.stopped = false; save();
    run(job).then(function () { confirmCard(job); }, function (why) {
      if (why === "navigating") return;
      cursor.hidden = true;
      if (why === "stopped") { log("assistant", "Stopped. Nothing was changed."); }
    });
  }

  function confirmCard(job) {
    sayText("Waiting for your OK");
    $("ai-confirm-text").textContent = job.summary;
    $("ai-confirm").hidden = false;
    $("ai-yes").focus();
  }
  function finish(decision) {
    var job = state.queue[0];
    $("ai-confirm").hidden = true;
    cursor.hidden = true;
    $("ai-yes").disabled = $("ai-no").disabled = true;
    post(dock.dataset.action.replace(/0\/$/, job.id + "/"), { decision: decision }).then(function (res) {
      $("ai-yes").disabled = $("ai-no").disabled = false;
      state.queue.shift(); save();
      log("assistant", res.ok ? "✓ " + (res.message || "Done.") : "⚠ " + (res.error || "That didn't work."));
      open(true);
      if (res.ok && res.url && decision === "confirm" && !state.queue.length) { location.href = res.url; return; }
      next();
    }).catch(function () { $("ai-yes").disabled = $("ai-no").disabled = false; log("assistant", "⚠ Couldn't reach the server."); });
  }
  $("ai-yes").onclick = function () { finish("confirm"); };
  $("ai-no").onclick = function () { finish("reject"); };
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && state.queue && state.queue.length) { state.stopped = true; save(); }
  });

  // Resume a walk-through after a page load.
  if (state.queue && state.queue.length) {
    var job = state.queue[0];
    if (job.i >= job.steps.length) confirmCard(job); else next();
  }
})();
