from django.urls import path

from . import views

app_name = "earlywarning"
urlpatterns = [
    path("", views.home, name="home"),
    path("<int:pk>/follow-up/", views.followup, name="followup"),
]
