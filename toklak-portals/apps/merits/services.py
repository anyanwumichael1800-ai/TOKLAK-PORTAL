"""Merit and house points.

* Teachers (merits.award) give +1 to +5 points to students in classes they lead or teach;
  demerits (-1 to -5) need merits.manage. A teacher can give one student at most 10 points a day.
* Points count for the student's house at the time of the award (moving house doesn't move old points).
* Awards are never deleted; merits.manage can void one, with an audit entry.
"""
from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone

from apps.academics.access import current_term, current_year, visible_classes
from apps.academics.models import Enrollment
from apps.core import audit
from apps.notifications.services import guardian_users, notify

from .models import House, HouseMember, MeritAward

MAX_AWARD = 5
DAILY_CAP = 10


class MeritError(Exception):
    pass


def period_start(school):
    term = current_term(school)
    if term:
        return timezone.make_aware(timezone.datetime.combine(term.start_date, timezone.datetime.min.time()))
    return timezone.now() - timezone.timedelta(days=90)


def students_in_view(m):
    qs = Enrollment.objects.filter(school=m.school, academic_year=current_year(m.school), status=Enrollment.ACTIVE,
                                   school_class__in=visible_classes(m))
    return qs.select_related("student", "school_class").order_by("school_class__level_order", "student__last_name")


def award(*, membership, students, points, category, note="", request=None):
    try:
        points = int(points)
    except (TypeError, ValueError) as exc:
        raise MeritError("Choose the points.") from exc
    if points == 0 or abs(points) > MAX_AWARD:
        raise MeritError(f"Give between 1 and {MAX_AWARD} points.")
    if points < 0 and not membership.has_perm("merits.manage"):
        raise MeritError("Only staff who manage merits can give demerits.")
    if not membership.has_perm("merits.award"):
        raise MeritError("You can't give merit points.")
    if category not in dict(MeritAward.CATEGORIES):
        raise MeritError("Choose a reason.")
    allowed = set(students_in_view(membership).values_list("student_id", flat=True))
    if not membership.has_perm("merits.manage") and any(s.pk not in allowed for s in students):
        raise MeritError("You can only give points to students in your classes.")
    today = timezone.localdate()
    houses = dict(HouseMember.objects.filter(student__in=students).values_list("student_id", "house_id"))
    made = []
    for s in students:
        if points > 0 and not membership.has_perm("merits.manage"):
            given = MeritAward.objects.filter(student=s, given_by=membership.user, voided_at__isnull=True,
                                              points__gt=0, created_at__date=today).aggregate(t=Sum("points"))["t"] or 0
            if given + points > DAILY_CAP:
                raise MeritError(f"{s.first_name} already has {given} points from you today (limit {DAILY_CAP}).")
        made.append(MeritAward.objects.create(school=membership.school, student=s, house_id=houses.get(s.pk),
                                              points=points, category=category, note=note.strip()[:200],
                                              given_by=membership.user))
    audit.record("merits.awarded", request=request, school=membership.school,
                 summary=f"{points:+d} points ({category}) to {len(made)} student(s)")
    label = dict(MeritAward.CATEGORIES)[category]
    for a in made:
        s = a.student
        title = (f"{s.first_name} earned {points} merit point{'s' if points != 1 else ''}: {label}" if points > 0
                 else f"{s.first_name} received a demerit: {label}")
        if s.user_id:
            notify([s.user], school=a.school, category="activities", title=title.replace(s.first_name, "You", 1),
                   body=a.note, url=reverse("merits:home"), dedupe_key=f"merit:{a.pk}")
        notify(guardian_users([s]), school=a.school, category="activities", title=title, body=a.note,
               url=reverse("merits:home"), dedupe_key=f"merit:{a.pk}:p")
    return made


def void(*, membership, award_obj, request=None):
    if not membership.has_perm("merits.manage"):
        raise MeritError("Only staff who manage merits can cancel points.")
    award_obj.voided_at, award_obj.voided_by = timezone.now(), membership.user
    award_obj.save(update_fields=["voided_at", "voided_by", "updated_at"])
    audit.record("merits.voided", request=request, school=membership.school, target=award_obj.student,
                 summary=f"Cancelled {award_obj.points:+d} points ({award_obj.category})")


def _live(school, since=None):
    qs = MeritAward.objects.filter(school=school, voided_at__isnull=True)
    return qs.filter(created_at__gte=since) if since else qs


def house_table(school, since=None):
    totals = dict(_live(school, since).exclude(house=None).values("house_id").annotate(t=Sum("points"))
                  .values_list("house_id", "t"))
    houses = list(House.objects.filter(school=school).annotate(n=Count("members")))
    for h in houses:
        h.total = totals.get(h.pk, 0) or 0
    houses.sort(key=lambda h: -h.total)
    top = houses[0].total if houses and houses[0].total > 0 else 1
    for h in houses:
        h.bar = max(0, round(100 * h.total / top))
    return houses


def top_students(school, since=None, class_ids=None, limit=10):
    qs = _live(school, since)
    if class_ids is not None:
        year = current_year(school)
        qs = qs.filter(student__enrollments__school_class_id__in=class_ids, student__enrollments__academic_year=year,
                       student__enrollments__status=Enrollment.ACTIVE)
    return list(qs.values("student_id", "student__first_name", "student__last_name")
                .annotate(t=Sum("points")).filter(t__gt=0).order_by("-t")[:limit])


def student_summary(student, since=None):
    qs = MeritAward.objects.filter(student=student, voided_at__isnull=True)
    if since:
        qs = qs.filter(created_at__gte=since)
    agg = qs.aggregate(total=Sum("points"), merits=Sum("points", filter=Q(points__gt=0)),
                       demerits=Sum("points", filter=Q(points__lt=0)))
    return {"total": agg["total"] or 0, "merits": agg["merits"] or 0, "demerits": -(agg["demerits"] or 0),
            "recent": list(qs.select_related("given_by")[:15])}


def assign_houses(*, membership, house, students, request=None):
    if not membership.has_perm("merits.manage"):
        raise MeritError("Only staff who manage merits can change houses.")
    for s in students:
        HouseMember.objects.update_or_create(student=s, defaults={"school": membership.school, "house": house})
    audit.record("merits.house_assigned", request=request, school=membership.school,
                 summary=f"{len(students)} student(s) put in {house.name}")


def share_out(*, membership, request=None):
    """Put every student without a house into houses, evenly, class by class."""
    if not membership.has_perm("merits.manage"):
        raise MeritError("Only staff who manage merits can change houses.")
    houses = list(House.objects.filter(school=membership.school).annotate(n=Count("members")).order_by("n", "name"))
    if not houses:
        raise MeritError("Add houses first.")
    has = set(HouseMember.objects.filter(school=membership.school).values_list("student_id", flat=True))
    counts = {h.pk: h.n for h in houses}
    done = 0
    for e in Enrollment.objects.filter(school=membership.school, academic_year=current_year(membership.school),
                                       status=Enrollment.ACTIVE).order_by("school_class__level_order",
                                                                          "school_class__name", "student__last_name"):
        if e.student_id in has:
            continue
        h = min(houses, key=lambda x: (counts[x.pk], x.name))
        HouseMember.objects.create(school=membership.school, student_id=e.student_id, house=h)
        counts[h.pk] += 1
        has.add(e.student_id)
        done += 1
    audit.record("merits.houses_shared", request=request, school=membership.school,
                 summary=f"Shared {done} student(s) into houses")
    return done
