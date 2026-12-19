import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core import audit
from apps.core.audit import _client_ip
from apps.core.integrations import all_statuses
from apps.core.models import AuditLog
from apps.tenants.middleware import set_active_school
from apps.tenants.models import School

from . import services, twofactor, verification
from .decorators import require_perm, school_required
from .forms import (AccountFieldsForm, ChangeRoleForm, InvitationForm, LoginForm, ProfileForm,
                    SchoolProfileForm, SchoolRegistrationForm, StaffCodeForm, TeacherCodeForm)
from .models import Invitation, Membership, Role, User

# ------------------------------------------------------------------ auth


def _rate_key(request, email):
    return f"login-fail:{(email or '').lower()}:{_client_ip(request)}"


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        key = _rate_key(request, email)
        attempts = cache.get(key, 0)
        if attempts >= settings.LOGIN_RATE_LIMIT_ATTEMPTS:
            form.add_error(None, "Too many failed attempts. Please wait 15 minutes and try again.")
            audit.record("auth.login_throttled", request=request, metadata={"email": email})
        else:
            user = authenticate(request, username=email, password=form.cleaned_data["password"])
            if user is None:
                cache.set(key, attempts + 1, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS)
                form.add_error(None, "Incorrect email or password.")
            else:
                cache.delete(key)
                nxt = request.GET.get("next", "")
                nxt = nxt if nxt.startswith("/") and not nxt.startswith("//") else ""
                if user.has_2fa:
                    # Password was right; the session is NOT logged in until the code is checked.
                    request.session[PRE_2FA_KEY] = {"u": user.pk, "t": int(time.time()), "next": nxt}
                    return redirect("accounts:login_2fa")
                login(request, user)
                audit.record("auth.login", request=request, actor=user)
                return redirect(nxt or "dashboard:home")
    return render(request, "accounts/login.html", {"form": form})


PRE_2FA_KEY = "pre_2fa"
PRE_2FA_MAX_AGE = 300  # seconds to enter the code after the password


def login_2fa(request):
    pending = request.session.get(PRE_2FA_KEY)
    if not pending or time.time() - pending.get("t", 0) > PRE_2FA_MAX_AGE:
        request.session.pop(PRE_2FA_KEY, None)
        messages.info(request, "Please sign in again.")
        return redirect("accounts:login")
    user = User.objects.filter(pk=pending["u"], is_active=True).first()
    if user is None or not user.has_2fa:
        request.session.pop(PRE_2FA_KEY, None)
        return redirect("accounts:login")
    error = None
    if request.method == "POST":
        key = f"2fa-fail:{user.pk}"
        attempts = cache.get(key, 0)
        if attempts >= settings.LOGIN_RATE_LIMIT_ATTEMPTS:
            error = "Too many wrong codes. Wait 15 minutes, then sign in again."
            audit.record("auth.2fa_throttled", request=request, actor=user)
        elif twofactor.verify_user_code(user, request.POST.get("code", "")):
            cache.delete(key)
            request.session.pop(PRE_2FA_KEY, None)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            audit.record("auth.login", request=request, actor=user, metadata={"2fa": True})
            return redirect(pending.get("next") or "dashboard:home")
        else:
            cache.set(key, attempts + 1, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS)
            error = "That code didn't work. Check your authenticator app's clock and try again."
    return render(request, "accounts/login_2fa.html", {"error": error})


# ------------------------------------------------------------------ email verification

def verify_email(request, token):
    user = verification.check_token(token)
    if user is None:
        return render(request, "accounts/join_invalid.html", {"what": "verification link"}, status=404)
    verification.mark_verified(user)
    audit.record("auth.email_verified", request=request, actor=user)
    messages.success(request, "Thanks, your email address is confirmed.")
    return redirect("dashboard:home" if request.user.is_authenticated else "accounts:login")


@login_required
def verify_needed(request):
    if not verification.needs_verification(request.user):
        return redirect("dashboard:home")
    if request.method == "POST":
        key = f"verify-resend:{request.user.pk}"
        if cache.get(key):
            messages.info(request, "We just sent one. Please wait a minute before asking again.")
        else:
            cache.set(key, 1, 60)
            if verification.send(request, request.user):
                messages.success(request, f"Sent to {request.user.email}.")
            else:
                messages.error(request, "We couldn't send the email right now. Please try again later.")
        return redirect("accounts:verify_needed")
    return render(request, "accounts/verify_needed.html")


# ------------------------------------------------------------------ two-step sign-in

TOTP_SETUP_KEY = "totp_setup_secret"


@login_required
def twofactor_settings(request):
    user = request.user
    ctx = {"required": request.GET.get("required") == "1"}
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "enable" and not user.has_2fa:
            secret = request.session.get(TOTP_SETUP_KEY)
            if secret and twofactor.check_totp(secret, request.POST.get("code", ""), user.pk):
                codes = twofactor.enable(user, secret)
                request.session.pop(TOTP_SETUP_KEY, None)
                audit.record("auth.2fa_enabled", request=request, actor=user)
                return render(request, "accounts/twofactor_codes.html", {"codes": codes})
            messages.error(request, "That code didn't match. Scan the QR code again and enter the current 6 digits.")
        elif action == "disable" and user.has_2fa:
            if user.is_platform_admin:
                messages.error(request, "Platform administrators must keep two-step sign-in on.")
            elif user.check_password(request.POST.get("password", "")) and \
                    twofactor.verify_user_code(user, request.POST.get("code", "")):
                twofactor.disable(user)
                audit.record("auth.2fa_disabled", request=request, actor=user)
                messages.success(request, "Two-step sign-in is off.")
            else:
                messages.error(request, "Password or code was wrong.")
        elif action == "new_codes" and user.has_2fa:
            if twofactor.verify_user_code(user, request.POST.get("code", "")):
                codes, hashes = twofactor.new_recovery_codes()
                user.recovery_code_hashes = hashes
                user.save(update_fields=["recovery_code_hashes"])
                audit.record("auth.2fa_new_codes", request=request, actor=user)
                return render(request, "accounts/twofactor_codes.html", {"codes": codes})
            messages.error(request, "That code didn't work.")
        return redirect("accounts:twofactor")
    if not user.has_2fa:
        secret = request.session.get(TOTP_SETUP_KEY) or twofactor.new_secret()
        request.session[TOTP_SETUP_KEY] = secret
        uri = twofactor.provisioning_uri(secret, user.email)
        ctx.update(secret=secret, qr=twofactor.qr_svg(uri))
    ctx["codes_left"] = len(user.recovery_code_hashes or [])
    return render(request, "accounts/twofactor.html", ctx)


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        audit.record("auth.logout", request=request)
    logout(request)
    return redirect("accounts:login")


def _signup_or_current_user(request, account_form):
    """Return the user who is joining: the logged-in user, or a newly created one."""
    if request.user.is_authenticated:
        return request.user
    user = account_form.create_user()
    if verification.required():
        # After commit: don't email a link for an account whose join may still roll back.
        transaction.on_commit(lambda: verification.send(request, user))
    return user


def _finish_join(request, user, school, message):
    if not request.user.is_authenticated:
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    set_active_school(request, school)
    messages.success(request, message)
    return redirect("dashboard:home")


# ------------------------------------------------------------------ the four doors

def register_school(request):
    """'Head Admin' door: registers a new school; the registrant becomes its Head Admin."""
    from apps.growth import referrals
    referrals.remember(request)
    account_form = None if request.user.is_authenticated else AccountFieldsForm(request.POST or None)
    school_form = SchoolRegistrationForm(request.POST or None)
    if request.method == "POST":
        ok = school_form.is_valid() and (account_form is None or account_form.is_valid())
        if ok:
            with transaction.atomic():
                user = _signup_or_current_user(request, account_form)
                d = school_form.cleaned_data
                school = services.provision_school(
                    name=d["school_name"], head_user=user, request=request,
                    email=d["school_email"], phone=d["school_phone"], state=d["state"],
                )
                referrals.attach(request, school)
            return _finish_join(request, user, school, f"{school.name} is registered. You are its Head Admin.")
    return render(request, "accounts/register_school.html", {"account_form": account_form, "school_form": school_form})


def join_admin(request, token):
    """'Admin' door: only via the Head Admin's invite link."""
    school = School.objects.filter(admin_invite_token=token, status=School.ACTIVE).first()
    if school is None:
        return render(request, "accounts/join_invalid.html", {"what": "admin invite link"}, status=404)
    account_form = None if request.user.is_authenticated else AccountFieldsForm(request.POST or None)
    if request.method == "POST" and (account_form is None or account_form.is_valid()):
        try:
            with transaction.atomic():
                user = _signup_or_current_user(request, account_form)
                services.join_with_admin_token(user, token, request=request)
        except services.MembershipError as exc:
            messages.error(request, str(exc))
        else:
            return _finish_join(request, user, school, f"Welcome to {school.name}. You joined as Admin.")
    return render(request, "accounts/join_admin.html", {"school": school, "account_form": account_form})


JOIN_CODE_FAIL_LIMIT = 10  # wrong codes per IP address per LOGIN_RATE_LIMIT_WINDOW_SECONDS (15 min)
TOO_MANY_CODES = "Too many wrong codes. Please wait 15 minutes and try again."


def _code_fail_key(request):
    return f"join-code-fail:{_client_ip(request)}"


def _code_throttled(request):
    if cache.get(_code_fail_key(request), 0) >= JOIN_CODE_FAIL_LIMIT:
        audit.record("join.code_throttled", request=request)
        return True
    return False


def _code_failed(request):
    key = _code_fail_key(request)
    cache.set(key, cache.get(key, 0) + 1, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS)


def _after_code_join(request, user, m):
    """Active member → into the school. Waiting for approval → the waiting page."""
    if m.status == Membership.PENDING:
        if not request.user.is_authenticated:
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Request sent to {m.school.name}.")
        return redirect("accounts:waiting")
    return _finish_join(request, user, m.school, f"Welcome to {m.school.name}. You joined as {m.role.name}.")


def join_teacher(request):
    """'Teacher' door: the school's teacher code (any staff join code works here too)."""
    account_form = None if request.user.is_authenticated else AccountFieldsForm(request.POST or None)
    code_form = TeacherCodeForm(request.POST or None)
    if request.method == "POST" and code_form.is_valid() and (account_form is None or account_form.is_valid()):
        if _code_throttled(request):
            code_form.add_error("teacher_code", TOO_MANY_CODES)
        else:
            try:
                with transaction.atomic():
                    user = _signup_or_current_user(request, account_form)
                    m = services.join_with_code(user, code_form.cleaned_data["teacher_code"], request=request)
            except services.MembershipError as exc:
                if isinstance(exc, services.InvalidJoinCode):
                    _code_failed(request)
                code_form.add_error("teacher_code", str(exc))
            else:
                return _after_code_join(request, user, m)
    return render(request, "accounts/join_teacher.html", {"account_form": account_form, "code_form": code_form})


def join_staff(request):
    """'Staff' door: enter the code for your role → "You're joining X as Y" → join.

    Step 1 checks the code (rate-limited) and shows the school and role. Step 2
    creates the account (or uses the signed-in one) and joins; the code is checked
    again, so a changed hidden field gets nowhere. A code that needs approval
    creates a waiting membership with no access."""
    step = request.POST.get("step", "") if request.method == "POST" else ""
    code_form = StaffCodeForm(request.POST or None, initial={"code": request.GET.get("code", "")[:20]})
    ctx = {"code_form": code_form, "account_form": None, "found": None}
    if step not in ("check", "join") or not code_form.is_valid():
        return render(request, "accounts/join_staff.html", ctx)
    if _code_throttled(request):
        code_form.add_error("code", TOO_MANY_CODES)
        return render(request, "accounts/join_staff.html", ctx)
    code = code_form.cleaned_data["code"]
    try:
        school, role, _jc, approval = services.check_join_code(code)
    except services.MembershipError as exc:
        if isinstance(exc, services.InvalidJoinCode):
            _code_failed(request)
        code_form.add_error("code", str(exc))
        return render(request, "accounts/join_staff.html", ctx)
    from .joincodes import normalize
    ctx["found"] = {"school": school, "role": role, "approval": approval, "code": normalize(code)}
    if not request.user.is_authenticated:
        ctx["account_form"] = AccountFieldsForm(request.POST if step == "join" else None)
    if step == "join" and (ctx["account_form"] is None or ctx["account_form"].is_valid()):
        try:
            with transaction.atomic():
                user = _signup_or_current_user(request, ctx["account_form"])
                m = services.join_with_code(user, code, request=request)
        except services.MembershipError as exc:
            if isinstance(exc, services.InvalidJoinCode):
                _code_failed(request)
                ctx["found"] = None
                code_form.add_error("code", str(exc))
            else:
                ctx["join_error"] = str(exc)
        else:
            return _after_code_join(request, user, m)
    return render(request, "accounts/join_staff.html", ctx)


@login_required
def waiting(request):
    """Someone who joined with a code that needs approval. They can't open
    anything at that school until a Head Admin or Admin lets them in."""
    pending = (Membership.objects.filter(user=request.user, status=Membership.PENDING)
               .select_related("school", "role").order_by("-created_at"))
    return render(request, "accounts/waiting.html", {"pending": pending})


def parent_info(request):
    """'Parent' door: parents join through an invitation from their school."""
    return render(request, "accounts/parent_info.html")


def accept_invite(request, token):
    inv = Invitation.objects.select_related("school", "role").filter(token=token).first()
    if inv is None or not inv.is_usable or not inv.school.is_active:
        return render(request, "accounts/join_invalid.html", {"what": "invitation"}, status=404)
    if request.user.is_authenticated and inv.email and request.user.email.lower() != inv.email.lower():
        messages.error(request, f"This invitation is for {inv.email}. Log out and open the link again.")
        return redirect("dashboard:home")
    account_form = None
    if not request.user.is_authenticated:
        account_form = AccountFieldsForm(request.POST or None, initial={"email": inv.email})
    if request.method == "POST" and (account_form is None or account_form.is_valid()):
        if account_form is not None and inv.email and account_form.cleaned_data["email"] != inv.email.lower():
            account_form.add_error("email", "Use the email address this invitation was sent to.")
        else:
            try:
                with transaction.atomic():
                    user = _signup_or_current_user(request, account_form)
                    services.accept_invitation(user, inv, request=request)
            except services.MembershipError as exc:
                messages.error(request, str(exc))
            else:
                return _finish_join(request, user, inv.school, f"Welcome to {inv.school.name}.")
    return render(request, "accounts/accept_invite.html", {"inv": inv, "account_form": account_form})


# ------------------------------------------------------------------ tenancy

@login_required
def no_school(request):
    if request.school is not None:
        return redirect("dashboard:home")
    if request.user.is_platform_admin and not request.school_suspended:
        return redirect("platform_admin:overview")
    if not request.school_suspended and Membership.objects.filter(user=request.user,
                                                                  status=Membership.PENDING).exists():
        return redirect("accounts:waiting")
    return render(request, "accounts/no_school.html", {"suspended": request.school_suspended})


@login_required
@require_POST
def switch_school(request):
    try:
        school_id = int(request.POST.get("school_id", ""))
    except ValueError as exc:
        raise Http404 from exc
    m = Membership.objects.filter(user=request.user, school_id=school_id, status=Membership.ACTIVE,
                                  school__status=School.ACTIVE).select_related("school").first()
    if m is None:
        audit.record("tenant.switch_denied", request=request, metadata={"school_id": school_id})
        raise Http404
    set_active_school(request, m.school)
    audit.record("tenant.switched", request=request, school=m.school)
    return redirect("dashboard:home")


# ------------------------------------------------------------------ settings

@school_required
def settings_home(request):
    return render(request, "accounts/settings_home.html")


@school_required
def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        audit.record("user.profile_updated", request=request, target=request.user)
        messages.success(request, "Profile saved.")
        return redirect("accounts:profile")
    return render(request, "accounts/profile.html", {"form": form})


@login_required
@require_POST
def profile_photo(request):
    from apps.core import photos
    from apps.core.files import FileRejected
    school = getattr(request, "school", None)
    if school is None:
        messages.error(request, "Join or open a school first.")
        return redirect("accounts:profile")
    try:
        if request.POST.get("remove"):
            photos.remove_photo(request.user, purpose="avatar", school=school, request=request)
            messages.success(request, "Profile picture removed.")
        else:
            photos.set_photo(request.user, request.FILES.get("photo"), purpose="avatar", school=school,
                             by=request.user, request=request)
            messages.success(request, "Profile picture updated.")
    except FileRejected as exc:
        messages.error(request, str(exc))
    return redirect("accounts:profile")


@require_perm("school.settings")
@require_POST
def school_logo(request):
    from apps.core import photos
    from apps.core.files import FileRejected
    try:
        if request.POST.get("remove"):
            photos.remove_photo(request.school, purpose="logo", school=request.school, request=request)
            messages.success(request, "Logo removed.")
        else:
            photos.set_photo(request.school, request.FILES.get("logo"), purpose="logo", school=request.school,
                             by=request.user, request=request)
            messages.success(request, "School logo updated.")
    except FileRejected as exc:
        messages.error(request, str(exc))
    return redirect("accounts:school_profile")


@require_perm("school.settings")
def school_profile(request):
    school = request.school
    form = SchoolProfileForm(request.POST or None, instance=school)
    if request.method == "POST" and form.is_valid():
        changed = form.changed_data
        form.save()
        audit.record("school.updated", request=request, target=school, summary="School profile updated",
                     metadata={"fields": changed})
        messages.success(request, "School profile saved.")
        return redirect("accounts:school_profile")
    return render(request, "accounts/school_profile.html", {"form": form})


@require_perm("users.manage")
def members(request):
    show_removed = request.GET.get("show") == "removed"
    qs = (Membership.objects.filter(school=request.school,
                                    status=Membership.REMOVED if show_removed else Membership.ACTIVE)
          .select_related("user", "role").order_by("-is_head", "role__name", "user__full_name"))
    role_filter = request.GET.get("role", "")
    if role_filter:
        qs = qs.filter(role__key=role_filter)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(user__full_name__icontains=q) | Q(user__email__icontains=q))
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    rows = []
    for m in page:
        try:
            if show_removed:
                if m.role.key == services.ADMIN_ROLE and not request.membership.is_head:
                    raise services.MembershipError("")
            else:
                services.check_can_manage(request.membership, m)
            manageable = True
        except services.MembershipError:
            manageable = False
        rows.append((m, manageable))
    waiting = (Membership.objects.filter(school=request.school, status=Membership.PENDING)
               .select_related("user", "role").order_by("created_at"))
    return render(request, "accounts/members.html", {
        "page": page, "rows": rows, "roles": Role.objects.filter(school=request.school),
        "role_filter": role_filter, "q": q, "show_removed": show_removed,
        "role_form": ChangeRoleForm(school=request.school), "waiting": waiting,
    })


@require_perm("users.manage")
@require_POST
def member_decide(request, pk):
    """Approve or decline someone who joined with a code that needs approval."""
    target = get_object_or_404(Membership.objects.select_related("user", "role"), pk=pk, school=request.school,
                               status=Membership.PENDING)
    decision = request.POST.get("decision")
    try:
        if decision == "approve":
            services.approve_member(actor_membership=request.membership, target_membership=target, request=request)
            messages.success(request, f"{target.user} is in. They joined as {target.role.name}.")
        elif decision == "decline":
            services.decline_member(actor_membership=request.membership, target_membership=target, request=request)
            messages.success(request, f"You declined {target.user}'s request to join.")
        else:
            raise services.MembershipError("Choose Approve or Decline.")
    except services.MembershipError as exc:
        messages.error(request, str(exc))
    return redirect("accounts:members")


@require_perm("users.manage")
@require_POST
def member_restore(request, pk):
    target = get_object_or_404(Membership.objects.select_related("user", "role"), pk=pk, school=request.school,
                               status=Membership.REMOVED)
    try:
        services.restore_member(actor_membership=request.membership, target_membership=target, request=request)
        messages.success(request, f"{target.user} is back in the school as {target.role.name}.")
    except services.MembershipError as exc:
        messages.error(request, str(exc))
    return redirect(f"{reverse('accounts:members')}?show=removed")


def _target_membership(request, pk):
    # Scoped to the verified school: another school's membership id is a 404.
    return get_object_or_404(Membership.objects.select_related("user", "role"),
                             pk=pk, school=request.school, status=Membership.ACTIVE)


@require_perm("users.manage")
@require_POST
def member_remove(request, pk):
    target = _target_membership(request, pk)
    try:
        services.remove_member(actor_membership=request.membership, target_membership=target, request=request)
        messages.success(request, f"{target.user} was removed from the school.")
    except services.MembershipError as exc:
        messages.error(request, str(exc))
    return redirect("accounts:members")


@require_perm("users.manage")
@require_POST
def member_change_role(request, pk):
    target = _target_membership(request, pk)
    form = ChangeRoleForm(request.POST, school=request.school)
    if not form.is_valid():
        messages.error(request, "Choose a valid role.")
        return redirect("accounts:members")
    try:
        services.change_role(actor_membership=request.membership, target_membership=target,
                             new_role=form.cleaned_data["role"], request=request)
        messages.success(request, f"{target.user} is now {form.cleaned_data['role'].name}.")
    except services.MembershipError as exc:
        messages.error(request, str(exc))
    return redirect("accounts:members")


@require_perm("users.manage")
def invitations(request):
    form = InvitationForm(request.POST or None, school=request.school)
    if request.method == "POST" and form.is_valid():
        try:
            inv = services.create_invitation(actor_membership=request.membership, email=form.cleaned_data["email"],
                                             phone=form.cleaned_data["phone"], role=form.cleaned_data["role"],
                                             request=request)
        except services.MembershipError as exc:
            form.add_error(None, str(exc))
        else:
            from .invites import deliver_invitation
            deliver_invitation(request, inv, f"join {request.school.name} as {inv.role.name}")
            return redirect("accounts:invitations")
    invites = Invitation.objects.filter(school=request.school).select_related("role")[:100]
    return render(request, "accounts/invitations.html", {"form": form, "invites": invites})


@require_perm("users.manage")
@require_POST
def invitation_revoke(request, pk):
    inv = get_object_or_404(Invitation, pk=pk, school=request.school)
    try:
        services.revoke_invitation(actor_membership=request.membership, invitation=inv, request=request)
        messages.success(request, "Invitation revoked.")
    except services.MembershipError as exc:
        messages.error(request, str(exc))
    return redirect("accounts:invitations")


@school_required
def join_codes(request):
    """Join codes: the teacher code, a code for every other staff role, and the
    Head Admin's admin link. Each part is shown only to those allowed to manage it."""
    from . import joincodes
    m = request.membership
    can_teacher, can_staff = m.has_perm("join.teacher_code"), m.has_perm("join.staff_codes")
    can_admin = m.has_perm("join.admin_link")
    if not (can_teacher or can_staff or can_admin):
        raise PermissionDenied
    if request.method == "POST":
        which = request.POST.get("rotate")
        if which == "admin":
            if not can_admin:
                raise PermissionDenied
            request.school.rotate_admin_invite()
            audit.record("join.admin_link_rotated", request=request, target=request.school)
            messages.success(request, "New admin invite link created. The old link no longer works.")
            return redirect("accounts:join_codes")
        if which == "teacher":  # the original button, kept working
            role, what = Role.objects.filter(school=request.school, key=joincodes.TEACHER).first(), "new_code"
        else:
            role = Role.objects.filter(school=request.school, pk=request.POST.get("role") or 0).first()
            what = request.POST.get("change", "")
        if role is None or not joincodes.can_manage(m, role):
            raise PermissionDenied
        try:
            joincodes.change(m, role, what, request=request)
        except joincodes.JoinCodeError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, {
                "on": f"The {role.name} code is on. Give it to new {role.name} staff.",
                "off": f"The {role.name} code is off. Nobody can join with it until you turn it back on.",
                "new_code": f"New {role.name} code made. The old code stopped working.",
                "approval_on": f"New {role.name} staff will wait until a Head Admin or Admin approves them.",
                "approval_off": f"New {role.name} staff will get in straight away.",
            }[what])
        return redirect(f"{reverse('accounts:join_codes')}#code-{role.pk}")
    rows, blocked = joincodes.rows_for(m) if (can_teacher or can_staff) else ([], [])
    admin_link = (request.build_absolute_uri(reverse("accounts:join_admin", args=[request.school.admin_invite_token]))
                  if can_admin else None)
    return render(request, "accounts/join_codes.html", {
        "can_teacher": can_teacher, "can_staff": can_staff, "admin_link": admin_link, "rows": rows,
        "blocked": blocked, "staff_link": request.build_absolute_uri(reverse("accounts:join_staff")),
        "teacher_link": request.build_absolute_uri(reverse("accounts:join_teacher")),
        "waiting": Membership.objects.filter(school=request.school, status=Membership.PENDING).count()
        if m.has_perm("users.manage") else 0,
    })


@require_perm("roles.view")
def roles(request):
    m = request.membership
    if request.method == "POST":
        if not m.has_perm("roles.manage"):
            raise PermissionDenied
        copy = Role.objects.filter(school=request.school, pk=request.POST.get("copy_from") or 0).first()
        try:
            role = services.create_custom_role(actor_membership=m, name=request.POST.get("name", ""),
                                               copy_from=copy, request=request)
        except services.MembershipError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Role “{role.name}” created. Tick its permissions below.")
            return redirect("accounts:role_edit", pk=role.pk)
        return redirect("accounts:roles")
    roles_qs = Role.objects.filter(school=request.school).prefetch_related("permissions").annotate(
        n=Count("memberships", filter=Q(memberships__status=Membership.ACTIVE)))
    return render(request, "accounts/roles.html", {"roles": roles_qs, "can_manage": m.has_perm("roles.manage")})


@require_perm("roles.manage")
def role_edit(request, pk):
    from apps.navigation.registry import ACTION_PERMISSIONS, MODULES

    m = request.membership
    role = get_object_or_404(Role, pk=pk, school=request.school)
    try:
        services._check_role_edit(m, role)
        editable, why = True, ""
    except services.MembershipError as exc:
        editable, why = False, str(exc)
    if request.method == "POST":
        if request.POST.get("action") == "delete":
            try:
                services.delete_custom_role(actor_membership=m, role=role, request=request)
                messages.success(request, "Role deleted.")
                return redirect("accounts:roles")
            except services.MembershipError as exc:
                messages.error(request, str(exc))
                return redirect("accounts:role_edit", pk=pk)
        try:
            services.set_role_permissions(actor_membership=m, role=role, codes=request.POST.getlist("perm"),
                                          request=request)
            messages.success(request, "Permissions saved. They apply on everyone's next page load.")
            return redirect("accounts:roles")
        except services.MembershipError as exc:
            messages.error(request, str(exc))
    held = m.permission_codes()
    current = set(role.permissions.values_list("code", flat=True))
    def row(code, label, group):
        return {"code": code, "label": label, "group": group, "on": code in current,
                "locked": not editable or (code not in held and code not in current)}
    module_rows = [row(mod.view_permission, f"Open {mod.name}", mod.group) for mod in MODULES]
    action_rows = [row(code, desc, "Actions") for code, desc in ACTION_PERMISSIONS.items()]
    return render(request, "accounts/role_edit.html", {"role": role, "editable": editable, "why": why,
                                                       "module_rows": module_rows, "action_rows": action_rows,
                                                       "members": role.memberships.filter(status=Membership.ACTIVE).count()})


@require_perm("audit.view")
def audit_log(request):
    qs = AuditLog.objects.filter(school=request.school).select_related("actor")
    action = request.GET.get("action", "").strip()
    if action:
        qs = qs.filter(action__startswith=action)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "accounts/audit_log.html", {"page": page, "action": action})


@require_perm("integrations.view")
def integrations(request):
    from apps.core import integration_health as ih
    from apps.core.models import IntegrationEvent
    owner = request.user.is_platform_admin
    if request.method == "POST":
        if not owner:
            raise PermissionDenied
        key = request.POST.get("provider", "")
        if key in ih.CHECKS:
            e = ih.check(key, request.user)
            (messages.success if e.ok else messages.error)(request, f"{key}: {e.detail}")
        return redirect("accounts:integrations")
    h = ih.health()
    providers = all_statuses()
    for p in providers:
        slot = h.get(p["key"], {})
        p["last_check"], p["last_webhook"] = slot.get("check"), slot.get("webhook")
        p["checkable"] = p["key"] in ih.CHECKS
        p["no_check"] = ih.NO_FREE_CHECK.get(p["key"], "")
    return render(request, "accounts/integrations.html", {
        "providers": providers, "owner": owner, "usage": ih.usage(None if owner else request.school),
        "log": IntegrationEvent.objects.select_related("by")[:60] if owner else [],
        "webhooks": [p for p in providers if p["key"] in ("paystack", "whatsapp")]})
