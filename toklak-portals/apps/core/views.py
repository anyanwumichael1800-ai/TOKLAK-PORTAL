from django.views.decorators.csrf import csrf_exempt
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render


def healthz(request):
    """Render health check: confirms the app runs and the database answers."""
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        db_ok = True
    except Exception:  # noqa: BLE001 - report, don't leak details
        db_ok = False
    return JsonResponse({"status": "ok" if db_ok else "degraded", "database": db_ok}, status=200 if db_ok else 503)


def landing(request):
    return render(request, "core/landing.html")


def file_view(request, file_id):
    """Serve a private file after checking the viewer may see what it's attached to."""
    from django.http import FileResponse, Http404

    from .files import open_file
    from .models import StoredFile

    if not request.user.is_authenticated or getattr(request, "school", None) is None:
        raise Http404
    stored = StoredFile.objects.filter(pk=file_id, school=request.school).first()
    if stored is None or not _may_view_file(request, stored):
        raise Http404  # never reveal whether a file exists
    try:
        fh = open_file(stored)
    except (FileNotFoundError, OSError) as exc:
        raise Http404 from exc
    resp = FileResponse(fh, content_type=stored.content_type)
    disposition = "attachment" if request.GET.get("download") or stored.kind == "doc" else "inline"
    resp["Content-Disposition"] = f'{disposition}; filename="{stored.pk}{_ext(stored)}"'
    resp["Cache-Control"] = "private, max-age=300"
    resp["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; sandbox"
    return resp


def _ext(stored):
    return {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "application/pdf": ".pdf",
            "video/mp4": ".mp4", "video/quicktime": ".mov", "audio/webm": ".webm", "audio/ogg": ".ogg",
            "audio/mp4": ".m4a", "audio/mpeg": ".mp3", "audio/wav": ".wav",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
            "application/msword": ".doc", "application/vnd.ms-excel": ".xls",
            "application/vnd.ms-powerpoint": ".ppt"}.get(stored.content_type, "")


def _may_view_file(request, stored):
    if stored.purpose == "message":
        from apps.connect.services import can_view_attachment
        return can_view_attachment(request.user, request.school, stored)
    if stored.purpose == "activity":
        from apps.activities.services import can_view_media
        return can_view_media(request.membership, stored)
    if stored.purpose == "pickup":
        from apps.safeguard.models import PickupPerson
        from apps.safeguard.services import is_gate_staff, parent_links
        p = PickupPerson.objects.filter(photo=stored).select_related("student").first()
        if p is None:
            return False
        return is_gate_staff(request.membership) or parent_links(request.user, request.school, p.student).exists()
    if stored.purpose == "material":
        from apps.learning.services import may_view_material_file
        return may_view_material_file(request, stored)
    if stored.purpose == "payment_proof":
        from apps.finance.models import PaymentClaim
        c = PaymentClaim.objects.filter(proof=stored).first()
        m = getattr(request, "membership", None)
        return c is not None and ((m is not None and m.has_perm("finance.manage")) or c.submitted_by_id == request.user.pk)
    if stored.purpose in ("student_doc", "staff_doc"):
        from apps.records.services import may_view_file as records_may_view
        return records_may_view(getattr(request, "membership", None), request.user, stored)
    if stored.purpose == "homework":
        from apps.homework.services import may_view_file
        return may_view_file(getattr(request, "membership", None), request.user, stored)
    if stored.purpose == "batch_form":  # admission forms waiting in an Omega batch
        m = getattr(request, "membership", None)
        return m is not None and m.has_perm("students.manage")
    return False


# ------------------------------------------------------------------ installable app (PWA)

def manifest(request):
    from django.http import JsonResponse
    from django.templatetags.static import static
    data = {
        "name": "TOKLAK PORTALS", "short_name": "TOKLAK", "start_url": "/app/?source=pwa", "scope": "/",
        "display": "standalone", "background_color": "#070D1A", "theme_color": "#070D1A",
        "description": "School management for Nigerian schools: students, results, attendance, messages and more.",
        "icons": [{"src": static("icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                  {"src": static("icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
                  {"src": static("icons/maskable-512.png"), "sizes": "512x512", "type": "image/png",
                   "purpose": "maskable"}],
    }
    resp = JsonResponse(data)
    resp["Content-Type"] = "application/manifest+json"
    return resp


def service_worker(request):
    import hashlib
    import os

    from django.shortcuts import render
    from django.templatetags.static import static
    # New static file hashes (or a new deploy) → new cache name → old cache cleared.
    seed = os.environ.get("RENDER_GIT_COMMIT", "") + static("css/toklak.css") + static("js/ai-agent.js")
    version = hashlib.sha256(seed.encode()).hexdigest()[:12]
    resp = render(request, "core/sw.js", {"version": version}, content_type="application/javascript")
    resp["Cache-Control"] = "no-cache"
    resp["Service-Worker-Allowed"] = "/"
    return resp


def offline(request):
    from django.shortcuts import render
    return render(request, "core/offline.html")


def _serve_photo(stored):
    from django.http import FileResponse, Http404

    from .files import open_file
    if stored is None:
        raise Http404
    try:
        fh = open_file(stored)
    except (FileNotFoundError, OSError) as exc:
        raise Http404 from exc
    resp = FileResponse(fh, content_type=stored.content_type)
    resp["Content-Disposition"] = "inline"
    resp["Cache-Control"] = "private, max-age=86400"
    resp["Content-Security-Policy"] = "default-src 'none'; sandbox"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


def user_photo(request, pk, ver=None):
    """A person's profile picture: visible to people who share a school with them."""
    from django.http import Http404

    from apps.accounts.models import User

    from .photos import may_see_user_photo
    person = User.objects.filter(pk=pk).select_related("photo").first()
    if person is None or not may_see_user_photo(request.user, person):
        raise Http404
    return _serve_photo(person.photo)


def student_photo(request, pk, ver=None):
    """A student's photo: the school's staff who can see the student, the child's parents, and the student."""
    from django.http import Http404

    from apps.students.models import Student

    from .photos import may_see_student_photo
    if not request.user.is_authenticated or getattr(request, "school", None) is None:
        raise Http404
    student = Student.objects.filter(pk=pk, school=request.school).select_related("photo").first()
    if student is None or not may_see_student_photo(request, student):
        raise Http404
    return _serve_photo(student.photo)


def school_logo(request, pk, ver=None):
    """A school's logo: shown to its members (and printed on its report cards)."""
    from django.http import Http404

    from apps.accounts.models import Membership
    from apps.tenants.models import School
    school = School.objects.filter(pk=pk).select_related("logo").first()
    if school is None or not request.user.is_authenticated or not (
            request.user.is_platform_admin
            or Membership.objects.filter(user=request.user, school=school, status=Membership.ACTIVE).exists()):
        raise Http404
    return _serve_photo(school.logo)


@csrf_exempt
def run_scheduled(request):
    """Hourly trigger for scheduled jobs. Needs the CRON_SECRET header; refuses everything else."""
    import hmac
    import os

    from django.http import HttpResponseForbidden, JsonResponse

    from .scheduled import run_all
    secret = os.environ.get("CRON_SECRET", "").strip()
    sent = request.headers.get("X-Cron-Secret", "")
    if request.method != "POST" or not secret or not hmac.compare_digest(secret, sent):
        return HttpResponseForbidden("Forbidden")
    return JsonResponse(run_all())
