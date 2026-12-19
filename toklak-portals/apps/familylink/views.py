from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts import services as account_services
from apps.accounts.decorators import require_perm, school_required
from apps.accounts.models import Role
from apps.core import audit
from apps.students.views import _send_invite

from . import access, services
from .forms import AddChildForm, FamilyForm, GuardianForm, LinkSettingsForm, VerifyForm
from .models import Family, Guardian, GuardianRelationship


@school_required
def home(request):
    """FamilyLink entry: staff see the family directory; guardians see their children."""
    m = request.membership
    if m.has_perm("familylink.manage"):
        return redirect("familylink:families")
    if m.has_perm("familylink.view") or access.guardian_record(request.user, request.school):
        return redirect("familylink:portal")
    raise PermissionDenied


# ================================================================ parent portal

@school_required
def portal(request):
    guardian = access.guardian_record(request.user, request.school)
    if guardian is None and not request.membership.has_perm("familylink.view"):
        raise PermissionDenied
    link, links = access.resolve_active_child(request)
    ctx = {"guardian": guardian, "link": link, "links": links, "child": link.student if link else None}
    if links:
        from apps.navigation.context_processors import has_bus_children
        ctx["bus_pass"] = has_bus_children(request)
    if link is not None and access.can_view(link, "attendance"):
        from apps.academics.access import current_term
        from apps.attendance.services import student_summary
        term = current_term(request.school)
        ctx.update(term=term, att_summary=student_summary(link.student, term) if term else student_summary(link.student),
                   att_recent=link.student.attendance.all()[:10])
        from apps.billing.services import entitled
        if entitled(request.school, "clocking"):
            from django.utils import timezone

            from apps.clocking.models import StudentGateLog
            ctx["gate_on"] = True
            ctx["gate_today"] = StudentGateLog.objects.filter(student=link.student,
                                                              date=timezone.localdate()).first()
    return render(request, "familylink/portal.html", ctx)


@school_required
@require_POST
def portal_switch(request):
    try:
        student_id = int(request.POST.get("student_id", ""))
    except ValueError as exc:
        raise Http404 from exc
    if access.set_active_child(request, student_id) is None:
        audit.record("familylink.child_switch_denied", request=request, metadata={"student_id": student_id})
        raise Http404
    return redirect("familylink:portal")


# ================================================================ staff: families

@require_perm("familylink.manage")
def families(request):
    q = request.GET.get("q", "").strip()
    qs = Family.objects.for_school(request.school).annotate(
        n_children=Count("students", distinct=True), n_guardians=Count("guardians", distinct=True))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(guardians__full_name__icontains=q)
                       | Q(guardians__phone__icontains=q) | Q(students__last_name__icontains=q)).distinct()
    page = Paginator(qs.order_by("name"), 30).get_page(request.GET.get("page"))
    unverified = Guardian.objects.for_school(request.school).filter(verification_status=Guardian.UNVERIFIED).count()
    return render(request, "familylink/families.html", {"page": page, "q": q, "unverified": unverified})


@require_perm("familylink.manage")
def family_create(request):
    form = FamilyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        fam = services.create_family(school=request.school, name=form.cleaned_data["name"],
                                     address=form.cleaned_data["address"], request=request)
        messages.success(request, f"{fam.name} created. Now add guardians and children.")
        return redirect("familylink:family", pk=fam.pk)
    return render(request, "familylink/family_form.html", {"form": form})


@require_perm("familylink.manage")
def family_detail(request, pk):
    fam = get_object_or_404(Family, pk=pk, school=request.school)
    gform = GuardianForm(request.POST or None)
    if request.method == "POST" and gform.is_valid():
        d = gform.cleaned_data
        if not (d["phone"] or d["email"]):
            gform.add_error("phone", "Give a phone number or email.")
        else:
            g, created = services.find_or_create_guardian(
                school=request.school, full_name=d["full_name"], phone=d["phone"], email=d["email"], family=fam,
                occupation=d["occupation"], address=d["address"], request=request)
            if created:
                messages.success(request, f"{g.full_name} added to {fam.name}.")
            else:
                messages.info(request, f"{g.full_name} is already on record (same phone/email); opened their record.")
            return redirect("familylink:guardian", pk=g.pk)
    from django.db.models import Q

    from apps.core.models import AuditLog
    from .models import GuardianRelationship
    guardian_ids = [str(x) for x in fam.guardians.values_list("pk", flat=True)]
    link_ids = [str(x) for x in GuardianRelationship.objects.filter(guardian__family=fam).values_list("pk", flat=True)]
    history = (AuditLog.objects.filter(school=request.school)
               .filter(Q(target_type="Family", target_id=str(fam.pk)) | Q(target_type="Guardian", target_id__in=guardian_ids)
                       | Q(target_type="GuardianRelationship", target_id__in=link_ids)
                       | Q(target_type="Invitation", metadata__family_id=fam.pk))
               .select_related("actor").order_by("-created_at")[:60])
    return render(request, "familylink/family_detail.html", {
        "fam": fam, "gform": gform, "history": history,
        "guardians": fam.guardians.all(),
        "children": fam.students.all(),
        "other_families": Family.objects.for_school(request.school).exclude(pk=fam.pk),
    })


# ================================================================ staff: guardians

@require_perm("familylink.manage")
def guardians(request):
    q = request.GET.get("q", "").strip()
    v = request.GET.get("v", "")
    qs = Guardian.objects.for_school(request.school).select_related("family")
    if v in (Guardian.VERIFIED, Guardian.UNVERIFIED):
        qs = qs.filter(verification_status=v)
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(phone__icontains=q) | Q(email__icontains=q))
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "familylink/guardians.html", {"page": page, "q": q, "v": v})


def _guardian(request, pk):
    return get_object_or_404(Guardian.objects.select_related("family", "user"), pk=pk, school=request.school)


@require_perm("familylink.manage")
def guardian_detail(request, pk):
    g = _guardian(request, pk)
    form = GuardianForm(request.POST or None, instance=g)
    if request.method == "POST" and form.is_valid():
        form.save()
        audit.record("guardian.updated", request=request, target=g, summary=f"Updated {g.full_name}",
                     metadata={"fields": form.changed_data})
        messages.success(request, "Guardian details saved.")
        return redirect("familylink:guardian", pk=pk)
    return render(request, "familylink/guardian_detail.html", {
        "g": g, "form": form,
        "links": g.relationships.select_related("student").order_by("status", "student__last_name"),
        "verify_form": VerifyForm(),
        "add_child_form": AddChildForm(school=request.school, guardian=g),
        "can_verify": request.membership.has_perm("guardians.verify"),
        "others": Guardian.objects.for_school(request.school).exclude(pk=g.pk).only("id", "full_name", "phone",
                                                                                     "email"),
        "pending_invite": g.invitations.filter(accepted_at__isnull=True, revoked_at__isnull=True).first(),
    })


@require_perm("guardians.verify")
@require_POST
def guardian_verify(request, pk):
    g = _guardian(request, pk)
    if request.POST.get("undo"):
        services.unverify_guardian(guardian=g, request=request)
        messages.success(request, f"{g.full_name} is no longer verified and can't see any child.")
        return redirect("familylink:guardian", pk=pk)
    form = VerifyForm(request.POST)
    if form.is_valid():
        try:
            services.verify_guardian(guardian=g, method=form.cleaned_data["method"],
                                     note=form.cleaned_data["note"], request=request)
            messages.success(request, f"{g.full_name} is verified.")
        except services.FamilyError as exc:
            messages.error(request, str(exc))
    return redirect("familylink:guardian", pk=pk)


@require_perm("familylink.manage")
@require_POST
def guardian_add_child(request, pk):
    g = _guardian(request, pk)
    form = AddChildForm(request.POST, school=request.school, guardian=g)
    if form.is_valid():
        try:
            services.link_guardian(student=form.cleaned_data["student"], guardian=g,
                                   relationship=form.cleaned_data["relationship"], request=request)
            messages.success(request, f"{form.cleaned_data['student'].full_name} linked.")
        except services.FamilyError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Choose a student.")
    return redirect("familylink:guardian", pk=pk)


@require_perm("familylink.manage")
@require_POST
def guardian_invite(request, pk):
    g = _guardian(request, pk)
    email = (request.POST.get("email") or g.email).strip()
    try:
        inv = account_services.create_invitation(
            actor_membership=request.membership, email=email, phone="" if email else g.phone,
            role=Role.objects.get(school=request.school, key="parent"), guardian=g,
            required_perm="familylink.manage", request=request)
    except account_services.MembershipError as exc:
        messages.error(request, str(exc))
    else:
        if email and not g.email:
            g.email = email.lower()
            g.save(update_fields=["email", "updated_at"])
        _send_invite(request, inv, "parent portal (FamilyLink)")
        if not g.is_verified:
            messages.info(request, "Reminder: they'll see their children only after you verify them.")
    return redirect("familylink:guardian", pk=pk)


# ================================================================ staff: links

def _link(request, pk):
    return get_object_or_404(GuardianRelationship.objects.select_related("guardian", "student"),
                             pk=pk, school=request.school)


@require_perm("familylink.manage")
def link_edit(request, pk):
    link = _link(request, pk)
    if link.status != GuardianRelationship.ACTIVE:
        raise Http404
    # update_link() re-reads the row under a lock, so the form may bind to `link` directly.
    form = LinkSettingsForm(request.POST or None, instance=link)
    if request.method == "POST" and form.is_valid():
        try:
            data = dict(form.cleaned_data)
            if data["relationship"] != link.relationship:
                link.relationship = data["relationship"]
                link.save(update_fields=["relationship", "updated_at"])
            services.update_link(link=link, data=data, request=request)
            messages.success(request, "Access settings saved.")
            return redirect("familylink:guardian", pk=link.guardian_id)
        except services.FamilyError as exc:
            form.add_error(None, str(exc))
    return render(request, "familylink/link_edit.html", {"link": link, "form": form})


@require_perm("familylink.manage")
@require_POST
def link_end(request, pk):
    link = _link(request, pk)
    services.end_link(link=link, request=request)
    messages.success(request, f"{link.guardian.full_name} is no longer linked to {link.student.full_name}.")
    return redirect(request.POST.get("next") if request.POST.get("next", "").startswith("/app/")
                    else "familylink:guardians")


@require_perm("familylink.manage")
@require_POST
def guardian_merge(request, pk):
    keep = _guardian(request, pk)
    dup = get_object_or_404(Guardian, pk=request.POST.get("duplicate") or 0, school=request.school)
    try:
        services.merge_guardians(keep=keep, duplicate=dup, request=request)
        messages.success(request, f"Merged {dup.full_name} into this record.")
    except services.FamilyError as exc:
        messages.error(request, str(exc))
    return redirect("familylink:guardian", pk=pk)


@require_perm("familylink.manage")
@require_POST
def family_merge(request, pk):
    keep = get_object_or_404(Family, pk=pk, school=request.school)
    dup = get_object_or_404(Family, pk=request.POST.get("duplicate") or 0, school=request.school)
    try:
        services.merge_families(keep=keep, duplicate=dup, request=request)
        messages.success(request, f"Merged {dup.name} into {keep.name}.")
    except services.FamilyError as exc:
        messages.error(request, str(exc))
    return redirect("familylink:family", pk=pk)
