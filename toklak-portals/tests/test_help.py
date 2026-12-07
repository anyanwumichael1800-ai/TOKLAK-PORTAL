"""Help & Documentation: content coverage, pages, release notes, status and support tickets."""
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts import services
from apps.accounts.models import Membership, User
from apps.core.models import AuditLog
from apps.help import content
from apps.help.models import SupportReply, SupportTicket
from apps.help.render import render_body, render_markdown
from apps.navigation.registry import BUILT, MODULES, MODULES_BY_SLUG, ROLE_TEMPLATES
from apps.notifications.models import Notification

PW = "Str0ng-Passw0rd!"


def make_user(email, name="Test User", **extra):
    return User.objects.create_user(email=email, password=PW, full_name=name, **extra)


class ContentTests(TestCase):
    def test_every_registry_module_has_a_guide(self):
        """Future modules can't ship without a help guide."""
        guided = {a["module"] for a in content.ARTICLES if a["category"] == "guide"}
        missing = [m.slug for m in MODULES if m.slug not in guided]
        self.assertEqual(missing, [], f"Modules without a help guide: {missing}")

    def test_articles_are_well_formed(self):
        slugs = set()
        role_keys = set(ROLE_TEMPLATES)
        for a in content.ARTICLES:
            self.assertEqual(set(a), {"slug", "title", "category", "module", "roles", "summary", "body"})
            self.assertNotIn(a["slug"], slugs)
            slugs.add(a["slug"])
            self.assertIn(a["category"], ("getting-started", "guide", "tutorial", "faq"))
            self.assertTrue(a["module"] == "" or a["module"] in MODULES_BY_SLUG, a["slug"])
            self.assertIsInstance(a["roles"], tuple)
            self.assertTrue(set(a["roles"]) <= role_keys, a["slug"])
            self.assertTrue(a["title"] and a["summary"] and a["body"])

    def test_minimum_content(self):
        cats = [a["category"] for a in content.ARTICLES]
        self.assertGreaterEqual(cats.count("tutorial"), 10)
        self.assertGreaterEqual(cats.count("faq"), 15)
        for role in ("head_admin", "admin", "teacher", "parent", "student", "accountant"):
            self.assertIn(role, content.for_role(role)["roles"], role)
        self.assertEqual(content.for_role("librarian")["slug"], "getting-started-staff")
        self.assertEqual(content.for_role("some_custom_role")["slug"], "getting-started-staff")

    def test_interface(self):
        self.assertEqual(content.get("guide-finance")["module"], "finance")
        self.assertIsNone(content.get("nope"))
        self.assertEqual(content.search("generate invoices")[0]["slug"], "tutorial-fees-invoices")
        self.assertEqual(content.search("take register")[0]["slug"], "tutorial-take-register")
        self.assertEqual(content.search(""), [])
        self.assertLessEqual(len(content.search("the", limit=3)), 3)
        self.assertEqual(content.for_module("finance")[0]["category"], "guide")
        self.assertTrue(content.search("pay school fees online")[0]["slug"].startswith("faq-pay-fees"))

    def test_states_fee_policy(self):
        text = content.get("faq-pay-fees-online")["body"]
        self.assertIn("not paid through TOKLAK", text)
        self.assertIn("Paystack is used only", text)

    def test_help_module_built(self):
        m = MODULES_BY_SLUG["help"]
        self.assertEqual((m.status, m.url_name), (BUILT, "help:home"))
        self.assertNotEqual(m.phase, "J")


class RenderTests(TestCase):
    def test_body_lists_and_escaping(self):
        html = str(render_body("Intro <b>x</b>\n\n1. One\n2. Two\n\n- A\n- B\n\nEnd"))
        self.assertIn("<p>Intro &lt;b&gt;x&lt;/b&gt;</p>", html)
        self.assertIn("<ol><li>One</li><li>Two</li></ol>", html)
        self.assertIn("<ul><li>A</li><li>B</li></ul>", html)
        self.assertIn("<p>End</p>", html)

    def test_markdown(self):
        html = str(render_markdown("# Title\n## Sub\n- **bold** <script>\n\ntext"))
        self.assertIn("<h2>Title</h2>", html)
        self.assertIn("<h3>Sub</h3>", html)
        self.assertIn("<li><strong>bold</strong> &lt;script&gt;</li>", html)
        self.assertNotIn("<script>", html)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = make_user("head@a.ng", "Head A")
        self.school = services.provision_school(name="Alpha Academy", head_user=self.head)
        self.admin = make_user("admin@a.ng", "Admin A")
        services.join_with_admin_token(self.admin, self.school.admin_invite_token)
        self.teacher = make_user("teacher@a.ng", "Teacher A")
        self.teacher_m = services.join_with_teacher_code(self.teacher, self.school.teacher_join_code)
        self.teacher2 = make_user("teacher2@a.ng", "Teacher B")
        self.teacher2_m = services.join_with_teacher_code(self.teacher2, self.school.teacher_join_code)
        self.other_head = make_user("head@b.ng", "Head B")
        self.other = services.provision_school(name="Beta College", head_user=self.other_head)


class PageTests(Base):
    def test_pages_render_for_head_admin(self):
        self.client.force_login(self.head)
        for name, args in (("help:home", []), ("help:category", ["guides"]), ("help:category", ["faqs"]),
                           ("help:category", ["tutorials"]), ("help:category", ["getting-started"]),
                           ("help:article", ["guide-finance"]), ("help:release_notes", []),
                           ("help:status", []), ("help:contact", []), ("help:tickets", [])):
            resp = self.client.get(reverse(name, args=args))
            self.assertEqual(resp.status_code, 200, name)
        resp = self.client.get(reverse("help:home"))
        self.assertContains(resp, "Getting started as Head Admin")
        self.assertNotContains(resp, "Phase J")

    def test_every_article_renders(self):
        self.client.force_login(self.head)
        for a in content.ARTICLES:
            self.assertEqual(self.client.get(reverse("help:article", args=[a["slug"]])).status_code, 200, a["slug"])
        self.assertEqual(self.client.get(reverse("help:article", args=["missing"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("help:category", args=["nope"])).status_code, 404)

    def test_role_aware_home_and_module_link(self):
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("help:home"))
        self.assertEqual(resp.context["mine"]["slug"], "getting-started-teacher")
        # Teachers can't open Finance, so its guide has no "Open" link.
        resp = self.client.get(reverse("help:article", args=["guide-finance"]))
        self.assertEqual(resp.context["module_url"], "")
        resp = self.client.get(reverse("help:article", args=["guide-attendance"]))
        self.assertEqual(resp.context["module_url"], reverse("attendance:home"))
        self.assertContains(resp, "Open this module")

    def test_search(self):
        self.client.force_login(self.head)
        resp = self.client.get(reverse("help:home"), {"q": "generate invoices"})
        self.assertContains(resp, "Set fees and generate invoices")
        resp = self.client.get(reverse("help:home"), {"q": "<script>"})
        self.assertNotContains(resp, "<script>alert")
        self.assertEqual(resp.status_code, 200)

    def test_sidebar_links_to_help(self):
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("navigation:module", args=["help"]))
        self.assertRedirects(resp, reverse("help:home"))

    def test_requires_login_and_permission(self):
        resp = self.client.get(reverse("help:home"))
        self.assertEqual(resp.status_code, 302)
        role = self.teacher_m.role
        role.permissions.remove(*role.permissions.filter(code="help.view"))
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("help:home")).status_code, 403)

    def test_release_notes_missing_files(self):
        self.client.force_login(self.head)
        with mock.patch("apps.help.views._read_doc", return_value=None):
            resp = self.client.get(reverse("help:release_notes"))
        self.assertContains(resp, "isn't available")

    def test_release_notes_read_from_disk(self):
        self.client.force_login(self.head)
        resp = self.client.get(reverse("help:release_notes"))
        self.assertContains(resp, "<h2>")

    def test_status_never_shows_secrets(self):
        self.client.force_login(self.head)
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "sk-SECRET-VALUE", "TERMII_API_KEY": "t_SECRET",
                                           "TERMII_SENDER_ID": "TOKLAK"}):
            resp = self.client.get(reverse("help:status"))
        self.assertNotContains(resp, "SECRET")
        self.assertContains(resp, "Omega AI")
        self.assertTrue(resp.context["db_ok"])
        on = {c["name"]: c["ok"] for c in resp.context["checks"]}
        self.assertTrue(on["Omega AI"] and on["SMS"])

    @override_settings(SUPPORT_EMAIL="help@toklak.example")
    def test_contact_shows_support_email(self):
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(reverse("help:contact")), "help@toklak.example")


class TicketTests(Base):
    def new_ticket(self, user, subject="Invoices wrong"):
        self.client.force_login(user)
        resp = self.client.post(reverse("help:contact"), {"subject": subject, "message": "Details here",
                                                          "category": "problem"})
        t = SupportTicket.objects.latest("pk")
        self.assertRedirects(resp, reverse("help:ticket", args=[t.pk]))
        return t

    def test_create_scoped_and_audited(self):
        t = self.new_ticket(self.teacher)
        self.assertEqual((t.school, t.created_by, t.status, t.category),
                         (self.school, self.teacher, "open", "problem"))
        self.assertTrue(AuditLog.objects.filter(action="help.ticket_created", school=self.school).exists())

    def test_validation(self):
        self.client.force_login(self.teacher)
        self.client.post(reverse("help:contact"), {"subject": "", "message": "x", "category": "problem"})
        self.client.post(reverse("help:contact"), {"subject": "x", "message": "x", "category": "bogus"})
        self.assertFalse(SupportTicket.objects.exists())

    def test_members_see_only_own_managers_see_all(self):
        t = self.new_ticket(self.teacher)
        self.client.force_login(self.teacher2)
        self.assertEqual(self.client.get(reverse("help:ticket", args=[t.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("help:ticket_reply", args=[t.pk]), {"body": "hi"}).status_code, 404)
        self.assertNotContains(self.client.get(reverse("help:tickets")), "Invoices wrong")
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("help:ticket", args=[t.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse("help:tickets")), "Invoices wrong")

    def test_other_school_cannot_see(self):
        t = self.new_ticket(self.teacher)
        self.client.force_login(self.other_head)
        self.assertEqual(self.client.get(reverse("help:ticket", args=[t.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("help:tickets")), "Invoices wrong")

    def test_member_reply_and_close(self):
        t = self.new_ticket(self.teacher)
        self.client.post(reverse("help:ticket_close", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.status, "closed")
        self.client.post(reverse("help:ticket_reply", args=[t.pk]), {"body": "Still broken"})
        t.refresh_from_db()
        self.assertEqual(t.status, "open")
        self.assertTrue(SupportReply.objects.filter(ticket=t, from_platform=False, author=self.teacher).exists())

    def test_platform_console_reply_notifies_creator(self):
        t = self.new_ticket(self.teacher)
        pa = make_user("ops@toklak.ng", "Ops", is_platform_admin=True)
        from apps.accounts import twofactor
        twofactor.enable(pa, twofactor.new_secret())
        self.client.force_login(pa)
        resp = self.client.get(reverse("platform_admin:support_tickets"))
        self.assertContains(resp, "Invoices wrong")
        self.assertContains(resp, "Alpha Academy")
        self.assertContains(self.client.get(reverse("platform_admin:overview")), "Support tickets")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("platform_admin:support_ticket", args=[t.pk]),
                             {"action": "reply", "body": "Fixed, please check."})
        t.refresh_from_db()
        self.assertEqual(t.status, "answered")
        n = Notification.objects.get(user=self.teacher, school=self.school)
        self.assertEqual(n.url, reverse("help:ticket", args=[t.pk]))
        self.assertTrue(AuditLog.objects.filter(action="help.ticket_answered", school=self.school).exists())
        # The member sees the platform's reply.
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(reverse("help:ticket", args=[t.pk])), "Fixed, please check.")
        # Close from the console.
        self.client.force_login(pa)
        self.client.post(reverse("platform_admin:support_ticket", args=[t.pk]), {"action": "close"})
        t.refresh_from_db()
        self.assertEqual(t.status, "closed")

    def test_school_members_cannot_open_console_tickets(self):
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("platform_admin:support_tickets")).status_code, 403)
        self.assertEqual(Membership.objects.filter(user=self.head).count(), 1)
