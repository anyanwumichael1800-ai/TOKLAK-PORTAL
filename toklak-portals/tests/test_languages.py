"""Yorùbá / Igbo / Hausa interface for parent-facing pages, and Omega replying in the user's language."""
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.ai.services import system_prompt
from apps.familylink import services as fam
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"


class LanguageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.head = User.objects.create_user(email="head@a.ng", password=PW, full_name="Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        hm = Membership.objects.get(user=self.head)
        kid = stu.register_student(school=self.school, data={"first_name": "Ada", "last_name": "O", "gender": "female"})
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email="mum@a.ng")
        fam.link_guardian(student=kid, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=hm, email="mum@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        self.mum = User.objects.create_user(email="mum@a.ng", password=PW, full_name="Mum")
        acc.accept_invitation(self.mum, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")

    def test_each_language(self):
        self.client.force_login(self.mum)
        for code, nav, log_out in (("yo", "Àwọn ọmọ mi", "Jáde"), ("ig", "Ụmụ m", "Pụọ"), ("ha", "'Ya'yana", "Fita")):
            self.mum.language = code
            self.mum.save(update_fields=["language"])
            r = self.client.get(reverse("familylink:portal"))
            self.assertContains(r, log_out)
            self.assertIn(nav, r.content.decode().replace("&#x27;", "'").replace("&#39;", "'"))
            self.assertEqual(r["Content-Language"], code)

    def test_english_default_and_no_leak_between_users(self):
        self.mum.language = "yo"
        self.mum.save(update_fields=["language"])
        self.client.force_login(self.mum)
        self.client.get(reverse("familylink:portal"))
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("dashboard:home")), "Log out")

    def test_profile_setting_and_omega_rule(self):
        self.client.force_login(self.mum)
        self.client.post(reverse("accounts:profile"), {"full_name": "Mum", "phone": "", "language": "ha"})
        self.mum.refresh_from_db()
        self.assertEqual(self.mum.language, "ha")
        m = Membership.objects.get(user=self.mum)
        self.assertIn("preferred language, Hausa", system_prompt(m))
        head_prompt = system_prompt(Membership.objects.get(user=self.head))
        self.assertNotIn("preferred language", head_prompt)
        self.assertIn("reply in the language of the user's latest message", head_prompt)  # any language, for everyone
