"""Clearing a school's data: Start over (keep account and staff) and Close account, with all the safety steps."""
import datetime
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts import erasure
from apps.accounts.models import DataErasure, Membership, User
from apps.core import audit

from .test_learning import LearningBase


@override_settings(FILE_STORAGE="local")
class ErasureTests(LearningBase):
    def setUp(self):
        self.head = self.school.memberships.get(is_head=True)
        self.p2fa = mock.patch.object(User, "has_2fa", new_callable=mock.PropertyMock, return_value=True)
        self.p2fa.start()
        self.addCleanup(self.p2fa.stop)

    def exported(self):
        audit.record("settings.data_exported", school=self.school, actor=self.head.user, target=self.school,
                     summary="export")

    def test_safety_steps(self):
        with self.assertRaises(erasure.ErasureError) as cm:
            erasure.request(membership=self.head, kind="start_over", typed_name=self.school.name)
        self.assertIn("export", str(cm.exception))
        self.exported()
        with self.assertRaises(erasure.ErasureError):
            erasure.request(membership=self.head, kind="start_over", typed_name="wrong name")
        with self.assertRaises(erasure.ErasureError):
            erasure.request(membership=self.tm, kind="start_over", typed_name=self.school.name)
        e = erasure.request(membership=self.head, kind="start_over", typed_name=self.school.name.lower())
        self.assertGreater(e.run_after, timezone.now() + datetime.timedelta(minutes=9))
        self.assertEqual(erasure.run_due(), 0)  # nothing before 10 minutes
        erasure.cancel(erasure=e, user=self.head.user, membership=self.head)
        self.assertIsNone(erasure.pending_for(self.school))

    def test_start_over_keeps_school_staff_and_plan(self):
        from apps.academics.models import SchoolClass
        from apps.billing.models import SchoolSubscription
        from apps.core.models import AuditLog
        from apps.students.models import Student
        self.exported()
        staff_before = Membership.objects.filter(school=self.school).exclude(role__key__in=["parent", "student"]) \
            .filter(status=Membership.ACTIVE).count()
        had_sub = SchoolSubscription.objects.filter(school=self.school).exists()
        e = erasure.request(membership=self.head, kind="start_over", typed_name=self.school.name)
        n = erasure.run_due(now=e.run_after + datetime.timedelta(minutes=1))
        self.assertEqual(n, 1)
        e.refresh_from_db()
        self.assertIsNotNone(e.done_at, e.result)
        self.assertFalse(Student.objects.filter(school=self.school).exists())
        self.assertFalse(SchoolClass.objects.filter(school=self.school).exists())
        self.assertEqual(Membership.objects.filter(school=self.school, status=Membership.ACTIVE)
                         .exclude(role__key__in=["parent", "student"]).count(), staff_before)
        self.assertFalse(Membership.objects.filter(school=self.school, role__key__in=["parent", "student"]).exists())
        self.assertTrue(Membership.objects.filter(school=self.school, is_head=True).exists())
        self.assertEqual(SchoolSubscription.objects.filter(school=self.school).exists(), had_sub)
        self.assertTrue(AuditLog.objects.filter(school=self.school, action="school.data_cleared").exists())
        self.login(self.head.user)
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 200)

    def test_close_deletes_school_and_keeps_record(self):
        from apps.tenants.models import School
        self.exported()
        e = erasure.request(membership=self.head, kind="close", typed_name=self.school.name)
        pk = self.school.pk
        erasure.run_due(now=e.run_after + datetime.timedelta(minutes=1))
        self.assertFalse(School.objects.filter(pk=pk).exists())
        e.refresh_from_db()
        self.assertIsNone(e.school_id)
        self.assertIsNotNone(e.done_at)
        self.assertTrue(User.objects.filter(pk=self.head.user_id).exists())  # people's own logins stay

    def test_pages(self):
        self.login(self.head.user)
        r = self.client.get(reverse("accounts:data_management"))
        self.assertContains(r, "Download the full export above first")
        self.exported()
        self.assertContains(self.client.get(reverse("accounts:data_management")), "Schedule it")
        self.client.post(reverse("accounts:erasure_request"), {"kind": "start_over", "typed_name": self.school.name})
        self.assertIsNotNone(erasure.pending_for(self.school))
        self.assertContains(self.client.get(reverse("dashboard:home")), "Review or cancel")
        self.client.post(reverse("accounts:erasure_cancel"))
        self.assertIsNone(erasure.pending_for(self.school))


class ErasureRunsOnVisitTests(ErasureTests):
    def test_overdue_start_over_runs_when_an_admin_opens_the_page(self):
        from django.urls import reverse

        from apps.accounts.models import DataErasure
        from apps.students.models import Student
        self.exported()
        e = erasure.request(membership=self.head, kind="start_over", typed_name=self.school.name)
        DataErasure.objects.filter(pk=e.pk).update(run_after=timezone.now() - datetime.timedelta(hours=7))
        self.login(self.head.user)
        r = self.client.get(reverse("accounts:data_management"), follow=True)
        self.assertContains(r, "Start over is done")
        e.refresh_from_db()
        self.assertIsNotNone(e.done_at, e.result)
        self.assertFalse(Student.objects.filter(school=self.school).exists())

    def test_not_due_yet_does_nothing(self):
        self.exported()
        erasure.request(membership=self.head, kind="start_over", typed_name=self.school.name)
        self.assertEqual(erasure.run_if_due(self.school), "")
