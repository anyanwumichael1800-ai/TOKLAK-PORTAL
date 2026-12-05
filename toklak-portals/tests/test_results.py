"""Sprint 4: grading, scores, approval workflow, report cards, promotion."""
import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.academics.models import Enrollment
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.core.models import AuditLog
from apps.familylink import services as fam
from apps.results import services as rs
from apps.results.models import ResultSheet, Score
from apps.students import services as stu
from apps.students.models import Student

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class R(TestCase):
    def setUp(self):
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.head_m = Membership.objects.get(user=self.head)
        self.t1 = user("t1@a.ng", "Maths Teacher")
        self.t1_m = acc.join_with_teacher_code(self.t1, self.school.teacher_join_code)
        self.t2 = user("t2@a.ng", "English Teacher")
        self.t2_m = acc.join_with_teacher_code(self.t2, self.school.teacher_join_code)
        self.year = ac.create_year(school=self.school, name="Y1", start_date=TODAY - D(90), end_date=TODAY + D(200),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="First Term", order=1, start_date=TODAY - D(60),
                                   end_date=TODAY + D(30), make_current=True)
        self.cls = ac.save_class(school=self.school, data={"name": "JSS 1A", "class_teacher": self.t2,
                                                           "level_order": 1})
        self.next_cls = ac.save_class(school=self.school, data={"name": "JSS 2A", "level_order": 2})
        self.maths = ac.create_subject(school=self.school, name="Mathematics")
        self.eng = ac.create_subject(school=self.school, name="English")
        ac.assign_subject(school_class=self.cls, subject=self.maths, teacher=self.t1)
        ac.assign_subject(school_class=self.cls, subject=self.eng, teacher=self.t2)
        self.scheme = rs.create_scheme(school=self.school, name="WAEC", bands=rs.WAEC_STYLE)
        self.ca = rs.add_component(term=self.term, name="CA", max_score=Decimal(40))
        self.exam = rs.add_component(term=self.term, name="Exam", max_score=Decimal(60))
        self.ada = self.student("Ada")
        self.bola = self.student("Bola")
        self.msheet = rs.get_sheet(school_class=self.cls, subject=self.maths, term=self.term)
        self.esheet = rs.get_sheet(school_class=self.cls, subject=self.eng, term=self.term)

    def student(self, first):
        s = stu.register_student(school=self.school, data={"first_name": first, "last_name": "T", "gender": "female"})
        ac.enroll(student=s, school_class=self.cls, year=self.year)
        return s

    def fill(self, sheet, membership, ada=(30, 50), bola=(20, 30)):
        rs.save_scores(membership=membership, sheet=sheet, entries={
            (self.ada.pk, self.ca.pk): ada[0], (self.ada.pk, self.exam.pk): ada[1],
            (self.bola.pk, self.ca.pk): bola[0], (self.bola.pk, self.exam.pk): bola[1]})

    def publish_all(self):
        self.fill(self.msheet, self.t1_m)
        self.fill(self.esheet, self.t2_m, ada=(35, 55), bola=(10, 20))
        for sh, m in ((self.msheet, self.t1_m), (self.esheet, self.t2_m)):
            rs.submit(membership=m, sheet=sh)
            rs.approve(membership=self.head_m, sheet=sh)
        rs.publish_class(membership=self.head_m, school_class=self.cls, term=self.term)


class GradingTests(R):
    def test_grade_lookup(self):
        g = self.scheme.grade_for
        self.assertEqual(g(Decimal(75)).grade, "A1")
        self.assertEqual(g(Decimal("74.9")).grade, "B2")
        self.assertEqual(g(Decimal(39)).grade, "F9")
        self.assertEqual(g(Decimal(0)).grade, "F9")

    def test_scheme_needs_zero_band_and_unique(self):
        with self.assertRaises(rs.ResultsError):
            rs.create_scheme(school=self.school, name="Bad", bands=[("A", 50, "")])
        with self.assertRaises(rs.ResultsError):
            rs.create_scheme(school=self.school, name="Dup", bands=[("A", 0, ""), ("A", 50, "")])

    def test_zero_band_cannot_be_removed(self):
        with self.assertRaises(rs.ResultsError):
            rs.remove_band(band=self.scheme.bands.get(min_score=0))

    def test_one_default_scheme(self):
        s2 = rs.create_scheme(school=self.school, name="AF", bands=rs.SIMPLE_AF)
        self.scheme.refresh_from_db()
        self.assertTrue(s2.is_default)
        self.assertFalse(self.scheme.is_default)

    def test_component_with_scores_cannot_be_removed(self):
        self.fill(self.msheet, self.t1_m)
        with self.assertRaises(rs.ResultsError):
            rs.remove_component(component=self.ca)

    def test_components_locked_after_submission(self):
        self.fill(self.msheet, self.t1_m)
        rs.submit(membership=self.t1_m, sheet=self.msheet)
        with self.assertRaises(rs.ResultsError):
            rs.add_component(term=self.term, name="Project", max_score=Decimal(10))


class ScoreEntryTests(R):
    def test_subject_teacher_enters_and_totals(self):
        self.fill(self.msheet, self.t1_m)
        t = rs.sheet_table(self.msheet)
        ada = next(r for r in t["rows"] if r["student"] == self.ada)
        self.assertEqual((ada["total"], ada["percent"], ada["grade"], ada["position"]), (80, Decimal("80.0"), "A1", 1))
        self.assertEqual(t["average"], Decimal("65.0"))

    def test_other_teacher_cannot_enter(self):
        with self.assertRaises(rs.ResultsError):
            self.fill(self.msheet, self.t2_m)

    def test_max_enforced_and_whole_save_rolled_back(self):
        with self.assertRaises(rs.ResultsError):
            rs.save_scores(membership=self.t1_m, sheet=self.msheet,
                           entries={(self.ada.pk, self.ca.pk): 30, (self.bola.pk, self.ca.pk): 41})
        self.assertFalse(Score.objects.exists())

    def test_non_numbers_and_negatives_rejected(self):
        for bad in ("abc", "-1"):
            with self.assertRaises(rs.ResultsError):
                rs.save_scores(membership=self.t1_m, sheet=self.msheet, entries={(self.ada.pk, self.ca.pk): bad})

    def test_cannot_score_student_not_in_class(self):
        outsider = stu.register_student(school=self.school, data={"first_name": "X", "last_name": "Y",
                                                                   "gender": "male"})
        with self.assertRaises(rs.ResultsError):
            rs.save_scores(membership=self.t1_m, sheet=self.msheet, entries={(outsider.pk, self.ca.pk): 10})

    def test_blank_removes_score(self):
        self.fill(self.msheet, self.t1_m)
        rs.save_scores(membership=self.t1_m, sheet=self.msheet, entries={(self.ada.pk, self.ca.pk): ""})
        self.assertFalse(Score.objects.filter(student=self.ada, component=self.ca).exists())

    def test_ties_share_position(self):
        self.fill(self.msheet, self.t1_m, ada=(30, 30), bola=(30, 30))
        positions = {r["student"].pk: r["position"] for r in rs.sheet_table(self.msheet)["rows"]}
        self.assertEqual(set(positions.values()), {1})

    def test_web_score_entry(self):
        self.client.force_login(self.t1)
        url = reverse("results:sheet", args=[self.cls.pk, self.maths.pk]) + f"?term={self.term.pk}"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"action": "save", f"sc_{self.ada.pk}_{self.ca.pk}": "33.5"})
        self.assertEqual(Score.objects.get(student=self.ada, component=self.ca).value, Decimal("33.5"))
        self.client.force_login(self.t2)
        self.client.post(url, {"action": "save", f"sc_{self.ada.pk}_{self.ca.pk}": "1"})
        self.assertEqual(Score.objects.get(student=self.ada, component=self.ca).value, Decimal("33.5"))


class WorkflowTests(R):
    def test_submit_requires_complete_scores(self):
        rs.save_scores(membership=self.t1_m, sheet=self.msheet, entries={(self.ada.pk, self.ca.pk): 10})
        with self.assertRaises(rs.ResultsError) as ctx:
            rs.submit(membership=self.t1_m, sheet=self.msheet)
        self.assertIn("missing", str(ctx.exception))

    def test_submitted_sheet_locked(self):
        self.fill(self.msheet, self.t1_m)
        rs.submit(membership=self.t1_m, sheet=self.msheet)
        with self.assertRaises(rs.ResultsError):
            self.fill(self.msheet, self.t1_m, ada=(40, 60))

    def test_teacher_cannot_approve(self):
        self.fill(self.msheet, self.t1_m)
        rs.submit(membership=self.t1_m, sheet=self.msheet)
        with self.assertRaises(rs.ResultsError):
            rs.approve(membership=self.t1_m, sheet=self.msheet)

    def test_return_needs_note_and_reopens_editing(self):
        self.fill(self.msheet, self.t1_m)
        rs.submit(membership=self.t1_m, sheet=self.msheet)
        with self.assertRaises(rs.ResultsError):
            rs.return_for_changes(membership=self.head_m, sheet=self.msheet, note=" ")
        rs.return_for_changes(membership=self.head_m, sheet=self.msheet, note="Check Bola's CA")
        self.fill(self.msheet, self.t1_m, bola=(25, 30))
        self.msheet.refresh_from_db()
        self.assertEqual(self.msheet.status, ResultSheet.RETURNED)

    def test_publish_only_approved_and_history(self):
        self.fill(self.msheet, self.t1_m)
        rs.submit(membership=self.t1_m, sheet=self.msheet)
        with self.assertRaises(rs.ResultsError):
            rs.publish_class(membership=self.head_m, school_class=self.cls, term=self.term)
        rs.approve(membership=self.head_m, sheet=self.msheet, note="Good")
        self.assertEqual(rs.publish_class(membership=self.head_m, school_class=self.cls, term=self.term), 1)
        self.msheet.refresh_from_db()
        self.assertEqual(self.msheet.status, ResultSheet.PUBLISHED)
        self.assertEqual(list(self.msheet.events.order_by("created_at").values_list("action", flat=True)),
                         ["submitted", "approved", "published"])
        self.assertTrue(AuditLog.objects.filter(action="results.published").exists())

    def test_reopen_published_hides_from_parents(self):
        self.publish_all()
        rs.return_for_changes(membership=self.head_m, sheet=self.msheet, note="Typo in Ada's exam")
        card = rs.report_card(self.ada, self.term, published_only=True)
        self.assertEqual([s["subject"].name for s in card["subjects"]], ["English"])
        self.assertEqual(self.msheet.events.first().action, "reopened")


class ReportCardTests(R):
    def test_report_card_figures(self):
        self.publish_all()
        card = rs.report_card(self.ada, self.term, published_only=True)
        self.assertEqual(len(card["subjects"]), 2)
        self.assertEqual(card["average"], Decimal("85.0"))  # (80 + 90) / 2
        self.assertEqual(card["overall"].grade, "A1")
        self.assertIsNone(card["position"])  # positions off by default
        self.scheme.show_positions = True
        self.scheme.save()
        card = rs.report_card(self.ada, self.term, published_only=True)
        self.assertEqual((card["position"], card["class_size"]), (1, 2))

    def test_unpublished_not_in_parent_view(self):
        self.fill(self.msheet, self.t1_m)
        self.assertEqual(rs.report_card(self.ada, self.term, published_only=True)["subjects"], [])
        self.assertEqual(len(rs.report_card(self.ada, self.term, published_only=False)["subjects"]), 2)

    def parent(self, can_view_results=True):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email="mum@a.ng")
        link = fam.link_guardian(student=self.ada, guardian=g, relationship="mother",
                                 can_view_results=can_view_results)
        inv = acc.create_invitation(actor_membership=self.head_m, email="mum@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        mum = user("mum@a.ng", "Mum")
        acc.accept_invitation(mum, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        return mum, link

    def test_parent_sees_published_report_card(self):
        mum, _ = self.parent()
        self.client.force_login(mum)
        self.assertContains(self.client.get(reverse("results:child")), "No results have been published")
        self.publish_all()
        resp = self.client.get(reverse("results:child"))
        self.assertContains(resp, "Mathematics")
        self.assertContains(resp, "85.0%")
        self.assertNotContains(resp, "Bola")

    def test_parent_without_results_flag_redirected(self):
        mum, _ = self.parent(can_view_results=False)
        self.publish_all()
        self.client.force_login(mum)
        self.assertRedirects(self.client.get(reverse("results:child")), reverse("familylink:portal"))

    def test_parent_cannot_open_staff_report_or_sheet(self):
        mum, _ = self.parent()
        self.client.force_login(mum)
        self.assertEqual(self.client.get(reverse("results:report_card", args=[self.ada.pk])).status_code, 403)
        url = reverse("results:sheet", args=[self.cls.pk, self.maths.pk])
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_student_sees_own_published_only(self):
        inv = acc.create_invitation(actor_membership=self.head_m, email="ada@k.ng",
                                    role=Role.objects.get(school=self.school, key="student"), student=self.ada)
        u = user("ada@k.ng")
        acc.accept_invitation(u, inv)
        self.publish_all()
        self.client.force_login(u)
        resp = self.client.get(reverse("results:mine"))
        self.assertContains(resp, "English")
        self.assertRedirects(self.client.get(reverse("results:home")), reverse("results:mine"))

    def test_class_teacher_can_comment_and_view(self):
        self.client.force_login(self.t2)  # class teacher of JSS 1A
        url = reverse("results:report_card", args=[self.ada.pk]) + f"?term={self.term.pk}"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"term": self.term.pk, "field": "class_teacher_comment", "text": "Hard-working."})
        self.assertEqual(self.ada.report_comments.get().class_teacher_comment, "Hard-working.")
        resp = self.client.post(url, {"term": self.term.pk, "field": "principal_comment", "text": "x"})
        self.assertEqual(resp.status_code, 403)

    def test_subject_teacher_not_class_teacher_cannot_view_report(self):
        self.client.force_login(self.t1)
        url = reverse("results:report_card", args=[self.ada.pk]) + f"?term={self.term.pk}"
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_cross_school_report_404(self):
        other = acc.provision_school(name="Beta", head_user=user("hb@b.ng"))
        z = stu.register_student(school=other, data={"first_name": "Z", "last_name": "Z", "gender": "male"})
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("results:report_card", args=[z.pk])
                                         + f"?term={self.term.pk}").status_code, 404)

    def test_pages_render(self):
        self.publish_all()
        self.client.force_login(self.head)
        q = f"?term={self.term.pk}"
        for url in (reverse("results:home"), reverse("results:setup"),
                    reverse("results:sheet", args=[self.cls.pk, self.maths.pk]) + q,
                    reverse("results:class_reports", args=[self.cls.pk]) + q,
                    reverse("results:report_card", args=[self.ada.pk]) + q, reverse("results:promotion"),
                    reverse("dashboard:home")):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class PromotionTests(R):
    def setUp(self):
        super().setUp()
        self.y2 = ac.create_year(school=self.school, name="Y2", start_date=TODAY + D(201), end_date=TODAY + D(560))
        self.ss3 = ac.save_class(school=self.school, data={"name": "SS 3", "level_order": 9})
        self.grad = self.student_in("Grad", self.ss3)

    def student_in(self, first, cls):
        s = stu.register_student(school=self.school, data={"first_name": first, "last_name": "T", "gender": "male"})
        ac.enroll(student=s, school_class=cls, year=self.year)
        return s

    def test_promote_repeat_graduate_and_rerun(self):
        mapping = {self.cls.pk: self.next_cls, self.ss3.pk: "graduate"}
        counts = rs.promote(membership=self.head_m, from_year=self.year, to_year=self.y2, mapping=mapping,
                            repeaters=[self.bola.pk])
        self.assertEqual(counts, {"promoted": 1, "repeated": 1, "graduated": 1, "skipped": 0})
        self.assertEqual(Enrollment.objects.get(student=self.ada, academic_year=self.y2).school_class, self.next_cls)
        self.assertEqual(Enrollment.objects.get(student=self.bola, academic_year=self.y2).school_class, self.cls)
        self.grad.refresh_from_db()
        self.assertEqual(self.grad.status, Student.GRADUATED)
        # This year's enrolment for Ada is untouched (history), and label stays until Y2 becomes current.
        self.assertTrue(Enrollment.objects.filter(student=self.ada, academic_year=self.year, status="active").exists())
        again = rs.promote(membership=self.head_m, from_year=self.year, to_year=self.y2, mapping=mapping)
        self.assertEqual(again["promoted"] + again["repeated"], 0)

    def test_switching_year_updates_class_labels(self):
        rs.promote(membership=self.head_m, from_year=self.year, to_year=self.y2,
                   mapping={self.cls.pk: self.next_cls})
        ac.set_current_year(year=self.y2)
        self.ada.refresh_from_db()
        self.assertEqual(self.ada.current_class, "JSS 2A")

    def test_teacher_cannot_promote(self):
        with self.assertRaises(rs.ResultsError):
            rs.promote(membership=self.t1_m, from_year=self.year, to_year=self.y2, mapping={})
        self.client.force_login(self.t1)
        self.assertEqual(self.client.get(reverse("results:promotion")).status_code, 403)

    def test_cannot_promote_backwards(self):
        with self.assertRaises(rs.ResultsError):
            rs.promote(membership=self.head_m, from_year=self.y2, to_year=self.year, mapping={})

    def test_web_promotion(self):
        self.client.force_login(self.head)
        self.client.post(reverse("results:promotion"), {"from": self.year.pk, "to": self.y2.pk,
                                                        f"to_{self.cls.pk}": str(self.next_cls.pk),
                                                        f"to_{self.ss3.pk}": "graduate"})
        self.assertEqual(Enrollment.objects.filter(academic_year=self.y2).count(), 2)
