"""Pages for Omega's settings, learned lessons, batch admission forms and the morning briefing."""
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm
from apps.core import audit

from . import batch, briefing, control
from .models import BatchJob, OmegaLesson, OmegaSettings


@require_perm("school.settings")
def omega_settings(request):
    s = OmegaSettings.for_school(request.school)
    if request.method == "POST":
        s.instructions = (request.POST.get("instructions") or "").strip()[:3000]
        s.trusted_tools = [t for t in request.POST.getlist("trusted") if t in control.TRUSTABLE]
        s.briefing_on = request.POST.get("briefing_on") == "1"
        try:
            s.briefing_hour = min(12, max(5, int(request.POST.get("briefing_hour") or 7)))
        except ValueError:
            s.briefing_hour = 7
        s.briefing_email = request.POST.get("briefing_email") == "1"
        s.warnings_on = request.POST.get("warnings_on") == "1"
        s.whatsapp_staff = request.POST.get("whatsapp_staff") == "1"
        s.updated_by = request.user
        s.save()
        lesson = (request.POST.get("new_lesson") or "").strip()[:300]
        if lesson:
            OmegaLesson.objects.create(school=request.school, text=lesson, created_by=request.user)
        audit.record("ai.settings_changed", request=request, school=request.school, target=s,
                     summary=f"Omega settings changed (trusted tasks: {', '.join(s.trusted_tools) or 'none'})")
        messages.success(request, "Omega's settings are saved.")
        return redirect("ai:settings")
    return render(request, "ai/settings.html", {
        "s": s, "trustable": control.TRUSTABLE.items(), "lessons": OmegaLesson.objects.filter(school=request.school,
                                                                                            active=True)[:100],
        "hours": range(5, 13)})


@require_perm("school.settings")
@require_POST
def delete_lesson(request, pk):
    lesson = get_object_or_404(OmegaLesson, pk=pk, school=request.school)
    lesson.active = False
    lesson.save(update_fields=["active", "updated_at"])
    audit.record("ai.lesson_removed", request=request, school=request.school, target=lesson,
                 summary=f"Omega will forget: {lesson.text[:100]}")
    messages.success(request, "Omega will no longer use that.")
    return redirect("ai:settings")


def _classes(request):
    from apps.academics.access import visible_classes
    return visible_classes(request.membership).filter(is_active=True).order_by("level_order", "name")


@require_perm("students.manage")
def batch_home(request):
    import datetime
    if request.method == "POST":
        try:
            year = int(request.POST.get("admission_year") or 0) or None
        except ValueError:
            year = None
        cls = request.POST.get("class_id") or None
        if cls and not _classes(request).filter(pk=cls).exists():
            cls = None
        wants_json = request.headers.get("x-requested-with") == "fetch"
        try:
            job = batch.start(membership=request.membership, uploads=request.FILES.getlist("forms"),
                              class_id=int(cls) if cls else None, admission_year=year,
                              more_coming=request.POST.get("more") == "1")
        except Exception as exc:  # noqa: BLE001 - BatchError / FileRejected: show the reason
            if wants_json:
                return JsonResponse({"ok": False, "error": str(exc)})
            messages.error(request, str(exc))
            return redirect("ai:batch")
        if wants_json:
            return JsonResponse({"ok": True, "url": reverse("ai:batch_review", args=[job.pk]),
                                 "add": reverse("ai:batch_add", args=[job.pk]), "count": len(job.files)})
        return redirect("ai:batch_review", pk=job.pk)
    jobs = BatchJob.objects.filter(school=request.school, user=request.user)[:10]
    from apps.billing.services import credits_status
    cr = credits_status(request.user, request.school)
    return render(request, "ai/batch_home.html", {"classes": _classes(request), "jobs": jobs,
                                                  "this_year": datetime.date.today().year,
                                                  "max_forms": batch.MAX_FORMS, "chunk": batch.CHUNK,
                                                  "credits_left": cr["school_left"] + cr["personal_left"]})


@require_perm("students.manage")
@require_POST
def batch_add(request, pk):
    """The next group of photos (the page sends big batches 10 at a time)."""
    job = get_object_or_404(BatchJob, pk=pk, school=request.school)
    try:
        job = batch.add_files(membership=request.membership, job=job, uploads=request.FILES.getlist("forms"))
    except Exception as exc:  # noqa: BLE001 - BatchError / FileRejected: show the reason
        return JsonResponse({"ok": False, "error": str(exc)[:300]})
    return JsonResponse({"ok": True, "count": len(job.files)})


@require_perm("students.manage")
@require_POST
def batch_register_part(request, pk):
    """Register the next REGISTER_CHUNK forms of a saved batch. The page calls this until nothing is left."""
    job = get_object_or_404(BatchJob, pk=pk, school=request.school)
    todo = [i for i, r in enumerate(job.rows) if batch._pending(r)][:batch.REGISTER_CHUNK]
    if job.status == BatchJob.DONE or not todo:  # finished already (e.g. the last part was sent twice)
        res = job.results or {}
        return JsonResponse({"ok": True, "remaining": 0, "registered": len(res.get("registered", [])),
                             "updated": len(res.get("updated", [])), "errors": res.get("errors", [])[-5:]})
    try:
        res = batch.register(membership=request.membership, job=job, rows=job.rows, request=request,
                             save_health=bool((job.results or {}).get("save_health")), indexes=todo)
    except batch.BatchError as exc:
        return JsonResponse({"ok": False, "error": str(exc)})
    return JsonResponse({"ok": True, "remaining": res["remaining"], "registered": len(res["registered"]),
                         "updated": len(res["updated"]), "errors": res["errors"][-5:]})


@require_perm("students.manage")
def batch_review(request, pk):
    job = get_object_or_404(BatchJob, pk=pk, school=request.school)
    if request.method == "POST":
        do = request.POST.get("do")
        if do == "set_year":
            try:
                messages.success(request, batch.setup_year_now(request.membership, request=request))
            except Exception as exc:  # noqa: BLE001 - BatchError / SetupError
                messages.error(request, str(exc))
            return redirect("ai:batch_review", pk=job.pk)
        rows = batch.rows_from_post(job, request.POST)
        allowed = set(_classes(request).values_list("pk", flat=True))
        for r in rows:
            cid = str((r or {}).get("class_id") or "")
            if r and cid and not cid.startswith(("new:", "asis:")) and (not cid.isdigit() or int(cid) not in allowed):
                r["class_id"] = ""
        grp = request.POST.get("grp", "")
        if grp:  # one tap settles every form in a group of the same written class
            do = "group"
            choice, _, csv = grp.rpartition("|")
            idxs = {int(x) for x in csv.split(",") if x.isdigit()}
            ok = choice.startswith(("new:", "asis:")) or (choice.isdigit() and int(choice) in allowed)
            if ok:
                for i in idxs:
                    if i < len(rows) and rows[i]:
                        rows[i]["class_id"] = choice
            do = "recheck"
        if do == "save":  # the page then registers part by part with batch_register_part
            for r in rows:
                if r:
                    r.pop("error", None)
            job.rows = rows
            prev = {k: v for k, v in (job.results or {}).items() if k != "final"}
            job.results = dict(prev, save_health=request.POST.get("save_health") == "1")
            job.save(update_fields=["rows", "results", "updated_at"])
            from apps.academics.access import current_year
            if current_year(request.school) is None and any(
                    batch._pending(r) and (r.get("class_id") or job.class_id) for r in rows):
                return JsonResponse({"ok": False, "error": "No school year is set, so students can't be put in "
                                     "classes. Tap “Set the school year now” at the top of this page first."})
            return JsonResponse({"ok": True, "todo": sum(1 for r in rows if batch._pending(r)),
                                 "part": reverse("ai:batch_register_part", args=[job.pk])})
        if do == "recheck":
            for r in rows:
                if r:
                    r["warnings"] = batch.check_row(request.school, r)
            job.rows = rows
            job.save(update_fields=["rows", "updated_at"])
            if not grp:
                messages.info(request, "Checked again with your changes.")
            return redirect("ai:batch_review", pk=job.pk)
        try:
            res = batch.register(membership=request.membership, job=job, rows=rows, request=request,
                                 save_health=request.POST.get("save_health") == "1")
        except batch.BatchError as exc:
            messages.error(request, str(exc))
            return redirect("ai:batch_review", pk=job.pk)
        if res["registered"] or res.get("updated"):
            messages.success(request, f"Registered {len(res['registered'])} student(s)"
                             + (f", updated {len(res['updated'])}" if res.get("updated") else "")
                             + (f"; health details saved for {res['health_saved']}" if res.get("health_saved") else "")
                             + ".")
        for e in res["errors"][:10]:
            messages.error(request, e)
        return redirect("ai:batch_review", pk=job.pk)
    rows = [(i, f, job.rows[i] if i < len(job.rows) else None) for i, f in enumerate(job.files)]
    from apps.academics.access import current_year
    from apps.students.models import Student
    read = [r for _, _, r in rows if r]
    plain = [r for _, _, r in rows]
    fam = batch.family_notes(plain)
    dups = {i: Student.objects.filter(pk=r["dup_id"], school=request.school).first()
            for i, _, r in rows if r and r.get("dup_id")}
    groups = batch.class_groups(request.school, request.membership, plain, job.class_id) if not job.class_id else []
    for g in groups:  # what the group is set to now (all its forms the same) or ''
        now = {str(plain[i].get("class_id") or "") for i in g["rows"]}
        g["current"] = now.pop() if len(now) == 1 else ""
        g["current_name"] = batch.class_name_for(request.school, g["current"])
        g["rows_csv"] = ",".join(str(i) for i in g["rows"])
    done = job.status == BatchJob.DONE
    results = job.results or {}
    reg_ids = [x["id"] for x in results.get("registered", []) + results.get("updated", [])]
    done_classes, invite_prompt = [], ""
    if reg_ids:
        from apps.academics.models import SchoolClass
        yr = current_year(request.school)
        if yr:
            done_classes = list(SchoolClass.objects.filter(
                school=request.school, enrollments__student_id__in=reg_ids, enrollments__academic_year=yr,
                enrollments__status="active").distinct())
        names = ", ".join(x["name"] for x in (results.get("registered", []) + results.get("updated", []))[:30])
        invite_prompt = (f"Send FamilyLink invitations to the parents/guardians of these students I just registered "
                         f"from admission forms: {names}. Skip any parent who is already invited or has no phone "
                         f"or email, and tell me who was skipped.")
    return render(request, "ai/batch_review.html", {
        "no_year": current_year(request.school) is None,
        "can_set_year": request.membership.has_perm("academics.manage"),
        "job": job, "rows": rows, "classes": _classes(request), "fields": batch.FIELDS,
        "unread": [i for i, f, r in rows if not r], "groups": groups, "family": fam, "dups": dups,
        "same_child": batch.same_child_notes(plain),
        "summary": batch.summary(request.school, plain, job.class_id) if read and not done else None,
        "has_health": any(any((r.get("health") or {}).values()) for r in read),
        "can_health": request.membership.has_perm("health.manage"),
        "done": done, "results": results, "reg_ids": reg_ids, "done_classes": done_classes,
        "invite_prompt": invite_prompt})


@require_perm("students.manage")
@require_POST
def batch_read(request, pk, n):
    job = get_object_or_404(BatchJob, pk=pk, school=request.school)
    try:
        row = batch.read_one(membership=request.membership, job=job, n=n)
    except Exception as exc:  # noqa: BLE001 - shown next to that form
        return JsonResponse({"ok": False, "error": str(exc)[:300]})
    return JsonResponse({"ok": True, "row": row})


@require_perm("dashboard.view")
def briefing_page(request):
    """Everyone sees only the items their own role covers."""
    return render(request, "ai/briefing.html", {"items": briefing.build(request.membership),
                                                "greeting": briefing.greeting()})


@require_perm("school.settings")
def school_setup(request):
    """The guided 'Set up my school with Omega' page. Answers become one setup proposal to confirm."""
    from . import setup, tools
    from .models import AIConversation
    cal = setup.nigerian_calendar()
    if request.method == "POST":
        try:
            spec = setup.spec_from_form(request.POST)
            out = tools.TOOLS["setup_school"]["fn"](request.membership, **spec)
        except Exception as exc:  # noqa: BLE001 - SetupError / ToolError: show the reason, keep their answers
            messages.error(request, str(exc))
            return render(request, "ai/setup.html", _setup_ctx(request, cal, request.POST))
        conv = AIConversation.objects.create(school=request.school, user=request.user, title="School setup")
        from .models import AIAction
        AIAction.objects.create(school=request.school, conversation=conv, user=request.user, tool="setup_school",
                                args=out["args"], summary=out["summary"], steps=[])
        messages.info(request, "Here is your setup. Read it, then press Confirm to create everything.")
        return redirect("ai:conversation", pk=conv.pk)
    return render(request, "ai/setup.html", _setup_ctx(request, cal, None))


def _setup_ctx(request, cal, post):
    from . import setup
    school = request.school
    groups = [(g, label, setup.COMMON_SUBJECTS[g]) for g, label in (
        ("nursery", "Nursery"), ("primary", "Primary"), ("jss", "Junior secondary (JSS)"),
        ("sss", "Senior secondary (SS)"))]
    return {"cal": cal, "groups": groups, "core": setup.CORE, "post": post, "school": school,
            "grading_choices": [(k, v[0]) for k, v in setup.GRADING_CHOICES.items()],
            "days": [("mon", "Mon"), ("tue", "Tue"), ("wed", "Wed"), ("thu", "Thu"), ("fri", "Fri"), ("sat", "Sat")]}


@require_perm("school.settings")
def setup_done(request):
    from . import setup
    return render(request, "ai/setup_done.html", {"steps": setup.next_steps(request.school)})


@require_perm("dashboard.view")
@require_POST
def onboarding_mark(request):
    from . import onboarding
    what = request.POST.get("what", "")
    try:
        onboarding.mark(request.membership, what)
    except ValueError:
        return JsonResponse({"ok": False}, status=400)
    if request.headers.get("x-requested-with") == "fetch":
        return JsonResponse({"ok": True})
    nxt = request.POST.get("next") or ""
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "dashboard:home")


@require_perm("dashboard.view")
def omega_help(request):
    from . import onboarding, prompts
    m = request.membership
    st = onboarding.state_for(m)
    return render(request, "ai/help.html", {
        "areas": onboarding.help_areas(m), "ai_on": m.has_perm("ai_workspace.view"),
        "attach": prompts.purposes_for(m), "tips_hidden": bool(st and st.tips_hidden)})
