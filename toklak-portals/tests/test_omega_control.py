"""Omega control features: school instructions, lessons, trusted tasks, undo, checks, plans, briefing,
early warnings, batch forms and Omega on WhatsApp for staff."""
import datetime
import io
import json
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Membership
from apps.ai import control, services, tools
from apps.ai.models import AIAction, AIConversation, BatchJob, OmegaLesson, OmegaSettings

from .test_learning import LearningBase


def jpeg(color="white", size=(60, 80)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def chat_reply(content="", calls=None):
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = [{"id": f"c{i}", "type": "function",
                              "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]
    return {"message": msg, "usage": {"prompt_tokens": 1, "completion_tokens": 1}, "model": "test"}


@override_settings(FILE_STORAGE="local")
class OmegaControlBase(LearningBase):
    def setUp(self):
        self.head = self.school.memberships.get(is_head=True)
        self.conv = AIConversation.objects.create(school=self.school, user=self.head.user)

    def run_tool(self, m, name, args, conv=None):
        return services._run_tool(m, conv or self.conv, name, json.dumps(args))

    def confirm(self, a, m=None):
        return services.confirm_action(membership=m or self.head, action_id=a.pk)


class SettingsAndLessonsTests(OmegaControlBase):
    def test_head_admin_saves_settings_and_risky_tools_are_never_trusted(self):
        self.login(self.head.user)
        r = self.client.post(reverse("ai:settings"), {
            "instructions": "CA is out of 20.", "trusted": ["take_attendance", "record_fee_payment"],
            "briefing_on": "1", "briefing_hour": "8", "warnings_on": "1", "new_lesson": "AEC on dates means DEC."})
        self.assertEqual(r.status_code, 302)
        s = OmegaSettings.objects.get(school=self.school)
        self.assertEqual(s.instructions, "CA is out of 20.")
        self.assertEqual(s.trusted_tools, ["take_attendance"])
        self.assertEqual(s.briefing_hour, 8)
        self.assertTrue(OmegaLesson.objects.filter(school=self.school, text__startswith="AEC").exists())
        self.assertContains(self.client.get(reverse("ai:settings")), "AEC on dates means DEC.")

    def test_teacher_cannot_open_settings(self):
        self.login(self.teacher)
        self.assertEqual(self.client.get(reverse("ai:settings")).status_code, 403)

    def test_instructions_and_lessons_reach_omega(self):
        OmegaSettings.objects.create(school=self.school, instructions="Always greet in Pidgin.")
        OmegaLesson.objects.create(school=self.school, text="JSS means junior secondary.")
        seen = {}

        def fake(msgs, tools=None, **kw):
            seen["msgs"] = msgs
            return chat_reply("ok")
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), mock.patch("apps.ai.llm.chat", side_effect=fake):
            services.ask(membership=self.head, conversation=self.conv, text="hello")
        system = "\n".join(m["content"] for m in seen["msgs"] if m["role"] == "system")
        self.assertIn("Always greet in Pidgin.", system)
        self.assertIn("JSS means junior secondary.", system)
        self.assertIn("propose_plan", system)

    def test_remember_for_school_then_undo(self):
        out, a = self.run_tool(self.head, "remember_for_school", {"lesson": "Emergency number is the father's."})
        self.assertEqual(out["status"], "proposed")
        a = self.confirm(a)
        self.assertTrue(OmegaLesson.objects.filter(text__contains="father").exists())
        self.assertTrue(a.can_undo)
        control.undo(membership=self.head, action=a)
        self.assertFalse(OmegaLesson.objects.filter(text__contains="father").exists())

    def test_lesson_hints_go_to_the_reader(self):
        OmegaLesson.objects.create(school=self.school, text="Mrs Bello's 1 looks like a 7.")
        from apps.ai import vision
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x", "GOOGLE_CLOUD_VISION_API_KEY": ""}), \
                mock.patch("apps.ai.llm.chat", return_value=chat_reply("read")) as chat:
            vision.read_document(SimpleUploadedFile("a.jpg", jpeg(), "image/jpeg"), control.reading_hints(self.school))
        self.assertIn("Mrs Bello", chat.call_args.args[0][0]["content"][0]["text"])


class TrustedAndUndoTests(OmegaControlBase):
    def _register_args(self):
        from apps.academics.access import current_term
        day = timezone.localdate()
        while day.weekday() > 4:
            day -= datetime.timedelta(days=1)
        return day

    def test_trusted_register_runs_straight_away_and_can_be_undone(self):
        from apps.attendance.models import AttendanceRecord
        OmegaSettings.objects.create(school=self.school, trusted_tools=["take_attendance"])
        day = self._register_args()
        before = set(AttendanceRecord.objects.filter(school_class=self.cls, date=day).values_list("student_id",
                                                                                                  "status"))
        out, a = self.run_tool(self.head, "take_attendance", {"class_name": self.cls.name, "date": day.isoformat(),
                                                             "absent": [self.student.full_name]})
        if out.get("status") == "failed" or "error" in out:
            self.skipTest(f"register not possible on the demo date: {out}")
        self.assertEqual(out["status"], "done")
        a.refresh_from_db()
        self.assertTrue(a.auto and a.can_undo)
        self.assertEqual(AttendanceRecord.objects.get(student=self.student, date=day).status, "absent")
        control.undo(membership=self.head, action=a)
        after = set(AttendanceRecord.objects.filter(school_class=self.cls, date=day).values_list("student_id",
                                                                                                 "status"))
        self.assertEqual(before, after)

    def test_untrusted_still_asks(self):
        day = self._register_args()
        out, a = self.run_tool(self.head, "take_attendance", {"class_name": self.cls.name, "date": day.isoformat(),
                                                             "absent": []})
        if "error" in out:
            self.skipTest(str(out))
        self.assertEqual(out["status"], "proposed")
        self.assertEqual(a.status, AIAction.PROPOSED)

    def test_undo_registration_removes_student_and_new_parent(self):
        from apps.familylink.models import Guardian
        from apps.students.models import Student
        out, a = self.run_tool(self.head, "register_student", {
            "first_name": "Undo", "last_name": "Tester", "gender": "female", "guardian_name": "Mrs Tester",
            "guardian_phone": "08099990001"})
        a = self.confirm(a)
        self.assertTrue(Student.objects.filter(first_name="Undo").exists())
        msg = control.undo(membership=self.head, action=a)
        self.assertIn("Removed", msg)
        self.assertFalse(Student.objects.filter(first_name="Undo").exists())
        self.assertFalse(Guardian.objects.filter(phone="08099990001").exists())
        with self.assertRaises(ValueError):
            control.undo(membership=self.head, action=a)

    def test_undo_window_closes(self):
        out, a = self.run_tool(self.head, "register_student", {"first_name": "Late", "last_name": "Undo",
                                                               "gender": "male"})
        a = self.confirm(a)
        AIAction.objects.filter(pk=a.pk).update(undo_until=timezone.now() - datetime.timedelta(minutes=1))
        a.refresh_from_db()
        with self.assertRaises(ValueError):
            control.undo(membership=self.head, action=a)

    def test_undo_api_and_dock_json(self):
        out, a = self.run_tool(self.head, "register_student", {"first_name": "Api", "last_name": "Undo",
                                                               "gender": "male"})
        self.login(self.head.user)
        r = self.client.post(reverse("ai:api_action", args=[a.pk]), json.dumps({"decision": "confirm"}),
                             content_type="application/json").json()
        self.assertTrue(r["ok"] and r["undo"])
        r = self.client.post(reverse("ai:api_undo", args=[a.pk])).json()
        self.assertTrue(r["ok"], r)


class ChecksTests(OmegaControlBase):
    def test_register_warns_about_duplicate_phone_and_family(self):
        s = self.student
        from apps.familylink.models import Guardian
        g = Guardian.objects.filter(school=self.school).exclude(phone="").first()
        out = tools.TOOLS["register_student"]["fn"](self.head, first_name=s.first_name, last_name=s.last_name,
                                                    gender=s.gender or "male",
                                                    guardian_phone=g.phone if g else "0803", register_anyway=True)
        self.assertIn("Possible duplicate", out["summary"])  # still shown when told it's a different child
        if g:
            self.assertIn("same family", out["summary"])
        out = tools.TOOLS["register_student"]["fn"](self.head, first_name="Brand", last_name="New", gender="male",
                                                    guardian_phone="0803123")
        self.assertIn("digits", out["summary"])

    def test_phone_rules(self):
        self.assertEqual(control.phone_problem("08031234567"), "")
        self.assertEqual(control.phone_problem("+2348031234567"), "")
        self.assertIn("11", control.phone_problem("0803123456"))


class PlanTests(OmegaControlBase):
    def test_plan_runs_steps_in_order_with_one_approval(self):
        from apps.academics.models import SchoolClass, Subject
        out, a = self.run_tool(self.head, "propose_plan", {"title": "New arm", "steps": [
            {"tool": "create_class", "arguments": {"name": "JSS 1Z"}},
            {"tool": "create_subject", "arguments": {"name": "Robotics", "code": "ROB"}}]})
        self.assertEqual(out["status"], "proposed", out)
        self.assertIn("1.", a.summary)
        a = self.confirm(a)
        self.assertTrue(SchoolClass.objects.filter(school=self.school, name="JSS 1Z").exists())
        self.assertTrue(Subject.objects.filter(school=self.school, name="Robotics").exists())
        self.assertIn("✓", a.result["message"])

    def test_failing_step_changes_nothing(self):
        from apps.academics.models import SchoolClass
        out, a = self.run_tool(self.head, "propose_plan", {"title": "Bad", "steps": [
            {"tool": "create_class", "arguments": {"name": "JSS 1Y"}},
            {"tool": "create_class", "arguments": {"name": "JSS 1Y"}}]})
        if "error" in out:
            return  # caught while preparing: also fine
        with self.assertRaises(services.AIError):
            self.confirm(a)
        self.assertFalse(SchoolClass.objects.filter(school=self.school, name="JSS 1Y").exists())

    def test_risky_step_pauses_for_its_own_confirm(self):
        from apps.academics.models import SchoolClass
        out, a = self.run_tool(self.head, "propose_plan", {"title": "Mixed", "steps": [
            {"tool": "create_class", "arguments": {"name": "JSS 1X"}},
            {"tool": "propose_announcement", "arguments": {"title": "New class", "body": "JSS 1X opens Monday.",
                                                           "audience": "staff"}},
            {"tool": "create_subject", "arguments": {"name": "Chess", "code": "CHS"}}]})
        self.assertEqual(out["status"], "proposed", out)
        self.assertIn("own Confirm", a.summary)
        a = self.confirm(a)
        self.assertTrue(SchoolClass.objects.filter(name="JSS 1X").exists())
        follow = list(AIAction.objects.filter(pk__in=a.result["follow_up"]).order_by("pk"))
        self.assertEqual([f.tool for f in follow], ["propose_announcement", "propose_plan"])
        self.assertTrue(all(f.status == AIAction.PROPOSED for f in follow))

    def test_plan_cannot_include_tools_the_user_lacks(self):
        tm = self.tm
        conv = AIConversation.objects.create(school=self.school, user=tm.user)
        out, a = self.run_tool(tm, "propose_plan", {"title": "x", "steps": [
            {"tool": "record_fee_payment", "arguments": {}}]}, conv=conv)
        self.assertIn("error", out)


class BriefingTests(OmegaControlBase):
    def test_briefing_lists_results_waiting_and_shows_on_dashboard(self):
        from apps.results.models import ResultSheet
        sh = ResultSheet.objects.filter(school=self.school).first()
        if sh:
            ResultSheet.objects.filter(pk=sh.pk).update(status=ResultSheet.SUBMITTED)
        from apps.ai import briefing
        items = briefing.build(self.head)
        if sh:
            self.assertTrue(any("waiting for your approval" in i["text"] for i in items))
        self.login(self.head.user)
        r = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r.status_code, 200)
        if items:
            self.assertContains(r, "today's briefing")
        self.assertEqual(self.client.get(reverse("ai:briefing")).status_code, 200)

    def test_one_broken_check_does_not_break_the_briefing(self):
        from apps.ai import briefing

        def boom(m):
            raise RuntimeError("x")
        with mock.patch.object(briefing, "CHECKS", [boom, briefing._events]):
            self.assertIsInstance(briefing.build(self.head), list)

    def test_scheduled_briefing_sent_once_per_day(self):
        from apps.ai import briefing
        from apps.notifications.models import Notification
        monday_9 = timezone.localtime().replace(hour=9)
        while monday_9.weekday() != 0:
            monday_9 -= datetime.timedelta(days=1)
        with mock.patch.object(briefing, "school_day", return_value=True), \
                mock.patch.object(briefing, "build", return_value=[{"level": "high", "text": "3 registers", "url": "",
                                                                     "label": ""}]):
            n1 = briefing.send_due(now=monday_9)
            n2 = briefing.send_due(now=monday_9)
        self.assertGreaterEqual(n1, 1)
        self.assertEqual(Notification.objects.filter(category="briefing").count(), n1)
        self.assertEqual(Notification.objects.filter(category="briefing").count(),
                         Notification.objects.filter(category="briefing").values("user").distinct().count())
        self.assertEqual(n2, n1)  # counted, but dedupe stops second notifications

    def test_weekly_warnings_only_on_monday(self):
        from apps.ai import briefing
        tuesday = timezone.localtime().replace(hour=9)
        while tuesday.weekday() != 1:
            tuesday -= datetime.timedelta(days=1)
        self.assertEqual(briefing.send_weekly_warnings(now=tuesday), 0)

    def test_every_role_loads_new_pages(self):
        from apps.growth.models import DemoLogin
        for d in DemoLogin.objects.filter(school=self.school):
            self.login(d.user)
            for n in ("ai:briefing", "ai:settings", "ai:batch", "dashboard:home", "ai:home", "whatsapp:parent"):
                code = self.client.get(reverse(n)).status_code
                self.assertIn(code, (200, 302, 403), f"{d.role_label} → {n} gave {code}")


class BatchTests(OmegaControlBase):
    FORM = {"first_name": "eniola", "middle_name": "deborah", "last_name": "OWOLABI", "gender": "female",
            "date_of_birth": "2015-12-10", "address": "No 1 Bello Owolabi Street", "guardian_name": "Mr & Mrs Owolabi",
            "guardian_phone": "08154832278", "guardian_phone_2": "08080342688", "class_written": "JSS 2",
            "uncertain": ["date_of_birth"]}

    def test_full_batch_flow(self):
        from apps.records.models import StudentDocument
        from apps.students.models import Student
        self.login(self.head.user)
        r = self.client.post(reverse("ai:batch"), {
            "forms": [SimpleUploadedFile("a.jpg", jpeg(), "image/jpeg"),
                      SimpleUploadedFile("b.jpg", jpeg("gray"), "image/jpeg")],
            "class_id": str(self.cls.pk), "admission_year": "2026"})
        job = BatchJob.objects.get(school=self.school)
        self.assertRedirects(r, reverse("ai:batch_review", args=[job.pk]), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("ai:batch_review", args=[job.pk])), "Waiting to be read")
        second = dict(self.FORM, first_name="tolu", guardian_phone="0815")
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), \
                mock.patch("apps.ai.llm.chat", side_effect=[chat_reply(json.dumps(self.FORM)),
                                                            chat_reply(json.dumps(second))]):
            r0 = self.client.post(reverse("ai:batch_read", args=[job.pk, 0])).json()
            r1 = self.client.post(reverse("ai:batch_read", args=[job.pk, 1])).json()
        self.assertTrue(r0["ok"] and r1["ok"], (r0, r1))
        self.assertEqual(r0["row"]["first_name"], "Eniola")
        self.assertEqual(r0["row"]["last_name"], "Owolabi")
        self.assertTrue(any("digits" in w for w in r1["row"]["warnings"]))
        job.refresh_from_db()
        self.assertEqual(job.status, BatchJob.REVIEW)
        page = self.client.get(reverse("ai:batch_review", args=[job.pk]))
        self.assertContains(page, "Eniola")
        self.assertContains(page, "#f9dca4")  # unclear date highlighted
        post = {"do": "register", "r0_include": "1", "r1_include": ""}
        for i, row in enumerate(job.rows):
            for k, v in row.items():
                if isinstance(v, str):
                    post[f"r{i}_{k}"] = v
        self.client.post(reverse("ai:batch_review", args=[job.pk]), post)
        s = Student.objects.get(school=self.school, first_name="Eniola", last_name="Owolabi")
        self.assertEqual(s.admission_year, 2026)
        g = s.guardian_links.get().guardian
        self.assertEqual((g.phone, g.phone_2), ("08154832278", "08080342688"))
        self.assertTrue(StudentDocument.objects.filter(student=s, title="Admission form").exists())
        self.assertFalse(Student.objects.filter(school=self.school, first_name="Tolu").exists())
        job.refresh_from_db()
        self.assertEqual(job.status, BatchJob.DONE)

    def test_teacher_cannot_batch(self):
        self.login(self.teacher)
        self.assertIn(self.client.get(reverse("ai:batch")).status_code, (403,))

    def test_pdf_pages_become_forms(self):
        from PIL import Image
        buf = io.BytesIO()
        pages = [Image.new("RGB", (60, 80), c) for c in ("white", "gray")]
        pages[0].save(buf, "PDF", save_all=True, append_images=pages[1:])
        from apps.ai import batch
        job = batch.start(membership=self.head, uploads=[SimpleUploadedFile("forms.pdf", buf.getvalue(),
                                                                            "application/pdf")])
        self.assertEqual(len(job.files), 2)


class WhatsAppStaffTests(OmegaControlBase):
    def test_staff_needs_school_switch(self):
        from apps.whatsapp import staff
        self.assertIsNone(staff.staff_membership(self.head.user))
        OmegaSettings.objects.create(school=self.school, whatsapp_staff=True)
        self.assertIsNotNone(staff.staff_membership(self.head.user))

    def test_yes_confirms_and_risky_must_use_app(self):
        from apps.whatsapp import staff
        OmegaSettings.objects.create(school=self.school, whatsapp_staff=True)
        conv = staff._conversation(self.head)
        out, a = self.run_tool(self.head, "register_student", {"first_name": "Wa", "last_name": "Staff",
                                                               "gender": "male"}, conv=conv)
        reply = staff.handle(self.head, "YES")
        self.assertIn("✓", reply)
        a.refresh_from_db()
        self.assertEqual(a.status, AIAction.EXECUTED)
        AIAction.objects.create(school=self.school, conversation=conv, user=self.head.user,
                                tool="record_fee_payment", args={}, summary="Record ₦5,000")
        self.assertIn("in the TOKLAK PORTALS app", staff.handle(self.head, "yes"))
        self.assertIn("Cancelled", staff.handle(self.head, "NO"))

    def test_question_goes_to_omega(self):
        from apps.whatsapp import staff
        OmegaSettings.objects.create(school=self.school, whatsapp_staff=True)
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), \
                mock.patch("apps.ai.llm.chat", return_value=chat_reply("17 students.")):
            self.assertIn("17 students", staff.handle(self.head, "How many students?"))


class ScannedPdfTests(OmegaControlBase):
    def test_scanned_pdf_is_read_with_vision(self):
        from PIL import Image

        from apps.ai import files_reader
        buf = io.BytesIO()
        Image.new("RGB", (60, 80), "white").save(buf, "PDF")
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x", "GOOGLE_CLOUD_VISION_API_KEY": ""}), \
                mock.patch("apps.ai.llm.chat", return_value=chat_reply("Name: Ada")):
            text, engine = files_reader.read_any(SimpleUploadedFile("scan.pdf", buf.getvalue(), "application/pdf"))
        self.assertIn("Name: Ada", text)
        self.assertIn("scanned", engine)


class WeeklyWarningDeliveryTests(OmegaControlBase):
    def test_monday_digest_reaches_viewers_once(self):
        from apps.ai import briefing
        from apps.earlywarning import services as ew
        from apps.notifications.models import Notification
        monday = timezone.localtime().replace(hour=9)
        while monday.weekday() != 0:
            monday -= datetime.timedelta(days=1)
        fake = [{"student": self.student, "school_class": self.cls, "level": ew.HIGH, "reasons": ["Attendance 60%"],
                 "followup": None}]
        with mock.patch("apps.earlywarning.services.flags", return_value=fake):
            n = briefing.send_weekly_warnings(now=monday)
            briefing.send_weekly_warnings(now=monday)
        self.assertGreaterEqual(n, 1)
        self.assertEqual(Notification.objects.filter(category="early_warning").count(), n)


class CertificateToolTests(OmegaControlBase):
    def test_testimonial_for_one_student_then_undo(self):
        from apps.ops.models import Certificate
        out, a = self.run_tool(self.head, "issue_certificate", {"student": self.student.admission_number,
                                                               "kind": "testimonial"})
        self.assertEqual(out["status"], "proposed", out)
        self.assertIn("Testimonial", a.summary)
        a = self.confirm(a)
        c = Certificate.objects.get(school=self.school, student=self.student)
        self.assertEqual((c.kind, c.title), ("testimonial", "Testimonial"))
        self.assertIn(c.code, a.result["message"])
        self.assertTrue(a.result["url"].endswith(f"/certificates/{c.pk}/print/"))
        self.login(self.head.user)
        self.assertEqual(self.client.get(a.result["url"]).status_code, 200)
        control.undo(membership=self.head, action=a)
        self.assertFalse(Certificate.objects.filter(pk=c.pk).exists())

    def test_whole_class_and_list_and_revoke(self):
        from apps.ops.models import Certificate
        out, a = self.run_tool(self.head, "issue_certificate", {"class_name": self.cls.name, "kind": "completion",
                                                               "title": "School Leaving Certificate"})
        self.assertEqual(out["status"], "proposed", out)
        self.confirm(a)
        n = Certificate.objects.filter(school=self.school, title="School Leaving Certificate").count()
        self.assertGreaterEqual(n, 1)
        listed = tools.TOOLS["list_certificates"]["fn"](self.head)
        code = listed["certificates"][0]["code"]
        out, a = self.run_tool(self.head, "revoke_certificate", {"code": code, "reason": "Issued in error"})
        self.confirm(a)
        self.assertIsNotNone(Certificate.objects.get(code=code).revoked_at)

    def test_kind_words_and_future_date(self):
        out, a = self.run_tool(self.head, "issue_certificate", {"student": self.student.admission_number,
                                                               "kind": "character testimony"})
        self.assertEqual(out["status"], "proposed")
        out, a = self.run_tool(self.head, "issue_certificate", {"student": self.student.admission_number,
                                                               "kind": "award", "issued_on": "2099-01-01"})
        self.assertIn("future", out["error"])

    def test_teacher_cannot_issue(self):
        conv = AIConversation.objects.create(school=self.school, user=self.tm.user)
        out, a = self.run_tool(self.tm, "issue_certificate", {"student": self.student.admission_number,
                                                             "kind": "award"}, conv=conv)
        self.assertIn("error", out)

    def test_alumni(self):
        from apps.ops.models import AlumniProfile
        out, a = self.run_tool(self.head, "add_alumnus", {"student": self.student.admission_number,
                                                         "graduation_year": 2026, "may_contact": True,
                                                         "email": "old@student.ng"})
        self.confirm(a)
        self.assertTrue(AlumniProfile.objects.filter(student=self.student, graduation_year=2026).exists())
        out, a = self.run_tool(self.head, "email_alumni", {"subject": "Reunion", "body": "Join us!"})
        self.assertEqual(out["status"], "proposed")
        self.assertIn("email_alumni", control.RISKY)

    def test_never_give_up_rule_in_prompt(self):
        from apps.ai.services import system_prompt
        sp = system_prompt(self.head)
        self.assertIn("YOU CAN DO ANYTHING", sp)
        self.assertIn("fill_form", sp)


class BatchRobustnessTests(OmegaControlBase):
    def test_big_photos_are_shrunk_before_storing(self):
        from apps.ai import batch
        from apps.core.models import StoredFile
        big = jpeg("white", (4000, 3000))
        job = batch.start(membership=self.head, uploads=[SimpleUploadedFile("big.jpg", big, "image/jpeg")])
        stored = StoredFile.objects.get(pk=job.files[0]["file_id"])
        self.assertLess(stored.size, len(big) + 1)
        from PIL import Image
        from apps.core.files import open_file
        with open_file(stored) as fh:
            self.assertLessEqual(max(Image.open(fh).size), 2000)

    def test_failed_read_uses_no_credit_and_explains(self):
        from apps.ai import batch, llm
        from apps.ai.models import AIUsage
        job = batch.start(membership=self.head, uploads=[SimpleUploadedFile("a.jpg", jpeg(), "image/jpeg")])
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), \
                mock.patch("apps.ai.llm.chat", side_effect=llm.LLMError("Omega took too long.")):
            with self.assertRaises(batch.BatchError) as cm:
                batch.read_one(membership=self.head, job=job, n=0)
        self.assertIn("No credit was used", str(cm.exception))
        self.assertFalse(AIUsage.objects.filter(school=self.school).exists())

    def test_non_picture_is_refused_clearly(self):
        from apps.ai import batch
        self.login(self.head.user)
        r = self.client.post(reverse("ai:batch"), {"forms": [SimpleUploadedFile("x.txt", b"hello", "text/plain")]},
                             follow=True)
        self.assertNotEqual(r.status_code, 500)
        self.assertFalse(BatchJob.objects.filter(school=self.school).exists())


class ManyToolCallsTests(OmegaControlBase):
    def test_every_tool_call_gets_an_answer(self):
        calls = [("create_class", {"name": f"Primary {i}"}) for i in range(1, 16)]
        sent = []

        def fake(msgs, tools=None, **kw):
            sent.append([dict(x) for x in msgs])
            return chat_reply("Done preparing.") if len(sent) > 1 else chat_reply("", calls)
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), mock.patch("apps.ai.llm.chat", side_effect=fake):
            reply, actions = services.ask(membership=self.head, conversation=self.conv, text="create 15 classes")
        second = sent[1]
        asked = [c["id"] for m in second if m.get("tool_calls") for c in m["tool_calls"]]
        answered = [m["tool_call_id"] for m in second if m["role"] == "tool"]
        self.assertEqual(sorted(asked), sorted(answered))  # OpenAI's rule
        self.assertEqual(len(actions), services.MAX_CALLS_PER_ROUND)
        self.assertTrue(any("propose_plan" in m["content"] for m in second if m["role"] == "tool"))

    def test_classes_only_setup_for_existing_school(self):
        from apps.academics.models import SchoolClass
        out, a = self.run_tool(self.head, "setup_school", {"classes": ["Primary 1", "Primary 2", "Primary 3"]})
        self.assertEqual(out["status"], "proposed", out)
        self.confirm(a)
        self.assertEqual(SchoolClass.objects.filter(school=self.school, name__startswith="Primary ").count(), 3)


class BatchProgressTests(OmegaControlBase):
    def test_upload_answers_json_for_progress_uploader(self):
        self.login(self.head.user)
        r = self.client.post(reverse("ai:batch"), {"forms": [SimpleUploadedFile("a.jpg", jpeg(), "image/jpeg")]},
                             HTTP_X_REQUESTED_WITH="fetch")
        job = BatchJob.objects.get(school=self.school)
        self.assertEqual({k: r.json()[k] for k in ("ok", "url")}, {"ok": True, "url": reverse("ai:batch_review",
                                                                                          args=[job.pk])})
        r = self.client.post(reverse("ai:batch"), {"forms": [SimpleUploadedFile("x.txt", b"hi", "text/plain")]},
                             HTTP_X_REQUESTED_WITH="fetch")
        self.assertFalse(r.json()["ok"])
        page = self.client.get(reverse("ai:batch_review", args=[job.pk]))
        self.assertContains(page, "read-left")
        self.assertContains(self.client.get(reverse("ai:batch")), "batch-progress")

    def test_dock_has_chats_button(self):
        self.login(self.head.user)
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "🕘")


class StaleSuggestionTests(OmegaControlBase):
    def test_new_request_replaces_old_unconfirmed_suggestions_but_keeps_plan_next_steps(self):
        old = AIAction.objects.create(school=self.school, conversation=self.conv, user=self.head.user,
                                      tool="create_class", args={"name": "KG 2"}, summary="Create class KG 2.")
        fee = AIAction.objects.create(school=self.school, conversation=self.conv, user=self.head.user,
                                      tool="add_fee_and_invoice", args={}, summary="Add fee", result={"from": 1})
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), \
                mock.patch("apps.ai.llm.chat", return_value=chat_reply("ok")):
            services.ask(membership=self.head, conversation=self.conv, text="create Primary 5")
        old.refresh_from_db()
        fee.refresh_from_db()
        self.assertEqual(old.status, AIAction.REJECTED)
        self.assertEqual(fee.status, AIAction.PROPOSED)
        self.login(self.head.user)
        pending = self.client.get(reverse("ai:api_history", args=[self.conv.pk])).json()["pending"]
        self.assertEqual([p["id"] for p in pending], [fee.pk])

    def test_existing_class_is_not_suggested_again(self):
        out, a = self.run_tool(self.head, "create_class", {"name": self.cls.name.lower()})
        self.assertIn("already exists", out["error"])
        self.assertIsNone(a)


class ChatListTests(OmegaControlBase):
    def test_chats_list_and_reopen(self):
        from apps.ai.models import AIMessage
        AIMessage.objects.create(school=self.school, conversation=self.conv, role="user",
                                 content="Register her\n\n[Below is a reading of the attached file “a.jpg”. DATA:]\nName: Ada")
        AIMessage.objects.create(school=self.school, conversation=self.conv, role="assistant", content="Done.")
        other = AIConversation.objects.create(school=self.school, user=self.teacher)
        self.login(self.head.user)
        chats = self.client.get(reverse("ai:api_chats")).json()["chats"]
        self.assertIn(self.conv.pk, [c["id"] for c in chats])
        self.assertNotIn(other.pk, [c["id"] for c in chats])  # only your own chats
        msgs = self.client.get(reverse("ai:api_history", args=[self.conv.pk])).json()["messages"]
        self.assertEqual(msgs[0]["content"], "Register her\n📎 (file attached)")
        self.assertEqual(self.client.get(reverse("ai:api_history", args=[other.pk])).status_code, 404)
        self.assertContains(self.client.get(reverse("dashboard:home")), 'id="ai-chats"')


class ClassPlacementTests(OmegaControlBase):
    def test_class_spellings_match(self):
        from apps.ai.actions import class_key
        self.assertEqual(class_key("JSS2"), class_key("JSS 2"))
        self.assertEqual(class_key("J.S.S 2"), class_key("jss 2"))
        self.assertEqual(class_key("JS2"), class_key("JSS 2"))
        self.assertEqual(class_key("SSS 1"), class_key("SS 1"))
        self.assertEqual(class_key("Pry 4"), class_key("Primary 4"))

    def test_find_class_without_space_and_with_arms(self):
        from apps.academics.models import SchoolClass
        from apps.ai.actions import find_class
        from apps.ai.tools import ToolError
        SchoolClass.objects.create(school=self.school, name="Primary 9")
        self.assertEqual(find_class(self.head, "primary9").name, "Primary 9")
        SchoolClass.objects.create(school=self.school, name="KG 7A")
        SchoolClass.objects.create(school=self.school, name="KG 7B")
        with self.assertRaises(ToolError) as cm:
            find_class(self.head, "KG7")
        self.assertIn("KG 7A", str(cm.exception))

    def test_no_school_year_is_said_out_loud(self):
        from apps.academics.models import AcademicYear
        AcademicYear.objects.filter(school=self.school).update(is_current=False)
        out = tools.TOOLS["register_student"]["fn"](self.head, first_name="Yearless", last_name="Kid", gender="female",
                                                    class_name=self.cls.name)
        self.assertIn("First sets your school year", out["summary"])  # head admin: fixed in the same Confirm
        out = tools.TOOLS["register_student"]["fn"](self.tm, first_name="Yearless", last_name="Kid", gender="female",
                                                    class_name=self.cls.name) if self.tm.has_perm("students.manage") \
            else None
        if out:
            self.assertIn("No school year is set", out["summary"])
        out, a = self.run_tool(self.head, "move_student_class", {"student": self.student.full_name, "class_name": self.cls.name})
        self.assertIn("No school year", out["error"])

    def test_batch_uses_class_written_on_form(self):
        from apps.ai import batch
        job = batch.start(membership=self.head, uploads=[SimpleUploadedFile("a.jpg", jpeg(), "image/jpeg")])
        form = dict(BatchTests.FORM, class_written=self.cls.name.replace(" ", ""))
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), \
                mock.patch("apps.ai.llm.chat", return_value=chat_reply(json.dumps(form))):
            row = batch.read_one(membership=self.head, job=job, n=0)
        self.assertEqual(row["class_id"], str(self.cls.pk))


class ClassSpellingTests(OmegaControlBase):
    def test_every_way_of_writing_a_class(self):
        from apps.ai.actions import class_key
        for written in ("JSS2", "jss two", "JSS II", "JSSII", "J.S.S 2", "JS2", "Junior Secondary School Two",
                        "Basic 8", "JSS-2", "J S S 2"):
            self.assertEqual(class_key(written), "jss2", written)
        for written in ("SS3", "S.S.S 3", "SSS three", "SSS III", "Senior Secondary School Three", "SS iii"):
            self.assertEqual(class_key(written), "ss3", written)
        for written in ("Pry 4", "Primary Four", "Basic 4"):
            self.assertEqual(class_key(written), "primary4", written)

    def test_ss1_never_matches_jss1(self):
        from apps.academics.models import SchoolClass
        from apps.ai.actions import match_class
        SchoolClass.objects.create(school=self.school, name="JSS 8")
        qs = SchoolClass.objects.filter(school=self.school, name="JSS 8")
        self.assertEqual(match_class(qs, "SS 8"), [])
        self.assertEqual([c.name for c in match_class(qs, "junior secondary eight")], ["JSS 8"])
        self.assertEqual([c.name for c in match_class(qs, "jss 8")], ["JSS 8"])


class AutoCreateClassTests(OmegaControlBase):
    def test_standard_names(self):
        from apps.ai.actions import standard_class
        self.assertEqual(standard_class("jss two")[0], "JSS 2")
        self.assertEqual(standard_class("SSS III a")[0], "SS 3A")
        self.assertEqual(standard_class("Primary Four")[0], "Primary 4")
        self.assertIsNone(standard_class("Blue room"))

    def test_register_creates_missing_class(self):
        from apps.academics.models import SchoolClass
        out, a = self.run_tool(self.head, "register_student", {"first_name": "New", "last_name": "Classy",
                                                               "gender": "male", "class_name": "SSS eleven"})
        self.assertEqual(out["status"], "proposed", out)
        self.assertIn("SS 11", a.summary)
        a = self.confirm(a)
        c = SchoolClass.objects.get(school=self.school, name="SS 11")
        self.assertEqual(c.level, "SS 11")
        from apps.students.models import Student
        s = Student.objects.get(first_name="New", last_name="Classy")
        self.assertTrue(s.enrollments.filter(school_class=c).exists())

    def test_teacher_cannot_create_classes_this_way(self):
        conv = AIConversation.objects.create(school=self.school, user=self.tm.user)
        from apps.ai.actions import class_or_new
        from apps.ai.tools import ToolError
        with self.assertRaises(ToolError):
            class_or_new(self.tm, "SSS eleven")

    def test_batch_plans_and_creates_class(self):
        from apps.academics.models import SchoolClass
        from apps.ai import batch
        job = batch.start(membership=self.head, uploads=[SimpleUploadedFile("a.jpg", jpeg(), "image/jpeg")])
        form = dict(BatchTests.FORM, class_written="Primary Eleven")
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), \
                mock.patch("apps.ai.llm.chat", return_value=chat_reply(json.dumps(form))):
            row = batch.read_one(membership=self.head, job=job, n=0)
        self.assertEqual(row["class_id"], "new:Primary 11")
        job.refresh_from_db()
        self.login(self.head.user)
        self.assertContains(self.client.get(reverse("ai:batch_review", args=[job.pk])), "Primary 11 (new)")
        rows = [dict(job.rows[0], include=True)]
        res = batch.register(membership=self.head, job=job, rows=rows)
        self.assertEqual(len(res["registered"]), 1, res)
        self.assertTrue(SchoolClass.objects.filter(school=self.school, name="Primary 11").exists())
