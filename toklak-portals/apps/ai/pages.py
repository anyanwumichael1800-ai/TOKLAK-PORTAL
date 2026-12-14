"""Omega can read and use ANY page of the app, as the signed-in member.

* catalogue(m): every argument-free page in the project (built from the URL
  configuration and the navigation registry at runtime), so a page added to the
  app tomorrow is known to Omega without any code change.
* read(m, page): renders the page exactly as this member would see it (same view,
  same permission decorators, same plan checks) and lists its forms.
* submit(m, ...): after the member presses Confirm, posts the chosen form through
  the page's own view, so the app's validation, permission checks and audit log
  apply exactly as if the member had pressed the button themselves.

Pages and forms about passwords, two-step sign-in, recovery codes, e-mail
changes, signing out, subscription payments, the platform console or deleting /
handing over the school are never readable or submittable by Omega.
"""
import contextvars
import difflib
import re
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import RequestFactory
from django.urls import NoReverseMatch, Resolver404, get_resolver, resolve, reverse

from .tools import ToolError

# The live request of the person talking to Omega (set by the views while Omega works).
current_request = contextvars.ContextVar("omega_current_request", default=None)

ALLOWED_PREFIXES = ("/app/", "/accounts/")
BLOCKED = re.compile(
    r"password|passwd|two.?factor|twofactor|2fa|otp|recovery|email|logout|log_out|signout|login|signup|"
    r"register_school|checkout|paystack|subscribe|billing:|platform|delete_school|school_delete|close_school|"
    r"transfer_head|head_transfer|transfer_owner|impersonat|verify_needed|no_school|switch|^ai:|:ai:|voice|join", re.I)
# Clocking in/out and the gate kiosk need the person physically at the gate: Omega never reads the live
# gate code or clocks anyone (opening those pages for the user is still fine).
BLOCKED_PATHS = ("/app/billing/", "/app/ai/", "/platform/", "/app/clocking/gate/", "/app/clocking/me/")


class PageError(ToolError):
    pass


# ------------------------------------------------------------------ catalogue

def _walk(resolver, prefix="", ns=""):
    for p in resolver.url_patterns:
        if hasattr(p, "url_patterns"):  # include()
            sub_ns = ns
            if getattr(p, "namespace", None):
                sub_ns = f"{ns}:{p.namespace}" if ns else p.namespace
            yield from _walk(p, prefix + str(p.pattern), sub_ns)
        elif getattr(p, "name", None):
            yield (f"{ns}:{p.name}" if ns else p.name), prefix + str(p.pattern)


def _label(url_name):
    base = url_name.split(":")
    words = " ".join(w for w in base if w not in ("home",)) or base[0]
    return words.replace("_", " ").replace(":", " ").strip().capitalize()


def catalogue(m=None):
    """[{name, path, label}] of every argument-free app page this member may open."""
    out, seen = [], set()
    labels = {}
    try:
        from apps.navigation.registry import MODULES
        labels = {mod.url_name: str(mod.name) for mod in MODULES if mod.url_name}
    except Exception:  # noqa: BLE001 - registry is optional for the catalogue
        pass
    try:
        from .navigate import PAGES
        for url_name, label, needs in PAGES.values():
            if not needs and url_name not in labels:
                labels[url_name] = label
    except Exception:  # noqa: BLE001
        pass
    for name, route in _walk(get_resolver()):
        if "<" in route or name in seen:
            continue
        try:
            path = reverse(name)
        except NoReverseMatch:
            continue
        if not path.startswith(ALLOWED_PREFIXES) or blocked(name, path) or "/api/" in path:
            continue
        if path.endswith((".pdf/", ".csv/", "/export/")):
            continue
        seen.add(name)
        out.append({"name": name, "path": path, "label": labels.get(name) or _label(name)})
    if m is not None:
        try:
            from apps.billing.services import entitled, module_for_path
            out = [p for p in out if not module_for_path(p["path"]) or entitled(m.school, module_for_path(p["path"]))]
        except Exception:  # noqa: BLE001
            pass
    return out


def blocked(name, path):
    return bool(BLOCKED.search(name or "")) or bool(BLOCKED.search(path.replace("/", " "))) \
        or path.startswith(BLOCKED_PATHS)


def find_pages(m, text, limit=8):
    """Best catalogue matches for free text (fuzzy, by label, URL name and path words)."""
    t = str(text or "").strip().lower().replace("-", " ").replace("_", " ")
    if not t:
        return []
    words = [w for w in re.split(r"\W+", t) if w]
    scored = []
    for p in catalogue(m):
        hay = f"{p['label']} {p['name']} {p['path']}".lower().replace("_", " ").replace(":", " ").replace("/", " ")
        score = sum(2 for w in words if w in hay)
        score += difflib.SequenceMatcher(None, t, p["label"].lower()).ratio() * 2
        if t in hay:
            score += 3
        if score >= 1.5:
            scored.append((score, p))
    scored.sort(key=lambda x: -x[0])
    return [p for _, p in scored[:limit]]


def to_path(m, page):
    """Accept a path (/app/...), a URL name (academics:setup) or free text; return a safe path."""
    page = str(page or "").strip()
    if not page:
        raise PageError("Say which page.")
    if "://" in page or page.startswith("//"):
        raise PageError("Omega can only use pages inside the school app.")
    if page.startswith("/"):
        path = page
    elif ":" in page and " " not in page:
        try:
            path = reverse(page)
        except NoReverseMatch:
            path = ""
        if not path:
            hits = find_pages(m, page.split(":")[-1], 1)
            if not hits:
                raise PageError("Unknown page.")
            path = hits[0]["path"]
    else:
        hits = find_pages(m, page, 1)
        if not hits:
            raise PageError("I couldn't find a page like that. Try app_guide to look it up.")
        path = hits[0]["path"]
    return check_path(path)


def check_path(path):
    parts = urlsplit(path)
    p = parts.path
    if parts.netloc or not p.startswith(ALLOWED_PREFIXES) or ".." in p:
        raise PageError("Omega can only use pages inside the school app.")
    try:
        match = resolve(p)
    except Resolver404 as exc:
        raise PageError("That page doesn't exist.") from exc
    if blocked(match.view_name, p):
        raise PageError("For your security Omega can't use that page (passwords, sign-in, e-mail, payments for "
                        "the subscription, the platform console or deleting the school). Please do it yourself.")
    return p + (f"?{parts.query}" if parts.query else "")


# ------------------------------------------------------------------ running a page as the member

def _request(m, method, path, data=None):
    live = current_request.get()
    rf = RequestFactory()
    meta = {}
    if live is not None:
        for k in ("REMOTE_ADDR", "HTTP_USER_AGENT", "HTTP_HOST", "SERVER_NAME", "SERVER_PORT", "wsgi.url_scheme"):
            if k in live.META:
                meta[k] = live.META[k]
    if method == "GET":
        req = rf.get(path, **meta)
    else:
        req = rf.post(path, data=data or {}, **meta)
    req.user = m.user
    req.school = m.school
    req.membership = m
    req.school_suspended = False
    if live is not None and hasattr(live, "session"):
        req.session = live.session
    else:
        from importlib import import_module

        from django.conf import settings
        req.session = import_module(settings.SESSION_ENGINE).SessionStore()
    if live is not None and hasattr(live, "_messages"):
        req._messages = live._messages
    else:
        from django.contrib.messages.storage.fallback import FallbackStorage
        req._messages = FallbackStorage(req)
    req._dont_enforce_csrf_checks = True
    req.LANGUAGE_CODE = getattr(live, "LANGUAGE_CODE", "en") if live is not None else "en"
    return req


def _call(m, method, path, data=None):
    p = urlsplit(path).path
    try:
        match = resolve(p)
    except Resolver404 as exc:
        raise PageError("That page doesn't exist.") from exc
    try:
        from apps.billing.services import entitled, module_for_path
        mod = module_for_path(p)
        if mod and not entitled(m.school, mod):
            raise PageError("That part of the app isn't included in the school's plan.")
    except ImportError:
        pass
    req = _request(m, method, path, data)
    try:
        resp = match.func(req, *match.args, **match.kwargs)
    except PermissionDenied as exc:
        raise PageError("You don't have permission to open that page.") from exc
    except Http404 as exc:
        raise PageError("That page or record wasn't found.") from exc
    if hasattr(resp, "render") and not getattr(resp, "is_rendered", True):
        resp.render()
    return req, resp


def _get_html(m, path):
    path = check_path(path)
    for _ in range(3):
        _, resp = _call(m, "GET", path)
        if resp.status_code in (301, 302) and resp.get("Location", "").startswith("/"):
            path = check_path(resp["Location"])
            continue
        break
    if resp.status_code == 403:
        raise PageError("You don't have permission to open that page.")
    if resp.status_code != 200 or "text/html" not in resp.get("Content-Type", "text/html"):
        raise PageError("That page can't be read.")
    return path, resp.content.decode("utf-8", "replace")


# ------------------------------------------------------------------ HTML → forms

class _Parser(HTMLParser):
    SKIP_TYPES = ("submit", "button", "image", "reset")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms, self.form, self.heading, self.headings, self.links = [], None, "", [], []
        self._text_target, self._buf = None, []
        self._labels, self._label_for, self._select, self._option, self._textarea, self._button = {}, None, None, None, None, None
        self._in_title = False
        self.title = ""

    def handle_starttag(self, tag, a):
        a = {k: (v if v is not None else "") for k, v in a}
        if tag in ("h1", "h2", "h3", "h4", "summary", "legend"):
            self._text_target, self._buf = "heading", []
        elif tag == "title":
            self._in_title = True
        elif tag == "label":
            self._label_for, self._buf_label = a.get("for", ""), []
        elif tag == "a" and a.get("href", "").startswith(("/app/", "/accounts/")) and len(self.links) < 60:
            self._link = {"href": a["href"], "text": ""}
            self.links.append(self._link)
        if tag == "form":
            self.form = {"index": len(self.forms), "id": a.get("id", ""), "method": (a.get("method") or "get").lower(),
                         "action": a.get("action", ""), "context": self.heading, "fields": [], "buttons": [],
                         "has_password": False, "has_file": False}
            self.forms.append(self.form)
            return
        f = self.form
        if f is None:
            return
        if tag == "input":
            t = (a.get("type") or "text").lower()
            if t in self.SKIP_TYPES:
                if t in ("submit", "image"):
                    f["buttons"].append({"name": a.get("name", ""), "value": a.get("value", ""),
                                         "text": a.get("value", "") or "Submit"})
                return
            if t == "password":
                f["has_password"] = True
            if t == "file":
                f["has_file"] = True
            field = {"name": a.get("name", ""), "type": t, "id": a.get("id", ""),
                     "required": "required" in a, "value": a.get("value", "")}
            if t in ("checkbox", "radio"):
                field["checked"] = "checked" in a
                if t == "radio":
                    same = next((x for x in f["fields"] if x["name"] == field["name"] and x["type"] == "radio"), None)
                    if same:
                        same["options"].append({"value": a.get("value", ""), "label": a.get("id", "")})
                        if "checked" in a:
                            same["value"] = a.get("value", "")
                        return
                    field["options"] = [{"value": a.get("value", ""), "label": a.get("id", "")}]
                    field["value"] = a.get("value", "") if "checked" in a else ""
            if field["name"]:
                f["fields"].append(field)
        elif tag == "select":
            self._select = {"name": a.get("name", ""), "type": "select", "id": a.get("id", ""),
                            "required": "required" in a, "options": [], "value": "",
                            "multiple": "multiple" in a}
            if self._select["name"]:
                f["fields"].append(self._select)
        elif tag == "option" and self._select is not None:
            self._option = {"value": a.get("value", None), "label": "", "selected": "selected" in a}
            self._select["options"].append(self._option)
        elif tag == "textarea":
            self._textarea = {"name": a.get("name", ""), "type": "textarea", "id": a.get("id", ""),
                              "required": "required" in a, "value": ""}
            if self._textarea["name"]:
                f["fields"].append(self._textarea)
        elif tag == "button":
            t = (a.get("type") or "submit").lower()
            self._button = {"name": a.get("name", ""), "value": a.get("value", ""), "text": "", "submit": t == "submit"}

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "h3", "h4", "summary", "legend") and self._text_target == "heading":
            text = " ".join("".join(self._buf).split())[:80]
            if text:
                self.heading = text
                if tag in ("h1", "h2", "h3") and len(self.headings) < 25:
                    self.headings.append(text)
            self._text_target = None
        elif tag == "title":
            self._in_title = False
        elif tag == "label" and self._label_for is not None:
            text = " ".join("".join(getattr(self, "_buf_label", [])).split())
            if self._label_for and text:
                self._labels[self._label_for] = text[:80]
            self._label_for = None
        elif tag == "form":
            self.form = None
        elif tag == "select":
            if self._select is not None:
                for o in self._select["options"]:
                    if o["value"] is None:
                        o["value"] = o["label"]
                sel = [o["value"] for o in self._select["options"] if o.pop("selected", False)]
                self._select["value"] = sel if self._select["multiple"] else (
                    sel[0] if sel else (self._select["options"][0]["value"] if self._select["options"] else ""))
            self._select = self._option = None
        elif tag == "option":
            self._option = None
        elif tag == "textarea":
            self._textarea = None
        elif tag == "button" and self._button is not None:
            b = self._button
            b["text"] = " ".join(b["text"].split())[:60]
            if b.pop("submit") and self.form is not None:
                self.form["buttons"].append(b)
            self._button = None
        elif tag == "a":
            self._link = None

    def handle_data(self, data):
        if self._text_target == "heading":
            self._buf.append(data)
        if self._in_title:
            self.title += data
        if self._label_for is not None:
            self._buf_label.append(data)
        if self._option is not None:
            self._option["label"] += data.strip()
        if self._textarea is not None:
            self._textarea["value"] += data
        if self._button is not None:
            self._button["text"] += data
        if getattr(self, "_link", None) is not None:
            self._link["text"] = (self._link["text"] + data).strip()[:60]


def parse(html):
    p = _Parser()
    p.feed(html)
    for f in p.forms:
        for fld in f["fields"]:
            fld["label"] = p._labels.get(fld.get("id", ""), "") or fld["name"].split("-")[-1].replace("_", " ")
            if fld["type"] == "radio":
                for o in fld["options"]:
                    o["label"] = p._labels.get(o["label"], o["value"])
    return p


def _usable(form):
    return not (form["id"] in ("ai-form",) or (form["action"] and blocked("", urlsplit(form["action"]).path)))


def read(m, page):
    path, html = _get_html(m, to_path(m, page))
    p = parse(html)
    forms = []
    for f in p.forms:
        if not _usable(f) or f["method"] != "post":
            continue
        fields = []
        for fld in f["fields"]:
            if fld["name"] == "csrfmiddlewaretoken":
                continue
            item = {"name": fld["name"], "label": fld["label"], "type": fld["type"],
                    "required": fld["required"]}
            if fld["type"] == "hidden":
                item["value"] = fld["value"]
            elif fld["type"] in ("select", "radio"):
                item["options"] = [{"value": o["value"], "label": o["label"]} for o in fld["options"]][:80]
                item["current"] = fld["value"]
            elif fld["type"] == "checkbox":
                item["checked"] = fld.get("checked", False)
            elif fld.get("value"):
                item["current"] = str(fld["value"])[:200]
            fields.append(item)
        forms.append({"form": f["index"], "about": f["context"], "posts_to": f["action"] or path,
                      "fields": fields, "buttons": [{"text": b["text"], "name": b["name"], "value": b["value"]}
                                                    for b in f["buttons"]],
                      "note": ("Has a password box: Omega can't use it." if f["has_password"] else
                               "Has a file upload: the user must choose the file themselves." if f["has_file"] else "")})
    return {"page": path, "title": " ".join(p.title.split())[:80], "headings": p.headings[:15],
            "forms": forms[:15], "links": [l for l in p.links if l["text"]][:40]}


# ------------------------------------------------------------------ preparing and submitting a form

def prepare(m, page, form, fields, button=""):
    """Validate a fill_form request against the real page; returns everything needed to run it."""
    path, html = _get_html(m, to_path(m, page))
    p = parse(html)
    if not isinstance(fields, dict) or not fields:
        raise PageError("Give the fields to fill as {field name: value}. Use read_page to see the field names.")
    candidates = [f for f in p.forms if _usable(f) and f["method"] == "post"]
    if form not in (None, "") and str(form).lstrip("-").isdigit():
        chosen = next((f for f in candidates if f["index"] == int(form)), None)
    else:
        chosen = next((f for f in candidates if set(fields) <= {x["name"] for x in f["fields"]}), None)
    if chosen is None:
        raise PageError("No form on that page has those fields. Call read_page and use its field names and form number.")
    if chosen["has_password"]:
        raise PageError("That form needs a password, so Omega can't use it. Please do it yourself.")
    if chosen["has_file"] and not fields:
        raise PageError("That form needs a file; please choose the file yourself.")
    names = {x["name"]: x for x in chosen["fields"]}
    clean = {}
    for k, v in fields.items():
        fld = names.get(k)
        if fld is None:
            raise PageError(f"The form has no field called “{k}”. Fields: " + ", ".join(
                x for x in names if x != "csrfmiddlewaretoken"))
        if fld["type"] == "hidden" or k == "csrfmiddlewaretoken":
            raise PageError(f"“{k}” is set by the page itself; choose the right form number instead.")
        if fld["type"] == "file":
            raise PageError("Omega can't choose files on your device. Tell the user to pick the file themselves.")
        if fld["type"] in ("select", "radio") and fld.get("options"):
            vals = [o["value"] for o in fld["options"]]
            items = v if isinstance(v, list) else [v]
            fixed = []
            for item in items:
                s = str(item)
                if s in vals:
                    fixed.append(s)
                    continue
                hit = next((o["value"] for o in fld["options"] if o["label"].lower() == s.lower()), None) or \
                    next((o["value"] for o in fld["options"] if s.lower() in o["label"].lower()), None)
                if hit is None:
                    raise PageError(f"“{s}” isn't a choice for {fld['label']}. Choices: " + "; ".join(
                        f"{o['label']} ({o['value']})" for o in fld["options"][:20]))
                fixed.append(hit)
            clean[k] = fixed if isinstance(v, list) else fixed[0]
        elif fld["type"] == "checkbox":
            clean[k] = bool(v) and str(v).lower() not in ("false", "0", "no", "off", "")
        else:
            clean[k] = str(v)[:5000]
    buttons = chosen["buttons"]
    btn = None
    if button:
        b = str(button).lower()
        btn = next((x for x in buttons if b in (x["text"].lower(), x["value"].lower(), x["name"].lower())), None) \
            or next((x for x in buttons if b in x["text"].lower()), None)
    btn = btn or (buttons[0] if buttons else {"name": "", "value": "", "text": "Submit"})
    action = chosen["action"] or path
    if not action.startswith("/"):
        action = path
    check_path(action)
    labels = {k: names[k]["label"] for k in clean}
    shown = {}
    for k, v in clean.items():
        fld = names[k]
        if fld["type"] in ("select", "radio"):
            lab = {o["value"]: o["label"] for o in fld["options"]}
            shown[k] = ", ".join(lab.get(x, x) for x in v) if isinstance(v, list) else lab.get(v, v)
        elif fld["type"] == "checkbox":
            shown[k] = "yes" if v else "no"
        else:
            shown[k] = v
    return {"page": path, "form": chosen["index"], "action": action, "fields": clean, "button": btn,
            "about": chosen["context"], "labels": labels, "shown": shown,
            "types": {k: names[k]["type"] for k in clean}}


def _defaults(form):
    """What the browser would send for the fields the person didn't touch."""
    data = {}
    for fld in form["fields"]:
        n, t = fld["name"], fld["type"]
        if not n or t == "file":
            continue
        if t == "checkbox":
            if fld.get("checked"):
                data.setdefault(n, []).append(fld.get("value") or "on")
        elif t == "radio":
            if fld.get("value"):
                data[n] = fld["value"]
        elif t == "select":
            v = fld.get("value")
            if isinstance(v, list):
                data[n] = v
            elif v is not None:
                data[n] = v
        else:
            data[n] = fld.get("value", "")
    return data


def _messages_from(storage, before):
    queued = list(getattr(storage, "_queued_messages", []))
    return queued[before:]


def submit(m, args):
    """Run after Confirm: post the form through the page's own view, as the member."""
    path, html = _get_html(m, args["page"])
    p = parse(html)
    form = next((f for f in p.forms if f["index"] == args["form"]), None)
    if form is None or not _usable(form):
        raise PageError("The page has changed since Omega read it. Ask Omega again.")
    data = _defaults(form)
    data.pop("csrfmiddlewaretoken", None)
    for k, v in args["fields"].items():
        if args.get("types", {}).get(k) == "checkbox":
            fld = next((x for x in form["fields"] if x["name"] == k), {})
            if v:
                data[k] = fld.get("value") or "on"
            else:
                data.pop(k, None)
        else:
            data[k] = v
    btn = args.get("button") or {}
    if btn.get("name"):
        data[btn["name"]] = btn.get("value", "")
    action = check_path(args["action"])
    req, resp = None, None
    live = current_request.get()
    storage = getattr(live, "_messages", None) if live is not None else None
    before = len(getattr(storage, "_queued_messages", [])) if storage is not None else 0
    req, resp = _call(m, "POST", action, data)
    storage = req._messages
    new = _messages_from(storage, before)
    try:  # Omega reports the outcome itself; don't show it twice on the next page
        del storage._queued_messages[before:]
    except (AttributeError, TypeError):
        pass
    from django.contrib import messages as dj
    errors = [str(x) for x in new if x.level >= dj.ERROR]
    notes = [str(x) for x in new if x.level < dj.ERROR]
    if errors:
        raise PageError(" ".join(errors)[:300])
    if resp.status_code in (301, 302):
        loc = resp.get("Location", "")
        return {"message": " ".join(notes)[:300] or f"Done: {btn.get('text') or 'saved'}.",
                "url": loc if loc.startswith("/") and not loc.startswith("//") else path}
    if resp.status_code == 403:
        raise PageError("You don't have permission to do that.")
    if resp.status_code >= 400:
        raise PageError("The page refused that request.")
    # 200 after a POST normally means the form came back with errors.
    body = resp.content.decode("utf-8", "replace") if hasattr(resp, "content") else ""
    errs = re.findall(r'<ul class="errorlist[^"]*"[^>]*>(.*?)</ul>', body, re.S)
    errs += re.findall(r'class="alert alert-error"[^>]*>(.*?)</div>', body, re.S)
    text = " ".join(re.sub(r"<[^>]+>", " ", e) for e in errs)
    text = " ".join(text.split())
    if text:
        raise PageError(f"The page didn't accept it: {text[:280]}")
    return {"message": " ".join(notes)[:300] or "Done.", "url": path}


def query_url(path, params):
    return path + ("?" + urlencode(params) if params else "")
