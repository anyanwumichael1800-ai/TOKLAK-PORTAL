"""Phase B: students, admissions, FamilyLink, guardian access, portals."""
from django.test import TestCase
from django.urls import reverse

from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.core.models import AuditLog
from apps.familylink import access
from apps.familylink import services as fam
from apps.familylink.models import Family, Guardian, GuardianRelationship
from apps.students import services as stu
from apps.students.models import Application, Student

PW = "Str0ng-Passw0rd!"


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class B(TestCase):
    def setUp(self):
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head, admission_number_prefix="ALP/")
        self.head_m = Membership.objects.get(user=self.head)
        self.teacher = user("t@a.ng", "Teacher")
        self.teacher_m = acc.join_with_teacher_code(self.teacher, self.school.teacher_join_code)
        self.other_head = user("head@b.ng")
        self.other = acc.provision_school(name="Beta", head_user=self.other_head)

    def register(self, first, last="Okafor", school=None, **kw):
        return stu.register_student(school=school or self.school,
                                    data={"first_name": first, "last_name": last, "gender": "female", **kw})

    def parent_with_login(self, guardian, email):
        """Invite guardian, accept as a new user; returns the user."""
        inv = acc.create_invitation(actor_membership=self.head_m, email=email,
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=guardian)
        u = user(email, guardian.full_name)
        acc.accept_invitation(u, inv)
        return u


# ---------------------------------------------------------------- registration

class RegistrationTests(B):
    def test_admission_numbers_sequential_and_unique(self):
        a, b = self.register("Ada"), self.register("Bola")
        self.assertTrue(a.admission_number.startswith("ALP/"))
        self.assertTrue(a.admission_number.endswith("/0001"))
        self.assertTrue(b.admission_number.endswith("/0002"))

    def test_numbers_independent_per_school(self):
        a = self.register("Ada")
        z = self.register("Zed", school=self.other)
        self.assertTrue(z.admission_number.endswith("/0001"))
        self.assertNotEqual(a.school_id, z.school_id)

    def test_manual_number_must_be_unique(self):
        stu.register_student(school=self.school, admission_number="X1",
                             data={"first_name": "A", "last_name": "B", "gender": "male"})
        with self.assertRaises(stu.StudentError):
            stu.register_student(school=self.school, admission_number="x1",
                                 data={"first_name": "C", "last_name": "D", "gender": "male"})

    def test_auto_number_skips_manually_taken(self):
        from django.utils import timezone
        year = timezone.localdate().year
        stu.register_student(school=self.school, admission_number=f"ALP/{year}/0001",
                             data={"first_name": "A", "last_name": "B", "gender": "male"})
        self.assertTrue(self.register("Next").admission_number.endswith("/0002"))

    def test_web_register_with_guardian_creates_family(self):
        self.client.force_login(self.head)
        resp = self.client.post(reverse("students:create"), {
            "first_name": "Chidi", "last_name": "Eze", "gender": "male",
            "guardian_name": "Ngozi Eze", "guardian_relationship": "mother", "guardian_phone": "08031234567",
        })
        s = Student.objects.get(first_name="Chidi")
        self.assertRedirects(resp, reverse("students:detail", args=[s.pk]))
        self.assertEqual(s.family.name, "Eze family")
        g = Guardian.objects.get(full_name="Ngozi Eze")
        self.assertEqual(g.family_id, s.family_id)
        self.assertTrue(GuardianRelationship.objects.get(guardian=g, student=s).is_primary)

    def test_second_child_same_phone_reuses_guardian_and_family(self):
        """Register a student, then a sibling: no duplicate guardian, same family."""
        self.client.force_login(self.head)
        for first, phone in (("Chidi", "08031234567"), ("Amaka", "+234 803 123 4567")):
            self.client.post(reverse("students:create"), {
                "first_name": first, "last_name": "Eze", "gender": "male",
                "guardian_name": "Ngozi Eze", "guardian_relationship": "mother", "guardian_phone": phone,
            })
        self.assertEqual(Guardian.objects.filter(school=self.school).count(), 1)
        a, b = Student.objects.get(first_name="Chidi"), Student.objects.get(first_name="Amaka")
        self.assertEqual(a.family_id, b.family_id)
        self.assertEqual(Family.objects.filter(school=self.school).count(), 1)

    def test_guardian_match_does_not_cross_schools(self):
        g1, _ = fam.find_or_create_guardian(school=self.school, full_name="P", phone="08030000000")
        g2, created = fam.find_or_create_guardian(school=self.other, full_name="P", phone="08030000000")
        self.assertTrue(created)
        self.assertNotEqual(g1.pk, g2.pk)

    def put_in_teachers_class(self, s):
        import datetime
        from apps.academics import services as ac
        year = ac.create_year(school=self.school, name="Y", start_date=datetime.date(2026, 9, 1),
                              end_date=datetime.date(2027, 7, 31), make_current=True)
        cls = ac.save_class(school=self.school, data={"name": "JSS 1A", "class_teacher": self.teacher})
        ac.enroll(student=s, school_class=cls, year=year)

    def test_teacher_can_view_but_not_register(self):
        s = self.register("Ada")
        self.put_in_teachers_class(s)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("students:list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("students:create")).status_code, 403)
        resp = self.client.get(reverse("students:detail", args=[s.pk]))
        self.assertContains(resp, "visible to administrators only")

    def test_teacher_does_not_see_guardian_contacts(self):
        s = self.register("Ada")
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", phone="08099998888")
        fam.link_guardian(student=s, guardian=g, relationship="mother")
        self.put_in_teachers_class(s)
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("students:detail", args=[s.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "08099998888")

    def test_cross_school_student_404(self):
        z = self.register("Zed", school=self.other)
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("students:detail", args=[z.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("students:status", args=[z.pk]), {"status": "withdrawn"}).status_code, 404)

    def test_status_change_audited(self):
        s = self.register("Ada")
        self.client.force_login(self.head)
        self.client.post(reverse("students:status", args=[s.pk]), {"status": "withdrawn"})
        s.refresh_from_db()
        self.assertEqual(s.status, Student.WITHDRAWN)
        self.assertTrue(AuditLog.objects.filter(action="student.status_changed", target_id=str(s.pk)).exists())


# ---------------------------------------------------------------- admissions

class AdmissionsTests(B):
    def app(self, **kw):
        d = dict(school=self.school, first_name="Kemi", last_name="Bello", gender="female",
                 class_applied_for="JSS 1", guardian_name="Tunde Bello", guardian_phone="08051112222",
                 guardian_relationship="father")
        d.update(kw)
        return Application.objects.create(**d)

    def test_accept_creates_student_guardian_link(self):
        a = self.app()
        student, guardian, created = stu.accept_application(application=a)
        a.refresh_from_db()
        self.assertEqual(a.status, Application.ACCEPTED)
        self.assertEqual(a.student, student)
        self.assertEqual(student.current_class, "JSS 1")
        self.assertTrue(created)
        link = GuardianRelationship.objects.get(student=student, guardian=guardian)
        self.assertEqual(link.relationship, "father")
        self.assertFalse(guardian.is_verified)  # admission never auto-verifies

    def test_accept_twice_rejected(self):
        a = self.app()
        stu.accept_application(application=a)
        with self.assertRaises(stu.StudentError):
            stu.accept_application(application=a)
        self.assertEqual(Student.objects.filter(school=self.school).count(), 1)

    def test_sibling_application_reuses_guardian(self):
        stu.accept_application(application=self.app())
        _, g2, created = stu.accept_application(application=self.app(first_name="Tolu"))
        self.assertFalse(created)
        self.assertEqual(Guardian.objects.filter(school=self.school).count(), 1)
        self.assertEqual(Student.objects.filter(family=g2.family).count(), 2)

    def test_reject_records_reason(self):
        a = self.app()
        stu.reject_application(application=a, note="Class full")
        a.refresh_from_db()
        self.assertEqual(a.status, Application.REJECTED)
        self.assertEqual(a.decision_note, "Class full")
        with self.assertRaises(stu.StudentError):
            stu.accept_application(application=a)

    def test_web_accept_flow(self):
        a = self.app()
        self.client.force_login(self.head)
        resp = self.client.post(reverse("students:application", args=[a.pk]), {"action": "accept"})
        s = Student.objects.get(first_name="Kemi")
        self.assertRedirects(resp, reverse("students:detail", args=[s.pk]))

    def test_teacher_cannot_open_admissions(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("students:admissions")).status_code, 403)


# ---------------------------------------------------------------- guardian access

class GuardianAccessTests(B):
    def setUp(self):
        super().setUp()
        self.ada = self.register("Ada")
        self.bola = self.register("Bola")
        self.stranger_child = self.register("Chika", last_name="Obi")
        self.mum, _ = fam.find_or_create_guardian(school=self.school, full_name="Mrs Okafor", phone="08011111111",
                                                  email="mum@a.ng")
        fam.link_guardian(student=self.ada, guardian=self.mum, relationship="mother", is_primary=True)
        self.mum_user = self.parent_with_login(self.mum, "mum@a.ng")

    def verify(self, g=None):
        fam.verify_guardian(guardian=g or self.mum, method="in_person_id")

    def test_unverified_guardian_sees_nothing(self):
        self.assertEqual(list(access.visible_children(self.mum_user, self.school)), [])
        self.client.force_login(self.mum_user)
        resp = self.client.get(reverse("familylink:portal"))
        self.assertContains(resp, "Waiting for verification")
        self.assertNotContains(resp, "Ada")

    def test_verified_guardian_sees_only_linked_child(self):
        self.verify()
        kids = list(access.visible_children(self.mum_user, self.school))
        self.assertEqual(kids, [self.ada])
        self.client.force_login(self.mum_user)
        resp = self.client.get(reverse("familylink:portal"))
        self.assertContains(resp, "Ada Okafor")
        self.assertNotContains(resp, "Chika")

    def test_add_second_child_and_switch(self):
        self.verify()
        fam.link_guardian(student=self.bola, guardian=self.mum, relationship="mother")
        self.client.force_login(self.mum_user)
        resp = self.client.get(reverse("familylink:portal"))
        self.assertContains(resp, 'name="student_id"', count=2)
        self.client.post(reverse("familylink:portal_switch"), {"student_id": self.bola.pk})
        resp = self.client.get(reverse("familylink:portal"))
        self.assertEqual(resp.context["child"], self.bola)

    def test_cannot_switch_to_unlinked_child(self):
        self.verify()
        self.client.force_login(self.mum_user)
        resp = self.client.post(reverse("familylink:portal_switch"), {"student_id": self.stranger_child.pk})
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(AuditLog.objects.filter(action="familylink.child_switch_denied").exists())

    def test_session_tampering_with_child_id(self):
        self.verify()
        self.client.force_login(self.mum_user)
        s = self.client.session
        s[f"active_child_{self.school.pk}"] = self.stranger_child.pk
        s.save()
        resp = self.client.get(reverse("familylink:portal"))
        self.assertEqual(resp.context["child"], self.ada)
        self.assertNotContains(resp, "Chika")

    def test_custody_restriction_blocks_immediately(self):
        self.verify()
        link = GuardianRelationship.objects.get(guardian=self.mum, student=self.ada)
        with self.assertRaises(fam.FamilyError):
            fam.update_link(link=link, data={"custody_restricted": True, "restriction_note": ""})
        fam.update_link(link=link, data={"custody_restricted": True, "restriction_note": "Court order 12/2026"})
        self.assertEqual(list(access.visible_children(self.mum_user, self.school)), [])
        self.assertTrue(AuditLog.objects.filter(action="guardian.custody_restricted").exists())

    def test_ended_link_removes_access_and_keeps_history(self):
        self.verify()
        link = GuardianRelationship.objects.get(guardian=self.mum, student=self.ada)
        fam.end_link(link=link)
        self.assertEqual(list(access.visible_children(self.mum_user, self.school)), [])
        link.refresh_from_db()
        self.assertEqual(link.status, GuardianRelationship.ENDED)
        # Re-linking later is allowed (new active link; old one remains as history).
        fam.link_guardian(student=self.ada, guardian=self.mum, relationship="mother")
        self.assertEqual(GuardianRelationship.objects.filter(guardian=self.mum, student=self.ada).count(), 2)

    def test_duplicate_active_link_rejected(self):
        with self.assertRaises(fam.FamilyError):
            fam.link_guardian(student=self.ada, guardian=self.mum, relationship="mother")

    def test_unverify_removes_access(self):
        self.verify()
        fam.unverify_guardian(guardian=self.mum)
        self.assertEqual(list(access.visible_children(self.mum_user, self.school)), [])

    def test_aspect_flags(self):
        self.verify()
        link = GuardianRelationship.objects.get(guardian=self.mum, student=self.ada)
        fam.update_link(link=link, data={"can_view_fees": False})
        link = access.link_for(self.mum_user, self.school, self.ada.pk)
        self.assertFalse(access.can_view(link, "fees"))
        self.assertTrue(access.can_view(link, "results"))
        self.client.force_login(self.mum_user)
        self.assertContains(self.client.get(reverse("familylink:portal")), "hasn't shared fees")

    def test_guardian_record_in_other_school_gives_no_access(self):
        """Same login, guardian in school B, must not see school A children (and vice versa)."""
        self.verify()
        other_m = Membership.objects.get(user=self.other_head)
        other_kid = self.register("Zed", school=self.other)
        g_b, _ = fam.find_or_create_guardian(school=self.other, full_name="Mrs Okafor", email="mum@a.ng")
        fam.link_guardian(student=other_kid, guardian=g_b, relationship="mother")
        inv = acc.create_invitation(actor_membership=other_m, email="mum@a.ng",
                                    role=Role.objects.get(school=self.other, key="parent"), guardian=g_b)
        acc.accept_invitation(self.mum_user, inv)
        fam.verify_guardian(guardian=g_b, method="in_person_id")
        self.assertEqual(list(access.visible_children(self.mum_user, self.school)), [self.ada])
        self.assertEqual(list(access.visible_children(self.mum_user, self.other)), [other_kid])

    def test_guardian_cannot_open_staff_pages(self):
        self.verify()
        self.client.force_login(self.mum_user)
        for url in (reverse("students:list"), reverse("students:detail", args=[self.ada.pk]),
                    reverse("familylink:families"), reverse("familylink:guardian", args=[self.mum.pk])):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_familylink_home_routes_by_role(self):
        self.client.force_login(self.mum_user)
        self.assertRedirects(self.client.get(reverse("familylink:home")), reverse("familylink:portal"))
        self.client.force_login(self.head)
        self.assertRedirects(self.client.get(reverse("familylink:home")), reverse("familylink:families"))


class InvitationLinkingTests(B):
    def setUp(self):
        super().setUp()
        self.kid = self.register("Ada")
        self.g, _ = fam.find_or_create_guardian(school=self.school, full_name="Dad", phone="0802", email="dad@a.ng")
        fam.link_guardian(student=self.kid, guardian=self.g, relationship="father")

    def test_guardian_invite_links_record_and_creates_parent_membership(self):
        u = self.parent_with_login(self.g, "dad@a.ng")
        self.g.refresh_from_db()
        self.assertEqual(self.g.user, u)
        self.assertEqual(Membership.objects.get(user=u, school=self.school).role.key, "parent")

    def test_teacher_who_is_also_parent_keeps_teacher_role(self):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Teacher Parent", email="t@a.ng")
        fam.link_guardian(student=self.kid, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.head_m, email="t@a.ng",
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        acc.accept_invitation(self.teacher, inv)
        self.teacher_m.refresh_from_db()
        self.assertEqual(self.teacher_m.role.key, "teacher")
        fam.verify_guardian(guardian=g, method="in_person_id")
        self.client.force_login(self.teacher)
        resp = self.client.get(reverse("dashboard:home"))
        names = [i["module"].name for grp in resp.context["nav_groups"] for i in grp["items"]]
        self.assertIn("My children", names)
        self.assertContains(self.client.get(reverse("familylink:portal")), "Ada Okafor")

    def test_new_invite_revokes_older_pending_one(self):
        role = Role.objects.get(school=self.school, key="parent")
        i1 = acc.create_invitation(actor_membership=self.head_m, email="dad@a.ng", role=role, guardian=self.g)
        acc.create_invitation(actor_membership=self.head_m, email="dad@a.ng", role=role, guardian=self.g)
        i1.refresh_from_db()
        self.assertIsNotNone(i1.revoked_at)

    def test_cannot_invite_other_schools_guardian(self):
        g_b, _ = fam.find_or_create_guardian(school=self.other, full_name="X", email="x@b.ng")
        with self.assertRaises(acc.MembershipError):
            acc.create_invitation(actor_membership=self.head_m, email="x@b.ng",
                                  role=Role.objects.get(school=self.school, key="parent"), guardian=g_b)

    def test_student_portal_invite(self):
        inv = acc.create_invitation(actor_membership=self.head_m, email="ada@kid.ng",
                                    role=Role.objects.get(school=self.school, key="student"), student=self.kid)
        u = user("ada@kid.ng", "Ada")
        acc.accept_invitation(u, inv)
        self.kid.refresh_from_db()
        self.assertEqual(self.kid.user, u)
        self.client.force_login(u)
        self.assertContains(self.client.get(reverse("students:me")), self.kid.admission_number)
        self.assertEqual(self.client.get(reverse("students:list")).status_code, 403)

    def test_my_record_requires_student_link(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("students:me")).status_code, 403)


class StaffFamilyLinkWebTests(B):
    def test_verify_requires_permission_and_method(self):
        kid = self.register("Ada")
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", phone="0801")
        fam.link_guardian(student=kid, guardian=g, relationship="mother")
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(reverse("familylink:guardian_verify", args=[g.pk]),
                                          {"method": "in_person_id"}).status_code, 403)
        self.client.force_login(self.head)
        self.client.post(reverse("familylink:guardian_verify", args=[g.pk]), {"method": "other", "note": ""})
        g.refresh_from_db()
        self.assertFalse(g.is_verified)
        self.client.post(reverse("familylink:guardian_verify", args=[g.pk]), {"method": "in_person_id"})
        g.refresh_from_db()
        self.assertTrue(g.is_verified)
        self.assertEqual(g.verified_by, self.head)

    def test_cross_school_guardian_and_link_404(self):
        z = self.register("Zed", school=self.other)
        g_b, _ = fam.find_or_create_guardian(school=self.other, full_name="B", phone="0809")
        link = fam.link_guardian(student=z, guardian=g_b, relationship="mother")
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("familylink:guardian", args=[g_b.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("familylink:link_end", args=[link.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("familylink:guardian_verify", args=[g_b.pk]),
                                          {"method": "in_person_id"}).status_code, 404)

    def test_link_guardian_form_cannot_use_other_schools_guardian(self):
        kid = self.register("Ada")
        g_b, _ = fam.find_or_create_guardian(school=self.other, full_name="B", phone="0809")
        self.client.force_login(self.head)
        self.client.post(reverse("students:link_guardian", args=[kid.pk]),
                         {"existing": g_b.pk, "relationship": "mother"})
        self.assertFalse(GuardianRelationship.objects.filter(student=kid).exists())

    def test_staff_pages_render(self):
        kid = self.register("Ada")
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", phone="0801")
        link = fam.link_guardian(student=kid, guardian=g, relationship="mother")
        self.client.force_login(self.head)
        for url in (reverse("students:list"), reverse("students:create"), reverse("students:detail", args=[kid.pk]),
                    reverse("students:edit", args=[kid.pk]), reverse("students:admissions"),
                    reverse("students:application_create"), reverse("familylink:families"),
                    reverse("familylink:family", args=[kid.family_id]), reverse("familylink:guardians"),
                    reverse("familylink:guardian", args=[g.pk]), reverse("familylink:link_edit", args=[link.pk]),
                    reverse("familylink:family_create"), reverse("dashboard:home")):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class RoleUpgradeTests(B):
    def test_sync_adds_new_permissions_without_removing_custom_changes(self):
        from apps.accounts.models import Permission
        teacher_role = Role.objects.get(school=self.school, key="teacher")
        principal = Role.objects.get(school=self.school, key="principal")
        # Simulate a permission introduced by an update: not yet held, never offered.
        principal.permissions.remove(Permission.objects.get(code="students.manage"))
        principal.offered_codes = [c for c in principal.offered_codes if c != "students.manage"]
        principal.save()
        # A school's own tweaks: removed a template permission, added an extra one.
        teacher_role.permissions.remove(Permission.objects.get(code="library.view"))
        teacher_role.permissions.add(Permission.objects.get(code="finance.view"))
        added = acc.sync_system_roles()
        self.assertEqual(added, 1)
        self.assertTrue(principal.permissions.filter(code="students.manage").exists())
        self.assertTrue(teacher_role.permissions.filter(code="finance.view").exists())
        self.assertFalse(teacher_role.permissions.filter(code="library.view").exists())  # not re-added
        self.assertEqual(acc.sync_system_roles(), 0)
