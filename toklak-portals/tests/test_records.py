"""Student behaviour/discipline/documents, staff documents, departments, certificates and alumni emails."""
from unittest import mock

from django.urls import reverse
from django.utils import timezone

from apps.notifications.models import Notification
from apps.ops.models import AlumniProfile, Certificate
from apps.records.models import BehaviourNote, Department, DisciplineCase, StaffDocument, StudentDocument

from .test_learning import LearningBase, png


class RecordsTests(LearningBase):
    def head(self):
        return self.school.memberships.get(is_head=True).user

    def test_teacher_notes_behaviour_and_parents_see_shared_ones(self):
        self.login(self.teacher)
        url = reverse("records:student", args=[self.student.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"action": "behaviour", "kind": "positive", "category": "effort",
                               "note": "Helped a classmate", "share": "1"})
        self.client.post(url, {"action": "behaviour", "kind": "concern", "category": "punctuality",
                               "note": "Late twice"})
        self.assertEqual(BehaviourNote.objects.filter(student=self.student).count(), 2)
        self.assertTrue(Notification.objects.filter(user=self.parent, title__startswith="Well done").exists())
        # teachers can't record discipline or upload documents
        self.client.post(url, {"action": "discipline", "happened_on": timezone.localdate().isoformat(),
                               "what": "x", "disc_action": "warning"})
        self.assertFalse(DisciplineCase.objects.exists())
        self.login(self.parent)
        page = self.client.get(reverse("records:child"))
        self.assertContains(page, "Helped a classmate")
        self.assertNotContains(page, "Late twice")
        # a teacher of another class can't open this student
        if self.other_cs.teacher_id != self.teacher.pk:
            from apps.academics.access import teacher_class_ids
            if self.cls.pk not in teacher_class_ids(self.other_cs.teacher, self.school):
                self.login(self.other_cs.teacher)
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_head_records_discipline_and_documents(self):
        self.login(self.head())
        url = reverse("records:student", args=[self.student.pk])
        self.client.post(url, {"action": "discipline", "happened_on": timezone.localdate().isoformat(),
                               "what": "Fighting", "disc_action": "suspension", "days": "2", "informed": "1"})
        c = DisciplineCase.objects.get(student=self.student)
        self.assertEqual(c.days, 2)
        self.assertTrue(Notification.objects.filter(user=self.parent, title__startswith="Please contact").exists())
        self.client.post(url, {"action": "close", "case": c.pk, "outcome": "Apologised"})
        self.assertIsNotNone(DisciplineCase.objects.get(pk=c.pk).closed_at)
        self.client.post(url, {"action": "document", "kind": "birth", "title": "", "file": png()})
        d = StudentDocument.objects.get(student=self.student)
        self.assertEqual(self.client.get(reverse("file", args=[d.file_id])).status_code, 200)
        self.login(self.parent)  # parents can't open school documents
        self.assertEqual(self.client.get(reverse("file", args=[d.file_id])).status_code, 404)

    def test_staff_documents_and_departments(self):
        self.login(self.head())
        self.client.post(reverse("records:staff", args=[self.teacher.pk]), {"kind": "cv", "file": png()})
        d = StaffDocument.objects.get(staff=self.teacher)
        self.login(self.teacher)
        self.assertEqual(self.client.get(reverse("records:staff", args=[self.teacher.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("file", args=[d.file_id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("records:staff", args=[self.head().pk])).status_code, 403)
        self.login(self.head())
        self.client.post(reverse("records:departments"), {"name": "Sciences", "head": self.teacher.pk})
        self.assertEqual(Department.objects.get(name="Sciences").head, self.teacher)
        self.assertContains(self.client.get(reverse("records:departments")), "Sciences")

    def test_certificate_print_and_alumni_email(self):
        self.login(self.head())
        c = Certificate.objects.create(school=self.school, student=self.student, kind="award", title="Best in Maths",
                                       issued_on=timezone.localdate())
        page = self.client.get(reverse("ops:certificate_print", args=[c.pk]))
        self.assertContains(page, "Certificate of Award")
        self.assertContains(page, c.code)
        AlumniProfile.objects.create(school=self.school, student=self.classmate, graduation_year=2020,
                                     email="old@example.com", may_contact=True)
        AlumniProfile.objects.create(school=self.school, student=self.student, graduation_year=2020,
                                     email="no@example.com", may_contact=False)
        with mock.patch("apps.core.integrations.is_configured", return_value=True), \
                mock.patch("apps.core.email.send_email", return_value=True) as send:
            self.client.post(reverse("ops:alumni_message"), {"subject": "Reunion", "body": "Join us"})
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args[0][0], "old@example.com")
