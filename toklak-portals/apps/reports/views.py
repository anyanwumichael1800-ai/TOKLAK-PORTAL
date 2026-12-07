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
