"""0.12: the operations modules' new sections, overview dashboards, CSV reports and key flows."""
import datetime

from django.urls import reverse
from django.utils import timezone

from apps.academics.access import current_term
from apps.finance.models import Invoice
from apps.notifications.models import Notification
from apps.ops import models as M
from apps.ops.sections import MODULE_SECTIONS

from .test_learning import LearningBase


class OpsCompleteTests(LearningBase):
    def head(self):
        return self.school.memberships.get(is_head=True).user

    def test_every_section_overview_and_csv_load_for_the_head(self):
        self.login(self.head())
        for module, sections in MODULE_SECTIONS.items():
            r = self.client.get(reverse("ops:overview", args=[module]))
            self.assertEqual(r.status_code, 200, module)
            for sec in sections:
                r = self.client.get(reverse("ops:section", args=[module, sec.key]))
                self.assertEqual(r.status_code, 200, f"{module}/{sec.key}")
                csv = self.client.get(reverse("ops:section", args=[module, sec.key]) + "?export=csv")
                self.assertEqual(csv.status_code, 200, f"{module}/{sec.key} csv")
                self.assertIn("text/csv", csv["Content-Type"])

    def test_every_role_loads_every_module_without_errors(self):
        from apps.growth.models import DemoLogin
        for d in DemoLogin.objects.filter(school=self.school):
            self.login(d.user)
            for module, sections in MODULE_SECTIONS.items():
                for url in [reverse("ops:overview", args=[module])] + [
                        reverse("ops:section", args=[module, s.key]) for s in sections]:
                    code = self.client.get(url).status_code
                    self.assertIn(code, (200, 302, 403, 404), f"{d.role_label} → {url} gave {code}")

    def post(self, module, key, data):
        return self.client.post(reverse("ops:section", args=[module, key]), data)

    def act(self, module, key, obj, name, note=""):
        return self.client.post(reverse("ops:action", args=[module, key, obj.pk, name]), {"note": note})

    def test_exeat_flow_tells_parents(self):
        self.login(self.head())
        today = timezone.localdate()
        self.post("boarding", "exeats", {"student": self.student.admission_number, "leaving_on": today,
                                         "returning_on": today + datetime.timedelta(days=2), "reason": "Wedding",
                                         "collected_by": "Mother"})
        e = M.Exeat.objects.get(student=self.student)
        self.act("boarding", "exeats", e, "approve")
        self.act("boarding", "exeats", e, "out")
        e.refresh_from_db()
        self.assertEqual(e.status, "out")
        self.assertTrue(Notification.objects.filter(user=self.parent, title__contains="has left").exists())
        self.act("boarding", "exeats", e, "in")
        self.assertTrue(Notification.objects.filter(user=self.parent, title__contains="is back").exists())

    def test_transport_fee_billed_once_per_term(self):
        self.login(self.head())
        route = M.Route.objects.filter(school=self.school).first()
        M.TransportAssignment.objects.filter(student=self.student).update(active=False)
        M.TransportAssignment.objects.create(school=self.school, student=self.student, route=route)
        self.post("transport", "fees", {"route": route.pk, "amount_kobo": "15000"})
        fee = M.TransportFee.objects.get(route=route)
        self.assertEqual(fee.amount_kobo, 1500000)
        inv = Invoice.objects.get(student=self.student, term=current_term(self.school))
        before = inv.total_kobo
        self.act("transport", "fees", fee, "bill")
        inv.refresh_from_db()
        self.assertEqual(inv.total_kobo - before, 1500000)
        self.act("transport", "fees", fee, "bill")  # second time: refused
        inv.refresh_from_db()
        self.assertEqual(inv.total_kobo - before, 1500000)

    def test_preventive_maintenance_and_unsafe_inspection(self):
        self.login(self.head())
        today = timezone.localdate()
        self.post("facilities", "preventive", {"title": "Service generator", "every_days": "30", "next_due": today})
        t = M.PreventiveTask.objects.get(title="Service generator")
        self.assertContains(self.client.get(reverse("ops:overview", args=["facilities"])), "due now")
        self.act("facilities", "preventive", t, "done")
        t.refresh_from_db()
        self.assertEqual(t.next_due, today + datetime.timedelta(days=30))
        self.post("facilities", "inspections", {"area": "Chemistry lab gas taps", "inspected_on": today,
                                                "rating": "unsafe", "findings": "Leaking tap"})
        self.assertTrue(Notification.objects.filter(title__startswith="Unsafe: Chemistry").exists())

    def test_reservation_ready_tells_student(self):
        self.login(self.head())
        book = M.Book.objects.filter(school=self.school).first()
        for _ in range(book.available):
            M.Loan.objects.create(school=self.school, book=book, borrower=self.head(),
                                  borrowed_on=timezone.localdate(), due_on=timezone.localdate())
        self.post("library", "reservations", {"book": book.pk, "student": self.student.admission_number})
        r = M.Reservation.objects.get(book=book)
        M.Loan.objects.filter(book=book).update(returned_on=timezone.localdate())
        self.act("library", "reservations", r, "ready")
        self.assertTrue(Notification.objects.filter(user=self.student_user, title__contains="ready to collect").exists())

    def test_reviews_visible_to_the_staff_member_only(self):
        self.login(self.head())
        self.post("hr", "reviews", {"staff": self.teacher.pk, "period": "First term", "rating": "4",
                                    "strengths": "Punctual", "improvements": "", "goals": ""})
        self.assertTrue(M.PerformanceReview.objects.filter(staff=self.teacher).exists())
        self.login(self.teacher)
        page = self.client.get(reverse("ops:section", args=["hr", "reviews"]))
        self.assertContains(page, "Punctual")
        self.login(self.other_cs.teacher)
        if self.other_cs.teacher_id != self.teacher.pk:
            self.assertNotContains(self.client.get(reverse("ops:section", args=["hr", "reviews"])), "Punctual")

    def test_complaint_escalation_and_budget(self):
        self.login(self.teacher)
        self.post("complaints", "complaints", {"subject": "Leaking roof", "category": "facilities", "body": "JSS1A"})
        c = M.Complaint.objects.get(subject="Leaking roof")
        self.login(self.head())
        self.act("complaints", "complaints", c, "assign")
        self.act("complaints", "complaints", c, "escalate", "Urgent before rains")
        c.refresh_from_db()
        self.assertEqual(c.assigned_to, self.head())
        self.assertIsNotNone(c.escalated_at)
        self.post("procurement", "budgets", {"name": "ICT", "period": "2026/27", "amount_kobo": "100000"})
        b = M.Budget.objects.get(name="ICT")
        M.PurchaseRequest.objects.create(school=self.school, title="Laptops", items="2", estimated_kobo=12000000,
                                         status="approved", budget=b, requested_by=self.teacher)
        self.assertContains(self.client.get(reverse("ops:section", args=["procurement", "budgets"])), "Over by")
