from django.urls import path

from . import views

app_name = "growth"

urlpatterns = [
    path("platform/demo/", views.demo_home, name="demo_home"),
    path("platform/demo/create/", views.demo_create, name="demo_create"),
    path("platform/demo/<int:pk>/delete/", views.demo_delete, name="demo_delete"),
    path("platform/demo/login/<int:pk>/", views.demo_sign_in_as, name="demo_sign_in_as"),
    path("demo/return/", views.demo_return, name="demo_return"),
    path("app/growth/refer/", views.refer, name="refer"),
    path("app/growth/setup/dismiss/", views.setup_dismiss, name="setup_dismiss"),
    path("pricing/", views.sales, name="sales"),
]
