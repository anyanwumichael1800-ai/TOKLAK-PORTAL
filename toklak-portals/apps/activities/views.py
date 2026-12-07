import datetime

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.academics.models import SchoolClass
from apps.accounts.decorators import require_perm, school_required

from . import services
from .models import Activity, ActivityMedia


def _date(value):
    try:
        return datetime.date.fromisoformat(value) if value else timezone.localdate()
    except ValueError:
        return timezone.localdate()


@school_required
def home(request):
    m = request.membership
    status = request.GET.get("status", "")
    qs = services.feed(m, status if status in dict(Activity.STATUS_CHOICES) else None)
    page = Paginator(qs, 12).get_page(request.GET.get("page"))
    return render(request, "activities/home.html", {
        "page": page, "status": status, "statuses": Activity.STATUS_CHOICES,
        "can_post": bool(services.postable_class_ids(m)), "is_reviewer": m.has_perm("activities.review"),
        "pending": Activity.objects.filter(school=request.school, status=Activity.SUBMITTED).count()
        if m.has_perm("activities.review") else 0,
    })


@school_required
def new(request):
    m = request.membership
    classes = SchoolClass.objects.filter(school=request.school, pk__in=services.postable_class_ids(m))
    if not classes.exists():
        messages.info(request, "You need to lead or teach a class before posting activities.")
        return redirect("activities:home")
    if request.method == "POST":
        cls = classes.filter(pk=request.POST.get("school_class") or 0).first()
        files = request.FILES.getlist("files")
        try:
            if cls is None:
                raise services.ActivityError("Choose a class.")
            # All or nothing: if a photo is refused, the draft isn't saved half-done.
            with transaction.atomic():
                a = services.create(membership=m, school_class=cls, title=request.POST.get("title", ""),
                                    description=request.POST.get("description", ""),
                                    activity_date=_date(request.POST.get("activity_date")), request=request)
                if files:
                    services.add_media(membership=m, activity=a, files=files, request=request)
        except services.ActivityError as exc:
            messages.error(request, str(exc) + (" Nothing was saved. Please choose the photos again."
                                                if files else ""))
        else:
            n = len(files)
            messages.success(request, (f"Draft saved with {n} photo{'s' if n != 1 else ''}/video{'s' if n != 1 else ''}. "
                                       if n else "Draft saved without photos — add some below. ")
                             + "Submit it for review when you're ready.")
            return redirect("activities:detail", pk=a.pk)
    return render(request, "activities/new.html", {"classes": classes, "today": timezone.localdate(),
                                                   "form": request.POST if request.method == "POST" else {}})


def _visible(request, pk):
    a = get_object_or_404(Activity.objects.select_related("school_class", "author"), pk=pk, school=request.school)
    if not services.can_view(request.membership, a):
        raise Http404
    return a


@school_required
def detail(request, pk):
    a = _visible(request, pk)
    m = request.membership
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "save":
                services.update(membership=m, activity=a, title=request.POST.get("title", ""),
                                description=request.POST.get("description", ""),
                                activity_date=_date(request.POST.get("activity_date")), request=request)
                files = request.FILES.getlist("files")
                if files:
                    services.add_media(membership=m, activity=a, files=files, caption=request.POST.get("caption", ""),
                                       request=request)
                messages.success(request, "Saved.")
            elif action == "remove_media":
                media = get_object_or_404(ActivityMedia, pk=request.POST.get("media"), activity=a)
                services.remove_media(membership=m, media=media, request=request)
            elif action == "submit":
                services.submit(membership=m, activity=a, request=request)
                messages.success(request, "Submitted for review.")
            elif action in ("approve", "changes", "reject"):
                services.review(membership=m, activity=a, decision=action, note=request.POST.get("note", ""),
                                request=request)
                messages.success(request, "Review saved.")
            elif action == "publish":
                services.publish(membership=m, activity=a, request=request)
                messages.success(request, "Published. Families of this class can now see it.")
            elif action == "unpublish":
                services.unpublish(membership=m, activity=a, note=request.POST.get("note", ""), request=request)
                messages.success(request, "Taken down. Families can no longer see it.")
            else:
                raise Http404
        except services.ActivityError as exc:
            messages.error(request, str(exc))
        return redirect("activities:detail", pk=pk)
    return render(request, "activities/detail.html", {
        "a": a, "media": a.media.select_related("file"), "events": a.events.select_related("by")[:20],
        "can_edit": a.author_id == m.user_id and a.is_editable,
        "is_reviewer": m.has_perm("activities.review"),
        "staff_view": m.has_perm("activities.review") or a.author_id == m.user_id,
    })


@require_perm("activities.review")
def review_queue(request):
    return redirect(f"{request.build_absolute_uri('/app/activities/')}?status=submitted")


