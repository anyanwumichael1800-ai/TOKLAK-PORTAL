"""Staff self sign-up with per-role join codes: codes, the Staff door, approval,
the Join codes page, permissions, rate limiting, audit, notifications, Omega, help."""
import re
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts import joincodes
from apps.accounts import services as acc
from apps.accounts.models import Membership, Permission, Role, StaffJoinCode, User
from apps.ai import services as ai
from apps.ai import tools
from apps.ai.models import AIAction
from apps.core.models import AuditLog
from apps.notifications.models import Notification
from apps.notifications.services import members_with_perm

PW = "Str0ng-Passw0rd!"
CODE_RE = re.compile(r"^[A-Z]{3}-[A-HJ-NP-Z2-9]{4}$")


def make_user(email, name="Test User"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = make_user("head@a.ng", "Head A")
        self.school = acc.provision_school(name="Kestrel Hill Academy", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head, school=self.school)
        self.admin = make_user("admin@a.ng", "Admin A")
        self.am = acc.join_with_admin_token(self.admin, self.school.admin_invite_token)
        self.teacher = make_user("teacher@a.ng", "Teacher A")
        self.tm = acc.join_with_teacher_code(self.teacher, self.school.teacher_join_code)
        self.other_head = make_user("head@b.ng", "Head B")
        self.other = acc.provision_school(name="Beta College", head_user=self.other_head)
        self.ohm = Membership.objects.get(user=self.other_head)

    def role(self, key, school=None):
        return Role.objects.get(school=school or self.school, key=key)

    def turn_on(self, key, approval=True, school=None, m=None):
        role = self.role(key, school)
        m = m or (self.hm if school in (None, self.school) else self.ohm)
        jc = joincodes.change(m, role, "on")
        if not approval:
            jc = joincodes.change(m, role, "approval_off")
        return jc

    def staff_post(self, data, follow=False):
        return self.client.post(reverse("accounts:join_staff"), data, follow=follow)

    def new_account(self, email, name="Ngozi Okafor"):
        return {"full_name": name, "email": email, "password": PW, "password_confirm": PW}


class CodeTests(Base):
    def test_code_identifies_school_and_role(self):
        jc = self.turn_on("driver", approval=False)
        self.assertRegex(jc.code, CODE_RE)
        self.assertTrue(jc.code.startswith("DRV-"))
        other = self.turn_on("driver", approval=False, school=self.other)
        self.assertNotEqual(jc.code, other.code)
        m = acc.join_with_code(make_user("d@a.ng"), jc.code)
        self.assertEqual((m.school, m.role.key, m.status), (self.school, "driver", Membership.ACTIVE))
        m2 = acc.join_with_code(make_user("d@b.ng"), other.code)
        self.assertEqual((m2.school, m2.role.key), (self.other, "driver"))
        self.assertEqual(m.joined_with, jc)

    def test_typed_variants_accepted(self):
        jc = self.turn_on("nurse", approval=False)
        raw = jc.code.replace("-", "").lower()
        self.assertEqual(joincodes.normalize(raw), jc.code)
        self.assertEqual(joincodes.normalize(f"  {jc.code[:3]} {jc.code[4:]} ".lower()), jc.code)
        self.assertEqual(acc.join_with_code(make_user("n@a.ng"), raw).role.key, "nurse")

    def test_prefixes(self):
        self.assertEqual(joincodes.prefix_for(self.role("nurse")), "NRS")
        self.assertEqual(joincodes.prefix_for(Role(key="custom-x", name="Kitchen Staff")), "KIT")
        self.assertEqual(joincodes.prefix_for(Role(key="custom-y", name="Head of Sports Dept")), "HOS")
        self.assertEqual(joincodes.prefix_for(Role(key="custom-z", name="123")), "STF")

    def test_codes_are_lazy_and_off_by_default(self):
        self.assertFalse(StaffJoinCode.objects.filter(role=self.role("nurse")).exists())
        jc = joincodes.code_for(self.role("nurse"))
        self.assertFalse(jc.active)
        self.assertTrue(jc.requires_approval)
        with self.assertRaises(acc.InvalidJoinCode):
            acc.join_with_code(make_user("x@a.ng"), jc.code)

    def test_disabled_and_rotated_codes_rejected(self):
        jc = self.turn_on("accountant", approval=False)
        old = jc.code
        jc = joincodes.change(self.hm, self.role("accountant"), "new_code")
        self.assertNotEqual(old, jc.code)
        with self.assertRaisesMessage(acc.InvalidJoinCode, "isn't right"):
            acc.join_with_code(make_user("a1@a.ng"), old)
        self.assertEqual(acc.join_with_code(make_user("a2@a.ng"), jc.code).role.key, "accountant")
        joincodes.change(self.hm, self.role("accountant"), "off")
        with self.assertRaisesMessage(acc.InvalidJoinCode, "turned off"):
            acc.join_with_code(make_user("a3@a.ng"), jc.code)

    def test_unique_code_retries_on_clash(self):
        taken = self.turn_on("driver").code
        with mock.patch.object(joincodes, "new_code", side_effect=[taken, "NRS-ABCD"]):
            jc = self.turn_on("nurse")
        self.assertEqual(jc.code, "NRS-ABCD")

    def test_suspended_school_rejects(self):
        jc = self.turn_on("nurse", approval=False)
        self.school.status = "suspended"
        self.school.save()
        with self.assertRaises(acc.MembershipError):
            acc.join_with_code(make_user("s@a.ng"), jc.code)


class WhoCanJoinTests(Base):
    def test_admin_head_parent_student_never_joinable(self):
        joinable, blocked = joincodes.roles_overview(self.school)
        keys = {r.key for r in joinable}
        for k in ("head_admin", "admin", "parent", "student"):
            self.assertNotIn(k, keys)
            with self.assertRaises(joincodes.JoinCodeError):
                joincodes.change(self.hm, self.role(k), "on")
        self.assertFalse(StaffJoinCode.objects.filter(role__key__in=["head_admin", "admin", "parent", "student"]).exists())
        for k in ("teacher", "driver", "nurse", "accountant", "security_officer", "gate", "principal",
                  "librarian", "store_manager", "hr_manager", "transport_manager", "housemaster", "facilities_manager"):
            self.assertIn(k, keys)
        self.assertEqual(joinable[0].key, "teacher")

    def test_tampered_page_post_for_admin_role(self):
        self.client.force_login(self.head)
        for k in ("admin", "head_admin", "parent", "student"):
            r = self.client.post(reverse("accounts:join_codes"), {"role": self.role(k).pk, "change": "on"},
                                 follow=True)
            self.assertEqual(r.status_code, 200)
        self.assertFalse(StaffJoinCode.objects.filter(school=self.school).exclude(role__key="teacher").exists())

    def test_tampered_database_row_still_refused(self):
        """Even a code row someone forced onto the Admin role can't be used."""
        jc = StaffJoinCode.objects.create(school=self.school, role=self.role("admin"), code="ADM-2345", active=True,
                                          requires_approval=False)
        with self.assertRaises(acc.InvalidJoinCode):
            acc.join_with_code(make_user("evil@a.ng"), jc.code)
        self.assertFalse(Membership.objects.filter(user__email="evil@a.ng").exists())

    def test_role_that_gains_admin_powers_stops_working(self):
        jc = self.turn_on("driver")
        pending = acc.join_with_code(make_user("d1@a.ng"), jc.code)
        self.role("driver").permissions.add(Permission.objects.get(code="users.manage"))
        with self.assertRaises(acc.InvalidJoinCode):
            acc.join_with_code(make_user("d2@a.ng"), jc.code)
        with self.assertRaises(acc.MembershipError):
            acc.approve_member(actor_membership=self.hm, target_membership=pending)
        pending.refresh_from_db()
        self.assertEqual(pending.status, Membership.PENDING)

    def test_custom_role_joinable(self):
        role = acc.create_custom_role(actor_membership=self.hm, name="Kitchen Staff", copy_from=self.role("driver"))
        jc = joincodes.change(self.hm, role, "on")
        self.assertTrue(jc.code.startswith("KIT-"))
        m = acc.join_with_code(make_user("k@a.ng"), jc.code)
        self.assertEqual(m.role, role)
        self.assertEqual(m.status, Membership.PENDING)
        boss = acc.create_custom_role(actor_membership=self.hm, name="Deputy", copy_from=self.role("admin"))
        self.assertIn("manage people", joincodes.why_not_joinable(boss))
        with self.assertRaises(joincodes.JoinCodeError):
            joincodes.change(self.hm, boss, "on")
        # Deleting a custom role removes its code too.
        acc.decline_member(actor_membership=self.hm, target_membership=m)
        acc.delete_custom_role(actor_membership=self.hm, role=role)
        self.assertFalse(StaffJoinCode.objects.filter(pk=jc.pk).exists())

    def test_cannot_manage_other_schools_role(self):
        with self.assertRaises(joincodes.JoinCodeError):
            joincodes.change(self.hm, self.role("nurse", self.other), "on")


class StaffDoorTests(Base):
    def test_landing_shows_staff_door(self):
        r = self.client.get(reverse("landing"))
        self.assertContains(r, reverse("accounts:join_staff"))
        self.assertContains(r, "Driver, nurse, accountant, security and other staff")
        self.assertContains(r, "<strong>Teacher</strong>")
        self.assertRedirects(self.client.get("/join/staff/?code=abc"), reverse("accounts:join_staff") + "?code=abc")

    def test_check_then_join_with_approval(self):
        jc = self.turn_on("nurse")
        r = self.client.get(reverse("accounts:join_staff"))
        self.assertContains(r, "Join as staff")
        r = self.staff_post({"step": "check", "code": jc.code.lower()})
        self.assertContains(r, "Kestrel Hill Academy")
        self.assertContains(r, "School Nurse")
        self.assertContains(r, "Ask to join")
        self.assertFalse(User.objects.filter(email="ngozi@a.ng").exists())
        r = self.staff_post({"step": "join", "code": jc.code, **self.new_account("ngozi@a.ng")})
        self.assertRedirects(r, reverse("accounts:waiting"))
        m = Membership.objects.get(user__email="ngozi@a.ng")
        self.assertEqual((m.school, m.role.key, m.status), (self.school, "nurse", Membership.PENDING))
        r = self.client.get(reverse("accounts:waiting"))
        self.assertContains(r, "Waiting for approval")
        self.assertContains(r, "Kestrel Hill Academy")
        # No access to anything at the school.
        self.assertRedirects(self.client.get(reverse("dashboard:home")), reverse("accounts:no_school"),
                             fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("accounts:no_school")), reverse("accounts:waiting"))
        for url in (reverse("ops:health"), reverse("accounts:settings"), reverse("notifications:inbox")):
            self.assertEqual(self.client.get(url).status_code, 302, url)
        self.assertTrue(AuditLog.objects.filter(action="member.join_requested", school=self.school).exists())
        # Head Admin and Admin are told; the teacher is not.
        for u in (self.head, self.admin):
            n = Notification.objects.get(user=u, school=self.school, title__contains="wants to join as School Nurse")
            self.assertIn("#waiting", n.url)
        self.assertFalse(Notification.objects.filter(user=self.teacher, title__contains="wants to join").exists())

    def test_join_without_approval_goes_straight_in(self):
        jc = self.turn_on("driver", approval=False)
        r = self.staff_post({"step": "join", "code": jc.code, **self.new_account("drv@a.ng")})
        self.assertRedirects(r, reverse("dashboard:home"))
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "Kestrel Hill Academy")
        self.assertTrue(AuditLog.objects.filter(action="member.joined", summary__contains="Bus Driver").exists())
        self.assertTrue(Notification.objects.filter(user=self.head, title__contains="joined as Bus Driver").exists())

    def test_signed_in_user_joins(self):
        jc = self.turn_on("nurse", approval=False, school=self.other)
        self.client.force_login(self.teacher)
        r = self.staff_post({"step": "check", "code": jc.code})
        self.assertContains(r, "Beta College")
        self.assertContains(r, "Signed in as teacher@a.ng")
        r = self.staff_post({"step": "join", "code": jc.code})
        self.assertRedirects(r, reverse("dashboard:home"))
        self.assertTrue(Membership.objects.filter(user=self.teacher, school=self.other, role__key="nurse").exists())

    def test_wrong_code_friendly_error_and_no_account(self):
        r = self.staff_post({"step": "check", "code": "NRS-ZZZZ"})
        self.assertContains(r, "That code isn&#x27;t right")
        r = self.staff_post({"step": "join", "code": "NRS-ZZZZ", **self.new_account("nobody@a.ng")})
        self.assertContains(r, "That code isn&#x27;t right")
        self.assertFalse(User.objects.filter(email="nobody@a.ng").exists())

    def test_tampered_hidden_code_rechecked(self):
        jc = self.turn_on("nurse", approval=False)
        r = self.staff_post({"step": "join", "code": jc.code[:-1] + ("A" if jc.code[-1] != "A" else "B"),
                             **self.new_account("t@a.ng")})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(email="t@a.ng").exists())
        # A code turned off between the two steps is refused at the join step.
        self.staff_post({"step": "check", "code": jc.code})
        joincodes.change(self.hm, self.role("nurse"), "off")
        r = self.staff_post({"step": "join", "code": jc.code, **self.new_account("t2@a.ng")})
        self.assertContains(r, "turned off")
        self.assertFalse(User.objects.filter(email="t2@a.ng").exists())

    def test_cannot_join_twice(self):
        jc = self.turn_on("nurse")
        u = make_user("twice@a.ng")
        acc.join_with_code(u, jc.code)
        with self.assertRaisesMessage(acc.MembershipError, "waiting for approval"):
            acc.join_with_code(u, jc.code)
        with self.assertRaisesMessage(acc.MembershipError, "already a member"):
            acc.join_with_code(self.teacher, jc.code)

    def test_rate_limited(self):
        jc = self.turn_on("nurse", approval=False)
        for i in range(10):
            self.staff_post({"step": "check", "code": f"NRS-ZZZ{i}"})
        r = self.staff_post({"step": "check", "code": jc.code})
        self.assertContains(r, "Too many wrong codes")
        self.assertNotContains(r, "You&#x27;re joining")
        self.assertTrue(AuditLog.objects.filter(action="join.code_throttled").exists())
        # The teacher door shares the same limit.
        r = self.client.post(reverse("accounts:join_teacher"), {"teacher_code": self.school.teacher_join_code,
                                                                **self.new_account("tt@a.ng")})
        self.assertContains(r, "Too many wrong codes")
        self.assertFalse(User.objects.filter(email="tt@a.ng").exists())
        cache.clear()
        r = self.staff_post({"step": "check", "code": jc.code})
        self.assertContains(r, "School Nurse")

    def test_teacher_door_rate_limited_too(self):
        for _ in range(10):
            self.client.post(reverse("accounts:join_teacher"), {"teacher_code": "WRONG123",
                                                                **self.new_account("w@a.ng")})
        r = self.client.post(reverse("accounts:join_teacher"), {"teacher_code": self.school.teacher_join_code,
                                                                **self.new_account("w@a.ng")})
        self.assertContains(r, "Too many wrong codes")


class TeacherCodeTests(Base):
    def test_existing_teacher_code_unchanged(self):
        code = self.school.teacher_join_code
        self.assertEqual(len(code), 8)
        r = self.client.post(reverse("accounts:join_teacher"), {"teacher_code": code.lower(),
                                                                **self.new_account("t9@a.ng")})
        self.assertRedirects(r, reverse("dashboard:home"))
        m = Membership.objects.get(user__email="t9@a.ng")
        self.assertEqual((m.role.key, m.status), ("teacher", Membership.ACTIVE))
        self.assertEqual(self.school.teacher_join_code, code)
        jc = StaffJoinCode.objects.get(role=self.role("teacher"))
        self.assertIsNone(jc.code)  # the value stays on the school
        self.assertEqual(jc.value, code)
        self.assertTrue(jc.active)
        self.assertFalse(jc.requires_approval)
        # The Staff door takes the teacher code too.
        r = self.staff_post({"step": "check", "code": code})
        self.assertContains(r, "as <strong>Teacher</strong>")

    def test_teacher_door_accepts_staff_code(self):
        jc = self.turn_on("nurse")
        r = self.client.post(reverse("accounts:join_teacher"), {"teacher_code": jc.code,
                                                                **self.new_account("n5@a.ng")})
        self.assertRedirects(r, reverse("accounts:waiting"))
        self.assertEqual(Membership.objects.get(user__email="n5@a.ng").status, Membership.PENDING)
        # The original service function still accepts only the teacher code.
        with self.assertRaisesMessage(acc.MembershipError, "That teacher code is not valid."):
            acc.join_with_teacher_code(make_user("n6@a.ng"), jc.code)

    def test_teacher_code_switches(self):
        role = self.role("teacher")
        old = self.school.teacher_join_code
        joincodes.change(self.hm, role, "new_code")
        self.school.refresh_from_db()
        self.assertNotEqual(old, self.school.teacher_join_code)
        with self.assertRaises(acc.MembershipError):
            acc.join_with_teacher_code(make_user("o@a.ng"), old)
        self.assertTrue(AuditLog.objects.filter(action="join.teacher_code_rotated").exists())
        joincodes.change(self.hm, role, "off")
        with self.assertRaisesMessage(acc.MembershipError, "turned off"):
            acc.join_with_teacher_code(make_user("o2@a.ng"), self.school.teacher_join_code)
        joincodes.change(self.hm, role, "on")
        joincodes.change(self.hm, role, "approval_on")
        m = acc.join_with_teacher_code(make_user("o3@a.ng"), self.school.teacher_join_code)
        self.assertEqual(m.status, Membership.PENDING)

    def test_legacy_rotate_button(self):
        self.client.force_login(self.admin)
        old = self.school.teacher_join_code
        self.client.post(reverse("accounts:join_codes"), {"rotate": "teacher"})
        self.school.refresh_from_db()
        self.assertNotEqual(old, self.school.teacher_join_code)


class ApprovalTests(Base):
    def setUp(self):
        super().setUp()
        self.jc = self.turn_on("nurse")
        self.nurse = make_user("nurse@a.ng", "Ngozi Okafor")
        self.pm = acc.join_with_code(self.nurse, self.jc.code)

    def test_pending_member_has_no_access(self):
        self.assertNotIn(self.nurse, members_with_perm(self.school, "health.manage"))
        self.client.force_login(self.nurse)
        r = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(reverse("ops:health")).status_code, 302)
        self.assertEqual(self.client.post(reverse("accounts:switch_school"), {"school_id": self.school.pk}).status_code,
                         404)
        # Not on the active member list; shown under Waiting for approval.
        self.client.force_login(self.head)
        r = self.client.get(reverse("accounts:members"))
        self.assertContains(r, 'id="waiting"')
        self.assertContains(r, "Ngozi Okafor")
        self.assertContains(r, reverse("accounts:member_decide", args=[self.pm.pk]))
        self.assertContains(self.client.get(reverse("dashboard:home")), "Staff waiting for approval")

    def test_approve(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("accounts:member_decide", args=[self.pm.pk]), {"decision": "approve"})
        self.assertRedirects(r, reverse("accounts:members"))
        self.pm.refresh_from_db()
        self.assertEqual(self.pm.status, Membership.ACTIVE)
        self.assertTrue(AuditLog.objects.filter(action="member.approved", actor=self.admin).exists())
        self.assertTrue(Notification.objects.filter(user=self.nurse, school=self.school,
                                                    title="Welcome to Kestrel Hill Academy").exists())
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("ops:health")).status_code, 200)
        self.assertContains(self.client.get(reverse("accounts:waiting")), "Nothing waiting")

    def test_decline_removes(self):
        self.client.force_login(self.head)
        self.client.post(reverse("accounts:member_decide", args=[self.pm.pk]), {"decision": "decline"})
        self.assertFalse(Membership.objects.filter(pk=self.pm.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action="member.declined", summary__contains="nurse@a.ng").exists())
        self.client.force_login(self.nurse)
        self.assertRedirects(self.client.get(reverse("dashboard:home")), reverse("accounts:no_school"),
                             fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("accounts:no_school")), "not in a school yet")
        # They can try again with the right code.
        self.assertEqual(acc.join_with_code(self.nurse, self.jc.code).status, Membership.PENDING)

    def test_only_people_managers_decide(self):
        self.client.force_login(self.teacher)
        r = self.client.post(reverse("accounts:member_decide", args=[self.pm.pk]), {"decision": "approve"})
        self.assertEqual(r.status_code, 403)
        self.client.force_login(self.other_head)
        r = self.client.post(reverse("accounts:member_decide", args=[self.pm.pk]), {"decision": "approve"})
        self.assertEqual(r.status_code, 404)
        self.pm.refresh_from_db()
        self.assertEqual(self.pm.status, Membership.PENDING)
        with self.assertRaises(acc.MembershipError):
            acc.approve_member(actor_membership=self.tm, target_membership=self.pm)

    def test_invitation_lets_waiting_person_in(self):
        inv = acc.create_invitation(actor_membership=self.hm, email="nurse@a.ng", role=self.role("nurse"))
        m = acc.accept_invitation(self.nurse, inv)
        self.assertEqual((m.pk, m.status), (self.pm.pk, Membership.ACTIVE))

    def test_join_counts_on_page(self):
        acc.approve_member(actor_membership=self.hm, target_membership=self.pm)
        acc.join_with_code(make_user("n2@a.ng"), self.jc.code)
        rows, _ = joincodes.rows_for(self.hm)
        row = next(r for r in rows if r["role"].key == "nurse")
        self.assertEqual((row["joined"], row["waiting"]), (1, 1))


class JoinCodesPageTests(Base):
    def test_page_permissions(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("accounts:join_codes")).status_code, 403)
        r = self.client.post(reverse("accounts:join_codes"), {"role": self.role("nurse").pk, "change": "on"})
        self.assertEqual(r.status_code, 403)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("accounts:join_codes"))
        self.assertContains(r, "<h1>Join codes</h1>", html=False)
        self.assertContains(r, "School Nurse")
        self.assertContains(r, self.school.teacher_join_code)
        self.assertNotContains(r, self.school.admin_invite_token)
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("accounts:join_codes")), self.school.admin_invite_token)

    def test_teacher_code_only_role(self):
        """A role with join.teacher_code but not join.staff_codes sees only the teacher card."""
        role = acc.create_custom_role(actor_membership=self.hm, name="Deputy Head")
        role.permissions.set(Permission.objects.filter(code__in=["join.teacher_code", "settings.view",
                                                                 "dashboard.view"]))
        dep = make_user("dep@a.ng")
        Membership.objects.create(user=dep, school=self.school, role=role)
        self.client.force_login(dep)
        r = self.client.get(reverse("accounts:join_codes"))
        self.assertContains(r, self.school.teacher_join_code)
        self.assertNotContains(r, "School Nurse")
        r = self.client.post(reverse("accounts:join_codes"), {"role": self.role("nurse").pk, "change": "on"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(StaffJoinCode.objects.filter(role=self.role("nurse")).exists())

    def test_switches_and_audit(self):
        self.client.force_login(self.head)
        url = reverse("accounts:join_codes")
        nurse = self.role("nurse")
        r = self.client.post(url, {"role": nurse.pk, "change": "on"}, follow=True)
        self.assertContains(r, "The School Nurse code is on")
        jc = StaffJoinCode.objects.get(role=nurse)
        self.assertTrue(jc.active)
        self.assertEqual(jc.created_by, self.head)
        self.assertContains(r, jc.code)
        self.assertContains(r, 'data-copy="%s"' % jc.code)
        old = jc.code
        self.client.post(url, {"role": nurse.pk, "change": "new_code"})
        jc.refresh_from_db()
        self.assertNotEqual(old, jc.code)
        self.assertIsNotNone(jc.rotated_at)
        self.client.post(url, {"role": nurse.pk, "change": "approval_off"})
        self.client.post(url, {"role": nurse.pk, "change": "off"})
        jc.refresh_from_db()
        self.assertEqual((jc.active, jc.requires_approval), (False, False))
        actions = set(AuditLog.objects.filter(school=self.school, action__startswith="join.code")
                      .values_list("action", flat=True))
        self.assertEqual(actions, {"join.code_on", "join.code_rotated", "join.code_approval_off", "join.code_off"})
        # The code itself is never written to the audit log.
        self.assertFalse(AuditLog.objects.filter(summary__contains=jc.code).exists())
        self.assertFalse(AuditLog.objects.filter(summary__contains=old).exists())
        r = self.client.post(url, {"role": nurse.pk, "change": "bogus"}, follow=True)
        self.assertContains(r, "Unknown change")

    def test_settings_and_dashboard_links(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("accounts:settings")), "Join codes")
        self.assertContains(self.client.get(reverse("dashboard:home")), reverse("accounts:join_codes"))

    def test_sync_permissions_gives_existing_schools_the_new_permission(self):
        perm = Permission.objects.get(code="join.staff_codes")
        for key in ("head_admin", "admin"):
            r = self.role(key)
            self.assertTrue(r.permissions.filter(pk=perm.pk).exists())
            r.permissions.remove(perm)  # as if the school existed before this release
            r.offered_codes = [c for c in r.offered_codes if c != "join.staff_codes"]
            r.save()
        self.assertFalse(self.hm.role.permissions.filter(code="join.staff_codes").exists())
        acc.sync_permissions()
        acc.sync_system_roles()
        for key in ("head_admin", "admin"):
            self.assertTrue(self.role(key).permissions.filter(code="join.staff_codes").exists(), key)
        self.assertFalse(self.role("teacher").permissions.filter(code="join.staff_codes").exists())
        self.assertFalse(self.role("principal").permissions.filter(code="join.staff_codes").exists())


class OmegaAndHelpTests(Base):
    def propose(self, m, name, **args):
        out = tools.TOOLS[name]["fn"](m, **args)
        conv = ai.new_conversation(m)
        return AIAction.objects.create(school=self.school, conversation=conv, user=m.user, tool=name,
                                       args=out["args"], summary=out["summary"], steps=out["steps"])

    def test_turn_on_code_with_confirm(self):
        self.assertFalse(tools.allowed(self.tm, "set_join_code"))
        self.assertTrue(tools.allowed(self.hm, "set_join_code"))
        a = self.propose(self.hm, "set_join_code", role="nurse", change="turn_on")
        self.assertIn("School Nurse", a.summary)
        self.assertFalse(StaffJoinCode.objects.filter(role=self.role("nurse"), active=True).exists())
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        jc = StaffJoinCode.objects.get(role=self.role("nurse"))
        self.assertTrue(jc.active)
        a.refresh_from_db()
        self.assertNotIn(jc.code, str(a.result))
        old = jc.code
        a = self.propose(self.hm, "set_join_code", role="Bus Driver", change="new_code")
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertEqual(old, StaffJoinCode.objects.get(role=self.role("nurse")).code)
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["set_join_code"]["fn"](self.hm, role="admin", change="turn_on")
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["set_join_code"]["fn"](self.hm, role="parent", change="turn_on")

    def test_status_never_reveals_codes(self):
        jc = self.turn_on("nurse")
        out = tools.TOOLS["join_codes_status"]["fn"](self.hm)
        self.assertNotIn(jc.code, str(out))
        self.assertNotIn(self.school.teacher_join_code, str(out))
        nurse = next(r for r in out["roles"] if r["role"] == "School Nurse")
        self.assertTrue(nurse["code_on"])

    def test_approve_and_decline_with_confirm(self):
        jc = self.turn_on("nurse")
        pm = acc.join_with_code(make_user("ngozi@a.ng", "Ngozi Okafor"), jc.code)
        pm2 = acc.join_with_code(make_user("bayo@a.ng", "Bayo Ade"), jc.code)
        self.assertEqual(len(tools.TOOLS["join_requests"]["fn"](self.hm)["waiting"]), 2)
        self.assertFalse(tools.allowed(self.tm, "decide_join_request"))
        a = self.propose(self.hm, "decide_join_request", person="Ngozi", decision="approve")
        self.assertIn("Approve Ngozi Okafor", a.summary)
        pm.refresh_from_db()
        self.assertEqual(pm.status, Membership.PENDING)
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        pm.refresh_from_db()
        self.assertEqual(pm.status, Membership.ACTIVE)
        a = self.propose(self.hm, "decide_join_request", person="bayo@a.ng", decision="decline")
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertFalse(Membership.objects.filter(pk=pm2.pk).exists())
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["decide_join_request"]["fn"](self.hm, person="Ngozi", decision="approve")

    def test_pages_and_help(self):
        from apps.ai.navigate import resolve
        from apps.help import content
        self.assertEqual(resolve(self.hm, "join_codes")[0], reverse("accounts:join_codes"))
        self.assertEqual(resolve(self.hm, "staff_waiting")[0], reverse("accounts:members"))
        self.assertEqual(content.search("how do I add a nurse?")[0]["slug"], "tutorial-staff-join-codes")
        self.assertIn("Join codes", content.get("tutorial-staff-join-codes")["body"])
        self.assertIn("Staff", content.get("getting-started-staff")["body"])
        self.assertEqual(content.search("joined with a code waiting for approval")[0]["slug"], "faq-waiting-approval")
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("help:article", args=["tutorial-staff-join-codes"])).status_code,
                         200)
