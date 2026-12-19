"""0.13 Academics: curriculum, learning materials, online lessons, progress, analytics."""
import datetime

from django.urls import reverse
from django.utils import timezone

from apps.academics.access import current_term
from apps.learning.models import Material, OnlineLesson, SchemeWeek
from apps.notifications.models import Notification

from .test_learning import LearningBase, png


class AcademicsMoreTests(LearningBase):
    def test_curriculum_plan_and_coverage(self):
        term = current_term(self.school)
        self.login(self.teacher)
        url = reverse("learning:curriculum")
        q = f"?term={term.pk}&class={self.cls.pk}&subject={self.subject.pk}"
        self.client.post(url + q, {"action": "save", "term": term.pk, "school_class": self.cls.pk,
                                   "subject": self.subject.pk, "topic1": "Number bases", "topic2": "Fractions"})
        self.assertEqual(SchemeWeek.objects.filter(school_class=self.cls, subject=self.subject).count(), 2)
        w = SchemeWeek.objects.get(week=1, school_class=self.cls, subject=self.subject)
        self.client.post(url + q, {"action": "covered", "week": w.pk, "term": term.pk, "school_class": self.cls.pk,
                                   "subject": self.subject.pk})
        self.assertIsNotNone(SchemeWeek.objects.get(pk=w.pk).covered_on)
        page = self.client.get(url + f"?term={term.pk}")
        self.assertContains(page, "1 of 2")
        # another class's subject can't be edited
        oc = self.other_cs
        from apps.academics.access import teacher_class_ids
        if oc.teacher_id != self.teacher.pk:
            r = self.client.post(url, {"action": "save", "term": term.pk, "school_class": oc.school_class_id,
                                       "subject": oc.subject_id, "topic1": "X"})
            self.assertEqual(r.status_code, 403)

    def test_materials_and_lessons_reach_the_class(self):
        self.login(self.teacher)
        self.client.post(reverse("learning:materials"), {"school_class": self.cls.pk, "subject": self.subject.pk,
                                                         "title": "Fractions notes", "kind": "note", "file": png()})
        m = Material.objects.get(title="Fractions notes")
        start = (timezone.localtime() + datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        self.client.post(reverse("learning:lessons"), {"school_class": self.cls.pk, "subject": self.subject.pk,
                                                       "title": "Revision", "starts_at": start, "minutes": "40",
                                                       "join_link": "https://meet.google.com/abc-defg-hij"})
        self.assertTrue(OnlineLesson.objects.filter(title="Revision").exists())
        self.assertTrue(Notification.objects.filter(user=self.parent, title__contains="Online").exists())
        for user in (self.student_user, self.parent):
            self.login(user)
            self.assertContains(self.client.get(reverse("learning:materials")), "Fractions notes")
            self.assertEqual(self.client.get(reverse("file", args=[m.file_id])).status_code, 200)
            self.assertContains(self.client.get(reverse("learning:lessons")), "meet.google.com")
        # a parent of a child in another class can't open the file
        other_parent = None
        from apps.familylink.models import GuardianRelationship
        link = (GuardianRelationship.objects.filter(school=self.school, guardian__user__isnull=False)
                .exclude(student__enrollments__school_class=self.cls).select_related("guardian__user").first())
        if link:
            self.login(link.guardian.user)
            self.assertEqual(self.client.get(reverse("file", args=[m.file_id])).status_code, 404)

    def test_progress_and_analytics(self):
        self.login(self.student_user)
        page = self.client.get(reverse("learning:my_progress"))
        self.assertContains(page, "Average")  # the demo publishes JSS 1A results
        self.login(self.parent)
        self.assertEqual(self.client.get(reverse("learning:my_progress")).status_code, 200)
        self.assertEqual(self.client.get(reverse("learning:progress", args=[self.student.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("learning:progress", args=[self.classmate.pk])).status_code, 404)
        head = self.school.memberships.get(is_head=True).user
        self.login(head)
        page = self.client.get(reverse("learning:analytics"))
        self.assertContains(page, "Pass rate")
        self.login(self.parent)
        self.assertEqual(self.client.get(reverse("learning:analytics")).status_code, 403)
