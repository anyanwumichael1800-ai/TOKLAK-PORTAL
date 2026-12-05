from django.urls import path

from . import views

app_name = "planning"

urlpatterns = [
    path("timetable/", views.timetable, name="timetable"),
    path("lesson-notes/", views.notes, name="notes"),
    path("lesson-notes/new/", views.note_edit, name="note_new"),
    path("lesson-notes/<int:pk>/", views.note, name="note"),
    path("lesson-notes/<int:pk>/edit/", views.note_edit, name="note_edit"),
]
