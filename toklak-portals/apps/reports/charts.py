"""Server-side charts as inline SVG (the strict CSP allows no chart scripts).

Every renderer returns safe HTML: a <figure class="chart"> holding an optional
HTML legend and a responsive <svg> (viewBox, width 100%) with <title>/<desc>,
role="img" and an aria-label that summarises the data. Hovering a mark shows its
exact value through the mark's own <title>. Colours are CSS variables from
static/css/toklak.css, so the charts follow the theme. No data → a friendly
empty state, never a broken SVG.

Values may be int/float/Decimal; None (or anything non-numeric, like "—") is a
gap. `kind` is "money" (naira), "pct" or "num".
"""
import itertools
import math
import re
from decimal import Decimal
from html import escape

from django.utils.safestring import mark_safe

# Fixed categorical order: identity follows the series, never its rank.
SERIES = ("var(--accent)", "var(--gold)", "var(--accent-2)", "var(--ink-3)", "var(--info)")
POS, NEG = "var(--ok)", "var(--bad)"
INK2, INK3, GRID, SURFACE = "var(--ink-2)", "var(--ink-3)", "var(--line)", "var(--surface)"
FONT = 12
_ids = itertools.count(1)


# ------------------------------------------------------------------ formatting
def num(v):
    """Float or None (non-numeric values such as "—" count as missing)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float, Decimal)):
        f = float(v)
        return f if math.isfinite(f) else None
    return None


def _trim(x):
    s = f"{x:.1f}"
    return s[:-2] if s.endswith(".0") else s


def fmt(v, kind="num", short=True):
    """₦1.2M, ₦350k, ₦850 · 64% · 1,204. short=False gives the full figure."""
    v = num(v)
    if v is None:
        return "—"
    sign = "-" if v < 0 else ""
    a = abs(v)
    if kind == "money":
        if not short or a < 1_000:
            return f"{sign}₦{a:,.0f}" if a == int(a) or a >= 1_000 else f"{sign}₦{a:,.2f}"
        for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
            if a >= div:
                q = a / div
                return f"{sign}₦{_trim(q) if q < 100 else f'{q:,.0f}'}{suf}"
    if kind == "pct":
        return f"{sign}{_trim(a)}%"
    if a >= 10_000 and short:
        return f"{sign}{_trim(a / 1000)}k" if a < 1e6 else f"{sign}{_trim(a / 1e6)}M"
    return f"{sign}{a:,.0f}" if a == int(a) else f"{sign}{a:,.1f}"


def _e(s):
    return escape(str(s), quote=True)


def nice_ticks(lo, hi, n=4):
    """Round tick values covering [lo, hi]."""
    if lo == hi:
        lo, hi = (0, 1) if hi == 0 else (min(0, lo), max(0, hi))
    span = hi - lo
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = mag
    for mult in (1, 2, 2.5, 5, 10):
        step = mult * mag
        if span / step <= n:
            break
    start, end = math.floor(lo / step) * step, math.ceil(hi / step) * step
    count = int(round((end - start) / step))
    return [round(start + i * step, 10) for i in range(count + 1)]


def bins(values, edges):
    """Histogram helper: (labels, counts). Bins are [a, b); the last one includes b."""
    vals = [v for v in (num(x) for x in values) if v is not None]
    counts = [0] * (len(edges) - 1)
    for v in vals:
        for i in range(len(edges) - 1):
            last = i == len(edges) - 2
            if edges[i] <= v < edges[i + 1] or (last and v == edges[i + 1]):
                counts[i] += 1
                break
    labels = []
    for i in range(len(edges) - 1):
        a, b = edges[i], edges[i + 1]
        hi = b if i == len(edges) - 2 else (b - 1 if all(float(e).is_integer() for e in edges) else b)
        labels.append(f"{_trim(a)}–{_trim(hi)}")
    return labels, counts


# ------------------------------------------------------------------ building blocks
def empty(title="", message="No data to chart yet."):
    t = _e(title)
    return mark_safe(
        f'<figure class="chart chart-empty" role="img" aria-label="{t}{": " if t else ""}{_e(message)}">'
        f'<svg viewBox="0 0 48 32" width="48" height="32" aria-hidden="true" focusable="false">'
        f'<path d="M4 28h40" style="stroke:{GRID};stroke-width:2;fill:none"/>'
        f'<rect x="8" y="16" width="7" height="10" rx="2" style="fill:{GRID}"/>'
        f'<rect x="20" y="9" width="7" height="17" rx="2" style="fill:{GRID}"/>'
        f'<rect x="32" y="13" width="7" height="13" rx="2" style="fill:{GRID}"/></svg>'
        f'<figcaption class="small muted">{_e(message)}</figcaption></figure>')


def _legend(names, colors):
    items = "".join(f'<span><i style="background:{c}"></i>{_e(n)}</span>' for n, c in zip(names, colors))
    return f'<div class="chart-legend">{items}</div>'


def _svg(w, h, title, desc, body):
    i = next(_ids)
    label = f"{title}. {desc}" if title else desc
    return (f'<svg class="chart-svg" viewBox="0 0 {w} {h}" role="img" aria-label="{_e(label)}" '
            f'aria-labelledby="cht{i} chd{i}" preserveAspectRatio="xMidYMid meet" '
            f'style="width:100%;height:auto;display:block;overflow:visible" xmlns="http://www.w3.org/2000/svg">'
            f'<title id="cht{i}">{_e(title)}</title><desc id="chd{i}">{_e(desc)}</desc>{body}</svg>')


def _figure(svg, legend="", cls=""):
    return mark_safe(f'<figure class="chart{(" " + cls) if cls else ""}">{legend}{svg}</figure>')


def _text(x, y, s, anchor="middle", fill=INK3, size=FONT, weight=None, tip=None):
    w = f";font-weight:{weight}" if weight else ""
    t = f"<title>{_e(tip)}</title>" if tip else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" '
            f'style="fill:{fill};font-size:{size}px{w}">{_e(s)}{t}</text>')


def _bar_path(x, y0, w, y1, r=4):
    """A vertical bar from baseline y0 to value y1, rounded at the data end only."""
    h = abs(y1 - y0)
    r = min(r, w / 2, h)
    if h < 0.5:
        return f"M{x:.1f},{y0:.1f}h{w:.1f}"
    if y1 < y0:  # grows upward
        return (f"M{x:.1f},{y0:.1f}V{y1 + r:.1f}Q{x:.1f},{y1:.1f} {x + r:.1f},{y1:.1f}H{x + w - r:.1f}"
                f"Q{x + w:.1f},{y1:.1f} {x + w:.1f},{y1 + r:.1f}V{y0:.1f}Z")
    return (f"M{x:.1f},{y0:.1f}V{y1 - r:.1f}Q{x:.1f},{y1:.1f} {x + r:.1f},{y1:.1f}H{x + w - r:.1f}"
            f"Q{x + w:.1f},{y1:.1f} {x + w:.1f},{y1 - r:.1f}V{y0:.1f}Z")


def _hbar_path(x0, y, x1, h, r=4):
    """A horizontal bar from x0 to x1, rounded at the data end only."""
    w = abs(x1 - x0)
    r = min(r, h / 2, w)
    if w < 0.5:
        return f"M{x0:.1f},{y:.1f}v{h:.1f}"
    if x1 > x0:
        return (f"M{x0:.1f},{y:.1f}H{x1 - r:.1f}Q{x1:.1f},{y:.1f} {x1:.1f},{y + r:.1f}V{y + h - r:.1f}"
                f"Q{x1:.1f},{y + h:.1f} {x1 - r:.1f},{y + h:.1f}H{x0:.1f}Z")
    return (f"M{x0:.1f},{y:.1f}H{x1 + r:.1f}Q{x1:.1f},{y:.1f} {x1:.1f},{y + r:.1f}V{y + h - r:.1f}"
            f"Q{x1:.1f},{y + h:.1f} {x1 + r:.1f},{y + h:.1f}H{x0:.1f}Z")


def _series(series):
    """Normalise [(name, values)] or [{"name","values","color"}] to dicts with colours."""
    out = []
    for i, s in enumerate(series):
        if not isinstance(s, dict):
            s = {"name": s[0], "values": s[1]}
        out.append({"name": s.get("name", ""), "values": [num(v) for v in s.get("values", [])],
                    "color": s.get("color") or SERIES[i % len(SERIES)], "dash": s.get("dash", False)})
    return out


def _domain(values, domain, include_zero=True):
    vals = [v for v in values if v is not None]
    lo, hi = (min(vals), max(vals)) if vals else (0, 1)
    if include_zero:
        lo, hi = min(lo, 0), max(hi, 0)
    if domain:
        lo, hi = min(lo, domain[0]), max(hi, domain[1])
    ticks = nice_ticks(lo, hi)
    return ticks[0], ticks[-1], ticks


def _yaxis(ticks, y_of, left, right, kind):
    out = []
    for t in ticks:
        y = y_of(t)
        style = f"stroke:{INK3 if t == 0 else GRID};stroke-width:1" + (";stroke-dasharray:3 4" if t != 0 else "")
        out.append(f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" style="{style}"/>')
        out.append(_text(left - 6, y + 4, fmt(t, kind), anchor="end"))
    return "".join(out)


def _label_step(labels, slot):
    longest = max((len(str(lab)) for lab in labels), default=1)
    need = longest * FONT * 0.6 + 8
    return max(1, math.ceil(need / max(slot, 1)))


def _summary(name, labels, values, kind):
    pts = [(lab, v) for lab, v in zip(labels, values) if v is not None]
    if not pts:
        return f"{name}: no values."
    hi = max(pts, key=lambda p: p[1])
    lo = min(pts, key=lambda p: p[1])
    s = f"{name}: {len(pts)} value{'s' if len(pts) != 1 else ''}"
    if len(pts) > 1:
        s += f", from {pts[0][0]} to {pts[-1][0]}; latest {fmt(pts[-1][1], kind, False)}; " \
             f"highest {fmt(hi[1], kind, False)} ({hi[0]}); lowest {fmt(lo[1], kind, False)} ({lo[0]})."
    else:
        s += f": {fmt(pts[0][1], kind, False)} ({pts[0][0]})."
    return s


def _left_margin(ticks, kind):
    return int(max(len(fmt(t, kind)) for t in ticks) * FONT * 0.62) + 12


# ------------------------------------------------------------------ line
def line(labels, series, *, kind="num", title="", width=560, height=240, domain=None, end_labels=True):
    """Multi-series line chart. Hover a point for its exact value."""
    labels = [str(lab) for lab in labels]
    ss = _series(series)
    allv = [v for s in ss for v in s["values"]]
    if not labels or all(v is None for v in allv):
        return empty(title)
    lo, hi, ticks = _domain(allv, domain)
    n = len(labels)
    left, top, bottom = _left_margin(ticks, kind), 14, 30
    right = width - (64 if end_labels and len(ss) <= 3 else 14)
    ph = height - top - bottom

    def y_of(v):
        return top + ph - (v - lo) / (hi - lo) * ph

    def x_of(i):
        return (left + right) / 2 if n == 1 else left + 8 + i * (right - left - 16) / (n - 1)

    body = [_yaxis(ticks, y_of, left, right, kind)]
    step = _label_step(labels, (right - left) / max(n, 1))
    for i, lab in enumerate(labels):
        if (n - 1 - i) % step == 0:  # always label the latest point
            body.append(_text(x_of(i), height - 10, lab))
    ends = []
    for s in ss:
        segs, cur = [], []
        for i, v in enumerate(s["values"][:n]):
            if v is None:
                if cur:
                    segs.append(cur)
                cur = []
            else:
                cur.append((x_of(i), y_of(v)))
        if cur:
            segs.append(cur)
        dash = ";stroke-dasharray:6 4" if s["dash"] else ""
        for seg in segs:
            if len(seg) > 1:
                d = "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in seg)
                body.append(f'<path d="{d}" style="fill:none;stroke:{s["color"]};stroke-width:2.25;'
                            f'stroke-linejoin:round;stroke-linecap:round{dash}"/>')
        show_dots = n <= 24
        for i, v in enumerate(s["values"][:n]):
            if v is None:
                continue
            x, y = x_of(i), y_of(v)
            tip = f"{labels[i]} · {s['name']}: {fmt(v, kind, False)}" if s["name"] else \
                f"{labels[i]}: {fmt(v, kind, False)}"
            dot = (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" style="fill:{s["color"]};stroke:{SURFACE};'
                   f'stroke-width:2"/>') if show_dots or i == n - 1 else ""
            body.append(f'<g class="pt">{dot}<circle cx="{x:.1f}" cy="{y:.1f}" r="10" '
                        f'style="fill:transparent"><title>{_e(tip)}</title></circle></g>')
        last = next(((i, v) for i in range(min(n, len(s["values"])) - 1, -1, -1)
                     if (v := s["values"][i]) is not None), None)
        if last:
            ends.append([y_of(last[1]), last[1], s])
    if end_labels and len(ss) <= 3:
        ends.sort(key=lambda e: e[0])
        for k in range(1, len(ends)):  # keep end labels apart
            ends[k][0] = max(ends[k][0], ends[k - 1][0] + FONT + 2)
        for y, v, s in ends:
            body.append(_text(right + 8, y + 4, fmt(v, kind), anchor="start", fill=INK2, weight=600))
    desc = "Line chart. " + " ".join(_summary(s["name"] or title, labels, s["values"], kind) for s in ss)
    legend = _legend([s["name"] for s in ss], [s["color"] for s in ss]) if len(ss) > 1 else ""
    return _figure(_svg(width, height, title, desc, "".join(body)), legend)


# ------------------------------------------------------------------ vertical bars / histogram
def bar(labels, values, *, kind="num", title="", width=560, height=240, color=None, colors=None, domain=None,
        signed=False, show_values=True, histogram=False, name="", time=False):
    """Vertical bars. signed=True colours positives/negatives (and prefixes +/−).
    Falls back to horizontal bars when the category labels would collide."""
    labels = [str(lab) for lab in labels]
    vals = [num(v) for v in values]
    if not labels or all(v is None for v in vals):
        return empty(title)
    n = len(labels)
    lo, hi, ticks = _domain(vals, domain)
    left, top, bottom, right = _left_margin(ticks, kind), 18, 30, width - 10
    slot = (right - left) / n
    if not histogram and not time and _label_step(labels, slot) > 1 and n <= 40:
        return hbar(labels, vals, kind=kind, title=title, width=width, color=color, colors=colors, signed=signed,
                    domain=domain, name=name)
    ph = height - top - bottom

    def y_of(v):
        return top + ph - (v - lo) / (hi - lo) * ph

    body = [_yaxis(ticks, y_of, left, right, kind)]
    gap = 2 if histogram else max(4, slot * 0.28)
    bw = slot - gap if histogram else min(56, slot - gap)
    step = _label_step(labels, slot)
    y0 = y_of(0)
    for i, (lab, v) in enumerate(zip(labels, vals)):
        x = left + i * slot + (slot - bw) / 2
        if (n - 1 - i) % step == 0:
            body.append(_text(left + i * slot + slot / 2, height - 10, lab))
        if v is None:
            continue
        c = (POS if v >= 0 else NEG) if signed else ((colors[i] if colors else None) or color or SERIES[0])
        shown = ("+" if signed and v > 0 else "") + fmt(v, kind)
        tip = f"{lab}: {('+' if signed and v > 0 else '') + fmt(v, kind, False)}"
        body.append(f'<path d="{_bar_path(x, y0, bw, y_of(v))}" style="fill:{c}"><title>{_e(tip)}</title></path>')
        if show_values and n <= 16 and bw >= 22 and (v != 0 or histogram):
            ty = y_of(v) - 5 if v >= 0 else y_of(v) + FONT + 2
            body.append(_text(x + bw / 2, ty, shown, fill=INK2, size=11))
    kindword = "Histogram" if histogram else "Bar chart"
    desc = f"{kindword}. " + _summary(name or title, labels, vals, kind)
    return _figure(_svg(width, height, title, desc, "".join(body)))


def histogram(labels, counts, *, title="", **kw):
    """Bars that touch (2px gap). Build labels/counts with bins()."""
    return bar(labels, counts, kind="num", title=title, histogram=True, **kw)


# ------------------------------------------------------------------ horizontal bars
def hbar(labels, values, *, kind="num", title="", width=560, color=None, colors=None, signed=False, domain=None,
         name="", max_rows=25):
    labels = [str(lab) for lab in labels][:max_rows]
    vals = [num(v) for v in values][:max_rows]
    if not labels or all(v is None for v in vals):
        return empty(title)
    lo, hi, ticks = _domain(vals, domain)
    lab_w = min(150, int(max(len(lab) for lab in labels) * FONT * 0.58) + 10)
    left, right, top, row = lab_w, width - 64, 8, 26
    height = top + row * len(labels) + 22

    def x_of(v):
        return left + (v - lo) / (hi - lo) * (right - left)

    body = []
    for t in ticks:
        x = x_of(t)
        style = f"stroke:{INK3 if t == 0 else GRID};stroke-width:1" + (";stroke-dasharray:3 4" if t != 0 else "")
        body.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{height - 20}" style="{style}"/>')
        body.append(_text(x, height - 5, fmt(t, kind), size=11))
    x0 = x_of(0)
    for i, (lab, v) in enumerate(zip(labels, vals)):
        y = top + i * row
        short = lab if len(lab) <= 22 else lab[:21] + "…"
        body.append(_text(left - 8, y + row / 2 + 4, short, anchor="end", fill=INK2,
                          tip=lab if short != lab else None))
        if v is None:
            continue
        c = (POS if v >= 0 else NEG) if signed else ((colors[i] if colors else None) or color or SERIES[0])
        tip = f"{lab}: {('+' if signed and v > 0 else '') + fmt(v, kind, False)}"
        body.append(f'<path d="{_hbar_path(x0, y + 5, x_of(v), row - 10)}" style="fill:{c}">'
                    f'<title>{_e(tip)}</title></path>')
        tx = x_of(v) + 6 if v >= 0 else x0 + 6
        body.append(_text(tx, y + row / 2 + 4, ("+" if signed and v > 0 else "") + fmt(v, kind),
                          anchor="start", fill=INK2, size=11))
    desc = "Horizontal bar chart. " + _summary(name or title, labels, vals, kind)
    return _figure(_svg(width, height, title, desc, "".join(body)))


# ------------------------------------------------------------------ stacked (horizontal) and grouped bars
def stacked(labels, series, *, kind="num", title="", width=560, percent_scale=False, totals=True):
    """Horizontal stacked bars, one row per category (e.g. collected vs outstanding per class).
    Negative parts are treated as zero. percent_scale fixes the axis at 0–100."""
    labels = [str(lab) for lab in labels]
    ss = _series(series)
    if not labels or not ss or all((v or 0) <= 0 for s in ss for v in s["values"]):
        return empty(title)
    sums = [sum(max(0, s["values"][i] or 0) for s in ss if i < len(s["values"])) for i in range(len(labels))]
    hi = 100 if percent_scale else max(sums)
    ticks = [0, 25, 50, 75, 100] if percent_scale else nice_ticks(0, hi)
    hi = ticks[-1]
    lab_w = min(150, int(max(len(lab) for lab in labels) * FONT * 0.58) + 10)
    left, right, top, row = lab_w, width - (64 if totals and not percent_scale else 12), 8, 28
    height = top + row * len(labels) + 22

    def x_of(v):
        return left + v / hi * (right - left)

    body = []
    for t in ticks:
        x = x_of(t)
        body.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{height - 20}" '
                    f'style="stroke:{INK3 if t == 0 else GRID};stroke-width:1{"" if t == 0 else ";stroke-dasharray:3 4"}"/>')
        body.append(_text(x, height - 5, fmt(t, kind), size=11))
    for i, lab in enumerate(labels):
        y = top + i * row
        body.append(_text(left - 8, y + row / 2 + 4, lab if len(lab) <= 22 else lab[:21] + "…", anchor="end",
                          fill=INK2))
        acc = 0.0
        parts = [(s, max(0, s["values"][i] or 0) if i < len(s["values"]) else 0) for s in ss]
        visible = [p for p in parts if p[1] > 0]
        for k, (s, v) in enumerate(visible):
            xa, xb = x_of(acc), x_of(acc + v)
            acc += v
            tip = f"{lab} · {s['name']}: {fmt(v, kind, False)}"
            if sums[i] and not percent_scale:
                tip += f" ({round(100 * v / sums[i])}%)"
            if k == len(visible) - 1:
                d = _hbar_path(xa, y + 5, xb, row - 10)
            else:
                d = f"M{xa:.1f},{y + 5:.1f}H{max(xa, xb - 2):.1f}V{y + row - 5:.1f}H{xa:.1f}Z"  # 2px gap
            body.append(f'<path d="{d}" style="fill:{s["color"]}"><title>{_e(tip)}</title></path>')
        if totals and not percent_scale:
            body.append(_text(x_of(acc) + 6, y + row / 2 + 4, fmt(sums[i], kind), anchor="start", fill=INK2, size=11))
    desc = "Stacked bar chart. " + " ".join(_summary(s["name"], labels, s["values"], kind) for s in ss)
    legend = _legend([s["name"] for s in ss], [s["color"] for s in ss])
    return _figure(_svg(width, height, title, desc, "".join(body)), legend)


def grouped(labels, series, *, kind="num", title="", width=560, height=240, domain=None):
    """Vertical grouped bars: one cluster per category, one bar per series."""
    labels = [str(lab) for lab in labels]
    ss = _series(series)
    allv = [v for s in ss for v in s["values"]]
    if not labels or all(v is None for v in allv):
        return empty(title)
    lo, hi, ticks = _domain(allv, domain)
    left, top, bottom, right = _left_margin(ticks, kind), 14, 30, width - 10
    ph = height - top - bottom
    n, k = len(labels), len(ss)
    slot = (right - left) / n

    def y_of(v):
        return top + ph - (v - lo) / (hi - lo) * ph

    body = [_yaxis(ticks, y_of, left, right, kind)]
    inner = slot * 0.78
    bw = max(2.0, min(28, inner / k - 2))
    step = _label_step(labels, slot)
    y0 = y_of(0)
    for i, lab in enumerate(labels):
        start = left + i * slot + (slot - (bw + 2) * k + 2) / 2
        if i % step == 0:
            body.append(_text(left + i * slot + slot / 2, height - 10, lab))
        for j, s in enumerate(ss):
            v = s["values"][i] if i < len(s["values"]) else None
            if v is None:
                continue
            x = start + j * (bw + 2)
            body.append(f'<path d="{_bar_path(x, y0, bw, y_of(v))}" style="fill:{s["color"]}">'
                        f'<title>{_e(f"{lab} · {s["name"]}: {fmt(v, kind, False)}")}</title></path>')
    desc = "Grouped bar chart. " + " ".join(_summary(s["name"], labels, s["values"], kind) for s in ss)
    legend = _legend([s["name"] for s in ss], [s["color"] for s in ss])
    return _figure(_svg(width, height, title, desc, "".join(body)), legend)


# ------------------------------------------------------------------ donut
def donut(labels, values, *, kind="num", title="", colors=None, size=200):
    """Part-to-whole for at most 5 parts (the smallest extras fold into "Other")."""
    parts = [(str(lab), num(v) or 0) for lab, v in zip(labels, values)]
    parts = [p for p in parts if p[1] > 0]
    total = sum(v for _, v in parts)
    if not parts or total <= 0:
        return empty(title)
    if len(parts) > 5:
        parts.sort(key=lambda p: -p[1])
        parts = parts[:4] + [("Other", sum(v for _, v in parts[4:]))]
    cols = list(colors or SERIES)
    cx = cy = size / 2
    r_out, r_in = size / 2 - 4, size / 2 - 30
    body, angle = [], -math.pi / 2
    for i, (lab, v) in enumerate(parts):
        c = cols[i % len(cols)]
        tip = f"{lab}: {fmt(v, kind, False)} ({round(100 * v / total)}%)"
        if len(parts) == 1:
            body.append(f'<circle cx="{cx}" cy="{cy}" r="{(r_out + r_in) / 2}" style="fill:none;stroke:{c};'
                        f'stroke-width:{r_out - r_in}"><title>{_e(tip)}</title></circle>')
            break
        sweep = 2 * math.pi * v / total
        a0, a1 = angle, angle + sweep
        angle = a1
        large = 1 if sweep > math.pi else 0
        p = [(cx + r * math.cos(a), cy + r * math.sin(a)) for r, a in
             ((r_out, a0), (r_out, a1), (r_in, a1), (r_in, a0))]
        d = (f"M{p[0][0]:.2f},{p[0][1]:.2f}A{r_out},{r_out} 0 {large} 1 {p[1][0]:.2f},{p[1][1]:.2f}"
             f"L{p[2][0]:.2f},{p[2][1]:.2f}A{r_in},{r_in} 0 {large} 0 {p[3][0]:.2f},{p[3][1]:.2f}Z")
        body.append(f'<path d="{d}" style="fill:{c};stroke:{SURFACE};stroke-width:2"><title>{_e(tip)}</title></path>')
    body.append(_text(cx, cy + 2, fmt(total, kind), fill="var(--ink)", size=20, weight=700))
    body.append(_text(cx, cy + 20, "total", size=11))
    desc = "Donut chart. " + "; ".join(f"{lab} {fmt(v, kind, False)} ({round(100 * v / total)}%)"
                                       for lab, v in parts) + "."
    legend = '<div class="chart-legend chart-legend-col">' + "".join(
        f'<span><i style="background:{cols[i % len(cols)]}"></i>{_e(lab)} '
        f'<b>{_e(fmt(v, kind))}</b> <em>{round(100 * v / total)}%</em></span>'
        for i, (lab, v) in enumerate(parts)) + "</div>"
    svg = _svg(size, size, title, desc, "".join(body)).replace(
        "width:100%", f"width:100%;max-width:{size}px", 1)
    return mark_safe(f'<figure class="chart chart-donut">{svg}{legend}</figure>')


# ------------------------------------------------------------------ sparkline
def sparkline(values, *, kind="num", title="", width=120, height=32, color=None):
    vals = [num(v) for v in values]
    pts = [(i, v) for i, v in enumerate(vals) if v is not None]
    if not pts:
        return mark_safe("")
    lo, hi = min(v for _, v in pts), max(v for _, v in pts)
    if hi == lo:
        lo, hi = lo - 1, hi + 1
    n = len(vals)

    def xy(i, v):
        x = 3 + (i * (width - 6) / (n - 1) if n > 1 else (width - 6) / 2)
        return x, height - 3 - (v - lo) / (hi - lo) * (height - 6)

    c = color or SERIES[0]
    coords = [xy(i, v) for i, v in pts]
    path = "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in coords)
    lx, ly = coords[-1]
    desc = f"Trend of {len(pts)} values, latest {fmt(pts[-1][1], kind, False)}, " \
           f"range {fmt(min(v for _, v in pts), kind, False)} to {fmt(max(v for _, v in pts), kind, False)}."
    body = (f'<path d="{path}" style="fill:none;stroke:{c};stroke-width:2;stroke-linejoin:round;'
            f'stroke-linecap:round"/><circle cx="{lx:.1f}" cy="{ly:.1f}" r="3" style="fill:{c}"/>')
    i = next(_ids)
    return mark_safe(f'<svg class="sparkline" viewBox="0 0 {width} {height}" role="img" '
                     f'aria-label="{_e((title + ". ") if title else "")}{_e(desc)}" aria-labelledby="cht{i}" '
                     f'style="width:{width}px;max-width:100%;height:auto" xmlns="http://www.w3.org/2000/svg">'
                     f'<title id="cht{i}">{_e(title or desc)}</title><desc>{_e(desc)}</desc>{body}</svg>')


# ------------------------------------------------------------------ dataset → chart
_MONTH = re.compile(r"^([A-Z][a-z]{2}) (\d{4})$")


def short_months(labels):
    """["Dec 2025", "Jan 2026", "Feb 2026"] → ["Dec '25", "Jan '26", "Feb"]: the year shows on the first
    label and each January. Returns None when the labels are not all months."""
    parts = [_MONTH.match(lab) for lab in labels]
    if not labels or not all(parts):
        return None
    return [f"{p.group(1)} '{p.group(2)[2:]}" if i == 0 or p.group(1) == "Jan" else p.group(1)
            for i, p in enumerate(parts)]


def has_data(data):
    """True when the chart columns hold at least one non-zero number."""
    spec = (data or {}).get("chart") or {}
    ys = spec.get("y", [1])
    return any(num(r[i]) for r in data.get("rows", []) for i in ys if i < len(r)
               if str(r[spec.get("x", 0)]) not in set(spec.get("exclude", ())))


def from_dataset(data, *, compact=False):
    """Render a dataset's optional "chart" spec:
    {"type": line|bar|hbar|stacked|grouped|histogram|donut, "x": label column, "y": [value columns],
     "kind": money|pct|num, "names": [...], "colors": [...], "exclude": [row labels], "limit": n,
     "signed": bool, "domain": (lo, hi), "percent_scale": bool, "dash": [series index]}"""
    if not data:
        return ""
    spec = data.get("chart")
    if not spec:
        return ""
    title = spec.get("title") or data.get("title", "")
    x = spec.get("x", 0)
    rows = [r for r in data.get("rows", []) if str(r[x]) not in set(spec.get("exclude", ()))]
    if spec.get("limit"):
        rows = rows[:spec["limit"]]
    if not rows:
        return empty(title)
    labels = [str(r[x]) for r in rows]
    months = short_months(labels)
    labels = months or labels
    ys = spec.get("y", [1])
    if not has_data(data):
        return empty(title)
    cols = data.get("columns", [])
    names = spec.get("names") or [str(cols[i]).replace(" ₦", "").replace(" %", "") if i < len(cols) else ""
                                  for i in ys]
    colors = spec.get("colors") or [SERIES[i % len(SERIES)] for i in range(len(ys))]
    series = [{"name": nm, "values": [r[i] if i < len(r) else None for r in rows], "color": c,
               "dash": k in spec.get("dash", ())}
              for k, (i, nm, c) in enumerate(zip(ys, names, colors))]
    kind = spec.get("kind", "num")
    w = 460 if compact else 640
    h = 210 if compact else 260
    t = spec.get("type", "bar")
    if t == "line":
        return line(labels, series, kind=kind, title=title, width=w, height=h, domain=spec.get("domain"))
    if t == "stacked":
        return stacked(labels, series, kind=kind, title=title, width=w, percent_scale=spec.get("percent_scale", False))
    if t == "grouped":
        return grouped(labels, series, kind=kind, title=title, width=w, height=h, domain=spec.get("domain"))
    if t == "donut":
        return donut(labels, series[0]["values"], kind=kind, title=title, colors=spec.get("colors"),
                     size=180 if compact else 210)
    if t == "histogram":
        return histogram(labels, series[0]["values"], title=title, width=w, height=h, name=names[0])
    if t == "hbar":
        return hbar(labels, series[0]["values"], kind=kind, title=title, width=w, signed=spec.get("signed", False),
                    domain=spec.get("domain"), name=names[0], color=colors[0])
    return bar(labels, series[0]["values"], kind=kind, title=title, width=w, height=h, color=colors[0],
               signed=spec.get("signed", False), domain=spec.get("domain"), name=names[0], time=bool(months))
