"""Families, guardians and guardian↔student links. Keeps family membership
consistent and never silently creates duplicate guardians."""
import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core import audit

from .models import Family, Guardian, GuardianRelationship


class FamilyError(Exception):
    """A rule was broken. Message is safe to show."""


def normalize_phone(phone):
    """Nigerian-friendly comparison key: digits only, 0XXXXXXXXXX ≡ 234XXXXXXXXXX."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("234") and len(digits) == 13:
        digits = "0" + digits[3:]
    return digits


def find_matching_guardian(*, school, phone="", email=""):
    if email:
        g = Guardian.objects.filter(school=school, email__iexact=email.strip()).first()
        if g:
            return g
    key = normalize_phone(phone)
    if len(key) >= 7:
        for g in Guardian.objects.filter(school=school).exclude(phone="").only("id", "phone"):
            if normalize_phone(g.phone) == key:
                return Guardian.objects.get(pk=g.pk)
    return None


@transaction.atomic
def find_or_create_guardian(*, school, full_name, phone="", email="", family=None, request=None, **extra):
    """Reuse an existing guardian with the same email or phone in this school."""
    existing = find_matching_guardian(school=school, phone=phone, email=email)
    if existing is not None:
        return existing, False
    g = Guardian.objects.create(school=school, full_name=full_name.strip(), phone=phone.strip(),
                                email=(email or "").strip().lower(), family=family, **extra)
    audit.record("guardian.created", request=request, school=school, target=g, summary=f"Added guardian {g.full_name}")
    return g, True


@transaction.atomic
def create_family(*, school, name, address="", request=None):
    f = Family.objects.create(school=school, name=name.strip(), address=address)
    audit.record("family.created", request=request, school=school, target=f, summary=f"Created {f.name}")
    return f


@transaction.atomic
def link_guardian(*, student, guardian, relationship, is_primary=False, request=None, **flags):
    """Link guardian to student and keep both in the same family."""
    if guardian.school_id != student.school_id:
        raise FamilyError("Unknown guardian.")
    if relationship not in dict(GuardianRelationship.RELATIONSHIP_CHOICES):
        relationship = "guardian"
    school = student.school
    # Family consistency: guardian and child end up in one family.
    if student.family_id and not guardian.family_id:
        guardian.family_id = student.family_id
        guardian.save(update_fields=["family", "updated_at"])
    elif guardian.family_id and not student.family_id:
        student.family_id = guardian.family_id
        student.save(update_fields=["family", "updated_at"])
    elif not guardian.family_id and not student.family_id:
        fam = create_family(school=school, name=f"{student.last_name} family", request=request)
        guardian.family = fam
        guardian.save(update_fields=["family", "updated_at"])
        student.family = fam
        student.save(update_fields=["family", "updated_at"])
    # (Different families on each side is allowed, e.g. separated parents; no merge is forced.)
    if is_primary:
        GuardianRelationship.objects.filter(student=student, status=GuardianRelationship.ACTIVE,
                                            is_primary=True).update(is_primary=False)
    allowed = {"is_emergency_contact", "can_pick_up", "can_view_results", "can_view_fees", "can_view_attendance"}
    try:
        with transaction.atomic():
            link = GuardianRelationship.objects.create(
                school=school, guardian=guardian, student=student, relationship=relationship,
                is_primary=is_primary, **{k: v for k, v in flags.items() if k in allowed},
            )
    except IntegrityError as exc:
        raise FamilyError(f"{guardian.full_name} is already linked to {student.full_name}.") from exc
    audit.record("guardian.linked", request=request, school=school, target=link,
                 summary=f"Linked {guardian.full_name} to {student.full_name} as {link.get_relationship_display()}")
    return link


LINK_FLAGS = ("is_primary", "is_emergency_contact", "can_pick_up", "can_view_results", "can_view_fees",
              "can_view_attendance", "custody_restricted")


@transaction.atomic
def update_link(*, link, data, request=None):
    link = GuardianRelationship.objects.select_for_update().get(pk=link.pk)
    if link.status != GuardianRelationship.ACTIVE:
        raise FamilyError("This link has ended.")
    changes = {}
    for f in LINK_FLAGS:
        if f in data and bool(data[f]) != getattr(link, f):
            changes[f] = bool(data[f])
            setattr(link, f, bool(data[f]))
    if "restriction_note" in data:
        link.restriction_note = (data["restriction_note"] or "")[:255]
    if link.custody_restricted and not link.restriction_note.strip():
        raise FamilyError("Add a note explaining the custody restriction.")
    if changes.get("is_primary"):
        GuardianRelationship.objects.filter(student=link.student, status=GuardianRelationship.ACTIVE,
                                            is_primary=True).exclude(pk=link.pk).update(is_primary=False)
    link.save()
    if changes:
        action = "guardian.custody_restricted" if changes.get("custody_restricted") else "guardian.link_updated"
        audit.record(action, request=request, school=link.school, target=link,
                     summary=f"{link.guardian.full_name} ↔ {link.student.full_name}: "
                             + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in changes.items()),
                     metadata=changes)
    return link


@transaction.atomic
def end_link(*, link, request=None):
    if link.status != GuardianRelationship.ACTIVE:
        return
    link.status = GuardianRelationship.ENDED
    link.ended_at = timezone.now()
    link.is_primary = False
    link.save(update_fields=["status", "ended_at", "is_primary", "updated_at"])
    audit.record("guardian.unlinked", request=request, school=link.school, target=link,
                 summary=f"Ended link {link.guardian.full_name} ↔ {link.student.full_name}")


@transaction.atomic
def verify_guardian(*, guardian, method, note="", request=None):
    if method not in dict(Guardian.METHOD_CHOICES):
        raise FamilyError("Choose how you verified this guardian.")
    if method == "other" and not note.strip():
        raise FamilyError("Add a note describing how you verified them.")
    guardian.verification_status = Guardian.VERIFIED
    guardian.verification_method = method
    guardian.verification_note = note[:255]
    guardian.verified_by = request.user if request is not None else None
    guardian.verified_at = timezone.now()
    # update_fields: never overwrite other columns (e.g. a login linked a moment ago).
    guardian.save(update_fields=["verification_status", "verification_method", "verification_note",
                                 "verified_by", "verified_at", "updated_at"])
    login_id = Guardian.objects.filter(pk=guardian.pk).values_list("user_id", flat=True).first()
    if login_id:
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        from apps.notifications.services import notify
        notify([get_user_model().objects.get(pk=login_id)], school=guardian.school, category="account",
               title="Your identity has been verified",
               body=f"You can now see your children's information at {guardian.school.name} in FamilyLink.",
               url=reverse("familylink:portal"), dedupe_key=f"verified:{guardian.pk}:{guardian.verified_at:%Y%m%d%H%M}")
    audit.record("guardian.verified", request=request, school=guardian.school, target=guardian,
                 summary=f"Verified {guardian.full_name} ({guardian.get_verification_method_display()})")


@transaction.atomic
def unverify_guardian(*, guardian, request=None):
    guardian.verification_status = Guardian.UNVERIFIED
    guardian.verified_at = None
    guardian.verified_by = None
    guardian.save(update_fields=["verification_status", "verified_at", "verified_by", "updated_at"])
    audit.record("guardian.unverified", request=request, school=guardian.school, target=guardian,
                 summary=f"Removed verification for {guardian.full_name}")


# ================================================================ merging duplicates

@transaction.atomic
def merge_guardians(*, keep, duplicate, request=None):
    """Fold `duplicate` into `keep` and delete the duplicate. Links move across
    (a link both had is ended on the duplicate side, keeping history), pending
    invitations for the duplicate are revoked, and blank details are filled in."""
    from apps.accounts.models import Invitation

    keep = Guardian.objects.select_for_update().get(pk=keep.pk)
    duplicate = Guardian.objects.select_for_update().get(pk=duplicate.pk)
    if keep.pk == duplicate.pk or keep.school_id != duplicate.school_id:
        raise FamilyError("Choose two different guardians from this school.")
    if keep.user_id and duplicate.user_id and keep.user_id != duplicate.user_id:
        raise FamilyError("Both records have their own login, so they may be different people. "
                          "Ask one of them to stop using their account first.")
    moved, ended = 0, 0
    for link in GuardianRelationship.objects.select_for_update().filter(guardian=duplicate):
        clash = GuardianRelationship.objects.filter(guardian=keep, student=link.student_id,
                                                    status=GuardianRelationship.ACTIVE).exists()
        if link.status == GuardianRelationship.ACTIVE and clash:
            link.status, link.ended_at, link.is_primary = GuardianRelationship.ENDED, timezone.now(), False
            ended += 1
        link.guardian = keep
        link.save(update_fields=["guardian", "status", "ended_at", "is_primary", "updated_at"])
        moved += 1
    Invitation.objects.filter(guardian=duplicate, accepted_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=timezone.now())
    Invitation.objects.filter(guardian=duplicate).update(guardian=keep)
    login = duplicate.user_id
    if login and not keep.user_id:
        Guardian.objects.filter(pk=duplicate.pk).update(user=None)
        keep.user_id = login
    for f in ("email", "phone", "occupation", "address"):
        if not getattr(keep, f) and getattr(duplicate, f):
            setattr(keep, f, getattr(duplicate, f))
    if not keep.family_id and duplicate.family_id:
        keep.family_id = duplicate.family_id
    keep.save(update_fields=["email", "phone", "occupation", "address", "family", "user", "updated_at"])
    summary = (f"Merged guardian '{duplicate.full_name}' (#{duplicate.pk}) into '{keep.full_name}': "
               f"{moved} link(s) moved, {ended} duplicate link(s) ended")
    if duplicate.is_verified and not keep.is_verified:
        summary += "; the duplicate was verified but the kept record is not, so verify it again"
    audit.record("guardian.merged", request=request, school=keep.school, target=keep, summary=summary[:255],
                 metadata={"duplicate_id": duplicate.pk, "duplicate_phone": duplicate.phone,
                           "duplicate_email": duplicate.email})
    duplicate.delete()
    return keep


@transaction.atomic
def merge_families(*, keep, duplicate, request=None):
    from apps.students.models import Student

    if keep.pk == duplicate.pk or keep.school_id != duplicate.school_id:
        raise FamilyError("Choose two different families from this school.")
    n_students = Student.objects.filter(family=duplicate).update(family=keep, updated_at=timezone.now())
    n_guardians = Guardian.objects.filter(family=duplicate).update(family=keep, updated_at=timezone.now())
    if duplicate.notes:
        keep.notes = (keep.notes + "\n" + duplicate.notes).strip()
    if not keep.address:
        keep.address = duplicate.address
    keep.save(update_fields=["notes", "address", "updated_at"])
    audit.record("family.merged", request=request, school=keep.school, target=keep,
                 summary=f"Merged '{duplicate.name}' into '{keep.name}': {n_students} child(ren), "
                         f"{n_guardians} guardian(s) moved")
    duplicate.delete()
    return keep
