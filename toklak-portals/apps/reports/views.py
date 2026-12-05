import csv

from django.http import Http404, HttpResponse
from django.shortcuts import render

from apps.accounts.decorators import require_perm

from . import services


def _safe(v):
    """Stop spreadsheet formula injection in exported cells."""
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not s.lstrip("-").replace(".", "", 1).isdigit() else s


@require_perm("reports.view")
def home(request):
    keys = services.allowed(request.membership)
    current = request.GET.get("r") or (keys[0] if keys else None)
    if current and current not in keys:
        raise Http404
    data = services.get(request.membership, current) if current else None
    table = []
    if data:
        for row in data["rows"]:
            v = row[data["bar"]] if data["bar"] is not None else None
            table.append({"cells": [(f"{c:,.2f}".replace(".00", "") if isinstance(c, float) else c) for c in row],
                          "pct": max(0, min(100, float(v))) if isinstance(v, (int, float)) else None})
    groups = {}
    for k in keys:
        groups.setdefault(services.DATASETS[k][2], []).append((k, services.DATASETS[k][0].__name__.replace("_", " ")))
    return render(request, "reports/home.html", {"groups": groups, "current": current, "data": data,
                                                 "table": table})


@require_perm("reports.view")
def export(request, key):
    data = services.get(request.membership, key)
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
