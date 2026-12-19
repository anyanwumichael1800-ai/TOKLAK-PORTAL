from django.urls import path

from . import views

app_name = "merits"
urlpatterns = [
    path("", views.home, name="home"),
    path("houses/", views.houses, name="houses"),
    path("board/", views.board, name="board"),
    path("<int:pk>/void/", views.void, name="void"),
]
