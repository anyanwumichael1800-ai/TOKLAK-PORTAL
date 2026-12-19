from django.urls import path

from . import views

app_name = "billing"

urlpatterns = [
    path("platform/addons/", views.admin_addon, name="admin_addon"),
    path("", views.home, name="home"),
    path("checkout/<slug:code>/", views.checkout, name="checkout"),
    path("me/", views.me, name="me"),
    path("me/checkout/<slug:code>/", views.me_checkout, name="me_checkout"),
    path("admin/plans/", views.admin_plans, name="admin_plans"),
    path("admin/schools/<int:pk>/subscription/", views.admin_set_subscription, name="admin_set_subscription"),
]
