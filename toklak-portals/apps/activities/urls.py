from django.urls import path

from . import views

app_name = "activities"

urlpatterns = [
    path("", views.home, name="home"),
    path("new/", views.new, name="new"),
    path("review/", views.review_queue, name="review"),
    path("media/", views.media_library, name="media"),
    path("reports/", views.reports, name="reports"),
    path("<int:pk>/", views.detail, name="detail"),
]
