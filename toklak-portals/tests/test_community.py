"""Offline register/score saves, forms & consent signed on phones, merit and house points."""
import base64
import io

from django.urls import reverse
from django.utils import timezone

from apps.academics.models import ClassSubject
from apps.attendance.models import AttendanceRecord
from apps.consent.models import ConsentForm, ConsentResponse
from apps.merits.models import House, HouseMember, MeritAward
from apps.notifications.models import Notification
from apps.results.models import ResultSheet

from .test_learning import LearningBase


def signature():
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (300, 120), "white")
    ImageDraw.Draw(img).line([(10, 60), (290, 70)], fill="black", width=3)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


class OfflineSaveTests(LearningBase):
    def register_url(self):
        return reverse("attendance:register", args=[self.cls.pk])

    def test_register_offline_send_gets_json(self):
        self.login(self.teacher)
        day = timezone.localdate()
        students = [e.student for e in self.cls.enrollments.filter(status="active")]
        data = {"date": day.isoformat(), **{f"s{s.pk}": "present" for s in students}}
        data[f"s{self.student.pk}"] = "absent"
        r = self.client.post(self.register_url(), data, HTTP_X_TOKLAK_OFFLINE="1")
        self.assertEqual(r.json()["ok"], True)
        self.assertEqual(AttendanceRecord.objects.get(student=self.student, date=day).status, "absent")
        # incomplete register → a clear "no", nothing half-saved
        del data[f"s{students[1].pk}"]
        data[f"s{self.student.pk}"] = "present"
        r = self.client.post(self.register_url(), data, HTTP_X_TOKLAK_OFFLINE="1")
        self.assertFalse(r.json()["ok"])
        self.assertEqual(AttendanceRecord.objects.get(student=self.student, date=day).status, "absent")
        # a normal (online) save still redirects as before
        data[f"s{students[1].pk}"] = "present"
        self.assertEqual(self.client.post(self.register_url(), data).status_code, 302)

    def test_pages_carry_the_offline_outbox(self):
        self.login(self.teacher)
        page = self.client.get(self.register_url())
        self.assertContains(page, "data-offline-label")
        self.assertContains(page, "js/outbox.js")
        self.assertContains(page, f'data-user="{self.teacher.pk}"')

    def test_score_sheet_offline_send_refused_after_submission(self):
        cs = ClassSubject.objects.filter(school_class=self.cls, teacher=self.teacher).first()
        self.login(self.teacher)
        url = reverse("results:sheet", args=[self.cls.pk, cs.subject_id])
        self.assertEqual(self.client.get(url).status_code, 200)
        sheet = ResultSheet.objects.get(school_class=self.cls, subject=cs.subject)
        if sheet.status in ResultSheet.EDITABLE:
            r = self.client.post(url, {"action": "save"}, HTTP_X_TOKLAK_OFFLINE="1")
            self.assertTrue(r.json()["ok"])
        ResultSheet.objects.filter(pk=sheet.pk).update(status=ResultSheet.APPROVED)
        r = self.client.post(url, {"action": "save"}, HTTP_X_TOKLAK_OFFLINE="1")
        self.assertFalse(r.json()["ok"])
        self.assertIn("can't be edited", r.json()["message"])


class ConsentTests(LearningBase):
    def make_form(self, **kw):
        head = self.school.memberships.get(is_head=True)
        self.login(head.user)
        data = {"title": "Museum trip", "body": "Trip on Friday, ₦2,000.", "kind": "consent",
                "questions": "Emergency phone *\nAllergies", "classes": [self.cls.pk]}
        data.update(kw)
        self.client.post(reverse("consent:home"), data)
        f = ConsentForm.objects.get(title=data["title"])
        self.client.post(reverse("consent:detail", args=[f.pk]), {"action": "send"})
        f.refresh_from_db()
        return f, head.user

    def test_send_sign_track(self):
        f, head = self.make_form()
        self.assertEqual(f.status, "sent")
        self.assertTrue(Notification.objects.filter(user=self.parent, title__contains="Museum trip").exists())
        self.login(self.parent)
        self.assertContains(self.client.get(reverse("consent:parent_home")), "Museum trip")
        url = reverse("consent:sign", args=[f.pk, self.student.pk])
        # missing required answer → refused
        self.client.post(url, {"decision": "yes", "a0": "", "signed_name": "Mrs Parent", "signature": signature()})
        self.assertFalse(ConsentResponse.objects.exists())
        # no drawing → refused
        self.client.post(url, {"decision": "yes", "a0": "0803", "signed_name": "Mrs Parent", "signature": "x"})
        self.assertFalse(ConsentResponse.objects.exists())
        self.client.post(url, {"decision": "yes", "a0": "08031234567", "a1": "Peanuts",
                               "signed_name": "Mrs  Parent", "signature": signature()})
        r = ConsentResponse.objects.get(form=f, student=self.student)
        self.assertEqual((r.decision, r.signed_name), ("yes", "Mrs Parent"))
        self.assertEqual(len(r.receipt), 12)
        self.assertContains(self.client.get(url), r.receipt)

        self.login(head)
        page = self.client.get(reverse("consent:detail", args=[f.pk]))
        self.assertContains(page, "Mrs Parent")
        self.assertContains(self.client.get(reverse("consent:signed_copy", args=[f.pk, r.pk])), "data:image/png")
        csv = self.client.get(reverse("consent:detail", args=[f.pk]) + "?export=csv").content.decode()
        self.assertIn("08031234567", csv)
        self.client.post(reverse("consent:detail", args=[f.pk]), {"action": "close"})
        self.login(self.parent)
        self.client.post(url, {"decision": "no", "signed_name": "Mrs Parent", "signature": signature()})
        self.assertEqual(ConsentResponse.objects.get(pk=r.pk).decision, "yes")  # closed: no change

    def test_only_own_child_and_right_class(self):
        f, _ = self.make_form()
        self.login(self.parent)
        self.assertEqual(self.client.get(reverse("consent:sign", args=[f.pk, self.classmate.pk])).status_code, 403)
        self.login(self.teacher)
        self.assertEqual(self.client.get(reverse("consent:home")).status_code, 403)


class MeritTests(LearningBase):
    def test_houses_award_leaderboard(self):
        head = self.school.memberships.get(is_head=True).user
        self.login(head)
        for name, colour in (("Red", "#DC2626"), ("Blue", "#2563EB")):
            self.client.post(reverse("merits:houses"), {"action": "add", "name": name, "colour": colour})
        self.client.post(reverse("merits:houses"), {"action": "share"})
        self.assertEqual(HouseMember.objects.filter(school=self.school).count(), 60)
        reds, blues = (HouseMember.objects.filter(house__name=n).count() for n in ("Red", "Blue"))
        self.assertEqual((reds, blues), (30, 30))

        self.login(self.teacher)
        page = self.client.get(reverse("merits:home") + f"?class={self.cls.pk}")
        self.assertContains(page, self.student.full_name)
        self.client.post(reverse("merits:home") + f"?class={self.cls.pk}",
                         {"students": [self.student.pk], "points": "5", "category": "academic", "note": "Great"})
        a = MeritAward.objects.get(student=self.student)
        self.assertEqual(a.house, HouseMember.objects.get(student=self.student).house)
        self.assertTrue(Notification.objects.filter(user=self.parent, title__contains="merit").exists())
        # daily cap and no demerits for ordinary teachers
        self.client.post(reverse("merits:home"), {"students": [self.student.pk], "points": "5", "category": "effort"})
        self.client.post(reverse("merits:home"), {"students": [self.student.pk], "points": "5", "category": "effort"})
        self.client.post(reverse("merits:home"), {"students": [self.student.pk], "points": "-3", "category": "conduct"})
        self.assertEqual(MeritAward.objects.filter(student=self.student).count(), 2)

        self.login(self.student_user)
        self.assertContains(self.client.get(reverse("merits:home")), "10")
        board = self.client.get(reverse("merits:board"))
        self.assertContains(board, a.house.name)
        self.login(self.parent)
        self.assertContains(self.client.get(reverse("merits:home")), "Great")

        self.login(head)
        self.client.post(reverse("merits:void", args=[a.pk]))
        self.assertIsNotNone(MeritAward.objects.get(pk=a.pk).voided_at)

    def test_teacher_cannot_award_other_classes(self):
        other = self.other_cs.school_class.enrollments.first().student
        from apps.academics.access import teacher_class_ids
        if self.other_cs.school_class_id in teacher_class_ids(self.teacher, self.school):
            return
        self.login(self.teacher)
        self.client.post(reverse("merits:home"), {"students": [other.pk], "points": "2", "category": "effort"})
        self.assertFalse(MeritAward.objects.filter(student=other).exists())


class EveryRoleLoadsCommunityTests(LearningBase):
    def test_new_pages_never_crash_for_any_role(self):
        from apps.growth.models import DemoLogin
        urls = [reverse("consent:home"), reverse("consent:parent_home"), reverse("merits:home"),
                reverse("merits:board"), reverse("merits:houses"), reverse("attendance:home")]
        for d in DemoLogin.objects.filter(school=self.school):
            self.login(d.user)
            for url in urls:
                code = self.client.get(url).status_code
                self.assertIn(code, (200, 302, 403), f"{d.role_label} → {url} gave {code}")
