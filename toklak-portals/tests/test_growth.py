"""Demo school, referrals, setup checklist, sales page, health check."""
from unittest import mock

from django.test import TestCase

from apps.accounts.models import User
from apps.growth import demo
from apps.growth.models import DemoLogin

PW = "Str0ng-Passw0rd!"


class DemoSchoolTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@toklak.ng", password=PW, full_name="Owner",
                                              is_platform_admin=True)

    def test_demo_school_is_full_and_silent(self):
        with mock.patch("apps.core.email.send_email") as email, \
                mock.patch("apps.notifications.channels.send_sms") as sms, \
                mock.patch("apps.notifications.channels.send_whatsapp") as wa, \
                self.captureOnCommitCallbacks(execute=True):
            school, password = demo.create_demo_school(owner=self.owner)
        self.assertTrue(school.is_demo)
        email.assert_not_called(); sms.assert_not_called(); wa.assert_not_called()
        from apps.attendance.models import AttendanceRecord
        from apps.finance.models import Invoice, Payment
        from apps.students.models import Student
        self.assertEqual(Student.objects.filter(school=school).count(), 60)
        self.assertGreater(AttendanceRecord.objects.filter(school=school).count(), 500)
        self.assertEqual(Invoice.objects.filter(school=school).count(), 60)
        self.assertGreater(Payment.objects.filter(school=school).count(), 30)
        logins = DemoLogin.objects.filter(school=school)
        self.assertEqual(logins.count(), 11)
        self.assertTrue(self.client.login(email=logins[0].user.email, password=password))
        self.assertEqual(self.client.get("/app/").status_code, 200)

        # The full, data-heavy demo must delete cleanly and leave real accounts alone.
        from apps.growth.demo import delete_demo_school
        from apps.accounts.models import User
        from apps.tenants.models import School
        delete_demo_school(school=school)
        self.assertFalse(School.objects.filter(pk=school.pk).exists())
        self.assertFalse(User.objects.filter(email__endswith="@demo.toklak.ng").exists())
        self.assertTrue(User.objects.filter(pk=self.owner.pk).exists())
