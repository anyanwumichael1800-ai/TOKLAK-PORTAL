import csv

from django.http import Http404, HttpResponse
from django.shortcuts import render

from apps.accounts.decorators import require_perm

from . import charts, services


def _safe(v):
    """Stop spreadsheet formula injection in exported cells."""
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not s.lstrip("-").replace(".", "", 1).isdigit() else s


@require_perm("reports.view")
def home(request):
    m = request.membership
    keys = services.allowed(m)
    current = request.GET.get("r") or None
    if current and current not in keys:
        raise Http404
    period = request.GET.get("period")
    period = period if period in services.PERIODS else None
    groups = {}
    for k in keys:
        groups.setdefault(services.DATASETS[k][2], []).append((k, services.label(k)))
    ctx = {"groups": groups, "current": current, "period": period or "12m", "periods": services.PERIODS}
    if current is None:  # Analytics overview
        cards = []
        for k in services.OVERVIEW:
            if k in keys:
                d = services._run(m, k, period)
                cards.append({"key": k, "title": d["title"], "help": d["help"],
                              "chart": charts.from_dataset(d, compact=True)})
        ctx.update({"overview": True, "kpis": services.kpis(m, keys), "insights": services.insights(m),
                    "cards": cards})
        return render(request, "reports/home.html", ctx)
    data = services._run(m, current, period)
    table = []
    for row in data["rows"]:
        v = row[data["bar"]] if data["bar"] is not None else None
        table.append({"cells": [(f"{c:,.2f}".replace(".00", "") if isinstance(c, float) else c) for c in row],
                      "pct": max(0, min(100, float(v))) if isinstance(v, (int, float)) else None})
    ctx.update({"data": data, "table": table, "chart": charts.from_dataset(data),
                "has_period": services.supports_period(current)})
    return render(request, "reports/home.html", ctx)


@require_perm("reports.view")
def export(request, key):
    period = request.GET.get("period")
    data = services.get(request.membership, key, period if period in services.PERIODS else None)
    if data is None:
        raise Http404
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{request.school.slug}-{key}.csv"'
    resp.write("﻿")  # so Excel opens naira signs and names correctly
    w = csv.writer(resp)
    w.writerow(data["columns"])
    for row in data["rows"]:
        w.writerow([_safe(c) for c in row[:len(data["columns"])]])
    return resp


# ---------------------------------------------------------------- custom & scheduled reports
from django.contrib import messages  # noqa: E402
from django.shortcuts import get_object_or_404, redirect  # noqa: E402

from .models import ReportSchedule, SavedReport  # noqa: E402


def _staff_choices(request):
    from apps.accounts.models import Membership
    return [m.user for m in Membership.objects.filter(school=request.school, status=Membership.ACTIVE)
            .select_related("user", "role").order_by("user__full_name")
            if m.has_perm("reports.view") and m.user_id != request.user.pk]


@require_perm("reports.view")
def custom(request):
    keys = services.allowed(request.membership)
    if request.method == "POST":
        chosen = [k for k in request.POST.getlist("keys") if k in keys][:12]
        name = request.POST.get("name", "").strip()[:120]
        if not chosen or not name:
            messages.error(request, "Give the report a name and tick at least one dataset.")
            return redirect("reports:custom")
        period = request.POST.get("period", "")
        rep = SavedReport.objects.create(school=request.school, owner=request.user, name=name, keys=chosen,
                                         period=period if period in services.PERIODS else "")
        messages.success(request, "Report saved.")
        return redirect("reports:saved", pk=rep.pk)
    groups = {}
    for k in keys:
        groups.setdefault(services.DATASETS[k][2], []).append((k, services.label(k)))
    return render(request, "reports/custom.html", {
        "groups": groups, "periods": services.PERIODS,
        "mine": SavedReport.objects.filter(school=request.school, owner=request.user).select_related("schedule"),
        "shared": SavedReport.objects.filter(school=request.school, schedule__recipients=request.user)
        .exclude(owner=request.user)})


def _report_for(request, pk):
    rep = get_object_or_404(SavedReport, pk=pk, school=request.school)
    shared = ReportSchedule.objects.filter(report=rep, recipients=request.user).exists()
    if rep.owner_id != request.user.pk and not shared:
        raise Http404
    return rep


@require_perm("reports.view")
def saved(request, pk):
    from .scheduled import sections_for
    rep = _report_for(request, pk)
    own = rep.owner_id == request.user.pk
    if request.method == "POST" and own:
        a = request.POST.get("action")
        if a == "delete":
            rep.delete()
            messages.success(request, "Report deleted.")
            return redirect("reports:custom")
        if a == "schedule":
            freq = request.POST.get("frequency", "")
            if freq in ("weekly", "monthly"):
                sch, _ = ReportSchedule.objects.update_or_create(report=rep, defaults={
                    "school": request.school, "frequency": freq, "active": True})
                allowed_ids = {u.pk for u in _staff_choices(request)}
                sch.recipients.set([int(x) for x in request.POST.getlist("recipients")
                                    if x.isdigit() and int(x) in allowed_ids])
                messages.success(request, "Schedule saved. Each person only receives what their role allows.")
            else:
                ReportSchedule.objects.filter(report=rep).update(active=False)
                messages.success(request, "Schedule stopped.")
        return redirect("reports:saved", pk=pk)
    secs = sections_for(request.membership, rep.keys, rep.period)
    if request.GET.get("export") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{request.school.slug}-report-{rep.pk}.csv"'
        resp.write("\ufeff")
        w = csv.writer(resp)
        for _, d in secs:
            w.writerow([d["title"]])
            w.writerow(d["columns"])
            for row in d["rows"]:
                w.writerow([_safe(c) for c in row[:len(d["columns"])]])
            w.writerow([])
        return resp
    sch = getattr(rep, "schedule", None)
    return render(request, "reports/saved.html", {
        "rep": rep, "own": own, "sections": [{"key": k, "data": d, "chart": charts.from_dataset(d, compact=True)}
                                             for k, d in secs],
        "missing": len(rep.keys) - len(secs), "sch": sch, "staff": _staff_choices(request) if own else [],
        "chosen": set(sch.recipients.values_list("pk", flat=True)) if sch else set(),
        "period_label": services.PERIODS.get(rep.period, "Default period")})
