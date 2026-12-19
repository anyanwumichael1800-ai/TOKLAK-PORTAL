from django.urls import path

from . import views, views_more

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
    path("verify/", views_more.claims, name="claims"),
    path("income/", views_more.income, name="income"),
    path("budgets/", views_more.budgets, name="budgets"),
    path("ledger/", views_more.ledger, name="ledger"),
    path("reconcile/", views_more.reconcile, name="reconcile"),
    path("imports/", views_more.imports, name="imports"),
]
