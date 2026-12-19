import csv
import datetime

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.academics.models import SchoolClass
from apps.accounts.decorators import require_perm, school_required
from apps.familylink import access as fam
from apps.students.models import Student

from . import services
from .models import ConsentForm, ConsentResponse


@require_perm("forms.manage")
def home(request):
    if request.method == "POST":
        title, body = request.POST.get("title", "").strip(), request.POST.get("body", "").strip()
        if not title or not body:
            messages.error(request, "Give the form a title and say what parents are agreeing to.")
            return redirect("consent:home")
        questions = []
        for line in request.POST.get("questions", "").splitlines()[:10]:
            line = line.strip()
            if line:
                questions.append({"label": line.rstrip("*").strip()[:200], "required": line.endswith("*")})
        due = None
        if request.POST.get("due_on"):
            try:
                due = datetime.date.fromisoformat(request.POST["due_on"])
            except ValueError:
                due = None
        f = ConsentForm.objects.create(school=request.school, title=title[:160], body=body[:8000],
                                       kind=request.POST.get("kind") if request.POST.get("kind") in dict(
                                           ConsentForm.KINDS) else ConsentForm.CONSENT,
                                       questions=questions, due_on=due, created_by=request.user)
        ids = [int(x) for x in request.POST.getlist("classes") if x.isdigit()]
        f.classes.set(SchoolClass.objects.filter(school=request.school, pk__in=ids))
        messages.success(request, "Draft saved. Check it, then press Send to parents.")
        return redirect("consent:detail", pk=f.pk)
    forms = ConsentForm.objects.filter(school=request.school).prefetch_related("classes")
    return render(request, "consent/home.html", {
        "forms": forms, "kinds": ConsentForm.KINDS,
        "classes": SchoolClass.objects.filter(school=request.school, is_active=True).order_by("level_order", "name")})


def _form(request, pk):
    return get_object_or_404(ConsentForm.objects.prefetch_related("classes"), pk=pk, school=request.school)


@require_perm("forms.manage")
def detail(request, pk):
    f = _form(request, pk)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "send":
                services.send(membership=request.membership, form=f, request=request)
                messages.success(request, "Sent. Parents have been notified.")
            elif action == "remind":
                n = services.remind(membership=request.membership, form=f, request=request)
                messages.success(request, f"Reminded the parents of {n} student(s).")
            elif action == "close":
                services.close(membership=request.membership, form=f, request=request)
                messages.success(request, "Closed. Parents can no longer sign.")
            elif action == "delete" and f.status == ConsentForm.DRAFT:
                f.delete()
                messages.success(request, "Draft deleted.")
                return redirect("consent:home")
        except services.ConsentError as exc:
            messages.error(request, str(exc))
        return redirect("consent:detail", pk=pk)
    rows, counts = services.tally(f)
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv")
        resp["Content-Disposition"] = f'attachment; filename="form-{f.pk}.csv"'
        w = csv.writer(resp)
        w.writerow(["Student", "Class", "Answer", "Signed by", "Signed at", "Receipt"]
                   + [q["label"] for q in f.questions])
        for row in rows:
            r = row["r"]
            w.writerow([row["e"].student.full_name, row["e"].school_class.name, r.get_decision_label() if r else
                        "Not yet", r.signed_name if r else "", r.signed_at.isoformat() if r else "",
                        r.receipt if r else ""] + ([a["answer"] for a in r.answers] if r else []))
        return resp
    return render(request, "consent/detail.html", {"f": f, "rows": rows, "counts": counts})


@require_perm("forms.manage")
def signed_copy(request, pk, response_pk):
    f = _form(request, pk)
    r = get_object_or_404(ConsentResponse.objects.select_related("student"), pk=response_pk, form=f)
    return render(request, "consent/signed_copy.html", {"f": f, "r": r})


# ------------------------------------------------------------------ parents

@school_required
def parent_home(request):
    items = services.forms_for_parent(request.user, request.school)
    if not items and fam.guardian_record(request.user, request.school) is None:
        raise PermissionDenied
    return render(request, "consent/parent_home.html", {
        "items": [{"f": f, "child": c, "r": r, "open": services.is_open(f)} for f, c, r in items]})


@school_required
def sign(request, pk, student_pk):
    f = get_object_or_404(ConsentForm, pk=pk, school=request.school)
    child = get_object_or_404(Student, pk=student_pk, school=request.school)
    match = next(((ff, c, r) for ff, c, r in services.forms_for_parent(request.user, request.school)
                  if ff.pk == f.pk and c.pk == child.pk), None)
    if match is None:
        raise PermissionDenied
    r = match[2]
    if request.method == "POST":
        try:
            answers = {k[1:]: v for k, v in request.POST.items() if k.startswith("a") and k[1:].isdigit()}
            services.sign(user=request.user, school=request.school, form=f, student=child,
                          decision=request.POST.get("decision", ""), answers=answers,
                          signed_name=request.POST.get("signed_name", ""), signature=request.POST.get("signature", ""),
                          request=request)
            messages.success(request, f"Thank you. Your answer for {child.first_name} has been sent to the school.")
            return redirect("consent:sign", pk=pk, student_pk=student_pk)
        except services.ConsentError as exc:
            messages.error(request, str(exc))
    return render(request, "consent/sign.html", {"f": f, "child": child, "r": r, "open": services.is_open(f),
                                                 "mine": r is None or r.guardian_user_id == request.user.pk})
