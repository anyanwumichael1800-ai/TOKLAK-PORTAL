from django.utils import timezone
from django.urls import reverse
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm
from apps.billing.services import credits_status

from . import control, imports, llm, services, tools
from .models import AIAction, AIConversation, ImportJob


def _own(request, pk):
    return get_object_or_404(AIConversation, pk=pk, school=request.school, user=request.user)


@require_perm("ai_workspace.view")
def home(request, pk=None):
    from .models import AIWorkspace
    convs = AIConversation.objects.filter(school=request.school, user=request.user)
    workspaces = AIWorkspace.objects.filter(school=request.school, user=request.user)
    ws = workspaces.filter(pk=request.GET.get("ws") or 0).first()
    conv = _own(request, pk) if pk else None
    if conv and conv.workspace_id:
        ws = conv.workspace
    if ws:
        convs = convs.filter(workspace=ws)
    return render(request, "ai/home.html", {
        "convs": convs[:30], "conv": conv, "workspaces": workspaces, "ws": ws,
        "msgs": conv.messages.filter(role__in=["user", "assistant"]) if conv else [],
        "actions": conv.actions.all() if conv else [],
        "configured": llm.enabled(), "credits": credits_status(request.user, request.school),
        "tool_names": [t["schema"]["function"]["description"] for n, t in tools.TOOLS.items()
                       if tools.allowed(request.membership, n)],
        "can_import": request.membership.has_perm("students.manage"),
        "can_settings": request.membership.has_perm("school.settings"),
        "whatsapp_staff": control.settings_for(request.school).whatsapp_staff,
    })


@require_perm("ai_workspace.view")
@require_POST
def send(request, pk=None):
    from .models import AIWorkspace
    ws = AIWorkspace.objects.filter(school=request.school, user=request.user, pk=request.POST.get("ws") or 0).first()
    conv = _own(request, pk) if pk else services.new_conversation(request.membership, workspace=ws)
    try:
        services.ask(membership=request.membership, conversation=conv, text=request.POST.get("text", ""),
                     document=request.FILES.get("document"), request=request)
    except services.AIError as exc:
        messages.error(request, str(exc))
    if getattr(conv, "navigate", ""):
        return redirect(conv.navigate)
    if not conv.messages.exists():
        conv.delete()
        return redirect("ai:home")
    return redirect("ai:conversation", pk=conv.pk)


@require_perm("ai_workspace.view")
@require_POST
def action(request, pk):
    a = get_object_or_404(AIAction, pk=pk, school=request.school, user=request.user)
    if request.POST.get("decision") == "confirm":
        try:
            a = services.confirm_action(membership=request.membership, action_id=a.pk, request=request)
            messages.success(request, (a.result or {}).get("message", "Done."))
        except services.AIError as exc:
            messages.error(request, str(exc))
    else:
        services.reject_action(membership=request.membership, action_id=a.pk)
        messages.info(request, "Cancelled. Nothing was changed.")
    return redirect("ai:conversation", pk=a.conversation_id)


@require_perm("ai_workspace.view")
@require_POST
def delete(request, pk):
    _own(request, pk).delete()
    return redirect("ai:home")


# ------------------------------------------------------------------ spreadsheet import

@require_perm("students.manage")
def import_home(request):
    if request.method == "POST":
        f = request.FILES.get("file")
        if not f:
            messages.error(request, "Choose a .csv or .xlsx file.")
            return redirect("ai:import_home")
        try:
            job = imports.upload(membership=request.membership, file=f, request=request)
        except imports.ImportError_ as exc:
            messages.error(request, str(exc))
            return redirect("ai:import_home")
        return redirect("ai:import_job", pk=job.pk)
    return render(request, "ai/import_home.html", {
        "jobs": ImportJob.objects.filter(school=request.school)[:20], "fields": imports.FIELDS})


@require_perm("students.manage")
def import_job(request, pk):
    job = get_object_or_404(ImportJob, pk=pk, school=request.school)
    if request.method == "POST":
        a = request.POST.get("action")
        try:
            if a == "preview":
                imports.build_preview(membership=request.membership, job=job,
                                      mapping={f: request.POST.get(f, "") for f, _, _ in imports.FIELDS})
            elif a == "execute":
                job = imports.execute(membership=request.membership, job_id=job.pk,
                                      include_duplicates=request.POST.get("include_duplicates") == "on",
                                      request=request)
                messages.success(request, f"Imported {job.results['created']} student(s).")
            elif a == "cancel":
                imports.cancel(membership=request.membership, job_id=job.pk)
                messages.info(request, "Import cancelled; the uploaded data was discarded.")
                return redirect("ai:import_home")
            else:
                raise Http404
        except imports.ImportError_ as exc:
            messages.error(request, str(exc))
        return redirect("ai:import_job", pk=job.pk)
    sample = job.rows[:5]
    return render(request, "ai/import_job.html", {
        "job": job, "fields": imports.FIELDS, "sample": sample,
        "cols": list(enumerate(job.headers)), "rows": (job.preview or {}).get("rows", [])[:500]})


# ------------------------------------------------------------------ JSON API for the on-screen assistant dock

def _action_json(a):
    return {"id": a.pk, "summary": a.summary, "steps": a.steps, "status": a.status, "auto": a.auto,
            "message": (a.result or {}).get("message", "") if a.status == AIAction.EXECUTED else "",
            "undo": a.can_undo}


def _follow_ups(a):
    ids = (a.result or {}).get("follow_up") or [] if isinstance(a.result, dict) else []
    return [_action_json(x) for x in AIAction.objects.filter(pk__in=ids, status=AIAction.PROPOSED).order_by("pk")]


@require_perm("ai_workspace.view")
@require_POST
def api_ask(request):
    import json

    from django.http import JsonResponse
    document, audio, heard = None, None, ""
    if request.content_type.startswith("multipart/"):
        body = {"text": request.POST.get("text", ""), "conversation": request.POST.get("conversation") or None}
        document = request.FILES.get("document")
        audio = request.FILES.get("audio")
    else:
        try:
            body = json.loads(request.body or b"{}")
        except ValueError:
            return JsonResponse({"error": "Bad request."}, status=400)
    cid = body.get("conversation")
    conv = AIConversation.objects.filter(pk=cid, school=request.school, user=request.user).first() if cid else None
    conv = conv or services.new_conversation(request.membership)
    text = str(body.get("text", ""))
    if audio is not None:
        from . import voice
        if services.in_cbt(request.membership):
            return JsonResponse({"conversation": conv.pk, "error": "Omega is paused while you're taking a CBT test."})
        try:
            heard = voice.transcribe(audio)
        except voice.VoiceError as exc:
            return JsonResponse({"conversation": conv.pk, "error": str(exc), "heard": ""})
        try:
            secs = float(request.POST.get("seconds") or 0)
        except ValueError:
            secs = 0
        voice.record(request.membership, "heard", secs or audio.size / 4000)
        text = heard
    try:
        reply, actions = services.ask(membership=request.membership, conversation=conv, text=text,
                                      document=document, spoken=audio is not None, request=request)
    except services.AIError as exc:
        return JsonResponse({"conversation": conv.pk, "error": str(exc), "heard": heard}, status=200)
    return JsonResponse({"conversation": conv.pk, "reply": reply.content, "message": reply.pk, "heard": heard,
                         "actions": [_action_json(a) for a in actions], "navigate": getattr(conv, "navigate", "")})


@require_perm("ai_workspace.view")
@require_POST
def api_speak(request, pk):
    """Omega reads one of ITS OWN replies aloud (MP3). Only replies in the person's own conversations."""
    from django.core.cache import cache
    from django.http import HttpResponse, JsonResponse

    from . import voice
    from .models import AIMessage
    msg = get_object_or_404(AIMessage, pk=pk, role="assistant", school=request.school,
                            conversation__user=request.user)
    if services.in_cbt(request.membership):
        return JsonResponse({"error": "Omega is paused during a CBT test."}, status=403)
    key = f"ai-speak:{request.user.pk}"
    used = cache.get(key, 0)
    if used >= 120:  # spoken replies per hour per person
        return JsonResponse({"error": "Voice replies are paused for a little while. Text still works."}, status=429)
    cache.set(key, used + 1, 3600)
    try:
        audio, words = voice.speak(msg.content, user=request.user)
    except voice.VoiceError as exc:
        return JsonResponse({"error": str(exc)}, status=502)
    voice.record(request.membership, "spoken", len(words) / 15)  # about 15 characters a second of speech
    resp = HttpResponse(audio, content_type="audio/mpeg")
    resp["Cache-Control"] = "private, no-store"
    return resp


@require_perm("ai_workspace.view")
@require_POST
def api_action(request, pk):
    import json

    from django.http import JsonResponse
    a = get_object_or_404(AIAction, pk=pk, school=request.school, user=request.user)
    try:
        decision = json.loads(request.body or b"{}").get("decision")
    except ValueError:
        decision = None
    if decision != "confirm":
        services.reject_action(membership=request.membership, action_id=a.pk)
        return JsonResponse({"ok": True, "message": "Cancelled. Nothing was changed."})
    try:
        a = services.confirm_action(membership=request.membership, action_id=a.pk, request=request)
    except services.AIError as exc:
        return JsonResponse({"ok": False, "error": str(exc)})
    url = a.result.get("url", "") if isinstance(a.result, dict) else ""
    return JsonResponse({"ok": True, "message": a.result.get("message", "Done."), "url": url if url.startswith("/") else "",
                         "undo": a.can_undo, "id": a.pk, "pending": _follow_ups(a)})


@require_perm("ai_workspace.view")
@require_POST
def api_undo(request, pk):
    from django.http import JsonResponse

    from . import control
    a = get_object_or_404(AIAction, pk=pk, school=request.school, user=request.user)
    try:
        msg = control.undo(membership=request.membership, action=a, request=request)
    except Exception as exc:  # noqa: BLE001 - explain why it can't be undone
        return JsonResponse({"ok": False, "error": str(exc)[:300]})
    return JsonResponse({"ok": True, "message": msg})


@require_perm("ai_workspace.view")
@require_POST
def undo(request, pk):
    from . import control
    a = get_object_or_404(AIAction, pk=pk, school=request.school, user=request.user)
    try:
        messages.success(request, control.undo(membership=request.membership, action=a, request=request))
    except Exception as exc:  # noqa: BLE001
        messages.error(request, str(exc)[:300])
    return redirect("ai:conversation", pk=a.conversation_id)


@require_perm("ai_workspace.view")
def api_chats(request):
    """The person's earlier chats, newest first, for the list inside the Omega window."""
    from django.http import JsonResponse
    from django.utils.timesince import timesince
    convs = AIConversation.objects.filter(school=request.school, user=request.user).order_by("-updated_at")[:40]
    return JsonResponse({"chats": [{"id": c.pk, "title": c.title or "Chat", "when": timesince(c.updated_at).split(",")[0]}
                                   for c in convs]})


@require_perm("ai_workspace.view")
def api_history(request, pk):
    from django.http import JsonResponse
    conv = _own(request, pk)
    def shown(x):  # hide the file text Omega read; show what the person typed
        text = x.content
        cut = text.find("\n\n[Below is ")
        return (text[:cut] + "\n📎 (file attached)") if cut >= 0 else text
    return JsonResponse({"messages": [{"role": x.role, "content": shown(x)}
                                      for x in conv.messages.filter(role__in=["user", "assistant"])][-30:],
                         "pending": [_action_json(a) for a in conv.actions.filter(status=AIAction.PROPOSED)]})



# ---------------------------------------------------------------- Omega's voice settings

@require_perm("ai_workspace.view")
def voice_settings(request):
    from django.contrib import messages

    from . import cloning, voice
    from .models import VoiceProfile
    prof, _ = VoiceProfile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        choice = request.POST.get("voice", "")
        if choice == "own" and prof.own_voice_id:
            prof.use_own = True
        elif choice in voice.PRESET_KEYS:
            prof.preset, prof.use_own = choice, False
        prof.save()
        messages.success(request, "Omega's voice saved.")
        return redirect("ai:voice_settings")
    return render(request, "ai/voice.html", {
        "prof": prof, "presets": voice.PRESETS, "can_clone": cloning.is_adult_member(request.membership),
        "clone_ready": cloning.enabled(), "consent": cloning.consent_text(request.user), "reading": cloning.READING,
        "min_seconds": cloning.MIN_SECONDS,
    })


@require_perm("ai_workspace.view")
@require_POST
def voice_preview(request, name):
    """A short sample of a preset voice (cached, so trying voices costs almost nothing)."""
    from django.core.cache import cache
    from django.http import Http404, HttpResponse, JsonResponse

    from . import voice
    if name not in voice.PRESET_KEYS and name != "own":
        raise Http404
    sample = "Hello! I'm Omega, your school assistant. How can I help you today?"
    if name == "own":
        prof = voice.profile_for(request.user)
        if not prof or not prof.own_voice_id:
            raise Http404
        from . import cloning
        try:
            audio = cloning.speak(prof.own_voice_id, sample)
        except voice.VoiceError as exc:
            return JsonResponse({"error": str(exc)}, status=502)
    else:
        key = f"omega-voice-sample:{name}"
        audio = cache.get(key)
        if audio is None:
            try:
                audio, _ = voice.speak(sample, voice=name)
            except voice.VoiceError as exc:
                return JsonResponse({"error": str(exc)}, status=502)
            cache.set(key, audio, 60 * 60 * 24 * 30)
    resp = HttpResponse(audio, content_type="audio/mpeg")
    resp["Cache-Control"] = "private, max-age=3600"
    return resp


@require_perm("ai_workspace.view")
@require_POST
def own_voice_create(request):
    from django.http import JsonResponse

    from . import cloning
    if request.POST.get("consent") != "yes":
        return JsonResponse({"ok": False, "error": "Please tick the box to confirm this is your own voice."})
    try:
        seconds = float(request.POST.get("seconds") or 0)
    except ValueError:
        seconds = 0
    rec = request.FILES.get("recording")
    if rec is None:
        return JsonResponse({"ok": False, "error": "No recording arrived. Please record again."})
    try:
        cloning.create(membership=request.membership, recording=rec, seconds=seconds, request=request)
    except cloning.CloneError as exc:
        return JsonResponse({"ok": False, "error": str(exc)})
    return JsonResponse({"ok": True})


@require_perm("ai_workspace.view")
@require_POST
def own_voice_delete(request):
    from django.contrib import messages

    from . import cloning
    cloning.delete(membership=request.membership, request=request)
    messages.success(request, "Your copied voice has been deleted.")
    return redirect("ai:voice_settings")



@require_perm("ai_workspace.view")
def workspaces(request):
    from .models import AIWorkspace
    if request.method == "POST":
        a = request.POST.get("action")
        if a == "delete":
            AIWorkspace.objects.filter(school=request.school, user=request.user, pk=request.POST.get("pk")).delete()
            messages.success(request, "Workspace deleted (its chats are kept).")
        else:
            name = request.POST.get("name", "").strip()[:80]
            if name:
                ws, _ = AIWorkspace.objects.update_or_create(
                    school=request.school, user=request.user, pk=request.POST.get("pk") or None,
                    defaults={"name": name, "notes": request.POST.get("notes", "")[:1000]})
                return redirect(f"{reverse('ai:home')}?ws={ws.pk}")
        return redirect("ai:workspaces")
    items = AIWorkspace.objects.filter(school=request.school, user=request.user)
    return render(request, "ai/workspaces.html", {"items": items})


@require_perm("ai_workspace.view")
def tasks(request):
    from .models import AITask, AITaskList
    lists = AITaskList.objects.filter(school=request.school, user=request.user).prefetch_related("tasks")
    if request.method == "POST":
        a = request.POST.get("action")
        if a == "from_message":
            from .models import AIMessage
            msg = get_object_or_404(AIMessage, pk=request.POST.get("message"), school=request.school,
                                    conversation__user=request.user, role="assistant")
            items = services.plan_lines(msg.content)
            if not items:
                messages.error(request, "That answer has no list to turn into tasks. Ask Omega for a step-by-step plan.")
                return redirect("ai:conversation", pk=msg.conversation_id)
            tl = AITaskList.objects.create(school=request.school, user=request.user,
                                           title=msg.conversation.title[:160], conversation=msg.conversation)
            AITask.objects.bulk_create([AITask(school=request.school, task_list=tl, text=t, position=i)
                                        for i, t in enumerate(items)])
            messages.success(request, f"Task list made with {len(items)} task(s).")
        elif a == "new_list":
            title = request.POST.get("title", "").strip()[:160]
            if title:
                AITaskList.objects.create(school=request.school, user=request.user, title=title)
        elif a == "add":
            tl = get_object_or_404(AITaskList, pk=request.POST.get("list"), school=request.school, user=request.user)
            text = request.POST.get("text", "").strip()[:300]
            if text:
                due = request.POST.get("due_on") or None
                AITask.objects.create(school=request.school, task_list=tl, text=text, due_on=due,
                                      position=tl.tasks.count())
        elif a == "toggle":
            t = get_object_or_404(AITask, pk=request.POST.get("task"), school=request.school,
                                  task_list__user=request.user)
            t.done_at = None if t.done_at else timezone.now()
            t.save(update_fields=["done_at", "updated_at"])
        elif a == "delete_list":
            AITaskList.objects.filter(pk=request.POST.get("list"), school=request.school, user=request.user).delete()
        return redirect("ai:tasks")
    return render(request, "ai/tasks.html", {"lists": lists, "today": timezone.localdate()})
