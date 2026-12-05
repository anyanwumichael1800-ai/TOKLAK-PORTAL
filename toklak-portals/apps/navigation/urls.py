from django.urls import path

from . import views

app_name = "navigation"

urlpatterns = [path("<slug:slug>/", views.module_page, name="module")]
