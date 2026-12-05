from django.urls import path

from . import views

app_name = "cbt"

urlpatterns = [
    path("", views.home, name="home"),
    path("banks/<int:pk>/", views.bank, name="bank"),
    path("tests/new/", views.test_edit, name="test_new"),
    path("tests/<int:pk>/", views.test_detail, name="test"),
    path("tests/<int:pk>/edit/", views.test_edit, name="test_edit"),
    path("my-tests/", views.student_home, name="student_home"),
    path("my-tests/<int:pk>/take/", views.take, name="take"),
    path("attempts/<int:pk>/answer/", views.save_answer, name="answer"),
    path("attempts/<int:pk>/submit/", views.submit, name="submit"),
    path("attempts/<int:pk>/", views.result, name="result"),
]
