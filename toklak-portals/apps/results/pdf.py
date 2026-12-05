"""Server-generated PDF report cards (ReportLab). Same data as the HTML card."""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BRAND = colors.HexColor("#1E40AF")


def _styles():
    ss = getSampleStyleSheet()
    return {
        "school": ParagraphStyle("school", parent=ss["Title"], fontSize=16, leading=19, textColor=BRAND, spaceAfter=2),
        "sub": ParagraphStyle("sub", parent=ss["Normal"], fontSize=9, textColor=colors.grey, alignment=1),
        "h": ParagraphStyle("h", parent=ss["Heading3"], fontSize=11, spaceBefore=8, spaceAfter=4),
        "n": ParagraphStyle("n", parent=ss["Normal"], fontSize=9, leading=12),
    }


def _n(v):
    """8.00 → 8, 12.50 → 12.5 (Decimal's own 'g' format keeps the zeros)."""
    if v is None:
        return ""
    t = f"{v:f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


def _esc(text):
    return (str(text or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _picture(stored, size=22 * mm):
    """A logo/photo as a fixed-size image for the PDF, or None (never breaks the PDF)."""
    if stored is None:
        return None
    try:
        import io

        from reportlab.platypus import Image as RLImage

        from apps.core.files import open_file
        with open_file(stored) as fh:
            data = io.BytesIO(fh.read())
        img = RLImage(data, width=size, height=size, kind="proportional")
        return img
    except Exception:  # noqa: BLE001
        return None


def _card_flowables(card, school):
    st = _styles()
    s, term = card["student"], card["term"]
    title = [Paragraph(_esc(school.name), st["school"])]
    sub = " · ".join(x for x in [getattr(school, "motto", ""), getattr(school, "address", "")] if x)
    if sub:
        title.append(Paragraph(_esc(sub), st["sub"]))
    title.append(Paragraph(f"<b>Report card</b> — {_esc(term.academic_year.name)} {_esc(term.name)}", st["sub"]))
    logo, photo = _picture(getattr(school, "logo", None)), _picture(getattr(s, "photo", None))
    if logo or photo:
        head = Table([[logo or "", title, photo or ""]], colWidths=[26 * mm, 128 * mm, 26 * mm])
        head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (2, 0), (2, 0), "RIGHT"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        out = [head]
    else:
        out = title
    out.append(Spacer(1, 4 * mm))
    info = [["Student", s.full_name, "Admission no.", s.admission_number],
            ["Class", getattr(card["school_class"], "name", "—"), "Gender", s.get_gender_display()]]
    att = card.get("attendance") or {}
    if att.get("total"):
        info.append(["Attendance", f"{att['attended']} of {att['total']} days ({att['rate']}%)", "", ""])
    t = Table(info, colWidths=[28 * mm, 62 * mm, 30 * mm, 50 * mm])
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("TEXTCOLOR", (0, 0), (0, -1), colors.grey),
                           ("TEXTCOLOR", (2, 0), (2, -1), colors.grey), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    out += [t, Spacer(1, 3 * mm)]

    comps = card["subjects"][0]["components"] if card["subjects"] else []
    head = ["Subject"] + [f"{c.name}\n/{_n(c.max_score)}" for c in comps] + ["Total", "%", "Grade", "Pos.", "Class avg"]
    rows = [head]
    for sub_row in card["subjects"]:
        vals = [_n(v) for v in sub_row["values"]]
        rows.append([sub_row["subject"].name] + vals + [_n(sub_row["total"]),
                     "" if sub_row["percent"] is None else f"{sub_row['percent']}", sub_row["grade"],
                     str(sub_row["position"] or ""), "" if sub_row["class_average"] is None else f"{sub_row['class_average']}"])
    if len(rows) == 1:
        rows.append(["No results published yet."] + [""] * (len(head) - 1))
    first = 45 * mm
    rest = (180 * mm - first) / (len(head) - 1)
    table = Table(rows, colWidths=[first] + [rest] * (len(head) - 1), repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BRAND), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (1, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F4F6")])]))
    out.append(table)
    summary = []
    if card["average"] is not None:
        summary.append(f"<b>Average:</b> {card['average']}%")
    if card["overall"]:
        summary.append(f"<b>Overall grade:</b> {_esc(card['overall'].grade)} ({_esc(card['overall'].remark)})")
    if card["position"]:
        summary.append(f"<b>Position:</b> {card['position']} of {card['class_size']}")
    if summary:
        out += [Spacer(1, 3 * mm), Paragraph(" &nbsp; · &nbsp; ".join(summary), st["n"])]
    ratings = card.get("ratings") or {}
    for cat, label in (("affective", "Character (affective)"), ("psychomotor", "Skills (psychomotor)")):
        items = ratings.get(cat) or []
        if items:
            out.append(Paragraph(label, st["h"]))
            out.append(Paragraph(" · ".join(f"{_esc(r['name'])}: {r['value']} ({_esc(r['label'])})" for r in items),
                                 st["n"]))
    c = card.get("comment")
    if c:
        if c.class_teacher_comment:
            out += [Paragraph("Class teacher's comment", st["h"]), Paragraph(_esc(c.class_teacher_comment), st["n"])]
        if c.principal_comment:
            out += [Paragraph("Principal's comment", st["h"]), Paragraph(_esc(c.principal_comment), st["n"])]
    if card.get("unpublished"):
        out += [Spacer(1, 3 * mm), Paragraph(f"<i>Draft: {card['unpublished']} subject(s) not yet published.</i>", st["n"])]
    if card["scheme"]:
        bands = " · ".join(f"{b.grade} {_n(b.min_score)}+" for b in card["scheme"].bands.all())
        out += [Spacer(1, 4 * mm), Paragraph(f"Grading: {_esc(bands)}", st["sub"])]
    return out


def render_cards(cards, school):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=f"{school.name} report cards", author="TOKLAK PORTALS")
    story = []
    for i, card in enumerate(cards):
        if i:
            story.append(PageBreak())
        story += _card_flowables(card, school)
    doc.build(story)
    return buf.getvalue()
