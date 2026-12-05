from django.urls import path

from . import views

app_name = "academics"

urlpatterns = [
    path("", views.home, name="home"),
    path("setup/", views.setup, name="setup"),
    path("subjects/", views.subjects, name="subjects"),
    path("classes/new/", views.class_create, name="class_create"),
    path("classes/<int:pk>/", views.class_detail, name="class"),
    path("classes/<int:pk>/edit/", views.class_edit, name="class_edit"),
    path("classes/<int:pk>/subjects/", views.class_assign_subject, name="class_assign_subject"),
    path("classes/<int:pk>/subjects/<int:cs_pk>/remove/", views.class_remove_subject, name="class_remove_subject"),
    path("classes/<int:pk>/enroll/", views.class_enroll, name="class_enroll"),
]
