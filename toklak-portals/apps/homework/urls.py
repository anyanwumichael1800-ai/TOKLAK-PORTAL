from django.urls import path

from . import views

app_name = "homework"
urlpatterns = [
    path("", views.home, name="home"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/mine/", views.student_detail, name="student_detail"),
]
