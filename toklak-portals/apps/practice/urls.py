from django.urls import path

from . import views

app_name = "practice"
urlpatterns = [
    path("", views.home, name="home"),
    path("start/", views.start, name="start"),
    path("<int:pk>/take/", views.take, name="take"),
    path("<int:pk>/", views.result, name="result"),
    path("<int:pk>/explain/<int:qid>/", views.explain, name="explain"),
    path("bank/<int:pk>/settings/", views.bank_settings, name="bank_settings"),
]
