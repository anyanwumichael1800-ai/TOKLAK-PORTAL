from django.conf import settings
from django.contrib import admin
from apps.events import views as events_views
from django.urls import include, path
from django.views.generic import RedirectView

from apps.core import views as core_views
from apps.finance import views as finance_views
from apps.ops import views as ops_views
from apps.safeguard import views as safeguard_views

urlpatterns = [
    path("", core_views.landing, name="landing"),
    path("healthz", core_views.healthz, name="healthz"),
    path("manifest.webmanifest", core_views.manifest, name="manifest"),
    path("sw.js", core_views.service_worker, name="service_worker"),
    path("offline/", core_views.offline, name="offline"),
    path("privacy/", safeguard_views.privacy, name="privacy"),
    # Short address to give staff: /join/staff/ → the Staff sign-up page.
    path("join/staff/", RedirectView.as_view(pattern_name="accounts:join_staff", query_string=True)),
    path("app/files/<uuid:file_id>/", core_views.file_view, name="file"),
    path("app/photos/user/<int:pk>/<str:ver>.img", core_views.user_photo, name="user_photo"),
    path("app/photos/student/<int:pk>/<str:ver>.img", core_views.student_photo, name="student_photo"),
    path("app/photos/school/<int:pk>/<str:ver>.img", core_views.school_logo, name="school_logo"),
    path("app/", include("apps.safeguard.urls")),
    path("app/", include("apps.dashboard.urls")),
    path("app/m/", include("apps.navigation.urls")),
    path("app/students/merits/", include("apps.merits.urls")),
    path("app/students/records/", include("apps.records.urls")),
    path("app/familylink/forms/", include("apps.consent.urls")),
    path("app/students/", include("apps.students.urls")),
    path("app/familylink/", include("apps.familylink.urls")),
    path("app/academics/", include("apps.academics.urls")),
    path("app/attendance/", include("apps.attendance.urls")),
    path("app/results/", include("apps.results.urls")),
    path("app/notifications/", include("apps.notifications.urls")),
    path("app/connect/", include("apps.connect.urls")),
    path("app/events/", include("apps.events.urls")),
    path("app/activities/", include("apps.activities.urls")),
    path("app/finance/", include("apps.finance.urls")),
    path("app/billing/", include("apps.billing.urls")),
    path("app/store/", include("apps.store.urls")),
    path("app/ai/", include("apps.ai.urls")),
    path("app/ops/", include("apps.ops.urls")),
    path("app/reports/", include("apps.reports.urls")),
    path("app/staff/", include("apps.staff.urls")),
    path("app/clocking/", include("apps.clocking.urls")),
    path("app/help/", include("apps.help.urls")),
    path("app/academics/plan/", include("apps.planning.urls")),
    path("app/academics/cbt/", include("apps.cbt.urls")),
    path("app/academics/practice/", include("apps.practice.urls")),
    path("app/academics/learning/", include("apps.learning.urls")),
    path("app/academics/homework/", include("apps.homework.urls")),
    path("app/academics/early-warning/", include("apps.earlywarning.urls")),
    path("webhooks/paystack", finance_views.webhook, name="paystack_webhook"),
    path("verify/<str:code>/", ops_views.verify_certificate, name="verify_certificate"),
    path("accounts/", include("apps.accounts.urls")),
    path("", include("apps.growth.urls")),
    path("calendar/<str:token>.ics", events_views.ics, name="calendar_ics"),
    path("internal/run-scheduled/", core_views.run_scheduled, name="run_scheduled"),
    path("", include("apps.whatsapp.urls")),
    path("platform/", include("apps.platform_admin.urls")),
]

# Django's built-in admin is for emergency data repair only; keep it off unless
# explicitly enabled, and never at a guessable path.
if getattr(settings, "DJANGO_ADMIN_PATH", ""):
    urlpatterns.append(path(settings.DJANGO_ADMIN_PATH, admin.site.urls))
