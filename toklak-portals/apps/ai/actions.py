"""Everything the AI can DO in the app.

Each action has two halves:
* propose(m, **args) → {"args", "summary", "steps"}: resolves names to records the
  member can see, validates, and describes the on-screen walk-through (`steps`)
  the browser plays before showing the Confirm card. Nothing is changed.
* run(m, args, request) → {"message", "url"}: called only after the member presses
  Confirm (ai.services.confirm_action re-checks permissions first).

Business rules are never re-implemented here: runs call the same service
functions the pages use, so the AI can't do anything the member couldn't.

Step ops (played by static/js/ai-agent.js; a missing element is skipped):
  go(url) · say(text) · point(selector) · type(selector, text) · select(selector, value) · check(selector)
"""
import datetime

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .tools import ToolError, tool

TODAY = timezone.localdate


# ------------------------------------------------------------------ step helpers

def go(url, say=""):
    return {"op": "go", "url": url, "say": say}


def say(text):
    return {"op": "say", "text": text}


def point(sel, text=""):
    return {"op": "point", "sel": sel, "say": text}


def typ(sel, text, say_=""):
    return {"op": "type", "sel": sel, "text": str(text), "say": say_}


def pick(sel, value, say_=""):
    return {"op": "select", "sel": sel, "value": str(value), "say": say_}


def check(sel, say_=""):
    return {"op": "check", "sel": sel, "say": say_}


def proposal(args, summary, steps):
    return {"args": args, "summary": summary, "steps": steps}


# ------------------------------------------------------------------ resolvers (only what the member can see)

def _one(qs, label, text, show):
    items = list(qs[:6])
    if not items:
        raise ToolError(f"No {label} matching “{text}” that you can see.")
    if len(items) > 1:
        raise ToolError(f"Several {label}s match “{text}”: " + "; ".join(show(i) for i in items[:5]) +
                        ". Ask the user which one.")
    return items[0]


def find_student(m, text):
    from apps.academics.access import visible_students
    t = str(text).strip()
    from apps.safeguard.services import ai_opted_out_ids
    qs = visible_students(m).exclude(pk__in=ai_opted_out_ids(m.school))
    exact = qs.filter(admission_number__iexact=t)
    if exact.exists():
        return exact.first()
    parts = t.split()
    q = Q()
    for p in parts:
        q &= Q(first_name__icontains=p) | Q(last_name__icontains=p) | Q(middle_name__icontains=p)
    return _one(qs.filter(q), "student", t, lambda s: f"{s.full_name} ({s.admission_number})")


_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
              "ten": 10, "eleven": 11, "twelve": 12, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "1st": 1,
              "2nd": 2, "3rd": 3, "4th": 4, "5th": 5, "6th": 6}
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}
_LEVEL_WORDS = [  # longest first; spelled-out names -> short prefix
    (r"junior\s*secondary(\s*school)?", "jss"), (r"senior\s*secondary(\s*school)?", "ss"),
    (r"junior\s*sec(ondary)?", "jss"), (r"senior\s*sec(ondary)?", "ss"),
    (r"j\.?\s*s\.?\s*s\.?", "jss"), (r"s\.?\s*s\.?\s*s\.?", "ss"), (r"j\.?\s*s\.?(?=\s*\d)", "jss"),
    (r"kindergarten", "kg"), (r"nursery", "nursery"), (r"primary", "primary"),
]


def class_key(text):
    """One spelling for every way people write a class, so they all match:
    'JSS2', 'Jss 2', 'J.S.S 2', 'JS2', 'JSS two', 'JSS II', 'Junior Secondary School Two', 'Basic 8' -> 'jss2';
    'SS3', 'S.S.S 3', 'SSS three', 'Senior Secondary 3', 'SS III' -> 'ss3';
    'Pry 4', 'Primary Four', 'Basic 4' -> 'primary4'; 'Nur 1', 'Nursery One' -> 'nursery1'.
    An arm letter stays at the end: 'JSS 2 A' -> 'jss2a'."""
    import re
    t = " " + str(text or "").lower().replace("-", " ").replace("/", " ") + " "
    for pat, rep in _LEVEL_WORDS:
        t = re.sub(pat, f" {rep} ", t)
    words = t.split()
    out = []
    for i, w in enumerate(words):
        bare = w.strip(".,")
        if bare in _NUM_WORDS:
            out.append(str(_NUM_WORDS[bare]))
        elif bare in _ROMAN and i > 0 and re.fullmatch(r"[a-z]+", words[i - 1].strip(".,") or "") and \
                words[i - 1].strip(".,") in ("jss", "ss", "primary", "nursery", "kg", "basic", "pry", "class",
                                             "year", "grade", "js", "sss", "pri", "nur"):
            out.append(str(_ROMAN[bare]))
        else:
            out.append(bare)
    t = re.sub(r"[^a-z0-9]", "", "".join(out))
    # 'jssii' / 'ssiii' written without spaces
    m = re.fullmatch(r"(jss|ss|sss|js|primary|pry|nursery|kg)(iii|ii|iv|vi|v|i)([a-z]?)", t)
    if m:
        t = m.group(1) + str(_ROMAN[m.group(2)]) + m.group(3)
    for pat, rep in ((r"^js(?=\d)", "jss"), (r"^sss(?=\d)", "ss"), (r"^sec(?=\d)", "ss"),
                     (r"^(pry|pri|prim)(?=\d)", "primary"), (r"^(nur|nurs)(?=\d)", "nursery"),
                     (r"^grade(?=\d)", "primary"), (r"^(class|year)(?=\d)", "primary")):
        t = re.sub(pat, rep, t)
    b = re.fullmatch(r"basic(\d+)([a-z]?)", t)  # Nigerian Basic 1-6 = Primary 1-6, Basic 7-9 = JSS 1-3
    if b:
        n = int(b.group(1))
        t = (f"jss{n - 6}" if 7 <= n <= 9 else f"primary{n}") + b.group(2)
    return t


_LEVEL_NAMES = {"kg": ("KG", 0), "nursery": ("Nursery", 10), "primary": ("Primary", 20), "jss": ("JSS", 30),
                "ss": ("SS", 40)}


def standard_class(text):
    """The tidy name and sort order for a class however it was written, or None if it isn't a recognisable
    class: 'jss two' -> ('JSS 2', 32, 'JSS 2'); 'SSS III a' -> ('SS 3A', 43, 'SS 3'); 'Primary Four' -> ('Primary 4', 24, …)."""
    import re
    m = re.fullmatch(r"(kg|nursery|primary|jss|ss)(\d{1,2})([a-z]?)", class_key(text))
    if not m:
        return None
    word, order = _LEVEL_NAMES[m.group(1)]
    n = int(m.group(2))
    if not 1 <= n <= 12:
        return None
    level = f"{word} {n}"
    return level + m.group(3).upper(), order + n, level


def class_or_new(m, text):
    """(existing class, None) if the school has it; (None, (name, order, level)) if it's a recognisable class the
    school hasn't created yet and this person may create classes. Raises ToolError otherwise (e.g. several arms)."""
    from apps.academics.access import visible_classes
    from apps.academics.models import SchoolClass
    t = str(text or "").strip()
    found = match_class(visible_classes(m).filter(is_active=True), t)
    if len(found) == 1:
        return found[0], None
    if len(found) > 1:
        raise ToolError(f"'{t}' could be " + ", ".join(c.name for c in found[:10]) + ". Ask which one.")
    std = standard_class(t)
    if std and m.has_perm("academics.manage"):
        same = SchoolClass.objects.filter(school=m.school, name__iexact=std[0]).first()  # e.g. hidden/inactive
        return (same, None) if same else (None, std)
    return find_class(m, t), None  # raises the normal "no class called" message


def create_standard_class(m, std, request=None):
    from apps.academics import services as ac
    from apps.academics.models import SchoolClass
    name, order, level = std
    existing = SchoolClass.objects.filter(school=m.school, name__iexact=name).first()
    if existing:
        if not existing.is_active:
            existing.is_active = True
            existing.save(update_fields=["is_active", "updated_at"])
        return existing
    return ac.save_class(school=m.school, data={"name": name, "level": level, "level_order": order,
                                                "is_active": True}, request=request)


def match_class(qs, text):
    """Best class for what someone wrote: exact name, then the same ignoring spaces and spelling variants
    ('JSS2' = 'JSS 2'), then a level with arms ('JSS2' -> JSS 2A/2B: returns all of them)."""
    t = str(text or "").strip()
    if not t:
        return []
    exact = list(qs.filter(name__iexact=t))
    if exact:
        return exact
    k = class_key(t)
    classes = list(qs)
    same = [c for c in classes if class_key(c.name) == k]
    if same:
        return same
    # a level written without its arm ('JSS 2' when the school has JSS 2A and 2B): those arms, never a
    # different level that merely contains the letters ('SS1' must not match 'JSS 1')
    import re
    return [c for c in classes if re.fullmatch(re.escape(k) + r"[a-z]", class_key(c.name) or "")]


def find_class(m, text):
    from apps.academics.access import visible_classes
    t = str(text).strip()
    qs = visible_classes(m).filter(is_active=True)
    found = match_class(qs, t)
    if len(found) == 1:
        return found[0]
    if not found:
        raise ToolError(f"No class called '{t}'. Classes: " + ", ".join(c.name for c in qs.order_by("level_order",
                                                                                                    "name")[:30]))
    raise ToolError(f"'{t}' could be " + ", ".join(c.name for c in found[:10]) + ". Ask which one.")


def find_member(m, text, contacts_only=False):
    from apps.accounts.models import Membership
    t = str(text).strip()
    qs = Membership.objects.filter(school=m.school, status=Membership.ACTIVE).select_related("user", "role")
    if contacts_only:
        from apps.connect.services import allowed_contact_ids
        qs = qs.filter(user_id__in=allowed_contact_ids(m.user, m.school))
    matches = qs.filter(Q(user__email__iexact=t)) or qs.filter(
        *[Q(user__full_name__icontains=p) for p in t.split()])
    return _one(matches, "person", t, lambda x: f"{x.user.full_name or x.user.email} ({x.role.name})")


SUBJECT_ALIASES = {"maths": "mathematics", "math": "mathematics", "eng": "english", "bsc": "basic science",
                   "b.sc": "basic science", "crs": "christian religious", "irs": "islamic", "phe": "physical",
                   "cca": "cultural and creative", "bst": "basic science and technology", "agric": "agricultural",
                   "comp": "computer", "ict": "computer"}


def find_subject(m, text):
    from apps.academics.models import Subject
    t = str(text).strip()
    t = SUBJECT_ALIASES.get(t.lower(), t)
    qs = Subject.objects.filter(school=m.school)
    exact = qs.filter(name__iexact=t)
    return exact.first() if exact.exists() else _one(qs.filter(name__icontains=t), "subject", t, lambda s: s.name)


def _date(v, default=None):
    if not v:
        return default
    try:
        return datetime.date.fromisoformat(str(v))
    except ValueError as exc:
        raise ToolError("Dates must look like 2026-01-31.") from exc


def _kobo(v):
    from apps.core.money import MoneyError, to_kobo
    try:
        return to_kobo(str(v))
    except MoneyError as exc:
        raise ToolError(str(exc)) from exc


def _naira(k):
    return f"₦{k / 100:,.2f}".replace(".00", "")


# ================================================================== messaging

@tool("send_message", "Send a private message to someone in the school (by name or email). The user confirms first.",
      {"person": {"type": "string"}, "body": {"type": "string"}, "subject": {"type": "string"}},
      perm="school_connect.view", module="school_connect", action=True, required=("person", "body"))
def send_message(m, person, body, subject=""):
    who = find_member(m, person, contacts_only=True)
    body = str(body).strip()[:4000]
    if not body:
        raise ToolError("The message is empty.")
    name = who.user.full_name or who.user.email
    return proposal({"user_id": who.user_id, "body": body, "subject": str(subject)[:160]},
                    f"Message {name} ({who.role.name}):\n\n{body}",
                    [go(reverse("connect:new") + f"?to={who.user_id}", "Opening School Connect"),
                     point("#to", f"Choosing {name}"), typ("#subject", subject) if subject else say(""),
                     typ("#body", body, "Writing the message"), point("form button[type=submit], form .btn-primary",
                                                                       "Ready to send")])


def run_send_message(m, args, request=None):
    from apps.accounts.models import User
    from apps.connect import services as cx
    c = cx.start_conversation(sender=m.user, school=m.school, recipient=User.objects.get(pk=args["user_id"]),
                              body=args["body"], subject=args.get("subject", ""), request=request)
    return {"message": "Message sent.", "url": reverse("connect:conversation", args=[c.pk])}


@tool("propose_announcement", "Send an announcement to everyone, staff, parents, students, or specific classes.",
      {"title": {"type": "string"}, "body": {"type": "string"},
       "audience": {"type": "string", "enum": ["everyone", "staff", "parents", "students", "classes"]},
       "classes": {"type": "array", "items": {"type": "string"}, "description": "class names when audience=classes"}},
      perm="announcements.post", module="school_connect", action=True, required=("title", "body", "audience"))
def propose_announcement(m, title, body, audience, classes=()):
    from apps.connect import services as cx
    title, body = str(title).strip()[:160], str(body).strip()[:4000]
    if not title or not body or audience not in ("everyone", "staff", "parents", "students", "classes"):
        raise ToolError("An announcement needs a title, a message and an audience.")
    class_ids = [find_class(m, c).pk for c in classes] if audience == "classes" else []
    if audience == "classes" and not class_ids:
        raise ToolError("Name the classes for this announcement.")
    n = len(cx.resolve_audience(m.school, audience, class_ids))
    if not n:
        raise ToolError("Nobody would receive this announcement.")
    return proposal({"title": title, "body": body, "audience": audience, "class_ids": class_ids},
                    f"Send announcement “{title}” to {audience} ({n} people):\n\n{body}",
                    [go(reverse("connect:compose"), "Opening Announcements"), typ("#title", title, "Adding the title"),
                     pick("[name=audience]", audience, "Choosing who gets it"), typ("#body", body, "Writing it"),
                     point("form .btn-primary", f"{n} people will receive it")])


def run_announcement(m, args, request=None):
    from apps.connect import services as cx
    ids = args.get("class_ids", [])
    recipients = cx.resolve_audience(m.school, args["audience"], ids)
    a = cx.send_announcement(membership=m, title=args["title"], body=args["body"], audience=args["audience"],
                             class_ids=ids, request=request,
                             confirmed_fingerprint=cx.fingerprint(args["title"], cx.normalise(args["body"]), recipients))
    return {"message": f"Announcement sent to {a.recipients.count()} people.",
            "url": reverse("connect:announcement", args=[a.pk])}


# ================================================================== events

@tool("propose_event", "Add a calendar event.",
      {"title": {"type": "string"}, "starts_on": {"type": "string", "description": "YYYY-MM-DD"},
       "ends_on": {"type": "string"}, "start_time": {"type": "string", "description": "HH:MM, optional"},
       "location": {"type": "string"},
       "category": {"type": "string", "enum": ["academic", "exam", "holiday", "meeting", "pta", "sports", "other"]},
       "audience": {"type": "string", "enum": ["everyone", "staff", "parents", "students"]},
       "description": {"type": "string"}, "notify": {"type": "boolean"}},
      perm="events.manage", module="events", action=True, required=("title", "starts_on"))
def propose_event(m, title, starts_on, ends_on=None, start_time="", location="", category="other",
                  audience="everyone", description="", notify=False):
    s, e = _date(starts_on), _date(ends_on)
    if e and e < s:
        raise ToolError("The event can't end before it starts.")
    try:
        t = datetime.time.fromisoformat(start_time) if start_time else None
    except ValueError as exc:
        raise ToolError("Time must look like 09:30.") from exc
    args = {"title": str(title).strip()[:160], "starts_on": s.isoformat(), "ends_on": e.isoformat() if e else None,
            "start_time": t.isoformat() if t else None, "location": str(location)[:120],
            "category": category if category in ("academic", "exam", "holiday", "meeting", "pta", "sports") else "other",
            "audience": audience if audience in ("everyone", "staff", "parents", "students") else "everyone",
            "description": str(description)[:2000], "notify": bool(notify)}
    return proposal(args, f"Add event “{args['title']}” on {s:%a %d %b %Y}{f' at {t:%H:%M}' if t else ''}"
                          f"{f' – {e:%a %d %b}' if e else ''} for {args['audience']}"
                          f"{' and notify them' if notify else ''}.",
                    [go(reverse("events:new") + f"?d={s.isoformat()}", "Opening the calendar"),
                     typ("#id_title", args["title"]), pick("#id_category", args["category"]),
                     typ("#id_starts_on", s.isoformat()), typ("#id_location", args["location"]),
                     pick("#id_audience", args["audience"]), typ("#id_description", args["description"]),
                     check("#id_notify_audience") if notify else say(""), point("form .btn-primary", "Ready to save")])


def run_event(m, args, request=None):
    from apps.events import services as ev
    data = {"title": args["title"], "category": args["category"], "starts_on": _date(args["starts_on"]),
            "ends_on": _date(args.get("ends_on")),
            "start_time": datetime.time.fromisoformat(args["start_time"]) if args.get("start_time") else None,
            "end_time": None, "location": args.get("location", ""), "audience": args["audience"],
            "description": args.get("description", "")}
    e = ev.save_event(membership=m, data=data, classes=[], notify_audience=args.get("notify", False), request=request)
    return {"message": "Event added." + (" (Anyone already notified about it was not un-notified if you undo.)"
                                         if args.get("notify") else ""),
            "url": reverse("events:detail", args=[e.pk]), "_created": {"model": "events.Event", "pk": e.pk}}


# ================================================================== students & people

@tool("register_student", "Register a new student (optionally straight into a class) with their parent/guardian. "
      "Use everything on an admission/registration form. On Nigerian school forms the 'emergency contact number' "
      "(or 'parent's phone', 'guardian's number') IS the parent/guardian phone: put it in guardian_phone, and a "
      "second number in guardian_phone_2. The 'parent's or guardian's name' goes in guardian_name.",
      {"first_name": {"type": "string"}, "last_name": {"type": "string", "description": "surname"},
       "middle_name": {"type": "string"}, "gender": {"type": "string", "enum": ["male", "female"]},
       "date_of_birth": {"type": "string", "description": "YYYY-MM-DD"}, "class_name": {"type": "string"},
       "admission_number": {"type": "string"},
       "admission_year": {"type": "integer", "description": "year admitted, e.g. 2024 (default: this year)"},
       "address": {"type": "string", "description": "home address"}, "state_of_origin": {"type": "string"},
       "previous_school": {"type": "string"},
       "guardian_name": {"type": "string", "description": "parent's or guardian's name, e.g. 'Mr & Mrs Owolabi'"},
       "guardian_relationship": {"type": "string", "enum": ["mother", "father", "guardian", "grandparent", "sibling",
                                                            "other"]},
       "guardian_phone": {"type": "string", "description": "parent/guardian phone = the form's emergency contact "
                                                          "number (first number if there are two)"},
       "guardian_phone_2": {"type": "string", "description": "second emergency/parent number, if any"},
       "guardian_email": {"type": "string"},
       "class_as_written": {"type": "boolean", "description": "true only if the person chose to keep the class "
                            "exactly as written on the form (a new class with that name) instead of your match"},
       "register_anyway": {"type": "boolean", "description": "true ONLY if the user said a student with the same "
                           "name already in the school is a DIFFERENT child"},
       "blood_group": {"type": "string"}, "genotype": {"type": "string"},
       "allergies": {"type": "string"}, "conditions": {"type": "string", "description": "medical conditions"}},
      perm="students.manage", module="students", action=True, required=("first_name", "last_name", "gender"))
def register_student(m, first_name, last_name, gender, middle_name="", date_of_birth="", class_name="",
                     admission_number="", admission_year=None, address="", state_of_origin="", previous_school="",
                     guardian_name="", guardian_relationship="guardian", guardian_phone="", guardian_phone_2="",
                     guardian_email="", class_as_written=False, blood_group="", genotype="", allergies="",
                     conditions="", register_anyway=False):
    from apps.familylink.models import GuardianRelationship
    from apps.students.services import split_phones
    if gender not in ("male", "female"):
        raise ToolError("Gender must be male or female.")
    dob = _date(date_of_birth)
    if dob and dob > TODAY():
        raise ToolError("Date of birth can't be in the future.")
    if not register_anyway:
        from .batch import _same_child
        twin = _same_child(m.school, {"first_name": first_name, "last_name": last_name,
                                      "date_of_birth": dob.isoformat() if dob else ""})
        if twin is not None:
            raise ToolError(f"{twin.full_name} ({twin.admission_number}) is already registered, so registering "
                            f"again would make a duplicate. Ask the user: update that record (update_student), "
                            f"put them in a class (move_student_class), skip, or, only if it is a DIFFERENT child "
                            f"with the same name, call register_student again with register_anyway=true.")
    year = None
    if admission_year not in (None, ""):
        try:
            year = int(str(admission_year)[:4])
        except ValueError:
            raise ToolError("Admission year should be a year like 2024.") from None
        if not 1950 <= year <= TODAY().year + 1:
            raise ToolError("Admission year should be a year like 2024.")
    as_written = None
    if class_name and class_as_written:
        from apps.academics.models import SchoolClass
        cls = SchoolClass.objects.filter(school=m.school, name__iexact=str(class_name).strip()).first()
        new_class = None
        if cls is None:
            if not m.has_perm("academics.manage"):
                raise ToolError("Only staff who manage academics can create a new class.")
            as_written = str(class_name).strip()[:60]
    else:
        cls, new_class = class_or_new(m, class_name) if class_name else (None, None)
    from apps.academics.access import current_year
    no_year = (cls is not None or new_class is not None or as_written) and current_year(m.school) is None
    set_year = bool(no_year and m.has_perm("academics.manage"))
    phones = split_phones(guardian_phone) + split_phones(guardian_phone_2)
    rel = guardian_relationship if guardian_relationship in dict(GuardianRelationship.RELATIONSHIP_CHOICES) else "guardian"
    args = {"first_name": first_name.strip()[:80], "last_name": last_name.strip()[:80],
            "middle_name": middle_name.strip()[:80], "gender": gender, "date_of_birth": dob.isoformat() if dob else "",
            "class_id": cls.pk if cls else None, "new_class": list(new_class) if new_class else None,
            "admission_number": admission_number.strip()[:40], "admission_year": year, "address": str(address).strip()[:255],
            "state_of_origin": str(state_of_origin).strip()[:60], "previous_school": str(previous_school).strip()[:150],
            "guardian_name": str(guardian_name).strip()[:150], "guardian_relationship": rel,
            "guardian_phone": phones[0] if phones else "", "guardian_phone_2": phones[1] if len(phones) > 1 else "",
            "guardian_email": str(guardian_email).strip()[:254], "as_written": as_written,
            "register_anyway": bool(register_anyway), "set_year": set_year,
            "health": {k: str(v or "").strip()[:200] for k, v in (("blood_group", blood_group), ("genotype", genotype),
                                                                   ("allergies", allergies), ("conditions", conditions))
                       if str(v or "").strip() and str(v).strip().lower() not in ("no", "none", "nil", "n/a")}}
    from . import control
    warnings = control.student_warnings(m.school, args["first_name"], args["last_name"], dob,
                                        [args["guardian_phone"], args["guardian_phone_2"]])
    target = cls.name if cls else (new_class[0] if new_class else as_written)
    if target:
        from .batch import age_note
        a = age_note(args["date_of_birth"], target)
        if a:
            warnings.append(a)
    if class_name and target and class_key(class_name) != class_key(target):
        warnings.append(f"The form says “{class_name}”; saving as {target}.")
    elif class_name and target and str(class_name).strip() != target and not as_written:
        warnings.append(f"The form says “{class_name}”, which is your class {target}.")
    if no_year and not set_year:
        warnings.insert(0, f"No school year is set, so the student can't be put in {cls.name if cls else new_class[0]} "
                           "yet. Set the school year and term first (Set up my school), then move the student into "
                           "the class.")
    who = args["guardian_name"] or ("a parent" if args["guardian_phone"] or args["guardian_email"] else "")
    contact = ", ".join(x for x in (args["guardian_phone"], args["guardian_phone_2"], args["guardian_email"]) if x)
    steps = [go(reverse("students:create"), "Opening student registration"),
             typ("#id_first_name", args["first_name"]), typ("#id_middle_name", args["middle_name"]),
             typ("#id_last_name", args["last_name"]), pick("#id_gender", gender),
             typ("#id_date_of_birth", args["date_of_birth"]), typ("#id_admission_year", str(year or "")),
             typ("#id_address", args["address"]), typ("#id_guardian_name", args["guardian_name"]),
             typ("#id_guardian_phone", args["guardian_phone"]), typ("#id_guardian_phone_2", args["guardian_phone_2"]),
             point("form .btn-primary", "Ready to register")]
    return proposal(args, control.with_warnings(f"Register {args['first_name']} {args['last_name']} ({gender}"
                          f"{f', born {dob:%d %b %Y}' if dob else ''}){f' in {cls.name}' if cls else ''}"
                          f"{f' in {new_class[0]} (a new class, created now)' if new_class else ''}"
                          f"{f' in a new class named “{as_written}” (as written on the form)' if as_written else ''}"
                          f"{f', admitted {year}' if year else ''}"
                          f"{'' if admission_number else ' with the next admission number'}"
                          f"{f'. Parent/guardian: {who} ({contact}), emergency contact' if who else ''}"
                          f"{'. Health details saved to their health profile' if args['health'] and m.has_perm('health.manage') else ''}"
                          f"{'. First sets your school year (Sept–July, 3 terms), because your school has none yet' if set_year else ''}"
                          f".", warnings),
                    [s for s in steps if s])


def run_register_student(m, args, request=None):
    from apps.academics import services as ac
    from apps.academics.access import current_year
    from apps.academics.models import SchoolClass
    from apps.students import services as stu
    if not args.get("register_anyway"):
        from .batch import _same_child
        twin = _same_child(m.school, args)
        if twin is not None:  # registered by someone else (or another batch) since this was proposed
            raise ToolError(f"Stopped: {twin.full_name} ({twin.admission_number}) was registered in the meantime. "
                            "Nothing was saved, so there is no duplicate.")
    data = {k: args[k] for k in ("first_name", "last_name", "middle_name", "gender", "admission_year", "address",
                                 "state_of_origin", "previous_school") if args.get(k)}
    if args.get("date_of_birth"):
        data["date_of_birth"] = _date(args["date_of_birth"])
    s = stu.register_student(school=m.school, data=data, admission_number=args.get("admission_number", ""),
                             request=request)
    also = []
    if args.get("guardian_name") or args.get("guardian_phone") or args.get("guardian_email"):
        g, g_new = stu.add_first_guardian(student=s, name=args.get("guardian_name", ""),
                                          phone=args.get("guardian_phone", ""),
                                          phone_2=args.get("guardian_phone_2", ""), email=args.get("guardian_email", ""),
                                          relationship=args.get("guardian_relationship", "guardian"), request=request)
        if g is not None and g_new:
            also.append({"model": "familylink.Guardian", "pk": g.pk})
    note = ""
    if args.get("set_year") and current_year(m.school) is None:
        from .batch import setup_year_now
        note_year = setup_year_now(m, request=request)
        note = ""
    else:
        note_year = ""
    if g_link := (s.guardian_links.select_related("guardian").first()):
        from .batch import _family_for
        _family_for(m, g_link.guardian, s, request=request)
    if args.get("health"):
        from .batch import _save_health
        _save_health(m, s, args["health"])
    if args.get("as_written") and not args.get("class_id"):
        existing = SchoolClass.objects.filter(school=m.school, name__iexact=args["as_written"]).first()
        args = dict(args, class_id=(existing or ac.save_class(
            school=m.school, data={"name": args["as_written"], "level": args["as_written"], "is_active": True},
            request=request)).pk)
    if args.get("new_class") and not args.get("class_id"):
        args = dict(args, class_id=create_standard_class(m, tuple(args["new_class"]), request=request).pk)
    if args.get("class_id"):
        cls = SchoolClass.objects.get(pk=args["class_id"], school=m.school)
        if current_year(m.school):
            ac.enroll(student=s, school_class=cls, year=current_year(m.school), request=request)
            note = f" in {cls.name}"
        else:
            note = (f". ⚠ Not put in {cls.name}: no school year is set. Set the school year (Set up my school), "
                    f"then say 'move {s.first_name} to {cls.name}'")
    return {"message": (f"{note_year} " if note_year else "") + f"Registered {s.full_name} ({s.admission_number}){note}.",
            "url": reverse("students:detail", args=[s.pk]),
            "_created": {"model": "students.Student", "pk": s.pk, "also_delete": also}}


@tool("update_student", "Correct or fill in a registered student's details (name spelling, middle name, date of "
      "birth, gender, address, state of origin, previous school, admission year) and add their parent/guardian if "
      "they have none. Use this instead of registering a student again.",
      {"student": {"type": "string", "description": "name or admission number"},
       "first_name": {"type": "string"}, "middle_name": {"type": "string"}, "last_name": {"type": "string"},
       "gender": {"type": "string", "enum": ["male", "female"]},
       "date_of_birth": {"type": "string", "description": "YYYY-MM-DD"}, "address": {"type": "string"},
       "state_of_origin": {"type": "string"}, "previous_school": {"type": "string"},
       "admission_year": {"type": "integer"}, "guardian_name": {"type": "string"},
       "guardian_phone": {"type": "string"}, "guardian_phone_2": {"type": "string"},
       "guardian_email": {"type": "string"}},
      perm="students.manage", module="students", action=True, required=("student",))
def update_student(m, student, **fields):
    s = find_student(m, student)
    changes = {}
    for k in ("first_name", "middle_name", "last_name", "address", "state_of_origin", "previous_school"):
        v = str(fields.get(k) or "").strip()
        if v and v != (getattr(s, k) or ""):
            changes[k] = v[:255 if k == "address" else 150]
    if fields.get("gender") in ("male", "female") and fields["gender"] != s.gender:
        changes["gender"] = fields["gender"]
    if fields.get("date_of_birth"):
        dob = _date(fields["date_of_birth"])
        if dob and dob > TODAY():
            raise ToolError("Date of birth can't be in the future.")
        if dob and dob != s.date_of_birth:
            changes["date_of_birth"] = dob.isoformat()
    if fields.get("admission_year"):
        try:
            y = int(str(fields["admission_year"])[:4])
        except ValueError:
            raise ToolError("Admission year should be a year like 2024.") from None
        if y != s.admission_year:
            changes["admission_year"] = y
    guardian = {k: str(fields.get(k) or "").strip() for k in ("guardian_name", "guardian_phone", "guardian_phone_2",
                                                              "guardian_email") if str(fields.get(k) or "").strip()}
    if guardian and s.guardian_links.exists():
        guardian = {}  # parents are edited in FamilyLink; we only add one when there is none
    if not changes and not guardian:
        raise ToolError(f"Nothing to change: {s.full_name}'s record already says that.")
    parts = [f"{k.replace('_', ' ')} → {v}" for k, v in changes.items()]
    if guardian:
        parts.append(f"add parent/guardian {guardian.get('guardian_name') or guardian.get('guardian_phone')}")
    return proposal({"student_id": s.pk, "changes": changes, "guardian": guardian},
                    f"Update {s.full_name} ({s.admission_number}): " + "; ".join(parts) + ".",
                    [go(reverse("students:detail", args=[s.pk]), f"Opening {s.full_name}'s record")])


def run_update_student(m, args, request=None):
    import datetime

    from apps.core import audit
    from apps.students import services as stu
    from apps.students.models import Student
    s = Student.objects.get(pk=args["student_id"], school=m.school)
    ch = dict(args.get("changes") or {})
    if "date_of_birth" in ch:
        ch["date_of_birth"] = datetime.date.fromisoformat(ch["date_of_birth"])
    for k, v in ch.items():
        setattr(s, k, v)
    if ch:
        s.save(update_fields=list(ch.keys()) + ["updated_at"])
    g = args.get("guardian") or {}
    if g and not s.guardian_links.exists():
        stu.add_first_guardian(student=s, name=g.get("guardian_name", ""), phone=g.get("guardian_phone", ""),
                               phone_2=g.get("guardian_phone_2", ""), email=g.get("guardian_email", ""),
                               request=request)
    audit.record("students.updated", request=request, school=m.school, target=s,
                 summary=f"Omega updated {s.full_name}: {', '.join(ch.keys()) or 'added a parent'}")
    return {"message": f"Updated {s.full_name}.", "url": reverse("students:detail", args=[s.pk])}


@tool("move_student_class", "Move a student to another class for this year.",
      {"student": {"type": "string"}, "class_name": {"type": "string"}, "reason": {"type": "string"}},
      perm="academics.manage", module="academics", action=True, required=("student", "class_name"))
def move_student_class(m, student, class_name, reason="Class change"):
    from apps.academics.access import current_year
    s = find_student(m, student)
    c, new_class = class_or_new(m, class_name)
    if current_year(m.school) is None:
        raise ToolError("No school year is set yet, so nobody can be put in a class. First set the school year and "
                        "term (setup_school with year and terms, or the Set up my school page), then move them.")
    name = c.name if c else f"{new_class[0]} (a new class, created now)"
    return proposal({"student_id": s.pk, "class_id": c.pk if c else None,
                     "new_class": list(new_class) if new_class else None,
                     "reason": str(reason)[:120] or "Class change"},
                    f"Move {s.full_name} ({s.admission_number}) to {name}.",
                    [go(reverse("students:detail", args=[s.pk]), f"Opening {s.full_name}'s record"),
                     point("a[href$='/class/'], form[action$='/class/']", "Changing class")])


def run_move_student_class(m, args, request=None):
    from apps.academics import services as ac
    from apps.academics.access import current_year
    from apps.academics.models import SchoolClass
    from apps.students.models import Student
    s = Student.objects.get(pk=args["student_id"], school=m.school)
    cls = (SchoolClass.objects.get(pk=args["class_id"], school=m.school) if args.get("class_id")
           else create_standard_class(m, tuple(args["new_class"]), request=request))
    ac.enroll(student=s, school_class=cls, year=current_year(m.school), reason=args["reason"], request=request)
    return {"message": "Class changed.", "url": reverse("students:detail", args=[s.pk])}


@tool("set_student_status", "Mark a student as withdrawn, graduated, transferred out, or active again.",
      {"student": {"type": "string"}, "status": {"type": "string",
                                                "enum": ["active", "withdrawn", "graduated", "transferred"]}},
      perm="students.manage", module="students", action=True, required=("student", "status"))
def set_student_status(m, student, status):
    s = find_student(m, student)
    return proposal({"student_id": s.pk, "status": status}, f"Change {s.full_name}'s status to {status}.",
                    [go(reverse("students:detail", args=[s.pk]), f"Opening {s.full_name}'s record"),
                     pick("[name=status]", status, "Choosing the new status")])


def run_set_student_status(m, args, request=None):
    from apps.students import services as stu
    from apps.students.models import Student
    s = Student.objects.get(pk=args["student_id"], school=m.school)
    stu.set_status(student=s, status=args["status"], request=request)
    return {"message": "Status updated.", "url": reverse("students:detail", args=[s.pk])}


@tool("invite_member", "Invite someone to join the school with a role (teacher, accountant, nurse…), by email or, "
      "for people without email, by phone (sent by WhatsApp/SMS).",
      {"email": {"type": "string"}, "phone": {"type": "string"}, "role": {"type": "string", "description": "role name or key"}},
      perm="users.manage", module="settings", action=True, required=("role",))
def invite_member(m, role, email="", phone=""):
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email

    from apps.accounts.models import Role
    from apps.notifications.channels import to_international
    email = str(email).strip().lower()
    if email:
        try:
            validate_email(email)
        except ValidationError as exc:
            raise ToolError("That isn't a valid email address.") from exc
    elif not to_international(phone):
        raise ToolError("Give an email address or a valid phone number.")
    r = _one(Role.objects.filter(school=m.school).filter(Q(key__iexact=role) | Q(name__icontains=role))
             .exclude(key__in=["head_admin", "admin"]), "role", role, lambda x: x.name)
    who = email or phone
    return proposal({"email": email, "phone": "" if email else str(phone).strip(), "role_id": r.pk},
                    f"Invite {who} as {r.name}.",
                    [go(reverse("accounts:invitations"), "Opening Invitations"), typ("#id_email", email),
                     typ("#id_phone", "" if email else phone), pick("#id_role", r.pk, f"Choosing {r.name}"),
                     point("form .btn-primary", "Ready to invite")])


def run_invite_member(m, args, request=None):
    from apps.accounts import services as acc
    from apps.accounts.invites import deliver_invitation
    from apps.accounts.models import Role
    inv = acc.create_invitation(actor_membership=m, email=args["email"], phone=args.get("phone", ""),
                                role=Role.objects.get(pk=args["role_id"], school=m.school), request=request)
    via = deliver_invitation(request, inv, f"join {m.school.name} as {inv.role.name}") if request else None
    return {"message": f"Invitation {via}." if via else "Invitation created; share the link from the Invitations page.",
            "url": reverse("accounts:invitations")}


@tool("change_member_role", "Change a member's role (rules about Head Admin and Admins still apply).",
      {"person": {"type": "string"}, "role": {"type": "string"}},
      perm="users.manage", module="settings", action=True, required=("person", "role"))
def change_member_role(m, person, role):
    from apps.accounts.models import Role
    who = find_member(m, person)
    r = _one(Role.objects.filter(school=m.school).filter(Q(key__iexact=role) | Q(name__icontains=role)),
             "role", role, lambda x: x.name)
    return proposal({"membership_id": who.pk, "role_id": r.pk},
                    f"Change {who.user.full_name or who.user.email} from {who.role.name} to {r.name}.",
                    [go(reverse("accounts:members") + f"?q={who.user.email}", "Opening Members"),
                     point("table tr", f"Finding {who.user.full_name}")])


def run_change_member_role(m, args, request=None):
    from apps.accounts import services as acc
    from apps.accounts.models import Membership, Role
    acc.change_role(actor_membership=m, target_membership=Membership.objects.get(pk=args["membership_id"],
                                                                                 school=m.school),
                    new_role=Role.objects.get(pk=args["role_id"], school=m.school), request=request)
    return {"message": "Role changed.", "url": reverse("accounts:members")}


@tool("verify_guardian", "Mark a parent/guardian as identity-verified.",
      {"guardian": {"type": "string", "description": "guardian name, phone or email"},
       "method": {"type": "string", "description": "e.g. in_person_id, phone_call, existing_record, other"},
       "note": {"type": "string"}},
      perm="guardians.verify", module="familylink", action=True, required=("guardian", "method"))
def verify_guardian(m, guardian, method, note=""):
    from apps.familylink.models import Guardian
    t = str(guardian).strip()
    g = _one(Guardian.objects.filter(school=m.school).filter(Q(full_name__icontains=t) | Q(email__iexact=t)
                                                              | Q(phone__icontains=t)),
             "guardian", t, lambda x: x.full_name)
    if method not in dict(Guardian.METHOD_CHOICES):
        raise ToolError("Method must be one of: " + ", ".join(dict(Guardian.METHOD_CHOICES)))
    return proposal({"guardian_id": g.pk, "method": method, "note": str(note)[:200]},
                    f"Mark {g.full_name} as verified ({dict(Guardian.METHOD_CHOICES)[method]}).",
                    [go(reverse("familylink:guardian", args=[g.pk]), f"Opening {g.full_name}"),
                     pick("[name=method]", method, "Choosing how they were verified")])


def run_verify_guardian(m, args, request=None):
    from apps.familylink import services as fam
    from apps.familylink.models import Guardian
    g = Guardian.objects.get(pk=args["guardian_id"], school=m.school)
    fam.verify_guardian(guardian=g, method=args["method"], note=args.get("note", ""), request=request)
    return {"message": f"{g.full_name} verified.", "url": reverse("familylink:guardian", args=[g.pk])}


# ================================================================== academics

@tool("create_class", "Create a class (e.g. 'JSS 2B'), optionally with a class teacher.",
      {"name": {"type": "string"}, "class_teacher": {"type": "string"}},
      perm="academics.manage", module="academics", action=True, required=("name",))
def create_class(m, name, class_teacher=""):
    from apps.academics.models import SchoolClass
    name = " ".join(str(name).split())
    if SchoolClass.objects.filter(school=m.school, name__iexact=name).exists():
        raise ToolError(f"{name} already exists, so there's nothing to create. Skip it.")
    t = find_member(m, class_teacher) if class_teacher else None
    return proposal({"name": str(name).strip()[:60], "teacher_id": t.user_id if t else None},
                    f"Create class {name}{f' with {t.user.full_name} as class teacher' if t else ''}.",
                    [go(reverse("academics:home"), "Opening Academics"), say(f"Creating {name}")])


def run_create_class(m, args, request=None):
    from apps.academics import services as ac
    from apps.accounts.models import User
    data = {"name": args["name"]}
    if args.get("teacher_id"):
        data["class_teacher"] = User.objects.get(pk=args["teacher_id"])
    c = ac.save_class(school=m.school, data=data, request=request)
    return {"message": f"Class {c.name} created.", "url": reverse("academics:home"),
            "_created": {"model": "academics.SchoolClass", "pk": c.pk}}


@tool("take_attendance", "Take today's (or a past day's) register for a class. Everyone not listed is present.",
      {"class_name": {"type": "string"}, "date": {"type": "string"},
       "absent": {"type": "array", "items": {"type": "string"}}, "late": {"type": "array", "items": {"type": "string"}},
       "excused": {"type": "array", "items": {"type": "string"}}},
      perm="attendance.view", module="attendance", action=True, required=("class_name",))
def take_attendance(m, class_name, date="", absent=(), late=(), excused=()):
    from apps.academics.access import current_year
    from apps.attendance.services import can_take_register, roster
    c = find_class(m, class_name)
    if not can_take_register(m, c):
        raise ToolError("You can't take the register for this class.")
    day = _date(date, TODAY())
    kids = roster(c, current_year(m.school))
    if not kids:
        raise ToolError("No students are enrolled in this class.")
    status = {s.pk: "present" for s in kids}
    names = {}
    for label, group in (("absent", absent), ("late", late), ("excused", excused)):
        for n in group:
            s = find_student(m, n)
            if s.pk not in status:
                raise ToolError(f"{s.full_name} isn't in {c.name}.")
            status[s.pk], names[s.pk] = label, s.full_name
    counts = {k: list(status.values()).count(k) for k in ("present", "absent", "late", "excused")}
    detail = "; ".join(f"{names[i]}: {v}" for i, v in status.items() if v != "present") or "everyone present"
    steps = [go(reverse("attendance:register", args=[c.pk]) + f"?date={day.isoformat()}", f"Opening {c.name}'s register")]
    steps += [pick(f"[name='s{i}']", v, f"{names[i]}: {v}") for i, v in status.items() if v != "present"]
    steps.append(point("form .btn-primary", "Ready to save"))
    return proposal({"class_id": c.pk, "date": day.isoformat(), "marks": {str(k): v for k, v in status.items()}},
                    f"Register for {c.name} on {day:%a %d %b}: {counts['present']} present, {counts['absent']} absent, "
                    f"{counts['late']} late, {counts['excused']} excused ({detail}).", steps)


def run_take_attendance(m, args, request=None):
    from apps.academics.models import SchoolClass
    from apps.attendance import services as at
    c = SchoolClass.objects.get(pk=args["class_id"], school=m.school)
    at.save_register(membership=m, school_class=c, day=_date(args["date"]),
                     marks={int(k): (v, "") for k, v in args["marks"].items()}, request=request)
    return {"message": "Register saved.", "url": reverse("attendance:register", args=[c.pk])}


@tool("enter_scores", "Enter scores for one assessment (e.g. '1st CA', 'Exam') in a subject for a class this term.",
      {"class_name": {"type": "string"}, "subject": {"type": "string"}, "component": {"type": "string"},
       "scores": {"type": "object", "description": "student name or admission number → score",
                  "additionalProperties": {"type": "number"}}},
      perm="academics.view", module="academics", action=True, required=("class_name", "subject", "component", "scores"))
def enter_scores(m, class_name, subject, component, scores):
    from apps.academics.access import current_term
    from apps.results import services as rs
    c, subj, term = find_class(m, class_name), find_subject(m, subject), current_term(m.school)
    if term is None:
        raise ToolError("There's no current term.")
    try:
        sheet = rs.get_sheet(school_class=c, subject=subj, term=term)
    except rs.ResultsError as exc:
        raise ToolError(str(exc)) from exc
    if not rs.can_enter(m, sheet) or not sheet.is_editable:
        raise ToolError("You can't enter scores on this sheet (not your subject, or it's already submitted).")
    comp = _one(term.components.filter(name__icontains=component), "assessment", component, lambda x: x.name)
    entries, lines = {}, []
    for who, val in dict(scores).items():
        s = find_student(m, who)
        if float(val) < 0 or float(val) > float(comp.max_score):
            raise ToolError(f"{s.full_name}'s score must be between 0 and {comp.max_score}.")
        entries[f"{s.pk}:{comp.pk}"] = str(val)
        lines.append(f"{s.full_name}: {val}")
    return proposal({"sheet_id": sheet.pk, "entries": entries},
                    f"{subj.name} · {c.name} · {comp.name} (out of {comp.max_score}):\n" + "\n".join(lines),
                    [go(reverse("results:sheet", args=[c.pk, subj.pk]), f"Opening {subj.name} for {c.name}")] +
                    [typ(f"[name='sc_{k.replace(':', '_')}']", v) for k, v in entries.items()] +
                    [point("form .btn-primary", "Ready to save")])


def run_enter_scores(m, args, request=None):
    from apps.results import services as rs
    from apps.results.models import ResultSheet
    sheet = ResultSheet.objects.get(pk=args["sheet_id"], school=m.school)
    rs.save_scores(membership=m, sheet=sheet, request=request,
                   entries={tuple(int(x) for x in k.split(":")): v for k, v in args["entries"].items()})
    return {"message": "Scores saved.", "url": reverse("results:sheet", args=[sheet.school_class_id, sheet.subject_id])}


@tool("results_workflow", "Submit a results sheet for approval, approve it, or publish a class's approved results.",
      {"step": {"type": "string", "enum": ["submit", "approve", "publish_class"]}, "class_name": {"type": "string"},
       "subject": {"type": "string", "description": "not needed for publish_class"}},
      perm="academics.view", module="academics", action=True, required=("step", "class_name"))
def results_workflow(m, step, class_name, subject=""):
    from apps.academics.access import current_term
    from apps.results import services as rs
    c, term = find_class(m, class_name), current_term(m.school)
    if term is None:
        raise ToolError("There's no current term.")
    if step == "publish_class":
        if not m.has_perm("results.approve"):
            raise ToolError("You can't publish results.")
        return proposal({"step": step, "class_id": c.pk, "term_id": term.pk},
                        f"Publish all approved {term.name} results for {c.name}. Parents will be notified.",
                        [go(reverse("results:home"), "Opening Results"), point("form .btn-primary", "Publishing")])
    subj = find_subject(m, subject)
    sheet = rs.get_sheet(school_class=c, subject=subj, term=term)
    if step == "submit" and not rs.can_enter(m, sheet):
        raise ToolError("You can't submit this sheet.")
    if step == "approve" and not m.has_perm("results.approve"):
        raise ToolError("You can't approve results.")
    return proposal({"step": step, "sheet_id": sheet.pk}, f"{step.capitalize()} {subj.name} for {c.name} ({term.name}).",
                    [go(reverse("results:sheet", args=[c.pk, subj.pk]), f"Opening {subj.name} · {c.name}"),
                     point(f"button[value={step}]", step.capitalize())])


def run_results_workflow(m, args, request=None):
    from apps.academics.models import SchoolClass, Term
    from apps.results import services as rs
    from apps.results.models import ResultSheet
    if args["step"] == "publish_class":
        rs.publish_class(membership=m, school_class=SchoolClass.objects.get(pk=args["class_id"], school=m.school),
                         term=Term.objects.get(pk=args["term_id"], school=m.school), request=request)
        return {"message": "Results published.", "url": reverse("results:home")}
    sheet = ResultSheet.objects.get(pk=args["sheet_id"], school=m.school)
    getattr(rs, args["step"])(membership=m, sheet=sheet, request=request)
    return {"message": f"Sheet {args['step']}d." if args["step"] != "submit" else "Sheet submitted for approval.",
            "url": reverse("results:sheet", args=[sheet.school_class_id, sheet.subject_id])}


# ================================================================== finance (records only)

@tool("record_fee_payment", "Record a school-fee payment made at the bank or office (fees are never paid online).",
      {"student": {"type": "string"}, "amount": {"type": "string", "description": "naira, e.g. 30000"},
       "method": {"type": "string", "enum": ["cash", "transfer", "pos"]}, "reference": {"type": "string"}},
      perm="finance.manage", module="finance", action=True, required=("student", "amount", "method", "reference"))
def record_fee_payment(m, student, amount, method, reference):
    from apps.finance.models import Invoice
    s = find_student(m, student)
    inv = Invoice.objects.filter(school=m.school, student=s, status__in=[Invoice.ISSUED, Invoice.PART_PAID]) \
        .order_by("-created_at").first()
    if inv is None:
        raise ToolError(f"{s.full_name} has no unpaid invoice.")
    k = _kobo(amount)
    if k > inv.balance_kobo:
        raise ToolError(f"That's more than the balance ({_naira(inv.balance_kobo)}).")
    from . import control
    return proposal({"invoice_id": inv.pk, "amount_kobo": k, "method": method, "reference": str(reference)[:100]},
                    control.with_warnings(
                        f"Record {_naira(k)} ({method}, ref {reference}) for {s.full_name} on {inv.number}. "
                        f"Balance after: {_naira(inv.balance_kobo - k)}.",
                        control.payment_warnings(m.school, s.pk, k)),
                    [go(reverse("finance:invoice", args=[inv.pk]), f"Opening invoice {inv.number}"),
                     typ("form:has(input[value=payment]) [name=amount]", k / 100),
                     pick("form:has(input[value=payment]) [name=method]", method),
                     typ("form:has(input[value=payment]) [name=reference]", reference),
                     point("form:has(input[value=payment]) .btn-primary", "Ready to record")])


def run_record_fee_payment(m, args, request=None):
    from apps.finance import services as fin
    from apps.finance.models import Invoice
    inv = Invoice.objects.get(pk=args["invoice_id"], school=m.school)
    p = fin.record_payment(membership=m, invoice=inv, amount_kobo=args["amount_kobo"], method=args["method"],
                           reference=args["reference"], request=request)
    return {"message": f"Payment recorded. Receipt {p.receipt_number}.", "url": reverse("finance:receipt", args=[p.pk])}


@tool("add_fee_and_invoice", "Add a fee for the current term (optionally for some classes) and/or generate invoices.",
      {"name": {"type": "string"}, "amount": {"type": "string"}, "classes": {"type": "array", "items": {"type": "string"}},
       "optional": {"type": "boolean"}, "generate_invoices": {"type": "boolean"}},
      perm="finance.manage", module="finance", action=True)
def add_fee_and_invoice(m, name="", amount="", classes=(), optional=False, generate_invoices=False):
    from apps.academics.access import current_term
    term = current_term(m.school)
    if term is None:
        raise ToolError("There's no current term.")
    args = {"term_id": term.pk, "generate": bool(generate_invoices), "fee": None}
    parts = []
    if name:
        k = _kobo(amount)
        cls = [find_class(m, c) for c in classes]
        args["fee"] = {"name": str(name)[:100], "amount_kobo": k, "class_ids": [c.pk for c in cls],
                       "optional": bool(optional)}
        parts.append(f"Add fee “{name}” {_naira(k)} for {', '.join(c.name for c in cls) or 'all classes'}"
                     f"{' (optional)' if optional else ''}")
    if generate_invoices:
        parts.append("generate invoices for students who don't have one yet")
    if not parts:
        raise ToolError("Say which fee to add or ask to generate invoices.")
    return proposal(args, f"{term.name}: " + "; then ".join(parts) + ".",
                    [go(reverse("finance:fees"), "Opening Fees"), typ("[name=name]", name), typ("[name=amount]", amount),
                     point("button[value=generate]" if generate_invoices else "form .btn-primary", "Ready")])


def run_add_fee_and_invoice(m, args, request=None):
    from apps.academics.models import SchoolClass, Term
    from apps.finance import services as fin
    term = Term.objects.get(pk=args["term_id"], school=m.school)
    msg = []
    if args.get("fee"):
        f = args["fee"]
        fin.add_fee_item(membership=m, term=term, name=f["name"], amount_kobo=f["amount_kobo"], is_optional=f["optional"],
                         classes=list(SchoolClass.objects.filter(school=m.school, pk__in=f["class_ids"])), request=request)
        msg.append("Fee added.")
    if args.get("generate"):
        msg.append(f"{fin.generate_invoices(membership=m, term=term, request=request)} invoice(s) created.")
    return {"message": " ".join(msg), "url": reverse("finance:fees") + f"?term={term.pk}"}


@tool("record_expense", "Record a school expense.",
      {"category": {"type": "string", "description": "salaries, utilities, supplies, maintenance, transport, other"},
       "description": {"type": "string"}, "amount": {"type": "string"}, "date": {"type": "string"},
       "reference": {"type": "string"}},
      perm="finance.manage", module="finance", action=True, required=("category", "description", "amount"))
def record_expense(m, category, description, amount, date="", reference=""):
    from apps.finance.models import Expense
    if category not in dict(Expense.CATEGORIES):
        raise ToolError("Category must be one of: " + ", ".join(dict(Expense.CATEGORIES)))
    k, d = _kobo(amount), _date(date, TODAY())
    return proposal({"category": category, "description": str(description)[:200], "amount_kobo": k,
                     "date": d.isoformat(), "reference": str(reference)[:100]},
                    f"Record expense {_naira(k)} — {description} ({category}, {d:%d %b %Y}).",
                    [go(reverse("finance:expenses"), "Opening Expenses"), pick("[name=category]", category),
                     typ("[name=description]", description), typ("[name=amount]", k / 100),
                     point("form .btn-primary", "Ready to save")])


def run_record_expense(m, args, request=None):
    from apps.finance import services as fin
    fin.record_expense(membership=m, category=args["category"], description=args["description"],
                       amount_kobo=args["amount_kobo"], spent_on=_date(args["date"]), reference=args["reference"],
                       request=request)
    return {"message": "Expense recorded.", "url": reverse("finance:expenses")}


# ================================================================== Campus Store

def _variant(m, text):
    from apps.store.models import Variant
    t = str(text).strip()
    qs = Variant.objects.filter(school=m.school, product__is_active=True).select_related("product")
    words = t.split()
    cand = qs.filter(Q(sku__iexact=t)) or qs.filter(*[Q(product__name__icontains=w) | Q(label__icontains=w)
                                                      for w in words])
    return _one(cand, "store item", t, lambda v: f"{v.product.name} – {v.label} ({v.stock} in stock)")


@tool("store_sale", "Record a Campus Store sale (payment already received in cash, transfer or POS).",
      {"items": {"type": "array", "items": {"type": "object", "properties": {
          "item": {"type": "string", "description": "product and size, e.g. 'shirt size 10'"},
          "quantity": {"type": "integer"}}, "required": ["item", "quantity"]}},
       "method": {"type": "string", "enum": ["cash", "transfer", "pos"]}, "reference": {"type": "string"},
       "student": {"type": "string"}},
      perm="store.manage", module="campus_store", action=True, required=("items", "method"))
def store_sale(m, items, method, reference="", student=""):
    lines, total, out = [], 0, []
    for it in items:
        v, q = _variant(m, it.get("item", "")), int(it.get("quantity", 0))
        if q <= 0 or q > v.stock:
            raise ToolError(f"Only {v.stock} of {v.product.name} ({v.label}) in stock.")
        lines.append([v.pk, q])
        total += v.price_kobo * q
        out.append(f"{q} × {v.product.name} ({v.label}) @ {_naira(v.price_kobo)}")
    if method in ("transfer", "pos") and not reference:
        raise ToolError("Transfer and POS sales need a reference.")
    s = find_student(m, student) if student else None
    return proposal({"lines": lines, "method": method, "reference": str(reference)[:100],
                     "student_id": s.pk if s else None},
                    "Sell " + "; ".join(out) + f". Total {_naira(total)} by {method}"
                    f"{f' for {s.full_name}' if s else ''}.",
                    [go(reverse("store:pos"), "Opening the till")] + [typ(f"[name=q{vid}]", q) for vid, q in lines] +
                    [pick("[name=method]", method), typ("[name=reference]", reference),
                     typ("[name=student]", s.admission_number if s else ""), point("form .btn-primary", "Ready")])


def run_store_sale(m, args, request=None):
    from apps.store import services as st
    from apps.students.models import Student
    s = Student.objects.get(pk=args["student_id"], school=m.school) if args.get("student_id") else None
    sale = st.sell(membership=m, items=[tuple(x) for x in args["lines"]], method=args["method"], student=s,
                   reference=args["reference"], request=request)
    return {"message": f"Sale {sale.number} recorded.", "url": reverse("store:sale", args=[sale.pk])}


@tool("store_receive_stock", "Add delivered stock to a Campus Store item.",
      {"item": {"type": "string"}, "quantity": {"type": "integer"}, "note": {"type": "string"}},
      perm="store.manage", module="campus_store", action=True, required=("item", "quantity"))
def store_receive_stock(m, item, quantity, note=""):
    v = _variant(m, item)
    if int(quantity) <= 0:
        raise ToolError("Quantity must be above 0.")
    return proposal({"variant_id": v.pk, "quantity": int(quantity), "note": str(note)[:200]},
                    f"Receive {quantity} × {v.product.name} ({v.label}); stock becomes {v.stock + int(quantity)}.",
                    [go(reverse("store:product", args=[v.product_id]), f"Opening {v.product.name}"),
                     typ(f"form:has(input[value='{v.pk}']) [name=quantity]", quantity),
                     point(f"form:has(input[value='{v.pk}']) button", "Ready")])


def run_store_receive_stock(m, args, request=None):
    from apps.store import services as st
    from apps.store.models import Variant
    v = Variant.objects.get(pk=args["variant_id"], school=m.school)
    st.receive(membership=m, variant=v, quantity=args["quantity"], note=args["note"], request=request)
    return {"message": "Stock received.", "url": reverse("store:product", args=[v.product_id])}


# ================================================================== operations modules (generic)

def _ops_section(m, module, section):
    from apps.ops.sections import MODULE_SECTIONS, MANAGE
    secs = MODULE_SECTIONS.get(module)
    if not secs:
        raise ToolError("Unknown module. Options: " + ", ".join(MODULE_SECTIONS))
    sec = next((s for s in secs if s.key == section), None)
    if sec is None:
        raise ToolError(f"Unknown section. Options for {module}: " + ", ".join(s.key for s in secs))
    if not m.has_perm(f"{module}.view") or (sec.see == MANAGE and not m.has_perm(f"{module}.manage")):
        raise ToolError("You don't have access to that.")
    return sec


@tool("ops_add_record", "Add a record in an operations module (library, transport, boarding, health, hr, procurement, "
      "facilities, security, clubs, certificates, complaints). Use ops_list first to learn the fields. Students are "
      "given by admission number; money in naira; dates YYYY-MM-DD.",
      {"module": {"type": "string"}, "section": {"type": "string"}, "fields": {"type": "object"}},
      perm="dashboard.view", module="dashboard", action=True, required=("module", "section", "fields"))
def ops_add_record(m, module, section, fields):
    from apps.ops.views import _can_add, build_form
    sec = _ops_section(m, module, section)
    if not _can_add(m, m.has_perm(f"{module}.manage"), sec):
        raise ToolError("You can't add records there.")
    data = {k: ("on" if v is True else v) for k, v in dict(fields).items() if v not in (None, False)}
    if "student" in data:
        data["student"] = find_student(m, data["student"]).admission_number
    form = build_form(sec, m, data)
    if not form.is_valid():
        raise ToolError("Fix these fields: " + "; ".join(f"{k}: {' '.join(v)}" for k, v in form.errors.items()))
    url = reverse("ops:section", args=[module, section])
    return proposal({"module": module, "section": section, "data": data},
                    f"{sec.add_label} ({module}): " + ", ".join(f"{k} = {v}" for k, v in data.items()),
                    [go(url, f"Opening {sec.title}")] +
                    [(check(f"#id_{k}") if v == "on" else typ(f"#id_{k}", v)) for k, v in data.items()] +
                    [point("form.card .btn-primary", "Ready to save")])


def run_ops_add_record(m, args, request=None):
    from apps.ops import services as S
    from apps.ops.views import build_form
    sec = _ops_section(m, args["module"], args["section"])
    form = build_form(sec, m, args["data"])
    if not form.is_valid():
        raise ToolError("The details are no longer valid: " + str(dict(form.errors)))
    S.create(m, sec, form.save(commit=False), args["module"], request=request)
    return {"message": "Saved.", "url": reverse("ops:section", args=[args["module"], args["section"]])}


@tool("ops_record_action", "Do a row action in an operations module, e.g. return a book, approve leave, check a "
      "visitor out, resolve a complaint, revoke a certificate. Get record ids and action names from ops_list.",
      {"module": {"type": "string"}, "section": {"type": "string"}, "record_id": {"type": "integer"},
       "action": {"type": "string"}, "note": {"type": "string"}},
      perm="dashboard.view", module="dashboard", action=True, required=("module", "section", "record_id", "action"))
def ops_record_action(m, module, section, record_id, action, note=""):
    from apps.ops.views import _allowed_actions
    sec = _ops_section(m, module, section)
    manager = m.has_perm(f"{module}.manage")
    qs = sec.model.objects.filter(school=m.school)
    if not manager and sec.scope:
        qs = sec.scope(m, qs)
    obj = qs.filter(pk=record_id).first()
    if obj is None:
        raise ToolError("No such record that you can see.")
    act = next((a for a in _allowed_actions(m, manager, sec, obj) if a.name == action), None)
    if act is None:
        raise ToolError("That action isn't available for this record.")
    if act.note and act.danger and not str(note).strip():
        raise ToolError(f"{act.note} is required.")
    return proposal({"module": module, "section": section, "record_id": obj.pk, "action": action,
                     "note": str(note)[:300]},
                    f"{act.label}: {obj}{f' — {note}' if note else ''}",
                    [go(reverse("ops:section", args=[module, section]), f"Opening {sec.title}"),
                     typ(f"form[action$='/{obj.pk}/{action}/'] [name=note]", note) if note else say(""),
                     point(f"form[action$='/{obj.pk}/{action}/'] button", act.label)])


def run_ops_record_action(m, args, request=None):
    from apps.ops import services as S
    sec = _ops_section(m, args["module"], args["section"])
    act = next(a for a in sec.actions if a.name == args["action"])
    obj = sec.model.objects.get(pk=args["record_id"], school=m.school)
    msg = S.run_action(m, sec, act, obj, args.get("note", ""), args["module"], request=request)
    return {"message": msg, "url": reverse("ops:section", args=[args["module"], args["section"]])}


# ================================================================== timetable & lesson notes

DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]


@tool("propose_lesson_note", "Write a lesson note for a class and subject the user teaches (you draft all the content: "
      "objectives, materials, step-by-step content, pupils' activities, evaluation questions, assignment), suitable "
      "for the Nigerian curriculum and the class level. Saved as a draft (or submitted) after the user confirms.",
      {"class_name": {"type": "string"}, "subject": {"type": "string"}, "week_of": {"type": "string"},
       "topic": {"type": "string"}, "objectives": {"type": "string"}, "materials": {"type": "string"},
       "content": {"type": "string"}, "activities": {"type": "string"}, "evaluation": {"type": "string"},
       "assignment": {"type": "string"}, "submit": {"type": "boolean"}},
      perm="academics.view", module="academics", action=True,
      required=("class_name", "subject", "topic", "objectives", "content"))
def propose_lesson_note(m, class_name, subject, topic, objectives, content, week_of="", materials="", activities="",
                        evaluation="", assignment="", submit=False):
    from apps.planning.services import can_write, monday
    c, subj = find_class(m, class_name), find_subject(m, subject)
    if not can_write(m, c, subj):
        raise ToolError("The user doesn't teach that subject in that class.")
    week = monday(_date(week_of, TODAY()))
    args = {"class_id": c.pk, "subject_id": subj.pk, "week": week.isoformat(), "topic": str(topic)[:200],
            "objectives": str(objectives)[:3000], "materials": str(materials)[:2000], "content": str(content)[:8000],
            "activities": str(activities)[:3000], "evaluation": str(evaluation)[:3000],
            "assignment": str(assignment)[:2000], "submit": bool(submit)}
    return proposal(args, f"Lesson note — {subj.name} · {c.name} · week of {week:%d %b}: {args['topic']}\n\n"
                          f"Objectives:\n{args['objectives']}\n\nContent:\n{args['content'][:600]}"
                          f"{'…' if len(args['content']) > 600 else ''}"
                          f"\n\n{'It will be submitted for vetting.' if submit else 'Saved as a draft you can edit.'}",
                    [go(reverse("planning:note_new"), "Opening a new lesson note"), pick("#id_school_class", c.pk),
                     pick("#id_subject", subj.pk), typ("#id_week_starting", week.isoformat()),
                     typ("#id_topic", args["topic"], "Writing the topic"), typ("#id_objectives", args["objectives"]),
                     typ("#id_content", args["content"][:400], "Writing the lesson"),
                     typ("#id_evaluation", args["evaluation"]), point("form .btn-primary", "Ready")])


def run_propose_lesson_note(m, args, request=None):
    from apps.academics.models import SchoolClass, Subject
    from apps.planning import services as pl
    data = {k: args[k] for k in ("topic", "objectives", "materials", "content", "activities", "evaluation", "assignment")}
    data.update(school_class=SchoolClass.objects.get(pk=args["class_id"], school=m.school),
                subject=Subject.objects.get(pk=args["subject_id"], school=m.school), week_starting=_date(args["week"]))
    n = pl.save_note(membership=m, data=data, ai_assisted=True, request=request)
    if args.get("submit"):
        pl.submit(membership=m, note=n, request=request)
    return {"message": "Lesson note submitted for vetting." if args.get("submit") else "Lesson note saved as a draft.",
            "url": reverse("planning:note", args=[n.pk])}


@tool("review_lesson_note", "Approve or return a submitted lesson note (reviewers only). Use list_lesson_notes for ids.",
      {"note_id": {"type": "integer"}, "decision": {"type": "string", "enum": ["approve", "return"]},
       "comment": {"type": "string"}},
      perm="lessonnotes.review", module="academics", action=True, required=("note_id", "decision"))
def review_lesson_note(m, note_id, decision, comment=""):
    from apps.planning.models import LessonNote
    n = LessonNote.objects.filter(pk=note_id, school=m.school, status=LessonNote.SUBMITTED).select_related(
        "teacher", "subject", "school_class").first()
    if n is None:
        raise ToolError("No submitted lesson note with that id.")
    if decision == "return" and not str(comment).strip():
        raise ToolError("Say what the teacher should change.")
    return proposal({"note_id": n.pk, "approve": decision == "approve", "comment": str(comment)[:2000]},
                    f"{'Approve' if decision == 'approve' else 'Return'} {n.teacher.full_name}'s lesson note: {n}"
                    f"{f' — {comment}' if comment else ''}",
                    [go(reverse("planning:note", args=[n.pk]), "Opening the lesson note"),
                     typ("[name=comment]", comment), point(f"button[value={decision}]", decision.capitalize())])


def run_review_lesson_note(m, args, request=None):
    from apps.planning import services as pl
    from apps.planning.models import LessonNote
    n = LessonNote.objects.get(pk=args["note_id"], school=m.school)
    pl.review(membership=m, note=n, approve=args["approve"], comment=args["comment"], request=request)
    return {"message": "Done.", "url": reverse("planning:note", args=[n.pk])}


@tool("set_timetable_slot", "Put a subject (or a label like Assembly) into a class's timetable, or clear it.",
      {"class_name": {"type": "string"}, "day": {"type": "string", "enum": DAY_NAMES},
       "period": {"type": "string", "description": "period name, e.g. 'Period 3', or start time 10:00"},
       "subject": {"type": "string", "description": "empty to clear"}, "label": {"type": "string"},
       "room": {"type": "string"}},
      perm="academics.manage", module="academics", action=True, required=("class_name", "day", "period"))
def set_timetable_slot(m, class_name, day, period, subject="", label="", room=""):
    from apps.academics.models import ClassSubject
    from apps.planning.models import Period
    c = find_class(m, class_name)
    if day not in DAY_NAMES:
        raise ToolError("Day must be Monday to Saturday.")
    t = str(period).strip()
    p = Period.objects.filter(school=m.school, name__iexact=t).first()
    if p is None:
        try:
            p = Period.objects.filter(school=m.school, start_time=datetime.time.fromisoformat(t)).first()
        except ValueError:
            p = None
    if p is None:
        raise ToolError("No period with that name or start time. Periods: " +
                        ", ".join(str(x) for x in Period.objects.filter(school=m.school)))
    cs = None
    if subject:
        subj = find_subject(m, subject)
        cs = ClassSubject.objects.filter(school_class=c, subject=subj).select_related("teacher").first()
        if cs is None:
            raise ToolError(f"{subj.name} isn't assigned to {c.name}.")
    what = (cs.subject.name if cs else label) or "empty"
    return proposal({"class_id": c.pk, "day": DAY_NAMES.index(day), "period_id": p.pk,
                     "class_subject_id": cs.pk if cs else None, "label": str(label)[:60], "room": str(room)[:40]},
                    f"{c.name}, {day.capitalize()} {p}: {what}{f' in {room}' if room else ''}.",
                    [go(reverse("planning:timetable") + f"?class={c.pk}", f"Opening {c.name}'s timetable"),
                     say(f"{day.capitalize()} · {p.name} → {what}")])


def run_set_timetable_slot(m, args, request=None):
    from apps.academics.models import ClassSubject, SchoolClass
    from apps.planning import services as pl
    from apps.planning.models import Period
    c = SchoolClass.objects.get(pk=args["class_id"], school=m.school)
    cs = ClassSubject.objects.get(pk=args["class_subject_id"], school_class=c) if args.get("class_subject_id") else None
    pl.set_slot(membership=m, school_class=c, day=args["day"], period=Period.objects.get(pk=args["period_id"],
                                                                                         school=m.school),
                class_subject=cs, label=args["label"], room=args["room"], request=request)
    return {"message": "Timetable updated.", "url": reverse("planning:timetable") + f"?class={c.pk}"}


# ================================================================== CBT

def _bank(m, text):
    from apps.cbt.models import QuestionBank
    from apps.cbt.services import can_manage_subject
    t = str(text).strip()
    qs = QuestionBank.objects.filter(school=m.school).select_related("subject")
    b = _one(qs.filter(name__iexact=t) or qs.filter(name__icontains=t), "question bank", t, lambda x: x.name)
    if not can_manage_subject(m, b.subject):
        raise ToolError("The user doesn't teach this bank's subject.")
    return b


@tool("add_cbt_questions", "Add multiple-choice questions to a CBT question bank (you write them: clear stems, 4 "
      "options, one correct answer, a short explanation, pitched at the class level and the Nigerian curriculum / "
      "WAEC-NECO-JAMB style when asked). Creates the bank if a subject is given and it doesn't exist.",
      {"bank": {"type": "string", "description": "bank name"}, "subject": {"type": "string",
                                                                      "description": "needed only for a new bank"},
       "questions": {"type": "array", "maxItems": 50, "items": {"type": "object", "properties": {
           "text": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}},
           "correct": {"type": "string", "description": "letter A–E"}, "marks": {"type": "integer"},
           "topic": {"type": "string"}, "explanation": {"type": "string"}}, "required": ["text", "options", "correct"]}}},
      perm="academics.view", module="academics", action=True, required=("bank", "questions"))
def add_cbt_questions(m, bank, questions, subject=""):
    from apps.cbt.models import LETTERS, QuestionBank
    from apps.cbt.services import can_manage_subject
    t = str(bank).strip()
    existing = QuestionBank.objects.filter(school=m.school, name__iexact=t).select_related("subject").first()
    if existing is None and not subject:
        b = _bank(m, t)
    elif existing is None:
        subj = find_subject(m, subject)
        if not can_manage_subject(m, subj):
            raise ToolError("The user doesn't teach that subject.")
        b = None
    else:
        b = _bank(m, existing.name)
    clean = []
    for i, q in enumerate(questions[:50], start=1):
        opts = [str(o).strip() for o in q.get("options", []) if str(o).strip()][:5]
        letter = str(q.get("correct", "")).strip().upper()[:1]
        if not str(q.get("text", "")).strip() or len(opts) < 2 or letter not in LETTERS[:len(opts)]:
            raise ToolError(f"Question {i} needs text, 2–5 options and a correct letter.")
        clean.append({"text": str(q["text"])[:3000], "options": opts, "correct": LETTERS.index(letter),
                      "marks": max(1, min(int(q.get("marks") or 1), 20)), "topic": str(q.get("topic", ""))[:120],
                      "explanation": str(q.get("explanation", ""))[:2000]})
    preview = "\n".join(f"{i}. {q['text'][:90]} [{LETTERS[q['correct']]}]" for i, q in enumerate(clean[:8], start=1))
    target = b.name if b else f"new bank “{t}” ({subj.name})"
    return proposal({"bank_id": b.pk if b else None, "new_bank": None if b else {"name": t, "subject_id": subj.pk},
                     "questions": clean},
                    f"Add {len(clean)} question(s) to {target}:\n{preview}{chr(10) + '…' if len(clean) > 8 else ''}",
                    [go(reverse("cbt:bank", args=[b.pk]) if b else reverse("cbt:home"), "Opening the question bank"),
                     typ("[name=text]", clean[0]["text"], "Adding questions")])


def run_add_cbt_questions(m, args, request=None):
    from apps.academics.models import Subject
    from apps.cbt import services as cbt
    from apps.cbt.models import QuestionBank
    if args.get("bank_id"):
        b = QuestionBank.objects.get(pk=args["bank_id"], school=m.school)
    else:
        b = cbt.create_bank(membership=m, subject=Subject.objects.get(pk=args["new_bank"]["subject_id"],
                                                                      school=m.school),
                            name=args["new_bank"]["name"], request=request)
    for q in args["questions"]:
        cbt.add_question(membership=m, bank=b, ai=True, **q)
    return {"message": f"{len(args['questions'])} question(s) added to {b.name}.", "url": reverse("cbt:bank", args=[b.pk])}


@tool("create_cbt_test", "Create (and optionally publish) a CBT test for a class from a question bank.",
      {"title": {"type": "string"}, "bank": {"type": "string"}, "class_name": {"type": "string"},
       "kind": {"type": "string", "enum": ["practice", "ca", "exam", "mock"]},
       "number_of_questions": {"type": "integer"}, "duration_minutes": {"type": "integer"},
       "opens": {"type": "string", "description": "YYYY-MM-DD HH:MM"}, "closes": {"type": "string"},
       "show_results": {"type": "string", "enum": ["immediately", "after_close", "never"]},
       "publish": {"type": "boolean"}},
      perm="academics.view", module="academics", action=True,
      required=("title", "bank", "class_name", "number_of_questions", "duration_minutes", "opens", "closes"))
def create_cbt_test(m, title, bank, class_name, number_of_questions, duration_minutes, opens, closes, kind="practice",
                    show_results="after_close", publish=False):
    from apps.cbt.services import can_manage_subject
    b, c = _bank(m, bank), find_class(m, class_name)
    if not can_manage_subject(m, b.subject, c):
        raise ToolError(f"The user doesn't teach {b.subject.name} in {c.name}.")
    try:
        o, cl = (timezone.make_aware(datetime.datetime.fromisoformat(str(x).replace("T", " "))) for x in (opens, closes))
    except ValueError as exc:
        raise ToolError("Times must look like 2026-12-10 09:00.") from exc
    n, avail = int(number_of_questions), b.questions.filter(is_active=True).count()
    if not 1 <= n <= avail:
        raise ToolError(f"The bank has {avail} question(s).")
    args = {"title": str(title)[:160], "bank_id": b.pk, "class_id": c.pk, "kind": kind, "n": n,
            "minutes": max(1, min(int(duration_minutes), 300)), "opens": o.isoformat(), "closes": cl.isoformat(),
            "show": show_results, "publish": bool(publish)}
    return proposal(args, f"CBT “{args['title']}” for {c.name}: {n} questions from {b.name}, {args['minutes']} min, "
                          f"{timezone.localtime(o):%a %d %b %H:%M} – {timezone.localtime(cl):%a %d %b %H:%M}"
                          f"{', published to students' if publish else ' (draft)'}.",
                    [go(reverse("cbt:test_new"), "Opening a new test"), typ("#id_title", args["title"]),
                     pick("#id_bank", b.pk), pick("#id_school_class", c.pk), typ("#id_number_of_questions", n),
                     typ("#id_duration_minutes", args["minutes"]), point("form .btn-primary", "Ready")])


def run_create_cbt_test(m, args, request=None):
    from apps.academics.models import SchoolClass
    from apps.cbt import services as cbt
    from apps.cbt.models import QuestionBank, Test
    data = {"title": args["title"], "kind": args["kind"], "bank": QuestionBank.objects.get(pk=args["bank_id"],
                                                                                           school=m.school),
            "school_class": SchoolClass.objects.get(pk=args["class_id"], school=m.school), "number_of_questions": args["n"],
            "duration_minutes": args["minutes"], "opens_at": datetime.datetime.fromisoformat(args["opens"]),
            "closes_at": datetime.datetime.fromisoformat(args["closes"]), "attempts_allowed": 1,
            "show_results": args["show"], "component": None}
    t = cbt.save_test(membership=m, data=data, request=request)
    if args.get("publish"):
        cbt.set_status(membership=m, test=t, status=Test.PUBLISHED, request=request)
    return {"message": "Test created" + (" and published." if args.get("publish") else "."),
            "url": reverse("cbt:test", args=[t.pk])}


RUNNERS = {
    "add_cbt_questions": run_add_cbt_questions, "create_cbt_test": run_create_cbt_test,
    "propose_lesson_note": run_propose_lesson_note, "review_lesson_note": run_review_lesson_note,
    "set_timetable_slot": run_set_timetable_slot,
    "send_message": run_send_message, "propose_announcement": run_announcement, "propose_event": run_event,
    "register_student": run_register_student, "move_student_class": run_move_student_class,
    "update_student": run_update_student,
    "set_student_status": run_set_student_status, "invite_member": run_invite_member,
    "change_member_role": run_change_member_role, "verify_guardian": run_verify_guardian,
    "create_class": run_create_class, "take_attendance": run_take_attendance, "enter_scores": run_enter_scores,
    "results_workflow": run_results_workflow, "record_fee_payment": run_record_fee_payment,
    "add_fee_and_invoice": run_add_fee_and_invoice, "record_expense": run_record_expense,
    "store_sale": run_store_sale, "store_receive_stock": run_store_receive_stock,
    "ops_add_record": run_ops_add_record, "ops_record_action": run_ops_record_action,
}
