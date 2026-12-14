from django.urls import path

from . import views

app_name = "clocking"

urlpatterns = [
    path("", views.today, name="today"),
    path("me/", views.me, name="me"),
    path("me/scan/", views.me_scan, name="me_scan"),
    path("me/correction/", views.correction_new, name="correction_new"),
    path("corrections/", views.corrections, name="corrections"),
    path("gate/", views.kiosk, name="kiosk"),
    path("gate/<int:gate_id>/", views.kiosk_gate, name="kiosk_gate"),
    path("gate/<int:gate_id>/code/", views.kiosk_code, name="kiosk_code"),
    path("gate/<int:gate_id>/card/", views.kiosk_card, name="kiosk_card"),
    path("gate/<int:gate_id>/admission/", views.kiosk_admission, name="kiosk_admission"),
    path("history/", views.history, name="history"),
    path("summary/", views.summary, name="summary"),
    path("staff/<int:user_id>/", views.staff_person, name="staff_person"),
    path("student/<int:pk>/", views.student_person, name="student_person"),
    path("settings/", views.settings_view, name="settings"),
    path("cards/", views.cards, name="cards"),
    path("cards/<int:pk>/replace/", views.card_replace, name="card_replace"),
]
