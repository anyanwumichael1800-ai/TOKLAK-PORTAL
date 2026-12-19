from django.urls import path

from . import views

app_name = "learning"
urlpatterns = [
    path("curriculum/", views.curriculum, name="curriculum"),
    path("materials/", views.materials, name="materials"),
    path("online/", views.lessons, name="lessons"),
    path("progress/", views.progress, name="my_progress"),
    path("progress/<int:pk>/", views.progress, name="progress"),
    path("analytics/", views.analytics, name="analytics"),
]
