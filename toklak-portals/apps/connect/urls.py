from django.urls import path

from . import views

app_name = "connect"

urlpatterns = [
    path("", views.home, name="home"),
    path("search/", views.search, name="search"),
    path("requests/", views.requests_view, name="requests"),
    path("settings/", views.chat_settings, name="settings"),
    path("new/", views.new_conversation, name="new"),
    path("c/<int:pk>/", views.conversation, name="conversation"),
    path("c/<int:pk>/call/", views.call_start, name="call_start"),
    path("c/<int:pk>/call/join/", views.call_join, name="call_join"),
    path("c/<int:pk>/poll/", views.poll, name="poll"),
    path("messages/<int:pk>/report/", views.report, name="report"),
    path("reports/", views.reports, name="reports"),
    path("announcements/", views.announcements, name="announcements"),
    path("announcements/new/", views.compose, name="compose"),
    path("announcements/<int:pk>/", views.announcement, name="announcement"),
]
