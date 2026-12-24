"""Set up a new school with Omega.

A school's answers (from the guided setup page, or from a chat with Omega) become one SPEC. Omega shows the whole
setup as one proposal; on Confirm everything is created in one transaction: school details, the school year and
terms, classes, subjects (added to the classes), grading and score split, and staff clock-in times and gates.
Fees are money, so each fee becomes its own proposal to confirm afterwards. Things that need a person (logo upload,
sharing the teacher code, adding students) are listed as next steps."""
import datetime
import re

from django.db import transaction
from django.urls import reverse

DEFAULT_BANDS = [("A1", 75, "Excellent"), ("B2", 70, "Very good"), ("B3", 65, "Good"), ("C4", 60, "Credit"),
                 ("C5", 55, "Credit"), ("C6", 50, "Credit"), ("D7", 45, "Pass"), ("E8", 40, "Pass"),
                 ("F9", 0, "Fail")]
DEFAULT_COMPONENTS = [("1st CA", 20), ("2nd CA", 20), ("Exam", 60)]
DAY_KEYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
LEVELS = {
    "nursery": ["Creche", "Nursery 1", "Nursery 2"],
    "primary": ["Primary 1", "Primary 2", "Primary 3", "Primary 4", "Primary 5", "Primary 6"],
    "jss": ["JSS 1", "JSS 2", "JSS 3"],
    "sss": ["SS 1", "SS 2", "SS 3"],
}
COMMON_SUBJECTS = {
    "nursery": ["Number Work", "Letter Work", "Rhymes and Songs", "Health Habits", "Creative Arts",
                "Social Habits", "Basic Science"],
    "primary": ["English Language", "Mathematics", "Basic Science and Technology", "Social Studies",
                "Civic Education", "Christian Religious Studies", "Islamic Studies", "Cultural and Creative Arts",
                "Yoruba", "Computer Studies"],
    "jss": ["English Language", "Mathematics", "Basic Science", "Basic Technology", "Social Studies",
            "Civic Education", "Business Studies", "Computer Studies", "Cultural and Creative Arts",
            "Christian Religious Studies", "Islamic Studies", "Agricultural Science", "Physical and Health Education",
            "French", "Yoruba"],
    "sss": ["English Language", "Mathematics", "Civic Education", "Biology", "Chemistry", "Physics",
            "Further Mathematics", "Economics", "Government", "Literature in English", "Geography",
            "Financial Accounting", "Commerce", "Agricultural Science", "Computer Studies"],
}


class SetupError(Exception):
    pass


def _date(v, label):
    try:
        return datetime.date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        raise SetupError(f"{label}: use a date like 2026-09-07.") from None


def _time(v, label):
    m = re.match(r"^\s*(\d{1,2})[:.](\d{2})\s*(am|pm)?\s*$", str(v or ""), re.I)
    if not m:
        raise SetupError(f"{label}: use a time like 07:30.")
    h, mi = int(m.group(1)), int(m.group(2))
    if m.group(3):
        h = h % 12 + (12 if m.group(3).lower() == "pm" else 0)
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise SetupError(f"{label}: use a time like 07:30.")
    return f"{h:02d}:{mi:02d}"


def class_names(levels, arms):
    """levels like ["JSS 1", "JSS 2"] × arms like ["A", "B"] → ["JSS 1A", "JSS 1B", ...]; no arms → the levels."""
    arms = [a.strip().upper()[:3] for a in arms if a.strip()]
    out = []
    for i, lv in enumerate(levels):
        for a in arms or [""]:
            out.append({"name": f"{lv}{a}" if a else lv, "level": lv, "level_order": i + 1})
    return out


def normalise(m, spec):
    """Check and tidy a setup spec. Raises SetupError with plain words for the first problem found."""
    s = dict(spec or {})
    out = {"profile": {}, "year": None, "terms": [], "classes": [], "subjects": [], "subjects_for": "all",
           "grading": None, "components": None, "clocking": None, "fees": []}
    prof = s.get("profile") or {}
    for k, n in (("motto", 200), ("address", 255), ("phone", 30), ("email", 254), ("state", 60),
                 ("admission_number_prefix", 20)):
        v = str(prof.get(k) or "").strip()[:n]
        if v:
            out["profile"][k] = v
    y = s.get("year")
    if y:
        start, end = _date(y.get("start"), "School year start"), _date(y.get("end"), "School year end")
        if end <= start:
            raise SetupError("The school year must end after it starts.")
        out["year"] = {"name": str(y.get("name") or f"{start.year}/{start.year + 1}")[:40],
                       "start": start.isoformat(), "end": end.isoformat()}
        terms = s.get("terms") or []
        current = str(s.get("current_term") or "").strip().lower()
        for i, t in enumerate(terms[:4], 1):
            ts, te = _date(t.get("start"), f"Term {i} start"), _date(t.get("end"), f"Term {i} end")
            if te <= ts:
                raise SetupError(f"Term {i} must end after it starts.")
            if ts < start or te > end:
                raise SetupError(f"Term {i} must fall inside the school year ({start:%d %b %Y} – {end:%d %b %Y}).")
            name = str(t.get("name") or ["First Term", "Second Term", "Third Term", "Fourth Term"][i - 1])[:40]
            out["terms"].append({"name": name, "start": ts.isoformat(), "end": te.isoformat(),
                                 "current": bool(t.get("current")) or current == name.lower()})
        if out["terms"] and not any(t["current"] for t in out["terms"]):
            today = datetime.date.today()
            pick = next((t for t in out["terms"] if t["start"] <= today.isoformat() <= t["end"]), out["terms"][0])
            pick["current"] = True
    names = set()
    for c in s.get("classes") or []:
        c = c if isinstance(c, dict) else {"name": str(c)}
        name = re.sub(r"\s+", " ", str(c.get("name") or "")).strip()[:60]
        if name and name.lower() not in names:
            names.add(name.lower())
            out["classes"].append({"name": name, "level": str(c.get("level") or re.sub(r"[A-Z]$", "", name).strip())[:40],
                                   "level_order": int(c.get("level_order") or len(out["classes"]) + 1)})
    seen = set()
    for sub in s.get("subjects") or []:
        sub = re.sub(r"\s+", " ", str(sub)).strip()[:80]
        if sub and sub.lower() not in seen:
            seen.add(sub.lower())
            out["subjects"].append(sub)
    sf = s.get("subjects_for") or "all"
    out["subjects_for"] = sf if isinstance(sf, dict) else "all"
    g = s.get("grading")
    if g:
        bands = []
        for b in g if isinstance(g, list) else []:
            grade = str(b.get("grade") if isinstance(b, dict) else b[0]).strip()[:6]
            low = float(b.get("min") if isinstance(b, dict) else b[1])
            remark = str((b.get("remark") if isinstance(b, dict) else (b[2] if len(b) > 2 else "")) or "")[:40]
            if not grade or not 0 <= low <= 100:
                raise SetupError("Each grade needs a name and a starting percentage between 0 and 100.")
            bands.append([grade, low, remark])
        if not any(b[1] == 0 for b in bands):
            raise SetupError("One grade must start at 0% so every score gets a grade.")
        out["grading"] = sorted(bands, key=lambda b: -b[1])
    comps = s.get("components")
    if comps:
        cl = []
        for c in comps:
            name = str(c.get("name") if isinstance(c, dict) else c[0]).strip()[:40]
            mx = float(c.get("max") if isinstance(c, dict) else c[1])
            if not name or mx <= 0:
                raise SetupError("Each score part needs a name and a maximum mark, e.g. Exam out of 60.")
            cl.append([name, mx])
        out["components"] = cl
    ck = s.get("clocking")
    if ck:
        days = ck.get("days") or ["mon", "tue", "wed", "thu", "fri"]
        out["clocking"] = {
            "resumption": _time(ck.get("resumption") or "07:30", "Staff resumption time"),
            "closing": _time(ck.get("closing") or "15:30", "Staff closing time"),
            "grace": max(0, min(120, int(ck.get("grace") or 10))),
            "students_late": _time(ck.get("students_late") or "07:45", "Students late after"),
            "days": "".join(str(DAY_KEYS[d]) for d in DAY_KEYS if d in [str(x).lower()[:3] for x in days]) or "01234",
            "gates": [str(x).strip()[:60] for x in (ck.get("gates") or ["Main gate"]) if str(x).strip()][:6]}
    for f in (s.get("fees") or [])[:15]:
        name = str(f.get("name") or "").strip()[:80]
        amount = str(f.get("amount") or "").strip()
        if name and amount:
            out["fees"].append({"name": name, "amount": amount, "classes": [str(x) for x in f.get("classes") or []]})
    return out


def _d(iso):
    return datetime.date.fromisoformat(iso).strftime("%-d %b %Y")


def summary(spec, school):
    lines = [f"Set up {school.name}:"]
    p = spec["profile"]
    if p:
        lines.append("• School details: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in p.items()))
    if spec["year"]:
        y = spec["year"]
        lines.append(f"• School year {y['name']} ({_d(y['start'])} to {_d(y['end'])}), made current")
        for t in spec["terms"]:
            lines.append(f"   – {t['name']}: {_d(t['start'])} to {_d(t['end'])}" + (" (current)" if t["current"] else ""))
    if spec["classes"]:
        lines.append(f"• {len(spec['classes'])} classes: " + ", ".join(c["name"] for c in spec["classes"]))
    if spec["subjects"]:
        lines.append(f"• {len(spec['subjects'])} subjects, added to "
                     + ("every class" if spec["subjects_for"] == "all" else "the classes chosen for each") + ": "
                     + ", ".join(spec["subjects"]))
    if spec["components"]:
        lines.append("• Scores each term: " + " + ".join(f"{n} /{m:g}" for n, m in spec["components"])
                     + (f" = {sum(m for _, m in spec['components']):g}" if spec["components"] else ""))
    if spec["grading"]:
        lines.append("• Grades: " + ", ".join(f"{g} ≥{low:g}%" for g, low, _ in spec["grading"]))
    if spec["clocking"]:
        c = spec["clocking"]
        lines.append(f"• Staff clock-in: resume {c['resumption']} (late after {c['grace']} min), close "
                     f"{c['closing']}; students late after {c['students_late']}; gates: {', '.join(c['gates'])}")
    if spec["fees"]:
        lines.append("• Fees (each asks for its own Confirm afterwards): "
                     + ", ".join(f"{f['name']} {f['amount']}" for f in spec["fees"]))
    warn = []
    if spec["components"] and abs(sum(m for _, m in spec["components"]) - 100) > 0.01:
        warn.append(f"The score parts add up to {sum(m for _, m in spec['components']):g}, not 100.")
    return "\n".join(lines) + ("\n\n" + "\n".join(f"⚠ {w}" for w in warn) if warn else "")


def _subjects_for_class(spec, cls):
    sf = spec["subjects_for"]
    if sf == "all":
        return spec["subjects"]
    lv = cls["level"].lower()
    for key, subs in sf.items():
        if lv.startswith(key.lower()) or cls["name"].lower().startswith(key.lower()):
            return subs
    return []


@transaction.atomic
def apply(m, spec, request=None):
    """Create everything in the spec. Re-running is safe: existing things are kept, not duplicated."""
    from apps.academics import services as ac
    from apps.academics.models import AcademicYear, SchoolClass, Subject, Term
    from apps.clocking.models import Gate
    from apps.clocking.services import settings_for as clock_settings
    from apps.core import audit
    from apps.results import services as rs
    school = m.school
    done = []
    if spec["profile"]:
        need = "school.settings"
        if not m.has_perm(need):
            raise SetupError("You can't change the school details.")
        for k, v in spec["profile"].items():
            setattr(school, k, v)
        school.save(update_fields=list(spec["profile"].keys()) + ["updated_at"])
        done.append("School details saved")
    if spec["year"]:
        y = spec["year"]
        year = AcademicYear.objects.filter(school=school, name=y["name"]).first() or ac.create_year(
            school=school, name=y["name"], start_date=_date(y["start"], ""), end_date=_date(y["end"], ""),
            request=request)
        ac.set_current_year(year=year, request=request)
        for i, t in enumerate(spec["terms"], 1):
            term = Term.objects.filter(academic_year=year, name=t["name"]).first() or ac.create_term(
                year=year, name=t["name"], order=i, start_date=_date(t["start"], ""), end_date=_date(t["end"], ""),
                request=request)
            if t["current"]:
                ac.set_current_term(term=term, request=request)
        done.append(f"School year {year.name} with {len(spec['terms'])} terms")
    created_classes = []
    for c in spec["classes"]:
        obj = SchoolClass.objects.filter(school=school, name__iexact=c["name"]).first()
        if obj is None:
            obj = ac.save_class(school=school, data={"name": c["name"], "level": c["level"],
                                                     "level_order": c["level_order"], "is_active": True},
                                request=request)
            created_classes.append(obj)
    if spec["classes"]:
        done.append(f"{len(created_classes)} classes created" + (
            f" ({len(spec['classes']) - len(created_classes)} already existed)"
            if len(created_classes) < len(spec["classes"]) else ""))
    subj = {}
    for name in spec["subjects"]:
        subj[name.lower()] = Subject.objects.filter(school=school, name__iexact=name).first() or ac.create_subject(
            school=school, name=name, request=request)
    links = 0
    if spec["subjects"]:
        for c in spec["classes"] or [{"name": x.name, "level": x.level} for x in SchoolClass.objects.filter(
                school=school, is_active=True)]:
            cls = SchoolClass.objects.get(school=school, name__iexact=c["name"])
            for name in _subjects_for_class(spec, c):
                sub = subj.get(name.lower())
                if sub and not cls.class_subjects.filter(subject=sub).exists():
                    ac.assign_subject(school_class=cls, subject=sub, request=request)
                    links += 1
        done.append(f"{len(subj)} subjects, {links} class-subject links")
    if spec["grading"]:
        name, n = "School grading", 1
        from apps.results.models import GradingScheme
        while GradingScheme.objects.filter(school=school, name=name).exists():
            n += 1
            name = f"School grading {n}"
        rs.create_scheme(school=school, name=name, bands=spec["grading"], make_default=True, request=request)
        done.append(f"Grading: {len(spec['grading'])} grades")
    if spec["components"]:
        year = AcademicYear.objects.filter(school=school, is_current=True).first()
        terms = list(year.terms.all()) if year else []
        for term in terms:
            have = {c.name.lower() for c in term.components.all()}
            for i, (cname, mx) in enumerate(spec["components"], 1):
                if cname.lower() not in have:
                    rs.add_component(term=term, name=cname, max_score=mx, order=i, request=request)
        done.append(f"Score parts set for {len(terms)} term(s)")
    if spec["clocking"]:
        c = spec["clocking"]
        cfg = clock_settings(school)
        cfg.resumption_time = datetime.time.fromisoformat(c["resumption"])
        cfg.closing_time = datetime.time.fromisoformat(c["closing"])
        cfg.grace_minutes = c["grace"]
        cfg.student_start_time = datetime.time.fromisoformat(c["students_late"])
        cfg.working_days = c["days"]
        cfg.save()
        for g in c["gates"]:
            Gate.objects.get_or_create(school=school, name=g, defaults={"is_active": True})
        done.append(f"Clock-in set ({c['resumption']}–{c['closing']}), {len(c['gates'])} gate(s)")
    audit.record("ai.school_setup", request=request, school=school, target=school,
                 summary="Omega school setup: " + "; ".join(done)[:240])
    return done


def follow_ups(m, spec):
    """Fees become separate proposals (money always gets its own Confirm)."""
    from .tools import TOOLS, ToolError, allowed
    out, problems = [], []
    if not spec["fees"]:
        return out, problems
    if not allowed(m, "add_fee_and_invoice"):
        return out, ["Fees: you don't have permission to add fees, so ask the bursar to add them."]
    for f in spec["fees"]:
        try:
            p = TOOLS["add_fee_and_invoice"]["fn"](m, name=f["name"], amount=f["amount"], classes=f["classes"])
        except ToolError as exc:
            problems.append(f"Fee {f['name']}: {exc}")
            continue
        out.append({"tool": "add_fee_and_invoice", "args": p["args"], "summary": p["summary"],
                    "steps": p.get("steps", [])})
    return out, problems


def next_steps(school):
    """What a person still has to do, as (label, url, done)."""
    from apps.growth.setup import _steps
    return [(label, url, done) for _key, label, done, url in _steps(school)]


GROUP_PREFIXES = {"nursery": ["Creche", "Nursery"], "primary": ["Primary"], "jss": ["JSS"], "sss": ["SS"]}
CORE = {"English Language", "Mathematics", "Basic Science", "Basic Science and Technology", "Civic Education",
        "Social Studies", "Number Work", "Letter Work", "Computer Studies", "Biology", "Economics"}


def nigerian_calendar(today=None):
    """Typical dates for the next school year (Sept to July), for the form's starting values."""
    today = today or datetime.date.today()
    y = today.year if today.month >= 8 else today.year - 1
    d = datetime.date
    return {"name": f"{y}/{y + 1}", "start": d(y, 9, 8), "end": d(y + 1, 7, 24),
            "terms": [("First Term", d(y, 9, 8), d(y, 12, 12)), ("Second Term", d(y + 1, 1, 5), d(y + 1, 4, 2)),
                      ("Third Term", d(y + 1, 4, 20), d(y + 1, 7, 24))]}


GRADING_CHOICES = {
    "waec": ("WAEC style: A1 (75+), B2, B3, C4, C5, C6, D7, E8, F9", DEFAULT_BANDS),
    "af": ("A to F: A (70+), B (60+), C (50+), D (45+), E (40+), F", [("A", 70, "Excellent"), ("B", 60, "Very good"),
                                                                      ("C", 50, "Good"), ("D", 45, "Fair"),
                                                                      ("E", 40, "Pass"), ("F", 0, "Fail")]),
}


def parse_pairs(text, label):
    """'1st CA:20, 2nd CA:20, Exam:60' -> [['1st CA', 20.0], ...]"""
    out = []
    for part in re.split(r"[,;\n]+", text or ""):
        if not part.strip():
            continue
        m = re.match(r"^\s*(.+?)\s*[:=\-/]\s*(\d+(?:\.\d+)?)\s*$", part)
        if not m:
            raise SetupError(f"{label}: write it like 'Exam: 60'.")
        out.append([m.group(1).strip(), float(m.group(2))])
    return out


def spec_from_form(post):
    """The guided setup page's answers → a spec for normalise()."""
    groups = [g for g in ("nursery", "primary", "jss", "sss") if post.get(f"level_{g}") == "1"]
    arms = [a for a in re.split(r"[,\s]+", post.get("arms", "")) if a]
    levels = [lv for g in groups for lv in LEVELS[g]]
    classes = class_names(levels, arms)
    subjects, subjects_for = [], {}
    for g in groups:
        chosen = post.getlist(f"subjects_{g}") + [x.strip() for x in (post.get(f"other_{g}") or "").split(",")
                                                   if x.strip()]
        for sub in chosen:
            if sub not in subjects:
                subjects.append(sub)
        for prefix in GROUP_PREFIXES[g]:
            subjects_for[prefix] = chosen
    terms = []
    for i in (1, 2, 3):
        if post.get(f"term{i}_start") and post.get(f"term{i}_end"):
            terms.append({"name": post.get(f"term{i}_name") or ["First Term", "Second Term", "Third Term"][i - 1],
                          "start": post.get(f"term{i}_start"), "end": post.get(f"term{i}_end"),
                          "current": post.get("current_term") == str(i)})
    grading = post.get("grading", "waec")
    bands = GRADING_CHOICES[grading][1] if grading in GRADING_CHOICES else [
        [g, low, ""] for g, low in parse_pairs(post.get("grading_custom"), "Grades")]
    spec = {"profile": {k: post.get(k, "") for k in ("motto", "address", "phone", "email", "state",
                                                     "admission_number_prefix")},
            "year": {"name": post.get("year_name"), "start": post.get("year_start"), "end": post.get("year_end")}
            if post.get("year_start") else None,
            "terms": terms, "classes": classes, "subjects": subjects, "subjects_for": subjects_for,
            "grading": [list(b) for b in bands],
            "components": parse_pairs(post.get("components"), "Score parts") or None,
            "clocking": {"resumption": post.get("resumption"), "closing": post.get("closing"),
                         "grace": post.get("grace") or 10, "students_late": post.get("students_late"),
                         "days": post.getlist("days"),
                         "gates": [g.strip() for g in (post.get("gates") or "Main gate").split(",") if g.strip()]}
            if post.get("clocking_on") == "1" else None,
            "fees": []}
    for i in range(1, 6):
        if post.get(f"fee{i}_name") and post.get(f"fee{i}_amount"):
            spec["fees"].append({"name": post.get(f"fee{i}_name"), "amount": post.get(f"fee{i}_amount"),
                                 "classes": []})
    return spec
