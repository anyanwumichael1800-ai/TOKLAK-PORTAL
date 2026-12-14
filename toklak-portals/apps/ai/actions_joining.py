"""Omega and staff join codes: which roles' codes are on, who is waiting for
approval, turn a role's code on or off / make a new one / change the approval
setting, and approve or decline someone waiting.

Same rules as the Join codes and Members pages: changes go through
apps/accounts/joincodes.py and apps/accounts/services.py after the member presses
Confirm, and are re-checked then. Omega never reads the codes themselves out
(they stay on the Join codes page), so they never go to the AI provider."""
from django.db.models import Q
from django.urls import reverse

from .actions import _one, go, point, proposal, say
from .tools import ToolError, tool

CHANGE_WORDS = {
    "turn_on": ("on", "Turn on the {role} join code. New {role} staff can then join with it."),
    "turn_off": ("off", "Turn off the {role} join code. Nobody can join with it until it's turned back on."),
    "new_code": ("new_code", "Make a new {role} join code. The current code stops working immediately; people "
                             "who already joined are not affected."),
    "approval_on": ("approval_on", "New {role} staff who join with the code will wait until a Head Admin or Admin "
                                   "approves them."),
    "approval_off": ("approval_off", "New {role} staff who join with the code get in straight away, without "
                                     "approval."),
}


def _find_role(m, text):
    from apps.accounts import joincodes
    from apps.accounts.models import Role
    t = str(text or "").strip()
    if not t:
        raise ToolError("Which role? For example Bus Driver, School Nurse or Accountant.")
    qs = Role.objects.filter(school=m.school)
    exact = qs.filter(Q(key__iexact=t.replace(" ", "_")) | Q(name__iexact=t))
    if exact.count() == 1:
        role = exact.first()
    else:
        words = Q()
        for w in t.rstrip("s").split():
            words &= Q(name__icontains=w) | Q(key__icontains=w)
        role = _one(qs.filter(words), "role", t, lambda r: r.name)
    reason = joincodes.why_not_joinable(role)
    if reason:
        raise ToolError(f"{role.name} can't have a join code. {reason}")
    return role


@tool("join_codes_status", "Staff join codes: for each staff role (teacher, driver, nurse, accountant, security, "
      "custom roles...) whether its join code is on, whether new staff need approval, how many joined with it and "
      "how many are waiting. Does not show the codes themselves: they are on the Join codes page.", {},
      perm="join.staff_codes", module="settings")
def join_codes_status(m):
    from apps.accounts import joincodes
    rows, blocked = joincodes.rows_for(m)
    return {"roles": [{"role": r["role"].name, "code_on": r["on"], "has_code": bool(r["value"]),
                       "new_staff_need_approval": r["approval"], "joined_with_code": r["joined"],
                       "waiting_for_approval": r["waiting"]} for r in rows],
            "roles_without_codes": [f"{role.name}: {reason}" for role, reason in blocked],
            "how_staff_join": "On the TOKLAK home page: Get started → Staff (teachers can use Teacher), then enter "
                              "the code. Codes are on Settings → Join codes.",
            "page": reverse("accounts:join_codes")}


@tool("join_requests", "People waiting for approval after joining with a staff join code (name, email, role, when).",
      {}, perm="users.manage", module="settings")
def join_requests(m):
    from apps.accounts.models import Membership
    qs = Membership.objects.filter(school=m.school, status=Membership.PENDING).select_related("user", "role")
    return {"waiting": [{"name": x.user.full_name, "email": x.user.email, "role": x.role.name,
                         "asked": x.created_at.strftime("%d %b %Y %H:%M")} for x in qs.order_by("created_at")[:50]],
            "page": reverse("accounts:members") + "#waiting"}


@tool("set_join_code", "Change a staff role's join code: turn_on, turn_off, new_code (old one stops working), "
      "approval_on (new staff wait for approval) or approval_off. The user confirms first. Use for 'let nurses join', "
      "'turn on the driver code', 'the accountant code leaked'.",
      {"role": {"type": "string", "description": "role name, e.g. School Nurse, Bus Driver, Accountant"},
       "change": {"type": "string", "enum": list(CHANGE_WORDS)}},
      perm="join.staff_codes", module="settings", action=True, required=("role", "change"))
def set_join_code(m, role, change):
    from apps.accounts import joincodes
    if change not in CHANGE_WORDS:
        raise ToolError("change must be one of: " + ", ".join(CHANGE_WORDS))
    r = _find_role(m, role)
    if not joincodes.can_manage(m, r):
        raise ToolError("You don't have permission to change that code.")
    what, text = CHANGE_WORDS[change]
    return proposal({"role_id": r.pk, "change": what}, text.format(role=r.name),
                    [go(reverse("accounts:join_codes"), "Opening Join codes"),
                     point(f"#code-{r.pk}", r.name), say("Ready to confirm")])


def run_set_join_code(m, args, request=None):
    from apps.accounts import joincodes
    from apps.accounts.models import Role
    r = Role.objects.filter(pk=args["role_id"], school=m.school).first()
    if r is None:
        raise ToolError("That role no longer exists.")
    try:
        jc = joincodes.change(m, r, args["change"], request=request)
    except joincodes.JoinCodeError as exc:
        raise ToolError(str(exc)) from exc
    msg = {"on": f"The {r.name} code is on.", "off": f"The {r.name} code is off.",
           "new_code": f"New {r.name} code made; the old one stopped working.",
           "approval_on": f"New {r.name} staff now need approval.",
           "approval_off": f"New {r.name} staff now get in straight away."}[args["change"]]
    if jc.active and args["change"] in ("on", "new_code"):
        msg += " Copy it from the Join codes page."
    return {"message": msg, "url": reverse("accounts:join_codes") + f"#code-{r.pk}"}


@tool("decide_join_request", "Approve or decline someone waiting for approval after joining with a staff join code. "
      "Give their name or email. The user confirms first.",
      {"person": {"type": "string"}, "decision": {"type": "string", "enum": ["approve", "decline"]}},
      perm="users.manage", module="settings", action=True, required=("person", "decision"))
def decide_join_request(m, person, decision):
    from apps.accounts.models import Membership
    if decision not in ("approve", "decline"):
        raise ToolError("decision must be approve or decline.")
    t = str(person or "").strip()
    qs = Membership.objects.filter(school=m.school, status=Membership.PENDING).select_related("user", "role")
    q = Q(user__email__iexact=t)
    words = Q()
    for w in t.split():
        words &= Q(user__full_name__icontains=w) | Q(user__email__icontains=w)
    x = _one(qs.filter(q) or qs.filter(words), "person waiting for approval", t,
             lambda x: f"{x.user.full_name or x.user.email} ({x.role.name})")
    if x.user_id == m.user_id:
        raise ToolError("Someone else must decide your own request.")
    who = x.user.full_name or x.user.email
    text = (f"Approve {who} ({x.user.email}) as {x.role.name}. They can then sign in and use the school."
            if decision == "approve" else
            f"Decline {who} ({x.user.email}), who asked to join as {x.role.name}. They won't join the school.")
    return proposal({"membership_id": x.pk, "approve": decision == "approve"}, text,
                    [go(reverse("accounts:members") + "#waiting", "Opening Members"),
                     point(f"#waiting-{x.pk}", who), say("Ready to confirm")])


def run_decide_join_request(m, args, request=None):
    from apps.accounts import services as acc
    from apps.accounts.models import Membership
    x = Membership.objects.filter(pk=args["membership_id"], school=m.school).select_related("user", "role").first()
    if x is None:
        raise ToolError("That request isn't waiting any more.")
    try:
        if args["approve"]:
            acc.approve_member(actor_membership=m, target_membership=x, request=request)
        else:
            acc.decline_member(actor_membership=m, target_membership=x, request=request)
    except acc.MembershipError as exc:
        raise ToolError(str(exc)) from exc
    who = x.user.full_name or x.user.email
    return {"message": f"{who} approved as {x.role.name}." if args["approve"] else f"{who}'s request declined.",
            "url": reverse("accounts:members")}


RUNNERS = {"set_join_code": run_set_join_code, "decide_join_request": run_decide_join_request}
