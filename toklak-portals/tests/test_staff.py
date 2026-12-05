"""Teachers & Staff records and payroll records."""
import datetime
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.ai import tools
from apps.notifications.models import Notification
from apps.staff import services as st
from apps.staff.models import Payslip, StaffProfile

PW = "Str0ng-Passw0rd!"


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        self.t = user("t@a.ng", "Teacher Ada")
        self.tm = acc.join_with_teacher_code(self.t, self.school.teacher_join_code)
        self.acct = user("acct@a.ng", "Accountant")
        acc.accept_invitation(self.acct, acc.create_invitation(actor_membership=self.hm, email="acct@a.ng",
                                                               role=Role.objects.get(school=self.school, key="accountant")))
        self.am = Membership.objects.get(user=self.acct)

    def salary(self, u, basic=10_000_000, housing=2_000_000, transport=1_000_000):
        p = st.profile_for(self.school, u)
        st.save_profile(membership=self.hm, profile=p, data={"basic_kobo": basic, "housing_kobo": housing,
                                                              "transport_kobo": transport, "bank_name": "GTBank"},
                        secrets={"account_number": "0123456789"})
        return p


class ProfileTests(Base):
    def test_secrets_encrypted_and_masked(self):
        p = self.salary(self.t)
        p.refresh_from_db()
        self.assertNotIn("0123456789", p.account_number_sealed)
        self.assertEqual((p.account_number, p.account_masked), ("0123456789", "••••••6789"))
        with self.assertRaises(st.StaffError):
            st.save_profile(membership=self.tm, profile=p, data={})

    def test_pages_and_permissions(self):
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("staff:home")), "Teacher Ada")
        r = self.client.post(reverse("staff:edit", args=[self.t.pk]), {
            "employment_type": "nysc", "basic_kobo": "60,000", "account_number": "123", "is_active": "on"})
        self.assertContains(r, "10 digits")
        self.client.force_login(self.t)
        self.assertEqual(self.client.get(reverse("staff:home")).status_code, 403)
        self.assertEqual(self.client.get(reverse("staff:me")).status_code, 200)
        self.assertEqual(self.client.get(reverse("staff:payroll")).status_code, 403)


class PayrollTests(Base):
    def test_pension_paye_and_approval(self):
        self.salary(self.t)
        ps = st.settings_for(self.school)
        ps.paye_bands = [[800000, 0], [None, 10]]
        ps.save()
        run = st.prepare_run(membership=self.am, month=datetime.date(2026, 12, 15))
        slip = Payslip.objects.get(run=run)
        self.assertEqual(slip.gross_kobo, 13_000_000)
        self.assertEqual(slip.pension_kobo, 1_040_000)           # 8% of ₦130,000
        self.assertEqual(slip.employer_pension_kobo, 1_300_000)  # 10%
        annual_taxable = (Decimal(13_000_000 - 1_040_000) * 12) / 100   # ₦1,435,200
        expected = int(((annual_taxable - 800000) * Decimal("0.10") * 100 / 12).quantize(Decimal("1")))
        self.assertEqual(slip.paye_kobo, expected)
        self.assertEqual(slip.net_kobo, slip.gross_kobo - slip.pension_kobo - slip.paye_kobo)
        with self.assertRaises(st.StaffError):
            st.prepare_run(membership=self.am, month=datetime.date(2026, 12, 1))
        st.adjust(membership=self.am, payslip=slip, amount_kobo=500_000, note="Salary advance")
        with self.assertRaisesMessage(st.StaffError, "Someone other"):
            st.approve(membership=self.am, run=run)
        st.approve(membership=self.hm, run=run)
        self.assertTrue(Notification.objects.filter(user=self.t, title__contains="Payslip").exists())
        with self.assertRaises(st.StaffError):
            st.adjust(membership=self.am, payslip=slip, amount_kobo=0, note="x")

    def test_no_bands_means_zero_paye(self):
        self.salary(self.t)
        run = st.prepare_run(membership=self.am, month=datetime.date(2026, 11, 1))
        self.assertEqual(Payslip.objects.get(run=run).paye_kobo, 0)

    def test_payslip_privacy_and_bank_schedule(self):
        self.salary(self.t)
        other = user("o@a.ng", "Other")
        acc.join_with_teacher_code(other, self.school.teacher_join_code)
        self.salary(other)
        run = st.prepare_run(membership=self.am, month=datetime.date(2026, 10, 1))
        mine = Payslip.objects.get(run=run, staff__user=self.t)
        theirs = Payslip.objects.get(run=run, staff__user=other)
        self.client.force_login(self.t)
        self.assertEqual(self.client.get(reverse("staff:payslip", args=[mine.pk])).status_code, 404)  # draft
        st.approve(membership=self.hm, run=run)
        self.assertEqual(self.client.get(reverse("staff:payslip", args=[mine.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("staff:payslip", args=[theirs.pk])).status_code, 404)
        self.client.force_login(self.acct)
        csv = self.client.get(reverse("staff:run", args=[run.pk]) + "?export=bank").content.decode("utf-8-sig")
        self.assertIn("0123456789", csv)

    def test_ai_tools_never_show_salaries_of_others(self):
        self.salary(self.t)
        rows = tools.TOOLS["staff_directory"]["fn"](self.hm)
        self.assertNotIn("basic", str(rows).lower())
        run = st.prepare_run(membership=self.am, month=datetime.date(2026, 9, 1))
        st.approve(membership=self.hm, run=run)
        self.assertEqual(len(tools.TOOLS["my_payslips"]["fn"](self.tm)), 1)
        self.assertEqual(tools.TOOLS["my_payslips"]["fn"](self.am), [])
        self.assertTrue(StaffProfile.objects.exists())
