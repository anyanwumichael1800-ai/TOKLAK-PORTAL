from django.urls import path

from . import views

app_name = "safeguard"

urlpatterns = [
    path("familylink/safety/", views.parent, name="parent"),
    path("familylink/safety/approvals/", views.approvals, name="approvals"),
    path("gate/", views.gate, name="gate"),
    path("my-data/", views.my_data, name="my_data"),
    path("data-requests/", views.requests_view, name="requests"),
]
