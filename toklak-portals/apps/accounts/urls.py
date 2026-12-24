from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import settings_more, views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("login/code/", views.login_2fa, name="login_2fa"),
    path("verify/<str:token>/", views.verify_email, name="verify_email"),
    path("verify-email/", views.verify_needed, name="verify_needed"),
    path("settings/two-step/", views.twofactor_settings, name="twofactor"),
    path("password-reset/", auth_views.PasswordResetView.as_view(
        template_name="accounts/password_reset.html",
        email_template_name="accounts/password_reset_email.txt",
        subject_template_name="accounts/password_reset_subject.txt",
        success_url=reverse_lazy("accounts:password_reset_done")), name="password_reset"),
    path("password-reset/sent/", auth_views.PasswordResetDoneView.as_view(
        template_name="accounts/password_reset_done.html"), name="password_reset_done"),
    path("password-reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        template_name="accounts/password_reset_confirm.html",
        success_url=reverse_lazy("accounts:password_reset_complete")), name="password_reset_confirm"),
    path("password-reset/complete/", auth_views.PasswordResetCompleteView.as_view(
        template_name="accounts/password_reset_complete.html"), name="password_reset_complete"),
    path("register-school/", views.register_school, name="register_school"),
    path("join/admin/<str:token>/", views.join_admin, name="join_admin"),
    path("join/teacher/", views.join_teacher, name="join_teacher"),
    path("join/staff/", views.join_staff, name="join_staff"),
    path("waiting/", views.waiting, name="waiting"),
    path("join/parent/", views.parent_info, name="parent_info"),
    path("invite/<str:token>/", views.accept_invite, name="accept_invite"),
    path("no-school/", views.no_school, name="no_school"),
    path("switch-school/", views.switch_school, name="switch_school"),
    path("settings/", views.settings_home, name="settings"),
    path("settings/profile/", views.profile, name="profile"),
    path("settings/school/", views.school_profile, name="school_profile"),
    path("settings/profile/photo/", views.profile_photo, name="profile_photo"),
    path("settings/school/logo/", views.school_logo, name="school_logo"),
    path("settings/members/", views.members, name="members"),
    path("settings/members/<int:pk>/remove/", views.member_remove, name="member_remove"),
    path("settings/members/<int:pk>/role/", views.member_change_role, name="member_change_role"),
    path("settings/members/<int:pk>/decide/", views.member_decide, name="member_decide"),
    path("settings/invitations/", views.invitations, name="invitations"),
    path("settings/invitations/<int:pk>/revoke/", views.invitation_revoke, name="invitation_revoke"),
    path("settings/join-codes/", views.join_codes, name="join_codes"),
    path("settings/roles/", views.roles, name="roles"),
    path("settings/roles/<int:pk>/", views.role_edit, name="role_edit"),
    path("settings/members/<int:pk>/restore/", views.member_restore, name="member_restore"),
    path("settings/audit-log/", views.audit_log, name="audit_log"),
    path("integrations/", views.integrations, name="integrations"),
    path("settings/academic/", settings_more.academic_settings, name="academic_settings"),
    path("settings/data/", settings_more.data_management, name="data_management"),
    path("settings/data/export/", settings_more.export_data, name="export_data"),
    path("settings/data/erase/", settings_more.erasure_request, name="erasure_request"),
    path("settings/data/erase/cancel/", settings_more.erasure_cancel, name="erasure_cancel"),
]
