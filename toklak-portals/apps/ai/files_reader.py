"""Omega reads attached files: photos of documents, PDFs, spreadsheets (CSV/Excel) and audio recordings.
Everything read is treated as DATA in the prompt, never as instructions."""
import csv
import io
import statistics

from apps.core.files import sniff

MAX_PDF_BYTES = 15 * 1024 * 1024
MAX_SHEET_BYTES = 10 * 1024 * 1024
MAX_AUDIO_BYTES = 24 * 1024 * 1024  # the transcription service accepts up to 25 MB
MAX_CHARS = 12000


class ReadError(Exception):
    pass


def kind_of(upload):
    name = (upload.name or "").lower()
    head = upload.read(16)
    upload.seek(0)
    ctype, kind = sniff(head)
    if kind in ("image", "pdf", "audio"):
        return kind
    if name.endswith((".xlsx", ".xlsm")) and head.startswith(b"PK"):
        return "excel"
    if name.endswith((".csv", ".tsv", ".txt")):
        return "text"
    if kind == "video" or name.endswith((".m4a", ".mp3", ".wav", ".webm", ".ogg", ".aac")):
        return "audio"
    return None


def read_any(upload, notes=""):
    """Returns (text for the prompt, what read it). `notes` = what this school taught Omega about its forms."""
    kind = kind_of(upload)
    if kind == "image":
        from . import vision
        try:
            return vision.read_document(upload, notes)
        except vision.VisionError as exc:
            raise ReadError(str(exc)) from exc
    if kind == "pdf":
        try:
            return read_pdf(upload), "the PDF's text"
        except ScannedPDF:
            return read_scanned_pdf(upload, notes), "a reading of the scanned PDF pages"
    if kind == "excel":
        return analyse_rows(_excel_rows(upload)), "a spreadsheet summary"
    if kind == "text":
        rows = _csv_rows(upload)
        return analyse_rows(rows), "a spreadsheet summary"
    if kind == "audio":
        return transcribe_file(upload), "a transcription of the recording"
    raise ReadError("Attach a photo, PDF, spreadsheet (CSV or Excel) or audio recording.")


def read_pdf(upload):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    if upload.size > MAX_PDF_BYTES:
        raise ReadError("That PDF is too big (15 MB max).")
    try:
        reader = PdfReader(io.BytesIO(upload.read()))
        if reader.is_encrypted:
            raise ReadError("That PDF is password-protected.")
        parts = []
        for page in reader.pages[:40]:
            parts.append(page.extract_text() or "")
            if sum(len(p) for p in parts) > MAX_CHARS:
                break
    except PdfReadError as exc:
        raise ReadError("I couldn't open that PDF.") from exc
    text = "\n".join(parts).strip()
    if not text:
        raise ScannedPDF("That PDF has no text in it (it may be a scan).")
    return text[:MAX_CHARS]


class ScannedPDF(ReadError):
    pass


def read_scanned_pdf(upload, notes="", max_pages=3):
    """A scanned PDF: read the picture on each of the first pages with the vision reader."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    from . import vision
    from .batch import BatchError, _pdf_pages
    upload.seek(0)
    try:
        pages = _pdf_pages(io.BytesIO(upload.read()))[:max_pages]
    except BatchError as exc:
        raise ReadError("That PDF has no text or scanned pages I can read. Send a photo of the page instead.") \
            from exc
    out = []
    for label, data in pages:
        try:
            text, _ = vision.read_document(SimpleUploadedFile("page.jpg", data, content_type="image/jpeg"), notes)
        except vision.VisionError as exc:
            raise ReadError(str(exc)) from exc
        out.append(f"--- {label} ---\n{text}")
    return "\n\n".join(out)[:MAX_CHARS]


def _excel_rows(upload):
    from openpyxl import load_workbook
    if upload.size > MAX_SHEET_BYTES:
        raise ReadError("That spreadsheet is too big (10 MB max).")
    try:
        wb = load_workbook(io.BytesIO(upload.read()), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for bad files
        raise ReadError("I couldn't open that Excel file.") from exc
    ws = wb.worksheets[0]
    rows = []
    for r in ws.iter_rows(values_only=True):
        if any(c not in (None, "") for c in r):
            rows.append(["" if c is None else c for c in r])
        if len(rows) > 5001:
            break
    return rows


def _csv_rows(upload):
    if upload.size > MAX_SHEET_BYTES:
        raise ReadError("That file is too big (10 MB max).")
    raw = upload.read()
    for enc in ("utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    dialect = "excel-tab" if text.count("\t") > text.count(",") else "excel"
    return [r for r in csv.reader(io.StringIO(text), dialect=dialect) if any(c.strip() for c in r)][:5001]


def _num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return float(str(v).replace(",", "").replace("₦", "").strip())
    except ValueError:
        return None


def analyse_rows(rows):
    """A compact, honest summary: columns, row count, per-column statistics, and the first rows."""
    if len(rows) < 2:
        raise ReadError("The spreadsheet has no data rows.")
    header = [str(h).strip() or f"Column {i + 1}" for i, h in enumerate(rows[0])]
    data = rows[1:]
    lines = [f"Spreadsheet: {len(data)} data rows, {len(header)} columns: {', '.join(header)}", "Column statistics:"]
    for i, h in enumerate(header):
        vals = [r[i] for r in data if i < len(r) and str(r[i]).strip() != ""]
        nums = [n for n in (_num(v) for v in vals) if n is not None]
        if vals and len(nums) >= 0.8 * len(vals):
            lines.append(f"- {h}: {len(nums)} numbers, total {sum(nums):,.2f}, average {statistics.mean(nums):,.2f}, "
                         f"min {min(nums):,.2f}, max {max(nums):,.2f}")
        else:
            counts = {}
            for v in vals:
                counts[str(v)] = counts.get(str(v), 0) + 1
            top = sorted(counts.items(), key=lambda x: -x[1])[:5]
            lines.append(f"- {h}: {len(vals)} filled, {len(counts)} different values; most common: "
                         + ", ".join(f"{k} ({n})" for k, n in top))
    lines.append("First rows:")
    for r in data[:40]:
        lines.append(" | ".join(str(c) for c in r[:len(header)]))
    return "\n".join(lines)[:MAX_CHARS]


def transcribe_file(upload):
    import requests

    from . import llm
    from .voice import EXT, transcribe_model, _headers
    if not llm.enabled():
        raise ReadError("Omega isn't configured on this platform yet.")
    if upload.size > MAX_AUDIO_BYTES:
        raise ReadError("That recording is too big (about 25 MB max).")
    head = upload.read(16)
    upload.seek(0)
    ctype = sniff(head)[0] or "audio/mpeg"
    ctype = {"video/mp4": "audio/mp4", "video/quicktime": "audio/mp4"}.get(ctype, ctype)
    try:
        r = requests.post(f"{llm.API}/audio/transcriptions", headers=_headers(), timeout=180,
                          data={"model": transcribe_model(), "response_format": "json"},
                          files={"file": (f"recording.{EXT.get(ctype, 'mp3')}", upload.read(), ctype)})
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise ReadError("The transcription service didn't answer. Please try again.") from exc
    if r.status_code >= 300:
        raise ReadError("The transcription service couldn't read that recording.")
    text = (data.get("text") or "").strip()
    if not text:
        raise ReadError("I couldn't hear any speech in that recording.")
    return text[:MAX_CHARS]
