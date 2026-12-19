from django.urls import path

from . import views

app_name = "consent"
urlpatterns = [
    path("", views.home, name="home"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/signed/<int:response_pk>/", views.signed_copy, name="signed_copy"),
    path("mine/", views.parent_home, name="parent_home"),
    path("mine/<int:pk>/<int:student_pk>/", views.sign, name="sign"),
]
