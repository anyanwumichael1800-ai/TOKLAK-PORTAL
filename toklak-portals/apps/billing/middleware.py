from django.shortcuts import render

from .services import entitled, module_for_path, state


class EntitlementMiddleware:
    """Server-side plan check for every module URL (after TenantMiddleware)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        school = getattr(request, "school", None)
        if school is not None:
            module = module_for_path(request.path)
            if module and not entitled(school, module):
                return render(request, "billing/locked.html", {"module": module, "st": state(school)}, status=403)
            if module in ("finance", "campus_store") and school.require_money_2fa and request.user.is_authenticated \
                    and not request.user.has_2fa and getattr(request, "membership", None) is not None \
                    and (request.membership.has_perm("finance.manage") or request.membership.has_perm("store.manage")):
                from django.contrib import messages
                from django.shortcuts import redirect
                from django.urls import reverse
                messages.warning(request, "Your school requires two-step sign-in for staff who handle money. "
                                          "Set it up now (it takes a minute), then go back.")
                return redirect(reverse("accounts:twofactor"))
        return self.get_response(request)
