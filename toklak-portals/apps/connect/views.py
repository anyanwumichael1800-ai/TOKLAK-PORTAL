from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.academics.models import SchoolClass
from apps.accounts.decorators import require_perm, school_required
from apps.accounts.models import User

from . import services
from .models import Announcement, Conversation, Message, MessageReport


def _common(request):
    m = request.membership
    return {"can_post": m.has_perm("announcements.post"), "can_moderate": m.has_perm("connect.moderate"),
            "open_reports": MessageReport.objects.filter(school=request.school, status=MessageReport.OPEN).count()
            if m.has_perm("connect.moderate") else 0,
            "pending_requests": services.requests_for(request.user, request.school).count()}


@school_required
def home(request):
    rows = services.inbox(request.user, request.school)
    return render(request, "connect/inbox.html", {"rows": rows, "tab": "inbox", **_common(request)})


@school_required
def new_conversation(request):
    people = services.contacts(request.user, request.school)
    to = request.GET.get("to") or request.POST.get("to")
    if request.method == "POST":
        recipient = User.objects.filter(pk=to or 0).first()
        try:
            if recipient is None:
                raise services.ConnectError("Choose who to message.")
            convo = services.start_conversation(sender=request.user, school=request.school, recipient=recipient,
                                                body=request.POST.get("body", ""),
                                                subject=request.POST.get("subject", ""), request=request)
        except services.ConnectError as exc:
            messages.error(request, str(exc))
        else:
            return redirect("connect:conversation", pk=convo.pk)
    q = request.GET.get("q", "").strip()
    if q:
        people = people.filter(full_name__icontains=q)
    return render(request, "connect/new.html", {"people": people[:200], "to": to, "q": q, "tab": "inbox",
                                                **_common(request)})


def _readable(request, pk):
    convo = get_object_or_404(Conversation.objects.select_related("school_class"), pk=pk, school=request.school)
    if not services.can_read(request.user, convo):
        raise Http404
    return convo


def _thread_ctx(request, convo, after=0):
    msgs = list(convo.messages.filter(pk__gt=after).select_related("sender").prefetch_related("attachments__file"))
    reported = set(MessageReport.objects.filter(message__conversation=convo, reporter=request.user)
                   .values_list("message_id", flat=True))
    others = [p for p in convo.participants.exclude(user=request.user).select_related("user")]
    from .models import ConnectSettings
    no_receipts = set(ConnectSettings.objects.filter(school=request.school, read_receipts=False)
                      .values_list("user_id", flat=True))
    receipts_on = request.user.pk not in no_receipts
    seen_at = None if convo.kind == Conversation.CLASS_GROUP or not receipts_on else max(
        (p.last_read_at for p in others if p.last_read_at and p.user_id not in no_receipts), default=None)
    group_seen = None
    if convo.kind == Conversation.CLASS_GROUP and receipts_on and msgs and msgs[-1].sender_id == request.user.pk:
        group_seen = sum(1 for p in others if p.last_read_at and p.last_read_at >= msgs[-1].created_at
                         and p.user_id not in no_receipts)
    return {"convo": convo, "msgs": msgs, "reported": reported, "seen_at": seen_at, "group_seen": group_seen,
            "others": [p.user for p in others], "last_id": msgs[-1].pk if msgs else after}


@school_required
def conversation(request, pk):
    convo = _readable(request, pk)
    group = convo.kind == Conversation.CLASS_GROUP
    if request.method == "POST":
        if request.POST.get("action") == "group_settings" and group:
            cls = convo.school_class
            if not (cls.class_teacher_id == request.user.pk or request.membership.has_perm("connect.moderate")):
                raise Http404
            convo.parents_can_post = request.POST.get("parents_can_post") == "on"
            convo.save(update_fields=["parents_can_post", "updated_at"])
            messages.success(request, "Group settings saved.")
            return redirect("connect:conversation", pk=pk)
        try:
            services.send_message(sender=request.user, conversation=convo, body=request.POST.get("body", ""),
                                  files=request.FILES.getlist("files"), voice=request.FILES.get("voice"),
                                  request=request)
        except services.ConnectError as exc:
            messages.error(request, str(exc))
        return redirect("connect:conversation", pk=pk)
    services.mark_read(request.user, convo)
    ctx = _thread_ctx(request, convo)
    ctx.update(group=group, can_send=services.can_post_in_group(request.user, convo) if group else True,
               members=len(services.group_members(convo)) if group else None,
               can_configure=group and (convo.school_class.class_teacher_id == request.user.pk
                                        or request.membership.has_perm("connect.moderate")),
               tab="inbox", **_common(request))
    from . import calls
    ctx.update(calls_enabled=calls.enabled() and not group, active_call=calls.current_room(convo) if not group else None)
    return render(request, "connect/conversation.html", ctx)


@school_required
def poll(request, pk):
    """Near-live updates: returns new messages after ?after=<id> as HTML."""
    convo = _readable(request, pk)
    try:
        after = int(request.GET.get("after", "0"))
    except ValueError:
        after = 0
    ctx = _thread_ctx(request, convo, after)
    if ctx["msgs"]:
        services.mark_read(request.user, convo)
    html = render(request, "connect/_messages.html", ctx).content.decode()
    from django.http import JsonResponse
    return JsonResponse({"html": html, "last_id": ctx["last_id"]})


@school_required
@require_POST
def report(request, pk):
    msg = get_object_or_404(Message, pk=pk, school=request.school)
    if not services.can_read(request.user, msg.conversation):
        raise Http404
    try:
        services.report_message(reporter=request.user, message=msg, reason=request.POST.get("reason", ""),
                                request=request)
        messages.success(request, "Thanks. The school's moderators will review this message.")
    except services.ConnectError as exc:
        messages.error(request, str(exc))
    return redirect("connect:conversation", pk=msg.conversation_id)


@require_perm("connect.moderate")
def reports(request):
    if request.method == "POST":
        rep = get_object_or_404(MessageReport, pk=request.POST.get("report"), school=request.school)
        try:
            services.resolve_report(moderator_membership=request.membership, report=rep,
                                    hide=request.POST.get("action") == "hide", note=request.POST.get("note", ""),
                                    request=request)
            messages.success(request, "Done.")
        except services.ConnectError as exc:
            messages.error(request, str(exc))
        return redirect("connect:reports")
    open_reports = MessageReport.objects.filter(school=request.school, status=MessageReport.OPEN).select_related(
        "message__sender", "reporter", "message__conversation")
    items = []
    for r in open_reports:
        before = list(r.message.conversation.messages.filter(created_at__lt=r.message.created_at)
                      .select_related("sender").order_by("-created_at")[:3])[::-1]
        items.append({"r": r, "context": before})
    return render(request, "connect/reports.html", {"items": items, "tab": "reports", **_common(request)})


# ---------------------------------------------------------------- announcements

@school_required
def announcements(request):
    return render(request, "connect/announcements.html", {
        "items": services.visible_announcements(request.user, request.school)[:50],
        "sent": Announcement.objects.filter(school=request.school, author=request.user)[:20]
        if request.membership.has_perm("announcements.post") else [],
        "tab": "announcements", **_common(request)})


@school_required
def announcement(request, pk):
    a = get_object_or_404(Announcement, pk=pk, school=request.school)
    if not (a.recipients.filter(pk=request.user.pk).exists() or a.author_id == request.user.pk
            or request.membership.has_perm("announcements.post")):
        raise Http404
    return render(request, "connect/announcement.html", {"a": a, "tab": "announcements",
                                                         "count": a.recipients.count(), **_common(request)})


@require_perm("announcements.post")
def compose(request):
    classes = SchoolClass.objects.filter(school=request.school, is_active=True)
    data = request.POST if request.method == "POST" else None
    from apps.notifications.models import MessageTemplate
    ctx = {"classes": classes, "audiences": Announcement.AUDIENCE_CHOICES, "tab": "compose", **_common(request),
           "msg_templates": MessageTemplate.objects.filter(school=request.school)}
    if data is None:
        return render(request, "connect/compose.html", ctx)
    title = data.get("title", "").strip()
    body = services.normalise(data.get("body", ""))
    audience = data.get("audience", "")
    class_ids = [int(x) for x in data.getlist("classes") if x.isdigit()]
    ctx.update(title=title, body=body, audience=audience, class_ids=class_ids)
    if audience not in dict(Announcement.AUDIENCE_CHOICES) or not title or not body:
        messages.error(request, "Fill in the title, message and audience.")
        return render(request, "connect/compose.html", ctx)
    if data.get("step") == "edit":
        return render(request, "connect/compose.html", ctx)
    if data.get("step") == "send":
        try:
            a = services.send_announcement(membership=request.membership, title=title, body=body,
                                           audience=audience, class_ids=class_ids,
                                           confirmed_fingerprint=data.get("fingerprint", ""), request=request)
        except services.ConnectError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Sent to {a.recipients.count()} people.")
            return redirect("connect:announcement", pk=a.pk)
    # Preview / re-confirm: show exactly who receives what.
    recipients = services.resolve_audience(request.school, audience, class_ids)
    by_role = {}
    for u in recipients:
        mem = services.membership_of(u, request.school)
        label = mem.role.name if mem else "Other"
        by_role[label] = by_role.get(label, 0) + 1
    ctx.update(preview=True, recipients=sorted(recipients, key=lambda u: u.full_name)[:100],
               total=len(recipients), by_role=sorted(by_role.items()),
               fingerprint=services.fingerprint(title, body, recipients),
               chosen_classes=classes.filter(pk__in=class_ids))
    return render(request, "connect/compose.html", ctx)



@school_required
@require_POST
def call_start(request, pk):
    from . import calls
    convo = _readable(request, pk)
    try:
        calls.start(user=request.user, conversation=convo, request=request)
    except calls.CallError as exc:
        messages.error(request, str(exc))
        return redirect("connect:conversation", pk=pk)
    return redirect("connect:call_join", pk=pk)


@school_required
def call_join(request, pk):
    from apps.core.middleware import CSP

    from . import calls
    convo = _readable(request, pk)
    room = calls.current_room(convo)
    if room is None or not convo.participants.filter(user=request.user).exists():
        messages.info(request, "There's no active call here. Start one from the conversation.")
        return redirect("connect:conversation", pk=pk)
    try:
        token = calls.token_for(user=request.user, room=room)
    except calls.CallError as exc:
        messages.error(request, str(exc))
        return redirect("connect:conversation", pk=pk)
    resp = render(request, "connect/call.html", {"convo": convo, "src": f"{room.url}?t={token}", "room": room})
    resp["Content-Security-Policy"] = CSP.replace("default-src 'self'", "default-src 'self'; frame-src https://*.daily.co")
    resp["Permissions-Policy"] = ('camera=(self "https://*.daily.co"), microphone=(self "https://*.daily.co"), '
                                  'display-capture=(self "https://*.daily.co"), autoplay=(self "https://*.daily.co")')
    resp["Cache-Control"] = "no-store"
    return resp



@school_required
def search(request):
    q = request.GET.get("q", "").strip()
    return render(request, "connect/search.html", {"q": q, "results": services.search(request.user, request.school, q),
                                                   "tab": "search", **_common(request)})


@school_required
def requests_view(request):
    from .models import Participant
    if request.method == "POST":
        p = get_object_or_404(Participant, pk=request.POST.get("p"), user=request.user, school=request.school)
        try:
            services.decide_request(user=request.user, participant=p, accept=request.POST.get("action") == "accept",
                                    request=request)
            if request.POST.get("action") == "accept":
                return redirect("connect:conversation", pk=p.conversation_id)
            messages.success(request, "Declined. They can't message you here; they can still contact the office.")
        except services.ConnectError as exc:
            messages.error(request, str(exc))
        return redirect("connect:requests")
    rows = []
    for p in services.requests_for(request.user, request.school):
        c = p.conversation
        rows.append({"p": p, "c": c, "from": [x.user for x in c.participants.exclude(user=request.user)
                                              .select_related("user")],
                     "first": c.messages.order_by("created_at").first()})
    return render(request, "connect/requests.html", {"rows": rows, "tab": "requests", **_common(request)})


@school_required
def chat_settings(request):
    st = services.chat_settings(request.user, request.school)
    staff = services.is_staff_member(request.membership)
    if request.method == "POST":
        st.read_receipts = request.POST.get("read_receipts") == "1"
        st.message_requests = staff and request.POST.get("message_requests") == "1"
        st.save()
        messages.success(request, "Chat settings saved.")
        return redirect("connect:settings")
    return render(request, "connect/settings.html", {"st": st, "staff": staff, "tab": "settings", **_common(request)})
