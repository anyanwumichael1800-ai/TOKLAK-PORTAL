from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render

from apps.accounts.decorators import school_required

from .registry import MODULES_BY_SLUG

PHASE_NAMES = {
    "A": "Foundation", "B": "Student & Family Core", "C": "Academic Operations", "D": "Communication",
    "E": "Classroom Activities", "F": "Finance & Campus Store", "G": "Omega (AI)",
    "H": "Extended Operations", "I": "Advanced Intelligence", "J": "Production Readiness",
}


@school_required
def module_page(request, slug):
    module = MODULES_BY_SLUG.get(slug)
    if module is None:
        raise Http404
    if not request.membership.has_perm(module.view_permission):
        raise PermissionDenied
    if module.url_name:
        return redirect(module.url_name)
    return render(request, "navigation/not_built.html", {
        "module": module, "phase_name": PHASE_NAMES.get(module.phase, ""),
    })
