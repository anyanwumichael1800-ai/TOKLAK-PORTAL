from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.decorators import school_required
from apps.accounts.models import Membership
from apps.core.audit import _client_ip
from apps.core.money import MoneyError, to_kobo
from apps.students.models import Student

from . import services
from .models import Certificate
from .sections import MANAGE, MODULE_SECTIONS, STAFF, VIEW, complaint_from

NON_STAFF_ROLES = ("parent", "student")


def build_form(section, membership, data=None, instance=None):
    school = membership.school
    User = get_user_model()

    class Form(forms.ModelForm):
        class Meta:
            model = section.model
            fields = section.fields
            labels = section.labels

        def validate_unique(self):  # the database constraints (and services) decide
            pass

    form = Form(data, instance=instance)
    for name in list(form.fields):
        mf = section.model._meta.get_field(name)
        f = form.fields[name]
        if name == "student":
            form.fields[name] = forms.CharField(label="Student admission number", max_length=40,
                                                required=not mf.null,
                                                initial=instance.student.admission_number
                                                if instance is not None and instance.student_id else "")

            def clean_student(self, _n=name):
                v = self.cleaned_data.get(_n, "").strip()
                if not v:
                    return None
                s = Student.objects.filter(school=school, admission_number__iexact=v).first()
                if s is None:
                    raise forms.ValidationError("No student with that admission number.")
                return s
            Form.clean_student = clean_student
        elif name.endswith("_kobo"):
            form.fields[name] = forms.CharField(label=section.labels.get(name, "Amount (₦)"), required=False,
                                                initial=getattr(instance, name) / 100 if instance is not None else "")

            def clean_money(self, _n=name):
                v = self.cleaned_data.get(_n, "").strip()
                try:
                    return to_kobo(v) if v else 0
                except MoneyError as exc:
                    raise forms.ValidationError(str(exc)) from exc
            setattr(Form, f"clean_{name}", clean_money)
        elif isinstance(f, forms.ModelChoiceField):
            rel = mf.related_model
            if rel is User:
                f.queryset = User.objects.filter(memberships__school=school, memberships__status=Membership.ACTIVE) \
                    .exclude(memberships__role__key__in=NON_STAFF_ROLES).distinct().order_by("full_name")
            else:
                f.queryset = rel.objects.filter(school=school)
        elif isinstance(f, forms.DateTimeField):
            f.widget = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
            f.input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"]
        elif isinstance(f, forms.DateField):
            f.widget = forms.DateInput(attrs={"type": "date"})
        elif isinstance(f, forms.TimeField):
            f.widget = forms.TimeInput(attrs={"type": "time"})
        elif isinstance(f.widget, forms.Textarea):
            f.widget.attrs["rows"] = 2
    return form


def _ctx(request, module):
    if module not in MODULE_SECTIONS:
        raise Http404
    m = request.membership
    if not m.has_perm(f"{module}.view"):
        raise PermissionDenied
    manager = m.has_perm(f"{module}.manage")
    visible = [s for s in MODULE_SECTIONS[module] if s.see == VIEW or manager]
    return m, manager, visible


def _can_add(m, manager, section):
    return manager or section.add == VIEW or (section.add == STAFF and m.role.key not in NON_STAFF_ROLES)


def _allowed_actions(m, manager, section, obj):
    out = []
    for a in section.actions:
        if not a.when(obj):
            continue
        if a.who == MANAGE and manager:
            out.append(a)
        elif a.who == "owner" and section.owner_field and getattr(obj, f"{section.owner_field}_id") == m.user_id:
            out.append(a)
    return out


@school_required
def section(request, module, key=None):
    from apps.navigation.registry import MODULES_BY_SLUG
    m, manager, visible = _ctx(request, module)
    mod = MODULES_BY_SLUG[module]
    if not visible:
        return render(request, "ops/restricted.html", {"mod": mod})
    sec = next((s for s in visible if s.key == key), None) if key else visible[0]
    if sec is None:
        raise Http404
    can_add = _can_add(m, manager, sec)
    form = None
    if can_add:
        form = build_form(sec, m, request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            try:
                services.create(m, sec, form.save(commit=False), module, request=request)
            except services.OpsError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, "Saved.")
                return redirect("ops:section", module=module, key=sec.key)
    elif request.method == "POST":
        raise PermissionDenied
    qs = sec.model.objects.filter(school=request.school)
    if sec.select_related:
        qs = qs.select_related(*sec.select_related)
    if not manager and sec.scope:
        qs = sec.scope(m, qs)
    if request.GET.get("export") == "csv":
        return _csv(request, module, sec, qs, manager)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    rows = []
    for o in page:
        cells = [(complaint_from(o, manager) if fn is None else fn(o)) for _, fn in sec.columns]
        rows.append({"obj": o, "cells": cells, "actions": _allowed_actions(m, manager, sec, o),
                     "editable": manager and sec.editable})
    ctx = {"mod": mod, "module": module, "sections": visible, "sec": sec, "form": form, "rows": rows, "page": page,
           "headers": [h for h, _ in sec.columns], "manager": manager,
           "has_actions": any(r["actions"] or r["editable"] for r in rows)}
    if module == "transport":
        from . import buses
        ctx.update({"bus_today": buses.today_panel(request.school), "bus_can_run": buses.can_run(m)})
    return render(request, "ops/section.html", ctx)


def _csv(request, module, sec, qs, manager):
    """The section's list as a spreadsheet (the same columns and the same rows the viewer may see)."""
    import csv

    from django.http import HttpResponse
    from django.utils.html import strip_tags

    from apps.core import audit
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{module}-{sec.key}-{timezone.localdate():%Y%m%d}.csv"'
    resp.write("\ufeff")  # so Excel reads ₦ and accents correctly
    w = csv.writer(resp)
    w.writerow([h for h, _ in sec.columns])
    for o in qs[:5000]:
        w.writerow([strip_tags(str(complaint_from(o, manager) if fn is None else fn(o))).replace("\xa0", " ")
                    for _, fn in sec.columns])
    audit.record(f"ops.{module}.{sec.key}_exported", request=request, school=request.school,
                 summary=f"{sec.title}: downloaded CSV")
    return resp


@school_required
def overview(request, module):
    """Each module's dashboard: how many records each section has, and what needs attention."""
    from apps.navigation.registry import MODULES_BY_SLUG

    from .overview import attention
    m, manager, visible = _ctx(request, module)
    if not manager:
        raise PermissionDenied
    cards = []
    for sec in visible:
        qs = sec.model.objects.filter(school=request.school)
        cards.append({"sec": sec, "count": qs.count(), "alerts": attention(sec.model, qs)})
    return render(request, "ops/overview.html", {"mod": MODULES_BY_SLUG[module], "module": module,
                                                 "sections": visible, "cards": cards, "manager": manager})


@school_required
def edit_record(request, module, key, pk):
    from django.forms.models import model_to_dict

    from apps.core import audit
    from apps.navigation.registry import MODULES_BY_SLUG
    m, manager, visible = _ctx(request, module)
    sec = next((s for s in visible if s.key == key), None)
    if sec is None or not manager or not sec.editable:
        raise Http404
    obj = get_object_or_404(sec.model, pk=pk, school=request.school)
    before = {k: str(v) for k, v in model_to_dict(obj, fields=sec.fields).items()}
    form = build_form(sec, m, request.POST if request.method == "POST" else None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save(commit=False)
        saved.school = request.school
        try:
            saved.save()
        except Exception as exc:  # noqa: BLE001 - constraint clash etc. shown to the user
            form.add_error(None, f"Couldn't save: {exc}")
        else:
            after = {k: str(v) for k, v in model_to_dict(saved, fields=sec.fields).items()}
            changes = ", ".join(f"{k}: {before.get(k)} → {v}" for k, v in after.items() if before.get(k) != v)
            audit.record(f"ops.{module}.{key}_edited", request=request, school=request.school, target=saved,
                         summary=f"{sec.title}: edited {str(saved)[:60]} ({changes[:150] or 'no changes'})")
            messages.success(request, "Saved. The change is in the audit log.")
            return redirect("ops:section", module=module, key=key)
    return render(request, "ops/edit.html", {"mod": MODULES_BY_SLUG[module], "module": module, "sec": sec, "form": form,
                                             "obj": obj})


@school_required
@require_POST
def action(request, module, key, pk, name):
    m, manager, visible = _ctx(request, module)
    sec = next((s for s in visible if s.key == key), None)
    act = next((a for a in sec.actions if a.name == name), None) if sec else None
    if act is None:
        raise Http404
    qs = sec.model.objects.filter(school=request.school)
    if not manager and sec.scope:
        qs = sec.scope(m, qs)
    obj = get_object_or_404(qs, pk=pk)
    try:
        msg = services.run_action(m, sec, act, obj, request.POST.get("note", ""), module, request=request)
    except services.OpsError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, msg)
    return redirect("ops:section", module=module, key=key)


def verify_certificate(request, code):
    """Public. Shows only what a verifier needs; rate-limited per IP."""
    key = f"verify:{_client_ip(request)}"
    n = cache.get(key, 0)
    if n >= 30:
        return render(request, "ops/verify.html", {"limited": True}, status=429)
    cache.set(key, n + 1, 60)
    c = Certificate.objects.select_related("student", "school").filter(code=code.strip().upper()[:12]).first()
    return render(request, "ops/verify.html", {"c": c, "code": code[:12]}, status=200 if c else 404)


@school_required
def route_map(request, pk):
    """Google Maps directions through a route's stops (Maps Embed API)."""
    import os
    from urllib.parse import urlencode

    from apps.core.integrations import is_configured
    from apps.navigation.registry import MODULES_BY_SLUG

    from .models import Route
    m, manager, visible = _ctx(request, "transport")
    route = get_object_or_404(Route, pk=pk, school=request.school)
    stops = [s.strip() for s in route.stops.splitlines() if s.strip()]
    where = ", ".join(x for x in (request.school.state, request.school.country or "Nigeria") if x)
    places = [f"{s}, {where}" for s in stops]
    src = ""
    if is_configured("google_maps") and places:
        key = os.environ["GOOGLE_MAPS_API_KEY"]
        if len(places) == 1:
            src = "https://www.google.com/maps/embed/v1/place?" + urlencode({"key": key, "q": places[0]})
        else:
            q = {"key": key, "origin": places[0], "destination": places[-1], "mode": "driving"}
            if len(places) > 2:
                q["waypoints"] = "|".join(places[1:-1][:20])
            src = "https://www.google.com/maps/embed/v1/directions?" + urlencode(q)
    # No Google key: free OpenStreetMap instead (stops as numbered pins, no key or card needed).
    osm_points, osm_missing = [], []
    if not src and places:
        from . import geocode
        country = "ng" if (request.school.country or "Nigeria").strip().lower() in ("nigeria", "ng") else ""
        found = geocode.lookup_many(places, country=country)
        for i, (stop, point) in enumerate(zip(stops, found), start=1):
            if point:
                osm_points.append({"n": i, "name": stop, "lat": point[0], "lng": point[1],
                                   "directions": "https://www.google.com/maps/dir/?api=1&"
                                                 + urlencode({"destination": f"{point[0]},{point[1]}"})})
            else:
                osm_missing.append(stop)
    resp = render(request, "ops/route_map.html", {"mod": MODULES_BY_SLUG["transport"], "route": route, "stops": stops,
                                                   "src": src, "configured": is_configured("google_maps"),
                                                   "osm_points": osm_points, "osm_missing": osm_missing})
    from apps.core.middleware import CSP
    if src:
        resp["Content-Security-Policy"] = CSP.replace("default-src 'self'",
                                                      "default-src 'self'; frame-src https://www.google.com")
    elif osm_points:
        resp["Content-Security-Policy"] = CSP.replace("img-src 'self' data:",
                                                      "img-src 'self' data: https://tile.openstreetmap.org")
    return resp


@school_required
def certificate_print(request, pk):
    """The school's certificate template: printable, branded, with its verification code."""
    from apps.navigation.registry import MODULES_BY_SLUG
    m, manager, visible = _ctx(request, "certificates")
    if not manager:
        raise PermissionDenied
    c = get_object_or_404(Certificate.objects.select_related("student", "issued_by"), pk=pk, school=request.school)
    verify_url = request.build_absolute_uri(f"/verify/{c.code}/")
    return render(request, "ops/certificate_print.html", {"c": c, "verify_url": verify_url,
                                                          "mod": MODULES_BY_SLUG["certificates"]})


@school_required
def alumni_message(request):
    """Email alumni who agreed to be contacted (Alumni communication)."""
    from apps.core import audit
    from apps.core.email import send_email
    from apps.core.integrations import is_configured

    from .models import AlumniProfile
    m, manager, visible = _ctx(request, "certificates")
    if not manager:
        raise PermissionDenied
    recipients = AlumniProfile.objects.filter(school=request.school, may_contact=True).exclude(email="")
    year = request.POST.get("year") or request.GET.get("year") or ""
    if year.isdigit():
        recipients = recipients.filter(graduation_year=int(year))
    if request.method == "POST":
        subject = request.POST.get("subject", "").strip()[:150]
        body = request.POST.get("body", "").strip()[:5000]
        if not subject or not body:
            messages.error(request, "Write a subject and a message.")
        elif not is_configured("resend"):
            messages.error(request, "Email isn't set up yet (Resend key missing), so nothing was sent.")
        else:
            sent = sum(1 for a in recipients[:500]
                       if send_email(a.email, f"{subject} · {request.school.name}",
                                     f"{body}\n\n— {request.school.name}\n(You get this because you agreed to hear "
                                     f"from your old school. Reply to ask to be removed.)"))
            audit.record("ops.certificates.alumni_emailed", request=request, school=request.school,
                         summary=f"Alumni email '{subject}' sent to {sent} of {recipients.count()}")
            messages.success(request, f"Sent to {sent} alumni.")
            return redirect("ops:section", module="certificates", key="alumni")
    years = (AlumniProfile.objects.filter(school=request.school).values_list("graduation_year", flat=True)
             .distinct().order_by("-graduation_year"))
    from apps.navigation.registry import MODULES_BY_SLUG
    return render(request, "ops/alumni_message.html", {"count": recipients.count(), "years": years, "year": year,
                                                       "mod": MODULES_BY_SLUG["certificates"]})
