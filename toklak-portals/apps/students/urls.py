from django.urls import path

from . import views

app_name = "students"

urlpatterns = [
    path("", views.student_list, name="list"),
    path("new/", views.student_create, name="create"),
    path("remove-test/", views.remove_test_students, name="remove_test"),
    path("duplicates/", views.remove_duplicates, name="remove_duplicates"),
    path("me/", views.my_record, name="me"),
    path("admissions/", views.admissions, name="admissions"),
    path("admissions/new/", views.application_create, name="application_create"),
    path("admissions/<int:pk>/", views.application_detail, name="application"),
    path("<int:pk>/", views.student_detail, name="detail"),
    path("<int:pk>/edit/", views.student_edit, name="edit"),
    path("<int:pk>/photo/", views.student_photo, name="photo"),
    path("<int:pk>/status/", views.student_status, name="status"),
    path("<int:pk>/class/", views.student_change_class, name="change_class"),
    path("<int:pk>/link-guardian/", views.student_link_guardian, name="link_guardian"),
    path("<int:pk>/invite/", views.student_invite, name="invite"),
]
