"""Clearing a school's data: 'Start over' (keep the account) and 'Close school account' (delete everything).

Safety: Head Admin only, two-step sign-in on, a full export downloaded in the last 24 hours, the school's name typed
to confirm, then a 10-minute waiting period during which any admin (or the platform owner) can cancel. Everything is
audited. Omega cannot start it."""
import datetime
import logging

from django.apps import apps
from django.db import transaction
from django.db.models.deletion import ProtectedError, RestrictedError
from django.urls import reverse
from django.utils import timezone

log = logging.getLogger(__name__)
WAIT_MINUTES = 10  # the school asked for a short wait; anyone with admin rights can still cancel

# Kept by "Start over": the school itself, its people with staff roles, settings, plan, audit trail.
KEEP = {
    "tenants.school", "accounts.role", "accounts.membership", "accounts.staffjoincode",
    "billing.schoolsubscription", "billing.schooladdon", "core.auditlog", "core.storedfile",
    "ai.omegasettings", "ai.omegalesson", "ai.onboardingstate", "ai.aiusage", "ai.voiceusage",
    "attendance.attendancesettings", "clocking.clockingsettings", "clocking.gate", "connect.connectsettings",
    "finance.financesettings", "notifications.messagetemplate", "notifications.schoolchannelrule",
    "staff.payrollsettings", "staff.staffprofile", "records.department", "records.staffdocument",
    "store.storesettings", "results.gradingscheme", "results.gradeband", "growth.demologin",
    "growth.referralreward", "help.supportticket", "accounts.dataerasure",
}
# StoredFile purposes cleared by "Start over" (students' and lessons' files); logos and staff files stay.
CLEARED_FILE_PURPOSES = {"student_photo", "student_doc", "batch_form", "homework", "material", "message",
                         "payment_proof", "pickup", "activity", "ai_upload"}
NON_STAFF_ROLES = {"parent", "student"}


class ErasureError(Exception):
    pass


def _school_models():
    from apps.tenants.models import School
    out = []
    for m in apps.get_models():
        for f in m._meta.concrete_fields:
            if getattr(f, "related_model", None) is School and f.name == "school":
                out.append(m)
                break
    return out


def _label(m):
    return f"{m._meta.app_label}.{m._meta.model_name}"


def exported_recently(school, user):
    from apps.core.models import AuditLog
    since = timezone.now() - datetime.timedelta(hours=24)
    return AuditLog.objects.filter(school=school, actor=user, action="settings.data_exported",
                                   created_at__gte=since).exists()


def pending_for(school):
    from .models import DataErasure
    return DataErasure.objects.filter(school=school, cancelled_at__isnull=True, done_at__isnull=True).first()


def run_if_due(school):
    """Run this school's erasure if its wait is over, so it never depends on the scheduled job alone (the next
    admin visit does it). Returns "closed" when the school account itself was closed, "cleared" after Start over,
    or ""."""
    from .models import DataErasure
    e = pending_for(school)
    if e is None or e.run_after > timezone.now():
        return ""
    kind = e.kind
    run(e)
    if not DataErasure.objects.filter(pk=e.pk, done_at__isnull=False).exists():
        return ""
    return "closed" if kind == DataErasure.CLOSE else "cleared"


def request(*, membership, kind, typed_name, request=None):
    from apps.core import audit
    from apps.notifications.services import notify

    from .models import DataErasure, Membership
    school, user = membership.school, membership.user
    if not membership.is_head:
        raise ErasureError("Only the Head Admin can do this.")
    if not user.has_2fa:
        raise ErasureError("Turn on two-step sign-in first.")
    if kind not in (DataErasure.START_OVER, DataErasure.CLOSE):
        raise ErasureError("Choose what to do.")
    if not exported_recently(school, user):
        raise ErasureError("First download the full export (Download ZIP above), so you keep a copy. Then come back.")
    if " ".join(str(typed_name or "").split()).lower() != " ".join(school.name.split()).lower():
        raise ErasureError(f"To confirm, type the school's name exactly: {school.name}")
    if pending_for(school):
        raise ErasureError("This is already scheduled. Cancel it first to change it.")
    e = DataErasure.objects.create(school=school, school_name=school.name, kind=kind, keep_staff=True,
                                   requested_by=user, run_after=timezone.now() + datetime.timedelta(minutes=WAIT_MINUTES))
    what = "clear all school data (Start over)" if kind == DataErasure.START_OVER else "close and DELETE the school account"
    audit.record(f"school.erasure_requested", request=request, school=school, target=school,
                 summary=f"{user.email} asked to {what}; runs after {e.run_after:%d %b %Y %H:%M}")
    admins = [mm.user for mm in Membership.objects.filter(school=school, status=Membership.ACTIVE)
              .select_related("user", "role") if mm.is_head or mm.has_perm("school.settings")]
    notify(admins, school=school, category="account",
           title=f"{school.name} is scheduled to {what}",
           body=f"{user.full_name or user.email} asked for this. It will happen after {timezone.localtime(e.run_after):%d %b %Y %H:%M}. "
                "If this is a mistake, open Settings → Data and press Cancel.",
           url=reverse("accounts:data_management"), dedupe_key=f"erasure:{e.pk}", email=True)
    return e


def cancel(*, erasure, user, membership=None, request=None):
    from apps.core import audit
    if not erasure.pending:
        raise ErasureError("This is no longer waiting.")
    allowed = getattr(user, "is_platform_admin", False) or (
        membership is not None and membership.school_id == erasure.school_id
        and (membership.is_head or membership.has_perm("school.settings")))
    if not allowed:
        raise ErasureError("Only the school's admins or the platform owner can cancel this.")
    erasure.cancelled_at, erasure.cancelled_by = timezone.now(), user
    erasure.save(update_fields=["cancelled_at", "cancelled_by"])
    audit.record("school.erasure_cancelled", request=request, school=erasure.school, target=erasure.school,
                 summary=f"{user.email} cancelled: {erasure.get_kind_display()}")


def _delete_until_empty(querysets, school_id):
    """Delete several querysets that may PROTECT each other: keep passing until all are empty."""
    for _ in range(40):
        left = False
        for qs in querysets:
            if not qs.exists():
                continue
            try:
                with transaction.atomic():
                    qs.delete()
            except (ProtectedError, RestrictedError) as exc:
                left = True
                blockers = list(exc.protected_objects if isinstance(exc, ProtectedError) else exc.restricted_objects)
                for obj in blockers:
                    if getattr(obj, "school_id", school_id) not in (school_id, None):
                        raise ErasureError("A record from another school is linked here; stopping.") from exc
                    if _label(type(obj)) in KEEP:
                        continue
                    try:
                        with transaction.atomic():
                            obj.delete()
                    except (ProtectedError, RestrictedError):
                        pass
        if not left and not any(qs.exists() for qs in querysets):
            return
    raise ErasureError("Some records couldn't be removed; nothing more was changed. Please try again.")


@transaction.atomic
def start_over(school):
    from apps.core.models import StoredFile

    from .models import Membership
    targets = [m.objects.filter(school=school) for m in _school_models() if _label(m) not in KEEP]
    targets.append(Membership.objects.filter(school=school, role__key__in=NON_STAFF_ROLES))
    targets.append(Membership.objects.filter(school=school).exclude(status=Membership.ACTIVE).exclude(is_head=True))
    _delete_until_empty(targets, school.pk)
    StoredFile.objects.filter(school=school, purpose__in=CLEARED_FILE_PURPOSES).delete()
    if hasattr(school, "setup_dismissed_at"):
        school.setup_dismissed_at = None  # show the "Get your school ready" checklist again
        school.save(update_fields=["setup_dismissed_at", "updated_at"])
    return "All school data cleared. The school, its staff, settings and plan were kept."


def close_school(school):
    from apps.growth.demo import _delete_school_rows
    _delete_school_rows(school)
    return "School account and all its data deleted."


def run(erasure):
    from apps.core import audit
    from apps.notifications.services import notify

    from .models import DataErasure, Membership
    school = erasure.school
    if school is None or not erasure.pending:
        return
    head = Membership.objects.filter(school=school, is_head=True).select_related("user").first()
    head_user = head.user if head else erasure.requested_by
    try:
        if erasure.kind == DataErasure.START_OVER:
            msg = start_over(school)
            erasure.done_at, erasure.result = timezone.now(), msg
            erasure.save(update_fields=["done_at", "result"])
            audit.record("school.data_cleared", school=school, target=school, summary=msg)
            if head_user:
                notify([head_user], school=school, category="account", title="Your school data was cleared",
                       body=msg + " You can set the school up again with Omega → Set up my school.",
                       url=reverse("ai:school_setup"), dedupe_key=f"erasure-done:{erasure.pk}", email=True)
        else:
            name = school.name
            audit.record("school.closed", school=None, target=None, summary=f"School '{name}' closed and deleted at "
                                                                             "its Head Admin's request")
            msg = close_school(school)
            DataErasure.objects.filter(pk=erasure.pk).update(done_at=timezone.now(), result=msg)
            if head_user and head_user.email:
                from apps.core.email import send_email
                send_email(head_user.email, f"{name} has been closed on TOKLAK PORTALS",
                           f"As requested, {name} and all its data have been deleted from TOKLAK PORTALS.\n\n"
                           "Thank you for using TOKLAK. You can register a school again at any time.")
    except Exception as exc:  # noqa: BLE001 - keep the request; report to the owner console
        log.exception("erasure %s failed", erasure.pk)
        DataErasure.objects.filter(pk=erasure.pk).update(result=f"Failed: {exc}"[:500])


def run_due(now=None):
    from .models import DataErasure
    now = now or timezone.now()
    n = 0
    for e in DataErasure.objects.filter(cancelled_at__isnull=True, done_at__isnull=True, run_after__lte=now,
                                        school__isnull=False):
        run(e)
        n += 1
    return n
