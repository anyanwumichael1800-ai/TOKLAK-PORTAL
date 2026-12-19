"""Exam practice, homework and the early-warning list, on a full demo school."""
import io
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics.access import active_enrollment
from apps.academics.models import ClassSubject
from apps.accounts.models import Membership, User
from apps.attendance.models import AttendanceRecord
from apps.cbt import services as cbt
from apps.cbt.models import Question, QuestionBank, Test
from apps.earlywarning.models import FollowUp
from apps.familylink.access import own_student_record
from apps.growth import demo
from apps.growth.models import DemoLogin
from apps.homework.models import Homework, Submission
from apps.notifications.models import Notification
from apps.practice import services as practice
from apps.practice.models import OmegaExplanation, PracticeItem, PracticeSession


def png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, "PNG")
    return SimpleUploadedFile("work.png", buf.getvalue(), content_type="image/png")


class LearningBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        owner = User.objects.create_user(email="owner@toklak.ng", password="pw-Strong-12345", full_name="Owner",
                                         is_platform_admin=True)
        cls.school, _ = demo.create_demo_school(owner=owner)
        logins = {d.role_label: d.user for d in DemoLogin.objects.filter(school=cls.school).order_by("-sort")}
        cls.student_user = logins["Student"]
        cls.student = own_student_record(cls.student_user, cls.school)
        cls.parent = DemoLogin.objects.filter(school=cls.school, role_label="Parent").order_by("sort").first().user
        cls.cls = active_enrollment(cls.student).school_class
        cs = ClassSubject.objects.filter(school_class=cls.cls).select_related("subject", "teacher").first()
        cls.subject, cls.teacher = cs.subject, cs.teacher
        cls.tm = Membership.objects.get(user=cls.teacher, school=cls.school)
        other = (ClassSubject.objects.filter(school=cls.school).exclude(school_class=cls.cls)
                 .exclude(teacher=cls.teacher).select_related("school_class", "subject").first())
        cls.other_cs = other
        cls.classmate = (active_enrollment(cls.student).school_class.enrollments
                         .exclude(student=cls.student).first().student)

    def login(self, user):
        self.client.force_login(user)
        session = self.client.session
        from apps.tenants.middleware import SESSION_KEY
        session[SESSION_KEY] = self.school.pk
        session.save()


class PracticeTests(LearningBase):
    def make_bank(self, n=12):
        b = cbt.create_bank(membership=self.tm, subject=self.subject, name="WAEC practice")
        for i in range(n):
            cbt.add_question(membership=self.tm, bank=b, text=f"Question {i}?", options=["w", "x", "y", "z"],
                             correct=i % 4, topic="Algebra" if i % 2 else "Geometry",
                             explanation="Because of a rule.")
        return b

    def test_open_bank_and_full_practice_flow(self):
        b = self.make_bank()
        self.login(self.teacher)
        self.client.post(reverse("practice:bank_settings", args=[b.pk]), {"open": "1", "exam": "waec"})
        b.refresh_from_db()
        self.assertTrue(b.practice_open)

        self.login(self.student_user)
        page = self.client.get(reverse("practice:home"))
        self.assertContains(page, "WAEC (SSCE)")
        r = self.client.post(reverse("practice:start"), {"bank": b.pk, "count": "10", "minutes": "0"})
        s = PracticeSession.objects.get(student=self.student)
        self.assertRedirects(r, reverse("practice:take", args=[s.pk]))
        take = self.client.get(reverse("practice:take", args=[s.pk]))
        self.assertNotContains(take, "Because of a rule")  # no answers or explanations before finishing
        self.assertEqual(len(s.question_ids), 10)

        # answer every question correctly by mapping original → shuffled position
        post = {}
        for qid in s.question_ids:
            q = Question.objects.get(pk=qid)
            post[f"q{qid}"] = s.option_orders[str(qid)].index(q.correct)
        self.client.post(reverse("practice:take", args=[s.pk]), post)
        s.refresh_from_db()
        self.assertEqual(s.score, s.max_score)
        self.assertEqual(PracticeItem.objects.filter(session=s).count(), 10)
        res = self.client.get(reverse("practice:result", args=[s.pk]))
        self.assertContains(res, "Because of a rule")

        # a classmate can't see it; the parent can; the class teacher can
        self.login(self.parent)
        self.assertEqual(self.client.get(reverse("practice:result", args=[s.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse("practice:home")), "exam practice")
        self.login(self.teacher)
        self.assertContains(self.client.get(reverse("practice:home") + f"?class={self.cls.pk}"),
                            self.student.full_name)
        outsider = User.objects.create_user(email="x@example.com", password="pw-Strong-12345", full_name="X")
        self.client.force_login(outsider)
        self.assertNotEqual(self.client.get(reverse("practice:result", args=[s.pk])).status_code, 200)

    def test_bank_used_in_live_exam_cannot_open(self):
        b = self.make_bank()
        now = timezone.now()
        Test.objects.create(school=self.school, title="Exam", kind=Test.EXAM, bank=b, school_class=self.cls,
                            number_of_questions=5, opens_at=now, closes_at=now + timedelta(hours=1),
                            status=Test.PUBLISHED)
        with self.assertRaises(practice.PracticeError):
            practice.set_practice(membership=self.tm, bank=b, open_=True, exam="")
        # and a bank opened earlier disappears from practice while the exam is live
        QuestionBank.objects.filter(pk=b.pk).update(practice_open=True)
        self.assertFalse(practice.banks_for(self.school).filter(pk=b.pk).exists())

    def test_weak_topics_and_omega_explanation_cached(self):
        b = self.make_bank()
        practice.set_practice(membership=self.tm, bank=b, open_=True, exam="neco")
        s = practice.start(student=self.student, bank=b, count=10)
        # answer Algebra wrong, Geometry right
        pos = {}
        for qid in s.question_ids:
            q = Question.objects.get(pk=qid)
            target = q.correct if q.topic == "Geometry" else (q.correct + 1) % 4
            pos[str(qid)] = s.option_orders[str(qid)].index(target)
        practice.finish(session=s, positions=pos)
        weak = practice.weakness(self.student)
        self.assertEqual(weak[0]["topic"], "Algebra")
        self.assertEqual(weak[0]["rate"], 0)

        self.login(self.student_user)
        wrong = next(qid for qid in s.question_ids if Question.objects.get(pk=qid).topic == "Algebra")
        reply = {"message": {"content": "Here is why."}, "usage": {"prompt_tokens": 9, "completion_tokens": 5},
                 "model": "m"}
        with mock.patch("apps.ai.llm.enabled", return_value=True), \
                mock.patch("apps.ai.llm.chat", return_value=reply) as chat:
            self.client.post(reverse("practice:explain", args=[s.pk, wrong]))
            self.client.post(reverse("practice:explain", args=[s.pk, wrong]))
        self.assertEqual(chat.call_count, 1)
        self.assertEqual(OmegaExplanation.objects.get(question_id=wrong).text, "Here is why.")
        self.assertContains(self.client.get(reverse("practice:result", args=[s.pk])), "Here is why.")

        # weak-topic practice uses only Algebra questions
        s2 = practice.start(student=self.student, bank=b, weak=True, count=10)
        self.assertTrue(all(Question.objects.get(pk=q).topic == "Algebra" for q in s2.question_ids))

    def test_cannot_explain_before_finishing(self):
        b = self.make_bank()
        practice.set_practice(membership=self.tm, bank=b, open_=True, exam="")
        s = practice.start(student=self.student, bank=b, count=10)
        with self.assertRaises(practice.PracticeError):
            practice.explain(membership=self.tm, session=s, question_id=s.question_ids[0])


class HomeworkTests(LearningBase):
    def set_hw(self, **kw):
        self.login(self.teacher)
        due = (timezone.localtime() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        data = {"school_class": self.cls.pk, "subject": self.subject.pk, "title": "Exercise 4", "due_at": due,
                "max_score": "10", "allow_late": "1", "instructions": "Do 1-10", "tell_parents": "1"}
        data.update(kw)
        self.client.post(reverse("homework:home"), data)
        return Homework.objects.filter(title=data["title"]).first()

    def test_set_submit_mark_flow(self):
        hw = self.set_hw()
        self.assertIsNotNone(hw)
        self.assertTrue(Notification.objects.filter(user=self.student_user, title__contains="Exercise 4").exists())
        self.assertTrue(Notification.objects.filter(user=self.parent, title__contains="Exercise 4").exists())

        self.login(self.student_user)
        self.assertContains(self.client.get(reverse("homework:home")), "Exercise 4")
        self.client.post(reverse("homework:student_detail", args=[hw.pk]), {"text": "My answers", "file": png()})
        sub = Submission.objects.get(homework=hw, student=self.student)
        self.assertFalse(sub.is_late)
        self.assertEqual(self.client.get(reverse("file", args=[sub.file_id])).status_code, 200)

        self.login(self.teacher)
        page = self.client.get(reverse("homework:detail", args=[hw.pk]))
        self.assertContains(page, "My answers")
        self.assertEqual(self.client.get(reverse("file", args=[sub.file_id])).status_code, 200)
        self.client.post(reverse("homework:detail", args=[hw.pk]), {"action": "mark", "submission": sub.pk,
                                                                     "score": "8", "feedback": "Good work"})
        sub.refresh_from_db()
        self.assertEqual(sub.score, 8)
        self.assertTrue(Notification.objects.filter(user=self.student_user, title__contains="marked").exists())

        self.login(self.parent)
        self.assertContains(self.client.get(reverse("homework:home")), "Good work")
        self.assertEqual(self.client.get(reverse("file", args=[sub.file_id])).status_code, 200)

        # a teacher of another class can't open it, nor the file
        self.login(self.other_cs.teacher)
        self.assertEqual(self.client.get(reverse("homework:detail", args=[hw.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("file", args=[sub.file_id])).status_code, 404)

        # marked work can't be changed by the student
        self.login(self.student_user)
        self.client.post(reverse("homework:student_detail", args=[hw.pk]), {"text": "changed"})
        sub.refresh_from_db()
        self.assertEqual(sub.text, "My answers")

    def test_only_for_subjects_you_teach(self):
        self.login(self.teacher)
        due = (timezone.localtime() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        self.client.post(reverse("homework:home"), {"school_class": self.other_cs.school_class.pk,
                                                    "subject": self.other_cs.subject.pk, "title": "Sneaky",
                                                    "due_at": due})
        self.assertFalse(Homework.objects.filter(title="Sneaky").exists())

    def test_late_and_remind(self):
        hw = self.set_hw(title="Late one")
        Homework.objects.filter(pk=hw.pk).update(due_at=timezone.now() - timedelta(hours=1))
        self.login(self.student_user)
        self.client.post(reverse("homework:student_detail", args=[hw.pk]), {"text": "sorry"})
        self.assertTrue(Submission.objects.get(homework=hw).is_late)
        self.login(self.teacher)
        self.client.post(reverse("homework:detail", args=[hw.pk]), {"action": "remind"})
        self.assertTrue(Notification.objects.filter(title__startswith="Reminder", user=self.classmate.user)
                        .exists() if self.classmate.user_id else True)
        self.assertFalse(Notification.objects.filter(title__startswith="Reminder", user=self.student_user).exists())


class EarlyWarningTests(LearningBase):
    def test_flags_poor_attendance_and_follow_up(self):
        AttendanceRecord.objects.filter(student=self.student).update(status=AttendanceRecord.ABSENT)
        self.login(self.teacher)
        page = self.client.get(reverse("earlywarning:home"))
        self.assertContains(page, self.student.full_name)
        self.assertContains(page, "Attendance 0% this term")
        self.client.post(reverse("earlywarning:followup", args=[self.student.pk]),
                         {"note": "Called the mother", "ask_parents": "1"})
        self.assertTrue(FollowUp.objects.filter(student=self.student, parents_asked=True).exists())
        self.assertTrue(Notification.objects.filter(user=self.parent, title__startswith="Please contact").exists())
        self.assertContains(self.client.get(reverse("earlywarning:home")), "Called the mother")

    def test_teacher_sees_only_own_classes_and_parents_none(self):
        other_student = (self.other_cs.school_class.enrollments.first().student)
        AttendanceRecord.objects.filter(student=other_student).update(status=AttendanceRecord.ABSENT)
        from apps.academics.access import teacher_class_ids
        self.login(self.teacher)
        page = self.client.get(reverse("earlywarning:home"))
        if self.other_cs.school_class_id not in teacher_class_ids(self.teacher, self.school):
            self.assertNotContains(page, other_student.full_name)
            self.assertEqual(self.client.post(reverse("earlywarning:followup", args=[other_student.pk]),
                                              {"note": "x"}).status_code, 403)
        self.login(self.parent)
        self.assertEqual(self.client.get(reverse("earlywarning:home")).status_code, 403)


class EveryRoleLoadsTests(LearningBase):
    def test_new_pages_never_crash_for_any_role(self):
        urls = [reverse("dashboard:home"), reverse("homework:home"), reverse("practice:home"),
                reverse("earlywarning:home"), reverse("whatsapp:parent"), reverse("familylink:portal")]
        for d in DemoLogin.objects.filter(school=self.school):
            self.login(d.user)
            for url in urls:
                code = self.client.get(url).status_code
                self.assertIn(code, (200, 302, 403), f"{d.role_label} → {url} gave {code}")
