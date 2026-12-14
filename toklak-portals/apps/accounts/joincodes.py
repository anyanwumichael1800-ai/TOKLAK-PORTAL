"""Staff join codes: one sign-up code per staff role (DRV-7K2P = Bus Driver at one school).

Rules
* Joinable roles: every school role except Head Admin, Admin, Parent and Student,
  and except any role that holds a "running the school" permission (managing
  people, roles, settings, join codes, billing). This is re-checked at join time
  and at approval, so a role that later gains such a permission stops working.
* Codes are off until someone turns them on, and new staff need approval by
  default. The Teacher code is the exception: it keeps working exactly as
  before (on, no approval) and its value stays in School.teacher_join_code.
* Managing the Teacher row needs join.teacher_code; every other row needs
  join.staff_codes. Every change is audited (the code itself never is).
"""
import re
import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core import audit

from .models import Role, StaffJoinCode

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: easy to read aloud
EXCLUDED_KEYS = ("head_admin", "admin", "parent", "student")
# A role holding any of these runs the school; it must never be reachable with a code.
FORBIDDEN_PERMS = ("users.manage", "roles.manage", "school.settings", "join.admin_link", "join.teacher_code",
                   "join.staff_codes", "subscription.manage", "integrations.view")
TEACHER = "teacher"
PREFIXES = {
    "teacher": "TCH", "principal": "PRN", "accountant": "ACC", "librarian": "LIB", "store_manager": "STO",
    "hr_manager": "HRM", "transport_manager": "TRN", "driver": "DRV", "nurse": "NRS", "housemaster": "HSM",
    "security_officer": "SEC", "gate": "GTE", "facilities_manager": "FAC",
}


class JoinCodeError(Exception):
    """Message is safe to show."""


# ---------------------------------------------------------------- codes

def prefix_for(role):
    if role.key in PREFIXES:
        return PREFIXES[role.key]
    words = [re.sub(r"[^A-Z]", "", w) for w in role.name.upper().split()]
    words = [w for w in words if w]
    if len(words) >= 3:
        p = "".join(w[0] for w in words[:3])
    else:
        p = "".join(words)[:3]
    return (p + "XXX")[:3] if p else "STF"


def new_code(role):
    return f"{prefix_for(role)}-{''.join(secrets.choice(ALPHABET) for _ in range(4))}"


def normalize(raw):
    """'drv 7k2p', 'DRV7K2P', ' drv-7k2p ' → 'DRV-7K2P'. Teacher codes (8 chars) pass through."""
    s = re.sub(r"[\s\-_.]", "", str(raw or "").upper())[:20]
    if len(s) == 7 and s[:3].isalpha():
        return f"{s[:3]}-{s[3:]}"
    return s


def _assign_new_code(jc):
    """Give the row a fresh platform-unique code (retrying on the rare clash)."""
    for _ in range(25):
        candidate = new_code(jc.role)
        if StaffJoinCode.objects.filter(code=candidate).exists():
            continue
        jc.code = candidate
        try:
            with transaction.atomic():
                jc.save()
            return jc
        except IntegrityError:
            continue
    raise JoinCodeError("Couldn't make a new code just now. Please try again.")


# ---------------------------------------------------------------- which roles

def role_perm_codes(role):
    return set(role.permissions.values_list("code", flat=True))


def why_not_joinable(role, codes=None):
    """'' if the role may have a join code, else a plain-English reason."""
    if role.key == "head_admin":
        return "There is only one Head Admin: the person who registered the school."
    if role.key == "admin":
        return "Admins join only with the Head Admin's private invite link."
    if role.key == "parent":
        return "Parents join only by invitation, to protect children's information."
    if role.key == "student":
        return "Students get their login from their student record."
    codes = role_perm_codes(role) if codes is None else codes
    if codes & set(FORBIDDEN_PERMS):
        return "This role can manage people, settings or billing, so it can't have a code. Use Invitations."
    return ""


def is_joinable(role):
    return not why_not_joinable(role)


def roles_overview(school):
    """(joinable, not_joinable) role lists for the Join codes page. Teacher first."""
    joinable, blocked = [], []
    for role in Role.objects.filter(school=school).prefetch_related("permissions").order_by("name"):
        reason = why_not_joinable(role, {p.code for p in role.permissions.all()})
        (blocked if reason else joinable).append((role, reason))
    joinable.sort(key=lambda x: (x[0].key != TEACHER, x[0].name.lower()))
    return [r for r, _ in joinable], blocked


def code_for(role, create=True, by=None):
    """The role's StaffJoinCode row. Created lazily: Teacher on and without approval
    (as it always was), every other role off and needing approval."""
    jc = StaffJoinCode.objects.filter(role=role).select_related("role", "school").first()
    if jc is not None or not create:
        return jc
    is_teacher = role.key == TEACHER
    jc = StaffJoinCode(school=role.school, role=role, active=is_teacher, requires_approval=not is_teacher,
                       created_by=by)
    if is_teacher:
        try:
            with transaction.atomic():
                jc.save()
        except IntegrityError:  # created by a parallel request
            return StaffJoinCode.objects.select_related("role", "school").get(role=role)
        return jc
    return _assign_new_code(jc)


def find(raw):
    """(school, role, StaffJoinCode or None) for a typed code, or None if it isn't a code.
    Does not check whether the code is on: callers do (see services.join_with_code)."""
    from apps.tenants.models import School
    code = normalize(raw)
    if not code:
        return None
    jc = StaffJoinCode.objects.select_related("school", "role").filter(code=code).first()
    if jc is not None:
        return jc.school, jc.role, jc
    school = School.objects.filter(teacher_join_code=code).first()
    if school is None:
        return None
    role = Role.objects.filter(school=school, key=TEACHER).first()
    if role is None:
        return None
    return school, role, code_for(role, create=False)


def is_on(role, jc):
    """Teacher: on unless someone turned it off. Others: only if turned on."""
    if jc is None:
        return role.key == TEACHER
    return jc.active


def needs_approval(role, jc):
    if jc is None:
        return role.key != TEACHER
    return jc.requires_approval


# ---------------------------------------------------------------- managing (the Join codes page and Omega)

def manage_perm(role):
    return "join.teacher_code" if role.key == TEACHER else "join.staff_codes"


def can_manage(membership, role):
    return membership is not None and membership.has_perm(manage_perm(role))


CHANGES = {
    "on": "Turned on", "off": "Turned off", "new_code": "Made a new code",
    "approval_on": "New staff need approval", "approval_off": "New staff join straight away",
}


@transaction.atomic
def change(membership, role, what, *, request=None):
    """Apply one change to a role's code. Returns the row. Raises JoinCodeError."""
    if what not in CHANGES:
        raise JoinCodeError("Unknown change.")
    if role.school_id != membership.school_id:
        raise JoinCodeError("Unknown role.")
    if not can_manage(membership, role):
        raise JoinCodeError("You don't have permission to change this code.")
    reason = why_not_joinable(role)
    if reason:
        raise JoinCodeError(reason)
    Role.objects.select_for_update().filter(pk=role.pk).first()  # one change per role at a time
    jc = code_for(role, by=membership.user)
    jc = StaffJoinCode.objects.select_for_update().select_related("role", "school").get(pk=jc.pk)
    now = timezone.now()
    if what == "on":
        jc.active = True
        if not jc.is_teacher and not jc.code:
            _assign_new_code(jc)
    elif what == "off":
        jc.active = False
    elif what == "new_code":
        if jc.is_teacher:
            jc.school.rotate_teacher_code()
        else:
            _assign_new_code(jc)
        jc.rotated_at = now
    elif what == "approval_on":
        jc.requires_approval = True
    elif what == "approval_off":
        jc.requires_approval = False
    jc.save()
    action = {"on": "join.code_on", "off": "join.code_off", "new_code": "join.code_rotated",
              "approval_on": "join.code_approval_on", "approval_off": "join.code_approval_off"}[what]
    if jc.is_teacher and what == "new_code":
        action = "join.teacher_code_rotated"  # same entry as before staff codes existed
    audit.record(action, request=request, actor=membership.user, school=membership.school, target=jc,
                 summary=f"{role.name} join code: {CHANGES[what].lower()}", metadata={"role": role.key})
    return jc


def rows_for(membership):
    """What the Join codes page shows: one dict per joinable role the member may manage."""
    from .models import Membership
    joinable, blocked = roles_overview(membership.school)
    codes = {jc.role_id: jc for jc in StaffJoinCode.objects.filter(school=membership.school)}
    counts = {}
    for role_id, status in Membership.objects.filter(school=membership.school, joined_with__isnull=False) \
            .exclude(status=Membership.REMOVED).values_list("joined_with__role_id", "status"):
        c = counts.setdefault(role_id, {"joined": 0, "waiting": 0})
        c["waiting" if status == Membership.PENDING else "joined"] += 1
    rows = []
    for role in joinable:
        if not can_manage(membership, role):
            continue
        jc = codes.get(role.pk)
        rows.append({"role": role, "jc": jc, "on": is_on(role, jc), "approval": needs_approval(role, jc),
                     "value": (membership.school.teacher_join_code if role.key == TEACHER else (jc.code if jc else "")),
                     "teacher": role.key == TEACHER, "joined": counts.get(role.pk, {}).get("joined", 0),
                     "waiting": counts.get(role.pk, {}).get("waiting", 0)})
    rows.sort(key=lambda r: (not r["teacher"], not r["on"], r["role"].name.lower()))  # teacher, then codes in use
    return rows, blocked
