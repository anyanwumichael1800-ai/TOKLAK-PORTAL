/* Offline outbox for registers and score sheets.
 *
 * A form with data-offline-label is sent with fetch. If the network is down (or drops
 * while sending), the form is kept on this phone and sent automatically when the
 * connection returns. Only the form's own fields are kept (student ids, marks, scores),
 * tagged with the signed-in user so another account on a shared phone never sends them.
 * The server answers these requests with JSON ({ok, message}) instead of a redirect.
 */
(function () {
  "use strict";
  var KEY = "toklak-outbox-v1";
  var me = document.body ? document.body.dataset.user || "" : "";
  if (!me) return;

  function load() { try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { return []; } }
  function store(items) { try { localStorage.setItem(KEY, JSON.stringify(items)); } catch (e) { /* storage full or blocked */ } }
  function mine() { return load().filter(function (i) { return i.user === me; }); }
  function token() {
    var el = document.querySelector("input[name=csrfmiddlewaretoken]");
    return el ? el.value : "";
  }

  function bar() {
    var el = document.getElementById("outbox-bar");
    if (!el) {
      el = document.createElement("div");
      el.id = "outbox-bar";
      el.className = "outbox-bar";
      el.setAttribute("role", "status");
      document.body.appendChild(el);
    }
    return el;
  }
  function render() {
    var items = mine(), el = bar();
    if (!items.length) { el.hidden = true; el.innerHTML = ""; return; }
    el.hidden = false;
    var waiting = items.filter(function (i) { return !i.error; }), failed = items.filter(function (i) { return i.error; });
    var html = "";
    if (waiting.length) {
      html += "<div>📶 <strong>" + waiting.length + "</strong> saved on this phone: " +
        waiting.map(function (i) { return esc(i.label); }).join(", ") +
        ". " + (navigator.onLine ? "Sending…" : "They'll send by themselves when you're back online.") + "</div>";
    }
    failed.forEach(function (i) {
      html += "<div>⚠ <strong>" + esc(i.label) + "</strong> couldn't be sent: " + esc(i.error) +
        ' <button type="button" class="btn btn-sm" data-retry="' + i.id + '">Try again</button>' +
        ' <button type="button" class="btn btn-sm" data-drop="' + i.id + '">Discard</button></div>';
    });
    el.innerHTML = html;
  }
  function esc(s) { var d = document.createElement("div"); d.textContent = s || ""; return d.innerHTML; }

  function update(id, change) {
    store(load().map(function (i) { return i.id === id ? Object.assign(i, change) : i; }).filter(function (i) { return !i.done; }));
  }

  function send(url, fields) {
    var body = new URLSearchParams();
    fields.forEach(function (kv) { body.append(kv[0], kv[0] === "csrfmiddlewaretoken" ? (token() || kv[1]) : kv[1]); });
    return fetch(url, { method: "POST", body: body, credentials: "same-origin", redirect: "manual",
      headers: { "X-Toklak-Offline": "1", "Accept": "application/json" } });
  }

  var flushing = false;
  function flush() {
    if (flushing || !navigator.onLine) { render(); return; }
    var queue = mine().filter(function (i) { return !i.error; });
    if (!queue.length) { render(); return; }
    flushing = true;
    var next = function () {
      var item = queue.shift();
      if (!item) { flushing = false; render(); return; }
      send(item.url, item.fields).then(function (res) {
        if (res.status === 403) { update(item.id, { error: "please sign in again, then press Try again" }); return next(); }
        return res.json().then(function (data) {
          if (data && data.ok) { update(item.id, { done: true }); } else { update(item.id, { error: (data && data.message) || "the school's system refused it" }); }
          next();
        }, function () { update(item.id, { error: "unexpected reply from the server" }); next(); });
      }, function () { flushing = false; render(); /* still offline: keep everything */ });
    };
    next();
  }

  function queueForm(form, fields) {
    var items = load();
    var label = form.dataset.offlineLabel || "Form";
    // one pending copy per form: a newer save replaces an older unsent one
    items = items.filter(function (i) { return !(i.user === me && i.url === form.action && !i.error); });
    items.push({ id: String(Date.now()) + Math.random().toString(16).slice(2, 6), user: me, url: form.action,
      label: label, fields: fields, at: new Date().toISOString() });
    store(items);
    render();
  }

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("form[data-offline-label]")) return;
    if (form.dataset.offlineCheck && !window[form.dataset.offlineCheck](form)) { e.preventDefault(); return; }
    e.preventDefault();
    var fd = new FormData(form, e.submitter || undefined), fields = [];
    fd.forEach(function (v, k) { if (typeof v === "string") fields.push([k, v]); });
    var sb = e.submitter;  // older browsers leave the pressed button out of FormData
    if (sb && sb.name && !fields.some(function (kv) { return kv[0] === sb.name; })) fields.push([sb.name, sb.value]);
    if (!form.action) form.action = location.href;
    var btns = form.querySelectorAll("button");
    btns.forEach(function (b) { b.disabled = true; });
    var done = function () { btns.forEach(function (b) { b.disabled = false; }); };
    if (!navigator.onLine) { queueForm(form, fields); done(); return; }
    send(form.action, fields).then(function (res) {
      if (res.status === 403) { done(); alert("Your sign-in has expired. Please sign in again."); return; }
      return res.json().then(function (data) {
        if (data && data.ok) { location.href = data.next || location.href; } else { done(); location.reload(); }
      });
    }, function () { queueForm(form, fields); done(); });
  });

  document.addEventListener("click", function (e) {
    var t = e.target;
    if (t.dataset && t.dataset.drop) {
      if (confirm("Discard this? It was never sent.")) { store(load().filter(function (i) { return i.id !== t.dataset.drop; })); render(); }
    } else if (t.dataset && t.dataset.retry) { update(t.dataset.retry, { error: "" }); flush(); }
  });
  window.addEventListener("online", flush);
  window.addEventListener("offline", render);
  setInterval(function () { if (mine().some(function (i) { return !i.error; })) flush(); }, 30000);
  flush();
})();
