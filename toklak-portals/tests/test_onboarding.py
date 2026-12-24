"""Helping new people: role welcome, tour, page tips, helpful empty pages, help page, 'New in TOKLAK'."""
from django.urls import reverse

from apps.ai import onboarding
from apps.ai.models import OnboardingState

from .test_learning import LearningBase


class OnboardingTests(LearningBase):
    def setUp(self):
        self.head = self.school.memberships.get(is_head=True)

    def test_head_admin_welcome_then_gone_after_maybe_later(self):
        self.login(self.head.user)
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "Welcome")
        self.assertContains(r, "Show me around")
        self.assertContains(r, reverse("ai:school_setup"))
        self.assertContains(r, "tour.js")
        r = self.client.post(reverse("ai:onboarding"), {"what": "welcomed", "next": reverse("dashboard:home")})
        self.assertRedirects(r, reverse("dashboard:home"), fetch_redirect_response=False)
        r = self.client.get(reverse("dashboard:home"))
        self.assertNotContains(r, "Show me around")
        st = OnboardingState.objects.get(school=self.school, user=self.head.user)
        self.assertEqual(st.seen_release, onboarding.latest_release())  # new people skip old news

    def test_teacher_gets_teacher_welcome(self):
        self.login(self.teacher)
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "Take today&#x27;s register")
        self.assertNotContains(r, reverse("ai:school_setup"))

    def test_parent_welcome(self):
        self.login(self.parent)
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "Welcome")
        self.assertNotContains(r, "Record a payment")

    def test_page_tips_follow_role_and_can_be_hidden(self):
        onboarding.mark(self.head, "welcomed")
        self.login(self.head.user)
        r = self.client.get(reverse("students:list"))
        self.assertContains(r, "Omega can help here")
        self.assertContains(r, "Register from photos of admission forms")
        self.client.post(reverse("ai:onboarding"), {"what": "hide_tips"})
        self.assertNotContains(self.client.get(reverse("students:list")), "Omega can help here")
        self.assertContains(self.client.get(reverse("ai:help")), "Show page tips again")
        self.client.post(reverse("ai:onboarding"), {"what": "show_tips"})
        self.assertContains(self.client.get(reverse("students:list")), "Omega can help here")

    def test_teacher_tips_hide_what_they_cannot_do(self):
        onboarding.mark(self.tm, "welcomed")
        tips = onboarding.page_tips(self.tm, "finance")
        self.assertEqual(tips, [])
        self.assertTrue(onboarding.page_tips(self.tm, "attendance"))

    def test_whats_new_shows_to_existing_users_once(self):
        OnboardingState.objects.create(school=self.school, user=self.head.user, welcomed_at="2026-01-01T00:00Z",
                                       seen_release="old")
        self.login(self.head.user)
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "New in TOKLAK")
        self.client.post(reverse("ai:onboarding"), {"what": "seen_release"})
        self.assertNotContains(self.client.get(reverse("dashboard:home")), "New in TOKLAK")

    def test_tour_done_by_fetch(self):
        self.login(self.head.user)
        r = self.client.post(reverse("ai:onboarding"), {"what": "tour_done"}, HTTP_X_REQUESTED_WITH="fetch")
        self.assertEqual(r.json(), {"ok": True})
        st = OnboardingState.objects.get(school=self.school, user=self.head.user)
        self.assertIsNotNone(st.tour_done_at)
        self.assertIsNotNone(st.welcomed_at)
        self.assertEqual(self.client.post(reverse("ai:onboarding"), {"what": "nonsense"}).status_code, 400)

    def test_help_page_by_role(self):
        self.login(self.head.user)
        r = self.client.get(reverse("ai:help"))
        self.assertContains(r, "What can Omega do?")
        self.assertContains(r, "Replay the tour")
        self.assertContains(r, "Fees and store")
        self.login(self.teacher)
        r = self.client.get(reverse("ai:help"))
        self.assertNotContains(r, "Fees and store")
        self.assertContains(r, "Attendance and results")

    def test_empty_students_page_points_to_batch(self):
        self.login(self.head.user)
        r = self.client.get(reverse("students:list") + "?q=zzzz-nobody")
        self.assertContains(r, "No students match")

    def test_every_role_loads_pages_with_onboarding(self):
        from apps.growth.models import DemoLogin
        for d in DemoLogin.objects.filter(school=self.school):
            self.login(d.user)
            for n in ("dashboard:home", "ai:help", "students:list", "attendance:home"):
                code = self.client.get(reverse(n)).status_code
                self.assertIn(code, (200, 302, 403), f"{d.role_label} → {n} gave {code}")
