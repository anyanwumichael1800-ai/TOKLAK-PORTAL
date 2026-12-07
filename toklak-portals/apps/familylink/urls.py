from django.urls import path

from apps.ops import bus_views

from . import views

app_name = "familylink"

urlpatterns = [
    path("", views.home, name="home"),
    path("my-children/", views.portal, name="portal"),
    path("my-children/switch/", views.portal_switch, name="portal_switch"),
    path("bus-pass/", bus_views.my_pass, name="bus_pass"),
    path("families/", views.families, name="families"),
    path("families/new/", views.family_create, name="family_create"),
    path("families/<int:pk>/", views.family_detail, name="family"),
    path("guardians/", views.guardians, name="guardians"),
    path("guardians/<int:pk>/", views.guardian_detail, name="guardian"),
    path("guardians/<int:pk>/verify/", views.guardian_verify, name="guardian_verify"),
    path("guardians/<int:pk>/add-child/", views.guardian_add_child, name="guardian_add_child"),
    path("guardians/<int:pk>/invite/", views.guardian_invite, name="guardian_invite"),
    path("guardians/<int:pk>/merge/", views.guardian_merge, name="guardian_merge"),
    path("families/<int:pk>/merge/", views.family_merge, name="family_merge"),
    path("links/<int:pk>/", views.link_edit, name="link_edit"),
    path("links/<int:pk>/end/", views.link_end, name="link_end"),
]
