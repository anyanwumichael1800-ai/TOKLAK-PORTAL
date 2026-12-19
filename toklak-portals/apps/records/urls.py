from django.urls import path

from . import views

app_name = "records"
urlpatterns = [
    path("students/<int:pk>/", views.student, name="student"),
    path("child/", views.child, name="child"),
    path("staff/<int:user_id>/", views.staff, name="staff"),
    path("departments/", views.departments, name="departments"),
]
