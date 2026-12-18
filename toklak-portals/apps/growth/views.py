from django.contrib import messages
from django.contrib.auth import login
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.decorators import platform_admin_required
from apps.accounts.models import User
from apps.core import audit
from apps.tenants.models import School

from . import demo, referrals, setup
from .models import DemoLogin

BACKEND = "django.contrib.auth.backends.ModelBackend"
RETURN_KEY = "demo_return_to"


# ---------------------------------------------------------------- owner console: demo schools

@platform_admin_required
def demo_home(request):
    schools = School.objects.filter(is_demo=True).prefetch_related("demo_logins__user").order_by("-created_at")
    password = request.session.pop("demo_password", None)
    return render(request, "growth/demo.html", {"schools": schools, "password": password})


@platform_admin_required
@require_POST
def demo_create(request):
    school, password = demo.create_demo_school(owner=request.user, request=request)
    request.session["demo_password"] = password  # shown once on the next page
    messages.success(request, f"Demo school '{school.name}' is ready.")
    return redirect("growth:demo_home")


@platform_admin_required
@require_POST
def demo_delete(request, pk):
    school = get_object_or_404(School, pk=pk, is_demo=True)
    demo.delete_demo_school(school=school, request=request)
    messages.success(request, "Demo school deleted.")
    return redirect("growth:demo_home")


@platform_admin_required
@require_POST
def demo_sign_in_as(request, pk):
    """Switch to one of a demo school's accounts (demo accounts only)."""
    dl = get_object_or_404(DemoLogin, pk=pk, school__is_demo=True)
    if not dl.user.email.endswith("@demo.toklak.ng"):
        raise Http404  # never switch into a real person's account
    owner_pk = request.user.pk
    audit.record("growth.demo_sign_in_as", request=request, school=dl.school, target=dl.user,
                 summary=f"Owner viewed the demo as {dl.role_label}")
    login(request, dl.user, backend=BACKEND)
    request.session[RETURN_KEY] = owner_pk
    from apps.tenants.middleware import SESSION_KEY
    request.session[SESSION_KEY] = dl.school_id
    return redirect("dashboard:home")


def demo_return(request):
    """From a demo account back to the owner's own account."""
    owner_pk = request.session.get(RETURN_KEY)
    if not owner_pk or not request.user.is_authenticated or not request.user.email.endswith("@demo.toklak.ng"):
        raise Http404
    owner = get_object_or_404(User, pk=owner_pk, is_platform_admin=True, is_active=True)
    login(request, owner, backend=BACKEND)
    return redirect("growth:demo_home")


# ---------------------------------------------------------------- school side: referrals and setup

def _head(request):
    m = getattr(request, "membership", None)
    if m is None or not (m.is_head or m.has_perm("school.settings")):
        raise Http404
    return m


def refer(request):
    m = _head(request)
    link = request.build_absolute_uri("/accounts/register-school/") + f"?ref={request.school.referral_code}"
    return render(request, "growth/refer.html", {"link": link, "rows": referrals.summary(request.school), "m": m})


@require_POST
def setup_dismiss(request):
    _head(request)
    request.school.setup_dismissed_at = timezone.now()
    request.school.save(update_fields=["setup_dismissed_at"])
    return redirect("dashboard:home")


def sales(request):
    from apps.billing.models import Plan
    plans = Plan.objects.filter(is_active=True, scope=Plan.SCHOOL).order_by("sort", "price_monthly_kobo")
    return render(request, "growth/sales.html", {"plans": plans, "ref": request.GET.get("ref", "")[:12]})


def setup_context(request):
    """Used by the dashboard to show the setup checklist to school leaders."""
    return setup.checklist(request)
