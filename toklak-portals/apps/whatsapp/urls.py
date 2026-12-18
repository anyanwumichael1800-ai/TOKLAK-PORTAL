from django.urls import path

from . import views

app_name = "whatsapp"
urlpatterns = [
    path("webhooks/whatsapp", views.webhook, name="webhook"),
    path("app/whatsapp/", views.parent, name="parent"),
    path("app/whatsapp/code/", views.new_code, name="new_code"),
    path("app/whatsapp/unlink/", views.unlink, name="unlink"),
]
