from django.urls import path

from . import views

app_name = "platform_admin"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("schools/", views.schools, name="schools"),
    path("schools/<int:pk>/", views.school_detail, name="school_detail"),
    path("schools/<int:pk>/status/", views.school_set_status, name="school_set_status"),
    path("schools/<int:pk>/erasure/<int:eid>/", views.erasure_action, name="erasure_action"),
    path("audit/", views.audit, name="audit"),
    path("owner/", views.owner, name="owner"),
    path("support/", views.support_tickets, name="support_tickets"),
    path("support/<int:pk>/", views.support_ticket, name="support_ticket"),
]
