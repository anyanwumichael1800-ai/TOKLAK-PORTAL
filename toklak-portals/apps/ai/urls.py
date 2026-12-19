from django.urls import path

from . import views

app_name = "ai"

urlpatterns = [
    path("", views.home, name="home"),
    path("send/", views.send, name="send"),
    path("workspaces/", views.workspaces, name="workspaces"),
    path("tasks/", views.tasks, name="tasks"),
    path("c/<int:pk>/", views.home, name="conversation"),
    path("c/<int:pk>/send/", views.send, name="send_to"),
    path("c/<int:pk>/delete/", views.delete, name="delete"),
    path("actions/<int:pk>/", views.action, name="action"),
    path("api/ask/", views.api_ask, name="api_ask"),
    path("api/actions/<int:pk>/", views.api_action, name="api_action"),
    path("api/speak/<int:pk>/", views.api_speak, name="api_speak"),
    path("voice/", views.voice_settings, name="voice_settings"),
    path("voice/preview/<str:name>/", views.voice_preview, name="voice_preview"),
    path("voice/own/", views.own_voice_create, name="own_voice_create"),
    path("voice/own/delete/", views.own_voice_delete, name="own_voice_delete"),
    path("api/history/<int:pk>/", views.api_history, name="api_history"),
    path("import/", views.import_home, name="import_home"),
    path("import/<int:pk>/", views.import_job, name="import_job"),
]
