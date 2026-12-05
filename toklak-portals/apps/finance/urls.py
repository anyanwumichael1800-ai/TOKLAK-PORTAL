from django.urls import path

from . import views

app_name = "finance"

urlpatterns = [
    path("", views.home, name="home"),
    path("fees/", views.fees, name="fees"),
    path("invoices/", views.invoices, name="invoices"),
    path("invoices/<int:pk>/", views.invoice, name="invoice"),
    path("receipts/<int:pk>/", views.receipt, name="receipt"),
    path("family/", views.family, name="family"),
    path("expenses/", views.expenses, name="expenses"),
    path("paystack/callback/", views.callback, name="callback"),
]
