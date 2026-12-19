from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm
from apps.students.models import Student

from . import services


@require_perm("earlywarning.view")
def home(request):
    rows = services.flags(request.membership)
    cls = request.GET.get("class", "")
    classes = sorted({(r["school_class"].pk, r["school_class"].name) for r in rows}, key=lambda c: c[1])
    if cls:
        rows = [r for r in rows if str(r["school_class"].pk) == cls]
    return render(request, "earlywarning/home.html", {
        "rows": rows, "classes": classes, "cls": cls,
        "high": sum(1 for r in rows if r["level"] == services.HIGH)})


@require_perm("earlywarning.view")
@require_POST
def followup(request, pk):
    student = get_object_or_404(Student, pk=pk, school=request.school)
    if student.pk not in {e.student_id for e in services.students_in_view(request.membership)}:
        raise PermissionDenied
    try:
        services.record_followup(membership=request.membership, student=student,
                                 note=request.POST.get("note", ""), ask_parents=request.POST.get("ask_parents") == "1",
                                 request=request)
        messages.success(request, f"Follow-up saved for {student.first_name}.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect(request.POST.get("next") if str(request.POST.get("next", "")).startswith("/app/")
                    else "earlywarning:home")
