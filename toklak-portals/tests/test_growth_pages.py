"""Referrals, the setup checklist, the public pricing page and the owner's demo-school console."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts import services as acc
from apps.accounts import twofactor
from apps.accounts.models import User
from apps.billing.models import SchoolSubscription
from apps.growth import referrals
from apps.growth.models import DemoLogin, ReferralReward
from apps.tenants.middleware import SESSION_KEY
from apps.tenants.models import School


def head_of(name, email, **profile):
    user = User.objects.create_user(email=email, password="pw-Strong-12345", full_name=name + " Head")
    school = acc.provision_school(name=name, head_user=user, **profile)
    return user, school


class ReferralTests(TestCase):
    def setUp(self):
        self.ref_head, self.referrer = head_of("Alpha Academy", "alpha@example.com")

    def register_with_ref(self, code):
        session = self.client.session
        session[referrals.SESSION_KEY] = code
        session.save()

    def test_codes_are_unique_and_attach_on_signup(self):
        _, other = head_of("Beta College", "beta@example.com")
        self.assertNotEqual(self.referrer.referral_code, other.referral_code)
        self.assertTrue(self.referrer.referral_code.startswith("R"))

        class Req:  # minimal stand-in for a request with a session
            META = {}
            user = None
            session = {referrals.SESSION_KEY: self.referrer.referral_code}
        referrals.attach(Req, other)
        other.refresh_from_db()
        self.assertEqual(other.referred_by, self.referrer)

    def test_unknown_or_demo_code_is_ignored(self):
        _, demo = head_of("Demo", "d@demo.toklak.ng", is_demo=True)
        _, new = head_of("Gamma", "g@example.com")

        class Req:
            META = {}
            user = None
            session = {referrals.SESSION_KEY: demo.referral_code}
        self.assertIsNone(referrals.attach(Req, new))
        Req.session = {referrals.SESSION_KEY: "RNOPE000"}
        self.assertIsNone(referrals.attach(Req, new))

    def test_first_payment_rewards_referrer_once(self):
        _, new = head_of("Delta School", "delta@example.com")
        new.referred_by = self.referrer
        new.save(update_fields=["referred_by"])
        before = SchoolSubscription.objects.get(school=self.referrer).period_end
        referrals.reward_first_payment(new)
        referrals.reward_first_payment(new)  # a second payment must not add another month
        after = SchoolSubscription.objects.get(school=self.referrer).period_end
        self.assertEqual(after - before, timedelta(days=30))
        self.assertEqual(ReferralReward.objects.filter(referrer=self.referrer).count(), 1)

    def test_refer_page_for_heads(self):
        self.client.force_login(self.ref_head)
        resp = self.client.get(reverse("growth:refer"))
        self.assertContains(resp, f"?ref={self.referrer.referral_code}")

    def test_register_page_remembers_ref(self):
        self.client.get(reverse("accounts:register_school") + "?ref=rabc1234")
        self.assertEqual(self.client.session.get(referrals.SESSION_KEY), "RABC1234")


class SetupChecklistTests(TestCase):
    def test_checklist_shows_and_can_be_hidden(self):
        head, school = head_of("Epsilon Academy", "eps@example.com")
        self.client.force_login(head)
        resp = self.client.get(reverse("dashboard:home"))
        self.assertContains(resp, "setup-bar")
        self.client.post(reverse("growth:setup_dismiss"))
        school.refresh_from_db()
        self.assertIsNotNone(school.setup_dismissed_at)
        resp = self.client.get(reverse("dashboard:home"))
        self.assertNotContains(resp, "setup-bar")


class SalesPageTests(TestCase):
    def test_public_and_keeps_ref(self):
        resp = self.client.get(reverse("growth:sales") + "?ref=RABC1234")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "register-school/?ref=RABC1234")
        self.assertContains(self.client.get(reverse("landing")), reverse("growth:sales"))


class DemoConsoleTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@toklak.ng", password="pw-Strong-12345",
                                              full_name="Owner", is_platform_admin=True)
        twofactor.enable(self.owner, twofactor.new_secret())
        self.demo_user, self.demo = head_of("Tiny Demo", "demo-x-head@demo.toklak.ng", is_demo=True)
        self.login = DemoLogin.objects.create(school=self.demo, user=self.demo_user, role_label="Head", sort=1)

    def test_only_platform_admins(self):
        real_head, _ = head_of("Real School", "real@example.com")
        self.client.force_login(real_head)
        self.assertEqual(self.client.get(reverse("growth:demo_home")).status_code, 403)

    def test_sign_in_as_and_back(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("growth:demo_home")), "Sign in as Head")
        resp = self.client.post(reverse("growth:demo_sign_in_as", args=[self.login.pk]))
        self.assertRedirects(resp, reverse("dashboard:home"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.demo_user.pk)
        self.assertEqual(self.client.session[SESSION_KEY], self.demo.pk)
        self.assertContains(self.client.get(reverse("dashboard:home")), "demo-banner")
        self.client.get(reverse("growth:demo_return"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.owner.pk)

    def test_cannot_switch_into_a_real_account(self):
        real_head, real = head_of("Real School", "real@example.com")
        real.is_demo = True  # even if a school were wrongly flagged as demo
        real.save(update_fields=["is_demo"])
        bad = DemoLogin.objects.create(school=real, user=real_head, role_label="Head", sort=1)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("growth:demo_sign_in_as", args=[bad.pk])).status_code, 404)

    def test_return_needs_a_demo_session(self):
        real_head, _ = head_of("Real School", "real@example.com")
        self.client.force_login(real_head)
        self.assertEqual(self.client.get(reverse("growth:demo_return")).status_code, 404)

    def test_delete_removes_demo_school_and_users(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("growth:demo_delete", args=[self.demo.pk]))
        self.assertFalse(School.objects.filter(pk=self.demo.pk).exists())
        self.assertFalse(User.objects.filter(email__endswith="@demo.toklak.ng").exists())
        self.assertTrue(User.objects.filter(pk=self.owner.pk).exists())
