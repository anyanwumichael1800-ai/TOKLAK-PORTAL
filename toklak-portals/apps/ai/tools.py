"""Tools the assistant may use. Every tool runs AS the signed-in member:
* READ tools return only what that member could already see in the app, via the
  same access functions the pages use (no tool bypasses permissions).
* ACTION tools never act directly. They create an AIAction proposal which the
  member must confirm on screen; permissions are re-checked at execution and
  each proposal executes at most once.
"""
import datetime

from django.utils import timezone


class ToolError(Exception):
    pass


TOOLS = {}


def tool(name, description, params, perm, module, action=False, required=()):
    def deco(fn):
        TOOLS[name] = {"name": name, "fn": fn, "perm": perm, "module": module, "action": action, "schema": {
            "type": "function", "function": {"name": name, "description": description, "parameters": {
                "type": "object", "properties": params, "required": list(required), "additionalProperties": False}}}}
        return fn
    return deco


def allowed(membership, name):
    """Role permission AND the school's plan includes the module (same rules as the pages)."""
    from apps.billing.services import entitled
    t = TOOLS.get(name)
    return t is not None and membership.has_perm(t["perm"]) and entitled(membership.school, t["module"])


def schemas_for(membership):
    return [t["schema"] for n, t in TOOLS.items() if allowed(membership, n)]


def _date(v, field):
    try:
        return datetime.date.fromisoformat(str(v))
    except ValueError as exc:
        raise ToolError(f"{field} must be a date like 2026-01-31.") from exc


# ------------------------------------------------------------------ read tools

@tool("search_students", "Find students the user is allowed to see by name or admission number.",
      {"query": {"type": "string"}}, perm="students.view", module="students", required=("query",))
def search_students(m, query):
    from django.db.models import Q

    from apps.academics.access import visible_students
    from apps.safeguard.services import ai_opted_out_ids
    q = str(query).strip()[:60]
    qs = visible_students(m).exclude(pk__in=ai_opted_out_ids(m.school)).filter(Q(first_name__icontains=q) | Q(last_name__icontains=q)
                                    | Q(admission_number__icontains=q))[:10]
    return [{"id": s.pk, "name": s.full_name, "admission_number": s.admission_number, "status": s.status}
            for s in qs]


@tool("student_attendance", "Attendance summary for one student this term (id from search_students).",
      {"student_id": {"type": "integer"}}, perm="attendance.view", module="attendance", required=("student_id",))
def student_attendance(m, student_id):
    from apps.academics.access import current_term, visible_students
    from apps.attendance.services import student_summary
    from apps.safeguard.services import ai_opted_out_ids
    s = visible_students(m).exclude(pk__in=ai_opted_out_ids(m.school)).filter(pk=student_id).first()
    if s is None:
        raise ToolError("No such student, or you can't see them.")
    return {"student": s.full_name, **student_summary(s, current_term(m.school))}


@tool("fees_overview", "School fee collection totals for the current term (naira).", {}, perm="finance.manage", module="finance")
def fees_overview(m):
    from apps.academics.access import current_term
    from apps.finance.services import summary
    term = current_term(m.school)
    s = summary(m.school, term)
    return {"term": str(term) if term else "all time",
            **{k: (v / 100 if isinstance(v, int) and k not in ("rate", "unpaid") else v) for k, v in s.items()}}


@tool("upcoming_events", "School events the user can see in the next N days (max 90).",
      {"days": {"type": "integer"}}, perm="events.view", module="events")
def upcoming_events(m, days=30):
    from apps.events.services import visible_events
    today = timezone.localdate()
    evs = visible_events(m, today, today + datetime.timedelta(days=max(1, min(int(days or 30), 90))))[:20]
    return [{"title": e.title, "starts_on": e.starts_on.isoformat(), "category": e.category} for e in evs]


@tool("low_stock", "Campus Store items at or below their reorder level.", {}, perm="store.manage", module="campus_store")
def low_stock(m):
    from apps.store.services import low_stock as ls
    return [{"item": f"{v.product.name} ({v.label})", "stock": v.stock, "reorder_level": v.reorder_level}
            for v in ls(m.school)[:30]]




@tool("find_people", "Find members of the school (staff, parents, students with logins) by name, email or role.",
      {"query": {"type": "string"}}, perm="dashboard.view", module="dashboard", required=("query",))
def find_people(m, query):
    from django.db.models import Q

    from apps.accounts.models import Membership
    from apps.connect.services import allowed_contact_ids, is_staff_member
    q = str(query).strip()[:60]
    qs = Membership.objects.filter(school=m.school, status=Membership.ACTIVE).select_related("user", "role")
    if not is_staff_member(m):
        qs = qs.filter(user_id__in=allowed_contact_ids(m.user, m.school))
    qs = qs.filter(Q(user__full_name__icontains=q) | Q(user__email__icontains=q) | Q(role__name__icontains=q))[:15]
    return [{"name": x.user.full_name, "email": x.user.email, "role": x.role.name} for x in qs]


@tool("list_classes", "Classes the user can see, with class teacher and number of students.", {},
      perm="academics.view", module="academics")
def list_classes(m):
    from apps.academics.access import current_year, visible_classes
    from apps.attendance.services import roster
    year = current_year(m.school)
    return [{"class": c.name, "class_teacher": getattr(c.class_teacher, "full_name", None),
             "students": len(roster(c, year)) if year else 0} for c in visible_classes(m).filter(is_active=True)[:60]]


@tool("class_roster", "Students in a class this year.", {"class_name": {"type": "string"}},
      perm="academics.view", module="academics", required=("class_name",))
def class_roster(m, class_name):
    from apps.academics.access import current_year
    from apps.attendance.services import roster
    from .actions import find_class
    c = find_class(m, class_name)
    return {"class": c.name, "students": [{"id": s.pk, "name": s.full_name, "admission_number": s.admission_number}
                                          for s in roster(c, current_year(m.school))]}


@tool("student_profile", "Basic details of one student the user can see (class, status, guardians if allowed).",
      {"student": {"type": "string"}}, perm="students.view", module="students", required=("student",))
def student_profile(m, student):
    from apps.academics.access import active_enrollment
    from .actions import find_student
    s = find_student(m, student)
    e = active_enrollment(s)
    out = {"id": s.pk, "name": s.full_name, "admission_number": s.admission_number, "status": s.status,
           "gender": s.gender, "class": e.school_class.name if e else None}
    if m.has_perm("familylink.manage"):
        out["guardians"] = [{"name": r.guardian.full_name, "relationship": r.relationship,
                             "verified": r.guardian.verification_status}
                            for r in s.guardian_links.select_related("guardian").filter(ended_at__isnull=True)] \
            if hasattr(s, "guardian_links") else []
    return out


@tool("results_overview", "Status of each subject's results sheet for a class this term.",
      {"class_name": {"type": "string"}}, perm="academics.view", module="academics", required=("class_name",))
def results_overview(m, class_name):
    from apps.academics.access import current_term
    from apps.results.models import ResultSheet
    from apps.results.services import can_view_sheet
    from .actions import find_class
    c, term = find_class(m, class_name), current_term(m.school)
    sheets = ResultSheet.objects.filter(school_class=c, term=term).select_related("subject")
    return [{"subject": sh.subject.name, "status": sh.status} for sh in sheets if can_view_sheet(m, sh)]


@tool("student_fees", "A student's invoices and balances (finance staff, or the student's own parent).",
      {"student": {"type": "string"}}, perm="finance.view", module="finance", required=("student",))
def student_fees(m, student):
    from apps.familylink import access as fam
    from apps.finance.models import Invoice
    from .actions import find_student
    if m.has_perm("finance.manage"):
        s = find_student(m, student)
    else:
        kids = [k for k in fam.visible_children(m.user, m.school)
                if fam.can_view(fam.link_for(m.user, m.school, k.pk), "fees")]
        t = str(student).lower()
        s = next((k for k in kids if t in k.full_name.lower() or t == k.admission_number.lower()), None)
        if s is None:
            raise ToolError("You can only see fees for your own children (where the school shares them).")
    return [{"invoice": i.number, "term": str(i.term), "total": i.total_kobo / 100, "paid": i.paid_kobo / 100,
             "balance": i.balance_kobo / 100, "status": i.status}
            for i in Invoice.objects.filter(school=m.school, student=s).exclude(status="void").select_related("term")]


@tool("store_items", "Campus Store items with price and stock.", {"query": {"type": "string"}},
      perm="store.manage", module="campus_store")
def store_items(m, query=""):
    from apps.store.models import Variant
    qs = Variant.objects.filter(school=m.school, product__is_active=True).select_related("product")
    if query:
        qs = qs.filter(product__name__icontains=str(query)[:40])
    return [{"item": f"{v.product.name} – {v.label}", "price": v.price_kobo / 100, "stock": v.stock, "sku": v.sku}
            for v in qs[:40]]


@tool("ops_list", "List records in an operations module section, with record ids, the fields its add-form takes, and "
      "the actions available on each record. Modules: library, transport, boarding, health, hr, procurement, "
      "facilities, security, clubs, certificates, complaints.",
      {"module": {"type": "string"}, "section": {"type": "string", "description": "optional; defaults to the first"}},
      perm="dashboard.view", module="dashboard", required=("module",))
def ops_list(m, module, section=""):
    from apps.ops.views import _allowed_actions, _can_add, build_form
    from apps.ops.sections import MODULE_SECTIONS
    from .actions import _ops_section
    if module not in MODULE_SECTIONS:
        raise ToolError("Unknown module. Options: " + ", ".join(MODULE_SECTIONS))
    sec = _ops_section(m, module, section or MODULE_SECTIONS[module][0].key)
    manager = m.has_perm(f"{module}.manage")
    qs = sec.model.objects.filter(school=m.school)
    if not manager and sec.scope:
        qs = sec.scope(m, qs)
    rows = []
    for o in qs[:30]:
        cells = {h: (str(fn(o)) if fn else "") for h, fn in sec.columns}
        rows.append({"id": o.pk, **cells, "actions": [a.name for a in _allowed_actions(m, manager, sec, o)]})
    fields = {}
    if _can_add(m, manager, sec):
        for name, f in build_form(sec, m).fields.items():
            choices = [str(c[0]) for c in getattr(f, "choices", [])][:20] if hasattr(f, "choices") else None
            fields[name] = {"label": str(f.label), "required": f.required, **({"choices": choices} if choices else {})}
    return {"sections": [s.key for s in MODULE_SECTIONS[module]], "section": sec.key, "records": rows,
            "add_fields": fields}


# ------------------------------------------------------------------ memory: the full history, any number of years back
# Nothing here is a copy: the AI reads the school's real records, which are never
# deleted (payments are reversed, not removed; the audit log is append-only).

def _period(since="", until=""):
    def d(v):
        try:
            return datetime.date.fromisoformat(str(v)) if v else None
        except ValueError as exc:
            raise ToolError("Dates must look like 2021-09-01.") from exc
    return d(since), d(until)


@tool("payment_history", "Every school-fee payment ever recorded for a student (any number of years back), with "
      "receipt numbers, dates, method, reference, who recorded it and reversals. Use this to settle disputes.",
      {"student": {"type": "string"}, "since": {"type": "string", "description": "optional YYYY-MM-DD"},
       "until": {"type": "string", "description": "optional YYYY-MM-DD"}},
      perm="finance.view", module="finance", required=("student",))
def payment_history(m, student, since="", until=""):
    from apps.finance.models import Invoice, Payment
    from apps.store.models import Sale
    s = _fee_student(m, student)
    a, b = _period(since, until)
    pays = Payment.objects.filter(school=m.school, invoice__student=s).select_related("invoice__term", "received_by")
    if a:
        pays = pays.filter(created_at__date__gte=a)
    if b:
        pays = pays.filter(created_at__date__lte=b)
    rows = [{"date": p.created_at.date().isoformat(), "receipt": p.receipt_number, "amount": p.amount_kobo / 100,
             "method": p.get_method_display(), "reference": p.reference, "invoice": p.invoice.number,
             "term": str(p.invoice.term), "recorded_by": getattr(p.received_by, "email", None) or "online/system",
             "status": p.status, **({"reversed_on": p.reversed_at.date().isoformat(), "reversal_reason": p.reversal_reason}
                                    if p.status == "reversed" and p.reversed_at else {})}
            for p in pays.order_by("created_at")]
    confirmed = sum(r["amount"] for r in rows if r["status"] == "confirmed")
    invs = Invoice.objects.filter(school=m.school, student=s).exclude(status="void")
    sales = Sale.objects.filter(school=m.school, student=s, status="paid")
    return {"student": f"{s.full_name} ({s.admission_number})", "period": f"{a or 'start'} to {b or 'today'}",
            "payments": rows, "total_confirmed_naira": confirmed,
            "total_billed_all_time_naira": sum(i.total_kobo for i in invs) / 100,
            "balance_now_naira": sum(i.balance_kobo for i in invs) / 100,
            "store_purchases": [{"date": x.created_at.date().isoformat(), "receipt": x.number,
                                 "amount": x.total_kobo / 100} for x in sales.order_by("created_at")],
            "note": "Records are never deleted; reversed payments are shown with their reason."}


def _fee_student(m, student):
    from apps.familylink import access as fam
    from .actions import find_student
    if m.has_perm("finance.manage"):
        return find_student(m, student)
    kids = [k for k in fam.visible_children(m.user, m.school)
            if fam.can_view(fam.link_for(m.user, m.school, k.pk), "fees")]
    own = fam.own_student_record(m.user, m.school)
    if own:
        kids.append(own)
    t = str(student).lower()
    s = next((k for k in kids if t in k.full_name.lower() or t == k.admission_number.lower()), None)
    if s is None:
        raise ToolError("You can only see fees for your own children (where the school shares them).")
    return s


@tool("student_history", "Everything recorded about a student over the years that the user may see: classes by year, "
      "attendance per term, published results, fees, library loans, clubs, certificates, transport, boarding.",
      {"student": {"type": "string"}}, perm="students.view", module="students", required=("student",))
def student_history(m, student):
    from apps.academics.models import Enrollment
    from apps.attendance.models import AttendanceRecord
    from apps.attendance.services import summary
    from apps.ops import models as O
    from .actions import find_student
    s = find_student(m, student)
    out = {"student": f"{s.full_name} ({s.admission_number})", "status": s.status,
           "admission_year": s.admission_year,
           "classes": [{"year": e.academic_year.name, "class": e.school_class.name, "status": e.status}
                       for e in Enrollment.objects.filter(student=s).select_related("academic_year", "school_class")
                       .order_by("academic_year__start_date")]}
    if m.has_perm("attendance.view"):
        terms = {}
        for r in AttendanceRecord.objects.filter(student=s).select_related("term"):
            terms.setdefault(str(r.term) if r.term_id else "unknown", []).append(r.pk)
        out["attendance"] = {t: summary(AttendanceRecord.objects.filter(pk__in=ids)) for t, ids in terms.items()}
    if m.has_perm("results.view_all") or m.has_perm("results.manage"):
        from apps.results.models import ResultSheet, Score
        sc = Score.objects.filter(student=s, sheet__status=ResultSheet.PUBLISHED).select_related(
            "sheet__subject", "sheet__term", "component")
        res = {}
        for x in sc:
            key = f"{x.sheet.term} · {x.sheet.subject.name}"
            res[key] = res.get(key, 0) + float(x.value or 0)
        out["published_results_totals"] = res
    if m.has_perm("finance.manage"):
        out["fees"] = payment_history(m, s.admission_number)
    if m.has_perm("library.manage"):
        out["library_loans"] = [{"book": x.book.title, "borrowed": str(x.borrowed_on), "returned": str(x.returned_on),
                                 "fine": x.fine_kobo / 100} for x in O.Loan.objects.filter(student=s).select_related("book")]
    if m.has_perm("clubs.view"):
        out["clubs"] = [x.club.name for x in O.ClubMembership.objects.filter(student=s).select_related("club")]
    if m.has_perm("certificates.manage"):
        out["certificates"] = [{"title": c.title, "issued": str(c.issued_on), "revoked": bool(c.revoked_at)}
                               for c in O.Certificate.objects.filter(student=s)]
    if m.has_perm("transport.manage"):
        out["transport"] = [{"route": a.route.name, "active": a.active}
                            for a in O.TransportAssignment.objects.filter(student=s).select_related("route")]
    if m.has_perm("boarding.manage"):
        out["boarding"] = [{"room": str(b.room), "from": str(b.started_on), "to": str(b.ended_on)}
                           for b in O.BedAssignment.objects.filter(student=s).select_related("room__house")]
    return out


@tool("search_history", "Search the school's permanent activity log (who did what, when) any number of years back, "
      "e.g. who changed a result, who reversed a payment, when a student was registered.",
      {"query": {"type": "string", "description": "words to look for, e.g. a name, receipt or 'reversed'"},
       "person": {"type": "string", "description": "optional: email of who did it"},
       "since": {"type": "string"}, "until": {"type": "string"}},
      perm="audit.view", module="dashboard")
def search_history(m, query="", person="", since="", until=""):
    from django.db.models import Q

    from apps.core.models import AuditLog
    a, b = _period(since, until)
    qs = AuditLog.objects.filter(school=m.school)
    for w in str(query).split()[:5]:
        qs = qs.filter(Q(summary__icontains=w) | Q(action__icontains=w))
    if person:
        qs = qs.filter(actor_email__icontains=str(person).strip())
    if a:
        qs = qs.filter(created_at__date__gte=a)
    if b:
        qs = qs.filter(created_at__date__lte=b)
    total = qs.count()
    return {"matches": total, "shown": [{"when": x.created_at.isoformat(timespec="minutes"), "who": x.actor_email or "system",
                                         "what": x.summary or x.action} for x in qs.order_by("-created_at")[:40]]}


@tool("recall_conversations", "Search what this user asked the assistant before (their own past chats only).",
      {"query": {"type": "string"}}, perm="ai_workspace.view", module="ai_workspace", required=("query",))
def recall_conversations(m, query):
    from .models import AIMessage
    qs = AIMessage.objects.filter(conversation__user=m.user, conversation__school=m.school,
                                  role__in=["user", "assistant"], content__icontains=str(query)[:80])
    return [{"when": x.created_at.date().isoformat(), "who": x.role, "text": x.content[:400]}
            for x in qs.order_by("-created_at")[:15]]


@tool("school_report", "Live school analytics and statistics the user may see, as a table (finance growth, "
      "collections, fees by class, debtors, attendance, results, subjects, students, store, operations and any newer "
      "reports). report = a report key; call with report='list' to see every report available to this user.",
      {"report": {"type": "string"}}, perm="reports.view", module="reports", required=("report",))
def school_report(m, report):
    from apps.reports import services as rep
    keys = rep.allowed(m)
    report = str(report or "").strip().lower()
    if report not in keys:
        def title(k):
            fn = rep.DATASETS[k][0]
            return (fn.__doc__ or fn.__name__).strip().splitlines()[0].replace("_", " ")[:80]
        return {"reports": [{"report": k, "about": title(k), "group": rep.DATASETS[k][2]} for k in keys],
                "note": "Call school_report again with one of these report keys."}
    data = rep.get(m, report)
    if data is None:
        raise ToolError("That report isn't available to this user.")
    return {"title": data["title"], "columns": data["columns"], "rows": data["rows"][:60],
            "note": data["help"], "more_rows": max(0, len(data["rows"]) - 60)}


@tool("timetable", "The user's own teaching week, or a class's timetable if class_name is given.",
      {"class_name": {"type": "string"}}, perm="academics.view", module="academics")
def timetable(m, class_name=""):
    from apps.planning import services as pl
    from apps.planning.models import DAYS
    names = dict(DAYS)
    if class_name:
        from .actions import find_class
        c = find_class(m, class_name)
        periods, slots = pl.grid_for_class(c)
        return {"class": c.name, "periods": [str(p) for p in periods],
                "lessons": [{"day": names[d], "period": str(s.period), "subject": s.class_subject.subject.name
                             if s.class_subject else s.label, "room": s.room} for (d, _), s in sorted(slots.items())]}
    week = pl.teacher_week(m.user, m.school)
    return {d_name: [f"{s.period.start_time:%H:%M} {s.class_subject.subject.name} ({s.school_class.name})"
                     for s in week.get(d, [])] for d, d_name in DAYS}


@tool("list_lesson_notes", "Lesson notes the user can see (their own; reviewers see everyone's), newest first.",
      {"status": {"type": "string", "enum": ["", "draft", "submitted", "approved", "returned"]}},
      perm="academics.view", module="academics")
def list_lesson_notes(m, status=""):
    from apps.planning.models import LessonNote
    qs = LessonNote.objects.filter(school=m.school).select_related("teacher", "subject", "school_class")
    if not m.has_perm("lessonnotes.review"):
        qs = qs.filter(teacher=m.user)
    if status:
        qs = qs.filter(status=status)
    return [{"id": n.pk, "week": n.week_starting.isoformat(), "class": n.school_class.name, "subject": n.subject.name,
             "topic": n.topic, "teacher": n.teacher.full_name, "status": n.status} for n in qs[:30]]


@tool("cbt_results", "CBT tests the user manages (or, for a student, their own tests) with scores and hardest questions.",
      {"test": {"type": "string", "description": "optional test title"}}, perm="academics.view", module="academics")
def cbt_results(m, test=""):
    from apps.cbt import services as cbt
    from apps.cbt.models import Attempt, Test
    from apps.familylink.access import own_student_record
    me = own_student_record(m.user, m.school)
    if me is not None:
        out = []
        for a in Attempt.objects.filter(student=me, status=Attempt.SUBMITTED).select_related("test"):
            out.append({"test": a.test.title, "score": f"{a.score}/{a.max_score}" if cbt.results_visible(a) else "not released"})
        return out
    tests = [t for t in Test.objects.filter(school=m.school).select_related("bank__subject", "school_class")
             if cbt.can_manage_subject(m, t.bank.subject, t.school_class)]
    if test:
        tests = [t for t in tests if str(test).lower() in t.title.lower()]
    return [{"test": t.title, "class": t.school_class.name, "status": t.status,
             "scores": [{"student": a.student.full_name, "score": a.score, "of": a.max_score}
                        for a in cbt.best_attempts(t)][:60],
             "hardest": cbt.item_analysis(t)[:5]} for t in tests[:10]]


@tool("pickup_info", "Who may collect a student today (and who must NOT), plus today's pickups. Gate staff only.",
      {"student": {"type": "string"}}, perm="dashboard.view", module="dashboard", required=("student",))
def pickup_info(m, student):
    from apps.safeguard.services import gate_view, is_gate_staff
    if not is_gate_staff(m):
        raise ToolError("Only gate/security staff can see pickup details.")
    from django.db.models import Q

    from apps.students.models import Student

    from .actions import _one
    t = str(student).strip()
    words = [Q(first_name__icontains=w) | Q(last_name__icontains=w) for w in t.split()]
    qs = Student.objects.filter(school=m.school, status=Student.ACTIVE)
    s = _one(qs.filter(admission_number__iexact=t) or qs.filter(*words), "student", t,
             lambda x: f"{x.full_name} ({x.admission_number})")
    v = gate_view(s)
    return {"student": s.full_name,
            "may_collect": [f"{l.guardian.full_name} ({l.get_relationship_display()})" for l in v["guardians"]] +
                           [f"{p.full_name} ({p.relationship})" for p in v["people"]],
            "do_not_release_to": [l.guardian.full_name for l in v["blocked"]],
            "recent": [f"{x.created_at:%d %b %H:%M} {x.collected_by}" for x in v["recent"]]}


@tool("staff_directory", "Staff list with role, job title, department and employment type (no salaries or bank details).",
      {"query": {"type": "string"}}, perm="teachers_staff.view", module="teachers_staff")
def staff_directory(m, query=""):
    from apps.staff.models import StaffProfile
    from apps.staff.services import staff_members
    profiles = {p.user_id: p for p in StaffProfile.objects.filter(school=m.school)}
    q = str(query).lower()
    return [{"name": x.user.full_name, "role": x.role.name, "job": getattr(profiles.get(x.user_id), "job_title", ""),
             "department": getattr(profiles.get(x.user_id), "department", "")}
            for x in staff_members(m.school) if not q or q in (x.user.full_name or "").lower() or q in x.role.name.lower()][:60]


@tool("my_payslips", "The signed-in staff member's own approved payslips (net pay by month).", {},
      perm="dashboard.view", module="dashboard")
def my_payslips(m):
    from apps.staff.models import PayrollRun, Payslip
    return [{"month": p.run.month.strftime("%B %Y"), "gross": p.gross_kobo / 100, "net": p.net_kobo / 100}
            for p in Payslip.objects.filter(school=m.school, staff__user=m.user, run__status=PayrollRun.APPROVED)
            .select_related("run").order_by("-run__month")[:24]]


@tool("open_page", "OPEN any page of the app for the user right now (no confirmation needed; opening changes nothing). "
      "Use whenever the user says open, go to, show me, take me to, or wants to see a page. page can be ANY page "
      "name or description (it is matched against every page in the app), a URL name like 'academics:setup', or a "
      "path like '/app/academics/setup/'. Known names include: academic_setup (years & terms), help, analytics, dashboard, students, "
      "student, register_student, admissions, academics, class, subjects, timetable, lesson_notes, new_lesson_note, cbt, "
      "my_cbt, attendance, register, attendance_report, results, results_sheet, class_report_cards, report_card, "
      "report_card_pdf, my_children_results, my_results, messages, new_message, announcements, new_announcement, "
      "calendar, new_event, activities, families, my_children, safety, pickup_approvals, gate, fees, finance, invoices, "
      "expenses, family_fees, store, store_till, store_sales, reports, staff, payroll, my_payslips, members, "
      "invitations, join_codes, staff_waiting, roles, settings, school_profile, my_profile, two_step, "
      "integrations, audit_log, notifications, "
      "notification_settings, subscription, omega, import_students, my_data, data_requests, bus_trips, trip_history, "
      "my_bus_pass, clock_in, gate_kiosk, clocking_today, clocking_history, clocking_summary, clock_corrections, "
      "clocking_settings, id_cards, and the operations "
      "modules library, transport, boarding, health, hr, procurement, facilities, security, clubs, certificates, "
      "complaints. Some pages need a student, class_name or subject.",
      {"page": {"type": "string"}, "student": {"type": "string"}, "class_name": {"type": "string"},
       "subject": {"type": "string"}},
      perm="dashboard.view", module="dashboard", required=("page",))
def open_page(m, page, student="", class_name="", subject=""):
    from .navigate import resolve
    url, label = resolve(m, page, student, class_name, subject)
    return {"_navigate": url, "status": "opening", "page": label,
            "note": "The page is opening on the user's screen now. Tell them briefly what they'll see."}


from . import actions  # noqa: E402,F401  (registers the action tools)
from . import actions_bus  # noqa: E402,F401  (bus_status, start_trip, mark_bus_child)
from . import actions_clocking  # noqa: E402,F401  (clocking_status, my_clocking, corrections, duty)
from . import actions_joining  # noqa: E402,F401  (join codes and staff waiting for approval)
from . import actions_more  # noqa: E402,F401
from . import actions_control  # noqa: E402,F401  (propose_plan, remember_for_school)
from . import actions_certs  # noqa: E402,F401  (certificates & alumni)
from . import knowledge  # noqa: E402,F401  (app_guide, school_insights)
RUNNERS = {**actions.RUNNERS, **actions_more.RUNNERS, **actions_bus.RUNNERS, **actions_clocking.RUNNERS,
           **actions_joining.RUNNERS, **actions_control.RUNNERS,
           **actions_certs.RUNNERS}
