"""Reports & Analytics: each dataset is computed live from the school's records
and gated by the permission that already protects that information.

A dataset returns {"title", "help", "columns", "rows", "bar": index of a 0–100
column to draw as a bar (or None), "chart": optional chart spec (see
charts.from_dataset)}. Money values are in naira (floats).

Public API (also used by the AI assistant):
    allowed(m) -> [keys]          get(m, key, period=None) -> dataset | None
    insights(m) -> [str]          kpis(m) -> [tile dicts]
"""
import datetime
import inspect
import logging
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, DateField, F, Max, Q, Sum
from django.db.models.functions import Coalesce, TruncDate, TruncMonth
from django.utils import timezone

from apps.academics.access import current_term, current_year

from . import charts

log = logging.getLogger(__name__)

PERIODS = {"12m": "Last 12 months", "term": "This term", "year": "This academic year"}
OK, GOLD, BAD = "var(--ok)", "var(--gold)", "var(--bad)"


# ================================================================ helpers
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


def _first(d):
    return d.replace(day=1)


def _add_months(d, n):
    y, mo = divmod(d.month - 1 + n, 12)
    return datetime.date(d.year + y, mo + 1, 1)


def _mkey(d):
    if isinstance(d, datetime.datetime):
        d = timezone.localtime(d).date() if timezone.is_aware(d) else d.date()
    return d.year, d.month


def _months(start, end):
    out, d = [], _first(start)
    while d <= end:
        out.append(d)
        d = _add_months(d, 1)
    return out


def _window(m, period=None):
    """(start, end, label) of the reporting window. Default: the last 12 months."""
    today = timezone.localdate()
    if period == "term":
        t = current_term(m.school)
        if t:
            return t.start_date, (today if t.start_date <= today <= t.end_date else t.end_date), t.name
    if period == "year":
        y = current_year(m.school)
        if y:
            return y.start_date, (today if y.start_date <= today <= y.end_date else y.end_date), y.name
    return _add_months(_first(today), -11), today, PERIODS["12m"]


def _pct(a, b):
    return round(100 * a / b) if b else 0


def _naira(kobo):
    return (kobo or 0) / 100


def _monthly(qs, date_field, value_field, start, end):
    """{(year, month): kobo} aggregated in the database. date_field may be a DateField or a DateTimeField."""
    is_dt = qs.model._meta.get_field(date_field).get_internal_type() == "DateTimeField"
    lookup = f"{date_field}__date" if is_dt else date_field
    qs = qs.filter(**{f"{lookup}__gte": start, f"{lookup}__lte": end})
    return {_mkey(r["mo"]): r["t"] or 0 for r in qs.annotate(mo=TruncMonth(date_field)).values("mo")
            .annotate(t=Sum(value_field)).order_by("mo") if r["mo"]}


def _income_expense(m, period=None):
    from apps.finance.models import Expense, Payment
    start, end, label = _window(m, period)
    inc = _monthly(Payment.objects.filter(school=m.school, status=Payment.CONFIRMED), "created_at", "amount_kobo",
                   start, end)
    exp = _monthly(Expense.objects.filter(school=m.school, reversed_at__isnull=True), "spent_on", "amount_kobo",
                   start, end)
    months = _months(start, end)
    return [(mo, inc.get(_mkey(mo), 0), exp.get(_mkey(mo), 0)) for mo in months], label


# ================================================================ students
def students_by_class(m):
    from apps.academics.models import Enrollment
    year = current_year(m.school)
    counts = defaultdict(lambda: defaultdict(int))
    if year:
        for r in Enrollment.objects.filter(school=m.school, academic_year=year, status=Enrollment.ACTIVE) \
                .values("school_class_id", "student__gender").annotate(n=Count("id")):
            counts[r["school_class_id"]][r["student__gender"]] += r["n"]
    rows = []
    for c in _classes(m.school):
        g = counts.get(c.pk, {})
        rows.append([c.name, g.get("male", 0), g.get("female", 0), g.get("male", 0) + g.get("female", 0)])
    rows.append(["All classes", sum(r[1] for r in rows), sum(r[2] for r in rows), sum(r[3] for r in rows)])
    return {"title": "Students by class", "help": "Active enrolments this academic year.",
            "columns": ["Class", "Boys", "Girls", "Total"], "rows": rows, "bar": None,
            "chart": {"type": "stacked", "y": [1, 2], "exclude": ["All classes"],
                      "title": "Enrolment by class (boys and girls)"}}


def admissions_by_month(m, period=None):
    from apps.students.models import Student
    start, end, label = _window(m, period)
    qs = Student.objects.filter(school=m.school).annotate(
        d=Coalesce("admission_date", TruncDate("created_at"), output_field=DateField())).filter(
        d__gte=start, d__lte=end)
    got = {_mkey(r["mo"]): r["n"] for r in qs.annotate(mo=TruncMonth("d")).values("mo").annotate(n=Count("id"))
           if r["mo"]}
    rows = [[mo.strftime("%b %Y"), got.get(_mkey(mo), 0)] for mo in _months(start, end)]
    return {"title": f"New admissions by month ({label})",
            "help": "Students by admission date (or the date they were registered, if no admission date).",
            "columns": ["Month", "New students"], "rows": rows, "bar": None,
            "chart": {"type": "bar", "y": [1], "title": "New admissions by month"}}


def student_status(m):
    from apps.students.models import Student
    names = dict(Student.STATUS_CHOICES)
    got = dict(Student.objects.filter(school=m.school).values_list("status").annotate(n=Count("id")))
    total = sum(got.values())
    rows = [[names.get(k, k.title()), n, _pct(n, total)] for k, n in sorted(got.items(), key=lambda kv: -kv[1])]
    return {"title": "Students by status", "help": "Every student record the school holds.",
            "columns": ["Status", "Students", "Share %"], "rows": rows, "bar": 2,
            "chart": {"type": "donut", "y": [1], "colors": [charts.SERIES[0], GOLD, charts.SERIES[2],
                                                            "var(--ink-3)", "var(--info)"]}}


# ================================================================ attendance
def _att_rate(total, attended):
    return round(100 * attended / total) if total else 0


def attendance_by_class(m):
    from apps.attendance.models import AttendanceRecord
    term = current_term(m.school)
    qs = AttendanceRecord.objects.filter(school=m.school, term=term) if term else AttendanceRecord.objects.none()
    rows = [[r["school_class__name"], r["t"], r["a"], _att_rate(r["t"], r["a"])] for r in
            qs.values("school_class__name", "school_class__level_order")
            .annotate(t=Count("id"), a=Count("id", filter=Q(status__in=AttendanceRecord.ATTENDED)))
            .order_by("school_class__level_order", "school_class__name")]
    return {"title": f"Attendance by class ({term.name if term else 'no current term'})",
            "help": "Present, late and left-early count as attended.",
            "columns": ["Class", "Marks", "Attended", "Rate %"], "rows": rows, "bar": 3,
            "chart": {"type": "bar", "y": [3], "kind": "pct", "domain": (0, 100),
                      "title": "Attendance rate by class"}}


def _daily_attendance(m, term):
    from apps.attendance.models import AttendanceRecord
    if term is None:
        return []
    return [(r["date"], r["t"], r["a"]) for r in AttendanceRecord.objects.filter(school=m.school, term=term)
            .values("date").annotate(t=Count("id"), a=Count("id", filter=Q(status__in=AttendanceRecord.ATTENDED)))
            .order_by("date")]


def attendance_trend(m):
    term = current_term(m.school)
    days = _daily_attendance(m, term)
    weekly = days and (days[-1][0] - days[0][0]).days > 28
    if weekly:
        agg = defaultdict(lambda: [0, 0])
        for d, t, a in days:
            wk = d - datetime.timedelta(days=d.weekday())
            agg[wk][0] += t
            agg[wk][1] += a
        rows = [[f"w/c {wk.strftime('%d %b')}", t, a, _att_rate(t, a)] for wk, (t, a) in sorted(agg.items())]
    else:
        rows = [[d.strftime("%a %d %b"), t, a, _att_rate(t, a)] for d, t, a in days]
    return {"title": f"Attendance rate trend ({term.name if term else 'no current term'})",
            "help": "Share of register marks that were present, late or left early, "
                    + ("by week (w/c = week commencing)." if weekly else "by school day."),
            "columns": ["Week" if weekly else "Day", "Marks", "Attended", "Rate %"], "rows": rows, "bar": 3,
            "chart": {"type": "line", "y": [3], "kind": "pct", "domain": (0, 100),
                      "title": "Attendance rate this term"}}


def attendance_by_weekday(m):
    term = current_term(m.school)
    agg = defaultdict(lambda: [0, 0])
    for d, t, a in _daily_attendance(m, term):
        agg[d.weekday()][0] += t
        agg[d.weekday()][1] += a
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    rows = [[names[k][:3], t, a, _att_rate(t, a)] for k, (t, a) in sorted(agg.items())]
    return {"title": "Attendance by day of the week (this term)", "help": "Spot days with weaker attendance.",
            "columns": ["Day", "Marks", "Attended", "Rate %"], "rows": rows, "bar": 3,
            "chart": {"type": "bar", "y": [3], "kind": "pct", "domain": (0, 100)}}


def chronic_absence(m, threshold=80):
    from apps.attendance.models import AttendanceRecord
    from apps.students.models import Student
    term = current_term(m.school)
    names = _class_of(m.school)
    stats = AttendanceRecord.objects.filter(school=m.school, term=term).values("student_id").annotate(
        total=Count("id"), attended=Count("id", filter=Q(status__in=AttendanceRecord.ATTENDED)),
        absent=Count("id", filter=Q(status=AttendanceRecord.ABSENT)))
    flagged = {}
    for r in stats:
        rate = round(100 * r["attended"] / r["total"]) if r["total"] else 100
        if r["total"] >= 5 and rate < threshold:
            flagged[r["student_id"]] = (r["absent"], rate)
    students = {s.pk: s for s in Student.objects.filter(school=m.school, pk__in=list(flagged))}
    rows = [[students[sid].full_name, students[sid].admission_number, names.get(sid, "—"), absent, rate]
            for sid, (absent, rate) in flagged.items() if sid in students]
    rows.sort(key=lambda x: x[4])
    return {"title": f"Students below {threshold}% attendance this term",
            "help": "Only students with at least 5 register marks. Follow up early.",
            "columns": ["Student", "Admission no.", "Class", "Days absent", "Rate %"], "rows": rows, "bar": 4,
            "chart": {"type": "hbar", "y": [4], "kind": "pct", "domain": (0, 100), "limit": 15,
                      "colors": [BAD], "title": "Lowest attendance rates"}}


# ================================================================ results
def _published_scores(school, term):
    """[(class_name, subject_name, student_id, percent, sheet_id)] for every complete score on a
    published sheet this term, for students on the class roster. A handful of queries in total."""
    from apps.academics.models import Enrollment
    from apps.results.models import Score
    from apps.results.models import ResultSheet
    if term is None:
        return []
    sheets = {s.pk: s for s in ResultSheet.objects.filter(school=school, term=term, status=ResultSheet.PUBLISHED)
              .select_related("subject", "school_class")}
    if not sheets:
        return []
    comps = list(term.components.all())
    if not comps:
        return []
    max_total = sum(c.max_score for c in comps) or Decimal(1)
    roster = set(Enrollment.objects.filter(
        school=school, academic_year_id=term.academic_year_id, status=Enrollment.ACTIVE,
        school_class_id__in={s.school_class_id for s in sheets.values()}).values_list("school_class_id", "student_id"))
    totals = defaultdict(lambda: [Decimal(0), 0])
    for sid, stid, value in Score.objects.filter(sheet_id__in=list(sheets), component__in=comps) \
            .values_list("sheet_id", "student_id", "value"):
        t = totals[(sid, stid)]
        t[0] += value
        t[1] += 1
    out = []
    for (sid, stid), (tot, cnt) in totals.items():
        sh = sheets[sid]
        if cnt == len(comps) and (sh.school_class_id, stid) in roster:
            out.append((sh.school_class.name, sh.subject.name, stid, (tot / max_total * 100).quantize(Decimal("0.1")),
                        sid))
    return out


def results_by_class(m):
    term = current_term(m.school)
    per_sheet = defaultdict(list)
    sheet_class = {}
    for cls, _, _, pct, sid in _published_scores(m.school, term):
        per_sheet[sid].append(pct)
        sheet_class[sid] = cls
    by_class = defaultdict(list)
    for sid, pcts in per_sheet.items():
        by_class[sheet_class[sid]].append((sum(pcts) / len(pcts)).quantize(Decimal("0.1")))
    rows = []
    for c in _classes(m.school):
        avgs = by_class.get(c.name, [])
        avg = float(sum(avgs) / len(avgs)) if avgs else None
        rows.append([c.name, len(avgs), round(avg, 1) if avg is not None else "—"])
    return {"title": f"Published results by class ({term.name if term else '—'})",
            "help": "Average of each published subject's class average.",
            "columns": ["Class", "Subjects published", "Average %"], "rows": rows, "bar": 2,
            "chart": {"type": "bar", "y": [2], "kind": "pct", "domain": (0, 100), "title": "Class averages"}}


def subject_performance(m):
    term = current_term(m.school)
    per = defaultdict(list)
    for _, subject, _, pct, _ in _published_scores(m.school, term):
        per[subject].append(pct)
    rows = []
    for name, pcts in sorted(per.items()):
        avg = float(sum(pcts) / len(pcts))
        passed = sum(1 for p in pcts if p >= Decimal(50))
        rows.append([name, len(pcts), round(avg, 1), round(100 * passed / len(pcts))])
    rows.sort(key=lambda r: -r[2])
    return {"title": "Subject performance (published, this term)", "help": "Pass = 50% or more.",
            "columns": ["Subject", "Students", "Average %", "Pass rate %"], "rows": rows, "bar": 3,
            "chart": {"type": "hbar", "y": [2], "kind": "pct", "domain": (0, 100),
                      "title": "Average score by subject"}}


def score_distribution(m):
    term = current_term(m.school)
    pcts = [p for _, _, _, p, _ in _published_scores(m.school, term)]
    labels, counts = charts.bins(pcts, [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100])
    rows = [[f"{lab}%", n, _pct(n, len(pcts))] for lab, n in zip(labels, counts)] if pcts else []
    return {"title": f"Score distribution ({term.name if term else '—'})",
            "help": "Every published subject score this term, grouped in 10-point bands.",
            "columns": ["Score band", "Scores", "Share %"], "rows": rows, "bar": None,
            "chart": {"type": "histogram", "y": [1], "title": "How scores are spread"}}


def grade_distribution(m):
    from apps.results.services import default_scheme
    term = current_term(m.school)
    pcts = [p for _, _, _, p, _ in _published_scores(m.school, term)]
    scheme = default_scheme(m.school)
    bands = list(scheme.bands.order_by("-min_score")) if scheme else []
    counts = defaultdict(int)
    for p in pcts:
        band = next((b for b in bands if p >= b.min_score), None)
        counts[band.grade if band else "—"] += 1
    rows = [[b.grade, counts.get(b.grade, 0), _pct(counts.get(b.grade, 0), len(pcts))] for b in bands] \
        if pcts else []
    if counts.get("—"):
        rows.append(["No grade", counts["—"], _pct(counts["—"], len(pcts))])
    return {"title": "Grade distribution (published, this term)",
            "help": f"Grades from the {'“' + scheme.name + '” ' if scheme else ''}grading scheme.",
            "columns": ["Grade", "Scores", "Share %"], "rows": rows, "bar": 2,
            "chart": {"type": "bar", "y": [1], "title": "Grades awarded"}}


# ================================================================ finance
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
            "rows": rows, "bar": 5,
            "chart": {"type": "stacked", "y": [3, 4], "kind": "money", "colors": ["var(--accent)", "var(--ink-3)"],
                      "title": "Collected vs outstanding by class"}}


def fee_status_by_class(m):
    from apps.finance.models import Invoice
    term = current_term(m.school)
    qs = Invoice.objects.filter(school=m.school, term=term).exclude(status=Invoice.VOID) if term \
        else Invoice.objects.none()
    agg = defaultdict(lambda: defaultdict(int))
    order = {}
    for r in qs.values("school_class__name", "school_class__level_order", "status").annotate(n=Count("id")):
        name = r["school_class__name"] or "—"
        agg[name][r["status"]] += r["n"]
        order[name] = (r["school_class__level_order"] or 0, name)
    rows = []
    for name in sorted(agg, key=lambda k: order[k]):
        g = agg[name]
        full, part, none = g[Invoice.PAID], g[Invoice.PART_PAID], g[Invoice.ISSUED]
        n = full + part + none
        rows.append([name, n, full, part, none, _pct(full, n), _pct(part, n), _pct(none, n)])
    return {"title": f"Who has paid, by class ({term.name if term else '—'})",
            "help": "Students' fee invoices this term: fully paid, part paid or not paid at all.",
            "columns": ["Class", "Students billed", "Fully paid", "Part paid", "Not paid", "Fully paid %",
                        "Part paid %", "Not paid %"], "rows": rows, "bar": 5,
            "chart": {"type": "stacked", "y": [5, 6, 7], "kind": "pct", "percent_scale": True,
                      "names": ["Fully paid", "Part paid", "Not paid"], "colors": [OK, GOLD, BAD],
                      "title": "% of students fully paid, part paid and not paid"}}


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
            "columns": ["Student", "Admission no.", "Class", "Balance ₦", "Last payment"], "rows": rows, "bar": None,
            "chart": {"type": "hbar", "y": [3], "kind": "money", "limit": 10, "colors": [GOLD],
                      "title": "Ten largest balances"}}


def collections_by_month(m):
    from apps.finance.models import Payment
    rows = [[r["mo"].strftime("%b %Y"), r["n"], (r["t"] or 0) / 100] for r in
            Payment.objects.filter(school=m.school, status=Payment.CONFIRMED).annotate(mo=TruncMonth("created_at"))
            .values("mo").annotate(t=Sum("amount_kobo"), n=Count("id")).order_by("mo")]
    return {"title": "Fee payments recorded by month", "help": "Confirmed payments (reversals excluded).",
            "columns": ["Month", "Payments", "Amount ₦"], "rows": rows, "bar": None,
            "chart": {"type": "line", "y": [2], "kind": "money", "title": "Fee collections by month"}}


def income_vs_expenses(m, period=None):
    months, label = _income_expense(m, period)
    rows = [[mo.strftime("%b %Y"), _naira(i), _naira(e), _naira(i - e)] for mo, i, e in months]
    return {"title": f"Fee income vs expenses ({label})",
            "help": "Confirmed fee payments against recorded expenses each month. Net = income − expenses.",
            "columns": ["Month", "Fee income ₦", "Expenses ₦", "Net ₦"], "rows": rows, "bar": None,
            "chart": {"type": "line", "y": [1, 2, 3], "kind": "money", "names": ["Fee income", "Expenses", "Net"],
                      "colors": ["var(--accent)", "var(--gold)", "var(--accent-2)"], "dash": [2],
                      "title": "Is the school's money growing? Income, expenses and net by month"}}


def finance_growth(m, period=None):
    months, label = _income_expense(m, period)
    rows = []
    for k in range(1, len(months)):
        prev, cur = months[k - 1][1], months[k][1]
        rows.append([months[k][0].strftime("%b %Y"), _naira(cur), _naira(cur - prev),
                     round(100 * (cur - prev) / prev, 1) if prev else "—"])
    return {"title": f"Month-on-month growth in fee collections ({label})",
            "help": "Change in confirmed fee payments compared with the month before. "
                    "— means there were no collections the month before.",
            "columns": ["Month", "Collected ₦", "Change ₦", "Growth %"], "rows": rows, "bar": None,
            "chart": {"type": "bar", "y": [2], "kind": "money", "signed": True,
                      "title": "Change in collections vs the month before"}}


def collection_rate_trend(m):
    from apps.finance.models import Invoice, Payment
    term = current_term(m.school)
    rows = []
    if term:
        billed = Invoice.objects.filter(school=m.school, term=term).exclude(status=Invoice.VOID) \
            .aggregate(t=Sum("total_kobo"))["t"] or 0
        pay = Payment.objects.filter(school=m.school, status=Payment.CONFIRMED, invoice__term=term)
        got = {_mkey(r["mo"]): r["t"] or 0 for r in pay.annotate(mo=TruncMonth("created_at")).values("mo")
               .annotate(t=Sum("amount_kobo")) if r["mo"]}
        first = min([datetime.date(*k, 1) for k in got] + [_first(term.start_date)])
        cum = 0
        for mo in _months(first, timezone.localdate()):
            cum += got.get(_mkey(mo), 0)
            rows.append([mo.strftime("%b %Y"), _naira(got.get(_mkey(mo), 0)), _naira(cum), _pct(cum, billed)])
    return {"title": f"Collection rate through the term ({term.name if term else '—'})",
            "help": "Share of this term's billed fees collected so far, month by month.",
            "columns": ["Month", "Collected in month ₦", "Collected to date ₦", "Collection rate %"],
            "rows": rows, "bar": 3,
            "chart": {"type": "line", "y": [3], "kind": "pct", "domain": (0, 100),
                      "title": "Collection rate this term"}}


def payment_methods(m, period=None):
    from apps.finance.models import Payment
    start, end, label = _window(m, period)
    names = dict(Payment.METHODS)
    qs = Payment.objects.filter(school=m.school, status=Payment.CONFIRMED, created_at__date__gte=start,
                                created_at__date__lte=end).values("method").annotate(n=Count("id"),
                                                                                       t=Sum("amount_kobo"))
    total = sum(r["t"] or 0 for r in qs)
    rows = [[names.get(r["method"], r["method"]), r["n"], _naira(r["t"]), _pct(r["t"] or 0, total)]
            for r in sorted(qs, key=lambda r: -(r["t"] or 0))]
    return {"title": f"How fees are paid ({label})", "help": "Confirmed payments by payment method.",
            "columns": ["Method", "Payments", "Amount ₦", "Share %"], "rows": rows, "bar": 3,
            "chart": {"type": "donut", "y": [2], "kind": "money"}}


def expenses_by_category(m, period=None):
    from apps.finance.models import Expense
    start, end, label = _window(m, period)
    names = dict(Expense.CATEGORIES)
    qs = list(Expense.objects.filter(school=m.school, reversed_at__isnull=True, spent_on__gte=start,
                                     spent_on__lte=end).values("category")
              .annotate(n=Count("id"), t=Sum("amount_kobo")).order_by("-t"))
    total = sum(r["t"] or 0 for r in qs)
    rows = [[names.get(r["category"], r["category"]), r["n"], _naira(r["t"]), _pct(r["t"] or 0, total)] for r in qs]
    return {"title": f"Expenses by category ({label})", "help": "Recorded expenses (reversed ones excluded).",
            "columns": ["Category", "Entries", "Amount ₦", "Share %"], "rows": rows, "bar": 3,
            "chart": {"type": "hbar", "y": [2], "kind": "money", "colors": [GOLD],
                      "title": "Where the money goes"}}


# ================================================================ store
def store_by_month(m):
    from apps.store.models import Sale
    rows = [[r["mo"].strftime("%b %Y"), r["n"], (r["t"] or 0) / 100] for r in
            Sale.objects.filter(school=m.school, status=Sale.PAID).annotate(mo=TruncMonth("created_at"))
            .values("mo").annotate(t=Sum("total_kobo"), n=Count("id")).order_by("mo")]
    return {"title": "Campus Store sales by month", "help": "Refunded sales excluded.",
            "columns": ["Month", "Sales", "Amount ₦"], "rows": rows, "bar": None,
            "chart": {"type": "line", "y": [2], "kind": "money", "title": "Store sales by month"}}


def store_top_products(m, period=None):
    from apps.store.models import Sale, SaleLine
    start, end, label = _window(m, period)
    qs = SaleLine.objects.filter(school=m.school, sale__status=Sale.PAID, sale__created_at__date__gte=start,
                                 sale__created_at__date__lte=end).values("variant__product__name") \
        .annotate(q=Sum("quantity"), t=Sum(F("quantity") * F("unit_price_kobo"))).order_by("-t")[:15]
    rows = [[r["variant__product__name"], r["q"] or 0, _naira(r["t"])] for r in qs]
    return {"title": f"Top-selling products ({label})", "help": "By sales value; refunded sales excluded.",
            "columns": ["Product", "Units sold", "Amount ₦"], "rows": rows, "bar": None,
            "chart": {"type": "hbar", "y": [2], "kind": "money", "limit": 10, "title": "Top products by sales"}}


# ================================================================ staff, HR and operations
def staff_by_role(m):
    from apps.accounts.models import Membership
    qs = Membership.objects.filter(school=m.school, status=Membership.ACTIVE).exclude(
        role__key__in=["parent", "student"]).values("role__name").annotate(n=Count("id")).order_by("-n", "role__name")
    rows = [[r["role__name"], r["n"]] for r in qs]
    return {"title": "Staff by role", "help": "Active staff members of the school (parents and students excluded).",
            "columns": ["Role", "Members"], "rows": rows, "bar": None,
            "chart": {"type": "hbar", "y": [1], "title": "Staff by role"}}


def leave_by_status(m):
    from apps.ops.models import LeaveRequest
    year = current_year(m.school)
    qs = LeaveRequest.objects.filter(school=m.school)
    if year:
        qs = qs.filter(start_date__gte=year.start_date)
    got = dict(qs.values_list("status").annotate(n=Count("id")))
    order = [("pending", "Waiting"), ("approved", "Approved"), ("rejected", "Rejected"), ("cancelled", "Cancelled")]
    total = sum(got.values())
    rows = [[lab, got.get(k, 0), _pct(got.get(k, 0), total)] for k, lab in order if got.get(k)]
    return {"title": "Leave requests by status (this academic year)", "help": "Staff leave requests and decisions.",
            "columns": ["Status", "Requests", "Share %"], "rows": rows, "bar": 2,
            "chart": {"type": "donut", "y": [1], "colors": [GOLD, OK, BAD, "var(--ink-3)"]}}


def payroll_by_month(m):
    from apps.staff.models import PayrollRun
    qs = PayrollRun.objects.filter(school=m.school).values("month", "status").annotate(
        n=Count("payslips"), g=Sum("payslips__gross_kobo"), net=Sum("payslips__net_kobo")).order_by("month")
    rows = [[r["month"].strftime("%b %Y"), "Approved" if r["status"] == "approved" else "Draft", r["n"],
             _naira(r["g"]), _naira(r["net"])] for r in qs]
    return {"title": "Payroll by month", "help": "Payroll records (TOKLAK doesn't move salary money).",
            "columns": ["Month", "Status", "Payslips", "Gross ₦", "Net pay ₦"], "rows": rows, "bar": None,
            "chart": {"type": "line", "y": [3, 4], "kind": "money", "names": ["Gross", "Net pay"],
                      "title": "Payroll cost by month"}}


def operations(m):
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
        ("transport.manage", "Transport: children on a bus right now", lambda: O.TripStop.objects.filter(
            school=m.school, trip__status="open", status="boarded").count()),
    ]
    for perm, label, fn in checks:
        if m.has_perm(perm):
            rows.append([label, fn()])
    return {"title": "Operations at a glance", "help": "Only the areas you manage.",
            "columns": ["Item", "Count"], "rows": rows, "bar": None,
            "chart": {"type": "hbar", "y": [1], "colors": [GOLD], "title": "Open items by area"}}


# ================================================================ transport (bus trips)
def bus_trips(m, period=None):
    """Bus trips run each month, children carried, absences and trips closed with children on board."""
    from apps.ops.models import Trip, TripStop
    start, end, label = _window(m, period)
    trips = Trip.objects.filter(school=m.school, date__gte=start, date__lte=end)
    t_by = {_mkey(r["mo"]): (r["n"], r["bad"]) for r in trips.annotate(mo=TruncMonth("date")).values("mo")
            .annotate(n=Count("id"), bad=Count("id", filter=Q(on_board_at_close__gt=0))).order_by("mo") if r["mo"]}
    stops = TripStop.objects.filter(school=m.school, trip__date__gte=start, trip__date__lte=end)
    s_by = {_mkey(r["mo"]): (r["rode"], r["absent"]) for r in stops.annotate(mo=TruncMonth("trip__date"))
            .values("mo").annotate(rode=Count("id", filter=Q(boarded_at__isnull=False)),
                                   absent=Count("id", filter=Q(status="absent"))).order_by("mo") if r["mo"]}
    rows = []
    for mo in _months(start, end):
        n, bad = t_by.get(_mkey(mo), (0, 0))
        rode, absent = s_by.get(_mkey(mo), (0, 0))
        rows.append([mo.strftime("%b %Y"), n, rode, absent, bad])
    return {"title": f"Bus trips by month ({label})",
            "help": "Morning and afternoon trips run by drivers in TOKLAK. 'Closed with children on board' counts "
                    "trips ended while a child was still marked as on the bus: each one should be checked.",
            "columns": ["Month", "Trips", "Children carried", "Absences", "Closed with children on board"],
            "rows": rows, "bar": None,
            "chart": {"type": "grouped", "y": [1, 4], "names": ["Trips", "Closed with children on board"],
                      "colors": [charts.SERIES[0], BAD], "title": "Bus trips and on-board-at-close incidents"}}


def bus_routes(m, period=None):
    """Bus trips per route: trips, children carried, absences and incidents."""
    from apps.ops.models import Route, Trip, TripStop
    start, end, label = _window(m, period)
    trips = {r["route_id"]: r for r in Trip.objects.filter(school=m.school, date__gte=start, date__lte=end)
             .values("route_id").annotate(n=Count("id"), bad=Count("id", filter=Q(on_board_at_close__gt=0)))
             .order_by("route_id")}
    stops = {r["trip__route_id"]: r for r in TripStop.objects.filter(
        school=m.school, trip__date__gte=start, trip__date__lte=end).values("trip__route_id").annotate(
        rode=Count("id", filter=Q(boarded_at__isnull=False)), absent=Count("id", filter=Q(status="absent")),
        total=Count("id")).order_by("trip__route_id")}
    rows = []
    for r in Route.objects.filter(school=m.school).order_by("name"):
        t, st = trips.get(r.pk, {}), stops.get(r.pk, {})
        rows.append([r.name, t.get("n", 0), st.get("rode", 0), st.get("absent", 0),
                     _pct(st.get("absent", 0), st.get("total", 0)), t.get("bad", 0)])
    return {"title": f"Bus trips by route ({label})", "help": "Each route's trips, riders, absences and incidents.",
            "columns": ["Route", "Trips", "Children carried", "Absences", "Absence %", "Closed with children on board"],
            "rows": rows, "bar": 4, "chart": {"type": "hbar", "y": [1], "colors": [charts.SERIES[0]],
                                               "title": "Trips run per route"}}


def bus_absence(m, period=None):
    """Children most often marked absent from the school bus."""
    from apps.ops.models import TripStop
    start, end, label = _window(m, period)
    rows = []
    for r in TripStop.objects.filter(school=m.school, trip__date__gte=start, trip__date__lte=end) \
            .values("student__first_name", "student__last_name", "student__admission_number", "trip__route__name") \
            .annotate(total=Count("id"), absent=Count("id", filter=Q(status="absent"))) \
            .filter(absent__gt=0).order_by("-absent", "student__last_name")[:50]:
        rows.append([f"{r['student__first_name']} {r['student__last_name']} ({r['student__admission_number']})",
                     r["trip__route__name"], r["total"], r["absent"], _pct(r["absent"], r["total"])])
    return {"title": f"Bus absences by child ({label})",
            "help": "Children marked absent by the bus driver or escort (they weren't at the pickup point).",
            "columns": ["Child", "Route", "Trips", "Absent", "Absent %"], "rows": rows, "bar": 4,
            "chart": {"type": "hbar", "y": [3], "colors": [GOLD], "limit": 15, "title": "Most bus absences"}}


def _transport_insights(m):
    from apps.ops.models import Trip, TripStop
    out = []
    today = timezone.localdate()
    trips = Trip.objects.filter(school=m.school, date=today)
    n = trips.count()
    if n:
        on = TripStop.objects.filter(trip__in=trips.filter(status="open"), status="boarded").count()
        rode = TripStop.objects.filter(trip__in=trips, boarded_at__isnull=False).count()
        s = f"{n} bus trip{'s' if n != 1 else ''} today; {rode} child{'ren' if rode != 1 else ''} carried so far"
        out.append(s + (f", {on} on a bus right now." if on else "."))
    month_ago = today - datetime.timedelta(days=30)
    bad = Trip.objects.filter(school=m.school, date__gte=month_ago, on_board_at_close__gt=0).count()
    if bad:
        out.append(f"{bad} bus trip{'s were' if bad != 1 else ' was'} closed with children still marked on board "
                   f"in the last 30 days. Check them in Transport → Trip history.")
    elif Trip.objects.filter(school=m.school, date__gte=month_ago).exists():
        out.append("Every bus trip in the last 30 days ended with all children accounted for.")
    return out


# ================================================================ gate clocking
def _staff_rows(m, start, end):
    """All expected staff's classified days between start and end (apps/clocking)."""
    from apps.clocking import services as C
    members = C.expected_staff(m.school)
    return C.staff_days(m.school, members, start, end), {x.user_id: x for x in members}


def staff_punctuality(m):
    """Weekly share of staff clock-ins that were on time, over the last 12 weeks."""
    today = timezone.localdate()
    monday = today - datetime.timedelta(days=today.weekday())
    start = monday - datetime.timedelta(weeks=11)
    days, _ = _staff_rows(m, start, today)
    agg = defaultdict(lambda: [0, 0, 0, 0])  # expected, present, late, absent
    for rows in days.values():
        for r in rows:
            wk = r["date"] - datetime.timedelta(days=r["date"].weekday())
            if r["status"] == "present" and r["working"]:
                agg[wk][1] += 1
                agg[wk][2] += 1 if r["late"] else 0
            if r["status"] == "absent":
                agg[wk][3] += 1
            if r["working"] and r["status"] in ("present", "absent", "not_yet"):
                agg[wk][0] += 1
    rows = []
    wk = start
    while wk <= monday:
        e, p, late, a = agg.get(wk, [0, 0, 0, 0])
        rows.append([f"w/c {wk.strftime('%d %b')}", e, p, p - late, late, a, _pct(p - late, p)])
        wk += datetime.timedelta(weeks=1)
    return {"title": "Staff punctuality (last 12 weeks)",
            "help": "Working days only. On time = clocked in by resumption time plus grace minutes. Absent = no "
                    "clock-in, no approved leave and no duty elsewhere (w/c = week commencing).",
            "columns": ["Week", "Staff-days expected", "Clocked in", "On time", "Late", "Absent", "On time %"],
            "rows": rows, "bar": 6,
            "chart": {"type": "line", "y": [6], "kind": "pct", "domain": (0, 100), "title": "Staff on time, by week"}}


def staff_lates(m, period=None):
    """Lates and absences per staff member."""
    from apps.clocking.services import summarise
    start, end, label = _window(m, period)
    days, members = _staff_rows(m, start, end)
    rows = []
    for uid, drows in days.items():
        s = summarise(drows)
        late_mins = [r["minutes_late"] for r in drows if r["status"] == "present" and r["late"]]
        u = members[uid].user
        rows.append([u.full_name or u.email, s["working_days"], s["present"], s["late"], s["absent"],
                     round(sum(late_mins) / len(late_mins)) if late_mins else 0, s["avg_arrival_label"]])
    rows.sort(key=lambda r: (-r[3], -r[4], r[0]))
    return {"title": f"Lates by staff member ({label})",
            "help": "From gate clocking. Late = clocked in after resumption time plus grace minutes.",
            "columns": ["Staff", "Working days", "Days present", "Late", "Absent", "Average minutes late",
                        "Average arrival"],
            "rows": rows, "bar": None,
            "chart": {"type": "hbar", "y": [3], "colors": [GOLD], "limit": 15, "title": "Most late arrivals"}}


def staff_arrival_weekday(m, period=None):
    """Average staff arrival time by day of the week."""
    from apps.clocking import services as C
    from apps.clocking.models import StaffClock
    start, end, label = _window(m, period)
    cfg = C.settings_for(m.school)
    agg = defaultdict(list)
    for t in StaffClock.objects.filter(school=m.school, date__gte=start, date__lte=end, in_at__isnull=False) \
            .values_list("in_at", flat=True):
        lt = timezone.localtime(t)
        agg[lt.weekday()].append(C._minutes(lt.time()))
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    base = C._minutes(cfg.resumption_time)
    rows = []
    for k in sorted(agg):
        avg = sum(agg[k]) / len(agg[k])
        rows.append([names[k][:3], len(agg[k]), C.tclock(C._from_minutes(avg)), round(avg - base)])
    return {"title": f"Average staff arrival by weekday ({label})",
            "help": f"Average clock-in time each weekday. Minutes are compared with resumption time "
                    f"({C.tclock(cfg.resumption_time)}): negative = early.",
            "columns": ["Day", "Clock-ins", "Average arrival", "Minutes after resumption"], "rows": rows, "bar": None,
            "chart": {"type": "bar", "y": [3], "signed": True, "title": "Minutes after resumption, by weekday"}}


def gate_arrivals(m):
    """Students coming through the gate each day (last 30 days)."""
    from apps.clocking import services as C
    from apps.clocking.models import StudentGateLog
    today = timezone.localdate()
    start = today - datetime.timedelta(days=29)
    cfg = C.settings_for(m.school)
    agg = defaultdict(lambda: [0, 0, 0])
    for g in StudentGateLog.objects.filter(school=m.school, date__gte=start, date__lte=today).only(
            "date", "arrived_at", "left_at"):
        agg[g.date][0] += 1
        agg[g.date][1] += 1 if g.left_at else 0
        agg[g.date][2] += 1 if C.student_is_late(cfg, g) else 0
    rows = [[d.strftime("%a %d %b"), a, left, late] for d, (a, left, late) in sorted(agg.items())]
    return {"title": "Student gate arrivals by day (last 30 days)",
            "help": f"Students whose ID card (or admission number) was scanned at the gate. Late = arrived after "
                    f"{C.tclock(cfg.student_start_time)}.",
            "columns": ["Day", "Arrived", "Left", "Late"], "rows": rows, "bar": None,
            "chart": {"type": "line", "y": [1, 3], "names": ["Arrived", "Late"], "colors": [charts.SERIES[0], GOLD],
                      "title": "Students arriving at the gate"}}


def late_students_by_class(m, period=None):
    """Late gate arrivals by class (current academic year's classes)."""
    from apps.clocking import services as C
    from apps.clocking.models import StudentGateLog
    start, end, label = _window(m, period)
    cfg = C.settings_for(m.school)
    cls_of = _class_of(m.school)
    agg = defaultdict(lambda: [0, 0])
    for g in StudentGateLog.objects.filter(school=m.school, date__gte=start, date__lte=end).only(
            "student_id", "arrived_at"):
        c = cls_of.get(g.student_id, "No class")
        agg[c][0] += 1
        agg[c][1] += 1 if C.student_is_late(cfg, g) else 0
    order = {c.name: i for i, c in enumerate(_classes(m.school))}
    rows = [[c, a, late, _pct(late, a)] for c, (a, late) in sorted(agg.items(), key=lambda kv: order.get(kv[0], 999))]
    return {"title": f"Late students by class ({label})",
            "help": f"Gate arrivals after {C.tclock(cfg.student_start_time)}, as a share of each class's arrivals.",
            "columns": ["Class", "Arrivals", "Late", "Late %"], "rows": rows, "bar": 3,
            "chart": {"type": "hbar", "y": [3], "kind": "pct", "colors": [GOLD], "title": "Late arrivals % by class"}}


def _clocking_insights(m):
    from apps.clocking import services as C
    out = []
    if not C.in_use(m.school):
        return out
    b = C.today_board(m.school)
    if b["working"] and b["expected"]:
        s = f"Today {b['present']} of {b['expected']} staff have clocked in"
        late = len(b["groups"]["late"])
        s += f"; {late} late." if late else "; nobody late."
        out.append(s)
    if b["arrived"]:
        out.append(f"{b['arrived']} student{'s' if b['arrived'] != 1 else ''} came through the gate today; "
                   f"{len(b['still_in'])} still in school.")
    if b["flags"]:
        out.append(f"{len(b['flags'])} student{'s' if len(b['flags']) != 1 else ''} came through the gate but "
                   "{} not marked present in the class register. Check the Gate clocking Today board."
                   .format("are" if len(b["flags"]) != 1 else "is"))
    weeks = staff_punctuality(m)["rows"]
    cur, prev = weeks[-1], weeks[-2]
    if prev[2]:
        msg = f"Staff were on time {prev[6]}% of the time last week"
        if cur[2]:
            msg += f"; {cur[6]}% so far this week."
        out.append(msg if msg.endswith(".") else msg + ".")
    today = timezone.localdate()
    lates = [r for r in staff_lates(m, None)["rows"] if r[3]] if C.StaffClock.objects.filter(
        school=m.school, date__gte=today - datetime.timedelta(days=30)).exists() else []
    if lates:
        out.append(f"Most late arrivals in the last 12 months: {lates[0][0]} ({lates[0][3]}).")
    return out


# ================================================================ registry
# key → (function, permission, group)
DATASETS = {
    "students": (students_by_class, "students.view_all", "Students"),
    "admissions": (admissions_by_month, "students.view_all", "Students"),
    "student_status": (student_status, "students.view_all", "Students"),
    "attendance": (attendance_by_class, "attendance.manage", "Attendance"),
    "attendance_trend": (attendance_trend, "attendance.manage", "Attendance"),
    "attendance_weekday": (attendance_by_weekday, "attendance.manage", "Attendance"),
    "absence": (chronic_absence, "attendance.manage", "Attendance"),
    "results": (results_by_class, "results.view_all", "Academics"),
    "subjects": (subject_performance, "results.view_all", "Academics"),
    "score_distribution": (score_distribution, "results.view_all", "Academics"),
    "grades": (grade_distribution, "results.view_all", "Academics"),
    "income_expenses": (income_vs_expenses, "finance.manage", "Fees"),
    "finance_growth": (finance_growth, "finance.manage", "Fees"),
    "collection_rate": (collection_rate_trend, "finance.manage", "Fees"),
    "fees": (fees_by_class, "finance.manage", "Fees"),
    "fee_status": (fee_status_by_class, "finance.manage", "Fees"),
    "payment_methods": (payment_methods, "finance.manage", "Fees"),
    "expense_categories": (expenses_by_category, "finance.manage", "Fees"),
    "debtors": (debtors, "finance.manage", "Fees"),
    "collections": (collections_by_month, "finance.manage", "Fees"),
    "store": (store_by_month, "store.manage", "Campus Store"),
    "store_products": (store_top_products, "store.manage", "Campus Store"),
    "staff_roles": (staff_by_role, "users.manage", "Staff & HR"),
    "leave": (leave_by_status, "hr.manage", "Staff & HR"),
    "payroll": (payroll_by_month, "payroll.manage", "Staff & HR"),
    "operations": (operations, "reports.view", "Operations"),
    "bus_trips": (bus_trips, "transport.manage", "Transport"),
    "bus_routes": (bus_routes, "transport.manage", "Transport"),
    "bus_absence": (bus_absence, "transport.manage", "Transport"),
    "staff_punctuality": (staff_punctuality, "clocking.view", "Gate clocking"),
    "staff_lates": (staff_lates, "clocking.view", "Gate clocking"),
    "staff_arrival_weekday": (staff_arrival_weekday, "clocking.view", "Gate clocking"),
    "gate_arrivals": (gate_arrivals, "clocking.view", "Gate clocking"),
    "late_students_class": (late_students_by_class, "clocking.view", "Gate clocking"),
}

# Short names for menus (the dataset title carries the detail).
LABELS = {
    "students": "Students by class", "admissions": "New admissions", "student_status": "Student status",
    "attendance": "Attendance by class", "attendance_trend": "Attendance trend",
    "attendance_weekday": "Attendance by weekday", "absence": "Chronic absence",
    "results": "Class averages", "subjects": "Subject performance", "score_distribution": "Score distribution",
    "grades": "Grade distribution", "income_expenses": "Income vs expenses", "finance_growth": "Collections growth",
    "collection_rate": "Collection rate", "fees": "Fees by class", "fee_status": "Who has paid",
    "payment_methods": "Payment methods", "expense_categories": "Expenses by category", "debtors": "Debtors",
    "collections": "Collections by month", "store": "Store sales", "store_products": "Top products",
    "staff_roles": "Staff by role", "leave": "Leave requests", "payroll": "Payroll by month",
    "operations": "Operations", "bus_trips": "Bus trips", "bus_routes": "Bus trips by route",
    "bus_absence": "Bus absences", "staff_punctuality": "Staff punctuality", "staff_lates": "Lates by staff",
    "staff_arrival_weekday": "Staff arrival by weekday", "gate_arrivals": "Student gate arrivals",
    "late_students_class": "Late students by class",
}

_MODULE = {"Fees": "finance", "Campus Store": "campus_store", "Transport": "transport", "Gate clocking": "clocking"}


def label(key):
    return LABELS.get(key) or DATASETS[key][0].__name__.replace("_", " ").capitalize()


def allowed(m):
    from apps.billing.services import entitled
    ent = {}
    out = []
    for k, (_, perm, group) in DATASETS.items():
        if not m.has_perm(perm):
            continue
        mod = _MODULE.get(group, "reports")
        if mod not in ent:
            ent[mod] = entitled(m.school, mod)
        if ent[mod]:
            out.append(k)
    return out


def _run(m, key, period=None):
    fn = DATASETS[key][0]
    if period in PERIODS and "period" in inspect.signature(fn).parameters:
        return fn(m, period=period)
    return fn(m)


def supports_period(key):
    return "period" in inspect.signature(DATASETS[key][0]).parameters


def get(m, key, period=None):
    if key not in allowed(m):
        return None
    return _run(m, key, period)


# ================================================================ KPIs and insights
def _finance_ok(m, keys=None):
    return "fees" in (keys if keys is not None else allowed(m))


def _month_collections(m):
    """(this month so far, last month, month before) in kobo, plus the two month dates."""
    from apps.finance.models import Payment
    today = timezone.localdate()
    this = _first(today)
    start = _add_months(this, -2)
    got = _monthly(Payment.objects.filter(school=m.school, status=Payment.CONFIRMED), "created_at", "amount_kobo",
                   start, today)
    last, before = _add_months(this, -1), start
    return got.get(_mkey(this), 0), got.get(_mkey(last), 0), got.get(_mkey(before), 0), last, before


def _change(cur, prev):
    if not prev:
        return None
    return round(100 * (cur - prev) / prev)


def kpis(m, keys=None):
    """Headline tiles: [{label, value, sub, title, trend: 'up'|'down'|None, change, tone, spark, key}]
    the member may see."""
    keys = set(keys if keys is not None else allowed(m))
    tiles = []
    term = current_term(m.school)
    if "students" in keys:
        from apps.students.models import Student
        g = dict(Student.objects.filter(school=m.school, status=Student.ACTIVE).values_list("gender")
                 .annotate(n=Count("id")))
        total = sum(g.values())
        tiles.append({"label": "Active students", "value": f"{total:,}",
                      "sub": f"{g.get('male', 0):,} boys · {g.get('female', 0):,} girls", "key": "students"})
    if "attendance" in keys:
        days = _daily_attendance(m, term)
        t, a = sum(d[1] for d in days), sum(d[2] for d in days)
        weekly = defaultdict(lambda: [0, 0])
        for d, tt, aa in days:
            wk = d - datetime.timedelta(days=d.weekday())
            weekly[wk][0] += tt
            weekly[wk][1] += aa
        spark = [_att_rate(*v) for _, v in sorted(weekly.items())]
        tiles.append({"label": "Attendance this term", "value": f"{_att_rate(t, a)}%" if t else "—",
                      "sub": f"{t:,} register marks" if t else "No registers taken yet", "key": "attendance_trend",
                      "spark": charts.sparkline(spark, kind="pct", title="Weekly attendance rate")
                      if len(spark) > 1 else ""})
    if "fees" in keys:
        from apps.finance.services import summary
        s = summary(m.school, term)
        this, last, before, last_d, before_d = _month_collections(m)
        ch = _change(last, before)
        from apps.finance.models import Payment
        start = _add_months(_first(timezone.localdate()), -5)
        monthly = _monthly(Payment.objects.filter(school=m.school, status=Payment.CONFIRMED), "created_at",
                           "amount_kobo", start, timezone.localdate())
        spark = [_naira(monthly.get(_mkey(mo), 0)) for mo in _months(start, timezone.localdate())]
        sub = f"of {charts.fmt(_naira(s['billed']), 'money')} billed"
        if s["rate"] is not None:
            sub += f" · {s['rate']}%"
        trend = change = None
        if ch is not None:
            trend = "up" if ch >= 0 else "down"
            change = f"{last_d.strftime('%b')} collections {'up' if ch >= 0 else 'down'} {abs(ch)}% on " \
                     f"{before_d.strftime('%b')}"
        tiles += [
            {"label": "Fees collected this term", "value": charts.fmt(_naira(s["collected"]), "money"),
             "title": charts.fmt(_naira(s["collected"]), "money", False), "sub": sub, "trend": trend,
             "change": change,
             "key": "collection_rate",
             "spark": charts.sparkline(spark, kind="money", title="Fee collections, last 6 months")},
            {"label": "Outstanding fees", "value": charts.fmt(_naira(s["outstanding"]), "money"),
             "title": charts.fmt(_naira(s["outstanding"]), "money", False),
             "sub": f"{s['unpaid']:,} unpaid invoice{'s' if s['unpaid'] != 1 else ''}", "key": "debtors"},
            {"label": "Expenses this term", "value": charts.fmt(_naira(s["expenses"]), "money"),
             "title": charts.fmt(_naira(s["expenses"]), "money", False), "sub": "Recorded expenses",
             "key": "expense_categories"},
            {"label": "Net this term", "value": charts.fmt(_naira(s["net"]), "money"),
             "title": charts.fmt(_naira(s["net"]), "money", False), "sub": "Fees collected − expenses",
             "tone": "bad" if s["net"] < 0 else "ok" if s["net"] > 0 else None, "key": "income_expenses"},
        ]
    return tiles


def _finance_insights(m):
    from apps.finance.services import summary
    out = []
    this, last, before, last_d, before_d = _month_collections(m)
    if last or before:
        ch = _change(last, before)
        s = f"Fee collections in {last_d.strftime('%B')} were {charts.fmt(_naira(last), 'money')}"
        if ch is None:
            s += f", with nothing recorded in {before_d.strftime('%B')}."
        elif ch == 0:
            s += f", the same as {before_d.strftime('%B')}."
        else:
            s += f", {'up' if ch > 0 else 'down'} {abs(ch)}% on {before_d.strftime('%B')}."
        out.append(s)
    if this:
        out.append(f"{charts.fmt(_naira(this), 'money')} in fees recorded so far this month.")
    term = current_term(m.school)
    if term:
        s = summary(m.school, term)
        if s["billed"]:
            out.append(f"This term {charts.fmt(_naira(s['collected']), 'money')} of "
                       f"{charts.fmt(_naira(s['billed']), 'money')} billed has been collected ({s['rate']}%); "
                       f"{charts.fmt(_naira(s['outstanding']), 'money')} is outstanding.")
        if s["collected"] or s["expenses"]:
            if s["net"] < 0:
                out.append(f"Expenses exceed fee income this term by {charts.fmt(_naira(-s['net']), 'money')}.")
            else:
                out.append(f"Net position this term: {charts.fmt(_naira(s['net']), 'money')} "
                           f"(fees collected minus expenses).")
    fees = fees_by_class(m)["rows"]
    if len(fees) >= 2:
        low = min(fees, key=lambda r: r[5])
        high = max(fees, key=lambda r: r[5])
        if low[5] != high[5]:
            out.append(f"{low[0]} has the lowest fee collection ({low[5]}%); {high[0]} the highest ({high[5]}%).")
    status = fee_status_by_class(m)["rows"]
    unpaid = sum(r[4] for r in status)
    billed = sum(r[1] for r in status)
    if billed and unpaid:
        out.append(f"{unpaid:,} of {billed:,} students billed this term have not paid anything yet.")
    exp = expenses_by_category(m, "term")["rows"]
    if exp:
        out.append(f"The biggest expense this term is {exp[0][0].lower()} "
                   f"({charts.fmt(exp[0][2], 'money')}, {exp[0][3]}% of spending).")
    return out


def _attendance_insights(m):
    out = []
    term = current_term(m.school)
    days = _daily_attendance(m, term)
    if not days:
        return out
    today = timezone.localdate()
    wk = today - datetime.timedelta(days=today.weekday())
    prev = wk - datetime.timedelta(days=7)
    cur = [(t, a) for d, t, a in days if d >= wk]
    last = [(t, a) for d, t, a in days if prev <= d < wk]
    if cur:
        r = _att_rate(sum(x[0] for x in cur), sum(x[1] for x in cur))
        s = f"Attendance this week is {r}%"
        if last:
            p = _att_rate(sum(x[0] for x in last), sum(x[1] for x in last))
            s += ", the same as last week." if r == p else \
                f", {'up' if r > p else 'down'} {abs(r - p)} point{'s' if abs(r - p) != 1 else ''} on last week."
        else:
            s += "."
        out.append(s)
    elif last:
        out.append(f"Attendance last week was "
                   f"{_att_rate(sum(x[0] for x in last), sum(x[1] for x in last))}%.")
    t, a = sum(d[1] for d in days), sum(d[2] for d in days)
    out.append(f"Attendance this term so far is {_att_rate(t, a)}%.")
    rows = attendance_by_class(m)["rows"]
    if len(rows) >= 2:
        low = min(rows, key=lambda r: r[3])
        out.append(f"{low[0]} has the lowest attendance this term ({low[3]}%).")
    flagged = len(chronic_absence(m)["rows"])
    if flagged:
        out.append(f"{flagged} student{'s are' if flagged != 1 else ' is'} below 80% attendance this term.")
    return out


def _results_insights(m):
    out = []
    term = current_term(m.school)
    scores = _published_scores(m.school, term)
    if not scores:
        return out
    pcts = [p for _, _, _, p, _ in scores]
    passed = sum(1 for p in pcts if p >= 50)
    out.append(f"{_pct(passed, len(pcts))}% of published subject scores this term are passes (50% or more).")
    subj = subject_performance(m)["rows"]
    if len(subj) >= 2:
        out.append(f"{subj[-1][0]} has the lowest average ({subj[-1][2]:g}%); "
                   f"{subj[0][0]} the highest ({subj[0][2]:g}%).")
    elif subj:
        out.append(f"{subj[0][0]} average this term: {subj[0][2]:g}%.")
    classes = [r for r in results_by_class(m)["rows"] if r[2] != "—"]
    if len(classes) >= 2:
        best = max(classes, key=lambda r: r[2])
        out.append(f"{best[0]} has the best class average ({best[2]:g}%).")
    return out


def _student_insights(m):
    from apps.students.models import Student
    out = []
    total = Student.objects.filter(school=m.school, status=Student.ACTIVE).count()
    if total:
        rows = students_by_class(m)["rows"][:-1]
        biggest = max(rows, key=lambda r: r[3]) if rows else None
        s = f"{total:,} active students"
        if biggest and biggest[3]:
            s += f"; the largest class is {biggest[0]} ({biggest[3]})."
        else:
            s += "."
        out.append(s)
    adm = admissions_by_month(m)["rows"]
    if adm and adm[-1][1]:
        out.append(f"{adm[-1][1]} new student{'s' if adm[-1][1] != 1 else ''} admitted this month.")
    return out


def _store_insights(m):
    from apps.store.models import Sale
    out = []
    today = timezone.localdate()
    this, last = _first(today), _add_months(_first(today), -1)
    got = _monthly(Sale.objects.filter(school=m.school, status=Sale.PAID), "created_at", "total_kobo", last, today)
    cur, prev = got.get(_mkey(this), 0), got.get(_mkey(last), 0)
    if cur or prev:
        out.append(f"Campus Store sales this month: {charts.fmt(_naira(cur), 'money')} "
                   f"({last.strftime('%B')}: {charts.fmt(_naira(prev), 'money')}).")
    top = store_top_products(m)["rows"]
    if top:
        out.append(f"Best-selling product over the last 12 months: {top[0][0]} ({charts.fmt(top[0][2], 'money')}).")
    return out


def insights_by_area(m):
    """{area: [findings]} for the areas this member may see (fees, attendance, results, students, store, buses,
    gate clocking)."""
    keys = set(allowed(m))
    sections = [("fees", _finance_insights), ("attendance", _attendance_insights), ("results", _results_insights),
                ("students", _student_insights), ("store", _store_insights), ("bus_trips", _transport_insights),
                ("staff_punctuality", _clocking_insights)]
    out = {}
    for key, fn in sections:
        if key not in keys:
            continue
        try:
            lines = fn(m)
        except Exception:  # an insight must never break a page
            log.exception("insight %s failed", key)
            continue
        if lines:
            out[key] = lines
    return out


def insights(m):
    """Plain-English findings from the data this member is allowed to see. Never raises; no data → fewer lines."""
    return [line for lines in insights_by_area(m).values() for line in lines]


def top_insights(m, limit=4):
    """A short, balanced list: the lead finding from each area first, then the next ones."""
    areas = list(insights_by_area(m).values())
    out = []
    depth = 0
    while len(out) < limit and any(depth < len(a) for a in areas):
        out += [a[depth] for a in areas if depth < len(a)]
        depth += 1
    return out[:limit]


# Charts shown on the Analytics overview, in order, when the member may see them.
OVERVIEW = ["income_expenses", "fees", "fee_status", "finance_growth", "attendance_trend", "attendance",
            "score_distribution", "subjects", "students", "admissions", "store", "store_products",
            "expense_categories", "payment_methods"]
# The dashboard's compact "School at a glance" row.
GLANCE = ["income_expenses", "fee_status", "attendance_trend", "subjects", "students"]
