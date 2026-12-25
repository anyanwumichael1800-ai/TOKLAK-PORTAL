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
    return p;
  }
  // A short-lived Undo button under a message (the server decides whether it may still be undone).
  function undoButton(msgEl, actionId) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "btn btn-sm ai-undo"; b.textContent = "↶ Undo";
    b.onclick = function () {
      b.disabled = true;
      post(dock.dataset.action.replace(/0\/$/, actionId + "/undo/"), {}).then(function (res) {
        b.remove();
        log("assistant", res.ok ? "↶ " + res.message : "⚠ " + (res.error || "That couldn't be undone."));
      }, function () { b.disabled = false; });
    };
    msgEl.appendChild(document.createElement("br"));
    msgEl.appendChild(b);
    setTimeout(function () { b.remove(); }, 10 * 60 * 1000);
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
  // Any button with data-omega-prompt (welcome card, page tips, help page) opens Omega with that prompt ready.
  document.addEventListener("click", function (e) {
    var t = e.target.closest && e.target.closest("[data-omega-prompt]");
    if (!t) return;
    e.preventDefault();
    var p = t.getAttribute("data-omega-prompt") || t.textContent.trim();
    open(true);
    var box = $("ai-text");
    box.value = p; box.focus();
    var at = p.indexOf("…");
    if (at >= 0 && box.setSelectionRange) box.setSelectionRange(at, at + 1);
    else if (box.setSelectionRange) box.setSelectionRange(p.length, p.length);
  });
  function purposes(show, name) {
    var box = $("ai-purposes");
    if (!box) return;
    box.hidden = !show;
    if (show && $("ai-purposes-title") && name) $("ai-purposes-title").textContent = "📎 " + name + ": what should Omega do with it?";
  }
  if ($("ai-file")) $("ai-file").onchange = function () {
    var fs = this.files, zipped = fs[0] && (/\.zip$/i.test(fs[0].name) || /zip/.test(fs[0].type));
    if (zipped || fs.length > 1) {  // a pile of forms: the Batch forms page reads up to 200 and registers them together
      this.value = "";
      log("assistant", (zipped ? "📦 A zip of forms" : "📎 " + fs.length + " photos") + ": I'll open Batch forms, which reads up to 200 forms and registers them with one Confirm. Choose " + (zipped ? "the zip" : "the photos") + " there, then tap Upload and read.");
      if (dock.dataset.batch) setTimeout(function () { location.href = dock.dataset.batch + "?from=omega"; }, 1800);
      return;
    }
    $("ai-form").classList.toggle("has-file", !!this.files[0]);
    purposes(!!this.files[0], this.files[0] && this.files[0].name);
  };
  document.querySelectorAll(".ai-purpose").forEach(function (b) {
    b.onclick = function () {
      var t = $("ai-text"), p = b.getAttribute("data-prompt");
      t.value = p; t.focus();
      var i = p.indexOf("…");  // put the cursor on the first blank to fill in
      if (i >= 0 && t.setSelectionRange) t.setSelectionRange(i, i + 1);
    };
  });
  $("ai-close").onclick = function () { open(false); };
  $("ai-new").onclick = function () {
    state = { open: true }; save(); $("ai-log").innerHTML = ""; render("assistant", "New chat. What should I do?");
  };

  // Earlier chats, inside the Omega window: tap one to open it and carry on where you left off.
  function openChat(id) {
    $("ai-log").innerHTML = "";
    render("assistant", "Opening the chat…");
    fetch(dock.dataset.history.replace(/0\/$/, id + "/"), { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        state = { open: true, conv: id, log: [], queue: [] };
        $("ai-log").innerHTML = "";
        (res.messages || []).forEach(function (m) {
          state.log.push({ role: m.role, text: m.content });
          render(m.role, m.content);
        });
        if (!(res.messages || []).length) render("assistant", "This chat is empty. What should I do?");
        state.queue = (res.pending || []).map(function (a) { return { id: a.id, summary: a.summary, steps: a.steps || [], i: 0 }; });
        save();
        $("ai-text").focus();
        if (state.queue.length) resume();
      }, function () { render("assistant", "⚠ Couldn't open that chat. Check your connection and try again."); });
  }
  if ($("ai-chats")) $("ai-chats").onclick = function () {
    $("ai-log").innerHTML = "";
    render("assistant", "Loading your chats…");
    fetch(dock.dataset.chats, { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        var box = $("ai-log");
        box.innerHTML = "";
        var head = document.createElement("div");
        head.className = "ai-chat-head";
        head.innerHTML = "<strong>Your chats</strong>";
        var back = document.createElement("button");
        back.type = "button"; back.className = "btn btn-sm"; back.textContent = "← Back";
        back.onclick = function () { box.innerHTML = ""; (state.log || []).forEach(function (m) { render(m.role, m.text); }); };
        var fresh = document.createElement("button");
        fresh.type = "button"; fresh.className = "btn btn-sm btn-primary"; fresh.textContent = "＋ New chat";
        fresh.onclick = function () { $("ai-new").onclick(); };
        head.appendChild(back); head.appendChild(fresh);
        box.appendChild(head);
        if (!(res.chats || []).length) { render("assistant", "No earlier chats yet."); return; }
        (res.chats || []).forEach(function (c) {
          var b = document.createElement("button");
          b.type = "button";
          b.className = "ai-chat-item" + (c.id === state.conv ? " is-current" : "");
          var t = document.createElement("span"); t.className = "ai-chat-title"; t.textContent = c.title;
          var w = document.createElement("span"); w.className = "small muted"; w.textContent = c.when + " ago";
          b.appendChild(t); b.appendChild(w);
          b.onclick = function () { openChat(c.id); };
          box.appendChild(b);
        });
      }, function () { render("assistant", "⚠ Couldn't load your chats. Check your connection and try again."); });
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
    V.talk = false;  // typing ends a spoken conversation
    $("ai-text").value = "";
    log("user", (file ? "📎 " + file.name + (text ? "\n" : "") : "") + text);
    var request;
    if (file) {
      var fd = new FormData();
      fd.append("text", text); fd.append("document", file);
      if (state.conv) fd.append("conversation", state.conv);
      $("ai-file").value = ""; $("ai-form").classList.remove("has-file"); purposes(false);
      request = postForm(fd);
    } else {
      request = post(dock.dataset.ask, { text: text, conversation: state.conv });
    }
    ask(request, false, null);
  };
  $("ai-text").addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("ai-form").requestSubmit ? $("ai-form").requestSubmit() : $("ai-form").onsubmit(e); }
  });
  function postForm(fd) {
    return fetch(dock.dataset.ask, { method: "POST", credentials: "same-origin",
      headers: { "X-CSRFToken": dock.dataset.csrf }, body: fd }).then(function (r) { return r.json(); });
  }

  function ask(request, spoken, placeholder) {
    state.busy = true; save();
    var thinking = document.createElement("div");
    thinking.className = "ai-msg ai-assistant ai-thinking"; thinking.textContent = spoken ? "Listening to you…" : "Working…";
    $("ai-log").appendChild(thinking);
    var slowNote = setTimeout(function () { thinking.textContent = "Still working… big jobs can take up to a minute."; }, 20000);
    var gaveUp = new Promise(function (_, reject) {
      setTimeout(function () { reject(new Error("timeout")); }, 130000);  // the server stops at 120 s
    });
    Promise.race([request, gaveUp]).then(function (res) {
      clearTimeout(slowNote);
      thinking.remove();
      state.busy = false;
      if (placeholder) { placeholder.remove(); if (res.heard) log("user", "🎤 " + res.heard); }
      if (res.conversation) state.conv = res.conversation;
      if (res.error) { log("assistant", "⚠ " + res.error); V.talk = false; save(); return; }
      log("assistant", res.reply || "");
      (res.actions || []).forEach(function (a) {
        if (a.status === "executed") {  // a trusted routine task Omega did straight away
          state.log = (state.log || []).concat([{ role: "assistant", text: "✓ Done automatically: " + a.summary.split("\n")[0] }]);
          var el = render("assistant", "✓ Done automatically: " + a.summary.split("\n")[0] + (a.message ? "\n" + a.message : ""));
          if (a.undo) undoButton(el, a.id);
        }
      });
      state.queue = (res.actions || []).filter(function (a) { return a.status === "proposed"; })
        .map(function (a) { return { id: a.id, summary: a.summary, steps: a.steps || [], i: 0 }; });
      save();
      var nav = res.navigate && res.navigate.charAt(0) === "/" && res.navigate.charAt(1) !== "/";
      function after() {
        if (nav) { location.href = res.navigate; return; }
        next();
        // Keep the conversation going: listen again after Omega has spoken.
        if (spoken && V.talk && !(state.queue && state.queue.length)) listen();
      }
      if (nav) sayText("Opening…");
      if (spoken && V.on) { speak(res.message, res.reply).then(after); }
      else if (nav) { setTimeout(after, slow ? 600 : 50); }
      else after();
    }).catch(function (err) {
      clearTimeout(slowNote);
      thinking.remove(); if (placeholder) placeholder.remove();
      state.busy = false; V.talk = false; save();
      log("assistant", err && err.message === "timeout"
        ? "⚠ That took too long and stopped. Nothing waits for you to confirm, so nothing was changed. Please ask again; if it keeps happening, ask for a smaller part at a time."
        : "⚠ Couldn't reach the server. Check your internet and try again.");
    });
  }

  // ---------------------------------------------------------------- voice: talk to Omega, Omega talks back
  var VOICE_KEY = "toklak-omega-voice-on";
  var SILENT = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";
  var V = { on: true, listening: false, talk: false, rec: null, ctx: null, timer: null, doneSpeak: null };
  try { V.on = localStorage.getItem(VOICE_KEY) !== "off"; } catch (e) { /* storage may be blocked */ }
  var player = new Audio();
  var mic = $("ai-mic");
  function vstatus(t) { $("ai-voice-status").textContent = t || ""; }
  function showMute() { $("ai-mute").textContent = V.on ? "🔊" : "🔇"; $("ai-mute").setAttribute("aria-pressed", V.on ? "false" : "true"); }
  showMute();
  $("ai-mute").onclick = function () {
    V.on = !V.on; showMute();
    try { localStorage.setItem(VOICE_KEY, V.on ? "on" : "off"); } catch (e) { /* ignore */ }
    if (!V.on) stopSpeaking();
  };
  if (!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder)) mic.hidden = true;

  function stopSpeaking() {
    try { player.pause(); } catch (e) { /* ignore */ }
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    mic.classList.remove("speaking"); vstatus("");
    if (V.doneSpeak) { var d = V.doneSpeak; V.doneSpeak = null; d(); }
  }
  function browserSay(text) {
    if (!window.speechSynthesis || !text) return Promise.resolve();
    return new Promise(function (done) {
      V.doneSpeak = done;
      var u = new SpeechSynthesisUtterance(String(text).replace(/[*_#`>|]/g, ""));
      u.onend = u.onerror = function () { V.doneSpeak = null; done(); };
      window.speechSynthesis.speak(u);
    });
  }
  function speak(msgId, text) {
    if (!V.on || !msgId) return Promise.resolve();
    mic.classList.add("speaking"); vstatus("🔊 Omega is speaking… tap 🎤 to interrupt");
    return fetch(dock.dataset.speak.replace(/0\/$/, msgId + "/"), {
      method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": dock.dataset.csrf }
    }).then(function (r) {
      if (!r.ok) throw new Error("no audio");
      return r.blob();
    }).then(function (blob) {
      return new Promise(function (done) {
        V.doneSpeak = done;
        player.onended = player.onerror = function () { V.doneSpeak = null; done(); };
        player.src = URL.createObjectURL(blob);
        var p = player.play();
        if (p && p.catch) p.catch(function () { V.doneSpeak = null; done(); });
      });
    }).catch(function () { return browserSay(text); }).then(function () { mic.classList.remove("speaking"); vstatus(""); });
  }

  function listen() {
    if (state.busy || V.listening) return;
    stopSpeaking();
    try { player.src = SILENT; var p = player.play(); if (p && p.catch) p.catch(function () {}); } catch (e) { /* unlocks audio on phones */ }
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
      .then(function (stream) {
        var type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"].filter(function (t) {
          return MediaRecorder.isTypeSupported(t); })[0];
        var rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined), chunks = [];
        V.rec = rec; V.listening = true; V.heard = false; V.cancel = false; V.began = Date.now();
        mic.classList.add("listening"); vstatus("● Listening… speak now");
        rec.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
        rec.onstop = function () {
          stream.getTracks().forEach(function (t) { t.stop(); });
          clearInterval(V.timer);
          if (V.src) { try { V.src.disconnect(); } catch (e) { /* ignore */ } V.src = null; }
          V.listening = false; mic.classList.remove("listening");
          if (V.cancel || !V.heard) {
            vstatus(V.cancel ? "" : (V.talk ? "Conversation paused. Tap 🎤 to talk again." : "I didn't hear anything. Tap 🎤 to talk."));
            V.talk = false; return;
          }
          vstatus("");
          sendVoice(new Blob(chunks, { type: (rec.mimeType || "audio/webm").split(";")[0] }), (Date.now() - V.began) / 1000);
        };
        rec.start(250);
        try {  // stop by itself when you pause
          var ctx = audioCtx();
          if (!ctx) throw new Error("no audio context");
          if (ctx.state === "suspended" && ctx.resume) ctx.resume();
          var an = ctx.createAnalyser(); an.fftSize = 1024;
          V.src = ctx.createMediaStreamSource(stream);
          V.src.connect(an);
          var buf = new Uint8Array(an.fftSize), last = Date.now();
          V.timer = setInterval(function () {
            an.getByteTimeDomainData(buf);
            var sum = 0;
            for (var i = 0; i < buf.length; i++) { var v = (buf[i] - 128) / 128; sum += v * v; }
            var now = Date.now();
            if (Math.sqrt(sum / buf.length) > 0.03) { V.heard = true; last = now; vstatus("● Listening… (I'll answer when you pause)"); }
            if ((V.heard && now - last > 1500) || (!V.heard && now - V.began > 8000) || now - V.began > 90000) stopListening();
          }, 100);
        } catch (e) { V.heard = true; vstatus("● Listening… tap 🎤 when you finish"); }
      }).catch(function () { vstatus("Please allow the microphone to talk to Omega."); V.talk = false; });
  }
  // One audio context for the whole visit, created by a tap (browsers keep it paused otherwise).
  function audioCtx() {
    if (!V.ctx) {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      try { V.ctx = new AC(); } catch (e) { return null; }
    }
    return V.ctx;
  }
  function stopListening(cancel) { V.cancel = !!cancel; if (V.rec && V.rec.state !== "inactive") V.rec.stop(); }
  function sendVoice(blob, secs) {
    var fd = new FormData();
    fd.append("audio", blob, "voice." + (blob.type.indexOf("mp4") >= 0 ? "m4a" : blob.type.indexOf("ogg") >= 0 ? "ogg" : "webm"));
    fd.append("seconds", String(Math.round(secs)));
    if (state.conv) fd.append("conversation", state.conv);
    var ph = document.createElement("div");
    ph.className = "ai-msg ai-user"; ph.textContent = "🎤 …";
    $("ai-log").appendChild(ph); $("ai-log").scrollTop = $("ai-log").scrollHeight;
    ask(postForm(fd), true, ph);
  }
  mic.onclick = function () {
    var ctx = audioCtx();
    if (ctx && ctx.state === "suspended" && ctx.resume) ctx.resume();
    if (V.listening) {                                      // done talking: send it now
      if (Date.now() - V.began > 800) V.heard = true;
      stopListening(); return;
    }
    if (mic.classList.contains("speaking")) stopSpeaking();  // interrupt Omega
    V.talk = true; listen();
  };

  // ---------------------------------------------------------------- the walk-through
  var cursor = $("ai-cursor");
  function sayText(t) {
    if (!t) return;
    $("ai-say").textContent = t;
    cursor.hidden = false;
  }
  function find(sel, formIndex) {
    if (!sel) return null;
    var root = document;
    if (formIndex !== undefined && formIndex !== null) root = document.querySelectorAll("form")[formIndex] || document;
    var parts = sel.split(",");
    for (var k = 0; k < parts.length; k++) {
      try {
        var el = root.querySelector(parts[k].trim());
        if (el) {  // open a folded section (<details>) so the field can be seen and filled
          var d = el.closest && el.closest("details");
          if (d && !d.open) d.open = true;
        }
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
  function choose(sel, value, formIndex) {
    var el = find(sel, formIndex);
    if (el && el.tagName === "SELECT") { el.value = value; el.dispatchEvent(new Event("change", { bubbles: true })); return el; }
    var name = (sel.match(/\[name=['"]?([^'"\]]+)/) || [])[1];
    var scope = (formIndex !== undefined && formIndex !== null && document.querySelectorAll("form")[formIndex]) || document;
    var radio = name && scope.querySelector("input[name='" + name + "'][value='" + value + "']");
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
      var el = s.op === "select" ? choose(s.sel, s.value, s.form) : find(s.sel, s.form);
      if (!el) return sleep(50);
      return moveTo(el).then(function () {
        if (s.op === "type" && "value" in el) return typeInto(el, s.text);
        if (s.op === "check" && el.type === "checkbox") { el.checked = s.on === undefined ? true : !!s.on; }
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
      state.queue.shift();
      (res.pending || []).slice().reverse().forEach(function (a) {  // next steps of a plan that paused
        state.queue.unshift({ id: a.id, summary: a.summary, steps: a.steps || [], i: 0 });
      });
      save();
      log("assistant", res.ok ? "✓ " + (res.message || "Done.") : "⚠ " + (res.error || "That didn't work."));
      if (res.ok && res.undo) undoButton($("ai-log").lastChild, res.id);
      open(true);
      if (res.ok && res.url && decision === "confirm" && !state.queue.length && !res.undo) { location.href = res.url; return; }
      next();
    }).catch(function () { $("ai-yes").disabled = $("ai-no").disabled = false; log("assistant", "⚠ Couldn't reach the server."); });
  }
  $("ai-yes").onclick = function () { finish("confirm"); };
  $("ai-no").onclick = function () { finish("reject"); };
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && state.queue && state.queue.length) { state.stopped = true; save(); }
  });

  // Resume a walk-through after a page load, but only for suggestions that are still waiting on the server
  // (anything already confirmed, cancelled or replaced by a newer request is dropped).
  function resume() {
    if (!(state.queue && state.queue.length)) return;
    var job = state.queue[0];
    if (job.i >= job.steps.length) confirmCard(job); else next();
  }
  if (state.queue && state.queue.length && state.conv && dock.dataset.history) {
    fetch(dock.dataset.history.replace(/0\/$/, state.conv + "/"), {credentials: "same-origin"})
      .then(function (r) { return r.json(); })
      .then(function (res) {
        var live = {};
        (res.pending || []).forEach(function (a) { live[a.id] = true; });
        state.queue = state.queue.filter(function (j) { return live[j.id]; });
        save(); resume();
      }, function () { resume(); });
  } else {
    resume();
  }
})();
