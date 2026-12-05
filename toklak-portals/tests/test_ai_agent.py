"""The screen-driving assistant: actions across the app, memory tools, JSON API, dock."""
import datetime
import json
import os
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Invitation, Membership, Role, User
from apps.ai import services as ai, tools
from apps.ai.models import AIAction
from apps.attendance.models import AttendanceRecord
from apps.connect.models import Message
from apps.familylink import services as fam
from apps.finance import services as fin
from apps.finance.models import Invoice, Payment
from apps.ops import models as O
from apps.store import services as store
from apps.students import services as stu
from apps.students.models import Student

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta
OPENAI = {"OPENAI_API_KEY": "sk-test"}


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


def call(name, args):
    return {"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]},
        "usage": {}, "model": "m"}


def answer(text):
    return {"message": {"role": "assistant", "content": text}, "usage": {}, "model": "m"}


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Michael Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        self.year = ac.create_year(school=self.school, name="Y", start_date=TODAY - D(30), end_date=TODAY + D(300),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="First", order=1, start_date=TODAY - D(30),
                                   end_date=TODAY + D(60), make_current=True)
        self.ada_t = user("ada@a.ng", "Ada Eze")
        self.ada_tm = acc.join_with_teacher_code(self.ada_t, self.school.teacher_join_code)
        self.c1 = ac.save_class(school=self.school, data={"name": "JSS 1A", "class_teacher": self.ada_t})
        self.chidi = self.kid("Chidi", "Okafor", "A1")
        self.tobi = self.kid("Tobi", "Bello", "A2")

    def kid(self, f, l, adm):
        s = stu.register_student(school=self.school, data={"first_name": f, "last_name": l, "gender": "male"},
                                 admission_number=adm)
        ac.enroll(student=s, school_class=self.c1, year=self.year)
        return s

    def propose(self, m, name, **args):
        out = tools.TOOLS[name]["fn"](m, **args)
        conv = ai.new_conversation(m)
        return AIAction.objects.create(school=m.school, conversation=conv, user=m.user, tool=name, args=out["args"],
                                       summary=out["summary"], steps=out["steps"])


class ActionTests(Base):
    def test_send_message_to_teacher(self):
        a = self.propose(self.hm, "send_message", person="Ada", body="Please see me after assembly.")
        self.assertIn("Ada Eze", a.summary)
        self.assertEqual(a.steps[0]["op"], "go")
        self.assertFalse(Message.objects.exists())
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertEqual(Message.objects.get().body, "Please see me after assembly.")

    def test_ambiguous_and_unknown_names(self):
        user_b = user("ada2@a.ng", "Ada Nwosu")
        acc.join_with_teacher_code(user_b, self.school.teacher_join_code)
        with self.assertRaisesMessage(tools.ToolError, "Several"):
            tools.TOOLS["send_message"]["fn"](self.hm, person="Ada", body="x")
        with self.assertRaisesMessage(tools.ToolError, "No person"):
            tools.TOOLS["send_message"]["fn"](self.hm, person="Nobody Here", body="x")

    def test_attendance_by_class_teacher_only(self):
        a = self.propose(self.ada_tm, "take_attendance", class_name="JSS 1A", absent=["Chidi"])
        self.assertIn("1 present, 1 absent", a.summary)
        ai.confirm_action(membership=self.ada_tm, action_id=a.pk)
        self.assertEqual(AttendanceRecord.objects.get(student=self.chidi).status, "absent")
        other = user("t2@a.ng", "Other")
        om = acc.join_with_teacher_code(other, self.school.teacher_join_code)
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["take_attendance"]["fn"](om, class_name="JSS 1A")

    def test_register_student_into_class(self):
        a = self.propose(self.hm, "register_student", first_name="Zainab", last_name="Musa", gender="female",
                         class_name="jss 1a")
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertTrue(Student.objects.filter(first_name="Zainab", enrollments__school_class=self.c1).exists())

    def test_fee_payment_record_and_overpay(self):
        fin.add_fee_item(membership=self.hm, term=self.term, name="Tuition", amount_kobo=5_000_000)
        fin.generate_invoices(membership=self.hm, term=self.term)
        with self.assertRaisesMessage(tools.ToolError, "more than the balance"):
            tools.TOOLS["record_fee_payment"]["fn"](self.hm, student="Chidi", amount="60000", method="cash",
                                                    reference="R1")
        a = self.propose(self.hm, "record_fee_payment", student="A1", amount="20,000", method="transfer",
                         reference="TRF-1")
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertEqual(Payment.objects.get().amount_kobo, 2_000_000)

    def test_store_and_ops(self):
        store.create_product(membership=self.hm, name="School shirt", category="uniform", price_kobo=450_000,
                             variants=[("Size 10", "SH10", 5, 1)])
        a = self.propose(self.hm, "store_sale", items=[{"item": "shirt", "quantity": 2}], method="cash")
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertEqual(store.Variant.objects.get().stock, 3)
        a = self.propose(self.hm, "ops_add_record", module="library", section="books",
                         fields={"title": "Things Fall Apart", "copies": 1})
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        a = self.propose(self.hm, "ops_add_record", module="library", section="loans",
                         fields={"book": O.Book.objects.get().pk, "student": "Chidi Okafor"})
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        loan = O.Loan.objects.get()
        listing = tools.TOOLS["ops_list"]["fn"](self.hm, module="library", section="loans")
        self.assertIn("return", listing["records"][0]["actions"])
        a = self.propose(self.hm, "ops_record_action", module="library", section="loans", record_id=loan.pk,
                         action="return")
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        loan.refresh_from_db()
        self.assertEqual(loan.returned_on, TODAY)

    def test_teacher_cannot_use_manager_ops(self):
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["ops_add_record"]["fn"](self.ada_tm, module="library", section="loans", fields={})

    def test_invite(self):
        a = self.propose(self.hm, "invite_member", email="nurse@a.ng", role="nurse")
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertEqual(Invitation.objects.get(email="nurse@a.ng").role.key, "nurse")

    def test_no_dangerous_tools_exist(self):
        for name in tools.TOOLS:
            for word in ("password", "two_step", "2fa", "delete_school", "remove_member", "pay_subscription"):
                self.assertNotIn(word, name)


class MemoryTests(Base):
    def setUp(self):
        super().setUp()
        fin.add_fee_item(membership=self.hm, term=self.term, name="Tuition", amount_kobo=10_000_000)
        fin.generate_invoices(membership=self.hm, term=self.term)
        inv = Invoice.objects.get(student=self.chidi)
        p1 = fin.record_payment(membership=self.hm, invoice=inv, amount_kobo=3_000_000, method="cash", reference="OLD")
        Payment.objects.filter(pk=p1.pk).update(created_at=timezone.now() - D(365 * 5))  # five years ago
        p2 = fin.record_payment(membership=self.hm, invoice=inv, amount_kobo=1_000_000, method="pos", reference="P2")
        fin.reverse_payment(membership=self.hm, payment=p2, reason="Card declined")

    def test_payment_history_five_years_with_evidence(self):
        h = tools.TOOLS["payment_history"]["fn"](self.hm, student="Chidi")
        self.assertEqual(h["total_confirmed_naira"], 30000)
        self.assertEqual(len(h["payments"]), 2)
        old = h["payments"][0]
        self.assertEqual((old["reference"], old["recorded_by"]), ("OLD", "head@a.ng"))
        self.assertTrue(old["receipt"].startswith("RCT/"))
        self.assertEqual(h["payments"][1]["reversal_reason"], "Card declined")
        since = (TODAY - D(30)).isoformat()
        self.assertEqual(tools.TOOLS["payment_history"]["fn"](self.hm, student="A1", since=since)["total_confirmed_naira"], 0)

    def test_parent_sees_only_own_child(self):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email="mum@a.ng")
        fam.link_guardian(student=self.chidi, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.hm, email="mum@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        mum = user("mum@a.ng")
        acc.accept_invitation(mum, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        mm = Membership.objects.get(user=mum)
        self.assertEqual(tools.TOOLS["payment_history"]["fn"](mm, student="Chidi")["total_confirmed_naira"], 30000)
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["payment_history"]["fn"](mm, student="Tobi")

    def test_teacher_has_no_fee_memory(self):
        self.assertFalse(tools.allowed(self.ada_tm, "payment_history"))
        self.assertFalse(tools.allowed(self.ada_tm, "search_history"))

    def test_search_history_and_student_history(self):
        r = tools.TOOLS["search_history"]["fn"](self.hm, query="reversed")
        self.assertGreaterEqual(r["matches"], 1)
        h = tools.TOOLS["student_history"]["fn"](self.hm, student="Chidi")
        self.assertEqual(h["classes"][0]["class"], "JSS 1A")
        self.assertEqual(h["fees"]["total_confirmed_naira"], 30000)

    def test_recall_own_conversations_only(self):
        conv = ai.new_conversation(self.hm)
        conv.messages.create(school=self.school, role="user", content="Remind me about the PTA levy")
        self.assertEqual(len(tools.TOOLS["recall_conversations"]["fn"](self.hm, query="PTA levy")), 1)
        self.assertEqual(len(tools.TOOLS["recall_conversations"]["fn"](self.ada_tm, query="PTA levy")), 0)


@mock.patch.dict(os.environ, OPENAI)
class ApiAndDockTests(Base):
    def test_ask_and_confirm_via_api(self):
        self.client.force_login(self.head)
        with mock.patch("apps.ai.llm.chat", side_effect=[call("send_message", {"person": "Ada", "body": "Hello"}),
                                                         answer("I've prepared the message.")]):
            r = self.client.post(reverse("ai:api_ask"), json.dumps({"text": "message Ada hello"}),
                                 content_type="application/json").json()
        self.assertEqual(r["reply"], "I've prepared the message.")
        act = r["actions"][0]
        self.assertTrue(any(s["op"] == "type" for s in act["steps"]))
        res = self.client.post(reverse("ai:api_action", args=[act["id"]]), json.dumps({"decision": "confirm"}),
                               content_type="application/json").json()
        self.assertTrue(res["ok"])
        self.assertTrue(res["url"].startswith("/app/connect/c/"))
        hist = self.client.get(reverse("ai:api_history", args=[r["conversation"]])).json()
        self.assertEqual(hist["messages"][-1]["content"], "I've prepared the message.")

    def test_dock_on_pages(self):
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("students:list")), 'id="ai-dock"')
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email="mum@a.ng")
        inv = acc.create_invitation(actor_membership=self.hm, email="mum@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        mum = user("mum@a.ng")
        acc.accept_invitation(mum, inv)
        self.client.force_login(mum)
        self.assertNotContains(self.client.get(reverse("dashboard:home")), 'id="ai-dock"')

    def test_api_requires_csrf(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.head)
        r = c.post(reverse("ai:api_ask"), json.dumps({"text": "hi"}), content_type="application/json")
        self.assertEqual(r.status_code, 403)


@mock.patch.dict(os.environ, OPENAI)
class OpenPageTests(Base):
    def test_open_page_navigates_without_confirmation(self):
        self.client.force_login(self.head)
        with mock.patch("apps.ai.llm.chat", side_effect=[
                call("open_page", {"page": "report_card", "student": "Chidi"}), answer("Here is Chidi's report card.")]):
            r = self.client.post(reverse("ai:api_ask"), json.dumps({"text": "open Chidi's report card"}),
                                 content_type="application/json").json()
        self.assertEqual(r["navigate"], reverse("results:report_card", args=[self.chidi.pk]))
        self.assertEqual(r["actions"], [])
        self.assertFalse(AIAction.objects.exists())

    def test_pages_resolve_and_respect_visibility(self):
        from apps.ai.navigate import PAGES, resolve
        for key, (_, _, needs) in PAGES.items():
            if needs in (None, "class?"):
                url, _ = resolve(self.hm, key)
                self.assertTrue(url.startswith("/"), key)
        self.assertEqual(resolve(self.hm, "register", class_name="JSS 1A")[0],
                         reverse("attendance:register", args=[self.c1.pk]))
        self.assertEqual(resolve(self.hm, "library")[0], reverse("ops:library"))
        other = user("t9@a.ng", "T9")
        om = acc.join_with_teacher_code(other, self.school.teacher_join_code)
        with self.assertRaises(tools.ToolError):
            resolve(om, "student", student="Chidi")  # not their class
        with self.assertRaises(tools.ToolError):
            resolve(self.hm, "nonsense")

    def test_prompt_says_it_can_open_pages(self):
        p = ai.system_prompt(self.hm)
        self.assertIn("You CAN open pages", p)
        self.assertIn("open_page", [s["function"]["name"] for s in tools.schemas_for(self.hm)])
