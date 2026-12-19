from django.urls import path

from . import views

app_name = "attendance"

urlpatterns = [
    path("", views.home, name="home"),
    path("mine/", views.mine, name="mine"),
    path("analytics/", views.analytics, name="analytics"),
    path("settings/", views.attendance_settings, name="settings"),
    path("classes/<int:pk>/", views.register, name="register"),
    path("classes/<int:pk>/report/", views.class_report, name="class_report"),
]
