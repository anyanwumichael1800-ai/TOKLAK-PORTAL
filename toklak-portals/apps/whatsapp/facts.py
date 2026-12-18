"""What a linked parent may be told: only their own children, only where the
school has verified them, and only the aspects (attendance, results, fees) the
school shares on each guardian link. This is the ONLY data Omega sees on WhatsApp."""
from django.utils import timezone

from apps.accounts.models import Membership
from apps.familylink import access as fam


def parent_schools(user):
    """Schools where this user is an active member with a verified guardian record."""
    out = []
    for m in (Membership.objects.filter(user=user, status=Membership.ACTIVE)
              .select_related("school", "role")):
        if fam.visible_links(user, m.school).exists():
            out.append(m)
    return out


def _results(student):
    from apps.results.services import report_card
    from apps.results.views import _terms_with_published
    term = _terms_with_published(student).first()
    if term is None:
        return {"published": False}
    card = report_card(student, term, published_only=True)
    subjects = [{"subject": s["subject"].name, "percent": str(s["percent"]) if s.get("percent") is not None else None,
                 "grade": str(s.get("grade") or "")} for s in card["subjects"]
                if s["sheet"].status == "published"]
    return {"published": True, "term": str(term), "average": str(card["average"]) if card["average"] else None,
            "overall": getattr(card["overall"], "grade", "") or "", "position": card["position"], "class_size": card["class_size"],
            "subjects": subjects}


def _fees(student):
    from apps.finance.models import Invoice
    rows = []
    for inv in Invoice.objects.filter(student=student).exclude(status="void").select_related("term")[:3]:
        rows.append({"term": str(inv.term), "invoice": inv.number, "total_naira": inv.total_kobo / 100,
                     "paid_naira": inv.paid_kobo / 100, "balance_naira": inv.balance_kobo / 100,
                     "due": inv.due_date.isoformat() if inv.due_date else None})
    return rows


def _attendance(student, school):
    from apps.academics.access import current_term
    from apps.attendance.services import student_summary
    term = current_term(school)
    s = student_summary(student, term) if term else student_summary(student)
    recent = [{"date": r.date.isoformat(), "status": r.status}
              for r in student.attendance.all()[:5]]
    out = {"term": str(term) if term else None, "summary": s, "recent": recent}
    from apps.billing.services import entitled
    if entitled(school, "clocking"):
        from apps.clocking.models import StudentGateLog
        g = StudentGateLog.objects.filter(student=student, date=timezone.localdate()).first()
        out["gate_today"] = ({"arrived": timezone.localtime(g.arrived_at).strftime("%H:%M"),
                              "left": timezone.localtime(g.left_at).strftime("%H:%M") if g.left_at else None}
                             if g else "not scanned in yet today")
    return out


def _events(m):
    from apps.events.services import visible_events
    today = timezone.localdate()
    return [{"title": e.title, "starts": e.starts_on.isoformat(),
             "ends": e.ends_on.isoformat() if e.ends_on else None, "category": e.get_category_display()}
            for e in visible_events(m, today, today + timezone.timedelta(days=30))[:8]]


def gather(user):
    """Everything the parent may be told, school by school."""
    schools = []
    for m in parent_schools(user):
        kids = []
        for link in fam.visible_links(user, m.school):
            st = link.student
            child = {"name": st.full_name, "first_name": st.first_name}
            if st.current_class:
                child["class"] = st.current_class
            child["attendance"] = _attendance(st, m.school) if fam.can_view(link, "attendance") else "not shared by the school"
            child["results"] = _results(st) if fam.can_view(link, "results") else "not shared by the school"
            child["fees"] = _fees(st) if fam.can_view(link, "fees") else "not shared by the school"
            kids.append(child)
        schools.append({"school": m.school.name, "phone": getattr(m.school, "phone", "") or "",
                        "children": kids, "events_next_30_days": _events(m), "_membership": m})
    return schools
