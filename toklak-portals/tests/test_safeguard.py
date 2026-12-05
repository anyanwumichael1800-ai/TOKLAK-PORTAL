"""Pickup security, consent, data-protection requests/export, money 2FA requirement."""
import io
import json

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.ai import tools
from apps.familylink import services as fam
from apps.familylink.models import GuardianRelationship
from apps.notifications.models import Notification
from apps.safeguard import services as sg
from apps.safeguard.models import Consent, DataRequest, PickupCode, PickupLog
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


def photo():
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (10, 120, 200)).save(buf, format="JPEG")
    return SimpleUploadedFile("face.jpg", buf.getvalue(), content_type="image/jpeg")


@override_settings(FILE_STORAGE="local")
class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        self.ada = stu.register_student(school=self.school, data={"first_name": "Ada", "last_name": "Obi",
                                                                  "gender": "female"}, admission_number="A1")
        self.ben = stu.register_student(school=self.school, data={"first_name": "Ben", "last_name": "Obi",
                                                                  "gender": "male"}, admission_number="B1")
        self.mum = self.parent("mum@a.ng", "Mum", self.ada)
        self.sec = user("sec@a.ng", "Gate")
        acc.accept_invitation(self.sec, acc.create_invitation(
            actor_membership=self.hm, email="sec@a.ng", role=Role.objects.get(school=self.school, key="security_officer")))
        self.sm = Membership.objects.get(user=self.sec)

    def parent(self, email, name, child, **link):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name=name, email=email)
        fam.link_guardian(student=child, guardian=g, relationship="mother")
        if link:
            GuardianRelationship.objects.filter(guardian=g, student=child).update(**link)
        inv = acc.create_invitation(actor_membership=self.hm, email=email,
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        u = user(email, name)
        acc.accept_invitation(u, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        return u


class PickupTests(Base):
    def test_approved_person_with_photo_flow(self):
        p = sg.request_pickup_person(user=self.mum, school=self.school, student=self.ada, full_name="Uncle Chuks",
                                     relationship="Uncle", photo=photo())
        self.assertEqual(p.status, "pending")
        self.assertTrue(Notification.objects.filter(user=self.head, title__contains="Pickup person").exists())
        with self.assertRaises(sg.SafeguardError):
            sg.release(membership=self.sm, student=self.ada, collected_by="", method="list", person=p)
        sg.decide_person(membership=self.hm, person=p, approve=True)
        self.client.force_login(self.sec)
        r = self.client.get(reverse("safeguard:gate") + f"?s={self.ada.pk}")
        self.assertContains(r, "Uncle Chuks")
        self.assertEqual(self.client.get(reverse("file", args=[p.photo_id])).status_code, 200)
        self.client.post(reverse("safeguard:gate"), {"action": "list", "student": self.ada.pk, "person": p.pk})
        self.assertEqual(PickupLog.objects.get().collected_by, "Uncle Chuks")
        self.assertTrue(Notification.objects.filter(user=self.mum, title__contains="collected").exists())

    def test_one_time_code_works_once_today(self):
        c = sg.make_code(user=self.mum, school=self.school, student=self.ada, for_name="Driver Musa")
        self.assertEqual(len(c.code), 6)
        found = sg.check_code(membership=self.sm, code=c.code)
        sg.release(membership=self.sm, student=found.student, collected_by="", method="code", code=found)
        with self.assertRaises(sg.SafeguardError):
            sg.check_code(membership=self.sm, code=c.code)
        old = sg.make_code(user=self.mum, school=self.school, student=self.ada, for_name="X")
        PickupCode.objects.filter(pk=old.pk).update(valid_on=timezone.localdate() - timezone.timedelta(days=1))
        with self.assertRaises(sg.SafeguardError):
            sg.check_code(membership=self.sm, code=old.code)

    def test_restricted_guardian_blocked_and_flagged(self):
        dad = self.parent("dad@a.ng", "Dad", self.ada, custody_restricted=True, restriction_note="Court order")
        link = GuardianRelationship.objects.get(guardian__user=dad)
        with self.assertRaises(sg.SafeguardError):
            sg.release(membership=self.sm, student=self.ada, collected_by="", method="guardian", guardian_link=link)
        self.client.force_login(self.sec)
        r = self.client.get(reverse("safeguard:gate") + f"?s={self.ada.pk}")
        self.assertContains(r, "DO NOT RELEASE to Dad")
        self.assertContains(r, "Court order")
        info = tools.TOOLS["pickup_info"]["fn"](self.sm, student="Ada")
        self.assertEqual(info["do_not_release_to"], ["Dad"])

    def test_parent_limits(self):
        with self.assertRaises(sg.SafeguardError):
            sg.make_code(user=self.mum, school=self.school, student=self.ben, for_name="x")
        with self.assertRaises(sg.SafeguardError):
            sg.request_pickup_person(user=self.mum, school=self.school, student=self.ben, full_name="x",
                                     relationship="y")
        GuardianRelationship.objects.filter(guardian__user=self.mum).update(can_pick_up=False)
        with self.assertRaises(sg.SafeguardError):
            sg.make_code(user=self.mum, school=self.school, student=self.ada, for_name="x")
        # teachers can't use the gate
        t = user("t@a.ng")
        acc.join_with_teacher_code(t, self.school.teacher_join_code)
        self.client.force_login(t)
        self.assertEqual(self.client.get(reverse("safeguard:gate")).status_code, 403)

    def test_code_attempts_throttled(self):
        for _ in range(20):
            with self.assertRaises(sg.SafeguardError):
                sg.check_code(membership=self.sm, code="000000")
        with self.assertRaisesMessage(sg.SafeguardError, "Too many"):
            sg.check_code(membership=self.sm, code="123456")

    def test_parent_page(self):
        self.client.force_login(self.mum)
        r = self.client.post(reverse("safeguard:parent"), {"action": "code", "student": self.ada.pk,
                                                           "for_name": "Aunty Bisi"}, follow=True)
        self.assertContains(r, "Today&#x27;s pickup code for Ada")
        self.assertContains(self.client.get(reverse("dashboard:home")), "Safety &amp; pickup")


class ConsentTests(Base):
    def test_parent_sets_consent_history_kept(self):
        self.client.force_login(self.mum)
        self.client.post(reverse("safeguard:parent"), {"action": "consent", "student": self.ada.pk, "photos": "on"})
        self.client.post(reverse("safeguard:parent"), {"action": "consent", "student": self.ada.pk})
        self.assertEqual(Consent.objects.filter(student=self.ada, kind="photos").count(), 2)
        self.assertFalse(sg.has_consent(self.ada, "photos"))
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("safeguard:approvals")), "Ada Obi")

    def test_ai_opt_out_respected(self):
        self.assertEqual(tools.TOOLS["student_profile"]["fn"](self.hm, student="A1")["name"], "Ada Obi")
        sg.set_consent(user=self.mum, school=self.school, student=self.ada, kind="ai", granted=False)
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["student_profile"]["fn"](self.hm, student="A1")
        self.assertEqual(tools.TOOLS["search_students"]["fn"](self.hm, query="Obi")[0]["name"], "Ben Obi")


class DataRightsTests(Base):
    def test_export_contains_only_my_data(self):
        self.client.force_login(self.mum)
        r = self.client.post(reverse("safeguard:my_data"), {"action": "download"})
        data = json.loads(r.content)
        self.assertEqual(data["account"]["email"], "mum@a.ng")
        self.assertEqual(data["guardian_records"][0]["children"][0]["name"], "Ada Obi")
        self.assertNotIn("head@a.ng", r.content.decode())
        self.assertEqual(self.client.post(reverse("safeguard:my_data"), {"action": "download"}).status_code, 302)

    def test_request_flow(self):
        self.client.force_login(self.mum)
        self.client.post(reverse("safeguard:my_data"), {"action": "request", "kind": "correction",
                                                        "details": "My phone number is wrong"})
        req = DataRequest.objects.get()
        self.assertTrue(Notification.objects.filter(user=self.head, title__contains="Data protection").exists())
        self.client.force_login(self.sec)
        self.assertEqual(self.client.get(reverse("safeguard:requests")).status_code, 403)
        self.client.force_login(self.head)
        self.client.post(reverse("safeguard:requests"), {"req": req.pk, "action": "done", "response": "Fixed it."})
        req.refresh_from_db()
        self.assertEqual(req.status, "done")
        self.assertTrue(Notification.objects.filter(user=self.mum, title__contains="data request").exists())

    def test_privacy_page_public(self):
        self.assertContains(self.client.get(reverse("privacy")), "Nigeria Data Protection Act")


class Money2FATests(Base):
    def test_required_only_when_switched_on(self):
        acct = user("acct@a.ng")
        acc.accept_invitation(acct, acc.create_invitation(actor_membership=self.hm, email="acct@a.ng",
                                                          role=Role.objects.get(school=self.school, key="accountant")))
        self.client.force_login(acct)
        self.assertEqual(self.client.get(reverse("finance:home")).status_code, 200)
        self.school.require_money_2fa = True
        self.school.save()
        r = self.client.get(reverse("finance:home"))
        self.assertRedirects(r, reverse("accounts:twofactor"), fetch_redirect_response=False)
        self.client.force_login(self.mum)  # parents viewing fees aren't money staff
        self.assertEqual(self.client.get(reverse("finance:family")).status_code, 200)

    def test_setting_on_school_form(self):
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("accounts:school_profile")), "require_money_2fa")
