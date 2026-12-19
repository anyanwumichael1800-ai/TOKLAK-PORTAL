"""Phase H: operations modules via the section framework."""
import datetime

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.familylink import services as fam
from apps.notifications.models import Notification
from apps.ops import models as M
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        self.year = ac.create_year(school=self.school, name="Y", start_date=TODAY - D(30), end_date=TODAY + D(300),
                                   make_current=True)
        self.ada = stu.register_student(school=self.school, data={"first_name": "Ada", "last_name": "Obi",
                                                                  "gender": "female"}, admission_number="A1")
        self.ben = stu.register_student(school=self.school, data={"first_name": "Ben", "last_name": "Eze",
                                                                  "gender": "male"}, admission_number="B1")
        self.teacher = user("t@a.ng", "Teacher")
        acc.join_with_teacher_code(self.teacher, self.school.teacher_join_code)

    def staff(self, email, key):
        u = user(email, key)
        inv = acc.create_invitation(actor_membership=self.hm, email=email,
                                    role=Role.objects.get(school=self.school, key=key))
        acc.accept_invitation(u, inv)
        return u

    def url(self, module, key):
        return reverse("ops:section", args=[module, key])

    def act(self, module, key, pk, name, note=""):
        return self.client.post(reverse("ops:action", args=[module, key, pk, name]), {"note": note})


class NavigationTests(Base):
    def test_every_ops_module_opens_for_head(self):
        from apps.ops.sections import MODULE_SECTIONS
        self.client.force_login(self.head)
        for module, sections in MODULE_SECTIONS.items():
            r = self.client.get(reverse("navigation:module", args=[module]))
            self.assertRedirects(r, reverse(f"ops:{module}"), msg_prefix=module)
            for s in sections:
                self.assertEqual(self.client.get(self.url(module, s.key)).status_code, 200, f"{module}/{s.key}")

    def test_parent_cannot_open_library(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("ops:transport")).status_code, 403)

    def test_new_roles_added_to_existing_schools(self):
        Role.objects.filter(school=self.school, key="nurse").delete()
        acc.sync_system_roles()
        nurse = Role.objects.get(school=self.school, key="nurse")
        self.assertTrue(nurse.permissions.filter(code="health.manage").exists())


class LibraryTests(Base):
    def test_lend_return_with_fine_and_copy_limit(self):
        lib = self.staff("lib@a.ng", "librarian")
        self.client.force_login(lib)
        self.client.post(self.url("library", "books"), {"title": "Things Fall Apart", "author": "Achebe",
                                                        "copies": "1"})
        book = M.Book.objects.get()
        r = self.client.post(self.url("library", "loans"), {"book": book.pk, "student": "a1"})
        self.assertRedirects(r, self.url("library", "loans"))
        loan = M.Loan.objects.get()
        self.assertEqual(loan.due_on, TODAY + D(14))
        r = self.client.post(self.url("library", "loans"), {"book": book.pk, "student": "B1"})
        self.assertContains(r, "No copies")
        M.Loan.objects.filter(pk=loan.pk).update(due_on=TODAY - D(3))
        self.act("library", "loans", loan.pk, "return")
        loan.refresh_from_db()
        self.assertEqual((loan.returned_on, loan.fine_kobo), (TODAY, 15000))
        self.assertEqual(book.available, 1)

    def test_need_one_borrower_and_school_scoped_student(self):
        lib = self.staff("lib@a.ng", "librarian")
        self.client.force_login(lib)
        book = M.Book.objects.create(school=self.school, title="X", copies=2)
        r = self.client.post(self.url("library", "loans"), {"book": book.pk})
        self.assertContains(r, "either a student or a staff borrower")
        h2 = user("h2@b.ng")
        s2 = acc.provision_school(name="Beta", head_user=h2)
        stu.register_student(school=s2, data={"first_name": "Q", "last_name": "Z", "gender": "male"},
                             admission_number="Z9")
        r = self.client.post(self.url("library", "loans"), {"book": book.pk, "student": "Z9"})
        self.assertContains(r, "No student with that admission number")

    def test_teacher_sees_catalogue_not_loans(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url("library", "books")).status_code, 200)
        self.assertEqual(self.client.get(self.url("library", "loans")).status_code, 404)
        self.assertEqual(self.client.post(self.url("library", "books"), {"title": "x", "copies": 1}).status_code, 403)


class HRTests(Base):
    def test_leave_flow(self):
        hr = self.staff("hr@a.ng", "hr_manager")
        self.client.force_login(self.teacher)
        self.client.post(self.url("hr", "leave"), {"kind": "sick", "start_date": TODAY.isoformat(),
                                                   "end_date": (TODAY + D(2)).isoformat(), "reason": "Flu"})
        req = M.LeaveRequest.objects.get()
        self.assertEqual(req.user, self.teacher)
        self.assertEqual(self.act("hr", "leave", req.pk, "approve").status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.status, "pending")  # teacher can't approve
        other = self.staff("lib@a.ng", "librarian")
        self.client.force_login(other)
        self.assertNotContains(self.client.get(self.url("hr", "leave")), "Flu")  # own only
        self.client.force_login(hr)
        self.assertContains(self.client.get(self.url("hr", "leave")), "Flu")
        self.act("hr", "leave", req.pk, "reject")
        req.refresh_from_db()
        self.assertEqual(req.status, "pending")  # reason required
        self.act("hr", "leave", req.pk, "approve", "Get well")
        req.refresh_from_db()
        self.assertEqual((req.status, req.decided_by), ("approved", hr))
        self.assertTrue(Notification.objects.filter(user=self.teacher, title__contains="approved").exists())

    def test_cannot_approve_own(self):
        from apps.ops import services as S
        from apps.ops.sections import MODULE_SECTIONS
        r = M.LeaveRequest.objects.create(school=self.school, user=self.head, kind="annual", start_date=TODAY,
                                          end_date=TODAY)
        sec = MODULE_SECTIONS["hr"][0]
        with self.assertRaises(S.OpsError):
            S.run_action(self.hm, sec, sec.actions[0], r, "", "hr")

    def test_parent_cannot_request_leave(self):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email="mum@a.ng")
        inv = acc.create_invitation(actor_membership=self.hm, email="mum@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        mum = user("mum@a.ng")
        acc.accept_invitation(mum, inv)
        self.client.force_login(mum)
        self.assertEqual(self.client.get(reverse("ops:hr")).status_code, 403)


class ProcurementFacilitiesTests(Base):
    def test_purchase_request_flow(self):
        sm = self.staff("store@a.ng", "store_manager")
        self.client.force_login(sm)
        self.client.post(self.url("procurement", "requests"), {"title": "Chalk", "items": "20 boxes",
                                                               "estimated_kobo": "15,000"})
        pr = M.PurchaseRequest.objects.get()
        self.assertEqual((pr.estimated_kobo, pr.requested_by), (1_500_000, sm))
        self.client.force_login(self.head)
        self.act("procurement", "requests", pr.pk, "received")
        pr.refresh_from_db()
        self.assertEqual(pr.status, "submitted")  # not available yet
        self.act("procurement", "requests", pr.pk, "approve")
        self.act("procurement", "requests", pr.pk, "ordered")
        self.act("procurement", "requests", pr.pk, "received")
        pr.refresh_from_db()
        self.assertEqual(pr.status, "received")

    def test_maintenance_ticket(self):
        self.client.force_login(self.teacher)
        self.client.post(self.url("facilities", "tickets"), {"title": "Broken fan", "location": "JSS1A",
                                                             "priority": "urgent"})
        t = M.MaintenanceTicket.objects.get()
        self.client.force_login(self.head)
        self.act("facilities", "tickets", t.pk, "done", "Replaced capacitor")
        t.refresh_from_db()
        self.assertEqual(t.status, "done")
        self.assertTrue(Notification.objects.filter(user=self.teacher, title__contains="Fixed").exists())


class RestrictedModuleTests(Base):
    def test_health_restricted_and_upsert(self):
        nurse = self.staff("nurse@a.ng", "nurse")
        self.client.force_login(nurse)
        self.client.post(self.url("health", "profiles"), {"student": "A1", "genotype": "AS", "allergies": "Peanuts"})
        self.client.post(self.url("health", "profiles"), {"student": "A1", "genotype": "AA"})
        self.assertEqual(M.HealthProfile.objects.get().genotype, "AA")
        # A principal can open Security (view) but sees nothing restricted, and never health.
        principal = self.staff("p@a.ng", "principal")
        self.client.force_login(principal)
        self.assertEqual(self.client.get(reverse("ops:health")).status_code, 403)
        page = self.client.get(reverse("ops:security"))
        self.assertContains(page, "Assembly point")  # emergency procedures: everyone with Security view (0.12)
        self.assertNotContains(page, "Check visitor in")      # the visitor log stays restricted
        self.assertEqual(self.client.get(reverse("ops:section", args=["security", "visitors"])).status_code, 404)

    def test_clinic_visit_notifies_guardian_without_details(self):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email="mum@a.ng")
        fam.link_guardian(student=self.ada, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.hm, email="mum@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        mum = user("mum@a.ng")
        acc.accept_invitation(mum, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        nurse = self.staff("nurse@a.ng", "nurse")
        self.client.force_login(nurse)
        self.client.post(self.url("health", "visits"), {"student": "A1", "complaint": "Malaria symptoms",
                                                        "sent_home": "on"})
        n = Notification.objects.get(user=mum, title__contains="clinic")
        self.assertNotIn("Malaria", n.title + n.body)

    def test_visitors(self):
        sec = self.staff("sec@a.ng", "security_officer")
        self.client.force_login(sec)
        self.client.post(self.url("security", "visitors"), {"name": "Mr Okafor", "purpose": "PTA"})
        v = M.Visitor.objects.get()
        self.assertIsNotNone(v.checked_in_at)
        self.act("security", "visitors", v.pk, "checkout")
        v.refresh_from_db()
        self.assertIsNotNone(v.checked_out_at)


class TransportBoardingClubsTests(Base):
    def test_transport_capacity_and_single_route(self):
        veh = M.Vehicle.objects.create(school=self.school, name="Bus 1", plate_number="LAG-1", capacity=1)
        r1 = M.Route.objects.create(school=self.school, name="Ikeja", vehicle=veh)
        r2 = M.Route.objects.create(school=self.school, name="Yaba")
        self.client.force_login(self.head)
        self.client.post(self.url("transport", "riders"), {"student": "A1", "route": r1.pk})
        self.assertContains(self.client.post(self.url("transport", "riders"), {"student": "B1", "route": r1.pk}),
                            "full")
        self.assertContains(self.client.post(self.url("transport", "riders"), {"student": "A1", "route": r2.pk}),
                            "already on a route")

    def test_boarding_gender_capacity(self):
        h = M.House.objects.create(school=self.school, name="Queen", gender="female")
        room = M.Room.objects.create(school=self.school, house=h, name="R1", beds=1)
        self.client.force_login(self.head)
        self.assertContains(self.client.post(self.url("boarding", "beds"), {"student": "B1", "room": room.pk}),
                            "girls house")
        self.client.post(self.url("boarding", "beds"), {"student": "A1", "room": room.pk})
        self.assertEqual(room.occupied, 1)

    def test_clubs(self):
        club = M.Club.objects.create(school=self.school, name="Chess")
        self.client.force_login(self.head)
        self.client.post(self.url("clubs", "members"), {"club": club.pk, "student": "A1"})
        self.assertContains(self.client.post(self.url("clubs", "members"), {"club": club.pk, "student": "A1"}),
                            "already exists")
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(self.url("clubs", "clubs")), "Chess")


class CertificateComplaintTests(Base):
    def test_certificate_verify_and_revoke(self):
        self.client.force_login(self.head)
        self.client.post(self.url("certificates", "certificates"), {"student": "A1", "kind": "award",
                                                                    "title": "Best in Maths",
                                                                    "issued_on": TODAY.isoformat()})
        c = M.Certificate.objects.get()
        self.client.logout()
        r = self.client.get(reverse("verify_certificate", args=[c.code.lower()]))
        self.assertContains(r, "Valid")
        self.assertContains(r, "Best in Maths")
        self.assertNotContains(r, "(A1)")  # no admission number (the random code may contain "A1")
        self.assertEqual(self.client.get(reverse("verify_certificate", args=["NOPE"])).status_code, 404)
        self.client.force_login(self.head)
        self.act("certificates", "certificates", c.pk, "revoke", "Issued in error")
        self.client.logout()
        self.assertContains(self.client.get(reverse("verify_certificate", args=[c.code])), "Revoked")

    def test_verify_rate_limited(self):
        for _ in range(30):
            self.client.get(reverse("verify_certificate", args=["X"]))
        self.assertEqual(self.client.get(reverse("verify_certificate", args=["X"])).status_code, 429)

    def test_complaint_flow_and_hidden_name(self):
        self.client.force_login(self.teacher)
        self.client.post(self.url("complaints", "complaints"), {"subject": "Noise", "category": "facilities",
                                                                "body": "Generator noise", "hide_name": "on"})
        c = M.Complaint.objects.get()
        other = self.staff("lib@a.ng", "librarian")
        self.client.force_login(other)
        self.assertNotContains(self.client.get(self.url("complaints", "complaints")), "Generator noise")
        self.client.force_login(self.head)
        page = self.client.get(self.url("complaints", "complaints"))
        self.assertContains(page, "Name hidden")
        self.assertNotContains(page, "Teacher</td>")
        self.act("complaints", "complaints", c.pk, "resolve", "We have moved the generator.")
        c.refresh_from_db()
        self.assertEqual(c.status, "resolved")
        self.assertTrue(Notification.objects.filter(user=self.teacher, title__contains="Noise").exists())
        self.client.force_login(self.teacher)
        self.act("complaints", "complaints", c.pk, "close")
        c.refresh_from_db()
        self.assertEqual(c.status, "closed")


class IsolationTests(Base):
    def test_cannot_act_on_other_school_records(self):
        h2 = user("h2@b.ng")
        s2 = acc.provision_school(name="Beta", head_user=h2)
        t = M.MaintenanceTicket.objects.create(school=s2, title="X", location="Y")
        self.client.force_login(self.head)
        self.assertEqual(self.act("facilities", "tickets", t.pk, "start").status_code, 404)
        self.assertNotContains(self.client.get(self.url("facilities", "tickets")), "X</td>")

    def test_plan_lock_applies(self):
        from apps.billing.models import Plan, SchoolSubscription
        sub = SchoolSubscription.objects.get(school=self.school)
        sub.plan, sub.status = Plan.objects.get(code="starter"), "active"
        sub.save()
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("ops:library")).status_code, 403)


class EditTests(Base):
    def test_manager_edits_with_audit_and_limits(self):
        from apps.core.models import AuditLog
        book = M.Book.objects.create(school=self.school, title="Thing Fall Apart", copies=1)
        lib = self.staff("lib@a.ng", "librarian")
        self.client.force_login(lib)
        url = reverse("ops:edit", args=["library", "books", book.pk])
        self.assertContains(self.client.get(url), "Thing Fall Apart")
        self.client.post(url, {"title": "Things Fall Apart", "copies": "3"})
        book.refresh_from_db()
        self.assertEqual((book.title, book.copies), ("Things Fall Apart", 3))
        self.assertIn("Thing Fall Apart → Things Fall Apart",
                      AuditLog.objects.filter(action="ops.library.books_edited").get().summary)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(url).status_code, 404)
        c = M.Complaint.objects.create(school=self.school, subject="x", category="other", body="y", filed_by=self.teacher)
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("ops:edit", args=["complaints", "complaints", c.pk])).status_code, 404)
        h2 = user("h2@b.ng")
        acc.provision_school(name="Beta", head_user=h2)
        self.client.force_login(h2)
        self.assertEqual(self.client.get(url).status_code, 404)
