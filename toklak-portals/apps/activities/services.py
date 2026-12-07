"""Classroom Activity Centre: teachers document class activities with photos and
videos; reviewers approve; only published activities reach families.

Visibility of an activity (and its media):
* reviewers (activities.review): everything in the school;
* the author: their own activities at every stage;
* other teachers of that class: published only;
* verified guardians: published activities of their children's current classes;
* students: published activities of their own current class.
Drafts, pending, rejected and "changes requested" never reach families.
"""
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.academics.access import current_year, teacher_class_ids
from apps.academics.models import Enrollment
from apps.core import audit
from apps.core.files import FileRejected, storage, store_upload
from apps.familylink.access import own_student_record, visible_children
from apps.notifications.services import guardian_users, members_with_perm, notify

from .models import Activity, ActivityEvent, ActivityMedia

MAX_MEDIA = 12


class ActivityError(Exception):
    pass


def _event(a, action, user, note=""):
    ActivityEvent.objects.create(school=a.school, activity=a, action=action, by=user, note=note[:300])


def postable_class_ids(membership):
    if membership.has_perm("activities.review"):
        from apps.academics.models import SchoolClass
        return set(SchoolClass.objects.filter(school=membership.school, is_active=True).values_list("pk", flat=True))
    if membership.has_perm("activities.post"):
        return teacher_class_ids(membership.user, membership.school)
    return set()


def family_class_ids(user, school):
    year = current_year(school)
    if year is None:
        return set()
    students = list(visible_children(user, school))
    own = own_student_record(user, school)
    if own is not None:
        students.append(own)
    return set(Enrollment.objects.filter(student__in=students, academic_year=year, status=Enrollment.ACTIVE)
               .values_list("school_class_id", flat=True))


def can_view(membership, a):
    if a.school_id != membership.school_id:
        return False
    if membership.has_perm("activities.review") or a.author_id == membership.user_id:
        return True
    if a.status != Activity.PUBLISHED:
        return False
    if a.school_class_id in teacher_class_ids(membership.user, membership.school):
        return True
    return a.school_class_id in family_class_ids(membership.user, membership.school)


def can_view_media(membership, stored):
    if membership is None:
        return False
    m = ActivityMedia.objects.filter(file=stored, school=membership.school).select_related("activity").first()
    return m is not None and can_view(membership, m.activity)


def feed(membership, status=None):
    """Activities this person can see, newest first."""
    qs = Activity.objects.filter(school=membership.school).select_related("school_class", "author")
    if membership.has_perm("activities.review"):
        return qs.filter(status=status) if status else qs
    mine = qs.filter(author=membership.user)
    published = qs.filter(status=Activity.PUBLISHED,
                          school_class_id__in=teacher_class_ids(membership.user, membership.school)
                          | family_class_ids(membership.user, membership.school))
    combined = (mine | published).distinct()
    return combined.filter(status=status) if status else combined


def _editable_by(membership, a):
    if a.author_id != membership.user_id:
        raise ActivityError("Only the teacher who created this activity can change it.")
    if not a.is_editable:
        raise ActivityError(f"This activity is {a.get_status_display().lower()} and can't be edited now.")


@transaction.atomic
def create(*, membership, school_class, title, description, activity_date, request=None):
    if school_class.school_id != membership.school_id or school_class.pk not in postable_class_ids(membership):
        raise ActivityError("You can only post activities for classes you teach.")
    if not title.strip():
        raise ActivityError("Give the activity a title.")
    a = Activity.objects.create(school=membership.school, school_class=school_class, author=membership.user,
                                title=title.strip()[:160], description=description.strip(),
                                activity_date=activity_date)
    _event(a, "created", membership.user)
    audit.record("activities.created", request=request, target=a, school=a.school,
                 summary=f"Activity “{a.title}” for {school_class}")
    return a


@transaction.atomic
def update(*, membership, activity, title, description, activity_date, request=None):
    _editable_by(membership, activity)
    activity.title, activity.description, activity.activity_date = title.strip()[:160], description.strip(), activity_date
    activity.save(update_fields=["title", "description", "activity_date", "updated_at"])


@transaction.atomic
def add_media(*, membership, activity, files, caption="", request=None):
    _editable_by(membership, activity)
    if activity.media.count() + len(files) > MAX_MEDIA:
        raise ActivityError(f"An activity can have up to {MAX_MEDIA} photos or videos.")
    added = 0
    for f in files:
        try:
            stored = store_upload(f, school=activity.school, owner=membership.user, purpose="activity",
                                  allowed_kinds=("image", "video"))
        except FileRejected as exc:
            raise ActivityError(str(exc)) from exc
        ActivityMedia.objects.create(school=activity.school, activity=activity, file=stored, caption=caption[:200])
        added += 1
    return added


@transaction.atomic
def remove_media(*, membership, media, request=None):
    _editable_by(membership, media.activity)
    key, stored = media.file.storage_key, media.file
    media.delete()
    stored.delete()
    transaction.on_commit(lambda: storage().delete(key))


@transaction.atomic
def submit(*, membership, activity, request=None):
    _editable_by(membership, activity)
    if not activity.media.exists() and not activity.description.strip():
        raise ActivityError("Add at least one photo or video, or a description, before submitting.")
    activity.status = Activity.SUBMITTED
    activity.save(update_fields=["status", "updated_at"])
    _event(activity, "submitted", membership.user)
    notify([u for u in members_with_perm(activity.school, "activities.review") if u.pk != membership.user_id],
           school=activity.school, category="activities", title=f"Activity to review: {activity.title}",
           body=f"{activity.school_class} · by {membership.user.full_name}",
           url=reverse("activities:detail", args=[activity.pk]), dedupe_key=f"act-sub:{activity.pk}:{int(activity.updated_at.timestamp())}")
    audit.record("activities.submitted", request=request, target=activity, school=activity.school,
                 summary=f"Submitted “{activity.title}” for review")


def _require_reviewer(membership, activity):
    if not membership.has_perm("activities.review") or activity.school_id != membership.school_id:
        raise ActivityError("You can't review activities.")


@transaction.atomic
def review(*, membership, activity, decision, note="", request=None):
    """decision: approve | changes | reject."""
    activity = Activity.objects.select_for_update().get(pk=activity.pk)
    _require_reviewer(membership, activity)
    # An approved (not yet published) activity can still be sent back, e.g. to add photos.
    if not (activity.status == Activity.SUBMITTED or (activity.status == Activity.APPROVED and decision == "changes")):
        raise ActivityError("Only activities waiting for review can be reviewed.")
    status = {"approve": Activity.APPROVED, "changes": Activity.CHANGES, "reject": Activity.REJECTED}.get(decision)
    if status is None:
        raise ActivityError("Unknown decision.")
    if status != Activity.APPROVED and not note.strip():
        raise ActivityError("Tell the teacher why.")
    activity.status, activity.review_note, activity.reviewed_by = status, note.strip()[:300], membership.user
    activity.save(update_fields=["status", "review_note", "reviewed_by", "updated_at"])
    _event(activity, decision, membership.user, note)
    if activity.author:
        label = {"approve": "approved", "changes": "needs changes", "reject": "was rejected"}[decision]
        notify([activity.author], school=activity.school, category="activities",
               title=f"Your activity “{activity.title}” {label}", body=note,
               url=reverse("activities:detail", args=[activity.pk]))
    audit.record(f"activities.{decision}", request=request, target=activity, school=activity.school,
                 summary=f"{decision.capitalize()}: “{activity.title}”" + (f" ({note[:80]})" if note else ""))


@transaction.atomic
def publish(*, membership, activity, request=None):
    activity = Activity.objects.select_for_update().get(pk=activity.pk)
    _require_reviewer(membership, activity)
    if activity.status != Activity.APPROVED:
        raise ActivityError("Only approved activities can be published.")
    activity.status, activity.published_at = Activity.PUBLISHED, timezone.now()
    activity.save(update_fields=["status", "published_at", "updated_at"])
    _event(activity, "published", membership.user)
    year = current_year(activity.school)
    students = [e.student for e in Enrollment.objects.filter(school_class=activity.school_class, academic_year=year,
                                                              status=Enrollment.ACTIVE).select_related("student")] \
        if year else []
    notify(guardian_users(students), school=activity.school, category="activities",
           title=f"New from {activity.school_class.name}: {activity.title}",
           body=activity.description[:200], url=reverse("activities:detail", args=[activity.pk]),
           dedupe_key=f"act-pub:{activity.pk}")
    audit.record("activities.published", request=request, target=activity, school=activity.school,
                 summary=f"Published “{activity.title}” to {activity.school_class} families")


@transaction.atomic
def unpublish(*, membership, activity, note, request=None):
    activity = Activity.objects.select_for_update().get(pk=activity.pk)
    _require_reviewer(membership, activity)
    if activity.status != Activity.PUBLISHED:
        raise ActivityError("This activity isn't published.")
    if not note.strip():
        raise ActivityError("Say why it's being taken down.")
    activity.status, activity.review_note = Activity.CHANGES, note.strip()[:300]
    activity.save(update_fields=["status", "review_note", "updated_at"])
    _event(activity, "unpublished", membership.user, note)
    audit.record("activities.unpublished", request=request, target=activity, school=activity.school,
                 summary=f"Took down “{activity.title}”: {note[:80]}")


