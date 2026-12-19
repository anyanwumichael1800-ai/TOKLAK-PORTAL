from django.urls import path

from . import bus_views, views
from .sections import MODULE_SECTIONS

app_name = "ops"

urlpatterns = [path(f"{slug}/", views.section, {"module": slug}, name=slug) for slug in MODULE_SECTIONS] + [
    path("transport/routes/<int:pk>/map/", views.route_map, name="route_map"),
    path("transport/trips/", bus_views.trips_today, name="bus_trips"),
    path("transport/trips/history/", bus_views.trip_history, name="trip_history"),
    path("transport/trips/<int:pk>/", bus_views.trip, name="trip"),
    path("transport/trips/<int:pk>/scan/", bus_views.trip_scan, name="trip_scan"),
    path("transport/trips/<int:pk>/close/", bus_views.trip_close, name="trip_close"),
    path("transport/trips/<int:pk>/mark/<int:stop_pk>/", bus_views.trip_mark, name="trip_mark"),
    path("<slug:module>/overview/", views.overview, name="overview"),
    path("certificates/<int:pk>/print/", views.certificate_print, name="certificate_print"),
    path("certificates/alumni/message/", views.alumni_message, name="alumni_message"),
    path("<slug:module>/<slug:key>/", views.section, name="section"),
    path("<slug:module>/<slug:key>/<int:pk>/edit/", views.edit_record, name="edit"),
    path("<slug:module>/<slug:key>/<int:pk>/<slug:name>/", views.action, name="action"),
]
