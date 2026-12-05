"""Phase C (sprint 3): academic structure, enrolment, teacher scoping, attendance."""
import datetime

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.academics.access import visible_students
from apps.academics.models import Enrollment, SchoolClass, Term
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.attendance import services as att
from apps.attendance.models import AttendanceRecord
from apps.core.models import AuditLog
from apps.familylink import services as fam
from apps.students import services as stu
from apps.students.models import Application, Student

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class C(TestCase):
    def setUp(self):
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.head_m = Membership.objects.get(user=self.head)
        self.t1 = user("t1@a.ng", "Teacher One")
        self.t1_m = acc.join_with_teacher_code(self.t1, self.school.teacher_join_code)
        self.t2 = user("t2@a.ng", "Teacher Two")
        self.t2_m = acc.join_with_teacher_code(self.t2, self.school.teacher_join_code)
        self.year = ac.create_year(school=self.school, name="Y1", start_date=TODAY - D(90), end_date=TODAY + D(200),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="First Term", order=1, start_date=TODAY - D(60),
                                   end_date=TODAY + D(30), make_current=True)
        self.c1 = ac.save_class(school=self.school, data={"name": "JSS 1A", "class_teacher": self.t1})
        self.c2 = ac.save_class(school=self.school, data={"name": "JSS 1B", "class_teacher": self.t2})
        self.math = ac.create_subject(school=self.school, name="Mathematics")
        self.ada = self.student("Ada", self.c1)
        self.bola = self.student("Bola", self.c1)
        self.chi = self.student("Chi", self.c2)

    def student(self, first, cls=None, school=None):
        s = stu.register_student(school=school or self.school,
                                 data={"first_name": first, "last_name": "Test", "gender": "female"})
        if cls is not None:
            ac.enroll(student=s, school_class=cls, year=self.year)
        return s


class SetupTests(C):
    def test_one_current_year_and_term(self):
        y2 = ac.create_year(school=self.school, name="Y2", start_date=TODAY + D(201), end_date=TODAY + D(500))
        ac.set_current_year(year=y2)
        self.year.refresh_from_db()
        self.assertFalse(self.year.is_current)
        # current term of old year is cleared when the year changes
        self.assertFalse(Term.objects.filter(school=self.school, is_current=True).exists())

    def test_overlapping_years_rejected(self):
        with self.assertRaises(ac.AcademicsError):
            ac.create_year(school=self.school, name="Clash", start_date=TODAY, end_date=TODAY + D(10))

    def test_term_must_fit_year_and_not_overlap(self):
        with self.assertRaises(ac.AcademicsError):
            ac.create_term(year=self.year, name="Outside", order=2, start_date=TODAY + D(100), end_date=TODAY + D(300))
        with self.assertRaises(ac.AcademicsError):
            ac.create_term(year=self.year, name="Overlap", order=2, start_date=TODAY, end_date=TODAY + D(40))

    def test_semesters_are_fine(self):
        t = ac.create_term(year=self.year, name="Semester 2", order=2, start_date=TODAY + D(31),
                           end_date=TODAY + D(150))
        self.assertEqual(t.name, "Semester 2")

    def test_class_teacher_must_be_member(self):
        outsider = user("x@x.ng")
        with self.assertRaises(ac.AcademicsError):
            ac.save_class(school=self.school, data={"name": "SS 1", "class_teacher": outsider})

    def test_duplicate_class_name_case_insensitive(self):
        with self.assertRaises(ac.AcademicsError):
            ac.save_class(school=self.school, data={"name": "jss 1a"})

    def test_teacher_cannot_open_setup(self):
        self.client.force_login(self.t1)
        self.assertEqual(self.client.get(reverse("academics:setup")).status_code, 403)
        self.assertEqual(self.client.get(reverse("academics:class_create")).status_code, 403)


class EnrolmentTests(C):
    def test_class_change_keeps_history(self):
        ac.enroll(student=self.ada, school_class=self.c2, year=self.year, reason="Moved arm")
        rows = list(Enrollment.objects.filter(student=self.ada).order_by("created_at"))
        self.assertEqual([r.status for r in rows], ["ended", "active"])
        self.assertEqual(rows[0].end_reason, "Moved arm")
        self.ada.refresh_from_db()
        self.assertEqual(self.ada.current_class, "JSS 1B")
        self.assertTrue(AuditLog.objects.filter(action="student.class_changed").exists())

    def test_one_active_enrollment_per_year_enforced_by_db(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Enrollment.objects.create(school=self.school, student=self.ada, school_class=self.c2,
                                      academic_year=self.year, started_on=TODAY)

    def test_withdrawing_student_ends_enrollment(self):
        stu.set_status(student=self.ada, status=Student.WITHDRAWN)
        self.assertFalse(Enrollment.objects.filter(student=self.ada, status="active").exists())
        with self.assertRaises(ac.AcademicsError):
            ac.enroll(student=self.ada, school_class=self.c1, year=self.year)

    def test_cross_school_enrol_rejected(self):
        other = acc.provision_school(name="Beta", head_user=user("hb@b.ng"))
        z = self.student("Zed", school=other)
        with self.assertRaises(ac.AcademicsError):
            ac.enroll(student=z, school_class=self.c1, year=self.year)

    def test_convert_labels(self):
        s = stu.register_student(school=self.school, data={"first_name": "Lab", "last_name": "El", "gender": "male",
                                                           "current_class": "Primary 4"})
        created, enrolled = ac.enroll_from_labels(school=self.school, year=self.year)
        self.assertEqual((created, enrolled), (1, 1))
        self.assertEqual(Enrollment.objects.get(student=s, status="active").school_class.name, "Primary 4")
        self.assertEqual(ac.enroll_from_labels(school=self.school, year=self.year), (0, 0))  # idempotent

    def test_register_web_with_class_enrols(self):
        self.client.force_login(self.head)
        self.client.post(reverse("students:create"), {"first_name": "New", "last_name": "Kid", "gender": "male",
                                                      "school_class": self.c2.pk})
        s = Student.objects.get(first_name="New")
        self.assertEqual(Enrollment.objects.get(student=s, status="active").school_class, self.c2)

    def test_admission_enrols_when_class_exists(self):
        app = Application.objects.create(school=self.school, first_name="Kemi", last_name="B", gender="female",
                                         class_applied_for="jss 1b", guardian_name="P", guardian_phone="0801")
        s, _, _ = stu.accept_application(application=app)
        self.assertEqual(Enrollment.objects.get(student=s, status="active").school_class, self.c2)

    def test_change_class_web_requires_permission(self):
        self.client.force_login(self.t1)
        resp = self.client.post(reverse("students:change_class", args=[self.ada.pk]), {"school_class": self.c2.pk})
        self.assertEqual(resp.status_code, 403)
        self.client.force_login(self.head)
        self.client.post(reverse("students:change_class", args=[self.ada.pk]), {"school_class": self.c2.pk})
        self.assertEqual(Enrollment.objects.get(student=self.ada, status="active").school_class, self.c2)


class TeacherScopeTests(C):
    def test_teacher_sees_only_own_class(self):
        self.assertEqual(set(visible_students(self.t1_m)), {self.ada, self.bola})
        self.assertEqual(set(visible_students(self.t2_m)), {self.chi})
        self.assertEqual(visible_students(self.head_m).count(), 3)

    def test_subject_teacher_sees_that_class(self):
        ac.assign_subject(school_class=self.c2, subject=self.math, teacher=self.t1)
        self.assertEqual(set(visible_students(self.t1_m)), {self.ada, self.bola, self.chi})

    def test_teacher_web_directory_and_detail(self):
        self.client.force_login(self.t1)
        resp = self.client.get(reverse("students:list"))
        self.assertContains(resp, "Ada Test")
        self.assertNotContains(resp, "Chi Test")
        self.assertEqual(self.client.get(reverse("students:detail", args=[self.chi.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("students:detail", args=[self.ada.pk])).status_code, 200)

    def test_moving_student_moves_visibility(self):
        ac.enroll(student=self.ada, school_class=self.c2, year=self.year)
        self.assertNotIn(self.ada, visible_students(self.t1_m))
        self.assertIn(self.ada, visible_students(self.t2_m))

    def test_teacher_cannot_open_other_class(self):
        self.client.force_login(self.t1)
        self.assertEqual(self.client.get(reverse("academics:class", args=[self.c1.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("academics:class", args=[self.c2.pk])).status_code, 404)

    def test_principal_sees_all(self):
        p = user("p@a.ng")
        pm = acc.join_with_teacher_code(p, self.school.teacher_join_code)
        acc.change_role(actor_membership=self.head_m, target_membership=pm,
                        new_role=Role.objects.get(school=self.school, key="principal"))
        pm.refresh_from_db()
        self.assertEqual(visible_students(pm).count(), 3)


class AttendanceTests(C):
    def marks(self, **kw):
        return {self.ada.pk: (kw.get("ada", "present"), ""), self.bola.pk: (kw.get("bola", "absent"), "Sick")}

    def test_class_teacher_saves_register(self):
        saved, changed = att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY, marks=self.marks())
        self.assertEqual((saved, changed), (2, 0))
        r = AttendanceRecord.objects.get(student=self.bola, date=TODAY)
        self.assertEqual((r.status, r.note, r.term), ("absent", "Sick", self.term))
        self.assertTrue(AuditLog.objects.filter(action="attendance.register_saved").exists())

    def test_resave_updates_not_duplicates(self):
        att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY, marks=self.marks())
        _, changed = att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY,
                                       marks=self.marks(bola="excused"))
        self.assertEqual(changed, 1)
        self.assertEqual(AttendanceRecord.objects.filter(date=TODAY).count(), 2)

    def test_other_teacher_cannot_take_register(self):
        with self.assertRaises(att.AttendanceError):
            att.save_register(membership=self.t2_m, school_class=self.c1, day=TODAY, marks=self.marks())

    def test_student_not_on_roster_rejected(self):
        with self.assertRaises(att.AttendanceError):
            att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY,
                              marks={**self.marks(), self.chi.pk: ("present", "")})

    def test_future_and_out_of_year_dates_rejected(self):
        with self.assertRaises(att.AttendanceError):
            att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY + D(1), marks=self.marks())
        with self.assertRaises(att.AttendanceError):
            att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY - D(200), marks=self.marks())

    def test_bad_status_rejected(self):
        with self.assertRaises(att.AttendanceError):
            att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY,
                              marks={self.ada.pk: ("asleep", ""), self.bola.pk: ("present", "")})

    def test_head_can_take_any_register(self):
        att.save_register(membership=self.head_m, school_class=self.c2, day=TODAY,
                          marks={self.chi.pk: ("late", "Traffic")})
        self.assertEqual(AttendanceRecord.objects.get(student=self.chi).status, "late")

    def test_summary_rate(self):
        for i, st in enumerate(["present", "late", "absent", "present"]):
            att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY - D(i),
                              marks={self.ada.pk: (st, ""), self.bola.pk: ("present", "")})
        s = att.student_summary(self.ada, self.term)
        self.assertEqual((s["total"], s["present"], s["late"], s["absent"], s["rate"]), (4, 2, 1, 1, 75))

    def test_web_register_requires_every_student(self):
        self.client.force_login(self.t1)
        url = reverse("attendance:register", args=[self.c1.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"date": TODAY.isoformat(), f"s{self.ada.pk}": "present"})
        self.assertFalse(AttendanceRecord.objects.exists())
        self.client.post(url, {"date": TODAY.isoformat(), f"s{self.ada.pk}": "present", f"s{self.bola.pk}": "late"})
        self.assertEqual(AttendanceRecord.objects.count(), 2)

    def test_web_register_forbidden_for_other_teacher_and_parent(self):
        self.client.force_login(self.t2)
        self.assertEqual(self.client.get(reverse("attendance:register", args=[self.c1.pk])).status_code, 403)

    def test_attendance_home_lists_only_my_classes(self):
        self.client.force_login(self.t1)
        resp = self.client.get(reverse("attendance:home"))
        self.assertContains(resp, "JSS 1A")
        self.assertNotContains(resp, "JSS 1B")

    def test_parent_sees_attendance_only_when_allowed(self):
        att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY,
                          marks={self.ada.pk: ("absent", "Malaria"), self.bola.pk: ("present", "")})
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email="mum@a.ng")
        link = fam.link_guardian(student=self.ada, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.head_m, email="mum@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        mum = user("mum@a.ng", "Mum")
        acc.accept_invitation(mum, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        self.client.force_login(mum)
        self.assertContains(self.client.get(reverse("familylink:portal")), "Malaria")
        fam.update_link(link=link, data={"can_view_attendance": False})
        resp = self.client.get(reverse("familylink:portal"))
        self.assertNotContains(resp, "Malaria")
        self.assertContains(resp, "hasn't shared attendance")
        # Parent's attendance nav entry routes to the portal, never to registers.
        self.assertRedirects(self.client.get(reverse("attendance:home")), reverse("familylink:portal"))
        self.assertEqual(self.client.get(reverse("attendance:register", args=[self.c1.pk])).status_code, 403)

    def test_student_sees_own_attendance(self):
        att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY, marks=self.marks())
        inv = acc.create_invitation(actor_membership=self.head_m, email="ada@kid.ng",
                                    role=Role.objects.get(school=self.school, key="student"), student=self.ada)
        u = user("ada@kid.ng")
        acc.accept_invitation(u, inv)
        self.client.force_login(u)
        self.assertRedirects(self.client.get(reverse("attendance:home")), reverse("attendance:mine"))
        self.assertContains(self.client.get(reverse("attendance:mine")), "100%")

    def test_class_report(self):
        att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY, marks=self.marks())
        self.client.force_login(self.t1)
        resp = self.client.get(reverse("attendance:class_report", args=[self.c1.pk]))
        self.assertContains(resp, "Ada Test")
        self.assertEqual(self.client.get(reverse("attendance:class_report", args=[self.c2.pk])).status_code, 403)


class PagesRenderTests(C):
    def test_staff_pages_render(self):
        att.save_register(membership=self.head_m, school_class=self.c1, day=TODAY,
                          marks={self.ada.pk: ("present", ""), self.bola.pk: ("present", "")})
        self.client.force_login(self.head)
        for url in (reverse("academics:home"), reverse("academics:setup"), reverse("academics:subjects"),
                    reverse("academics:class_create"), reverse("academics:class", args=[self.c1.pk]),
                    reverse("attendance:home"), reverse("attendance:register", args=[self.c1.pk]),
                    reverse("attendance:class_report", args=[self.c1.pk]),
                    reverse("students:detail", args=[self.ada.pk]), reverse("students:create")):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_cross_school_class_404(self):
        other = acc.provision_school(name="Beta", head_user=user("hb@b.ng"))
        oc = SchoolClass.objects.create(school=other, name="X")
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("academics:class", args=[oc.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("attendance:register", args=[oc.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("academics:class_enroll", args=[oc.pk])).status_code, 404)
