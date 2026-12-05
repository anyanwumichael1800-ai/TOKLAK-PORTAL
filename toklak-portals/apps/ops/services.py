"""Business rules for the operations modules. Views call these; each one checks
the school and the relevant permission again (defence in depth) and audits."""
import datetime
import inspect

from django.conf import settings
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.notifications.services import guardian_users, notify


class OpsError(Exception):
    pass


def _today():
    return timezone.localdate()


def _same_school(m, obj):
    if obj.school_id != m.school_id:
        raise OpsError("Unknown record.")


def _need(m, perm):
    if not m.has_perm(perm):
        raise OpsError("You don't have permission to do that.")


# ---------------------------------------------------------------- Library

def new_loan(m, loan):
    from .models import Book, Loan
    if bool(loan.student_id) == bool(loan.borrower_id):
        raise OpsError("Choose either a student or a staff borrower.")
    book = Book.objects.select_for_update().get(pk=loan.book_id, school=m.school)
    if Loan.objects.filter(book=book, returned_on__isnull=True).count() >= book.copies:
        raise OpsError(f"No copies of “{book.title}” are on the shelf.")
    loan.borrowed_on = _today()
    loan.due_on = loan.due_on or _today() + datetime.timedelta(days=14)
    if loan.due_on < loan.borrowed_on:
        raise OpsError("The due date can't be in the past.")
    loan.issued_by = m.user
    return loan


def return_book(m, loan, note=""):
    _need(m, "library.manage")
    if loan.returned_on:
        raise OpsError("Already returned.")
    loan.returned_on = _today()
    late = (loan.returned_on - loan.due_on).days
    rate = int(getattr(settings, "LIBRARY_FINE_PER_DAY_KOBO", 5000))
    loan.fine_kobo = max(late, 0) * rate
    loan.save(update_fields=["returned_on", "fine_kobo", "updated_at"])
    return f"Returned{f' {late} day(s) late; fine ₦{loan.fine_kobo / 100:,.0f}' if late > 0 else ''}."


def fine_paid(m, loan, note=""):
    _need(m, "library.manage")
    loan.fine_paid = True
    loan.save(update_fields=["fine_paid", "updated_at"])
    return "Fine marked as paid."


# ---------------------------------------------------------------- Transport

def new_rider(m, a):
    from .models import TransportAssignment
    r = a.route
    if r.vehicle and TransportAssignment.objects.filter(route=r, active=True).count() >= r.vehicle.capacity:
        raise OpsError(f"{r.vehicle} is full ({r.vehicle.capacity} seats).")
    if TransportAssignment.objects.filter(student=a.student, active=True).exists():
        raise OpsError(f"{a.student.full_name} is already on a route. End that first.")
    return a


def end_rider(m, a, note=""):
    _need(m, "transport.manage")
    a.active = False
    a.save(update_fields=["active", "updated_at"])
    return "Assignment ended."


# ---------------------------------------------------------------- Boarding

def new_bed(m, b):
    from .models import BedAssignment, Room
    room = Room.objects.select_for_update().get(pk=b.room_id, school=m.school)
    if room.house.gender in ("male", "female") and b.student.gender and b.student.gender != room.house.gender:
        raise OpsError(f"{room.house} is a {room.house.get_gender_display().lower()} house.")
    if BedAssignment.objects.filter(room=room, ended_on__isnull=True).count() >= room.beds:
        raise OpsError(f"{room} is full.")
    if BedAssignment.objects.filter(student=b.student, ended_on__isnull=True).exists():
        raise OpsError(f"{b.student.full_name} already has a bed. Check them out first.")
    b.started_on = _today()
    return b


def end_bed(m, b, note=""):
    _need(m, "boarding.manage")
    b.ended_on = _today()
    b.save(update_fields=["ended_on", "updated_at"])
    return "Checked out."


# ---------------------------------------------------------------- Health

def new_visit(m, v):
    v.visited_at = timezone.now()
    return v


def after_visit(m, v):
    if v.sent_home:
        notify(guardian_users([v.student]), school=m.school, category="account",
               title=f"{v.student.first_name} was sent home from the school clinic",
               body="Please contact the school for details.", url=reverse("dashboard:home"),
               dedupe_key=f"clinic:{v.pk}")


def upsert_health_profile(m, p):
    from .models import HealthProfile
    existing = HealthProfile.objects.filter(school=m.school, student=p.student).first()
    if existing:
        p.pk, p.created_at = existing.pk, existing.created_at
        p._state.adding = False
    return p


# ---------------------------------------------------------------- HR

def new_leave(m, r):
    if r.end_date < r.start_date:
        raise OpsError("Leave can't end before it starts.")
    if (r.end_date - r.start_date).days > 180:
        raise OpsError("That's longer than 6 months; please speak to HR directly.")
    return r


def decide_leave(m, r, note="", action=""):
    _need(m, "hr.manage")
    if r.user_id == m.user_id:
        raise OpsError("You can't decide your own leave request.")
    if r.status != "pending":
        raise OpsError("Already decided.")
    if action == "reject" and not note.strip():
        raise OpsError("Give a reason for declining.")
    r.status = "approved" if action == "approve" else "rejected"
    r.decided_by, r.note = m.user, note.strip()[:300]
    r.save(update_fields=["status", "decided_by", "note", "updated_at"])
    notify([r.user], school=m.school, category="account", title=f"Leave request {r.status}",
           body=f"{r.get_kind_display()} leave {r.start_date:%d %b}–{r.end_date:%d %b}. {r.note}".strip(),
           url=reverse("ops:section", args=["hr", "leave"]), dedupe_key=f"leave:{r.pk}:{r.status}")
    return f"Leave {r.status}."


def cancel_leave(m, r, note=""):
    if r.user_id != m.user_id or r.status != "pending":
        raise OpsError("Only your own pending requests can be withdrawn.")
    r.status = "cancelled"
    r.save(update_fields=["status", "updated_at"])
    return "Withdrawn."


# ---------------------------------------------------------------- Procurement

def decide_purchase(m, p, note="", action=""):
    _need(m, "procurement.manage")
    if p.requested_by_id == m.user_id:
        raise OpsError("You can't approve or decline your own request.")
    if p.status != "submitted":
        raise OpsError("Already decided.")
    if action == "reject" and not note.strip():
        raise OpsError("Give a reason for declining.")
    p.status = "approved" if action == "approve" else "rejected"
    p.decided_by, p.note = m.user, note.strip()[:300]
    p.save(update_fields=["status", "decided_by", "note", "updated_at"])
    if p.requested_by:
        notify([p.requested_by], school=m.school, category="account", title=f"Purchase request {p.status}: {p.title}",
               body=p.note, url=reverse("ops:section", args=["procurement", "requests"]),
               dedupe_key=f"pr:{p.pk}:{p.status}")
    return f"Request {p.status}."


def advance_purchase(m, p, note="", action=""):
    _need(m, "procurement.manage")
    nxt = {"approved": "ordered", "ordered": "received"}
    if nxt.get(p.status) != action:
        raise OpsError("That step isn't available now.")
    p.status = action
    p.save(update_fields=["status", "updated_at"])
    return f"Marked {action}."


# ---------------------------------------------------------------- Facilities

def ticket_status(m, t, note="", action=""):
    _need(m, "facilities.manage")
    if action == "start" and t.status == "open":
        t.status = "in_progress"
    elif action == "done" and t.status != "done":
        if not note.strip():
            raise OpsError("Say what was done.")
        t.status, t.resolved_at, t.note = "done", timezone.now(), note.strip()[:300]
    else:
        raise OpsError("That step isn't available now.")
    t.save(update_fields=["status", "resolved_at", "note", "updated_at"])
    if t.status == "done" and t.reported_by:
        notify([t.reported_by], school=m.school, category="account", title=f"Fixed: {t.title}", body=t.note,
               url=reverse("ops:section", args=["facilities", "tickets"]), dedupe_key=f"mt:{t.pk}:done")
    return "Updated."


# ---------------------------------------------------------------- Security

def new_visitor(m, v):
    v.checked_in_at = timezone.now()
    return v


def visitor_out(m, v, note=""):
    _need(m, "security.manage")
    v.checked_out_at = timezone.now()
    v.save(update_fields=["checked_out_at", "updated_at"])
    return f"{v.name} checked out."


# ---------------------------------------------------------------- Clubs

def new_club_member(m, cm):
    from .models import ClubMembership
    if ClubMembership.objects.filter(club=cm.club, student=cm.student).exists():
        raise OpsError(f"{cm.student.full_name} is already in {cm.club}.")
    return cm


def remove_member(m, cm, note=""):
    _need(m, "clubs.manage")
    cm.delete()
    return "Removed."


# ---------------------------------------------------------------- Certificates

def new_certificate(m, c):
    if c.issued_on and c.issued_on > _today():
        raise OpsError("The issue date can't be in the future.")
    return c


def revoke_certificate(m, c, note=""):
    _need(m, "certificates.manage")
    if not note.strip():
        raise OpsError("Give a reason for revoking.")
    c.revoked_at, c.revoke_reason = timezone.now(), note.strip()[:200]
    c.save(update_fields=["revoked_at", "revoke_reason", "updated_at"])
    return "Certificate revoked. The verification page now shows it as revoked."


# ---------------------------------------------------------------- Complaints

def complaint_review(m, c, note=""):
    _need(m, "complaints.manage")
    c.status, c.handled_by = "in_review", m.user
    c.save(update_fields=["status", "handled_by", "updated_at"])
    return "Marked as under review."


def complaint_resolve(m, c, note=""):
    _need(m, "complaints.manage")
    if not note.strip():
        raise OpsError("Write a response for the person who raised it.")
    c.status, c.response, c.handled_by, c.resolved_at = "resolved", note.strip()[:2000], m.user, timezone.now()
    c.save(update_fields=["status", "response", "handled_by", "resolved_at", "updated_at"])
    if c.filed_by:
        notify([c.filed_by], school=m.school, category="account", title=f"Response to: {c.subject}",
               body=c.response[:300], url=reverse("ops:section", args=["complaints", "complaints"]),
               dedupe_key=f"cmp:{c.pk}:resolved")
    return "Resolved; they've been notified."


def complaint_close(m, c, note=""):
    if c.filed_by_id != m.user_id and not m.has_perm("complaints.manage"):
        raise OpsError("You can't close this.")
    c.status = "closed"
    c.save(update_fields=["status", "updated_at"])
    return "Closed."


AFTER_CREATE = {"ClinicVisit": after_visit}


@transaction.atomic
def create(m, section, obj, module, request=None):
    obj.school = m.school
    if section.owner_field:
        setattr(obj, section.owner_field, m.user)
    if section.on_create:
        obj = section.on_create(m, obj)
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError as exc:
        raise OpsError("That clashes with an existing record (e.g. already assigned).") from exc
    if obj.__class__.__name__ in AFTER_CREATE:
        AFTER_CREATE[obj.__class__.__name__](m, obj)
    audit.record(f"ops.{module}.{section.key}_created", request=request, school=m.school, target=obj,
                 summary=f"{section.title}: added {str(obj)[:80]}")
    return obj


@transaction.atomic
def run_action(m, section, action, obj, note, module, request=None):
    obj = type(obj).objects.select_for_update().get(pk=obj.pk)
    _same_school(m, obj)
    if not action.when(obj):
        raise OpsError("That isn't available for this record now.")
    if action.who == "owner":
        if not section.owner_field or getattr(obj, f"{section.owner_field}_id") != m.user_id:
            if not m.has_perm(f"{module}.manage"):
                raise OpsError("Only the person who created this can do that.")
    else:
        _need(m, f"{module}.manage")
    if action.note and action.danger and not note.strip():
        raise OpsError(f"{action.note} is required.")
    kwargs = {"note": note}
    if "action" in inspect.signature(action.fn).parameters:
        kwargs["action"] = action.name
    msg = action.fn(m, obj, **kwargs)
    audit.record(f"ops.{module}.{section.key}.{action.name}", request=request, school=m.school, target=obj,
                 summary=f"{section.title}: {action.label} — {str(obj)[:80]}{f' ({note[:60]})' if note else ''}")
    return msg
