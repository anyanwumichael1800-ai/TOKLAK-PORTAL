from django.urls import path

from . import views

app_name = "help"

urlpatterns = [
    path("", views.home, name="home"),
    path("topics/<slug:cat>/", views.category, name="category"),
    path("articles/<slug:slug>/", views.article, name="article"),
    path("release-notes/", views.release_notes, name="release_notes"),
    path("status/", views.status, name="status"),
    path("contact/", views.contact, name="contact"),
    path("tickets/", views.tickets, name="tickets"),
    path("tickets/<int:pk>/", views.ticket, name="ticket"),
    path("tickets/<int:pk>/reply/", views.ticket_reply, name="ticket_reply"),
    path("tickets/<int:pk>/close/", views.ticket_close, name="ticket_close"),
]
