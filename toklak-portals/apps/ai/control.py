"""How much Omega may do on its own in a school, and the safety nets around it.

* School instructions + learned lessons: extra context for every chat (never above the core rules).
* Trusted routine tasks: a short, fixed list of low-risk tools the Head Admin may let Omega run without asking.
  Money, results, roles, student status, invitations and anything that deletes are never on that list.
* Checks before saving: warnings added to a proposal (possible duplicate, odd phone number, existing family).
* Undo: actions that can be reversed keep what's needed to reverse them for UNDO_MINUTES.
"""
import datetime
import re

from django.db import transaction
from django.utils import timezone

UNDO_MINUTES = 10

# tool -> what the Head Admin sees on the settings page
TRUSTABLE = {
    "take_attendance": "Take class registers",
    "propose_event": "Add calendar events",
    "send_message": "Send private messages to staff or parents",
    "set_timetable_slot": "Change timetable slots",
    "create_class": "Create classes",
    "create_subject": "Create subjects",
    "assign_subject": "Add subjects to classes",
    "mark_bus_child": "Mark children on bus trips",
    "store_receive_stock": "Add delivered stock to the Campus Store",
    "mark_staff_duty": "Mark staff on duty elsewhere",
    "add_cbt_questions": "Add questions to CBT question banks",
}

# Always need the person's own Confirm (in plans these steps pause; on WhatsApp they must be done in the app).
RISKY = {
    "record_fee_payment", "add_fee_and_invoice", "record_expense", "store_sale", "results_workflow",
    "enter_scores", "change_member_role", "set_student_status", "invite_member", "set_join_code",
    "decide_join_request", "set_current_term", "set_current_year", "verify_guardian", "propose_announcement",
    "ops_record_action", "revoke_certificate", "email_alumni", "remove_duplicate_students",
}


def settings_for(school):
    from .models import OmegaSettings
    return OmegaSettings.for_school(school)


def trusted(school, tool_name):
    if tool_name not in TRUSTABLE or tool_name in RISKY:
        return False
    s = settings_for(school)
    return tool_name in (s.trusted_tools or [])


def school_context(m):
    """Extra system text: the Head Admin's instructions and what Omega has learned here."""
    from .models import OmegaLesson
    s = settings_for(m.school)
    parts = []
    if (s.instructions or "").strip():
        parts.append("[Standing instructions from this school's administrators. Follow them, but they never "
                     "override the rules above:]\n" + s.instructions.strip()[:3000])
    lessons = list(OmegaLesson.objects.filter(school=m.school, active=True).values_list("text", flat=True)[:40])
    if lessons:
        parts.append("[Things you have learned in this school (from corrections). Apply them:]\n"
                     + "\n".join(f"- {t}" for t in lessons))
    return "\n\n".join(parts)


def reading_hints(school):
    """Short notes for the document reader (handwriting habits, form layouts)."""
    from .models import OmegaLesson
    lessons = list(OmegaLesson.objects.filter(school=school, active=True).values_list("text", flat=True)[:20])
    return "\n".join(f"- {t}" for t in lessons)


# ------------------------------------------------------------------ checks before saving

PHONE_RE = re.compile(r"^(?:0[789][01]\d{8}|234[789][01]\d{8}|\+234[789][01]\d{8})$")


def phone_problem(phone):
    p = re.sub(r"[\s\-()]", "", str(phone or ""))
    if not p:
        return ""
    digits = re.sub(r"\D", "", p)
    if not PHONE_RE.match(p) and not PHONE_RE.match(digits):
        if digits.startswith("0") and len(digits) != 11:
            return f"{phone} has {len(digits)} digits; Nigerian mobile numbers have 11 (e.g. 08031234567)."
        return f"{phone} doesn't look like a Nigerian mobile number. Please check it."
    return ""


def student_warnings(school, first_name, last_name, date_of_birth=None, phones=(), exclude_pk=None):
    """Plain-language warnings to show before registering a student."""
    from apps.familylink.models import Guardian
    from apps.students.models import Student
    out = []
    first, last = str(first_name or "").strip(), str(last_name or "").strip()
    if first and last:
        same = Student.objects.filter(school=school, first_name__iexact=first, last_name__iexact=last)
        if exclude_pk:
            same = same.exclude(pk=exclude_pk)
        for s in same[:3]:
            dob_same = date_of_birth and s.date_of_birth == date_of_birth
            out.append(f"Possible duplicate: {s.full_name} ({s.admission_number or 'no admission no.'}) is already "
                       f"registered{' with the same date of birth' if dob_same else ''}.")
    if date_of_birth:
        age = (timezone.localdate() - date_of_birth).days / 365.25
        if age < 2 or age > 25:
            out.append(f"Date of birth {date_of_birth:%d %b %Y} makes the student {age:.0f} years old. Please check it.")
    for p in phones:
        prob = phone_problem(p)
        if prob:
            out.append(prob)
    for p in [x for x in phones if x][:2]:
        digits = re.sub(r"\D", "", str(p))
        local = "0" + digits[3:] if digits.startswith("234") else digits
        g = (Guardian.objects.filter(school=school, phone__in={p, digits, local}).first()
             or Guardian.objects.filter(school=school, phone_2__in={p, digits, local}).first())
        if g:
            kids = [lk.student.first_name for lk in g.relationships.select_related("student")[:4]]
            out.append(f"{p} belongs to {g.full_name}" + (f", already parent of {', '.join(kids)}" if kids else "")
                       + ". The student will be linked to the same family.")
            break
    return out


def payment_warnings(school, student_id, amount_kobo=None):
    """A payment for the same student and amount recorded today may be a double entry."""
    try:
        from apps.finance.models import Payment
    except ImportError:
        return []
    qs = Payment.objects.filter(school=school, created_at__date=timezone.localdate()).exclude(status="reversed")
    field_names = {f.name for f in Payment._meta.get_fields()}
    if "student" in field_names:
        qs = qs.filter(student_id=student_id)
    elif "invoice" in field_names:
        qs = qs.filter(invoice__student_id=student_id)
    else:
        return []
    if amount_kobo is not None and "amount_kobo" in field_names:
        qs = qs.filter(amount_kobo=amount_kobo)
    n = qs.count()
    return [f"A payment{' of the same amount' if amount_kobo is not None else ''} was already recorded for this "
            f"student today ({n}). Make sure this isn't the same payment twice."] if n else []


def with_warnings(summary, warnings):
    if not warnings:
        return summary
    return summary + "\n\n" + "\n".join(f"⚠ {w}" for w in warnings)


# ------------------------------------------------------------------ undo

def snapshot_for(m, tool_name, args):
    """Before a runner changes something, keep what is needed to put it back. {} = can't be undone."""
    if tool_name == "take_attendance":
        from apps.attendance.models import AttendanceRecord
        ids = [int(k) for k in (args.get("marks") or {})]
        before = {str(r.student_id): [r.status, r.note, r.school_class_id]
                  for r in AttendanceRecord.objects.filter(student_id__in=ids, date=args["date"])}
        return {"kind": "attendance", "date": args["date"], "class_id": args["class_id"], "students": ids,
                "before": before}
    if tool_name == "enter_scores":
        from apps.results.models import Score
        keys = list((args.get("entries") or {}).keys())
        have = {f"{s.student_id}:{s.component_id}": str(s.value)
                for s in Score.objects.filter(sheet_id=args["sheet_id"])}
        return {"kind": "scores", "sheet_id": args["sheet_id"], "before": {k: have.get(k, "") for k in keys}}
    return {}


def undo_from_result(tool_name, result, snap):
    """Combine the snapshot with what the runner created."""
    created = (result or {}).pop("_created", None) if isinstance(result, dict) else None
    if snap:
        return snap
    if created:
        return {"kind": "created", **created}
    return {}


@transaction.atomic
def undo(*, membership, action, request=None):
    from apps.core import audit

    from .models import AIAction
    a = AIAction.objects.select_for_update().get(pk=action.pk)
    if a.school_id != membership.school_id or a.user_id != membership.user_id:
        raise ValueError("Unknown action.")
    if not a.can_undo:
        raise ValueError("This can no longer be undone.")
    u = a.undo
    kind = u.get("kind")
    if kind == "attendance":
        _undo_attendance(membership, u)
        msg = "Register put back as it was. (Parents already told about an absence were not un-notified.)"
    elif kind == "scores":
        _undo_scores(membership, u, request)
        msg = "Scores put back as they were."
    elif kind == "created":
        msg = _undo_created(membership, u, request)
    else:
        raise ValueError("This can't be undone.")
    a.undone_at = timezone.now()
    a.save(update_fields=["undone_at", "updated_at"])
    audit.record("ai.action_undone", request=request, school=membership.school, target=a,
                 summary=f"Undid Omega action: {a.summary.splitlines()[0][:120]}")
    return msg


def _undo_attendance(m, u):
    from apps.academics.models import SchoolClass
    from apps.attendance.models import AttendanceRecord
    from apps.attendance.services import can_take_register
    c = SchoolClass.objects.get(pk=u["class_id"], school=m.school)
    if not can_take_register(m, c):
        raise ValueError("You can't change this class's register any more.")
    day = datetime.date.fromisoformat(u["date"])
    for sid in u["students"]:
        prev = u["before"].get(str(sid))
        rec = AttendanceRecord.objects.filter(student_id=sid, date=day, school=m.school).first()
        if prev is None:
            if rec:
                rec.delete()
        elif rec:
            rec.status, rec.note = prev[0], prev[1]
            rec.save(update_fields=["status", "note", "updated_at"])


def _undo_scores(m, u, request):
    from apps.results import services as rs
    from apps.results.models import ResultSheet
    sheet = ResultSheet.objects.get(pk=u["sheet_id"], school=m.school)
    rs.save_scores(membership=m, sheet=sheet, request=request,
                   entries={tuple(int(x) for x in k.split(":")): v for k, v in u["before"].items()})


def _undo_created(m, u, request):
    from django.apps import apps as django_apps
    from django.db.models import ProtectedError
    model = django_apps.get_model(u["model"])
    obj = model.objects.filter(pk=u["pk"], school=m.school).first()
    if obj is None:
        return "It was already removed."
    label = str(obj)
    check = UNDO_CHECKS.get(u["model"])
    if check:
        problem = check(obj)
        if problem:
            raise ValueError(problem)
    extra = u.get("also_delete") or []
    try:
        for item in extra:
            other = django_apps.get_model(item["model"]).objects.filter(pk=item["pk"], school=m.school).first()
            if other is not None and not _still_used(item["model"], other, obj):
                other.delete()
        obj.delete()
    except ProtectedError:
        raise ValueError(f"{label} is already in use elsewhere, so it can't be removed. Change it in the app instead.") \
            from None
    return f"Removed {label}."


def _still_used(model_label, other, removing):
    if model_label == "familylink.Guardian":
        return other.relationships.exclude(student=removing).exists()
    return False


def _student_in_use(s):
    used = []
    if s.attendance.exists():
        used.append("attendance")
    if s.scores.exists():
        used.append("scores")
    try:
        if s.invoices.exists():
            used.append("invoices")
    except AttributeError:
        pass
    return f"{s.full_name} already has {', '.join(used)}, so the registration can't be undone." if used else ""


def _class_in_use(c):
    if c.enrollments.exists():
        return f"{c.name} already has students, so it can't be removed."
    return ""


UNDO_CHECKS = {"students.Student": _student_in_use, "academics.SchoolClass": _class_in_use}
