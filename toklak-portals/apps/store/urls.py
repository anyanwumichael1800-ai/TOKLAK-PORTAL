from django.urls import path

from . import views

app_name = "store"

urlpatterns = [
    path("", views.home, name="home"),
    path("products/<int:pk>/", views.product, name="product"),
    path("pos/", views.pos, name="pos"),
    path("sales/", views.sales, name="sales"),
    path("sales/<int:pk>/", views.sale, name="sale"),
    path("sales/<int:pk>/refund/", views.refund, name="refund"),
]
