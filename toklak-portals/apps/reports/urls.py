from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("", views.home, name="home"),
    path("export/<slug:key>.csv", views.export, name="export"),
    path("custom/", views.custom, name="custom"),
    path("custom/<int:pk>/", views.saved, name="saved"),
]
