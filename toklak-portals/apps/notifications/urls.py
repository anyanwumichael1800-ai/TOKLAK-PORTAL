from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("<int:pk>/", views.open_notification, name="open"),
    path("read-all/", views.mark_all_read, name="read_all"),
    path("preferences/", views.preferences, name="preferences"),
    path("push-device/", views.push_device, name="push_device"),
    path("deliveries/", views.deliveries, name="deliveries"),
    path("rules/", views.rules, name="rules"),
    path("templates/", views.templates_view, name="templates"),
]
