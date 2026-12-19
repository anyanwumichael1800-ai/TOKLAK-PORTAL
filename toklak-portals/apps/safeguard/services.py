"""Pickup security, consent and data-protection rules.

Who may collect a child at the gate:
* a verified guardian whose link allows pick-up (and is NOT custody-restricted), or
* a person the parent added and the school approved (with photo), or
* whoever holds today's one-time code the parent generated.
Restricted guardians are shown to gate staff as "DO NOT RELEASE".
Every release is logged and the child's guardians are notified.
"""
import json
import secrets

from django.core.cache import cache
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.core import audit
from apps.familylink.models import GuardianRelationship
from apps.notifications.services import guardian_users, notify

from .models import Consent, DataRequest, PickupCode, PickupLog, PickupPerson


class SafeguardError(Exception):
    pass


def is_gate_staff(m):
    return m.has_perm("security.manage") or m.has_perm("familylink.manage")


def parent_links(user, school, student=None):
    from apps.familylink.access import visible_links
    links = visible_links(user, school)
    return links.filter(student=student) if student is not None else links


# ---------------------------------------------------------------- parents

@transaction.atomic
def request_pickup_person(*, user, school, student, full_name, relationship, phone="", photo=None, request=None):
    if not parent_links(user, school, student).exists():
        raise SafeguardError("You can only add pickup people for your own children.")
    if not full_name.strip() or not relationship.strip():
        raise SafeguardError("Give their name and how they're related to your child.")
    stored = None
    if photo:
        from apps.core.files import FileRejected, store_upload
        try:
            from apps.core.photos import _shrink
            stored = store_upload(_shrink(photo, "student_photo"), school=school, owner=user, purpose="pickup",
                                  allowed_kinds=("image",))
        except FileRejected as exc:
            raise SafeguardError(str(exc)) from exc
    p = PickupPerson.objects.create(school=school, student=student, full_name=full_name.strip()[:120],
                                    relationship=relationship.strip()[:60], phone=phone.strip()[:30], photo=stored,
                                    requested_by=user)
    from apps.accounts.models import Membership
    staff = [x.user for x in Membership.objects.filter(school=school, status=Membership.ACTIVE).select_related("user", "role")
             if x.has_perm("familylink.manage")]
    notify(staff, school=school, category="account", title=f"Pickup person to approve for {student.full_name}",
           body=f"{p.full_name} ({p.relationship})", url=reverse("safeguard:approvals"), dedupe_key=f"pp:{p.pk}")
    audit.record("pickup.person_requested", request=request, school=school, target=p,
                 summary=f"{user.email} asked to add {p.full_name} as pickup for {student.full_name}")
    return p


def make_code(*, user, school, student, for_name, request=None):
    if not parent_links(user, school, student).filter(can_pick_up=True).exists():
        raise SafeguardError("Only guardians allowed to collect this child can create pickup codes.")
    if not for_name.strip():
        raise SafeguardError("Who will collect your child?")
    today = timezone.localdate()
    PickupCode.objects.filter(student=student, valid_on=today, used_at__isnull=True, created_by=user).delete()
    code = f"{secrets.randbelow(10 ** 6):06d}"
    while PickupCode.objects.filter(school=school, code=code, valid_on=today).exists():
        code = f"{secrets.randbelow(10 ** 6):06d}"
    c = PickupCode.objects.create(school=school, student=student, code=code, for_name=for_name.strip()[:120],
                                  valid_on=today, created_by=user)
    audit.record("pickup.code_created", request=request, school=school, target=c,
                 summary=f"One-time pickup code for {student.full_name} ({c.for_name})")
    return c


def set_consent(*, user, school, student, kind, granted, method="portal", note="", staff_membership=None,
                request=None):
    if kind not in dict(Consent.KINDS):
        raise SafeguardError("Unknown consent.")
    if staff_membership is not None:
        if not staff_membership.has_perm("familylink.manage"):
            raise SafeguardError("You can't record consent.")
    elif not parent_links(user, school, student).exists():
        raise SafeguardError("You can only set consent for your own children.")
    c = Consent.objects.create(school=school, student=student, kind=kind, granted=bool(granted), recorded_by=user,
                               method=method[:20], note=note[:200])
    audit.record("consent.recorded", request=request, school=school, target=c,
                 summary=f"{student.full_name}: {kind} {'given' if granted else 'withdrawn'} ({method})")
    return c


def consents_for(student):
    out = {}
    for c in Consent.objects.filter(student=student).select_related("recorded_by"):
        out.setdefault(c.kind, c)
    return {k: out.get(k) for k, _ in Consent.KINDS}


def latest_choices(school, kind):
    """student_id → the latest granted/withdrawn choice for this kind of consent."""
    latest = {}
    for sid, granted in Consent.objects.filter(school=school, kind=kind).order_by("created_at", "pk") \
            .values_list("student_id", "granted"):
        latest[sid] = granted
    return latest


def ai_opted_out_ids(school):
    """Students whose parents' latest choice is 'no' to Omega using their records."""
    return {sid for sid, g in latest_choices(school, "ai").items() if g is False}


def has_consent(student, kind):
    c = Consent.objects.filter(student=student, kind=kind).first()
    return bool(c and c.granted)


# ---------------------------------------------------------------- gate staff

def gate_view(student):
    links = GuardianRelationship.objects.filter(student=student, status="active").select_related("guardian")
    return {
        "guardians": [l for l in links if l.can_pick_up and not l.custody_restricted],
        "blocked": [l for l in links if l.custody_restricted or not l.can_pick_up],
        "people": PickupPerson.objects.filter(student=student, status=PickupPerson.APPROVED),
        "recent": PickupLog.objects.filter(student=student)[:5],
    }


def _throttle(m):
    key = f"gatecode:{m.user_id}"
    n = cache.get(key, 0)
    if n >= 20:
        raise SafeguardError("Too many code attempts. Wait a few minutes.")
    cache.set(key, n + 1, 600)


def check_code(*, membership, code):
    if not is_gate_staff(membership):
        raise SafeguardError("Gate staff only.")
    _throttle(membership)
    c = PickupCode.objects.select_related("student").filter(
        school=membership.school, code=code.strip(), valid_on=timezone.localdate(), used_at__isnull=True).first()
    if c is None:
        raise SafeguardError("That code isn't valid today (wrong, used already, or from another day).")
    return c


@transaction.atomic
def release(*, membership, student, collected_by, method, code=None, person=None, guardian_link=None, note="",
            request=None):
    if not is_gate_staff(membership) or student.school_id != membership.school_id:
        raise SafeguardError("Gate staff only.")
    if method == "code":
        c = PickupCode.objects.select_for_update().get(pk=code.pk)
        if c.used_at or c.valid_on != timezone.localdate() or c.student_id != student.pk:
            raise SafeguardError("That code can't be used.")
        c.used_at = timezone.now()
        c.save(update_fields=["used_at", "updated_at"])
        collected_by = c.for_name
    elif method == "list":
        if person is None or person.student_id != student.pk or person.status != PickupPerson.APPROVED:
            raise SafeguardError("That person isn't approved for this child.")
        collected_by = person.full_name
    elif method == "guardian":
        if guardian_link is None or guardian_link.student_id != student.pk or guardian_link.custody_restricted \
                or not guardian_link.can_pick_up or guardian_link.status != "active":
            raise SafeguardError("This guardian may not collect this child.")
        collected_by = guardian_link.guardian.full_name
    else:
        raise SafeguardError("Choose how the collector was verified.")
    log = PickupLog.objects.create(school=student.school, student=student, collected_by=collected_by[:120],
                                   method=method, verified_by=membership.user, note=note[:200])
    notify(guardian_users([student]), school=student.school, category="attendance",
           title=f"{student.first_name} was collected from school",
           body=f"Collected by {collected_by} at {timezone.localtime(log.created_at):%H:%M}.",
           url=reverse("safeguard:parent"), dedupe_key=f"pickup:{log.pk}")
    audit.record("pickup.released", request=request, school=student.school, target=log,
                 summary=f"{student.full_name} released to {collected_by} ({method})")
    return log


def decide_person(*, membership, person, approve, note="", request=None):
    if not membership.has_perm("familylink.manage") or person.school_id != membership.school_id:
        raise SafeguardError("You can't approve pickup people.")
    person.status = PickupPerson.APPROVED if approve else PickupPerson.REVOKED
    person.decided_by, person.note = membership.user, note[:200]
    person.save(update_fields=["status", "decided_by", "note", "updated_at"])
    if person.requested_by:
        notify([person.requested_by], school=person.school, category="account",
               title=f"Pickup person {'approved' if approve else 'not approved'}: {person.full_name}", body=note,
               url=reverse("safeguard:parent"), dedupe_key=f"pp:{person.pk}:{person.status}")
    audit.record("pickup.person_decided", request=request, school=person.school, target=person,
                 summary=f"{person.full_name} for {person.student.full_name}: {person.status}")


# ---------------------------------------------------------------- data protection

def export_my_data(user):
    """Everything TOKLAK holds that is about this account (machine-readable)."""
    from apps.accounts.models import Membership
    from apps.connect.models import Message
    from apps.familylink.models import Guardian
    from apps.notifications.models import Notification
    data = {"account": {"email": user.email, "full_name": user.full_name, "phone": user.phone,
                        "joined": user.date_joined.isoformat(), "two_step_sign_in": bool(getattr(user, "has_2fa", False))},
            "schools": [{"school": m.school.name, "role": m.role.name, "status": m.status}
                        for m in Membership.objects.filter(user=user).select_related("school", "role")],
            "guardian_records": [], "messages_sent": [], "notifications": []}
    for g in Guardian.objects.filter(user=user).select_related("school"):
        data["guardian_records"].append({
            "school": g.school.name, "name": g.full_name, "phone": g.phone, "email": g.email,
            "children": [{"name": r.student.full_name, "relationship": r.relationship, "status": r.status}
                         for r in g.relationships.select_related("student")]})
    data["messages_sent"] = [{"sent": m.created_at.isoformat(), "body": m.body}
                             for m in Message.objects.filter(sender=user).order_by("created_at")[:5000]]
    data["notifications"] = [{"at": n.created_at.isoformat(), "title": n.title}
                             for n in Notification.objects.filter(user=user).order_by("created_at")[:5000]]
    return json.dumps(data, indent=2, ensure_ascii=False)


def file_request(*, user, school, kind, details, request=None):
    if kind not in dict(DataRequest.KINDS) or not details.strip():
        raise SafeguardError("Choose a request type and explain what you need.")
    r = DataRequest.objects.create(school=school, user=user, kind=kind, details=details.strip()[:3000])
    from apps.accounts.models import Membership
    admins = [x.user for x in Membership.objects.filter(school=school, status=Membership.ACTIVE).select_related("user", "role")
              if x.has_perm("users.manage")]
    notify(admins, school=school, category="account", title=f"Data protection request: {r.get_kind_display()}",
           body="Respond promptly. The Nigeria Data Protection Act gives people rights over their data.",
           url=reverse("safeguard:requests"), dedupe_key=f"dsr:{r.pk}")
    audit.record("dsr.filed", request=request, school=school, target=r, summary=f"{user.email}: {r.get_kind_display()}")
    return r


def answer_request(*, membership, req, done, response, request=None):
    if not membership.has_perm("users.manage") or req.school_id != membership.school_id:
        raise SafeguardError("Only administrators handle these requests.")
    if not response.strip():
        raise SafeguardError("Write what was done (or why it was refused).")
    req.status = DataRequest.DONE if done else DataRequest.REFUSED
    req.response, req.handled_by, req.handled_at = response.strip()[:3000], membership.user, timezone.now()
    req.save(update_fields=["status", "response", "handled_by", "handled_at", "updated_at"])
    if req.user:
        notify([req.user], school=req.school, category="account", title=f"Your data request: {req.status}",
               body=req.response[:300], url=reverse("safeguard:my_data"), dedupe_key=f"dsr:{req.pk}:{req.status}")
    audit.record("dsr.answered", request=request, school=req.school, target=req,
                 summary=f"Data request #{req.pk} {req.status}")
