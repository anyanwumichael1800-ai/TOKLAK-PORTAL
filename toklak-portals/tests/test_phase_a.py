"""Phase A acceptance tests: tenancy, roles, joining, audit, navigation, platform console."""
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts import services
from apps.accounts.models import Membership, Role, User
from apps.core.models import AuditLog
from apps.navigation.registry import MODULES
from apps.tenants.middleware import SESSION_KEY
from apps.tenants.models import School

PW = "Str0ng-Passw0rd!"


def make_user(email, name="Test User"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = make_user("head@a.ng", "Head A")
        self.school = services.provision_school(name="Alpha Academy", head_user=self.head)
        self.head_m = Membership.objects.get(user=self.head, school=self.school)

        self.admin = make_user("admin@a.ng", "Admin A")
        self.admin_m = services.join_with_admin_token(self.admin, self.school.admin_invite_token)
        self.teacher = make_user("teacher@a.ng", "Teacher A")
        self.teacher_m = services.join_with_teacher_code(self.teacher, self.school.teacher_join_code)

        self.other_head = make_user("head@b.ng", "Head B")
        self.other = services.provision_school(name="Beta College", head_user=self.other_head)

    def login(self, user):
        self.client.force_login(user)


class ProvisioningTests(Base):
    def test_school_gets_system_roles_and_head(self):
        keys = set(Role.objects.filter(school=self.school).values_list("key", flat=True))
        self.assertIn("head_admin", keys)
        self.assertIn("parent", keys)
        self.assertTrue(self.head_m.is_head)
        self.assertEqual(self.head_m.role.key, "head_admin")

    def test_roles_are_per_school(self):
        a = Role.objects.get(school=self.school, key="teacher")
        b = Role.objects.get(school=self.other, key="teacher")
        self.assertNotEqual(a.pk, b.pk)

    def test_slug_unique(self):
        s2 = services.provision_school(name="Alpha Academy", head_user=make_user("x@x.ng"))
        self.assertNotEqual(s2.slug, self.school.slug)

    def test_only_one_head_per_school(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Membership.objects.filter(pk=self.admin_m.pk).update(is_head=True)


class RemovalRuleTests(Base):
    def test_nobody_can_remove_head(self):
        with self.assertRaises(services.MembershipError):
            services.remove_member(actor_membership=self.admin_m, target_membership=self.head_m)

    def test_admin_cannot_remove_admin(self):
        admin2 = make_user("admin2@a.ng")
        admin2_m = services.join_with_admin_token(admin2, self.school.admin_invite_token)
        with self.assertRaises(services.MembershipError):
            services.remove_member(actor_membership=self.admin_m, target_membership=admin2_m)

    def test_head_can_remove_admin(self):
        services.remove_member(actor_membership=self.head_m, target_membership=self.admin_m)
        self.admin_m.refresh_from_db()
        self.assertEqual(self.admin_m.status, Membership.REMOVED)

    def test_admin_can_remove_teacher(self):
        services.remove_member(actor_membership=self.admin_m, target_membership=self.teacher_m)
        self.teacher_m.refresh_from_db()
        self.assertEqual(self.teacher_m.status, Membership.REMOVED)

    def test_teacher_cannot_remove_anyone(self):
        parent = make_user("p@a.ng")
        inv = services.create_invitation(actor_membership=self.admin_m, email="p@a.ng",
                                         role=Role.objects.get(school=self.school, key="parent"))
        parent_m = services.accept_invitation(parent, inv)
        with self.assertRaises(services.MembershipError):
            services.remove_member(actor_membership=self.teacher_m, target_membership=parent_m)

    def test_admin_cannot_promote_to_admin(self):
        admin_role = Role.objects.get(school=self.school, key="admin")
        with self.assertRaises(services.MembershipError):
            services.change_role(actor_membership=self.admin_m, target_membership=self.teacher_m, new_role=admin_role)

    def test_nobody_can_become_head(self):
        head_role = Role.objects.get(school=self.school, key="head_admin")
        with self.assertRaises(services.MembershipError):
            services.change_role(actor_membership=self.head_m, target_membership=self.teacher_m, new_role=head_role)

    def test_cannot_manage_member_of_other_school(self):
        other_head_m = Membership.objects.get(user=self.other_head)
        with self.assertRaises(services.MembershipError):
            services.check_can_manage(self.head_m, other_head_m)

    def test_removed_member_loses_access(self):
        services.remove_member(actor_membership=self.admin_m, target_membership=self.teacher_m)
        self.login(self.teacher)
        resp = self.client.get(reverse("dashboard:home"))
        self.assertRedirects(resp, reverse("accounts:no_school"))


class JoiningTests(Base):
    def test_rotated_teacher_code_stops_working(self):
        old = self.school.teacher_join_code
        self.school.rotate_teacher_code()
        with self.assertRaises(services.MembershipError):
            services.join_with_teacher_code(make_user("t2@a.ng"), old)

    def test_rotated_admin_link_stops_working(self):
        old = self.school.admin_invite_token
        self.school.rotate_admin_invite()
        resp = self.client.get(reverse("accounts:join_admin", args=[old]))
        self.assertEqual(resp.status_code, 404)

    def test_teacher_code_case_insensitive(self):
        m = services.join_with_teacher_code(make_user("t3@a.ng"), self.school.teacher_join_code.lower())
        self.assertEqual(m.role.key, "teacher")

    def test_suspended_school_rejects_joins(self):
        self.school.status = School.SUSPENDED
        self.school.save()
        with self.assertRaises(services.MembershipError):
            services.join_with_teacher_code(make_user("t4@a.ng"), self.school.teacher_join_code)

    def test_invitation_single_use_and_email_bound(self):
        role = Role.objects.get(school=self.school, key="parent")
        inv = services.create_invitation(actor_membership=self.admin_m, email="mum@a.ng", role=role)
        with self.assertRaises(services.MembershipError):
            services.accept_invitation(make_user("someone@else.ng"), inv)
        services.accept_invitation(make_user("mum@a.ng"), inv)
        inv.refresh_from_db()
        self.assertIsNotNone(inv.accepted_at)
        with self.assertRaises(services.MembershipError):
            services.accept_invitation(make_user("dad@a.ng"), inv)

    def test_cannot_invite_as_admin_or_head(self):
        for key in ("admin", "head_admin"):
            with self.assertRaises(services.MembershipError):
                services.create_invitation(actor_membership=self.head_m, email=f"{key}@x.ng",
                                           role=Role.objects.get(school=self.school, key=key))

    def test_cannot_invite_with_other_schools_role(self):
        with self.assertRaises(services.MembershipError):
            services.create_invitation(actor_membership=self.admin_m, email="z@z.ng",
                                       role=Role.objects.get(school=self.other, key="parent"))

    def test_register_school_web_flow(self):
        resp = self.client.post(reverse("accounts:register_school"), {
            "school_name": "Gamma School", "state": "Lagos",
            "full_name": "New Head", "email": "new@g.ng", "password": PW, "password_confirm": PW,
        })
        self.assertRedirects(resp, reverse("dashboard:home"))
        m = Membership.objects.get(user__email="new@g.ng")
        self.assertTrue(m.is_head)
        self.assertEqual(m.school.name, "Gamma School")

    def test_join_teacher_web_flow(self):
        resp = self.client.post(reverse("accounts:join_teacher"), {
            "teacher_code": self.school.teacher_join_code,
            "full_name": "Web Teacher", "email": "webt@a.ng", "password": PW, "password_confirm": PW,
        })
        self.assertRedirects(resp, reverse("dashboard:home"))
        self.assertEqual(Membership.objects.get(user__email="webt@a.ng").role.key, "teacher")

    def test_bad_teacher_code_creates_no_account(self):
        self.client.post(reverse("accounts:join_teacher"), {
            "teacher_code": "WRONG123", "full_name": "X", "email": "nobody@a.ng",
            "password": PW, "password_confirm": PW,
        })
        self.assertFalse(User.objects.filter(email="nobody@a.ng").exists())


class TenantIsolationTests(Base):
    def test_session_tampering_cannot_enter_other_school(self):
        self.login(self.teacher)
        session = self.client.session
        session[SESSION_KEY] = self.other.pk
        session.save()
        resp = self.client.get(reverse("dashboard:home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Alpha Academy")
        self.assertNotContains(resp, "Beta College")

    def test_switch_to_non_member_school_404(self):
        self.login(self.teacher)
        resp = self.client.post(reverse("accounts:switch_school"), {"school_id": self.other.pk})
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(AuditLog.objects.filter(action="tenant.switch_denied").exists())

    def test_cannot_remove_member_of_other_school_by_id(self):
        self.login(self.head)
        other_head_m = Membership.objects.get(user=self.other_head)
        resp = self.client.post(reverse("accounts:member_remove", args=[other_head_m.pk]))
        self.assertEqual(resp.status_code, 404)
        other_head_m.refresh_from_db()
        self.assertEqual(other_head_m.status, Membership.ACTIVE)

    def test_cannot_revoke_other_schools_invitation(self):
        other_m = Membership.objects.get(user=self.other_head)
        inv = services.create_invitation(actor_membership=other_m, email="q@b.ng",
                                         role=Role.objects.get(school=self.other, key="parent"))
        self.login(self.head)
        resp = self.client.post(reverse("accounts:invitation_revoke", args=[inv.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_audit_log_page_shows_only_own_school(self):
        self.login(self.head)
        resp = self.client.get(reverse("accounts:audit_log"))
        self.assertContains(resp, "Alpha Academy")
        self.assertNotContains(resp, "Beta College")

    def test_multi_school_user_can_switch(self):
        services.join_with_teacher_code(self.teacher, self.other.teacher_join_code)
        self.login(self.teacher)
        resp = self.client.post(reverse("accounts:switch_school"), {"school_id": self.other.pk})
        self.assertRedirects(resp, reverse("dashboard:home"))
        self.assertContains(self.client.get(reverse("dashboard:home")), "Beta College")

    def test_suspended_school_blocks_access(self):
        self.school.status = School.SUSPENDED
        self.school.save()
        self.login(self.teacher)
        resp = self.client.get(reverse("dashboard:home"))
        self.assertRedirects(resp, reverse("accounts:no_school"))
        self.assertContains(self.client.get(reverse("accounts:no_school")), "suspended")


class PermissionTests(Base):
    def test_teacher_cannot_open_members(self):
        self.login(self.teacher)
        self.assertEqual(self.client.get(reverse("accounts:members")).status_code, 403)

    def test_teacher_cannot_open_join_codes(self):
        self.login(self.teacher)
        self.assertEqual(self.client.get(reverse("accounts:join_codes")).status_code, 403)

    def test_admin_sees_teacher_code_but_not_admin_link(self):
        self.login(self.admin)
        resp = self.client.get(reverse("accounts:join_codes"))
        self.assertContains(resp, self.school.teacher_join_code)
        self.assertNotContains(resp, self.school.admin_invite_token)
        resp = self.client.post(reverse("accounts:join_codes"), {"rotate": "admin"})
        self.assertEqual(resp.status_code, 403)

    def test_head_sees_admin_link(self):
        self.login(self.head)
        self.assertContains(self.client.get(reverse("accounts:join_codes")), self.school.admin_invite_token)

    def test_module_page_requires_permission(self):
        self.login(self.teacher)
        self.assertEqual(self.client.get(reverse("navigation:module", args=["finance"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("navigation:module", args=["reports"])).status_code, 403)
        self.assertRedirects(self.client.get(reverse("navigation:module", args=["library"])), reverse("ops:library"))
        # Built modules redirect to their real page.
        self.assertRedirects(self.client.get(reverse("navigation:module", args=["academics"])),
                             reverse("academics:home"))

    def test_navigation_filtered_by_role(self):
        self.login(self.teacher)
        resp = self.client.get(reverse("dashboard:home"))
        names = [i["module"].slug for g in resp.context["nav_groups"] for i in g["items"] if hasattr(i["module"], "slug")]
        self.assertIn("academics", names)
        self.assertNotIn("finance", names)
        self.assertNotIn("transport", names)
        self.assertIn("hr", names)  # staff request their own leave there

    def test_head_navigation_has_29_school_modules(self):
        self.login(self.head)
        resp = self.client.get(reverse("dashboard:home"))
        count = sum(1 for g in resp.context["nav_groups"] for i in g["items"] if hasattr(i["module"], "slug"))
        self.assertEqual(count, len(MODULES))
        self.assertEqual(len(MODULES), 30)  # + Super Admin Console = 31

    def test_unbuilt_module_has_no_action_buttons(self):
        # Every registry module is built now (Help was the last), so check the
        # "not yet built" page with a stand-in planned module.
        from unittest import mock

        from apps.navigation import views as nav_views
        from apps.navigation.registry import PLANNED, Module
        fake = Module("help", "Help & Documentation", "Account", "J", PLANNED, ("Help centre",))
        from apps.ai.onboarding import mark
        mark(self.school.memberships.get(user=self.head), "welcomed")  # the first-login welcome card has its own button
        self.login(self.head)
        self.assertRedirects(self.client.get(reverse("navigation:module", args=["help"])), reverse("help:home"))
        with mock.patch.dict(nav_views.MODULES_BY_SLUG, {"help": fake}):
            resp = self.client.get(reverse("navigation:module", args=["help"]))
        self.assertContains(resp, "Not yet built")
        html = resp.content.decode()
        main = html[html.index("<main"):html.index("</main>")]  # the AI dock lives outside the page body
        self.assertNotIn("btn-primary", main)

    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(reverse("dashboard:home"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("accounts:login"), resp["Location"])


class AuditTests(Base):
    def test_actions_are_audited(self):
        actions = set(AuditLog.objects.filter(school=self.school).values_list("action", flat=True))
        self.assertIn("school.created", actions)
        self.assertIn("member.joined", actions)

    def test_audit_entries_immutable(self):
        entry = AuditLog.objects.first()
        entry.summary = "tampered"
        with self.assertRaises(PermissionDenied):
            entry.save()
        with self.assertRaises(PermissionDenied):
            entry.delete()

    def test_secrets_redacted_from_metadata(self):
        from apps.core import audit
        e = audit.record("test", metadata={"teacher_code": "ABC", "password": "x", "ok": 1})
        self.assertEqual(e.metadata["teacher_code"], "[redacted]")
        self.assertEqual(e.metadata["password"], "[redacted]")
        self.assertEqual(e.metadata["ok"], 1)

    def test_role_change_audited_via_web(self):
        self.login(self.head)
        parent_role = Role.objects.get(school=self.school, key="parent")
        self.client.post(reverse("accounts:member_change_role", args=[self.teacher_m.pk]), {"role": parent_role.pk})
        self.teacher_m.refresh_from_db()
        self.assertEqual(self.teacher_m.role.key, "parent")
        self.assertTrue(AuditLog.objects.filter(action="member.role_changed", school=self.school).exists())


class AuthTests(Base):
    @override_settings(LOGIN_RATE_LIMIT_ATTEMPTS=3)
    def test_login_rate_limited(self):
        url = reverse("accounts:login")
        for _ in range(3):
            self.client.post(url, {"email": "head@a.ng", "password": "wrong"})
        resp = self.client.post(url, {"email": "head@a.ng", "password": PW})
        self.assertContains(resp, "Too many failed attempts")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_success(self):
        resp = self.client.post(reverse("accounts:login"), {"email": "HEAD@a.ng", "password": PW})
        self.assertRedirects(resp, reverse("dashboard:home"))

    def test_open_redirect_blocked(self):
        resp = self.client.post(reverse("accounts:login") + "?next=//evil.com",
                                {"email": "head@a.ng", "password": PW})
        self.assertRedirects(resp, reverse("dashboard:home"))

    def test_logout_requires_post(self):
        self.login(self.head)
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)


class PlatformConsoleTests(Base):
    def test_school_head_cannot_open_console(self):
        self.login(self.head)
        self.assertEqual(self.client.get(reverse("platform_admin:overview")).status_code, 403)

    def test_platform_admin_can_suspend(self):
        pa = User.objects.create_user(email="ops@toklak.ng", password=PW, full_name="Ops", is_platform_admin=True)
        self.login(pa)
        # Without two-step sign-in the console is refused.
        resp = self.client.get(reverse("platform_admin:schools"))
        self.assertRedirects(resp, reverse("accounts:twofactor") + "?required=1")
        from apps.accounts import twofactor
        twofactor.enable(pa, twofactor.new_secret())
        self.assertEqual(self.client.get(reverse("platform_admin:schools")).status_code, 200)
        self.client.post(reverse("platform_admin:school_set_status", args=[self.school.pk]), {"status": "suspended"})
        self.school.refresh_from_db()
        self.assertEqual(self.school.status, School.SUSPENDED)
        self.assertTrue(AuditLog.objects.filter(action="school.suspended").exists())


class HealthTests(TestCase):
    def test_healthz(self):
        resp = self.client.get("/healthz")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["database"], True)

    def test_integrations_never_return_values(self):
        import os
        from apps.core.integrations import all_statuses
        os.environ["OPENAI_API_KEY"] = "sk-test-SECRET"
        try:
            text = str(all_statuses())
            self.assertNotIn("sk-test-SECRET", text)
            self.assertIn("Configured", text)
        finally:
            del os.environ["OPENAI_API_KEY"]


@override_settings(EMAIL_BACKEND="apps.core.email_backend.ResendEmailBackend")
class PasswordResetTests(Base):
    def test_reset_flow_end_to_end(self):
        from unittest import mock
        sent = []
        with mock.patch("apps.core.email_backend.send_email",
                        side_effect=lambda to, subj, body: sent.append((to, body)) or True):
            resp = self.client.post(reverse("accounts:password_reset"), {"email": "teacher@a.ng"})
        self.assertRedirects(resp, reverse("accounts:password_reset_done"))
        self.assertEqual(len(sent), 1)
        link = [line for line in sent[0][1].splitlines() if "/password-reset/" in line][0]
        path = link.split("testserver", 1)[1]
        resp = self.client.get(path, follow=True)
        new_pw = "An0ther-Str0ng-Pw!"
        resp = self.client.post(resp.redirect_chain[-1][0], {"new_password1": new_pw, "new_password2": new_pw})
        self.assertRedirects(resp, reverse("accounts:password_reset_complete"))
        self.assertTrue(User.objects.get(email="teacher@a.ng").check_password(new_pw))

    def test_unknown_email_reveals_nothing(self):
        resp = self.client.post(reverse("accounts:password_reset"), {"email": "ghost@nowhere.ng"})
        self.assertRedirects(resp, reverse("accounts:password_reset_done"))

    def test_reset_without_resend_does_not_crash(self):
        # Resend not configured in tests: the request completes, nothing is claimed as sent.
        resp = self.client.post(reverse("accounts:password_reset"), {"email": "head@a.ng"})
        self.assertRedirects(resp, reverse("accounts:password_reset_done"))
