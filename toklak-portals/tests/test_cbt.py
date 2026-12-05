"""CBT: banks, tests, attempts (server timing, shuffling, no answer leaks), results feed, AI tools."""
import datetime
import json
from decimal import Decimal

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.ai import services as ai, tools
from apps.ai.models import AIAction
from apps.cbt import services as cbt
from apps.cbt.models import Attempt, Question, Test
from apps.results import services as rs
from apps.results.models import Score
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
NOW = timezone.now()
D = datetime.timedelta


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        today = timezone.localdate()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        self.year = ac.create_year(school=self.school, name="Y", start_date=today - D(30), end_date=today + D(300),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="First", order=1, start_date=today - D(30),
                                   end_date=today + D(60), make_current=True)
        self.t = user("t@a.ng", "Teacher")
        self.tm = acc.join_with_teacher_code(self.t, self.school.teacher_join_code)
        self.other = user("o@a.ng", "Other")
        self.om = acc.join_with_teacher_code(self.other, self.school.teacher_join_code)
        self.c = ac.save_class(school=self.school, data={"name": "JSS 1A"})
        self.c2 = ac.save_class(school=self.school, data={"name": "JSS 2A"})
        self.maths = ac.create_subject(school=self.school, name="Mathematics")
        ac.assign_subject(school_class=self.c, subject=self.maths, teacher=self.t)
        self.bank = cbt.create_bank(membership=self.tm, subject=self.maths, name="JSS1 Maths")
        for i in range(6):
            cbt.add_question(membership=self.tm, bank=self.bank, text=f"What is {i}+1?",
                             options=[str(i), str(i + 1), str(i + 2), "none"], correct=1, explanation="Add one.")
        self.kid = self.student("Ada", self.c, "ada@a.ng")
        self.kid2 = self.student("Bola", self.c2, "bola@a.ng")

    def student(self, name, cls, email):
        s = stu.register_student(school=self.school, data={"first_name": name, "last_name": "T", "gender": "female"})
        ac.enroll(student=s, school_class=cls, year=self.year)
        inv = acc.create_invitation(actor_membership=self.hm, email=email,
                                    role=Role.objects.get(school=self.school, key="student"), student=s)
        u = user(email, name)
        acc.accept_invitation(u, inv)
        s.refresh_from_db()
        return s

    def make_test(self, **kw):
        data = {"title": "Quiz", "kind": "ca", "bank": self.bank, "school_class": self.c, "number_of_questions": 4,
                "duration_minutes": 20, "opens_at": NOW - D(hours=1), "closes_at": NOW + D(days=1),
                "attempts_allowed": 1, "show_results": "immediately", "component": None, **kw}
        t = cbt.save_test(membership=self.tm, data=data)
        cbt.set_status(membership=self.tm, test=t, status=Test.PUBLISHED)
        return t


class BankTests(Base):
    def test_only_subject_teacher_manages(self):
        with self.assertRaises(cbt.CBTError):
            cbt.add_question(membership=self.om, bank=self.bank, text="x", options=["a", "b"], correct=0)
        with self.assertRaises(cbt.CBTError):
            cbt.add_question(membership=self.tm, bank=self.bank, text="x", options=["a"], correct=0)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("cbt:bank", args=[self.bank.pk])).status_code, 404)

    def test_csv_import(self):
        csv = ("question,A,B,C,D,answer,marks,topic,explanation\n"
               "Capital of Nigeria?,Lagos,Abuja,Kano,Ibadan,B,2,Civic,Since 1991\n"
               "Bad row,only one,,,,A,1,,\n")
        added, errors = cbt.import_questions(membership=self.tm, bank=self.bank,
                                             upload=SimpleUploadedFile("q.csv", csv.encode()))
        self.assertEqual((added, len(errors)), (1, 1))
        q = Question.objects.get(text="Capital of Nigeria?")
        self.assertEqual((q.correct, q.marks), (1, 2))

    def test_test_rules(self):
        with self.assertRaisesMessage(cbt.CBTError, "has 6 question"):
            self.make_test(number_of_questions=10)
        with self.assertRaises(cbt.CBTError):
            cbt.save_test(membership=self.tm, data={"title": "x", "kind": "ca", "bank": self.bank,
                                                    "school_class": self.c2, "number_of_questions": 2,
                                                    "duration_minutes": 5, "opens_at": NOW, "closes_at": NOW + D(1),
                                                    "attempts_allowed": 1, "show_results": "never"})


class AttemptTests(Base):
    def test_take_and_score_without_leaking_answers(self):
        t = self.make_test()
        self.client.force_login(self.kid.user)
        page = self.client.get(reverse("cbt:take", args=[t.pk]))
        self.assertEqual(page.status_code, 200)
        a = Attempt.objects.get()
        self.assertEqual(len(a.question_ids), 4)
        html = page.content.decode()
        self.assertNotIn("correct", html.lower().replace("corrections", ""))
        self.assertNotIn("Add one.", html)  # explanations hidden while taking
        # answer every question correctly by position
        for qid in a.question_ids:
            q = Question.objects.get(pk=qid)
            pos = a.option_orders[str(qid)].index(q.correct)
            r = self.client.post(reverse("cbt:answer", args=[a.pk]), json.dumps({"q": qid, "pos": pos, "focus_lost": 2}),
                                 content_type="application/json")
            self.assertTrue(r.json()["ok"])
        r = self.client.post(reverse("cbt:submit", args=[a.pk]))
        a.refresh_from_db()
        self.assertEqual((a.score, a.max_score, a.status, a.focus_lost), (4, 4, "submitted", 2))
        self.assertContains(self.client.get(reverse("cbt:result", args=[a.pk])), "4 / 4")
        # one attempt only
        self.client.get(reverse("cbt:take", args=[t.pk]))
        self.assertEqual(Attempt.objects.count(), 1)

    def test_deadline_enforced_by_server(self):
        t = self.make_test(duration_minutes=10)
        a = cbt.start(student=self.kid, test=t)
        Attempt.objects.filter(pk=a.pk).update(deadline=timezone.now() - D(seconds=1))
        a.refresh_from_db()
        with self.assertRaisesMessage(cbt.CBTError, "Time is up"):
            cbt.answer(attempt=a, question_id=a.question_ids[0], position=0)
        a.refresh_from_db()
        self.assertEqual((a.status, a.auto_submitted), ("submitted", True))

    def test_deadline_capped_by_closing_time(self):
        t = self.make_test(duration_minutes=120, closes_at=NOW + D(minutes=5))
        a = cbt.start(student=self.kid, test=t)
        self.assertLessEqual(a.deadline, t.closes_at)

    def test_wrong_class_draft_and_closed(self):
        t = self.make_test()
        with self.assertRaises(cbt.CBTError):
            cbt.start(student=self.kid2, test=t)
        t.status = Test.DRAFT
        t.save()
        with self.assertRaises(cbt.CBTError):
            cbt.start(student=self.kid, test=t)
        t.status, t.closes_at = Test.PUBLISHED, NOW - D(minutes=1)
        t.save()
        with self.assertRaises(cbt.CBTError):
            cbt.start(student=self.kid, test=t)

    def test_results_hidden_until_close(self):
        t = self.make_test(show_results="after_close")
        a = cbt.start(student=self.kid, test=t)
        cbt.submit(attempt=a)
        self.client.force_login(self.kid.user)
        r = self.client.get(reverse("cbt:result", args=[a.pk]))
        self.assertContains(r, "will be shown")
        self.assertNotContains(r, " / ")
        self.client.force_login(self.kid2.user)
        self.assertEqual(self.client.get(reverse("cbt:result", args=[a.pk])).status_code, 404)

    def test_send_to_results_scaled(self):
        comp = rs.add_component(term=self.term, name="1st CA", max_score=Decimal(20))
        t = self.make_test(component=comp)
        a = cbt.start(student=self.kid, test=t)
        for qid in a.question_ids[:3]:
            q = Question.objects.get(pk=qid)
            cbt.answer(attempt=a, question_id=qid, position=a.option_orders[str(qid)].index(q.correct))
        cbt.submit(attempt=a)
        self.assertEqual(cbt.send_to_results(membership=self.tm, test=t), 1)
        self.assertEqual(Score.objects.get(student=self.kid).value, Decimal("15.0"))
        self.assertEqual(cbt.item_analysis(t)[0]["correct_pct"], 0)

    def test_student_nav_and_home(self):
        self.make_test()
        self.client.force_login(self.kid.user)
        self.assertContains(self.client.get(reverse("dashboard:home")), "My CBT tests")
        self.assertContains(self.client.get(reverse("cbt:student_home")), "Start")


class AiCbtTests(Base):
    def test_assistant_paused_during_a_test(self):
        import os
        from unittest import mock
        t = self.make_test()
        sm = Membership.objects.get(user=self.kid.user)
        self.client.force_login(self.kid.user)
        self.assertNotContains(self.client.get(reverse("cbt:take", args=[t.pk])), 'id="ai-dock"')
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk"}), mock.patch("apps.ai.llm.chat") as chat:
            with self.assertRaisesMessage(ai.AIError, "paused"):
                ai.ask(membership=sm, conversation=ai.new_conversation(sm), text="what is 1+1")
        chat.assert_not_called()
        cbt.submit(attempt=Attempt.objects.get())
        self.assertContains(self.client.get(reverse("cbt:student_home")), 'id="ai-dock"')

    def act(self, m, name, **args):
        out = tools.TOOLS[name]["fn"](m, **args)
        a = AIAction.objects.create(school=m.school, conversation=ai.new_conversation(m), user=m.user, tool=name,
                                    args=out["args"], summary=out["summary"], steps=out["steps"])
        return ai.confirm_action(membership=m, action_id=a.pk)

    def test_ai_writes_questions_and_creates_test(self):
        qs = [{"text": f"Q{i}", "options": ["a", "b", "c", "d"], "correct": "C", "explanation": "e"} for i in range(3)]
        self.act(self.tm, "add_cbt_questions", bank="Fractions practice", subject="maths", questions=qs)
        b = self.bank.__class__.objects.get(name="Fractions practice")
        self.assertEqual(b.questions.filter(ai_generated=True, correct=2).count(), 3)
        opens = timezone.localtime(NOW - D(hours=1)).strftime("%Y-%m-%d %H:%M")
        closes = timezone.localtime(NOW + D(days=2)).strftime("%Y-%m-%d %H:%M")
        self.act(self.tm, "create_cbt_test", title="Fractions quiz", bank="Fractions practice", class_name="JSS 1A",
                 number_of_questions=3, duration_minutes=15, opens=opens, closes=closes, publish=True)
        t = Test.objects.get(title="Fractions quiz")
        self.assertEqual(t.status, "published")
        self.assertTrue(cbt.is_open(t))

    def test_ai_respects_subject(self):
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["add_cbt_questions"]["fn"](self.om, bank="JSS1 Maths",
                                                   questions=[{"text": "x", "options": ["a", "b"], "correct": "A"}])
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["add_cbt_questions"]["fn"](self.tm, bank="JSS1 Maths",
                                                   questions=[{"text": "x", "options": ["a", "b"], "correct": "E"}])

    def test_cbt_results_tool(self):
        t = self.make_test()
        cbt.submit(attempt=cbt.start(student=self.kid, test=t))
        out = tools.TOOLS["cbt_results"]["fn"](self.tm)
        self.assertEqual(out[0]["scores"][0]["student"], "Ada T")
        mine = tools.TOOLS["cbt_results"]["fn"](Membership.objects.get(user=self.kid.user))
        self.assertEqual(mine[0]["score"], "0/4")
