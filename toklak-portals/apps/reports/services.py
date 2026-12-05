"""Reports & Analytics: each dataset is computed live from the school's records
and gated by the permission that already protects that information.

A dataset returns {"title", "help", "columns", "rows", "bar": index of a 0–100
column to draw as a bar (or None)}. Money values are in naira (floats)."""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import TruncMonth

from apps.academics.access import current_term, current_year


def _classes(school):
    from apps.academics.models import SchoolClass
    return list(SchoolClass.objects.filter(school=school, is_active=True).order_by("level_order", "name"))


def _class_of(school):
    """student_id → class name for the current year."""
    from apps.academics.models import Enrollment
    year = current_year(school)
    if year is None:
        return {}
    return dict(Enrollment.objects.filter(school=school, academic_year=year, status=Enrollment.ACTIVE)
                .values_list("student_id", "school_class__name"))


def students_by_class(m):
    from apps.academics.models import Enrollment
    year = current_year(m.school)
    rows = []
    for c in _classes(m.school):
        qs = Enrollment.objects.filter(school_class=c, academic_year=year, status=Enrollment.ACTIVE) if year else []
        g = defaultdict(int)
        for gender in (qs.values_list("student__gender", flat=True) if year else []):
            g[gender] += 1
        rows.append([c.name, g["male"], g["female"], g["male"] + g["female"]])
    rows.append(["All classes", sum(r[1] for r in rows), sum(r[2] for r in rows), sum(r[3] for r in rows)])
    return {"title": "Students by class", "help": "Active enrolments this academic year.",
            "columns": ["Class", "Boys", "Girls", "Total"], "rows": rows, "bar": None}


def attendance_by_class(m):
    from apps.attendance.models import AttendanceRecord
    term = current_term(m.school)
    qs = AttendanceRecord.objects.filter(school=m.school, term=term)
    names = _class_of(m.school)
    agg = defaultdict(lambda: [0, 0])
    for sid, status in qs.values_list("student_id", "status"):
        cls = names.get(sid, "No class")
        agg[cls][0] += 1
        agg[cls][1] += status in AttendanceRecord.ATTENDED
    rows = [[c, t, a, round(100 * a / t) if t else 0] for c, (t, a) in sorted(agg.items())]
    return {"title": f"Attendance by class ({term.name if term else 'no current term'})",
            "help": "Present, late and left-early count as attended.",
            "columns": ["Class", "Marks", "Attended", "Rate %"], "rows": rows, "bar": 3}


def chronic_absence(m, threshold=80):
    from apps.attendance.models import AttendanceRecord
    from apps.students.models import Student
    term = current_term(m.school)
    names = _class_of(m.school)
    stats = AttendanceRecord.objects.filter(school=m.school, term=term).values("student_id").annotate(
        total=Count("id"), attended=Count("id", filter=Q(status__in=AttendanceRecord.ATTENDED)),
        absent=Count("id", filter=Q(status=AttendanceRecord.ABSENT)))
    students = {s.pk: s for s in Student.objects.filter(school=m.school)}
    rows = []
    for r in stats:
        rate = round(100 * r["attended"] / r["total"]) if r["total"] else 100
        if r["total"] >= 5 and rate < threshold:
            s = students[r["student_id"]]
            rows.append([s.full_name, s.admission_number, names.get(s.pk, "—"), r["absent"], rate])
    rows.sort(key=lambda x: x[4])
    return {"title": f"Students below {threshold}% attendance this term",
            "help": "Only students with at least 5 register marks. Follow up early.",
            "columns": ["Student", "Admission no.", "Class", "Days absent", "Rate %"], "rows": rows, "bar": 4}


def results_by_class(m):
    from apps.results.models import ResultSheet
    from apps.results.services import sheet_table
    term = current_term(m.school)
    rows = []
    for c in _classes(m.school):
        sheets = ResultSheet.objects.filter(school_class=c, term=term, status=ResultSheet.PUBLISHED) \
            .select_related("subject", "term")
        avgs = [t["average"] for t in (sheet_table(s) for s in sheets) if t["average"] is not None]
        avg = float(sum(avgs) / len(avgs)) if avgs else None
        rows.append([c.name, len(avgs), round(avg, 1) if avg is not None else "—"])
    return {"title": f"Published results by class ({term.name if term else '—'})",
            "help": "Average of each published subject's class average.",
            "columns": ["Class", "Subjects published", "Average %"], "rows": rows, "bar": 2}


def subject_performance(m):
    from apps.results.models import ResultSheet
    from apps.results.services import sheet_table
    term = current_term(m.school)
    per = defaultdict(list)
    for s in ResultSheet.objects.filter(school=m.school, term=term, status=ResultSheet.PUBLISHED).select_related(
            "subject", "term"):
        per[s.subject.name] += [r["percent"] for r in sheet_table(s)["rows"] if r["percent"] is not None]
    rows = []
    for name, pcts in sorted(per.items()):
        avg = float(sum(pcts) / len(pcts))
        passed = sum(1 for p in pcts if p >= Decimal(50))
        rows.append([name, len(pcts), round(avg, 1), round(100 * passed / len(pcts))])
    rows.sort(key=lambda r: -r[2])
    return {"title": "Subject performance (published, this term)", "help": "Pass = 50% or more.",
            "columns": ["Subject", "Students", "Average %", "Pass rate %"], "rows": rows, "bar": 3}


def fees_by_class(m):
    from apps.finance.models import Invoice
    term = current_term(m.school)
    qs = Invoice.objects.filter(school=m.school, term=term).exclude(status=Invoice.VOID)
    rows = []
    for r in qs.values("school_class__name").annotate(b=Sum("total_kobo"), p=Sum("paid_kobo"), n=Count("id")) \
            .order_by("school_class__name"):
        b, p = r["b"] or 0, r["p"] or 0
        rows.append([r["school_class__name"] or "—", r["n"], b / 100, p / 100, (b - p) / 100,
                     round(100 * p / b) if b else 0])
    return {"title": f"Fees by class ({term.name if term else '—'})",
            "help": "From fee records (payments are made at the bank or office and recorded here).",
            "columns": ["Class", "Invoices", "Billed ₦", "Collected ₦", "Outstanding ₦", "Collected %"],
            "rows": rows, "bar": 5}


def debtors(m):
    from apps.finance.models import Invoice, Payment
    names = _class_of(m.school)
    owing = defaultdict(int)
    who = {}
    for inv in Invoice.objects.filter(school=m.school, status__in=[Invoice.ISSUED, Invoice.PART_PAID]) \
            .select_related("student"):
        owing[inv.student_id] += inv.balance_kobo
        who[inv.student_id] = inv.student
    last = dict(Payment.objects.filter(school=m.school, status=Payment.CONFIRMED).values("invoice__student_id")
                .annotate(d=Max("created_at"))
                .values_list("invoice__student_id", "d"))
    rows = [[who[s].full_name, who[s].admission_number, names.get(s, "—"), bal / 100,
             last[s].date().isoformat() if last.get(s) else "never"]
            for s, bal in sorted(owing.items(), key=lambda kv: -kv[1]) if bal > 0]
    return {"title": "Students owing fees (all terms)", "help": "Largest balance first.",
            "columns": ["Student", "Admission no.", "Class", "Balance ₦", "Last payment"], "rows": rows, "bar": None}


def collections_by_month(m):
    from apps.finance.models import Payment
    rows = [[r["mo"].strftime("%b %Y"), r["n"], (r["t"] or 0) / 100] for r in
            Payment.objects.filter(school=m.school, status=Payment.CONFIRMED).annotate(mo=TruncMonth("created_at"))
            .values("mo").annotate(t=Sum("amount_kobo"), n=Count("id")).order_by("mo")]
    return {"title": "Fee payments recorded by month", "help": "Confirmed payments (reversals excluded).",
            "columns": ["Month", "Payments", "Amount ₦"], "rows": rows, "bar": None}


def store_by_month(m):
    from apps.store.models import Sale
    rows = [[r["mo"].strftime("%b %Y"), r["n"], (r["t"] or 0) / 100] for r in
            Sale.objects.filter(school=m.school, status=Sale.PAID).annotate(mo=TruncMonth("created_at"))
            .values("mo").annotate(t=Sum("total_kobo"), n=Count("id")).order_by("mo")]
    return {"title": "Campus Store sales by month", "help": "Refunded sales excluded.",
            "columns": ["Month", "Sales", "Amount ₦"], "rows": rows, "bar": None}


def operations(m):
    from django.utils import timezone

    from apps.ops import models as O
    today = timezone.localdate()
    rows = []
    checks = [
        ("library.manage", "Library: overdue loans", lambda: O.Loan.objects.filter(
            school=m.school, returned_on__isnull=True, due_on__lt=today).count()),
        ("hr.manage", "HR: leave requests waiting", lambda: O.LeaveRequest.objects.filter(
            school=m.school, status="pending").count()),
        ("procurement.manage", "Procurement: requests waiting", lambda: O.PurchaseRequest.objects.filter(
            school=m.school, status="submitted").count()),
        ("facilities.manage", "Facilities: open maintenance requests", lambda: O.MaintenanceTicket.objects.filter(
            school=m.school).exclude(status="done").count()),
        ("security.manage", "Security: visitors on site now", lambda: O.Visitor.objects.filter(
            school=m.school, checked_out_at__isnull=True).count()),
        ("complaints.manage", "Complaints: open", lambda: O.Complaint.objects.filter(
            school=m.school, status__in=["open", "in_review"]).count()),
        ("health.manage", "Health: sick-bay visits this month", lambda: O.ClinicVisit.objects.filter(
            school=m.school, visited_at__date__gte=today.replace(day=1)).count()),
    ]
    for perm, label, fn in checks:
        if m.has_perm(perm):
            rows.append([label, fn()])
    return {"title": "Operations at a glance", "help": "Only the areas you manage.",
            "columns": ["Item", "Count"], "rows": rows, "bar": None}


# key → (function, permission, group)
DATASETS = {
    "students": (students_by_class, "students.view_all", "Students"),
    "attendance": (attendance_by_class, "attendance.manage", "Attendance"),
    "absence": (chronic_absence, "attendance.manage", "Attendance"),
    "results": (results_by_class, "results.view_all", "Academics"),
    "subjects": (subject_performance, "results.view_all", "Academics"),
    "fees": (fees_by_class, "finance.manage", "Fees"),
    "debtors": (debtors, "finance.manage", "Fees"),
    "collections": (collections_by_month, "finance.manage", "Fees"),
    "store": (store_by_month, "store.manage", "Campus Store"),
    "operations": (operations, "reports.view", "Operations"),
}


def allowed(m):
    from apps.billing.services import entitled
    mod = {"Fees": "finance", "Campus Store": "campus_store"}
    return [k for k, (_, perm, group) in DATASETS.items()
            if m.has_perm(perm) and entitled(m.school, mod.get(group, "reports"))]


def get(m, key):
    if key not in allowed(m):
        return None
    return DATASETS[key][0](m)
