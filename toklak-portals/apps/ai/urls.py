from django.urls import path

from . import views, views_control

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
    path("api/actions/<int:pk>/undo/", views.api_undo, name="api_undo"),
    path("actions/<int:pk>/undo/", views.undo, name="undo"),
    path("settings/", views_control.omega_settings, name="settings"),
    path("lessons/<int:pk>/delete/", views_control.delete_lesson, name="delete_lesson"),
    path("batch/", views_control.batch_home, name="batch"),
    path("batch/<int:pk>/", views_control.batch_review, name="batch_review"),
    path("batch/<int:pk>/read/<int:n>/", views_control.batch_read, name="batch_read"),
    path("batch/<int:pk>/add/", views_control.batch_add, name="batch_add"),
    path("batch/<int:pk>/register/", views_control.batch_register_part, name="batch_register_part"),
    path("briefing/", views_control.briefing_page, name="briefing"),
    path("setup/", views_control.school_setup, name="school_setup"),
    path("setup/done/", views_control.setup_done, name="setup_done"),
    path("onboarding/", views_control.onboarding_mark, name="onboarding"),
    path("help/", views_control.omega_help, name="help"),
    path("api/speak/<int:pk>/", views.api_speak, name="api_speak"),
    path("voice/", views.voice_settings, name="voice_settings"),
    path("voice/preview/<str:name>/", views.voice_preview, name="voice_preview"),
    path("voice/own/", views.own_voice_create, name="own_voice_create"),
    path("voice/own/delete/", views.own_voice_delete, name="own_voice_delete"),
    path("api/history/<int:pk>/", views.api_history, name="api_history"),
    path("api/chats/", views.api_chats, name="api_chats"),
    path("import/", views.import_home, name="import_home"),
    path("import/<int:pk>/", views.import_job, name="import_job"),
]
