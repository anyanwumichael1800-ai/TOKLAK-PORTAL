"""Removing TEST students: Head Admin only, only students without real records, typed count to confirm."""
from django.urls import reverse

from apps.students import cleanup
from apps.students.models import Student

from .test_learning import LearningBase


class RemoveTestStudentsTests(LearningBase):
    def setUp(self):
        self.head = self.school.memberships.get(is_head=True)

    def _new(self, first="Test", parent=True):
        from apps.students import services as stu
        s = stu.register_student(school=self.school, data={"first_name": first, "last_name": "Pupil",
                                                           "gender": "male"})
        if parent:
            stu.add_first_guardian(student=s, name=f"Parent of {first}", phone="08077770000" if first == "Test" else "")
        return s

    def test_only_students_without_history_are_removed(self):
        from apps.familylink.models import Guardian
        t = self._new()
        self.assertEqual(cleanup.history_of(t), [])
        self.assertTrue(cleanup.history_of(self.student))  # the demo student is real (login, attendance...)
        removed, kept = cleanup.remove(membership=self.head, student_ids=[t.pk, self.student.pk], typed_count="2")
        self.assertEqual(len(removed), 1)
        self.assertEqual(len(kept), 1)
        self.assertFalse(Student.objects.filter(pk=t.pk).exists())
        self.assertTrue(Student.objects.filter(pk=self.student.pk).exists())
        self.assertFalse(Guardian.objects.filter(full_name="Parent of Test").exists())

    def test_typed_count_and_head_only(self):
        t = self._new("Typed")
        with self.assertRaises(cleanup.CleanupError):
            cleanup.remove(membership=self.head, student_ids=[t.pk], typed_count="2")
        with self.assertRaises(cleanup.CleanupError):
            cleanup.remove(membership=self.tm, student_ids=[t.pk], typed_count="1")
        self.assertTrue(Student.objects.filter(pk=t.pk).exists())

    def test_page_flow_and_permissions(self):
        t = self._new("Paged")
        self.login(self.head.user)
        r = self.client.get(reverse("students:remove_test") + "?since=today")
        self.assertContains(r, "Paged Pupil")
        self.assertContains(self.client.get(reverse("students:list")), "Remove test students")
        self.client.post(reverse("students:remove_test"), {"ids": [t.pk], "confirm": "1", "since": "today"})
        self.assertFalse(Student.objects.filter(pk=t.pk).exists())
        self.login(self.teacher)
        self.assertEqual(self.client.get(reverse("students:remove_test")).status_code, 403)

    def test_omega_opens_the_page(self):
        from apps.ai import tools
        out = tools.TOOLS["remove_test_students"]["fn"](self.head, added="today")
        self.assertTrue(out["_navigate"].startswith(reverse("students:remove_test")))
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["remove_test_students"]["fn"](self.tm)

    def test_attendance_blocks_removal(self):
        import datetime

        from apps.attendance.models import AttendanceRecord
        t = self._new("Present", parent=False)
        AttendanceRecord.objects.create(school=self.school, student=t, school_class=self.cls,
                                        date=datetime.date(2026, 11, 2), status="present")
        self.assertIn("attendance", " ".join(cleanup.history_of(t)).lower())

    def test_id_card_and_pickup_pass_do_not_block(self):
        from apps.clocking.services import card_for
        t = self._new("Carded", parent=False)
        card_for(t)
        self.assertEqual(cleanup.history_of(t), [])
