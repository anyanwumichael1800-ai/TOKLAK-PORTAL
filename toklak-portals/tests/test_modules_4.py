"""0.14: School Connect (voice notes, requests, search, settings), custom & scheduled reports, Omega files /
workspaces / tasks, subscription downgrades & add-ons, integrations health, academic settings & data export."""
import datetime
import io
import zipfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.accounts import twofactor
from apps.connect.models import ConnectSettings, Conversation, Message, MessageAttachment, Participant
from apps.core.models import AuditLog, IntegrationEvent
from apps.notifications.models import Notification
from apps.reports.models import ReportSchedule, SavedReport

from .test_learning import LearningBase

WEBM = b"\x1aE\xdf\xa3" + b"\x00" * 600


class Modules4Tests(LearningBase):
    def head(self):
        return self.school.memberships.get(is_head=True).user

    def test_connect_requests_voice_search_settings(self):
        # teacher screens first messages from parents
        self.login(self.teacher)
        self.client.post(reverse("connect:settings"), {"read_receipts": "1", "message_requests": "1"})
        self.assertTrue(ConnectSettings.objects.get(user=self.teacher).message_requests)
        self.login(self.parent)
        self.client.post(reverse("connect:new"), {"to": self.teacher.pk, "body": "Good morning, about homework"})
        convo = Conversation.objects.filter(participants__user=self.parent).filter(participants__user=self.teacher).get()
        self.assertEqual(Participant.objects.get(conversation=convo, user=self.teacher).request_status, "pending")
        self.assertTrue(Notification.objects.filter(user=self.teacher, title__startswith="Message request").exists())
        # voice note
        self.client.post(reverse("connect:conversation", args=[convo.pk]),
                         {"body": "", "voice": SimpleUploadedFile("voice-note.webm", WEBM, "audio/webm")})
        att = MessageAttachment.objects.get(message__conversation=convo, is_voice=True)
        self.assertEqual(att.file.kind, "audio")
        self.assertEqual(self.client.get(reverse("file", args=[att.file_id])).status_code, 200)
        self.login(self.teacher)
        self.assertNotContains(self.client.get(reverse("connect:home")), "about homework")
        self.assertContains(self.client.get(reverse("connect:requests")), "about homework")
        p = Participant.objects.get(conversation=convo, user=self.teacher)
        self.client.post(reverse("connect:requests"), {"p": p.pk, "action": "accept"})
        self.assertEqual(Participant.objects.get(pk=p.pk).request_status, "")
        self.assertContains(self.client.get(reverse("connect:search") + "?q=homework"), "about homework")
        # someone else can't find it
        self.login(self.student_user)
        self.assertNotContains(self.client.get(reverse("connect:search") + "?q=homework"), "about homework")

    def test_declined_request_blocks_sender(self):
        self.login(self.teacher)
        self.client.post(reverse("connect:settings"), {"message_requests": "1"})
        self.login(self.parent)
        self.client.post(reverse("connect:new"), {"to": self.teacher.pk, "body": "Hello"})
        convo = Conversation.objects.filter(participants__user=self.parent).filter(participants__user=self.teacher).get()
        self.login(self.teacher)
        p = Participant.objects.get(conversation=convo, user=self.teacher)
        self.client.post(reverse("connect:requests"), {"p": p.pk, "action": "decline"})
        self.login(self.parent)
        self.client.post(reverse("connect:conversation", args=[convo.pk]), {"body": "Hello again"})
        self.assertFalse(Message.objects.filter(body="Hello again").exists())

    def test_custom_and_scheduled_reports(self):
        head = self.head()
        self.login(head)
        self.client.post(reverse("reports:custom"), {"name": "Board pack", "keys": ["students", "attendance", "nope"]})
        rep = SavedReport.objects.get(name="Board pack")
        self.assertEqual(rep.keys, ["students", "attendance"])
        page = self.client.get(reverse("reports:saved", args=[rep.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertIn("text/csv", self.client.get(reverse("reports:saved", args=[rep.pk]) + "?export=csv")["Content-Type"])
        self.client.post(reverse("reports:saved", args=[rep.pk]), {"action": "schedule", "frequency": "weekly",
                                                                    "recipients": [self.teacher.pk]})
        sch = ReportSchedule.objects.get(report=rep)
        from apps.reports.scheduled import send_due_reports
        monday = timezone.localdate() - datetime.timedelta(days=timezone.localdate().weekday())
        with mock.patch("apps.core.email.send_email", return_value=True) as send:
            n = send_due_reports(today=monday)
            self.assertEqual(send_due_reports(today=monday), 0)  # once per day
        self.assertGreaterEqual(n, 1)
        self.assertIn(head.email, [c.args[0] for c in send.call_args_list])
        # a parent can't open it
        self.login(self.parent)
        self.assertNotEqual(self.client.get(reverse("reports:saved", args=[rep.pk])).status_code, 200)

    def test_omega_reads_spreadsheets_and_pdfs_and_plans(self):
        from apps.ai import files_reader
        csv_up = SimpleUploadedFile("fees.csv", b"Name,Paid\nAda,5000\nTobi,7000\n", "text/csv")
        text, engine = files_reader.read_any(csv_up)
        self.assertIn("2 data rows", text)
        self.assertIn("total 12,000.00", text)
        from pypdf import PdfWriter
        w = PdfWriter()
        w.add_blank_page(200, 200)
        buf = io.BytesIO()
        w.write(buf)
        with self.assertRaises(files_reader.ReadError):  # a blank page has no text
            files_reader.read_any(SimpleUploadedFile("scan.pdf", buf.getvalue(), "application/pdf"))
        from apps.ai.services import plan_lines
        self.assertEqual(plan_lines("Plan:\n1. Book the hall\n2. **Send** invites\n- Buy chairs\nThanks"),
                         ["Book the hall", "Send invites", "Buy chairs"])
        self.login(self.teacher)
        self.client.post(reverse("ai:workspaces"), {"name": "SS2 Chemistry", "notes": "Keep answers short"})
        from apps.ai.models import AIConversation, AIMessage, AITaskList, AIWorkspace
        ws = AIWorkspace.objects.get(user=self.teacher)
        conv = AIConversation.objects.create(school=self.school, user=self.teacher, workspace=ws, title="Plan")
        msg = AIMessage.objects.create(school=self.school, conversation=conv, role="assistant",
                                       content="1. Prepare questions\n2. Book the lab")
        self.client.post(reverse("ai:tasks"), {"action": "from_message", "message": msg.pk})
        tl = AITaskList.objects.get(user=self.teacher)
        self.assertEqual(tl.tasks.count(), 2)
        t = tl.tasks.first()
        self.client.post(reverse("ai:tasks"), {"action": "toggle", "task": t.pk})
        self.assertIsNotNone(tl.tasks.get(pk=t.pk).done_at)
        self.assertContains(self.client.get(reverse("ai:home") + f"?ws={ws.pk}"), "SS2 Chemistry")

    def test_downgrade_at_period_end_and_addon_credits(self):
        from apps.billing import services as billing
        from apps.billing.models import AddOn, Plan, SchoolAddOn, SchoolSubscription
        sub = billing.subscription(self.school)
        top = sub.plan
        cheap = Plan.objects.create(code="basic-x", name="Basic X", scope=Plan.SCHOOL, price_monthly_kobo=0,
                                    modules=["students"], ai_credits_monthly=5)
        if top.price_monthly_kobo == 0:
            Plan.objects.filter(pk=top.pk).update(price_monthly_kobo=1000000)
        self.login(self.head())
        self.client.post(reverse("billing:home"), {"action": "downgrade", "plan": cheap.code})
        sub.refresh_from_db()
        self.assertEqual(sub.next_plan, cheap)
        self.assertEqual(sub.plan, top)  # nothing changes before the period ends
        SchoolSubscription.objects.filter(pk=sub.pk).update(period_end=timezone.localdate() - datetime.timedelta(days=1))
        self.assertEqual(billing.apply_plan_changes(), 1)
        sub.refresh_from_db()
        self.assertEqual((sub.plan, sub.next_plan), (cheap, None))
        a = AddOn.objects.create(code="cr-100", name="100 credits", kind="ai_credits", value=100, price_kobo=500000)
        before = billing.credits_status(self.head(), self.school)["school_allow"]
        SchoolAddOn.objects.create(school=self.school, addon=a, starts_on=timezone.localdate(),
                                   ends_on=timezone.localdate() + datetime.timedelta(days=29))
        self.assertEqual(billing.credits_status(self.head(), self.school)["school_allow"], before + 100)

    def test_integrations_health_and_settings_export(self):
        head = self.head()
        self.login(head)
        page = self.client.get(reverse("accounts:integrations"))
        self.assertContains(page, "Usage, last 30 days")
        head.is_platform_admin = True
        head.save(update_fields=["is_platform_admin"])
        import os
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgres://x"}):
            self.client.post(reverse("accounts:integrations"), {"provider": "supabase_db"})
        e = IntegrationEvent.objects.get(provider="supabase_db")
        self.assertTrue(e.ok)
        self.assertContains(self.client.get(reverse("accounts:integrations")), "Verified")
        head.is_platform_admin = False
        head.save(update_fields=["is_platform_admin"])
        # academic settings
        self.client.post(reverse("accounts:academic_settings"), {"attendance_edit_days": "5",
                                                                 "admission_number_prefix": "BFA/"})
        self.school.refresh_from_db()
        self.assertEqual((self.school.attendance_edit_days, self.school.admission_number_prefix), (5, "BFA/"))
        # export needs two-step sign-in
        self.assertContains(self.client.get(reverse("accounts:data_management")), "two-step sign-in")
        r = self.client.post(reverse("accounts:export_data"))
        self.assertEqual(r.status_code, 302)
        twofactor.enable(head, twofactor.new_secret())
        r = self.client.post(reverse("accounts:export_data"))
        self.assertEqual(r["Content-Type"], "application/zip")
        names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
        self.assertIn("students.csv", names)
        self.assertIn("payments.csv", names)
        self.assertTrue(AuditLog.objects.filter(action="settings.data_exported").exists())
        self.login(self.teacher)
        self.assertEqual(self.client.post(reverse("accounts:export_data")).status_code, 403)


class EveryRoleLoadsAllNewPagesTests(LearningBase):
    def test_no_page_crashes_for_any_role(self):
        from apps.growth.models import DemoLogin
        names = ["activities:media", "activities:reports", "events:calendar", "attendance:analytics",
                 "attendance:settings", "notifications:deliveries", "notifications:rules", "notifications:templates",
                 "connect:search", "connect:requests", "connect:settings", "reports:custom", "ai:workspaces",
                 "ai:tasks", "billing:home", "accounts:integrations", "accounts:academic_settings",
                 "accounts:data_management", "finance:claims", "finance:ledger", "finance:reconcile",
                 "store:shop", "store:orders", "store:reports", "learning:curriculum", "learning:materials",
                 "learning:lessons", "learning:my_progress", "learning:analytics"]
        for d in DemoLogin.objects.filter(school=self.school):
            self.login(d.user)
            for n in names:
                code = self.client.get(reverse(n)).status_code
                self.assertIn(code, (200, 302, 403, 404), f"{d.role_label} → {n} gave {code}")


class IphonePhotoTests(LearningBase):
    def test_heic_student_photo_uploads(self):
        import io

        import pillow_heif
        from PIL import Image
        pillow_heif.register_heif_opener()
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), "red").save(buf, format="HEIF")
        self.login(self.school.memberships.get(is_head=True).user)
        self.client.post(reverse("students:photo", args=[self.student.pk]),
                         {"photo": SimpleUploadedFile("IMG_0001.HEIC", buf.getvalue(), "image/heic")})
        self.student.refresh_from_db()
        self.assertIsNotNone(self.student.photo_id)
        self.assertEqual(self.student.photo.content_type, "image/jpeg")


class AnyUploadTests(LearningBase):
    def head(self):
        return self.school.memberships.get(is_head=True).user

    def test_video_becomes_student_photo(self):
        import os
        self.login(self.head())
        for path in ("/tmp/clip.mp4", "/tmp/clip.mov"):
            if not os.path.exists(path):
                continue
            with open(path, "rb") as fh:
                self.client.post(reverse("students:photo", args=[self.student.pk]),
                                 {"photo": SimpleUploadedFile(os.path.basename(path), fh.read(), "video/mp4")})
            self.student.refresh_from_db()
            self.assertIsNotNone(self.student.photo_id, path)
            self.assertEqual(self.student.photo.content_type, "image/jpeg")

    def test_rubbish_is_refused_kindly(self):
        self.login(self.head())
        r = self.client.post(reverse("students:photo", args=[self.student.pk]),
                             {"photo": SimpleUploadedFile("notes.txt", b"hello there", "text/plain")}, follow=True)
        self.assertContains(r, "couldn&#x27;t get a picture out of that file")

    def test_documents_accept_office_and_video(self):
        import io

        from openpyxl import Workbook
        wb = Workbook()
        buf = io.BytesIO()
        wb.save(buf)
        self.login(self.head())
        url = reverse("records:student", args=[self.student.pk])
        self.client.post(url, {"action": "document", "kind": "other", "title": "Fees sheet",
                               "file": SimpleUploadedFile("fees.xlsx", buf.getvalue())})
        from apps.records.models import StudentDocument
        d = StudentDocument.objects.get(title="Fees sheet")
        self.assertEqual(d.file.kind, "doc")
        r = self.client.get(reverse("file", args=[d.file_id]))
        self.assertIn("attachment", r["Content-Disposition"])  # office files always download, never open inline
        import os
        if os.path.exists("/tmp/clip.mp4"):
            with open("/tmp/clip.mp4", "rb") as fh:
                self.client.post(url, {"action": "document", "kind": "other", "title": "Sports day video",
                                       "file": SimpleUploadedFile("clip.mp4", fh.read())})
            self.assertEqual(StudentDocument.objects.get(title="Sports day video").file.kind, "video")


class SupabaseKeyTests(LearningBase):
    def test_new_secret_key_goes_on_apikey_only(self):
        from apps.core.files import supabase_headers
        self.assertEqual(supabase_headers("sb_secret_abc"), {"apikey": "sb_secret_abc"})
        self.assertEqual(supabase_headers("eyJhbGc.x.y")["Authorization"], "Bearer eyJhbGc.x.y")

    def test_supabase_reason_is_shown(self):
        from unittest import mock

        from apps.core.files import FileRejected, SupabaseStorage
        resp = mock.Mock(status_code=400, text='{"statusCode":"403","error":"Unauthorized","message":"Invalid JWT"}')
        resp.json.return_value = {"statusCode": "403", "error": "Unauthorized", "message": "Invalid JWT"}
        env = {"SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_abc"}
        with mock.patch.dict("os.environ", env), mock.patch("apps.core.files.requests.post", return_value=resp) as post:
            with self.assertRaises(FileRejected) as cm:
                SupabaseStorage()._save("a/b.jpg", SimpleUploadedFile("b.jpg", b"x", "image/jpeg"))
        self.assertIn("refused the storage key", str(cm.exception))
        self.assertIn("Invalid JWT", str(cm.exception))
        self.assertNotIn("Authorization", post.call_args.kwargs["headers"])
        self.assertEqual(post.call_args.kwargs["headers"]["Content-Type"], "image/jpeg")


class VisionFallbackTests(LearningBase):
    def _photo(self):
        import io

        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (50, 50), "red").save(buf, "JPEG")
        return SimpleUploadedFile("p.jpg", buf.getvalue(), "image/jpeg")

    def test_google_refusal_falls_back_to_openai(self):
        from unittest import mock

        from apps.ai import vision
        env = {"GOOGLE_CLOUD_VISION_API_KEY": "k", "OPENAI_API_KEY": "o"}
        with mock.patch.dict("os.environ", env), \
                mock.patch.object(vision, "_google", side_effect=vision.VisionError("Permission denied")), \
                mock.patch.object(vision, "_openai", return_value="A red square") as oa:
            text, engine = vision.read_document(self._photo())
        self.assertEqual((text, engine), ("A red square", "OpenAI"))
        oa.assert_called_once()

    def test_google_refusal_without_openai_shows_reason(self):
        from unittest import mock

        from apps.ai import vision
        with mock.patch.dict("os.environ", {"GOOGLE_CLOUD_VISION_API_KEY": "k", "OPENAI_API_KEY": ""}), \
                mock.patch.object(vision, "_google", side_effect=vision.VisionError("Permission denied")):
            with self.assertRaises(vision.VisionError):
                vision.read_document(self._photo())


class HandwritingReadTests(VisionFallbackTests):
    def test_openai_gets_google_hint_high_detail_and_vision_model(self):
        from unittest import mock

        from apps.ai import vision
        env = {"GOOGLE_CLOUD_VISION_API_KEY": "k", "OPENAI_API_KEY": "o", "OPENAI_VISION_MODEL": ""}
        with mock.patch.dict("os.environ", env), mock.patch.object(vision, "_google", return_value="OWOLABI"), \
                mock.patch("apps.ai.llm.chat", return_value={"message": {"content": "1. Name: Owolabi"}}) as chat:
            text, engine = vision.read_document(self._photo())
        self.assertEqual(engine, "OpenAI")
        args, kwargs = chat.call_args
        self.assertEqual(kwargs["model"], "gpt-4o")
        content = args[0][0]["content"]
        self.assertIn("OWOLABI", content[0]["text"])
        self.assertEqual(content[1]["image_url"]["detail"], "high")

    def test_vision_model_unavailable_falls_back_to_normal_model(self):
        from unittest import mock

        from apps.ai import llm, vision
        calls = []

        def fake(msgs, tools=None, model=None, timeout=60):
            calls.append(model)
            if model:
                raise llm.LLMError("model not found")
            return {"message": {"content": "read"}}
        with mock.patch.dict("os.environ", {"GOOGLE_CLOUD_VISION_API_KEY": "", "OPENAI_API_KEY": "o"}), \
                mock.patch("apps.ai.llm.chat", side_effect=fake):
            self.assertEqual(vision.read_document(self._photo())[0], "read")
        self.assertEqual(calls, ["gpt-4o", None])


class EmergencyContactAndAdmissionYearTests(LearningBase):
    def head(self):
        return self.school.memberships.get(is_head=True)

    def test_split_phones(self):
        from apps.students.services import split_phones
        self.assertEqual(split_phones("08154832278 or 08080342688"), ["08154832278", "08080342688"])
        self.assertEqual(split_phones("0815 483 2278"), ["08154832278"])

    def test_omega_saves_emergency_numbers_as_guardian(self):
        from apps.ai import actions
        m = self.head()
        p = actions.register_student(m, first_name="Eniola", middle_name="Deborah", last_name="Owolabi",
                                     gender="female", date_of_birth="2015-12-10", admission_year=2026,
                                     address="No 1 Bello Owolabi Street", guardian_name="Mr & Mrs Owolabi",
                                     guardian_phone="08154832278 or 08080342688")
        args = p["args"]
        self.assertIn("emergency contact", str(p))
        out = actions.run_register_student(m, args)
        from apps.students.models import Student
        s = Student.objects.get(first_name="Eniola", last_name="Owolabi")
        self.assertEqual(s.admission_year, 2026)
        self.assertEqual(s.address, "No 1 Bello Owolabi Street")
        link = s.guardian_links.select_related("guardian").get()
        self.assertTrue(link.is_emergency_contact and link.is_primary)
        self.assertEqual((link.guardian.phone, link.guardian.phone_2), ("08154832278", "08080342688"))
        self.assertIn("Registered", out["message"])

    def test_register_form_uses_admission_year(self):
        self.login(self.head().user)
        r = self.client.get(reverse("students:create"))
        self.assertContains(r, "Admission year")
        self.assertNotContains(r, "Admission date")
        r = self.client.get(reverse("students:detail", args=[self.student.pk]))
        self.assertContains(r, "Admission year")


class OmegaPromptGuideTests(LearningBase):
    def test_attach_choices_follow_the_role(self):
        self.login(self.school.memberships.get(is_head=True).user)
        r = self.client.get("/app/")
        self.assertContains(r, "What should Omega do with this file?")
        for label in ("Register a student", "Record a fee payment", "Just read it"):
            self.assertContains(r, label)
        self.login(self.teacher)
        r = self.client.get("/app/")
        if b"ai-dock" in r.content:
            self.assertContains(r, "Just read it")
            self.assertNotContains(r, "Record a fee payment")

    def test_rules_and_guide_examples(self):
        from apps.ai import knowledge, prompts
        self.assertIn("emergency contact number", prompts.FILE_RULES)
        m = self.school.memberships.get(is_head=True)
        out = knowledge.app_guide(m, "how do I ask Omega to register a child from a form")
        self.assertIn("Register a student", out["example_prompts"]["when_attaching_a_file"])
        self.assertIn("attached files / forms", out["example_prompts"]["by_area"])

    def test_system_prompt_has_file_rule(self):
        from apps.ai.services import system_prompt
        sp = system_prompt(self.school.memberships.get(is_head=True))
        self.assertIn("FILES THE USER ATTACHES", sp)
        self.assertIn("never create a duplicate", sp)
