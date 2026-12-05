from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_perm
from apps.billing.services import credits_status

from . import imports, llm, services, tools
from .models import AIAction, AIConversation, ImportJob


def _own(request, pk):
    return get_object_or_404(AIConversation, pk=pk, school=request.school, user=request.user)


@require_perm("ai_workspace.view")
def home(request, pk=None):
    convs = AIConversation.objects.filter(school=request.school, user=request.user)[:30]
    conv = _own(request, pk) if pk else None
    return render(request, "ai/home.html", {
        "convs": convs, "conv": conv,
        "msgs": conv.messages.filter(role__in=["user", "assistant"]) if conv else [],
        "actions": conv.actions.all() if conv else [],
        "configured": llm.enabled(), "credits": credits_status(request.user, request.school),
        "tool_names": [t["schema"]["function"]["description"] for n, t in tools.TOOLS.items()
                       if tools.allowed(request.membership, n)],
        "can_import": request.membership.has_perm("students.manage"),
    })


@require_perm("ai_workspace.view")
@require_POST
def send(request, pk=None):
    conv = _own(request, pk) if pk else services.new_conversation(request.membership)
    try:
        services.ask(membership=request.membership, conversation=conv, text=request.POST.get("text", ""))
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
    return {"id": a.pk, "summary": a.summary, "steps": a.steps, "status": a.status}


@require_perm("ai_workspace.view")
@require_POST
def api_ask(request):
    import json

    from django.http import JsonResponse
    document = None
    if request.content_type.startswith("multipart/"):
        body = {"text": request.POST.get("text", ""), "conversation": request.POST.get("conversation") or None}
        document = request.FILES.get("document")
    else:
        try:
            body = json.loads(request.body or b"{}")
        except ValueError:
            return JsonResponse({"error": "Bad request."}, status=400)
    cid = body.get("conversation")
    conv = AIConversation.objects.filter(pk=cid, school=request.school, user=request.user).first() if cid else None
    conv = conv or services.new_conversation(request.membership)
    try:
        reply, actions = services.ask(membership=request.membership, conversation=conv, text=str(body.get("text", "")),
                                      document=document)
    except services.AIError as exc:
        return JsonResponse({"conversation": conv.pk, "error": str(exc)}, status=200)
    return JsonResponse({"conversation": conv.pk, "reply": reply.content, "actions": [_action_json(a) for a in actions],
                         "navigate": getattr(conv, "navigate", "")})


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
    return JsonResponse({"ok": True, "message": a.result.get("message", "Done."), "url": url if url.startswith("/") else ""})


@require_perm("ai_workspace.view")
def api_history(request, pk):
    from django.http import JsonResponse
    conv = _own(request, pk)
    return JsonResponse({"messages": [{"role": x.role, "content": x.content}
                                      for x in conv.messages.filter(role__in=["user", "assistant"])][-30:],
                         "pending": [_action_json(a) for a in conv.actions.filter(status=AIAction.PROPOSED)]})
