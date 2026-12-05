from django.urls import path

from . import views
from .sections import MODULE_SECTIONS

app_name = "ops"

urlpatterns = [path(f"{slug}/", views.section, {"module": slug}, name=slug) for slug in MODULE_SECTIONS] + [
    path("transport/routes/<int:pk>/map/", views.route_map, name="route_map"),
    path("<slug:module>/<slug:key>/", views.section, name="section"),
    path("<slug:module>/<slug:key>/<int:pk>/edit/", views.edit_record, name="edit"),
    path("<slug:module>/<slug:key>/<int:pk>/<slug:name>/", views.action, name="action"),
]
