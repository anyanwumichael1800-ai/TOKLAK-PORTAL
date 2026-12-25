"""Omega tools for Certificates & Alumni: issue (one student or a whole class), list, revoke, alumni records,
email alumni. Every change waits for the person's Confirm."""
import datetime

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .actions import find_class, find_student, go, proposal
from .tools import ToolError, tool

KIND_WORDS = {
    "testimonial": "testimonial", "testimony": "testimonial", "character": "testimonial", "conduct": "testimonial",
    "completion": "completion", "graduation": "completion", "leaving": "completion", "school leaving": "completion",
    "award": "award", "prize": "award", "merit": "award", "best": "award",
    "transfer": "transfer", "participation": "participation", "attendance": "participation",
}
DEFAULT_TITLES = {"testimonial": "Testimonial", "completion": "Certificate of Completion", "award": "Award",
                  "transfer": "Transfer Certificate", "participation": "Certificate of Participation"}


def _kind(word):
    w = str(word or "").strip().lower()
    if w in KIND_WORDS.values():
        return w
    for k, v in KIND_WORDS.items():
        if k in w:
            return v
    raise ToolError("Certificate type must be one of: testimonial, completion, award, transfer, participation.")


def _day(v):
    if not v:
        return timezone.localdate()
    try:
        d = datetime.date.fromisoformat(str(v)[:10])
    except ValueError:
        raise ToolError("Use a date like 2026-12-24.") from None
    if d > timezone.localdate():
        raise ToolError("The issue date can't be in the future.")
    return d


@tool("issue_certificate", "Issue a certificate (testimonial, completion/school-leaving, award/prize, transfer, "
      "participation) to one student, or to every active student in a class (class_name). Each gets a code that "
      "anyone can verify, and a printable page. Use this for 'generate a testimonial for …'.",
      {"student": {"type": "string", "description": "name or admission number"},
       "class_name": {"type": "string", "description": "instead of student: everyone in this class"},
       "kind": {"type": "string", "description": "testimonial, completion, award, transfer or participation"},
       "title": {"type": "string", "description": "e.g. 'Testimonial', 'Best Student in Mathematics 2026'"},
       "issued_on": {"type": "string", "description": "YYYY-MM-DD (default today)"}},
      perm="certificates.manage", module="certificates", action=True, required=("kind",))
def issue_certificate(m, kind, student="", class_name="", title="", issued_on=""):
    k = _kind(kind)
    day = _day(issued_on)
    title = (str(title or "").strip() or DEFAULT_TITLES[k])[:160]
    if student:
        students = [find_student(m, student)]
    elif class_name:
        from apps.academics.access import current_year
        cls = find_class(m, class_name)
        year = current_year(m.school)
        students = [e.student for e in cls.enrollments.filter(academic_year=year, status="active")
                    .select_related("student").order_by("student__last_name")]
        if not students:
            raise ToolError(f"{cls.name} has no active students.")
        if len(students) > 200:
            raise ToolError("That's more than 200 students; do it class by class.")
    else:
        raise ToolError("Say which student (or which class).")
    names = ", ".join(s.full_name for s in students[:5]) + (f" and {len(students) - 5} more" if len(students) > 5
                                                             else "")
    return {"args": {"student_ids": [s.pk for s in students], "kind": k, "title": title, "issued_on": day.isoformat()},
            "summary": f"Issue “{title}” ({dict(_kinds())[k]}, dated {day:%-d %b %Y}) to {names}. Each gets a "
                       f"verification code and a printable certificate.", "steps": []}


def _kinds():
    from apps.ops.models import Certificate
    return Certificate.KINDS


@transaction.atomic
def run_issue_certificate(m, args, request=None):
    from apps.core import audit
    from apps.ops.models import Certificate
    from apps.students.models import Student
    made = []
    for s in Student.objects.filter(pk__in=args["student_ids"], school=m.school):
        c = Certificate.objects.create(school=m.school, student=s, kind=args["kind"], title=args["title"],
                                       issued_on=datetime.date.fromisoformat(args["issued_on"]), issued_by=m.user)
        audit.record("ops.certificate_issued", request=request, school=m.school, target=c,
                     summary=f"Issued {c.get_kind_display()} '{c.title}' to {s.full_name} (code {c.code})")
        made.append(c)
    if len(made) == 1:
        c = made[0]
        return {"message": f"Certificate issued to {c.student.full_name}. Code {c.code}. Opening it for printing.",
                "url": reverse("ops:certificate_print", args=[c.pk]),
                "_created": {"model": "ops.Certificate", "pk": c.pk}}
    return {"message": f"{len(made)} certificates issued. Print them from Certificates & Alumni.",
            "url": reverse("ops:section", args=["certificates", "certificates"])}


@tool("list_certificates", "List certificates issued (optionally for one student), with codes, status and print links.",
      {"student": {"type": "string"}}, perm="certificates.manage", module="certificates")
def list_certificates(m, student=""):
    from apps.ops.models import Certificate
    qs = Certificate.objects.filter(school=m.school).select_related("student")
    if student:
        qs = qs.filter(student=find_student(m, student))
    return {"certificates": [{"student": c.student.full_name, "type": c.get_kind_display(), "title": c.title,
                              "issued": c.issued_on.isoformat(), "code": c.code,
                              "status": "revoked" if c.revoked_at else "valid",
                              "print": reverse("ops:certificate_print", args=[c.pk])} for c in qs[:50]]}


@tool("revoke_certificate", "Revoke a certificate by its code (it then shows as revoked when checked).",
      {"code": {"type": "string"}, "reason": {"type": "string"}},
      perm="certificates.manage", module="certificates", action=True, required=("code", "reason"))
def revoke_certificate(m, code, reason):
    from apps.ops.models import Certificate
    c = Certificate.objects.filter(school=m.school, code__iexact=str(code).strip()).select_related("student").first()
    if c is None:
        raise ToolError("No certificate with that code.")
    if c.revoked_at:
        raise ToolError("That certificate is already revoked.")
    if not str(reason).strip():
        raise ToolError("Give a reason.")
    return {"args": {"pk": c.pk, "reason": str(reason).strip()[:200]},
            "summary": f"Revoke “{c.title}” of {c.student.full_name} (code {c.code}). Reason: {reason}", "steps": []}


def run_revoke_certificate(m, args, request=None):
    from apps.core import audit
    from apps.ops import services as S
    from apps.ops.models import Certificate
    c = Certificate.objects.get(pk=args["pk"], school=m.school)
    msg = S.revoke_certificate(m, c, args["reason"])
    audit.record("ops.certificate_revoked", request=request, school=m.school, target=c, summary=f"Revoked {c.code}")
    return {"message": msg}


@tool("add_alumnus", "Add a graduated student to the alumni directory (class year, contact details if they agree).",
      {"student": {"type": "string"}, "graduation_year": {"type": "integer"}, "email": {"type": "string"},
       "phone": {"type": "string"}, "now_doing": {"type": "string"}, "may_contact": {"type": "boolean"}},
      perm="certificates.manage", module="certificates", action=True, required=("student", "graduation_year"))
def add_alumnus(m, student, graduation_year, email="", phone="", now_doing="", may_contact=False):
    from apps.ops.models import AlumniProfile
    s = find_student(m, student)
    if AlumniProfile.objects.filter(student=s).exists():
        raise ToolError(f"{s.full_name} is already in the alumni directory.")
    y = int(graduation_year)
    if not 1950 <= y <= timezone.localdate().year + 1:
        raise ToolError("Use a year like 2026.")
    args = {"student_id": s.pk, "graduation_year": y, "email": str(email)[:254], "phone": str(phone)[:20],
            "now_doing": str(now_doing)[:160], "may_contact": bool(may_contact)}
    return {"args": args, "summary": f"Add {s.full_name} to the alumni directory, class of {y}"
                                     + (" (agrees to be contacted)" if may_contact else "") + ".", "steps": []}


def run_add_alumnus(m, args, request=None):
    from apps.ops.models import AlumniProfile
    from apps.students.models import Student
    s = Student.objects.get(pk=args["student_id"], school=m.school)
    a = AlumniProfile.objects.create(school=m.school, student=s, **{k: v for k, v in args.items() if k != "student_id"})
    return {"message": f"{s.full_name} added to the alumni directory.",
            "url": reverse("ops:section", args=["certificates", "alumni"]),
            "_created": {"model": "ops.AlumniProfile", "pk": a.pk}}


@tool("email_alumni", "Email the alumni who agreed to be contacted (optionally one class year).",
      {"subject": {"type": "string"}, "body": {"type": "string"}, "year": {"type": "integer"}},
      perm="certificates.manage", module="certificates", action=True, required=("subject", "body"))
def email_alumni(m, subject, body, year=None):
    from apps.ops.models import AlumniProfile
    qs = AlumniProfile.objects.filter(school=m.school, may_contact=True).exclude(email="")
    if year:
        qs = qs.filter(graduation_year=int(year))
    n = qs.count()
    if not n:
        raise ToolError("No alumni have agreed to be contacted" + (f" from {year}" if year else "") + ".")
    return {"args": {"subject": str(subject)[:150], "body": str(body)[:5000], "year": int(year) if year else None},
            "summary": f"Email {n} alumni{f' (class of {year})' if year else ''}: “{subject}”\n\n{str(body)[:400]}",
            "steps": []}


def run_email_alumni(m, args, request=None):
    from apps.core import audit
    from apps.core.email import send_email
    from apps.core.integrations import is_configured
    from apps.ops.models import AlumniProfile
    if not is_configured("resend"):
        raise ToolError("Email isn't set up yet (Resend key missing), so nothing was sent.")
    qs = AlumniProfile.objects.filter(school=m.school, may_contact=True).exclude(email="")
    if args.get("year"):
        qs = qs.filter(graduation_year=args["year"])
    sent = sum(1 for a in qs[:500] if send_email(
        a.email, f"{args['subject']} · {m.school.name}",
        f"{args['body']}\n\n— {m.school.name}\n(You get this because you agreed to hear from your old school. "
        f"Reply to ask to be removed.)"))
    audit.record("ops.alumni_emailed", request=request, school=m.school, target=m.school,
                 summary=f"Emailed {sent} alumni: {args['subject'][:80]}")
    return {"message": f"Sent to {sent} alumni."}


@tool("remove_test_students", "When the Head Admin wants to DELETE students added as tests or by mistake: open the "
      "Remove test students page (only students with no attendance, scores, fees or other records can be removed; "
      "the Head Admin ticks them and types the number to confirm there). Real students who leave are marked "
      "withdrawn/transferred with set_student_status instead.",
      {"added": {"type": "string", "enum": ["today", "7days", "30days", "all"],
                 "description": "which students to list: added today, in the last 7 or 30 days, or all"}},
      perm="students.manage", module="students")
def remove_test_students(m, added="7days"):
    if not m.is_head:
        raise ToolError("Only the Head Admin can remove test students.")
    url = reverse("students:remove_test") + f"?since={added if added in ('today', '7days', '30days', 'all') else '7days'}"
    return {"_navigate": url, "opened": "Remove test students",
            "note": "Tell the user: tick the test students (only ones without records can be removed), type the "
                    "number to confirm, and press Remove. Nothing is removed until they do."}


@tool("remove_duplicate_students", "When students were registered twice (same name appears more than once), or "
      "the user asks to remove/clean up duplicates: prepare the removal for the Head Admin's Confirm. The first "
      "record of each student is kept, with anything missing (middle name, birthday, address, parent, forms) moved "
      "across; copies that already have their own records are left alone.", {},
      perm="students.manage", module="students", action=True)
def remove_duplicate_students(m):
    from apps.students import cleanup
    if not m.is_head:
        raise ToolError("Only the Head Admin can remove duplicate students.")
    groups = cleanup.duplicate_groups(m.school)
    ids, lines, blocked = [], [], []
    for g in groups:
        for c in g["copies"]:
            s = c["student"]
            if c["history"]:
                blocked.append(f"{s.full_name} ({s.admission_number}) has {', '.join(c['history'][:2])}")
            elif c["middle_differs"]:
                blocked.append(f"{s.full_name} ({s.admission_number}): middle names differ, so it may be another "
                               f"child. Check it on the Duplicate students page")
            else:
                ids.append(s.pk)
                lines.append(f"{s.full_name}: keep {g['keep'].admission_number}, remove {s.admission_number}")
    if not ids:
        raise ToolError("No duplicates that can be removed: each student appears once." if not blocked else
                        "No duplicates that can be removed here. Left alone: " + "; ".join(blocked[:5]) +
                        ". The Head Admin can check them on Students → Duplicates.")
    summary = (f"Remove {len(ids)} duplicate student record(s), keeping the first record of each: "
               + "; ".join(lines[:15]) + ("…" if len(lines) > 15 else "")
               + ". Missing details and form photos move to the kept record. This can't be undone.")
    if blocked:
        summary += " Not touched: " + "; ".join(blocked[:5]) + "."
    return proposal({"ids": ids}, summary, [go(reverse("students:remove_duplicates"), "Opening duplicate students")])


def run_remove_duplicate_students(m, args, request=None):
    from apps.students import cleanup
    removed, kept = cleanup.remove_duplicates(membership=m, student_ids=args["ids"],
                                              typed_count=str(len(args["ids"])), request=request)
    msg = f"Removed {len(removed)} duplicate(s); the first record of each student was kept."
    if kept:
        msg += " Kept (they have records): " + "; ".join(kept[:5])
    return {"message": msg, "url": reverse("students:list")}


RUNNERS = {"remove_duplicate_students": run_remove_duplicate_students,
           "issue_certificate": run_issue_certificate, "revoke_certificate": run_revoke_certificate,
           "add_alumnus": run_add_alumnus, "email_alumni": run_email_alumni}
