"""Timetable (clash rules) and lesson notes (vetting workflow), plus AI tools."""
import datetime

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.academics.models import ClassSubject
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.ai import services as ai, tools
from apps.ai.models import AIAction
from apps.notifications.models import Notification
from apps.planning import services as pl
from apps.planning.models import LessonNote, TimetableSlot

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
T = datetime.time


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        ac.create_year(school=self.school, name="Y", start_date=TODAY - datetime.timedelta(30),
                       end_date=TODAY + datetime.timedelta(300), make_current=True)
        self.t1, self.t2 = user("t1@a.ng", "Ada Eze"), user("t2@a.ng", "Bayo")
        self.t1m = acc.join_with_teacher_code(self.t1, self.school.teacher_join_code)
        self.t2m = acc.join_with_teacher_code(self.t2, self.school.teacher_join_code)
        self.a = ac.save_class(school=self.school, data={"name": "JSS 1A"})
        self.b = ac.save_class(school=self.school, data={"name": "JSS 1B"})
        self.maths = ac.create_subject(school=self.school, name="Mathematics")
        ac.assign_subject(school_class=self.a, subject=self.maths, teacher=self.t1)
        ac.assign_subject(school_class=self.b, subject=self.maths, teacher=self.t1)
        self.p1 = pl.add_period(membership=self.hm, name="Period 1", start_time=T(8), end_time=T(8, 40))
        self.brk = pl.add_period(membership=self.hm, name="Break", start_time=T(10), end_time=T(10, 30), is_break=True)
        self.cs_a = ClassSubject.objects.get(school_class=self.a)
        self.cs_b = ClassSubject.objects.get(school_class=self.b)


class TimetableTests(Base):
    def test_teacher_room_and_break_clashes(self):
        pl.set_slot(membership=self.hm, school_class=self.a, day=0, period=self.p1, class_subject=self.cs_a, room="Lab")
        with self.assertRaisesMessage(pl.PlanningError, "already teaches JSS 1A"):
            pl.set_slot(membership=self.hm, school_class=self.b, day=0, period=self.p1, class_subject=self.cs_b)
        with self.assertRaisesMessage(pl.PlanningError, "Lab is already used"):
            pl.set_slot(membership=self.hm, school_class=self.b, day=0, period=self.p1, label="Assembly", room="lab")
        pl.set_slot(membership=self.hm, school_class=self.b, day=1, period=self.p1, class_subject=self.cs_b)
        with self.assertRaises(pl.PlanningError):
            pl.set_slot(membership=self.hm, school_class=self.a, day=0, period=self.brk, label="x")
        with self.assertRaises(pl.PlanningError):
            pl.add_period(membership=self.hm, name="X", start_time=T(8, 20), end_time=T(9))
        pl.set_slot(membership=self.hm, school_class=self.a, day=0, period=self.p1)  # clear
        self.assertEqual(TimetableSlot.objects.count(), 1)

    def test_only_managers_edit_and_teacher_week(self):
        with self.assertRaises(pl.PlanningError):
            pl.set_slot(membership=self.t1m, school_class=self.a, day=0, period=self.p1, label="x")
        pl.set_slot(membership=self.hm, school_class=self.a, day=2, period=self.p1, class_subject=self.cs_a)
        self.assertEqual(len(pl.teacher_week(self.t1, self.school)[2]), 1)
        self.client.force_login(self.t1)
        self.assertContains(self.client.get(reverse("planning:timetable")), "Mathematics · JSS 1A")
        self.assertEqual(self.client.post(reverse("planning:timetable"), {"action": "period"}).status_code, 403)
        self.client.force_login(self.head)
        r = self.client.get(reverse("planning:timetable") + f"?class={self.a.pk}")
        self.assertContains(r, "Period 1")


class LessonNoteTests(Base):
    def data(self, **kw):
        return {"school_class": self.a, "subject": self.maths, "week_starting": TODAY, "topic": "Fractions",
                "objectives": "Add fractions", "content": "Step 1…", **kw}

    def test_workflow(self):
        n = pl.save_note(membership=self.t1m, data=self.data())
        self.assertEqual(n.week_starting.weekday(), 0)
        pl.submit(membership=self.t1m, note=n)
        self.assertTrue(Notification.objects.filter(user=self.head, title__contains="Lesson note to vet").exists())
        with self.assertRaises(pl.PlanningError):
            pl.save_note(membership=self.t1m, data=self.data(), instance=LessonNote.objects.get(pk=n.pk))
        with self.assertRaises(pl.PlanningError):
            pl.review(membership=self.t2m, note=n, approve=True)  # teachers can't vet
        with self.assertRaises(pl.PlanningError):
            pl.review(membership=self.hm, note=n, approve=False)  # comment required
        pl.review(membership=self.hm, note=n, approve=False, comment="Add evaluation questions")
        n.refresh_from_db()
        self.assertEqual(n.status, "returned")
        pl.save_note(membership=self.t1m, data=self.data(evaluation="Q1"), instance=n)
        pl.submit(membership=self.t1m, note=n)
        pl.review(membership=self.hm, note=n, approve=True)
        n.refresh_from_db()
        self.assertEqual(n.status, "approved")
        self.assertTrue(Notification.objects.filter(user=self.t1, title__contains="approved").exists())

    def test_only_own_subjects_and_privacy(self):
        with self.assertRaises(pl.PlanningError):
            pl.save_note(membership=self.t2m, data=self.data())
        n = pl.save_note(membership=self.t1m, data=self.data())
        self.client.force_login(self.t2)
        self.assertEqual(self.client.get(reverse("planning:note", args=[n.pk])).status_code, 404)
        self.client.force_login(self.t1)
        r = self.client.post(reverse("planning:note_new"), {
            "school_class": self.a.pk, "subject": self.maths.pk, "week_starting": TODAY.isoformat(),
            "topic": "Decimals", "objectives": "o", "content": "c", "submit_now": "1"})
        self.assertEqual(LessonNote.objects.get(topic="Decimals").status, "submitted")
        self.assertEqual(r.status_code, 302)

    def test_principal_role_can_vet(self):
        p = user("p@a.ng")
        acc.accept_invitation(p, acc.create_invitation(actor_membership=self.hm, email="p@a.ng",
                                                       role=Role.objects.get(school=self.school, key="principal")))
        self.assertTrue(Membership.objects.get(user=p).has_perm("lessonnotes.review"))


class AiPlanningTests(Base):
    def make(self, m, name, **args):
        out = tools.TOOLS[name]["fn"](m, **args)
        return AIAction.objects.create(school=m.school, conversation=ai.new_conversation(m), user=m.user, tool=name,
                                       args=out["args"], summary=out["summary"], steps=out["steps"])

    def test_ai_writes_lesson_note_and_reviewer_approves(self):
        a = self.make(self.t1m, "propose_lesson_note", class_name="JSS 1A", subject="maths", topic="Fractions",
                      objectives="Pupils should add fractions", content="Introduce halves…", submit=True)
        ai.confirm_action(membership=self.t1m, action_id=a.pk)
        n = LessonNote.objects.get()
        self.assertEqual((n.status, n.ai_assisted), ("submitted", True))
        self.assertEqual(tools.TOOLS["list_lesson_notes"]["fn"](self.hm, status="submitted")[0]["id"], n.pk)
        r = self.make(self.hm, "review_lesson_note", note_id=n.pk, decision="approve")
        ai.confirm_action(membership=self.hm, action_id=r.pk)
        n.refresh_from_db()
        self.assertEqual(n.status, "approved")

    def test_ai_cannot_write_for_subject_not_taught(self):
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["propose_lesson_note"]["fn"](self.t2m, class_name="JSS 1A", subject="Mathematics",
                                                     topic="x", objectives="y", content="z")

    def test_ai_timetable(self):
        a = self.make(self.hm, "set_timetable_slot", class_name="JSS 1A", day="tuesday", period="Period 1",
                      subject="Mathematics", room="Room 4")
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertEqual(TimetableSlot.objects.get().day, 1)
        week = tools.TOOLS["timetable"]["fn"](self.t1m)
        self.assertEqual(week["Tuesday"], ["08:00 Mathematics (JSS 1A)"])
        self.assertFalse(tools.allowed(self.t1m, "set_timetable_slot"))
