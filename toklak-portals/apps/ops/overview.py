"""What needs attention in each operations section (shown on the module's Overview tab)."""
import datetime

from django.db.models import Q
from django.utils import timezone


def _today():
    return timezone.localdate()


def _rules():
    t = _today()
    soon = t + datetime.timedelta(days=30)
    week = t + datetime.timedelta(days=7)
    return {
        "Loan": [("overdue", lambda q: q.filter(returned_on__isnull=True, due_on__lt=t)),
                 ("out on loan", lambda q: q.filter(returned_on__isnull=True))],
        "Reservation": [("waiting", lambda q: q.filter(status="waiting")),
                        ("ready to collect", lambda q: q.filter(status="ready"))],
        "VehicleService": [("due now", lambda q: q.filter(next_due__lte=t))],
        "TransportAssignment": [("riding now", lambda q: q.filter(active=True))],
        "BedAssignment": [("boarders now", lambda q: q.filter(ended_on__isnull=True))],
        "Exeat": [("waiting for approval", lambda q: q.filter(status="requested")),
                  ("out now", lambda q: q.filter(status="out")),
                  ("late back", lambda q: q.filter(status="out", returning_on__lt=t))],
        "BoardingVisit": [("visitors here now", lambda q: q.filter(left_at__isnull=True))],
        "BoardingWelfare": [("open concerns", lambda q: q.filter(closed_at__isnull=True))],
        "ClinicVisit": [("today", lambda q: q.filter(visited_at__date=t))],
        "WelfareCase": [("open", lambda q: q.filter(status="open")),
                        ("monitoring", lambda q: q.filter(status="monitoring"))],
        "SupportPlan": [("due for review", lambda q: q.filter(review_on__lte=t))],
        "LeaveRequest": [("waiting for a decision", lambda q: q.filter(status="pending")),
                         ("on leave today", lambda q: q.filter(status="approved", start_date__lte=t, end_date__gte=t))],
        "JobOpening": [("open", lambda q: q.filter(status="open"))],
        "Applicant": [("in progress", lambda q: q.exclude(stage__in=["hired", "rejected"]))],
        "Contract": [("ending within 30 days", lambda q: q.filter(end_date__gte=t, end_date__lte=soon)),
                     ("ended", lambda q: q.filter(end_date__lt=t))],
        "PurchaseRequest": [("waiting for approval", lambda q: q.filter(status="submitted")),
                            ("ordered, not received", lambda q: q.filter(status="ordered"))],
        "MaintenanceTicket": [("open", lambda q: q.filter(status="open")),
                              ("urgent and not fixed", lambda q: q.filter(priority="urgent").exclude(status="done"))],
        "Asset": [("poor or broken", lambda q: q.filter(condition__in=["poor", "broken"]))],
        "PreventiveTask": [("due now", lambda q: q.filter(next_due__lte=t))],
        "Inspection": [("not resolved", lambda q: q.filter(resolved_at__isnull=True).exclude(rating="good")),
                       ("unsafe", lambda q: q.filter(resolved_at__isnull=True, rating="unsafe"))],
        "Visitor": [("on site now", lambda q: q.filter(checked_out_at__isnull=True))],
        "Incident": [("open", lambda q: q.filter(status="open"))],
        "EmergencyProcedure": [("no drill in 90 days", lambda q: q.filter(
            Q(last_drill_on__isnull=True) | Q(last_drill_on__lt=t - datetime.timedelta(days=90))))],
        "ClubSession": [("in the next 7 days", lambda q: q.filter(date__gte=t, date__lte=week))],
        "Complaint": [("open", lambda q: q.filter(status="open")),
                      ("escalated", lambda q: q.filter(escalated_at__isnull=False).exclude(status__in=["resolved", "closed"]))],
        "Certificate": [("revoked", lambda q: q.filter(revoked_at__isnull=False))],
    }


def attention(model, qs):
    out = []
    for label, fn in _rules().get(model.__name__, []):
        n = fn(qs).count()
        if n:
            out.append({"label": label, "n": n})
    return out
