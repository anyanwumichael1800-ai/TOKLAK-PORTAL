from django.urls import path

from . import views

app_name = "staff"

urlpatterns = [
    path("", views.home, name="home"),
    path("me/", views.me, name="me"),
    path("<int:user_id>/edit/", views.edit, name="edit"),
    path("<int:user_id>/photo/", views.photo, name="photo"),
    path("payroll/", views.payroll, name="payroll"),
    path("payroll/<int:pk>/", views.run, name="run"),
    path("payslips/<int:pk>/", views.payslip, name="payslip"),
]
