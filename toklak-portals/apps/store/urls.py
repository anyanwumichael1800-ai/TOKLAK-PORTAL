from django.urls import path

from . import views, views_more

app_name = "store"

urlpatterns = [
    path("", views.home, name="home"),
    path("products/<int:pk>/", views.product, name="product"),
    path("pos/", views.pos, name="pos"),
    path("sales/", views.sales, name="sales"),
    path("sales/<int:pk>/", views.sale, name="sale"),
    path("sales/<int:pk>/refund/", views.refund, name="refund"),
    path("suppliers/", views_more.suppliers, name="suppliers"),
    path("purchase-orders/", views_more.purchase_orders, name="purchase_orders"),
    path("purchase-orders/<int:pk>/", views_more.purchase_order, name="purchase_order"),
    path("orders/", views_more.orders, name="orders"),
    path("shop/", views_more.shop, name="shop"),
    path("customers/", views_more.customers, name="customers"),
    path("reports/", views_more.reports, name="reports"),
    path("settings/", views_more.store_settings, name="settings"),
]
