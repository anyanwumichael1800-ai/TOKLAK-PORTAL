from django.urls import path

from . import views

app_name = "results"

urlpatterns = [
    path("", views.home, name="home"),
    path("setup/", views.setup, name="setup"),
    path("promotion/", views.promotion, name="promotion"),
    path("mine/", views.mine, name="mine"),
    path("child/", views.child, name="child"),
    path("classes/<int:class_id>/subjects/<int:subject_id>/", views.sheet, name="sheet"),
    path("classes/<int:class_id>/reports/", views.class_reports, name="class_reports"),
    path("classes/<int:class_id>/reports/print/", views.class_print, name="class_print"),
    path("classes/<int:class_id>/ratings/", views.ratings, name="ratings"),
    path("rating-items/", views.rating_items, name="rating_items"),
    path("students/<int:student_id>/report-card/", views.report_card, name="report_card"),
    path("students/<int:student_id>/report-card.pdf", views.report_card_pdf, name="report_card_pdf"),
    path("classes/<int:class_id>/reports.pdf", views.class_reports_pdf, name="class_reports_pdf"),
]
