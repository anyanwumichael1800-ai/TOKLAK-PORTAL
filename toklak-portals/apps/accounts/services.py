"""Business rules for schools, roles and membership. Views call these; they never
change memberships directly. Every consequential change is audited."""
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.core import audit
from apps.navigation.registry import ROLE_TEMPLATES, all_permission_codes
from apps.tenants.models import School

from .models import Invitation, Membership, Permission, Role

HEAD_ROLE = "head_admin"
ADMIN_ROLE = "admin"


class MembershipError(Exception):
    """A rule was broken. The message is safe to show to the user."""


# ---------------------------------------------------------------- permissions

def sync_permissions():
    """Create/refresh Permission rows from the registry. Idempotent."""
    codes = all_permission_codes()
    existing = {p.code: p for p in Permission.objects.filter(code__in=codes)}
    for code, desc in codes.items():
        perm = existing.get(code)
        if perm is None:
            Permission.objects.create(code=code, description=desc)
        elif perm.description != desc:
            perm.description = desc
            perm.save(update_fields=["description"])
    return codes


def sync_system_roles():
    """Additive upgrade for existing schools: give each system role any template
    permission it is missing (e.g. after a new module ships). Never removes a
    permission, so schools' own adjustments survive. Returns count added."""
    perms = {p.code: p for p in Permission.objects.all()}
    added = 0
    for key, tmpl in ROLE_TEMPLATES.items():
        template_codes = [c for c in tmpl["permissions"] if c in perms]
        # Roles introduced after a school was created (e.g. "School Nurse") are added to it.
        for school in School.objects.exclude(pk__in=Role.objects.filter(key=key).values("school_id")):
            role = Role.objects.create(school=school, key=key, name=tmpl["name"], is_system=True,
                                       offered_codes=sorted(template_codes))
            role.permissions.set([perms[c] for c in template_codes])
            added += len(template_codes)
        for role in Role.objects.filter(key=key, is_system=True):
            offered = set(role.offered_codes or [])
            new_codes = [c for c in template_codes if c not in offered]
            if new_codes:
                role.permissions.add(*[perms[c] for c in new_codes])
                role.offered_codes = sorted(offered | set(new_codes))
                role.save(update_fields=["offered_codes", "updated_at"])
                added += len(new_codes)
    return added


def create_system_roles(school):
    sync_permissions()
    perms = {p.code: p for p in Permission.objects.all()}
    roles = {}
    for key, tmpl in ROLE_TEMPLATES.items():
        role, _ = Role.objects.get_or_create(
            school=school, key=key, defaults={"name": tmpl["name"], "is_system": True}
        )
        codes = [c for c in tmpl["permissions"] if c in perms]
        role.permissions.set([perms[c] for c in codes])
        role.offered_codes = sorted(codes)
        role.save(update_fields=["offered_codes", "updated_at"])
        roles[key] = role
    return roles


# ---------------------------------------------------------------- schools

def _unique_slug(name):
    base = slugify(name)[:60] or "school"
    slug, n = base, 2
    while School.objects.filter(slug=slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


@transaction.atomic
def provision_school(*, name, head_user, request=None, **profile):
    """Create a school, its system roles, and the protected Head Admin membership."""
    school = School.objects.create(name=name.strip(), slug=_unique_slug(name), **profile)
    roles = create_system_roles(school)
    Membership.objects.create(user=head_user, school=school, role=roles[HEAD_ROLE], is_head=True)
    from apps.billing.services import start_trial
    start_trial(school)
    audit.record("school.created", request=request, actor=head_user, school=school, target=school,
                 summary=f"School '{school.name}' registered")
    return school


@transaction.atomic
def set_school_status(school, status, *, request):
    if status not in dict(School.STATUS_CHOICES):
        raise MembershipError("Unknown status.")
    old = school.status
    school.status = status
    school.save(update_fields=["status", "updated_at"])
    audit.record(f"school.{status}", request=request, school=school, target=school,
                 summary=f"School status {old} → {status}", metadata={"from": old, "to": status})


# ---------------------------------------------------------------- joining

def _add_membership(user, school, role_key, *, status=None, joined_with=None):
    role = Role.objects.get(school=school, key=role_key)
    existing = Membership.objects.filter(user=user, school=school).first()
    if existing is not None:
        if existing.status == Membership.ACTIVE:
            raise MembershipError("You are already a member of this school.")
        if existing.status == Membership.PENDING:
            raise MembershipError("You have already asked to join this school. Your request is waiting for approval.")
        raise MembershipError("Your access to this school was removed. Contact the school to be re-added.")
    try:
        with transaction.atomic():
            return Membership.objects.create(user=user, school=school, role=role,
                                             status=status or Membership.ACTIVE, joined_with=joined_with)
    except IntegrityError as exc:  # race: two joins at once
        raise MembershipError("You are already a member of this school.") from exc


class InvalidJoinCode(MembershipError):
    """The code itself is wrong, turned off or replaced. Counts towards the wrong-code limit."""


def check_join_code(code, *, teacher_only=False):
    """(school, role, StaffJoinCode or None, needs_approval) for a usable code, else raises.
    Used to show "You're joining X as Y" before the person commits, and again at join."""
    from . import joincodes
    found = joincodes.find(code)
    if found is None or (teacher_only and found[1].key != joincodes.TEACHER):
        raise InvalidJoinCode("That teacher code is not valid." if teacher_only else
                              "That code isn't right. Check it with your school office and try again.")
    school, role, jc = found
    if not joincodes.is_on(role, jc):
        raise InvalidJoinCode("That code has been turned off by the school. Ask your school office for help.")
    if not school.is_active:
        raise MembershipError("This school is not currently active.")
    if not joincodes.is_joinable(role):
        # Belt and braces: the role gained admin-level powers after the code was made.
        raise InvalidJoinCode("That code can't be used to join. Ask your school to send you an invitation.")
    return school, role, jc, joincodes.needs_approval(role, jc)


@transaction.atomic
def join_with_code(user, code, *, request=None, teacher_only=False):
    """Join with the teacher code or any staff join code. When the code needs
    approval the membership is created as PENDING (no access until approved)."""
    from . import joincodes
    school, role, jc, approval = check_join_code(code, teacher_only=teacher_only)
    if jc is None:
        jc = joincodes.code_for(role)  # first teacher to join: record the row so joins are counted
    m = _add_membership(user, school, role.key, status=Membership.PENDING if approval else Membership.ACTIVE,
                        joined_with=jc)
    label = "teacher code" if role.key == joincodes.TEACHER else "staff join code"
    if approval:
        audit.record("member.join_requested", request=request, actor=user, school=school, target=m,
                     summary=f"{user.email} asked to join as {role.name} ({label})", metadata={"role": role.key})
    else:
        audit.record("member.joined", request=request, actor=user, school=school, target=m,
                     summary=f"{user.email} joined as {role.name} ({label})", metadata={"role": role.key})
    _tell_managers_about_join(m)
    return m


def join_with_teacher_code(user, code, *, request=None):
    """The original Teacher door rule: only the school's teacher code."""
    return join_with_code(user, code, request=request, teacher_only=True)


def _tell_managers_about_join(m):
    from django.urls import reverse

    from apps.notifications.services import members_with_perm, notify
    who = m.user.full_name or m.user.email
    managers = [u for u in members_with_perm(m.school, "users.manage") if u.pk != m.user_id]
    if m.status == Membership.PENDING:
        title = f"{who} wants to join as {m.role.name}"
        body = "They used your join code. Approve or decline them on the Members page."
        url = reverse("accounts:members") + "#waiting"
    else:
        title = f"{who} joined as {m.role.name}"
        body = "They used your join code. You can change their role or remove them on the Members page."
        url = reverse("accounts:members")
    notify(managers, school=m.school, category="account", title=title, body=body, url=url,
           dedupe_key=f"join:{m.pk}")


@transaction.atomic
def join_with_admin_token(user, token, *, request=None):
    school = School.objects.filter(admin_invite_token=token).first() if token else None
    if school is None:
        raise MembershipError("This admin invite link is no longer valid.")
    if not school.is_active:
        raise MembershipError("This school is not currently active.")
    m = _add_membership(user, school, ADMIN_ROLE)
    audit.record("member.joined", request=request, actor=user, school=school, target=m,
                 summary=f"{user.email} joined as Admin (invite link)")
    return m


@transaction.atomic
def accept_invitation(user, invitation, *, request=None):
    inv = Invitation.objects.select_for_update().select_related("school", "role").get(pk=invitation.pk)
    if not inv.is_usable:
        raise MembershipError("This invitation has expired or was already used.")
    if inv.email and inv.email.lower() != user.email.lower():
        raise MembershipError("This invitation was sent to a different email address.")
    if not inv.school.is_active:
        raise MembershipError("This school is not currently active.")
    existing = Membership.objects.filter(user=user, school=inv.school, status=Membership.ACTIVE).first()
    waiting = Membership.objects.select_for_update().filter(user=user, school=inv.school,
                                                            status=Membership.PENDING).first()
    if existing is not None and (inv.guardian_id or inv.student_id):
        # e.g. a teacher who is also a parent here: keep their role, just link the record.
        m = existing
    elif waiting is not None:
        # They asked to join with a code and the school then invited them: the
        # invitation is the school's approval, with the invitation's role.
        waiting.role, waiting.status = inv.role, Membership.ACTIVE
        waiting.save(update_fields=["role", "status", "updated_at"])
        m = waiting
    else:
        m = _add_membership(user, inv.school, inv.role.key)
    _link_invited_record(user, inv)
    if inv.phone and not user.phone:  # phone invitations: the link reached this phone
        user.phone = inv.phone
        user.save(update_fields=["phone"])
    inv.accepted_at = timezone.now()
    inv.save(update_fields=["accepted_at", "updated_at"])
    audit.record("invitation.accepted", request=request, actor=user, school=inv.school, target=m,
                 summary=f"{user.email} accepted invitation as {inv.role.name}")
    return m


def _link_invited_record(user, inv):
    """Attach the new login to the guardian/student record the invitation was for."""
    from apps.familylink.models import Guardian
    from apps.students.models import Student

    if inv.guardian_id:
        g = Guardian.objects.select_for_update().get(pk=inv.guardian_id, school=inv.school)
        if g.user_id and g.user_id != user.pk:
            raise MembershipError("This guardian record is already linked to another account.")
        if Guardian.objects.filter(school=inv.school, user=user).exclude(pk=g.pk).exists():
            raise MembershipError("Your account is already linked to a different guardian record here. "
                                  "Ask the school to merge them.")
        g.user = user
        g.save(update_fields=["user", "updated_at"])
    if inv.student_id:
        s = Student.objects.select_for_update().get(pk=inv.student_id, school=inv.school)
        if s.user_id and s.user_id != user.pk:
            raise MembershipError("This student record is already linked to another account.")
        s.user = user
        s.save(update_fields=["user", "updated_at"])


def create_invitation(*, actor_membership, email="", role, request=None, guardian=None, student=None,
                      required_perm="users.manage", phone=""):
    _require(actor_membership, required_perm)
    school = actor_membership.school
    if role.school_id != school.pk:
        raise MembershipError("Unknown role.")
    if role.key in (HEAD_ROLE, ADMIN_ROLE):
        raise MembershipError("Admins join through the admin invite link, which only the Head Admin holds.")
    if guardian is not None and (guardian.school_id != school.pk or guardian.user_id):
        raise MembershipError("This guardian already has a login, or belongs to another school.")
    if student is not None and (student.school_id != school.pk or student.user_id):
        raise MembershipError("This student already has a login, or belongs to another school.")
    email = (email or "").strip().lower()
    if not email:
        from apps.notifications.channels import to_international
        if not to_international(phone):
            raise MembershipError("Give an email address or a valid phone number (e.g. 0803 123 4567).")
        phone = phone.strip()[:30]
    else:
        phone = ""
    if email and guardian is None and student is None and Membership.objects.filter(
            school=school, user__email__iexact=email, status=Membership.ACTIVE).exists():
        raise MembershipError("That person is already a member of this school.")
    # Only one open invitation per record/email: revoke older pending ones.
    pending = Invitation.objects.filter(school=school, accepted_at__isnull=True, revoked_at__isnull=True)
    if guardian is not None:
        pending.filter(guardian=guardian).update(revoked_at=timezone.now())
    elif student is not None:
        pending.filter(student=student).update(revoked_at=timezone.now())
    inv = Invitation.objects.create(school=school, email=email, phone=phone, role=role,
                                    invited_by=actor_membership.user, guardian=guardian, student=student)
    audit.record("invitation.created", request=request, school=actor_membership.school, target=inv,
                 summary=f"Invited {email or phone} as {role.name}")
    return inv


def revoke_invitation(*, actor_membership, invitation, request=None):
    _require(actor_membership, "users.manage")
    if invitation.school_id != actor_membership.school_id:
        raise MembershipError("Unknown invitation.")
    invitation.revoked_at = timezone.now()
    invitation.save(update_fields=["revoked_at", "updated_at"])
    audit.record("invitation.revoked", request=request, school=actor_membership.school, target=invitation,
                 summary=f"Revoked invitation for {invitation.contact}")


# ---------------------------------------------------------------- managing members

def _require(membership, code):
    if membership is None or not membership.has_perm(code):
        raise MembershipError("You don't have permission to do that.")


def check_can_manage(actor, target):
    """Raise MembershipError unless `actor` may remove or re-role `target`.

    Rules (from the product owner):
      * Nobody can remove or act against the Head Admin.
      * Only the Head Admin can remove or change an Admin.
      * Anyone with users.manage can manage other roles.
      * Nobody manages themselves.
    """
    if actor.school_id != target.school_id:
        raise MembershipError("Unknown member.")
    if target.is_head:
        raise MembershipError("The Head Admin cannot be removed or changed.")
    if actor.pk == target.pk:
        raise MembershipError("You cannot change your own membership.")
    _require(actor, "users.manage")
    if target.role.key == ADMIN_ROLE and not actor.is_head:
        raise MembershipError("Only the Head Admin can remove or change an Admin.")


@transaction.atomic
def remove_member(*, actor_membership, target_membership, request=None):
    target = Membership.objects.select_for_update().select_related("role", "user").get(pk=target_membership.pk)
    check_can_manage(actor_membership, target)
    target.status = Membership.REMOVED
    target.save(update_fields=["status", "updated_at"])
    audit.record("member.removed", request=request, school=actor_membership.school, target=target,
                 summary=f"Removed {target.user.email} ({target.role.name})")


@transaction.atomic
def change_role(*, actor_membership, target_membership, new_role, request=None):
    target = Membership.objects.select_for_update().select_related("role", "user").get(pk=target_membership.pk)
    check_can_manage(actor_membership, target)
    if new_role.school_id != actor_membership.school_id:
        raise MembershipError("Unknown role.")
    if new_role.key == HEAD_ROLE:
        raise MembershipError("There is only one Head Admin per school.")
    if new_role.key == ADMIN_ROLE and not actor_membership.is_head:
        raise MembershipError("Only the Head Admin can make someone an Admin.")
    old = target.role
    target.role = new_role
    target.save(update_fields=["role", "updated_at"])
    audit.record("member.role_changed", request=request, school=actor_membership.school, target=target,
                 summary=f"{target.user.email}: {old.name} → {new_role.name}",
                 metadata={"from": old.key, "to": new_role.key})


@transaction.atomic
def restore_member(*, actor_membership, target_membership, request=None):
    target = Membership.objects.select_for_update().select_related("role", "user").get(pk=target_membership.pk)
    if target.school_id != actor_membership.school_id or target.status != Membership.REMOVED:
        raise MembershipError("Unknown member.")
    _require(actor_membership, "users.manage")
    if target.role.key == ADMIN_ROLE and not actor_membership.is_head:
        raise MembershipError("Only the Head Admin can restore an Admin.")
    target.status = Membership.ACTIVE
    target.save(update_fields=["status", "updated_at"])
    audit.record("member.restored", request=request, school=actor_membership.school, target=target,
                 summary=f"Restored {target.user.email} ({target.role.name})")


# ---------------------------------------------------------------- people waiting for approval

def _pending_target(actor_membership, target_membership):
    target = Membership.objects.select_for_update().select_related("role", "user", "school").filter(
        pk=target_membership.pk).first()
    if target is None or target.school_id != actor_membership.school_id or target.status != Membership.PENDING:
        raise MembershipError("That request isn't waiting any more.")
    _require(actor_membership, "users.manage")
    if target.user_id == actor_membership.user_id:
        raise MembershipError("Someone else must decide your own request.")
    return target


@transaction.atomic
def approve_member(*, actor_membership, target_membership, request=None):
    """Let in a person who joined with a code that needs approval. The role is
    re-checked, so a role that gained admin-level powers can't be given this way."""
    from django.urls import reverse

    from apps.notifications.services import notify

    from . import joincodes
    target = _pending_target(actor_membership, target_membership)
    if joincodes.why_not_joinable(target.role):
        raise MembershipError(f"{target.role.name} can't be given this way any more. "
                              "Decline the request, then send an invitation.")
    target.status = Membership.ACTIVE
    target.save(update_fields=["status", "updated_at"])
    audit.record("member.approved", request=request, school=actor_membership.school, target=target,
                 summary=f"Approved {target.user.email} as {target.role.name}", metadata={"role": target.role.key})
    notify([target.user], school=target.school, category="account", title=f"Welcome to {target.school.name}",
           body=f"Your request to join as {target.role.name} was approved.", url=reverse("dashboard:home"),
           dedupe_key=f"join-approved:{target.pk}")
    return target


@transaction.atomic
def decline_member(*, actor_membership, target_membership, request=None):
    """Turn down a request to join. The request is deleted, so the person keeps
    their TOKLAK login but has nothing at this school (and could join again with
    the right code). The audit log keeps the record."""
    target = _pending_target(actor_membership, target_membership)
    audit.record("member.declined", request=request, school=actor_membership.school, target=target,
                 summary=f"Declined {target.user.email} as {target.role.name}", metadata={"role": target.role.key})
    target.delete()


# ================================================================ role editor

PROTECTED_ROLE_KEYS = (HEAD_ROLE,)


def _check_role_edit(actor, role):
    _require(actor, "roles.manage")
    if role.school_id != actor.school_id:
        raise MembershipError("Unknown role.")
    if role.key in PROTECTED_ROLE_KEYS:
        raise MembershipError("The Head Admin role always has every permission and can't be edited.")
    if role.key == ADMIN_ROLE and not actor.is_head:
        raise MembershipError("Only the Head Admin can change the Admin role.")
    if role.pk == actor.role_id:
        raise MembershipError("You can't change your own role's permissions. Ask the Head Admin.")


@transaction.atomic
def set_role_permissions(*, actor_membership, role, codes, request=None):
    """Replace a role's permissions. You can only grant permissions you hold
    yourself, so the editor can never be used to escalate privileges."""
    role = Role.objects.select_for_update().get(pk=role.pk)
    _check_role_edit(actor_membership, role)
    codes = set(codes)
    valid = set(Permission.objects.filter(code__in=codes).values_list("code", flat=True))
    if valid != codes:
        raise MembershipError("Unknown permission.")
    current = set(role.permissions.values_list("code", flat=True))
    granting = codes - current
    not_held = granting - actor_membership.permission_codes()
    if not_held:
        raise MembershipError("You can't grant permissions you don't have yourself: " + ", ".join(sorted(not_held)))
    role.permissions.set(Permission.objects.filter(code__in=codes))
    removed = current - codes
    audit.record("role.permissions_changed", request=request, school=role.school, target=role,
                 summary=f"{role.name}: +{len(granting)} / -{len(removed)} permission(s)",
                 metadata={"added": sorted(granting), "removed": sorted(removed)})


@transaction.atomic
def create_custom_role(*, actor_membership, name, copy_from=None, request=None):
    _require(actor_membership, "roles.manage")
    school = actor_membership.school
    name = name.strip()
    if not name:
        raise MembershipError("Give the role a name.")
    base = slugify(name)[:40] or "role"
    key, n = f"custom-{base}", 2
    while Role.objects.filter(school=school, key=key).exists():
        key, n = f"custom-{base}-{n}", n + 1
    if Role.objects.filter(school=school, name__iexact=name).exists():
        raise MembershipError("A role with that name already exists.")
    role = Role.objects.create(school=school, key=key, name=name, is_system=False)
    if copy_from is not None:
        if copy_from.school_id != school.pk:
            raise MembershipError("Unknown role.")
        codes = set(copy_from.permissions.values_list("code", flat=True)) & actor_membership.permission_codes()
        role.permissions.set(Permission.objects.filter(code__in=codes))
    audit.record("role.created", request=request, school=school, target=role, summary=f"Created role {role.name}")
    return role


@transaction.atomic
def delete_custom_role(*, actor_membership, role, request=None):
    _require(actor_membership, "roles.manage")
    if role.school_id != actor_membership.school_id or role.is_system:
        raise MembershipError("Only custom roles can be deleted.")
    if role.memberships.exists():
        raise MembershipError("Move everyone off this role before deleting it (removed members count too).")
    audit.record("role.deleted", request=request, school=role.school, summary=f"Deleted role {role.name}")
    role.delete()
