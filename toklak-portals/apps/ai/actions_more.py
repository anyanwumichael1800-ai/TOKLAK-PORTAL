"""More things Omega can DO: any form on any page, the school year set-up, subjects,
and sample students for trying the app. Same rules as actions.py: propose first,
run only after the member presses Confirm."""
import random

from django.urls import reverse

from .actions import _date, find_class, find_member, find_subject, go, point, proposal, say, TODAY
from .tools import ToolError, tool


# ================================================================== any form on any page

@tool("read_page", "Open any page of the app (as this user) and read it: its headings, links and every form with "
      "field names, labels, types, choices and buttons. Use before fill_form for anything without a dedicated "
      "tool. page = a page name, a URL name like 'academics:setup', or a path like '/app/academics/setup/'.",
      {"page": {"type": "string"}}, perm="dashboard.view", module="dashboard", required=("page",))
def read_page(m, page):
    from . import pages
    return pages.read(m, page)


@tool("fill_form", "Do ANYTHING that has a form in the app: fill a form on a page and submit it with a button, "
      "after the user confirms. Call read_page first and use its field names, form number and button text. "
      "fields = {field name: value}; for choices give the option value or its label; checkboxes true/false. "
      "Never touch hidden fields: pick the form whose hidden values are right instead.",
      {"page": {"type": "string"}, "form": {"type": "integer"},
       "fields": {"type": "object", "additionalProperties": True},
       "button": {"type": "string"}},
      perm="dashboard.view", module="dashboard", action=True, required=("page", "fields"))
def fill_form(m, page, fields, form=None, button=""):
    from . import pages
    p = pages.prepare(m, page, form, fields, button)
    steps = [go(p["page"], f"Opening {p['about'] or 'the page'}")]
    for k, v in p["fields"].items():
        sel = f"[name='{k}']"
        t = p["types"][k]
        if t in ("select", "radio"):
            steps.append({"op": "select", "sel": sel, "value": v if not isinstance(v, list) else v[0],
                          "form": p["form"], "say": p["labels"][k]})
        elif t == "checkbox":
            steps.append({"op": "check", "sel": sel, "on": bool(v), "form": p["form"], "say": p["labels"][k]})
        else:
            steps.append({"op": "type", "sel": sel, "text": str(v), "form": p["form"], "say": p["labels"][k]})
    btn = p["button"]
    bsel = (f"button[name='{btn['name']}'][value='{btn['value']}'], input[type=submit][name='{btn['name']}']"
            if btn.get("name") else "button[type=submit], button:not([type]), input[type=submit]")
    steps.append({"op": "point", "sel": bsel, "form": p["form"], "say": f"Ready to press “{btn['text'] or 'Save'}”"})
    lines = "\n".join(f"• {p['labels'][k]}: {v}" for k, v in p["shown"].items())
    summary = f"On {p['about'] or p['page']}, press “{btn['text'] or 'Save'}” with:\n{lines}"
    return proposal({k: p[k] for k in ("page", "form", "action", "fields", "button", "types")}, summary, steps)


def run_fill_form(m, args, request=None):
    from . import pages
    return pages.submit(m, args)


# ================================================================== school year set-up

def _year(m, text):
    from apps.academics.access import current_year
    from apps.academics.models import AcademicYear
    if not text:
        y = current_year(m.school)
        if y is None:
            raise ToolError("There is no current academic year. Create one first (create_academic_year).")
        return y
    qs = AcademicYear.objects.filter(school=m.school)
    y = qs.filter(name__iexact=str(text).strip()).first() or qs.filter(name__icontains=str(text).strip()).first()
    if y is None:
        raise ToolError(f"No academic year called “{text}”. Years: " + ", ".join(qs.values_list("name", flat=True)))
    return y


@tool("create_academic_year", "Create an academic year (e.g. '2026/2027') with start and end dates; it can be made "
      "the current year.",
      {"name": {"type": "string"}, "start_date": {"type": "string"}, "end_date": {"type": "string"},
       "make_current": {"type": "boolean"}},
      perm="academics.manage", module="academics", action=True, required=("name", "start_date", "end_date"))
def create_academic_year(m, name, start_date, end_date, make_current=True):
    s, e = _date(start_date), _date(end_date)
    if e <= s:
        raise ToolError("The year must end after it starts.")
    args = {"name": str(name).strip()[:40], "start": s.isoformat(), "end": e.isoformat(), "current": bool(make_current)}
    return proposal(args, f"Create academic year {args['name']} ({s:%d %b %Y} – {e:%d %b %Y})"
                          f"{' and make it the current year' if make_current else ''}.",
                    [go(reverse("academics:setup"), "Opening Years & terms"), point("[name='y-name']", "New academic year")])


def run_create_academic_year(m, args, request=None):
    from apps.academics import services as ac
    y = ac.create_year(school=m.school, name=args["name"], start_date=_date(args["start"]), end_date=_date(args["end"]),
                       make_current=args["current"], request=request)
    return {"message": f"Academic year {y.name} created.", "url": reverse("academics:setup")}


@tool("create_term", "Add a term (or semester) to an academic year (default: the current year); it can be made the "
      "current term.",
      {"name": {"type": "string"}, "start_date": {"type": "string"}, "end_date": {"type": "string"},
       "year": {"type": "string"}, "order": {"type": "integer"}, "make_current": {"type": "boolean"}},
      perm="academics.manage", module="academics", action=True, required=("name", "start_date", "end_date"))
def create_term(m, name, start_date, end_date, year="", order=None, make_current=True):
    y = _year(m, year)
    s, e = _date(start_date), _date(end_date)
    if e <= s:
        raise ToolError("The term must end after it starts.")
    if s < y.start_date or e > y.end_date:
        raise ToolError(f"Term dates must fall inside {y.name} ({y.start_date:%d %b %Y} – {y.end_date:%d %b %Y}).")
    n = order or (y.terms.count() + 1)
    args = {"year_id": y.pk, "name": str(name).strip()[:40], "start": s.isoformat(), "end": e.isoformat(),
            "order": max(1, min(int(n), 12)), "current": bool(make_current)}
    return proposal(args, f"Add {args['name']} to {y.name} ({s:%d %b} – {e:%d %b %Y})"
                          f"{' and make it the current term' if make_current else ''}.",
                    [go(reverse("academics:setup"), "Opening Years & terms"), say(f"Adding {args['name']} to {y.name}")])


def run_create_term(m, args, request=None):
    from apps.academics import services as ac
    from apps.academics.models import AcademicYear
    y = AcademicYear.objects.get(pk=args["year_id"], school=m.school)
    t = ac.create_term(year=y, name=args["name"], order=args["order"], start_date=_date(args["start"]),
                       end_date=_date(args["end"]), make_current=args["current"], request=request)
    return {"message": f"{t.name} added to {y.name}.", "url": reverse("academics:setup")}


@tool("set_current_term", "Make a term the ACTIVE / current term (and its year the current year). "
      "Use for 'activate the term', 'make First Term active'.",
      {"term": {"type": "string"}, "year": {"type": "string"}},
      perm="academics.manage", module="academics", action=True, required=("term",))
def set_current_term(m, term, year=""):
    from apps.academics.models import Term
    qs = Term.objects.filter(school=m.school).select_related("academic_year")
    if year:
        qs = qs.filter(academic_year=_year(m, year))
    t = str(term).strip()
    hits = list(qs.filter(name__iexact=t)) or list(qs.filter(name__icontains=t))
    if not hits:
        names = "; ".join(f"{x.name} ({x.academic_year.name})" for x in qs[:12]) or "none yet: create one first"
        raise ToolError(f"No term called “{term}”. Terms: {names}.")
    if len(hits) > 1:
        cur = [x for x in hits if x.academic_year.is_current]
        if len(cur) == 1:
            hits = cur
        else:
            raise ToolError("Several terms match: " + "; ".join(f"{x.name} ({x.academic_year.name})" for x in hits[:5])
                            + ". Ask which year.")
    x = hits[0]
    if x.is_current:
        raise ToolError(f"{x.name} ({x.academic_year.name}) is already the current term.")
    return proposal({"term_id": x.pk}, f"Make {x.name} ({x.academic_year.name}) the current term.",
                    [go(reverse("academics:setup"), "Opening Years & terms"),
                     point(f"input[name='term'][value='{x.pk}'] ~ button, button[value='current_term']",
                           f"Make {x.name} current")])


def run_set_current_term(m, args, request=None):
    from apps.academics import services as ac
    from apps.academics.models import Term
    t = Term.objects.select_related("academic_year").get(pk=args["term_id"], school=m.school)
    ac.set_current_term(term=t, request=request)
    return {"message": f"{t.name} ({t.academic_year.name}) is now the current term.", "url": reverse("academics:setup")}


@tool("set_current_year", "Make an academic year the current year.", {"year": {"type": "string"}},
      perm="academics.manage", module="academics", action=True, required=("year",))
def set_current_year(m, year):
    y = _year(m, year)
    if y.is_current:
        raise ToolError(f"{y.name} is already the current year.")
    return proposal({"year_id": y.pk}, f"Make {y.name} the current academic year.",
                    [go(reverse("academics:setup"), "Opening Years & terms")])


def run_set_current_year(m, args, request=None):
    from apps.academics import services as ac
    from apps.academics.models import AcademicYear
    y = AcademicYear.objects.get(pk=args["year_id"], school=m.school)
    ac.set_current_year(year=y, request=request)
    return {"message": f"{y.name} is now the current academic year.", "url": reverse("academics:setup")}


# ================================================================== subjects

@tool("create_subject", "Add a subject to the school (e.g. 'Mathematics', code 'MTH').",
      {"name": {"type": "string"}, "code": {"type": "string"}},
      perm="academics.manage", module="academics", action=True, required=("name",))
def create_subject(m, name, code=""):
    from apps.academics.models import Subject
    n = str(name).strip()[:80]
    if not n:
        raise ToolError("Give the subject's name.")
    if Subject.objects.filter(school=m.school, name__iexact=n).exists():
        raise ToolError(f"{n} already exists.")
    return proposal({"name": n, "code": str(code).strip()[:12]}, f"Add the subject {n}{f' ({code})' if code else ''}.",
                    [go(reverse("academics:subjects"), "Opening Subjects"), say(f"Adding {n}")])


def run_create_subject(m, args, request=None):
    from apps.academics import services as ac
    s = ac.create_subject(school=m.school, name=args["name"], code=args.get("code", ""), request=request)
    return {"message": f"Subject {s.name} added.", "url": reverse("academics:subjects")}


@tool("assign_subject", "Add a subject to a class, optionally with the teacher who teaches it.",
      {"class_name": {"type": "string"}, "subject": {"type": "string"}, "teacher": {"type": "string"}},
      perm="academics.manage", module="academics", action=True, required=("class_name", "subject"))
def assign_subject(m, class_name, subject, teacher=""):
    c, s = find_class(m, class_name), find_subject(m, subject)
    t = find_member(m, teacher) if teacher else None
    return proposal({"class_id": c.pk, "subject_id": s.pk, "teacher_id": t.user_id if t else None},
                    f"Add {s.name} to {c.name}{f', taught by {t.user.full_name}' if t else ''}.",
                    [go(reverse("academics:class", args=[c.pk]), f"Opening {c.name}"), say(f"Adding {s.name}")])


def run_assign_subject(m, args, request=None):
    from apps.academics import services as ac
    from apps.academics.models import SchoolClass, Subject
    from apps.accounts.models import User
    c = SchoolClass.objects.get(pk=args["class_id"], school=m.school)
    s = Subject.objects.get(pk=args["subject_id"], school=m.school)
    t = User.objects.get(pk=args["teacher_id"]) if args.get("teacher_id") else None
    ac.assign_subject(school_class=c, subject=s, teacher=t, request=request)
    return {"message": f"{s.name} added to {c.name}.", "url": reverse("academics:class", args=[c.pk])}


# ================================================================== sample students (for trying the app)

BOYS = ["Chinedu", "Emeka", "Tunde", "Ifeanyi", "Musa", "Segun", "Obinna", "Kelechi", "Ibrahim", "Femi", "Chukwudi",
        "Yusuf", "Babatunde", "Uche", "Abdullahi", "Olumide", "Nnamdi", "Sani", "Tobi", "Kunle"]
GIRLS = ["Ngozi", "Zainab", "Amaka", "Funmilayo", "Aisha", "Chiamaka", "Bolanle", "Halima", "Adaeze", "Folake",
         "Nkechi", "Hauwa", "Temitope", "Ifeoma", "Fatima", "Yetunde", "Chisom", "Blessing", "Kemi", "Amina"]
SURNAMES = ["Okafor", "Adeyemi", "Musa", "Okeke", "Balogun", "Bello", "Eze", "Nwosu", "Ibrahim", "Ogunleye", "Obi",
            "Sani", "Fashola", "Udeh", "Danjuma", "Adewale", "Nnamdi", "Lawal", "Okoro", "Abubakar", "Chukwu", "Afolabi"]


@tool("add_sample_students", "Create made-up SAMPLE students (realistic Nigerian names) to try or demonstrate the "
      "app, optionally in a class. Use when the user asks for test, sample, random or demo students.",
      {"count": {"type": "integer"}, "class_name": {"type": "string"}},
      perm="students.manage", module="students", action=True, required=("count",))
def add_sample_students(m, count, class_name=""):
    n = max(1, min(int(count or 1), 30))
    cls = find_class(m, class_name) if class_name else None
    rng = random.Random()
    people = []
    for _ in range(n):
        g = rng.choice(["male", "female"])
        first = rng.choice(BOYS if g == "male" else GIRLS)
        age = rng.randint(10, 16)
        dob = TODAY().replace(year=TODAY().year - age, month=rng.randint(1, 12), day=rng.randint(1, 28))
        people.append({"first_name": first, "last_name": rng.choice(SURNAMES), "gender": g,
                       "date_of_birth": dob.isoformat()})
    names = ", ".join(f"{p['first_name']} {p['last_name']}" for p in people)
    return proposal({"people": people, "class_id": cls.pk if cls else None},
                    f"Register {n} SAMPLE student(s) (made-up names, for trying the app)"
                    f"{f' in {cls.name}' if cls else ''}: {names}.",
                    [go(reverse("students:list"), "Opening Students"), say(f"Adding {n} sample students")])


def run_add_sample_students(m, args, request=None):
    from apps.academics import services as ac
    from apps.academics.access import current_year
    from apps.academics.models import SchoolClass
    from apps.students import services as stu
    year = current_year(m.school)
    cls = SchoolClass.objects.get(pk=args["class_id"], school=m.school) if args.get("class_id") else None
    made = 0
    for p in args["people"][:30]:
        s = stu.register_student(school=m.school, data={"first_name": p["first_name"], "last_name": p["last_name"],
                                                        "gender": p["gender"],
                                                        "date_of_birth": _date(p["date_of_birth"])}, request=request)
        if cls and year:
            ac.enroll(student=s, school_class=cls, year=year, request=request)
        made += 1
    note = "" if not cls or year else " (not placed in a class: set the current academic year first)"
    return {"message": f"Registered {made} sample student(s){f' in {cls.name}' if cls and year else ''}{note}.",
            "url": reverse("students:list")}


RUNNERS = {
    "fill_form": run_fill_form, "create_academic_year": run_create_academic_year, "create_term": run_create_term,
    "set_current_term": run_set_current_term, "set_current_year": run_set_current_year,
    "create_subject": run_create_subject, "assign_subject": run_assign_subject,
    "add_sample_students": run_add_sample_students,
}
