from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse

from .verification import needs_verification


def school_required(view):
    """Logged in AND a verified active membership in an active school."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if needs_verification(request.user):
            return redirect("accounts:verify_needed")
        if request.school is None:
            return redirect("accounts:no_school")
        return view(request, *args, **kwargs)

    return wrapper


def require_perm(code):
    def decorator(view):
        @wraps(view)
        @school_required
        def wrapper(request, *args, **kwargs):
            if not request.membership.has_perm(code):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def platform_admin_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not request.user.is_platform_admin:
            raise PermissionDenied
        if not request.user.has_2fa:
            # Platform-wide access is never allowed on a password alone.
            return redirect(f"{reverse('accounts:twofactor')}?required=1")
        return view(request, *args, **kwargs)

    return wrapper
