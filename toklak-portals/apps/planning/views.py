import datetime

from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.academics.access import teacher_class_ids, visible_classes
from apps.academics.models import ClassSubject, SchoolClass, Subject
from apps.accounts.decorators import require_perm

from . import services
from .models import DAYS, LessonNote, Period


def _time(v):
    try:
        return datetime.time.fromisoformat(v)
    except (TypeError, ValueError) as exc:
        raise services.PlanningError("Times must look like 08:00.") from exc


@require_perm("academics.view")
def timetable(request):
    m = request.membership
    manage = m.has_perm("academics.manage")
    classes = list(visible_classes(m).filter(is_active=True))
    cls = None
    if request.GET.get("class"):
        cls = next((c for c in classes if str(c.pk) == request.GET["class"]), None)
        if cls is None:
            raise Http404
    if request.method == "POST":
        if not manage:
            raise PermissionDenied
        try:
            if request.POST.get("action") == "period":
                services.add_period(membership=m, name=request.POST.get("name", ""),
                                    start_time=_time(request.POST.get("start")), end_time=_time(request.POST.get("end")),
                                    is_break=request.POST.get("is_break") == "on", request=request)
                messages.success(request, "Period added.")
            elif request.POST.get("action") == "remove_period":
                Period.objects.filter(school=request.school, pk=request.POST.get("period")).delete()
                messages.success(request, "Period removed.")
            else:
                cls = get_object_or_404(SchoolClass, pk=request.POST.get("class"), school=request.school)
                cs_id = request.POST.get("class_subject") or ""
                cs = get_object_or_404(ClassSubject, pk=cs_id, school_class=cls) if cs_id.isdigit() else None
                services.set_slot(membership=m, school_class=cls, day=int(request.POST.get("day", -1)),
                                  period=get_object_or_404(Period, pk=request.POST.get("period"), school=request.school),
                                  class_subject=cs, label=request.POST.get("label", ""),
                                  room=request.POST.get("room", ""), request=request)
                messages.success(request, "Timetable updated.")
        except (services.PlanningError, ValueError) as exc:
            messages.error(request, str(exc))
        return redirect(f"{request.path}?class={cls.pk}" if cls else request.path)
    ctx = {"classes": classes, "cls": cls, "manage": manage, "days": DAYS[:5] if not request.GET.get("sat") else DAYS,
           "periods": list(Period.objects.filter(school=request.school))}
    if cls:
        periods, slots = services.grid_for_class(cls)
        ctx["grid"] = [{"period": p, "cells": [{"day": d, "slot": slots.get((d, p.pk))} for d, _ in ctx["days"]]}
                       for p in periods]
        ctx["subjects"] = cls.class_subjects.select_related("subject", "teacher")
    else:
        week = services.teacher_week(request.user, request.school)
        ctx["mine"] = [(label, week.get(d, [])) for d, label in DAYS if week.get(d) or d < 5]
    return render(request, "planning/timetable.html", ctx)


class NoteForm(forms.ModelForm):
    class Meta:
        model = LessonNote
        fields = ["school_class", "subject", "week_starting", "topic", "objectives", "materials", "content",
                  "activities", "evaluation", "assignment"]
        widgets = {"week_starting": forms.DateInput(attrs={"type": "date"}),
                   **{f: forms.Textarea(attrs={"rows": 3}) for f in
                      ("objectives", "materials", "activities", "evaluation", "assignment")},
                   "content": forms.Textarea(attrs={"rows": 7})}
        labels = {"week_starting": "Week (any day in it)", "school_class": "Class"}

    def __init__(self, *args, membership, **kwargs):
        super().__init__(*args, **kwargs)
        school = membership.school
        if membership.has_perm("academics.manage"):
            self.fields["school_class"].queryset = SchoolClass.objects.filter(school=school, is_active=True)
            self.fields["subject"].queryset = Subject.objects.filter(school=school)
        else:
            taught = ClassSubject.objects.filter(school=school, teacher=membership.user)
            self.fields["school_class"].queryset = SchoolClass.objects.filter(pk__in=taught.values("school_class"))
            self.fields["subject"].queryset = Subject.objects.filter(pk__in=taught.values("subject"))


def _notes_for(m):
    qs = LessonNote.objects.filter(school=m.school).select_related("teacher", "school_class", "subject")
    if m.has_perm("lessonnotes.review"):
        return qs
    return qs.filter(teacher=m.user)


@require_perm("academics.view")
def notes(request):
    m = request.membership
    qs = _notes_for(m)
    status = request.GET.get("status", "")
    if status:
        qs = qs.filter(status=status)
    return render(request, "planning/notes.html", {
        "notes": qs[:200], "status": status, "statuses": LessonNote.STATUS,
        "can_write": m.has_perm("academics.manage") or bool(teacher_class_ids(m.user, m.school)),
        "reviewer": m.has_perm("lessonnotes.review"),
        "waiting": qs.filter(status=LessonNote.SUBMITTED).count() if m.has_perm("lessonnotes.review") else 0})


@require_perm("academics.view")
def note_edit(request, pk=None):
    m = request.membership
    note = get_object_or_404(LessonNote, pk=pk, school=request.school, teacher=request.user) if pk else None
    if note and not note.editable:
        messages.error(request, "Submitted or approved lesson notes can't be edited.")
        return redirect("planning:note", pk=note.pk)
    form = NoteForm(request.POST or None, instance=note, membership=m,
                    initial=None if note else {"week_starting": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        try:
            n = services.save_note(membership=m, data=form.cleaned_data, instance=note, request=request)
        except services.PlanningError as exc:
            form.add_error(None, str(exc))
        else:
            if request.POST.get("submit_now"):
                services.submit(membership=m, note=n, request=request)
                messages.success(request, "Saved and submitted for vetting.")
            else:
                messages.success(request, "Draft saved.")
            return redirect("planning:note", pk=n.pk)
    return render(request, "planning/note_form.html", {"form": form, "note": note})


@require_perm("academics.view")
def note(request, pk):
    m = request.membership
    n = get_object_or_404(_notes_for(m), pk=pk)
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a == "submit":
                services.submit(membership=m, note=n, request=request)
                messages.success(request, "Submitted for vetting.")
            elif a in ("approve", "return"):
                services.review(membership=m, note=n, approve=a == "approve", comment=request.POST.get("comment", ""),
                                request=request)
                messages.success(request, "Approved." if a == "approve" else "Returned to the teacher.")
        except services.PlanningError as exc:
            messages.error(request, str(exc))
        return redirect("planning:note", pk=pk)
    return render(request, "planning/note.html", {"n": n, "mine": n.teacher_id == m.user_id,
                                                  "reviewer": m.has_perm("lessonnotes.review")})
