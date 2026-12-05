"""Sprint 5 gap-filling: verification, 2FA, CSP, role editor, restore, merges,
register window, left-early, ratings, bulk print, owner cost meter."""
import datetime
from decimal import Decimal
from unittest import mock

import pyotp
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts import twofactor, verification
from apps.accounts.models import Membership, Role, User
from apps.attendance import services as att
from apps.core.models import AuditLog, EmailLog
from apps.familylink import services as fam
from apps.familylink.models import Family, Guardian, GuardianRelationship
from apps.results import services as rs
from apps.results.models import Rating
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta


def user(email, name="U", **kw):
    return User.objects.create_user(email=email, password=PW, full_name=name, **kw)


class S(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.head_m = Membership.objects.get(user=self.head)
        self.admin = user("admin@a.ng", "Admin")
        self.admin_m = acc.join_with_admin_token(self.admin, self.school.admin_invite_token)
        self.teacher = user("t@a.ng", "Teacher")
        self.teacher_m = acc.join_with_teacher_code(self.teacher, self.school.teacher_join_code)


# ---------------------------------------------------------------- email verification

class VerificationTests(S):
    def test_not_required_without_resend(self):
        self.assertFalse(verification.required())

    @override_settings(REQUIRE_EMAIL_VERIFICATION="1")
    def test_unverified_user_blocked_until_link_opened(self):
        u = user("new@a.ng")
        acc.join_with_teacher_code(u, self.school.teacher_join_code)
        self.client.force_login(u)
        self.assertRedirects(self.client.get(reverse("dashboard:home")), reverse("accounts:verify_needed"))
        token = verification.make_token(u)
        self.client.get(reverse("accounts:verify_email", args=[token]))
        u.refresh_from_db()
        self.assertIsNotNone(u.email_verified_at)
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 200)

    def test_token_invalid_after_email_change_or_tamper(self):
        u = user("x@a.ng")
        token = verification.make_token(u)
        self.assertIsNone(verification.check_token(token + "x"))
        u.email = "other@a.ng"
        u.save()
        self.assertIsNone(verification.check_token(token))

    @override_settings(REQUIRE_EMAIL_VERIFICATION="1")
    def test_signup_sends_verification_email(self):
        with mock.patch("apps.accounts.verification.send", return_value=True) as sent, \
                self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("accounts:join_teacher"), {
                "teacher_code": self.school.teacher_join_code, "full_name": "N", "email": "n@a.ng",
                "password": PW, "password_confirm": PW})
        self.assertEqual(sent.call_count, 1)

    def test_existing_users_were_backfilled_as_verified(self):
        # create_user leaves it null; the migration backfill covers pre-existing rows.
        self.assertIsNone(user("z@a.ng").email_verified_at)
        self.assertIsNotNone(User.objects.create_superuser(email="su@a.ng", password=PW,
                                                           full_name="SU").email_verified_at)


# ---------------------------------------------------------------- two-step sign-in

class TwoFactorTests(S):
    def enable(self, u):
        secret = twofactor.new_secret()
        codes = twofactor.enable(u, secret)
        return secret, codes

    def test_secret_encrypted_at_rest(self):
        secret, _ = self.enable(self.head)
        self.head.refresh_from_db()
        self.assertNotIn(secret, self.head.totp_secret_enc)
        self.assertEqual(twofactor.decrypt(self.head.totp_secret_enc), secret)

    def test_login_requires_code(self):
        secret, _ = self.enable(self.head)
        resp = self.client.post(reverse("accounts:login"), {"email": "head@a.ng", "password": PW})
        self.assertRedirects(resp, reverse("accounts:login_2fa"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.client.post(reverse("accounts:login_2fa"), {"code": "000000"})
        self.assertNotIn("_auth_user_id", self.client.session)
        resp = self.client.post(reverse("accounts:login_2fa"), {"code": pyotp.TOTP(secret).now()})
        self.assertRedirects(resp, reverse("dashboard:home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.head.pk)

    def test_code_cannot_be_replayed(self):
        secret, _ = self.enable(self.head)
        code = pyotp.TOTP(secret).now()
        self.assertTrue(twofactor.verify_user_code(self.head, code))
        self.assertFalse(twofactor.verify_user_code(self.head, code))

    def test_recovery_code_single_use(self):
        _, codes = self.enable(self.head)
        self.head.refresh_from_db()
        self.assertTrue(twofactor.verify_user_code(self.head, codes[0]))
        self.assertFalse(twofactor.verify_user_code(self.head, codes[0]))
        self.assertEqual(len(self.head.recovery_code_hashes), 7)

    def test_code_page_without_password_step_bounces(self):
        self.assertRedirects(self.client.get(reverse("accounts:login_2fa")), reverse("accounts:login"))

    def test_2fa_attempts_throttled(self):
        secret, _ = self.enable(self.head)
        self.client.post(reverse("accounts:login"), {"email": "head@a.ng", "password": PW})
        for _ in range(5):
            self.client.post(reverse("accounts:login_2fa"), {"code": "123456"})
        resp = self.client.post(reverse("accounts:login_2fa"), {"code": pyotp.TOTP(secret).now()})
        self.assertContains(resp, "Too many wrong codes")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_setup_flow_via_web(self):
        self.client.force_login(self.teacher)
        self.client.get(reverse("accounts:twofactor"))
        secret = self.client.session["totp_setup_secret"]
        resp = self.client.post(reverse("accounts:twofactor"), {"action": "enable",
                                                                "code": pyotp.TOTP(secret).now()})
        self.assertContains(resp, "Save your recovery codes")
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.has_2fa)

    def test_platform_admin_cannot_disable(self):
        pa = user("ops@t.ng", is_platform_admin=True)
        secret, _ = self.enable(pa)
        self.client.force_login(pa)
        self.client.post(reverse("accounts:twofactor"), {"action": "disable", "password": PW,
                                                         "code": pyotp.TOTP(secret).now()})
        pa.refresh_from_db()
        self.assertTrue(pa.has_2fa)

    def test_twofactor_page_renders_for_platform_admin_without_school(self):
        pa = user("ops2@t.ng", is_platform_admin=True)
        self.client.force_login(pa)
        resp = self.client.get(reverse("accounts:twofactor") + "?required=1")
        self.assertContains(resp, "<svg")
        self.assertContains(resp, "must turn on two-step sign-in")


class HeadersTests(S):
    def test_csp_and_policies(self):
        resp = self.client.get("/")
        self.assertIn("default-src 'self'", resp["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", resp["Content-Security-Policy"])
        self.assertIn("Permissions-Policy", resp.headers)


# ---------------------------------------------------------------- roles & members

class RoleEditorTests(S):
    def test_cannot_grant_what_you_dont_hold(self):
        bursar = acc.create_custom_role(actor_membership=self.admin_m, name="Bursar")
        with self.assertRaises(acc.MembershipError):
            acc.set_role_permissions(actor_membership=self.admin_m, role=bursar, codes=["join.admin_link"])
        acc.set_role_permissions(actor_membership=self.admin_m, role=bursar, codes=["finance.view", "dashboard.view"])
        self.assertEqual(set(bursar.permissions.values_list("code", flat=True)), {"finance.view", "dashboard.view"})

    def test_head_role_and_own_role_protected(self):
        head_role = Role.objects.get(school=self.school, key="head_admin")
        with self.assertRaises(acc.MembershipError):
            acc.set_role_permissions(actor_membership=self.head_m, role=head_role, codes=[])
        admin_role = Role.objects.get(school=self.school, key="admin")
        with self.assertRaises(acc.MembershipError):  # admin editing own role
            acc.set_role_permissions(actor_membership=self.admin_m, role=admin_role, codes=[])
        acc.set_role_permissions(actor_membership=self.head_m, role=admin_role,
                                 codes=["dashboard.view", "users.manage"])  # head may

    def test_teacher_cannot_edit_roles(self):
        self.client.force_login(self.teacher)
        role = Role.objects.get(school=self.school, key="parent")
        self.assertEqual(self.client.get(reverse("accounts:role_edit", args=[role.pk])).status_code, 403)

    def test_custom_role_assign_and_delete_rules(self):
        role = acc.create_custom_role(actor_membership=self.head_m, name="Exams Officer",
                                      copy_from=Role.objects.get(school=self.school, key="teacher"))
        self.assertTrue(role.permissions.filter(code="attendance.take").exists())
        acc.change_role(actor_membership=self.head_m, target_membership=self.teacher_m, new_role=role)
        with self.assertRaises(acc.MembershipError):
            acc.delete_custom_role(actor_membership=self.head_m, role=role)

    def test_web_edit_role(self):
        self.client.force_login(self.head)
        role = Role.objects.get(school=self.school, key="teacher")
        resp = self.client.post(reverse("accounts:role_edit", args=[role.pk]),
                                {"perm": ["dashboard.view", "students.view"]})
        self.assertRedirects(resp, reverse("accounts:roles"))
        self.assertEqual(role.permissions.count(), 2)
        self.assertTrue(AuditLog.objects.filter(action="role.permissions_changed").exists())


class RestoreMemberTests(S):
    def test_restore_rules(self):
        acc.remove_member(actor_membership=self.head_m, target_membership=self.teacher_m)
        acc.remove_member(actor_membership=self.head_m, target_membership=self.admin_m)
        other_admin = user("a2@a.ng")
        a2 = acc.join_with_admin_token(other_admin, self.school.admin_invite_token)
        with self.assertRaises(acc.MembershipError):
            acc.restore_member(actor_membership=a2, target_membership=self.admin_m)
        acc.restore_member(actor_membership=a2, target_membership=self.teacher_m)
        self.teacher_m.refresh_from_db()
        self.assertEqual(self.teacher_m.status, Membership.ACTIVE)

    def test_web_restore(self):
        acc.remove_member(actor_membership=self.head_m, target_membership=self.teacher_m)
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("accounts:members") + "?show=removed"), "Restore")
        self.client.post(reverse("accounts:member_restore", args=[self.teacher_m.pk]))
        self.teacher_m.refresh_from_db()
        self.assertEqual(self.teacher_m.status, Membership.ACTIVE)


# ---------------------------------------------------------------- merges

class MergeTests(S):
    def setUp(self):
        super().setUp()
        self.kid1 = stu.register_student(school=self.school, data={"first_name": "A", "last_name": "O", "gender": "male"})
        self.kid2 = stu.register_student(school=self.school, data={"first_name": "B", "last_name": "O", "gender": "male"})
        self.g1 = Guardian.objects.create(school=self.school, full_name="Mrs O", phone="0801")
        self.g2 = Guardian.objects.create(school=self.school, full_name="Mrs. O", email="o@x.ng")
        fam.link_guardian(student=self.kid1, guardian=self.g1, relationship="mother")
        fam.link_guardian(student=self.kid1, guardian=self.g2, relationship="mother")
        fam.link_guardian(student=self.kid2, guardian=self.g2, relationship="mother")

    def test_merge_guardians(self):
        fam.merge_guardians(keep=self.g1, duplicate=self.g2)
        self.assertFalse(Guardian.objects.filter(pk=self.g2.pk).exists())
        self.g1.refresh_from_db()
        self.assertEqual(self.g1.email, "o@x.ng")
        active = GuardianRelationship.objects.filter(guardian=self.g1, status="active")
        self.assertEqual(set(active.values_list("student_id", flat=True)), {self.kid1.pk, self.kid2.pk})
        self.assertEqual(GuardianRelationship.objects.filter(guardian=self.g1, status="ended").count(), 1)
        self.assertTrue(AuditLog.objects.filter(action="guardian.merged").exists())

    def test_merge_moves_login(self):
        u = user("o@x.ng")
        Guardian.objects.filter(pk=self.g2.pk).update(user=u)
        self.g2.refresh_from_db()
        fam.merge_guardians(keep=self.g1, duplicate=self.g2)
        self.g1.refresh_from_db()
        self.assertEqual(self.g1.user, u)

    def test_refuse_two_logins(self):
        Guardian.objects.filter(pk=self.g1.pk).update(user=user("p@x.ng"))
        Guardian.objects.filter(pk=self.g2.pk).update(user=user("q@x.ng"))
        self.g1.refresh_from_db(); self.g2.refresh_from_db()
        with self.assertRaises(fam.FamilyError):
            fam.merge_guardians(keep=self.g1, duplicate=self.g2)

    def test_merge_families(self):
        f2 = Family.objects.create(school=self.school, name="Dup family")
        self.kid2.family = f2
        self.kid2.save()
        fam.merge_families(keep=self.kid1.family, duplicate=f2)
        self.kid2.refresh_from_db()
        self.assertEqual(self.kid2.family_id, self.kid1.family_id)
        self.assertFalse(Family.objects.filter(pk=f2.pk).exists())

    def test_cross_school_merge_404(self):
        other = acc.provision_school(name="Beta", head_user=user("hb@b.ng"))
        gx = Guardian.objects.create(school=other, full_name="X")
        self.client.force_login(self.head)
        self.client.post(reverse("familylink:guardian_merge", args=[self.g1.pk]), {"duplicate": gx.pk})
        self.assertTrue(Guardian.objects.filter(pk=gx.pk).exists())


# ---------------------------------------------------------------- attendance window & left early

class AttendanceGapTests(S):
    def setUp(self):
        super().setUp()
        self.year = ac.create_year(school=self.school, name="Y", start_date=TODAY - D(90), end_date=TODAY + D(200),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="T1", order=1, start_date=TODAY - D(60),
                                   end_date=TODAY + D(30), make_current=True)
        self.cls = ac.save_class(school=self.school, data={"name": "P1", "class_teacher": self.teacher})
        self.kid = stu.register_student(school=self.school, data={"first_name": "K", "last_name": "L", "gender": "male"})
        ac.enroll(student=self.kid, school_class=self.cls, year=self.year)

    def test_edit_window(self):
        old = TODAY - D(10)
        with self.assertRaises(att.AttendanceError):
            att.save_register(membership=self.teacher_m, school_class=self.cls, day=old,
                              marks={self.kid.pk: ("present", "")})
        att.save_register(membership=self.head_m, school_class=self.cls, day=old,
                          marks={self.kid.pk: ("present", "")})  # administrators can correct
        self.school.attendance_edit_days = 30
        self.school.save()
        self.teacher_m.school.refresh_from_db()
        att.save_register(membership=Membership.objects.get(pk=self.teacher_m.pk), school_class=self.cls, day=old,
                          marks={self.kid.pk: ("late", "")})

    def test_left_early_counts_as_attended(self):
        att.save_register(membership=self.teacher_m, school_class=self.cls, day=TODAY,
                          marks={self.kid.pk: ("left_early", "Hospital appointment")})
        s = att.student_summary(self.kid, self.term)
        self.assertEqual((s["left_early"], s["attended"], s["rate"]), (1, 1, 100))


# ---------------------------------------------------------------- ratings & bulk print

class RatingsPrintTests(S):
    def setUp(self):
        super().setUp()
        self.year = ac.create_year(school=self.school, name="Y", start_date=TODAY - D(90), end_date=TODAY + D(200),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="T1", order=1, start_date=TODAY - D(60),
                                   end_date=TODAY + D(30), make_current=True)
        self.cls = ac.save_class(school=self.school, data={"name": "P1", "class_teacher": self.teacher})
        self.kid = stu.register_student(school=self.school, data={"first_name": "K", "last_name": "L", "gender": "male"})
        ac.enroll(student=self.kid, school_class=self.cls, year=self.year)
        rs.add_standard_rating_items(school=self.school)
        from apps.results.models import RatingItem
        self.item = RatingItem.objects.get(school=self.school, name="Punctuality")

    def test_class_teacher_rates_and_card_shows(self):
        rs.save_ratings(membership=self.teacher_m, school_class=self.cls, term=self.term,
                        values={(self.kid.pk, self.item.pk): "4"})
        card = rs.report_card(self.kid, self.term, published_only=True)
        self.assertEqual(card["ratings"]["affective"][0]["value"], 4)

    def test_rating_rules(self):
        other_t = user("t2@a.ng")
        m2 = acc.join_with_teacher_code(other_t, self.school.teacher_join_code)
        with self.assertRaises(rs.ResultsError):
            rs.save_ratings(membership=m2, school_class=self.cls, term=self.term,
                            values={(self.kid.pk, self.item.pk): "4"})
        with self.assertRaises(rs.ResultsError):
            rs.save_ratings(membership=self.teacher_m, school_class=self.cls, term=self.term,
                            values={(self.kid.pk, self.item.pk): "9"})
        self.assertFalse(Rating.objects.exists())

    def test_setup_page_shows_rating_items(self):
        self.client.force_login(self.head)
        resp = self.client.get(reverse("results:setup"))
        self.assertContains(resp, "Character ratings on report cards")
        self.assertContains(resp, "Punctuality")
        self.assertNotIn("Punctuality", resp.content.decode().split("<body")[0])  # not in <head>/<title>

    def test_ratings_and_print_pages(self):
        self.client.force_login(self.teacher)
        q = f"?term={self.term.pk}"
        self.assertEqual(self.client.get(reverse("results:ratings", args=[self.cls.pk]) + q).status_code, 200)
        self.client.post(reverse("results:ratings", args=[self.cls.pk]) + q, {f"r_{self.kid.pk}_{self.item.pk}": "5"})
        self.assertEqual(Rating.objects.get().value, 5)
        resp = self.client.get(reverse("results:class_print", args=[self.cls.pk]) + q)
        self.assertContains(resp, "print-page")
        self.assertContains(resp, "Punctuality")


# ---------------------------------------------------------------- owner console

@override_settings(PLATFORM_OWNER_EMAIL="owner@toklak.ng")
class OwnerConsoleTests(S):
    def owner(self, email="owner@toklak.ng"):
        u = user(email, is_platform_admin=True)
        twofactor.enable(u, twofactor.new_secret())
        return u

    def test_only_owner_sees_page(self):
        other = self.owner("ops@toklak.ng")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("platform_admin:owner")).status_code, 404)
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("platform_admin:owner")).status_code, 403)
        self.client.force_login(self.owner())
        self.assertEqual(self.client.get(reverse("platform_admin:owner")).status_code, 200)

    def test_live_users_counted(self):
        from apps.platform_admin.metering import live_users
        self.client.force_login(self.teacher)
        self.client.get(reverse("dashboard:home"))
        live = live_users()
        self.assertEqual(live["now"], 1)
        self.assertEqual(live["per_school"], [("Alpha", 1)])

    def test_cost_estimate_and_budget_warning(self):
        from apps.platform_admin.metering import estimate
        from apps.platform_admin.models import CostItem, CostSettings
        cfg = CostSettings.get()
        cfg.usd_to_ngn, cfg.monthly_budget_ngn, cfg.warn_percent = Decimal("1500"), Decimal("12000"), 80
        cfg.save()
        CostItem.objects.create(provider="Render", label="Web", kind="fixed", amount=Decimal("7"), currency="USD")
        CostItem.objects.create(provider="Resend", label="Emails", kind="per_unit", metric="emails_sent",
                                amount=Decimal("1000"), per_units=1000, free_units=0, currency="NGN")
        CostItem.objects.create(provider="OpenAI", label="Tokens", kind="per_unit", metric="ai_tokens_thousands",
                                amount=Decimal("1"), currency="USD")
        for _ in range(500):
            EmailLog(to_domain="x.ng", subject="s", sent=True).save()
        est = estimate()
        render_row = next(r for r in est["rows"] if r["item"].provider == "Render")
        self.assertEqual(render_row["now"], Decimal("10500"))
        ai = next(r for r in est["rows"] if r["item"].provider == "OpenAI")
        self.assertEqual(ai["now"], Decimal("0"))  # measured from recorded AI usage (none yet)
        self.assertGreaterEqual(est["projected"], est["now"])
        self.assertIn(est["level"], ("warn", "over"))
        self.assertTrue(est["warnings"])

    def test_failed_emails_warned(self):
        from apps.platform_admin.metering import estimate
        EmailLog.objects.create(to_domain="x.ng", subject="s", sent=False)
        self.assertTrue(any("failed to send" in w for w in estimate()["warnings"]))

    def test_email_log_keeps_no_addresses(self):
        from apps.core.email import send_email
        send_email("someone@private.ng", "Hello", "x")
        row = EmailLog.objects.get()
        self.assertEqual(row.to_domain, "private.ng")
        self.assertFalse(row.sent)
