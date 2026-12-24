from django.urls import reverse
from django.utils.translation import gettext as _

from apps.accounts.models import Membership

from .registry import BUILT, GROUPS, MODULES


def has_bus_children(request):
    """A verified guardian with at least one visible child on an active bus route (and the plan has Transport)."""
    from apps.billing.services import entitled
    from apps.familylink.access import visible_children
    from apps.ops.models import TransportAssignment
    if not entitled(request.school, "transport"):
        return False
    return TransportAssignment.objects.filter(school=request.school, active=True,
                                              student__in=visible_children(request.user, request.school)).exists()


def _clocking_on(request):
    from apps.billing.services import entitled
    if not hasattr(request, "_clocking_on"):
        request._clocking_on = entitled(request.school, "clocking")
    return request._clocking_on


def is_clocking_staff(m):
    from apps.clocking.services import is_staff
    return is_staff(m)


def _personal_items(request, group, current):
    """Entries that come from who you ARE in this school (a linked guardian or
    student record), not from your role, e.g. a teacher whose child attends."""
    from types import SimpleNamespace

    from apps.familylink.access import guardian_record, own_student_record

    m = request.membership
    out = []
    if group == "Community" and not m.has_perm("familylink.view") and guardian_record(request.user, request.school):
        url = reverse("familylink:portal")
        out.append({"module": SimpleNamespace(icon="⌂", name=_("My children"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Community" and guardian_record(request.user, request.school):
        url = reverse("safeguard:parent")
        out.append({"module": SimpleNamespace(icon="⛨", name=_("Safety & pickup"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Community" and m.has_perm("forms.manage"):
        url = reverse("consent:home")
        out.append({"module": SimpleNamespace(icon="✎", name=_("Forms & consent"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url) and not current.startswith(url + "mine/")})
    if group == "Community" and guardian_record(request.user, request.school) and not m.has_perm("store.manage"):
        from apps.store.models import StoreSettings
        if StoreSettings.objects.filter(school=request.school, parent_orders=True).exists():
            url = reverse("store:shop")
            out.append({"module": SimpleNamespace(icon="🛍", name=_("School store"), phase=""), "url": url,
                        "ready": True, "active": current.startswith(url)})
    if group == "Community" and guardian_record(request.user, request.school):
        url = reverse("consent:parent_home")
        out.append({"module": SimpleNamespace(icon="✍", name=_("Forms to sign"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Community" and has_bus_children(request):
        url = reverse("familylink:bus_pass")
        out.append({"module": SimpleNamespace(icon="⛟", name=_("My bus pass"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Learning" and m.has_perm("academics.view"):
        is_student = own_student_record(request.user, request.school) is not None
        is_parent = guardian_record(request.user, request.school) is not None
        staff = m.has_perm("homework.set") or m.has_perm("academics.manage")
        if is_student or staff or is_parent:
            url = reverse("homework:home")
            out.append({"module": SimpleNamespace(icon="✍", name=_("My homework") if is_student else _("Homework"),
                                                  phase=""), "url": url, "ready": True,
                        "active": current.startswith(url)})
        if is_student or staff or is_parent:
            url = reverse("practice:home")
            out.append({"module": SimpleNamespace(icon="✓", name=_("Exam practice"), phase=""), "url": url,
                        "ready": True, "active": current.startswith(url)})
        if is_student or is_parent:
            for name, icon, label in (("learning:materials", "▤", _("Learning materials")),
                                      ("learning:lessons", "▶", _("Online lessons")),
                                      ("learning:my_progress", "↗", _("Progress"))):
                url = reverse(name)
                out.append({"module": SimpleNamespace(icon=icon, name=label, phase=""), "url": url, "ready": True,
                            "active": current.startswith(url)})
        if is_student or is_parent or m.has_perm("merits.award"):
            url = reverse("merits:home")
            out.append({"module": SimpleNamespace(icon="★", name=_("Merit points"), phase=""), "url": url,
                        "ready": True, "active": current.startswith(url)})
        if m.has_perm("earlywarning.view"):
            url = reverse("earlywarning:home")
            out.append({"module": SimpleNamespace(icon="⚑", name=_("Early warning"), phase=""), "url": url,
                        "ready": True, "active": current.startswith(url)})
    if group == "Operations" and m.has_perm("transport.trips"):
        url = reverse("ops:bus_trips")
        out.append({"module": SimpleNamespace(icon="⛟", name=_("Bus trips"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Operations" and (m.has_perm("security.manage") or m.has_perm("familylink.manage")):
        url = reverse("safeguard:gate")
        out.append({"module": SimpleNamespace(icon="⛩", name=_("Gate: child pickup"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Operations" and m.has_perm("clocking.gate") and _clocking_on(request):
        url = reverse("clocking:kiosk")
        out.append({"module": SimpleNamespace(icon="▣", name=_("Gate kiosk"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Administration" and m.has_perm("users.manage"):
        url = reverse("safeguard:requests")
        out.append({"module": SimpleNamespace(icon="⚖", name=_("Data requests"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Account" and m.role.key not in ("parent", "student"):
        url = reverse("staff:me")
        out.append({"module": SimpleNamespace(icon="₦", name=_("My staff record & payslips"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Account":
        url = reverse("safeguard:my_data")
        out.append({"module": SimpleNamespace(icon="🔒", name=_("My data & privacy"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Overview" and _clocking_on(request) and is_clocking_staff(m):
        url = reverse("clocking:me")
        out.append({"module": SimpleNamespace(icon="⏱", name=_("Clock in / out"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    if group == "Overview" and own_student_record(request.user, request.school):
        url = reverse("students:me")
        out.append({"module": SimpleNamespace(icon="☺", name=_("My record"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
        url = reverse("cbt:student_home")
        out.append({"module": SimpleNamespace(icon="✎", name=_("My CBT tests"), phase=""), "url": url,
                    "ready": True, "active": current.startswith(url)})
    return out


def navigation(request):
    membership = getattr(request, "membership", None)
    if membership is None:
        return {}
    from apps.billing.services import entitled_modules
    allowed = entitled_modules(request.school)
    groups = []
    current = request.path
    for group in GROUPS:
        items = []
        for m in MODULES:
            if m.group != group or not membership.has_perm(m.view_permission):
                continue
            url = reverse(m.url_name) if m.url_name else reverse("navigation:module", args=[m.slug])
            items.append({
                "module": m, "url": url, "ready": bool(m.url_name),
                "active": current.startswith(url) if url != "/" else current == "/",
                "built": m.status == BUILT,
                "locked": "*" not in allowed and m.slug not in allowed,
            })
        items.extend(_personal_items(request, group, current))
        if items:
            groups.append({"name": _(group), "items": items})
    other_schools = (Membership.objects.filter(user=request.user, status=Membership.ACTIVE)
                     .exclude(school=request.school).select_related("school", "role"))
    ai_dock = membership.has_perm("ai_workspace.view") and ("*" in allowed or "ai_workspace" in allowed)
    if ai_dock and "/cbt/" in request.path:
        from apps.ai.services import in_cbt
        ai_dock = not in_cbt(membership)
    purposes = []
    if ai_dock:
        from apps.ai.prompts import purposes_for
        purposes = purposes_for(membership)
    ctx = {"nav_groups": groups, "other_memberships": other_schools, "ai_dock": ai_dock,
           "omega_file_purposes": purposes}
    try:
        from apps.ai.onboarding import context as onboarding_context
        ctx.update(onboarding_context(request))
    except Exception:  # noqa: BLE001 - help cards must never break a page
        import logging
        logging.getLogger(__name__).exception("onboarding context failed")
    return ctx
