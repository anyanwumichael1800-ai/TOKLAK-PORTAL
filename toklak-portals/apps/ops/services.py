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


# ================================================================ 0.12: completing the operations modules

def _set(obj, **fields):
    for k, v in fields.items():
        setattr(obj, k, v)
    obj.save(update_fields=list(fields) + ["updated_at"])


# ---------------------------------------------------------------- Library
def new_reservation(m, r):
    from .models import Reservation
    if r.book.available > 0:
        raise OpsError(f"“{r.book.title}” is on the shelf now; lend it instead of reserving it.")
    if Reservation.objects.filter(book=r.book, student=r.student, status__in=["waiting", "ready"]).exists():
        raise OpsError("This student already has this book reserved.")
    return r


def reservation_ready(m, r, note=""):
    _need(m, "library.manage")
    if r.book.available <= 0:
        raise OpsError("No copy is back yet.")
    _set(r, status="ready")
    if r.student_id and r.student.user_id:
        notify([r.student.user], school=m.school, category="account", title=f"“{r.book.title}” is ready to collect",
               body="Collect it from the library within 3 days.", url=reverse("dashboard:home"),
               dedupe_key=f"resv:{r.pk}:ready")
    return f"Marked ready; {r.student.first_name if r.student_id else 'the borrower'} has been told."


def reservation_status(m, r, note="", action=""):
    _need(m, "library.manage")
    _set(r, status={"collected": "collected", "cancel": "cancelled"}[action])
    return "Reservation updated."


def new_card(m, c):
    if bool(c.student_id) == bool(c.staff_id):
        raise OpsError("Choose either a student or a staff member.")
    from .models import LibraryCard
    dup = LibraryCard.objects.filter(school=m.school, active=True)
    dup = dup.filter(student=c.student) if c.student_id else dup.filter(staff=c.staff)
    if dup.exists():
        raise OpsError("This person already has an active library card.")
    return c


def card_toggle(m, c, note=""):
    _need(m, "library.manage")
    _set(c, active=not c.active)
    return "Card " + ("re-activated." if c.active else "stopped.")


# ---------------------------------------------------------------- Transport & boarding fees → invoices
def _bill(m, *, fee, students, label):
    """Add the fee as a line on each student's current-term invoice (once per term)."""
    from apps.academics.access import current_term
    from apps.finance import services as fin
    from apps.finance.models import Invoice
    if not m.has_perm("finance.manage"):
        raise OpsError("Billing needs Finance permission as well. Ask the bursar to press this.")
    term = current_term(m.school)
    if term is None:
        raise OpsError("Set the current term first.")
    if fee.last_billed_term_id == term.pk:
        raise OpsError(f"Already billed for {term.name}.")
    billed, missing = 0, []
    for s in students:
        inv = Invoice.objects.filter(student=s, term=term).exclude(status=Invoice.VOID).first()
        if inv is None:
            missing.append(s.first_name)
            continue
        try:
            fin.add_line(membership=m, invoice=inv, kind="adjustment", description=label, amount_kobo=fee.amount_kobo)
        except fin.FinanceError as exc:
            missing.append(f"{s.first_name} ({exc})")
            continue
        billed += 1
    fee.last_billed_term = term
    fee.save(update_fields=["last_billed_term", "updated_at"])
    msg = f"Added to {billed} invoice(s) for {term.name}."
    if missing:
        msg += f" No invoice yet for: {', '.join(missing[:8])}{'…' if len(missing) > 8 else ''} (generate invoices first)."
    return msg


def bill_transport(m, fee, note=""):
    _need(m, "transport.manage")
    from .models import TransportAssignment
    riders = [a.student for a in TransportAssignment.objects.filter(route=fee.route, active=True)
              .select_related("student")]
    return _bill(m, fee=fee, students=riders, label=f"School bus: {fee.route.name}")


def bill_boarding(m, fee, note=""):
    _need(m, "boarding.manage")
    from .models import BedAssignment
    boarders = [b.student for b in BedAssignment.objects.filter(room__house=fee.house, ended_on__isnull=True)
                .select_related("student")]
    return _bill(m, fee=fee, students=boarders, label=f"Boarding: {fee.house.name}")


# ---------------------------------------------------------------- Boarding
def new_exeat(m, e):
    if e.returning_on < e.leaving_on:
        raise OpsError("The return date is before the leaving date.")
    return e


def exeat_step(m, e, note="", action=""):
    _need(m, "boarding.manage")
    now = timezone.now()
    s = e.student
    if action == "approve":
        _set(e, status="approved")
        msg = "Exeat approved."
    elif action == "reject":
        _set(e, status="rejected")
        msg = "Exeat declined."
    elif action == "out":
        _set(e, status="out", left_at=now)
        notify(guardian_users([s]), school=m.school, category="gate", title=f"{s.first_name} has left the boarding house",
               body=f"Exeat until {e.returning_on:%a %d %b}." + (f" Collected by {e.collected_by}." if e.collected_by else ""),
               url=reverse("dashboard:home"), dedupe_key=f"exeat:{e.pk}:out")
        msg = f"{s.first_name} checked out."
    else:
        _set(e, status="returned", returned_at=now)
        notify(guardian_users([s]), school=m.school, category="gate", title=f"{s.first_name} is back in the boarding house",
               body="", url=reverse("dashboard:home"), dedupe_key=f"exeat:{e.pk}:in")
        msg = f"{s.first_name} checked back in."
    return msg


def new_boarding_visit(m, v):
    v.arrived_at = timezone.now()
    return v


def boarding_visit_out(m, v, note=""):
    _need(m, "boarding.manage")
    _set(v, left_at=timezone.now())
    return f"{v.visitor_name} signed out."


def close_welfare(m, w, note=""):
    _need(m, "boarding.manage")
    if note:
        w.action = (w.action + "\n" if w.action else "") + note[:280]
    _set(w, closed_at=timezone.now(), action=w.action)
    return "Closed."


# ---------------------------------------------------------------- Facilities
def preventive_done(m, t, note=""):
    _need(m, "facilities.manage")
    today = _today()
    _set(t, last_done=today, next_due=today + datetime.timedelta(days=t.every_days))
    return f"Done. Next due {t.next_due:%d %b %Y}."


def inspection_resolved(m, i, note=""):
    _need(m, "facilities.manage")
    if note:
        i.findings = (i.findings + "\n" if i.findings else "") + "Resolved: " + note[:300]
    _set(i, resolved_at=timezone.now(), findings=i.findings)
    return "Marked resolved."


def new_inspection(m, i):
    if i.rating == "unsafe":
        from apps.accounts.models import Membership
        heads = [x.user for x in Membership.objects.filter(school=m.school, is_head=True, status="active")]
        i._notify_heads = heads
    return i


def after_inspection(m, i):
    for u in getattr(i, "_notify_heads", []):
        notify([u], school=m.school, category="account", title=f"Unsafe: {i.area}",
               body=i.findings[:200], url=reverse("ops:section", args=["facilities", "inspections"]),
               dedupe_key=f"insp:{i.pk}")


# ---------------------------------------------------------------- Health
def new_medication(m, d):
    d.given_at = timezone.now()
    return d


def welfare_case_step(m, c, note="", action=""):
    _need(m, "health.manage")
    if note:
        c.plan = (c.plan + "\n" if c.plan else "") + f"{_today():%d %b}: {note[:300]}"
    _set(c, status={"monitor": "monitoring", "close": "closed", "reopen": "open"}[action], plan=c.plan)
    return "Updated."


# ---------------------------------------------------------------- Security
def new_incident(m, i):
    if not i.occurred_at:
        i.occurred_at = timezone.now()
    return i


def close_incident(m, i, note=""):
    _need(m, "security.manage")
    if note:
        i.action_taken = (i.action_taken + "\n" if i.action_taken else "") + note[:500]
    _set(i, status="closed", action_taken=i.action_taken)
    return "Incident closed."


def drill_done(m, p, note=""):
    _need(m, "security.manage")
    _set(p, last_drill_on=_today())
    return "Drill recorded for today."


# ---------------------------------------------------------------- HR
def close_opening(m, o, note=""):
    _need(m, "hr.manage")
    _set(o, status="closed")
    return "Vacancy closed."


def applicant_stage(m, a, note="", action=""):
    _need(m, "hr.manage")
    order = ["applied", "shortlisted", "interview", "offered", "hired"]
    if action == "reject":
        stage = "rejected"
    else:
        stage = order[min(order.index(a.stage) + 1, len(order) - 1)] if a.stage in order else a.stage
    if note:
        a.notes = (a.notes + " · " if a.notes else "") + note[:150]
    _set(a, stage=stage, notes=a.notes[:300])
    return f"{a.name}: {a.get_stage_display()}."


def new_review(m, r):
    if not 1 <= r.rating <= 5:
        raise OpsError("The rating must be 1 to 5.")
    if r.staff_id == m.user_id:
        raise OpsError("You can't review yourself.")
    return r


def after_review(m, r):
    notify([r.staff], school=m.school, category="account", title=f"Your performance review for {r.period} is ready",
           body="Open HR to read it.", url=reverse("ops:section", args=["hr", "reviews"]), dedupe_key=f"review:{r.pk}")


# ---------------------------------------------------------------- Complaints
def complaint_assign_me(m, c, note=""):
    _need(m, "complaints.manage")
    _set(c, assigned_to=m.user)
    return "Assigned to you."


def complaint_escalate(m, c, note=""):
    _need(m, "complaints.manage")
    from apps.accounts.models import Membership
    _set(c, escalated_at=timezone.now())
    heads = [x.user for x in Membership.objects.filter(school=m.school, is_head=True, status="active")]
    notify(heads, school=m.school, category="account", title=f"Complaint escalated: {c.subject}",
           body=note[:200], url=reverse("ops:section", args=["complaints", "complaints"]),
           dedupe_key=f"complaint:{c.pk}:esc")
    return "Escalated to the Head Admin."


AFTER_CREATE.update({"Inspection": after_inspection, "PerformanceReview": after_review})


def budget_committed(b):
    from django.db.models import Sum
    return b.requests.filter(status__in=["approved", "ordered", "received"]).aggregate(t=Sum("estimated_kobo"))["t"] or 0
