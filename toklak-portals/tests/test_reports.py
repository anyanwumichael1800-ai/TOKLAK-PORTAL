"""Reports & Analytics, CSV export safety, PDF report cards and publish notices."""
import datetime
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.attendance import services as at
from apps.familylink import services as fam
from apps.familylink.models import GuardianRelationship
from apps.finance import services as fin
from apps.notifications.models import Notification
from apps.reports import services as rep
from apps.results import services as rs
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        self.year = ac.create_year(school=self.school, name="Y", start_date=TODAY - D(60), end_date=TODAY + D(300),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="First", order=1, start_date=TODAY - D(60),
                                   end_date=TODAY + D(30), make_current=True)
        self.t = user("t@a.ng", "Teacher")
        self.tm = acc.join_with_teacher_code(self.t, self.school.teacher_join_code)
        self.c1 = ac.save_class(school=self.school, data={"name": "JSS 1A", "class_teacher": self.t})
        self.kids = []
        for f, g in (("Ada", "female"), ("Ben", "male"), ("Chi", "female")):
            s = stu.register_student(school=self.school, data={"first_name": f, "last_name": "T", "gender": g})
            ac.enroll(student=s, school_class=self.c1, year=self.year)
            self.kids.append(s)

    def results(self):
        maths = ac.create_subject(school=self.school, name="Mathematics")
        ac.assign_subject(school_class=self.c1, subject=maths, teacher=self.t)
        rs.create_scheme(school=self.school, name="WAEC", bands=rs.WAEC_STYLE)
        comp = rs.add_component(term=self.term, name="Exam", max_score=Decimal(100))
        sheet = rs.get_sheet(school_class=self.c1, subject=maths, term=self.term)
        rs.save_scores(membership=self.tm, sheet=sheet,
                       entries={(s.pk, comp.pk): v for s, v in zip(self.kids, (80, 45, 60))})
        rs.submit(membership=self.tm, sheet=sheet)
        rs.approve(membership=self.hm, sheet=sheet)
        rs.publish_class(membership=self.hm, school_class=self.c1, term=self.term)
        return sheet


class ReportTests(Base):
    def test_students_and_attendance(self):
        data = rep.get(self.hm, "students")
        self.assertEqual(data["rows"][0], ["JSS 1A", 1, 2, 3])
        for i, day in enumerate(range(6)):
            d = TODAY - D(day + 1)
            if d.weekday() >= 5 or d < self.term.start_date:
                continue
            at.save_register(membership=self.hm, school_class=self.c1, day=d,
                             marks={self.kids[0].pk: ("absent", ""), self.kids[1].pk: ("present", ""),
                                    self.kids[2].pk: ("late", "")})
        self.assertEqual(rep.get(self.hm, "attendance")["rows"][0][0], "JSS 1A")

    def test_chronic_absence(self):
        days = [TODAY - D(i) for i in range(1, 20) if (TODAY - D(i)).weekday() < 5][:6]
        for d in days:
            at.save_register(membership=self.hm, school_class=self.c1, day=d,
                             marks={self.kids[0].pk: ("absent", ""), self.kids[1].pk: ("present", ""),
                                    self.kids[2].pk: ("present", "")})
        rows = rep.get(self.hm, "absence")["rows"]
        self.assertEqual([r[0] for r in rows], ["Ada T"])

    def test_results_and_subjects(self):
        self.results()
        self.assertEqual(rep.get(self.hm, "results")["rows"][0][1], 1)
        subj = rep.get(self.hm, "subjects")["rows"][0]
        self.assertEqual((subj[0], subj[1], subj[3]), ("Mathematics", 3, 67))

    def test_fees_and_debtors(self):
        fin.add_fee_item(membership=self.hm, term=self.term, name="Tuition", amount_kobo=5_000_000)
        fin.generate_invoices(membership=self.hm, term=self.term)
        from apps.finance.models import Invoice
        inv = Invoice.objects.get(student=self.kids[0])
        fin.record_payment(membership=self.hm, invoice=inv, amount_kobo=5_000_000, method="cash", reference="R")
        fees = rep.get(self.hm, "fees")["rows"][0]
        self.assertEqual((fees[2], fees[3], fees[5]), (150000.0, 50000.0, 33))
        debt = rep.get(self.hm, "debtors")["rows"]
        self.assertEqual(len(debt), 2)
        self.assertEqual(rep.get(self.hm, "collections")["rows"][0][2], 50000.0)

    def test_permissions(self):
        self.assertEqual(rep.allowed(self.tm), [])
        self.client.force_login(self.t)
        self.assertEqual(self.client.get(reverse("reports:home")).status_code, 403)
        acct = user("acct@a.ng")
        acc.accept_invitation(acct, acc.create_invitation(actor_membership=self.hm, email="acct@a.ng",
                                                          role=Role.objects.get(school=self.school, key="accountant")))
        am = Membership.objects.get(user=acct)
        self.assertIn("fees", rep.allowed(am))
        self.assertNotIn("absence", rep.allowed(am))
        self.client.force_login(acct)
        self.assertEqual(self.client.get(reverse("reports:home") + "?r=absence").status_code, 404)

    def test_page_and_csv_export_is_safe(self):
        stu.register_student(school=self.school, data={"first_name": "=HYPERLINK(\"x\")", "last_name": "Evil",
                                                       "gender": "male"})
        fin.add_fee_item(membership=self.hm, term=self.term, name="Tuition", amount_kobo=100_000)
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("reports:home") + "?r=students"), "Students by class")
        r = self.client.get(reverse("reports:export", args=["students"]))
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("JSS 1A", r.content.decode("utf-8-sig"))
        from apps.reports.views import _safe
        self.assertEqual(_safe('=HYPERLINK("x")'), "'=HYPERLINK(\"x\")")
        self.assertEqual(_safe("-5"), "-5")

    def test_starter_plan_has_no_reports(self):
        from apps.billing.models import Plan, SchoolSubscription
        sub = SchoolSubscription.objects.get(school=self.school)
        sub.plan, sub.status = Plan.objects.get(code="starter"), "active"
        sub.save()
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("reports:home")).status_code, 403)


class PdfTests(Base):
    def parent(self, child):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email="mum@a.ng")
        fam.link_guardian(student=child, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.hm, email="mum@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        u = user("mum@a.ng")
        acc.accept_invitation(u, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        return u

    def test_staff_and_class_pdf(self):
        self.results()
        self.client.force_login(self.head)
        r = self.client.get(reverse("results:report_card_pdf", args=[self.kids[0].pk]) + f"?term={self.term.pk}")
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        r = self.client.get(reverse("results:class_reports_pdf", args=[self.c1.pk]) + f"?term={self.term.pk}")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertGreater(r.content.count(b"/Type /Page\n") + r.content.count(b"/Type /Page "), 1)

    def test_parent_gets_own_child_pdf_and_notice_links_to_it(self):
        mum = self.parent(self.kids[0])
        self.results()
        n = Notification.objects.get(user=mum, category="results")
        self.assertIn("report-card.pdf", n.url)
        self.assertIn("Ada", n.title)
        self.client.force_login(mum)
        self.assertTrue(self.client.get(n.url).content.startswith(b"%PDF"))
        other = reverse("results:report_card_pdf", args=[self.kids[1].pk]) + f"?term={self.term.pk}"
        self.assertEqual(self.client.get(other).status_code, 404)
        GuardianRelationship.objects.filter(student=self.kids[0]).update(can_view_results=False)
        self.assertEqual(self.client.get(n.url).status_code, 404)

    def test_parent_sees_nothing_before_publication(self):
        mum = self.parent(self.kids[0])
        self.client.force_login(mum)
        url = reverse("results:report_card_pdf", args=[self.kids[0].pk]) + f"?term={self.term.pk}"
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_ai_report_tool(self):
        from apps.ai import tools
        out = tools.TOOLS["school_report"]["fn"](self.hm, report="students")
        self.assertEqual(out["rows"][0][3], 3)
        self.assertFalse(tools.allowed(self.tm, "school_report"))
