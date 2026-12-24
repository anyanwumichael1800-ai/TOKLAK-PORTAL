"""Set up a brand-new school with Omega: guided page → one proposal → Confirm → everything created; fees follow."""
import datetime

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.academics.models import AcademicYear, ClassSubject, SchoolClass, Subject, Term
from apps.accounts import services as acc
from apps.accounts.models import User
from apps.ai import services, setup, tools
from apps.ai.models import AIAction, AIConversation
from apps.clocking.models import ClockingSettings, Gate
from apps.results.models import AssessmentComponent, GradingScheme


@override_settings(FILE_STORAGE="local")
class SchoolSetupTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="head@newschool.ng", password="pw-Strong-12345", full_name="Head")
        self.school = acc.provision_school(name="New Hope College", head_user=self.user, email="", phone="",
                                           state="Lagos")
        self.m = self.school.memberships.get(user=self.user)
        self.client.force_login(self.user)
        from apps.tenants.middleware import SESSION_KEY
        s = self.client.session
        s[SESSION_KEY] = self.school.pk
        s.save()

    def form(self, **extra):
        cal = setup.nigerian_calendar(datetime.date(2026, 12, 24))
        data = {"motto": "Light and Truth", "admission_number_prefix": "NHC/", "level_jss": "1", "level_sss": "1",
                "arms": "A, B", "year_name": cal["name"], "year_start": cal["start"].isoformat(),
                "year_end": cal["end"].isoformat(), "current_term": "2",
                "subjects_jss": ["English Language", "Mathematics", "Basic Science"],
                "subjects_sss": ["English Language", "Mathematics", "Biology"], "other_sss": "Data Processing",
                "components": "1st CA: 20, 2nd CA: 20, Exam: 60", "grading": "waec", "clocking_on": "1",
                "resumption": "07:30", "closing": "15:30", "grace": "10", "students_late": "07:45",
                "days": ["mon", "tue", "wed", "thu", "fri"], "gates": "Main gate, Back gate",
                "fee1_name": "Tuition", "fee1_amount": "85000"}
        for i, (name, start, end) in enumerate(cal["terms"], 1):
            data.update({f"term{i}_name": name, f"term{i}_start": start.isoformat(), f"term{i}_end": end.isoformat()})
        data.update(extra)
        return data

    def test_page_loads_with_nigerian_defaults(self):
        r = self.client.get(reverse("ai:school_setup"))
        self.assertContains(r, "Set up my school with Omega")
        self.assertContains(r, "1st CA: 20, 2nd CA: 20, Exam: 60")
        self.assertContains(self.client.get(reverse("dashboard:home")), "Let Omega set it up")

    def test_guided_setup_end_to_end(self):
        r = self.client.post(reverse("ai:school_setup"), self.form())
        conv = AIConversation.objects.get(school=self.school, title="School setup")
        self.assertRedirects(r, reverse("ai:conversation", args=[conv.pk]), fetch_redirect_response=False)
        a = AIAction.objects.get(conversation=conv, tool="setup_school")
        self.assertIn("12 classes", a.summary)
        self.assertIn("8 Sep 2026", a.summary)
        self.assertIn("JSS 1A", a.summary)
        page = self.client.get(reverse("ai:conversation", args=[conv.pk]))
        self.assertContains(page, "Set up New Hope College")
        a = services.confirm_action(membership=self.m, action_id=a.pk)
        self.assertEqual(a.status, AIAction.EXECUTED, a.result)
        self.school.refresh_from_db()
        self.assertEqual((self.school.motto, self.school.admission_number_prefix), ("Light and Truth", "NHC/"))
        year = AcademicYear.objects.get(school=self.school, is_current=True)
        self.assertEqual(year.terms.count(), 3)
        self.assertEqual(Term.objects.get(school=self.school, is_current=True).name, "Second Term")
        self.assertEqual(SchoolClass.objects.filter(school=self.school).count(), 12)  # JSS1-3 + SS1-3, A and B
        self.assertTrue(Subject.objects.filter(school=self.school, name="Data Processing").exists())
        jss = SchoolClass.objects.get(school=self.school, name="JSS 1A")
        ss = SchoolClass.objects.get(school=self.school, name="SS 2B")
        self.assertEqual(set(jss.class_subjects.values_list("subject__name", flat=True)),
                         {"English Language", "Mathematics", "Basic Science"})
        self.assertIn("Biology", set(ss.class_subjects.values_list("subject__name", flat=True)))
        self.assertNotIn("Biology", set(jss.class_subjects.values_list("subject__name", flat=True)))
        self.assertEqual(GradingScheme.objects.get(school=self.school, is_default=True).bands.count(), 9)
        self.assertEqual(AssessmentComponent.objects.filter(school=self.school).count(), 9)  # 3 parts × 3 terms
        cfg = ClockingSettings.objects.get(school=self.school)
        self.assertEqual(cfg.resumption_time, datetime.time(7, 30))
        self.assertEqual(set(Gate.objects.filter(school=self.school).values_list("name", flat=True)),
                         {"Main gate", "Back gate"})
        fee = AIAction.objects.get(pk__in=a.result["follow_up"])
        self.assertEqual((fee.tool, fee.status), ("add_fee_and_invoice", AIAction.PROPOSED))
        self.assertContains(self.client.get(reverse("ai:setup_done")), "Your school is set up")

    def test_running_twice_does_not_duplicate(self):
        spec = setup.spec_from_form(_Post(self.form(fee1_name="", fee1_amount="")))
        out = tools.TOOLS["setup_school"]["fn"](self.m, **spec)
        setup.apply(self.m, out["args"])
        setup.apply(self.m, out["args"])
        self.assertEqual(SchoolClass.objects.filter(school=self.school).count(), 12)
        self.assertEqual(ClassSubject.objects.filter(school=self.school, school_class__name="JSS 1A").count(), 3)

    def test_bad_answers_are_explained(self):
        r = self.client.post(reverse("ai:school_setup"), self.form(term1_start="2026-08-01"))
        self.assertContains(r, "inside the school year")
        self.assertFalse(AIAction.objects.filter(school=self.school).exists())

    def test_omega_tool_from_chat(self):
        conv = AIConversation.objects.create(school=self.school, user=self.user)
        import json
        out, a = services._run_tool(self.m, conv, "setup_school", json.dumps({
            "year": {"start": "2026-09-08", "end": "2027-07-24"},
            "terms": [{"name": "First Term", "start": "2026-09-08", "end": "2026-12-12", "current": True}],
            "classes": ["Primary 1", "Primary 2"], "subjects": ["Mathematics", "English Language"],
            "components": [{"name": "CA", "max": 40}, {"name": "Exam", "max": 60}],
            "grading": [{"grade": "A", "min": 70}, {"grade": "F", "min": 0}]}))
        self.assertEqual(out["status"], "proposed", out)
        services.confirm_action(membership=self.m, action_id=a.pk)
        self.assertEqual(ClassSubject.objects.filter(school=self.school).count(), 4)

    def test_only_head_admin_level_can_use_it(self):
        teacher = User.objects.create_user(email="t@newschool.ng", password="pw-Strong-12345", full_name="T")
        from apps.accounts.models import Membership, Role
        Membership.objects.create(school=self.school, user=teacher, role=Role.objects.get(school=self.school,
                                                                                            key="teacher"),
                                  status=Membership.ACTIVE)
        self.client.force_login(teacher)
        self.assertEqual(self.client.get(reverse("ai:school_setup")).status_code, 403)


class _Post(dict):
    """A dict that answers getlist() like a QueryDict, for calling spec_from_form directly."""

    def getlist(self, k):
        v = self.get(k, [])
        return v if isinstance(v, list) else [v]
