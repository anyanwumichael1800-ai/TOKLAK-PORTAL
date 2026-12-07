"""Omega can use any page, set up the school year, make sample data and knows the app."""
import datetime
import os
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.academics.models import AcademicYear, Subject, Term
from apps.accounts import services as acc
from apps.accounts.models import Membership, User
from apps.ai import knowledge, navigate, pages, services as ai, tools
from apps.ai.models import AIAction
from apps.students.models import Student

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = User.objects.create_user(email="head@a.ng", password=PW, full_name="Michael Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        self.year = ac.create_year(school=self.school, name="2026/2027", start_date=TODAY - D(30),
                                   end_date=TODAY + D(300), make_current=True)
        self.c1 = ac.save_class(school=self.school, data={"name": "JSS 1A"})

    def propose(self, tool_name, **args):
        name = tool_name
        out = tools.TOOLS[name]["fn"](self.hm, **args)
        conv = ai.new_conversation(self.hm)
        return AIAction.objects.create(school=self.school, conversation=conv, user=self.head, tool=name,
                                       args=out["args"], summary=out["summary"], steps=out["steps"])

    def confirm(self, a):
        return ai.confirm_action(membership=self.hm, action_id=a.pk)


class ReadAndFillTests(Base):
    def test_read_page_lists_setup_forms(self):
        out = tools.TOOLS["read_page"]["fn"](self.hm, page="academics:setup")
        self.assertEqual(out["page"], reverse("academics:setup"))
        names = {f["name"] for form in out["forms"] for f in form["fields"]}
        self.assertIn("y-name", names)
        self.assertIn("t-name", names)
        year_form = next(f for f in out["forms"] if any(x["name"] == "y-name" for x in f["fields"]))
        self.assertIn("year", [b["value"] for b in year_form["buttons"]])

    def test_read_page_by_path_and_free_text(self):
        self.assertEqual(pages.to_path(self.hm, "/app/academics/setup/"), "/app/academics/setup/")
        self.assertTrue(pages.find_pages(self.hm, "subjects"))

    def test_blocklist(self):
        for page in ("/app/billing/", "accounts:twofactor", "/platform/", "/app/ai/"):
            with self.assertRaises(tools.ToolError):
                pages.to_path(self.hm, page)
        with self.assertRaises(tools.ToolError):
            pages.to_path(self.hm, "https://evil.example/app/")

    def test_fill_form_creates_term_through_the_page(self):
        term_form = next(f for f in pages.read(self.hm, "academics:setup")["forms"]
                         if any(x["name"] == "t-name" for x in f["fields"]))
        a = self.propose("fill_form", page="academics:setup", form=term_form["form"], button="Add term",
                         fields={"t-name": "First Term", "t-order": 1, "t-start_date": (TODAY - D(10)).isoformat(),
                                 "t-end_date": (TODAY + D(60)).isoformat(), "t-make_current": True})
        self.assertIn("First Term", a.summary)
        self.assertEqual(a.steps[0]["op"], "go")
        self.assertTrue(any(s.get("form") == term_form["form"] for s in a.steps[1:]))
        self.assertFalse(Term.objects.exists())
        self.confirm(a)
        a.refresh_from_db()
        self.assertEqual(a.status, AIAction.EXECUTED)
        t = Term.objects.get(name="First Term")
        self.assertTrue(t.is_current)

    def test_fill_form_reports_page_errors(self):
        a = self.propose("fill_form", page="academics:setup", button="Create year",
                         fields={"y-name": "Bad", "y-start_date": "2030-01-10", "y-end_date": "2030-01-01"})
        with self.assertRaises(ai.AIError):
            self.confirm(a)
        a.refresh_from_db()
        self.assertEqual(a.status, AIAction.FAILED)
        self.assertFalse(AcademicYear.objects.filter(name="Bad").exists())

    def test_fill_form_rejects_unknown_and_hidden_fields(self):
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["fill_form"]["fn"](self.hm, page="academics:setup", fields={"nope": "x"})
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["fill_form"]["fn"](self.hm, page="academics:setup", fields={"csrfmiddlewaretoken": "x"})

    def test_teacher_cannot_read_admin_page(self):
        t = User.objects.create_user(email="t@a.ng", password=PW, full_name="Teacher T")
        tm = acc.join_with_teacher_code(t, self.school.teacher_join_code)
        with self.assertRaises(tools.ToolError):
            pages.read(tm, "academics:setup")


class SetupActionTests(Base):
    def test_term_create_and_activate(self):
        a = self.propose("create_term", name="First Term", start_date=(TODAY - D(5)).isoformat(),
                         end_date=(TODAY + D(50)).isoformat(), make_current=False)
        self.confirm(a)
        t = Term.objects.get(name="First Term")
        self.assertFalse(t.is_current)
        b = self.propose("set_current_term", term="first")
        self.confirm(b)
        t.refresh_from_db()
        self.assertTrue(t.is_current)

    def test_year_subject_assign(self):
        self.confirm(self.propose("create_academic_year", name="2031/2032", start_date="2031-09-01",
                                  end_date="2032-07-20", make_current=False))
        self.assertTrue(AcademicYear.objects.filter(name="2031/2032", is_current=False).exists())
        self.confirm(self.propose("create_subject", name="Mathematics", code="MTH"))
        self.confirm(self.propose("assign_subject", class_name="JSS 1A", subject="maths"))
        self.assertTrue(self.c1.class_subjects.filter(subject=Subject.objects.get(name="Mathematics")).exists())

    def test_sample_students(self):
        a = self.propose("add_sample_students", count=5, class_name="JSS 1A")
        self.assertIn("SAMPLE", a.summary)
        self.confirm(a)
        self.assertEqual(Student.objects.filter(school=self.school).count(), 5)
        from apps.academics.models import Enrollment
        self.assertEqual(Enrollment.objects.filter(school_class=self.c1).count(), 5)


class OpenAndKnowTests(Base):
    def test_open_page_any_form(self):
        self.assertEqual(navigate.resolve(self.hm, "academic_setup")[0], reverse("academics:setup"))
        self.assertEqual(navigate.resolve(self.hm, "academics:setup")[0], reverse("academics:setup"))
        self.assertEqual(navigate.resolve(self.hm, "/app/academics/subjects/")[0], reverse("academics:subjects"))
        url, _ = navigate.resolve(self.hm, "years and terms")
        self.assertTrue(url.startswith("/app/"))

    def test_catalogue_is_automatic(self):
        names = {p["name"] for p in pages.catalogue(self.hm)}
        self.assertIn("academics:setup", names)
        self.assertNotIn("accounts:twofactor", names)

    def test_app_guide_with_and_without_help(self):
        out = tools.TOOLS["app_guide"]["fn"](self.hm, question="how do I make the term active")
        self.assertTrue(out["all_modules"])
        self.assertIn("set_current_term (does (asks you to confirm))", out["omega_can_do"])
        with mock.patch.object(knowledge, "help_articles", return_value=[]):
            out = tools.TOOLS["app_guide"]["fn"](self.hm, question="library")
            self.assertEqual(out["help_articles"], [])

    def test_school_report_lists_reports(self):
        out = tools.TOOLS["school_report"]["fn"](self.hm, report="list")
        self.assertTrue(out["reports"])

    def test_new_tools_visible_to_head_admin(self):
        names = {s["function"]["name"] for s in tools.schemas_for(self.hm)}
        for n in ("read_page", "fill_form", "app_guide", "set_current_term", "add_sample_students", "school_insights"):
            self.assertIn(n, names)

    def test_api_confirm_runs_form(self):
        self.client.force_login(self.head)
        a = self.propose("fill_form", page="academics:setup", button="Create year",
                         fields={"y-name": "2033/2034", "y-start_date": "2033-09-01", "y-end_date": "2034-07-20"})
        r = self.client.post(reverse("ai:api_action", args=[a.pk]), {"decision": "confirm"},
                             content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        self.assertTrue(AcademicYear.objects.filter(name="2033/2034").exists())
