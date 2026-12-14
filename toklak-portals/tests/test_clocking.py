"""Gate clocking: rotating gate codes, staff clock in/out, lateness/absence rules, corrections,
student ID cards at the gate, guardian notices, register mismatch flags, permissions, reports, Omega."""
import datetime
from urllib.parse import urlencode

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.ai import services as ai
from apps.ai import tools
from apps.ai.models import AIAction
from apps.attendance import services as att
from apps.attendance.models import AttendanceRecord
from apps.clocking import services as S
from apps.clocking import tokens
from apps.clocking.models import ClockCorrection, Gate, StaffClock, StaffDuty, StudentCard, StudentGateLog
from apps.core.models import AuditLog
from apps.events.models import Event
from apps.familylink import services as fam
from apps.familylink.models import GuardianRelationship
from apps.notifications.models import Notification
from apps.ops.models import LeaveRequest
from apps.reports import charts
from apps.reports import services as rep
from apps.safeguard.models import Consent
from apps.staff.models import StaffProfile
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta
UA = "Mozilla/5.0 (Linux; Android 12) Chrome/120 Mobile"


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


def at(day, h, m=0):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(h, m)))


def last_week_monday():
    return TODAY - D(days=TODAY.weekday() + 7)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head Okoro")
        self.school = acc.provision_school(name="Alpha College", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)
        self.year = ac.create_year(school=self.school, name="Y", start_date=TODAY - D(60), end_date=TODAY + D(300),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="First", order=1, start_date=TODAY - D(20),
                                   end_date=TODAY + D(60), make_current=True)
        self.teacher = user("t@a.ng", "Ada Eze")
        self.tm = acc.join_with_teacher_code(self.teacher, self.school.teacher_join_code)
        self.cls = ac.save_class(school=self.school, data={"name": "JSS 1A", "class_teacher": self.teacher})
        self.cls2 = ac.save_class(school=self.school, data={"name": "JSS 2A"})
        self.chinedu = self.kid("Chinedu", "Okafor", "A1")
        self.zara = self.kid("Zara", "Okafor", "A2")
        self.ben = self.kid("Ben", "Eze", "B1", cls=self.cls2)
        self.family = fam.create_family(school=self.school, name="Okafor family")
        self.mum = self.parent("mum@a.ng", "Mum Okafor", [self.chinedu, self.zara], family=self.family)
        self.dad = self.parent("dad@a.ng", "Dad Okafor", [self.chinedu, self.zara], family=self.family,
                               restricted=[self.zara])
        self.eze = self.parent("eze@a.ng", "Mrs Eze", [self.ben])
        self.gate_user = self.staff("gate@a.ng", "gate", "Gate Musa")
        self.gm = Membership.objects.get(user=self.gate_user)
        self.cfg = S.settings_for(self.school)
        self.gate = S.gates(self.school)[0]

    def kid(self, first, last, adm, cls=None):
        s = stu.register_student(school=self.school, data={"first_name": first, "last_name": last,
                                                           "gender": "male"}, admission_number=adm)
        ac.enroll(student=s, school_class=cls or self.cls, year=self.year)
        return s

    def parent(self, email, name, children, family=None, restricted=()):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name=name, email=email, family=family)
        for c in children:
            fam.link_guardian(student=c, guardian=g, relationship="mother")
            if c in restricted:
                GuardianRelationship.objects.filter(guardian=g, student=c).update(custody_restricted=True)
        inv = acc.create_invitation(actor_membership=self.hm, email=email,
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        u = user(email, name)
        acc.accept_invitation(u, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        return u

    def staff(self, email, key, name="Staff"):
        u = user(email, name)
        acc.accept_invitation(u, acc.create_invitation(actor_membership=self.hm, email=email,
                                                       role=Role.objects.get(school=self.school, key=key)))
        return u

    def code(self, gate=None, now=None):
        return tokens.short_code(gate or self.gate, tokens.window(now))

    def payload(self, gate=None, now=None):
        return tokens.qr_payload(gate or self.gate, tokens.window(now))

    def backdate_members(self, days=90):
        Membership.objects.filter(school=self.school).update(created_at=timezone.now() - D(days))
        for name in ("hm", "tm", "gm"):
            getattr(self, name).refresh_from_db()


# ================================================================ tokens

class TokenTests(Base):
    def test_rotation_and_expiry(self):
        t0 = 1_800_000_000.0
        w = tokens.window(t0)
        gates = [self.gate]
        self.assertNotEqual(tokens.short_code(self.gate, w), tokens.short_code(self.gate, w + 1))
        self.assertNotEqual(tokens.qr_payload(self.gate, w), tokens.qr_payload(self.gate, w + 1))
        self.assertEqual(len(tokens.short_code(self.gate, w)), 6)
        for raw, method in ((tokens.qr_payload(self.gate, w), "scan"), (tokens.short_code(self.gate, w), "code")):
            self.assertEqual(tokens.verify(self.school, raw, gates, now=t0), (self.gate, method))
            self.assertEqual(tokens.verify(self.school, raw, gates, now=t0 + 30), (self.gate, method))  # previous window
            with self.assertRaises(tokens.TokenError):
                tokens.verify(self.school, raw, gates, now=t0 + 61)  # two windows later: expired
        with self.assertRaisesRegex(tokens.TokenError, "expired"):
            tokens.verify(self.school, tokens.qr_payload(self.gate, w), gates, now=t0 + 90)
        # lower case and spaces in the typed code are fine
        c = tokens.short_code(self.gate, w)
        self.assertEqual(tokens.verify(self.school, f"{c[:3].lower()} {c[3:]}", gates, now=t0)[0], self.gate)

    def test_tampered_and_foreign_codes_rejected(self):
        school2 = acc.provision_school(name="Beta", head_user=user("h2@b.ng", "H2"))
        gate2 = S.gates(school2)[0]
        gates = [self.gate]
        with self.assertRaisesRegex(tokens.TokenError, "another school"):
            tokens.verify(self.school, self.payload(gate2), gates)
        with self.assertRaises(tokens.TokenError):
            tokens.verify(self.school, self.code(gate2), gates)
        good = self.payload()
        bad = good[:-1] + ("0" if good[-1] != "0" else "1")
        with self.assertRaisesRegex(tokens.TokenError, "isn't valid"):
            tokens.verify(self.school, bad, gates)
        self.gate.is_active = False
        self.gate.save()
        with self.assertRaises(tokens.TokenError):
            tokens.verify(self.school, good, S.gates(self.school))
        with self.assertRaises(tokens.TokenError):
            tokens.verify(self.school, "TOKLAK-GATE:1.2", gates)

    def test_kiosk_code_endpoint(self):
        self.client.force_login(self.gate_user)
        r = self.client.get(reverse("clocking:kiosk_code", args=[self.gate.pk]))
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn("<svg", d["svg"])
        self.assertEqual(d["code"].replace(" ", ""), self.code())
        self.assertTrue(1 <= d["seconds_left"] <= 30)
        self.assertIn("no-cache", r["Cache-Control"])
        r = self.client.get(reverse("clocking:kiosk"))
        self.assertRedirects(r, reverse("clocking:kiosk_gate", args=[self.gate.pk]))
        r = self.client.get(reverse("clocking:kiosk_gate", args=[self.gate.pk]))
        self.assertContains(r, "Scan to clock in / out")
        self.assertContains(r, "wakeLock")
        self.assertContains(r, "Alpha College")
        for u in (self.teacher, self.mum):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse("clocking:kiosk_code", args=[self.gate.pk])).status_code, 403)
            self.assertEqual(self.client.get(reverse("clocking:kiosk_gate", args=[self.gate.pk])).status_code, 403)


# ================================================================ staff clock in / out

class StaffClockTests(Base):
    def scan(self, code, follow=False):
        return self.client.post(reverse("clocking:me_scan"), {"code": code}, HTTP_USER_AGENT=UA, follow=follow)

    def test_in_then_out_with_confirm(self):
        self.client.force_login(self.teacher)
        r = self.scan(self.payload())
        self.assertContains(r, "Clock IN now?")
        self.assertFalse(StaffClock.objects.exists())  # nothing until confirmed
        r = self.client.post(reverse("clocking:me_scan"), {"confirm": "1", "action": "in"}, HTTP_USER_AGENT=UA)
        self.assertRedirects(r, reverse("clocking:me"))
        c = StaffClock.objects.get(user=self.teacher)
        self.assertEqual((c.date, c.in_method, c.in_gate, c.in_device), (TODAY, "scan", self.gate, UA))
        self.assertIsNotNone(c.in_at)
        self.assertTrue(AuditLog.objects.filter(action="clocking.clock_in", school=self.school).exists())
        # an accidental second scan straight away is refused
        r = self.scan(self.code(), follow=True)
        self.assertContains(r, "just now")
        # later: the next scan clocks out (typed code this time)
        StaffClock.objects.filter(pk=c.pk).update(in_at=timezone.now() - D(hours=3))
        r = self.scan(self.code().lower())
        self.assertContains(r, "Clock OUT now?")
        self.client.post(reverse("clocking:me_scan"), {"confirm": "1", "action": "out"})
        c.refresh_from_db()
        self.assertEqual(c.out_method, "code")
        self.assertIsNotNone(c.out_at)
        r = self.scan(self.code(), follow=True)
        self.assertContains(r, "already clocked in")
        self.assertEqual(StaffClock.objects.count(), 1)

    def test_phone_camera_link_opens_confirm(self):
        """The gate QR holds a link, so an iPhone's own camera app can open it."""
        self.client.force_login(self.teacher)
        url = reverse("clocking:me") + "?" + urlencode({"g": self.payload()})
        r = self.client.get(url)
        self.assertContains(r, "Clock IN now?")
        self.assertFalse(StaffClock.objects.exists())
        # the in-app scanner may also send the whole link
        r = self.scan("https://toklak.example" + url)
        self.assertContains(r, "Clock IN now?")

    def test_slow_confirm_and_tampered_action_rejected(self):
        self.client.force_login(self.teacher)
        self.scan(self.code())
        s = self.client.session
        s["clocking_pending"]["at"] = (timezone.now() - D(minutes=5)).isoformat()
        s.save()
        r = self.client.post(reverse("clocking:me_scan"), {"confirm": "1", "action": "in"}, follow=True)
        self.assertContains(r, "took too long")
        self.scan(self.code())
        r = self.client.post(reverse("clocking:me_scan"), {"confirm": "1", "action": "out"}, follow=True)
        self.assertContains(r, "Scan the gate code again")
        r = self.client.post(reverse("clocking:me_scan"), {"confirm": "1", "action": "in"}, follow=True)
        self.assertContains(r, "Scan the gate code again")  # pending was used up
        self.assertFalse(StaffClock.objects.exists())

    def test_non_staff_and_rate_limit(self):
        for u in (self.mum,):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse("clocking:me")).status_code, 403)
            self.assertEqual(self.scan(self.code()).status_code, 403)
        with self.assertRaisesRegex(S.ClockError, "Only school staff"):
            S.check_code(Membership.objects.get(user=self.mum), self.code())
        for _ in range(S.STAFF_FAIL_LIMIT):
            with self.assertRaises(S.ClockError):
                S.check_code(self.tm, "ZZZZZZ")
        with self.assertRaisesRegex(S.ClockError, "Too many wrong codes"):
            S.check_code(self.tm, self.code())
        self.assertEqual(S.check_code(self.gm, self.code())[0], self.gate)  # others unaffected

    def test_forgot_to_clock_in_leaving_now(self):
        noon = at(TODAY, 13)
        p = S.preview(self.tm, self.code(now=noon.timestamp()), now=noon)
        self.assertTrue(p["can_out_only"])
        S.record(self.tm, gate=self.gate, method="code", action="out_only", at=noon)
        c = StaffClock.objects.get(user=self.teacher)
        self.assertIsNone(c.in_at)
        self.assertEqual(c.out_at, noon)


# ================================================================ lateness / absence rules

class RuleTests(Base):
    def setUp(self):
        super().setUp()
        self.backdate_members()
        self.mon = last_week_monday()
        self.cfg.tracking_from = self.mon - D(30)
        self.cfg.save()
        self.fri_evening = at(self.mon + D(4), 18)

    def week(self, m=None, now=None):
        m = m or self.tm
        rows = S.staff_days(self.school, [m], self.mon, self.mon + D(6), now=now or self.fri_evening)[m.user_id]
        return {r["date"]: r for r in rows}

    def clk(self, day, h_in, m_in, h_out=None, m_out=0, u=None):
        return StaffClock.objects.create(school=self.school, user=u or self.teacher, date=day, in_at=at(day, h_in, m_in),
                                         out_at=at(day, h_out, m_out) if h_out is not None else None)

    def test_late_left_early_absent(self):
        mon, tue, wed, thu, fri = (self.mon + D(i) for i in range(5))
        self.clk(mon, 7, 35, 15, 45)    # within grace (7:30 + 10)
        self.clk(tue, 7, 45, 15, 0)     # late 15 min, left early
        self.clk(wed, 7, 20)            # no clock-out
        # thursday: nothing → absent; friday: approved leave
        LeaveRequest.objects.create(school=self.school, user=self.teacher, kind="sick", start_date=fri, end_date=fri,
                                    status=LeaveRequest.APPROVED)
        w = self.week()
        self.assertEqual((w[mon]["status"], w[mon]["late"], w[mon]["left_early"]), ("present", False, False))
        self.assertEqual((w[tue]["late"], w[tue]["minutes_late"], w[tue]["left_early"]), (True, 15, True))
        self.assertTrue(w[wed]["no_out"])
        self.assertEqual(w[thu]["status"], "absent")
        self.assertEqual((w[fri]["status"], w[fri]["label"]), ("leave", "Sick leave"))
        self.assertEqual(w[mon + D(5)]["status"], "off")  # Saturday
        self.assertEqual(w[mon]["hours"], 8.17)
        s = S.summarise(list(w.values()))
        self.assertEqual((s["working_days"], s["present"], s["late"], s["left_early"], s["absent"], s["leave"]),
                         (5, 3, 1, 1, 1, 1))
        self.assertEqual(s["avg_arrival_label"], "7:33am")
        # pending leave doesn't count
        LeaveRequest.objects.update(status=LeaveRequest.PENDING)
        self.assertEqual(self.week()[fri]["status"], "absent")

    def test_holidays_terms_duty_and_settings(self):
        mon, tue, wed = self.mon, self.mon + D(1), self.mon + D(2)
        Event.objects.create(school=self.school, title="Independence Day", category="holiday", starts_on=mon)
        Event.objects.create(school=self.school, title="Cancelled break", category="holiday", starts_on=tue,
                             cancelled_at=timezone.now())
        StaffDuty.objects.create(school=self.school, user=self.teacher, date=wed, reason="WAEC supervision")
        w = self.week()
        self.assertEqual((w[mon]["status"], w[mon]["label"]), ("holiday", "Independence Day"))
        self.assertEqual(w[tue]["status"], "absent")
        self.assertEqual(w[wed]["status"], "duty")
        # between terms is not a working day (the year started 60 days ago, the term 20 days ago)
        gap = TODAY - D(40)
        self.assertEqual(S.closed_days(self.school, gap, gap), {gap: "Term break"})
        # counting starts from the tracking date
        self.cfg.tracking_from = tue + D(1)
        self.cfg.save()
        self.assertEqual(self.week()[tue]["status"], "untracked")
        # exempt roles are never expected
        self.cfg.exempt_roles = ["teacher"]
        self.cfg.save()
        self.assertNotIn(self.tm.pk, [m.pk for m in S.expected_staff(self.school)])
        # Saturday as a working day
        self.cfg.working_days = "012345"
        self.cfg.tracking_from = self.mon - D(30)
        self.cfg.save()
        self.assertEqual(self.week(now=at(self.mon + D(6), 20))[self.mon + D(5)]["status"], "absent")

    def test_today_not_yet_and_category_times(self):
        today_8 = at(TODAY, 7, 0)
        r = S.staff_days(self.school, [self.tm], TODAY, TODAY, now=today_8)[self.tm.user_id][0]
        if r["working"]:
            self.assertEqual((r["status"], r["late"]), ("not_yet", False))
            r = S.staff_days(self.school, [self.tm], TODAY, TODAY, now=at(TODAY, 9))[self.tm.user_id][0]
            self.assertEqual((r["status"], r["late"]), ("not_yet", True))
            r = S.staff_days(self.school, [self.tm], TODAY, TODAY, now=at(TODAY, 18))[self.tm.user_id][0]
            self.assertEqual(r["status"], "absent")
        StaffProfile.objects.create(school=self.school, user=self.teacher, employment_type="part_time")
        self.cfg.category_times = {"part_time": ["09:00", "13:00"]}
        self.cfg.save()
        self.clk(self.mon, 8, 55, 13, 5)
        w = self.week()
        self.assertEqual((w[self.mon]["late"], w[self.mon]["left_early"]), (False, False))

    def test_settings_page_saves_rules(self):
        self.client.force_login(self.head)
        r = self.client.post(reverse("clocking:settings"), {
            "action": "rules", "resumption_time": "08:00", "closing_time": "16:00", "grace_minutes": "5",
            "working_days": ["0", "1", "2", "3", "4", "5"], "tracking_from": TODAY.isoformat(),
            "student_start_time": "08:00", "register_cutoff": "09:30", "start_part_time": "09:00",
            "end_part_time": "13:00", "exempt_roles": ["driver", "not-a-role"]})
        self.assertRedirects(r, reverse("clocking:settings"))
        self.cfg.refresh_from_db()
        self.assertEqual((self.cfg.resumption_time, self.cfg.grace_minutes, self.cfg.working_days),
                         (datetime.time(8), 5, "012345"))
        self.assertEqual(self.cfg.category_times, {"part_time": ["09:00", "13:00"]})
        self.assertEqual(self.cfg.exempt_roles, ["driver"])
        self.assertTrue(AuditLog.objects.filter(action="clocking.settings_saved").exists())
        r = self.client.post(reverse("clocking:settings"), {"action": "rules", "resumption_time": "16:00",
                                                            "closing_time": "08:00", "grace_minutes": "5",
                                                            "working_days": ["0"], "tracking_from": TODAY.isoformat(),
                                                            "student_start_time": "08:00",
                                                            "register_cutoff": "09:30"}, follow=True)
        self.assertContains(r, "Closing time must be after resumption time")
        self.client.post(reverse("clocking:settings"), {"action": "gate_add", "name": "Back gate"})
        self.assertTrue(Gate.objects.filter(school=self.school, name="Back gate").exists())
        self.client.post(reverse("clocking:settings"), {"action": "duty_add", "user": self.teacher.pk,
                                                        "date": TODAY.isoformat(), "reason": "Training"})
        self.assertTrue(StaffDuty.objects.filter(user=self.teacher, date=TODAY).exists())
        # two gates now: the kiosk asks which
        self.client.force_login(self.gate_user)
        self.assertContains(self.client.get(reverse("clocking:kiosk")), "Back gate")


# ================================================================ corrections

class CorrectionTests(Base):
    def test_request_approve_and_rules(self):
        self.backdate_members()
        day = TODAY - D(1)
        StaffClock.objects.create(school=self.school, user=self.teacher, date=day, in_at=at(day, 7, 20))
        self.client.force_login(self.teacher)
        r = self.client.post(reverse("clocking:correction_new"), {"date": day.isoformat(), "kind": "out",
                                                                  "time": "07:00", "reason": "Battery died"},
                             follow=True)
        self.assertContains(r, "must be later")
        self.client.post(reverse("clocking:correction_new"), {"date": day.isoformat(), "kind": "out",
                                                              "time": "15:45", "reason": "Battery died"})
        c = ClockCorrection.objects.get(user=self.teacher)
        self.assertEqual(c.status, "pending")
        self.assertTrue(Notification.objects.filter(user=self.head, title__startswith="Clocking correction").exists())
        with self.assertRaisesRegex(S.ClockError, "already asked"):
            S.request_correction(self.tm, day=day, kind="out", time=datetime.time(15, 45), reason="again")
        # teachers can't decide
        self.assertEqual(self.client.get(reverse("clocking:corrections")).status_code, 403)
        with self.assertRaises(S.ClockError):
            S.decide_correction(self.tm, c, approve=True)
        self.client.force_login(self.head)
        r = self.client.get(reverse("clocking:corrections"))
        self.assertContains(r, "Battery died")
        self.client.post(reverse("clocking:corrections"), {"pk": c.pk, "decision": "approve", "note": "OK"})
        c.refresh_from_db()
        self.assertEqual((c.status, c.decided_by), ("approved", self.head))
        clk = StaffClock.objects.get(user=self.teacher, date=day)
        self.assertEqual((clk.out_at, clk.out_method), (at(day, 15, 45), "correction"))
        self.assertTrue(Notification.objects.filter(user=self.teacher, title__contains="was approved").exists())
        self.assertTrue(AuditLog.objects.filter(action="clocking.correction_approved").exists())
        with self.assertRaisesRegex(S.ClockError, "already been decided"):
            S.decide_correction(self.hm, c, approve=False)

    def test_self_approval_and_decline(self):
        principal = self.staff("p@a.ng", "principal", "Principal")
        pm = Membership.objects.get(user=principal)
        day = TODAY - D(1)
        c = S.request_correction(pm, day=day, kind="in", time=datetime.time(7, 25), reason="Forgot")
        with self.assertRaisesRegex(S.ClockError, "Someone else"):
            S.decide_correction(pm, c, approve=True)
        S.decide_correction(self.hm, c, approve=False, note="You were not in")
        c.refresh_from_db()
        self.assertEqual(c.status, "rejected")
        self.assertFalse(StaffClock.objects.filter(user=principal).exists())
        with self.assertRaises(S.ClockError):
            S.request_correction(pm, day=TODAY + D(1), kind="in", time=datetime.time(7), reason="future")


# ================================================================ students at the gate

class StudentGateTests(Base):
    def card(self, s):
        return S.card_payload(S.card_for(s))

    def scan(self, raw):
        return self.client.post(reverse("clocking:kiosk_card", args=[self.gate.pk]), {"code": raw}).json()

    def test_card_scan_in_out_and_notices(self):
        self.client.force_login(self.gate_user)
        d = self.scan(self.card(self.zara))
        self.assertEqual((d["ok"], d["action"], d["class"]), (True, "arrive", "JSS 1A"))
        g = StudentGateLog.objects.get(student=self.zara)
        self.assertEqual((g.in_method, g.in_by, g.in_gate), ("card", self.gate_user, self.gate))
        n = Notification.objects.get(user=self.mum, category="gate")
        self.assertTrue(n.title.startswith("Zara arrived at school at "), n.title)
        self.assertFalse(Notification.objects.filter(user=self.dad, category="gate").exists())  # custody restricted
        self.assertFalse(Notification.objects.filter(user=self.eze, category="gate").exists())
        d = self.scan(self.card(self.zara))
        self.assertEqual(d["action"], "repeat")  # same card again straight away
        StudentGateLog.objects.filter(pk=g.pk).update(arrived_at=timezone.now() - D(hours=3))
        d = self.scan(self.card(self.zara))
        self.assertEqual(d["action"], "leave")
        g.refresh_from_db()
        self.assertIsNotNone(g.left_at)
        self.assertTrue(Notification.objects.filter(user=self.mum, title__startswith="Zara left school at ").exists())
        self.assertEqual(self.scan(self.card(self.zara))["action"], "repeat")
        # Chinedu: both parents told
        self.scan(self.card(self.chinedu))
        self.assertEqual(Notification.objects.filter(category="gate", title__startswith="Chinedu arrived").count(), 2)
        self.assertTrue(AuditLog.objects.filter(action="clocking.student_arrived").exists())

    def test_guardian_without_attendance_access_not_told(self):
        GuardianRelationship.objects.filter(guardian__user=self.eze).update(can_view_attendance=False)
        S.record_student(self.gm, self.ben, gate=self.gate, method="card")
        self.assertFalse(Notification.objects.filter(user=self.eze, category="gate").exists())

    def test_replace_card_and_foreign_cards(self):
        old = self.card(self.ben)
        self.client.force_login(self.head)
        r = self.client.post(reverse("clocking:card_replace", args=[self.ben.pk]))
        self.assertEqual(r.status_code, 302)
        new = self.card(self.ben)
        self.assertNotEqual(old, new)
        self.assertEqual(StudentCard.objects.get(student=self.ben).times_replaced, 1)
        self.assertTrue(AuditLog.objects.filter(action="clocking.card_replaced").exists())
        self.client.force_login(self.gate_user)
        d = self.scan(old)
        self.assertFalse(d["ok"])
        self.assertIn("isn't valid", d["message"])
        self.assertTrue(self.scan(new)["ok"])
        school2 = acc.provision_school(name="Beta", head_user=user("h2@b.ng", "H2"))
        x = stu.register_student(school=school2, data={"first_name": "X", "last_name": "Y", "gender": "male"},
                                 admission_number="X1")
        self.assertFalse(self.scan(S.card_payload(S.card_for(x)))["ok"])
        self.assertFalse(self.scan("TOKLAK-BUS:whatever")["ok"])
        # withdrawn students' cards stop working
        from apps.students.models import Student
        Student.objects.filter(pk=self.chinedu.pk).update(status=Student.WITHDRAWN)
        self.assertFalse(self.scan(self.card(self.chinedu))["ok"])

    def test_typed_admission_number_with_confirm(self):
        self.client.force_login(self.gate_user)
        url = reverse("clocking:kiosk_admission", args=[self.gate.pk])
        r = self.client.post(url, {"admission": "b1"})
        self.assertContains(r, "Ben Eze")
        self.assertContains(r, "JSS 2A")
        self.assertFalse(StudentGateLog.objects.exists())
        r = self.client.post(url, {"confirm": "1", "student": self.ben.pk, "admission": "B1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(StudentGateLog.objects.get(student=self.ben).in_method, "admission")
        r = self.client.post(url, {"admission": "NOPE"}, follow=True)
        self.assertContains(r, "No student has that admission number")

    def test_only_gate_officers_scan(self):
        for u in (self.teacher, self.mum):
            self.client.force_login(u)
            r = self.client.post(reverse("clocking:kiosk_card", args=[self.gate.pk]), {"code": self.card(self.ben)})
            self.assertEqual(r.status_code, 403)
        with self.assertRaises(S.ClockError):
            S.record_student(self.tm, self.ben, gate=self.gate, method="card")
        sec = self.staff("sec@a.ng", "security_officer")
        self.assertTrue(Membership.objects.get(user=sec).has_perm("clocking.gate"))

    def test_kiosk_student_mode_renders(self):
        self.client.force_login(self.gate_user)
        r = self.client.get(reverse("clocking:kiosk_gate", args=[self.gate.pk]) + "?mode=students")
        self.assertContains(r, "Start camera")
        self.assertContains(r, "BarcodeDetector")
        self.assertContains(r, "admission number")


# ================================================================ register mismatch (read-only)

class RegisterFlagTests(Base):
    def test_absent_in_register_flags_and_tells_class_teacher(self):
        S.record_student(self.gm, self.chinedu, gate=self.gate, method="card")
        S.record_student(self.gm, self.zara, gate=self.gate, method="card")
        marks = {self.chinedu.pk: ("absent", ""), self.zara.pk: ("present", "")}
        att.save_register(membership=self.tm, school_class=self.cls, day=TODAY, marks=marks)
        # the register itself is unchanged
        self.assertEqual(AttendanceRecord.objects.get(student=self.chinedu, date=TODAY).status, "absent")
        flags = S.register_flags(self.school, TODAY, now=at(TODAY, 8))
        self.assertEqual([(f["student"], f["reason"]) for f in flags],
                         [(self.chinedu, "Marked absent in the class register")])
        n = Notification.objects.get(user=self.teacher, category="attendance",
                                     title__startswith="Check the register")
        self.assertIn("Chinedu Okafor", n.title)
        self.assertIn(reverse("attendance:register", args=[self.cls.pk]), n.url)
        # re-saving the register doesn't notify twice
        att.save_register(membership=self.tm, school_class=self.cls, day=TODAY,
                          marks={self.chinedu.pk: ("absent", "x"), self.zara.pk: ("present", "")})
        self.assertEqual(Notification.objects.filter(user=self.teacher, title__startswith="Check the register")
                         .count(), 1)

    def test_not_on_register_by_cutoff(self):
        S.record_student(self.gm, self.ben, gate=self.gate, method="card")
        self.assertEqual(S.register_flags(self.school, TODAY, now=at(TODAY, 8)), [])  # before the check time
        flags = S.register_flags(self.school, TODAY, now=at(TODAY, 11))
        self.assertEqual(len(flags), 1)
        self.assertIn("Not on the class register by 10:00am", flags[0]["reason"])
        AttendanceRecord.objects.create(school=self.school, student=self.ben, school_class=self.cls2, date=TODAY,
                                        status="late")
        self.assertEqual(S.register_flags(self.school, TODAY, now=at(TODAY, 11)), [])
        # absent at the gate scan time too: a student marked absent first, scanned later
        AttendanceRecord.objects.create(school=self.school, student=self.chinedu, school_class=self.cls, date=TODAY,
                                        status="absent")
        S.record_student(self.gm, self.chinedu, gate=self.gate, method="card")
        self.assertTrue(Notification.objects.filter(user=self.teacher, title__contains="Chinedu").exists())
        self.client.force_login(self.head)
        r = self.client.get(reverse("clocking:today"))
        self.assertContains(r, "Check these students")
        self.assertContains(r, "Chinedu Okafor")


# ================================================================ permissions and pages

class PermissionPageTests(Base):
    def test_roles_and_sync_permissions(self):
        codes = set(Role.objects.get(school=self.school, key="gate").permissions.values_list("code", flat=True))
        self.assertIn("clocking.gate", codes)
        self.assertFalse(codes & {"payroll.manage", "clocking.manage", "clocking.view", "students.view",
                                  "finance.manage"})
        for key in ("head_admin", "admin"):
            r = Role.objects.get(school=self.school, key=key)
            for code in ("clocking.view", "clocking.gate", "clocking.manage"):
                self.assertTrue(r.permissions.filter(code=code).exists(), f"{key} {code}")
        self.assertTrue(Role.objects.get(school=self.school, key="security_officer").permissions.filter(
            code="clocking.gate").exists())
        for key in ("principal", "hr_manager"):
            self.assertTrue(Role.objects.get(school=self.school, key=key).permissions.filter(
                code="clocking.manage").exists())
        self.assertFalse(Role.objects.get(school=self.school, key="teacher").permissions.filter(
            code__startswith="clocking.").exists())
        # a school created before this release
        school2 = acc.provision_school(name="Beta", head_user=user("h2@b.ng", "H2"))
        Role.objects.filter(school=school2, key="gate").delete()
        sec = Role.objects.get(school=school2, key="security_officer")
        sec.permissions.remove(*sec.permissions.filter(code="clocking.gate"))
        sec.offered_codes = [c for c in sec.offered_codes if c != "clocking.gate"]
        sec.save()
        acc.sync_system_roles()
        self.assertTrue(Role.objects.get(school=school2, key="gate").permissions.filter(code="clocking.gate").exists())
        self.assertTrue(sec.permissions.filter(code="clocking.gate").exists())

    def test_gate_officer_and_teacher_limits(self):
        self.client.force_login(self.gate_user)
        for name in ("staff:payroll", "clocking:settings", "clocking:today", "clocking:history", "clocking:cards",
                     "clocking:corrections", "students:list"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(self.client.get(reverse("clocking:me")).status_code, 200)  # gate officers clock too
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, reverse("clocking:kiosk"))
        self.client.force_login(self.teacher)
        for name in ("clocking:settings", "clocking:kiosk", "clocking:today", "clocking:cards", "clocking:summary"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, reverse("clocking:me"))
        self.assertNotContains(r, reverse("clocking:kiosk"))
        self.assertEqual(self.client.get(reverse("clocking:staff_person", args=[self.teacher.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("clocking:staff_person", args=[self.head.pk])).status_code, 403)

    def test_parents_see_only_their_children(self):
        S.record_student(self.gm, self.chinedu, gate=self.gate, method="card")
        S.record_student(self.gm, self.ben, gate=self.gate, method="card")
        self.client.force_login(self.mum)
        r = self.client.get(reverse("clocking:student_person", args=[self.chinedu.pk]))
        self.assertContains(r, "Chinedu Okafor")
        self.assertEqual(self.client.get(reverse("clocking:student_person", args=[self.ben.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("clocking:today")).status_code, 403)
        self.assertContains(self.client.get(reverse("familylink:portal")), "At the school gate today")
        self.client.force_login(self.dad)
        self.assertEqual(self.client.get(reverse("clocking:student_person", args=[self.zara.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("clocking:student_person", args=[self.chinedu.pk])).status_code, 200)
        self.client.force_login(self.mum)
        self.assertContains(self.client.get(reverse("notifications:preferences")), "Gate arrivals")

    def test_pages_render_for_admin(self):
        self.backdate_members()
        StaffClock.objects.create(school=self.school, user=self.teacher, date=TODAY, in_at=timezone.now())
        S.record_student(self.gm, self.chinedu, gate=self.gate, method="card")
        ClockCorrection.objects.create(school=self.school, user=self.teacher, date=TODAY - D(1), time="15:00",
                                       reason="x")
        self.client.force_login(self.head)
        for name, args, q in (("clocking:today", [], ""), ("clocking:history", [], ""),
                              ("clocking:history", [], "?kind=students&class=%d" % self.cls.pk),
                              ("clocking:summary", [], ""), ("clocking:corrections", [], ""),
                              ("clocking:settings", [], ""), ("clocking:cards", [], ""),
                              ("clocking:cards", [], "?class=%d" % self.cls.pk),
                              ("clocking:cards", [], "?class=%d&print=1" % self.cls.pk),
                              ("clocking:staff_person", [self.teacher.pk], ""),
                              ("clocking:student_person", [self.chinedu.pk], ""), ("clocking:me", [], ""),
                              ("clocking:kiosk", [], ""), ("dashboard:home", [], "")):
            r = self.client.get(reverse(name, args=args) + q, follow=True)
            self.assertEqual(r.status_code, 200, f"{name}{q}")
        r = self.client.get(reverse("clocking:cards") + "?class=%d" % self.cls.pk)
        self.assertContains(r, "Chinedu Okafor")
        self.assertContains(r, "<svg")
        self.assertContains(r, "Replace card")
        r = self.client.get(reverse("clocking:today"))
        self.assertContains(r, "Ada Eze")
        self.assertContains(r, "correction")
        r = self.client.get(reverse("clocking:history") + "?export=csv")
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("Ada Eze", r.content.decode())
        r = self.client.get(reverse("clocking:summary") + "?export=csv")
        self.assertIn("Average arrival", r.content.decode())
        r = self.client.get(reverse("clocking:history") + "?kind=students&export=csv")
        self.assertIn("Chinedu Okafor", r.content.decode())
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "Gate clocking today")
        self.assertContains(r, reverse("clocking:today"))

    def test_payroll_shows_absent_and_late(self):
        self.backdate_members()
        StaffProfile.objects.create(school=self.school, user=self.teacher, basic_kobo=10_000_000)
        from apps.staff import services as staff
        run = staff.prepare_run(membership=self.hm, month=TODAY.replace(day=1))
        self.client.force_login(self.head)
        self.assertNotContains(self.client.get(reverse("staff:run", args=[run.pk])), "Absent / late")  # not in use
        StaffClock.objects.create(school=self.school, user=self.teacher, date=TODAY, in_at=at(TODAY, 7, 50))
        r = self.client.get(reverse("staff:run", args=[run.pk]))
        self.assertContains(r, "Absent / late")
        self.assertContains(r, "for information only")
        self.assertContains(r, " late</a>")
        acct = self.staff("acc@a.ng", "accountant")
        self.client.force_login(acct)
        self.assertEqual(self.client.get(reverse("clocking:staff_person", args=[self.teacher.pk])).status_code, 200)


# ================================================================ reports and Omega

class ReportOmegaTests(Base):
    def setUp(self):
        super().setUp()
        self.backdate_members()
        self.cfg.tracking_from = TODAY - D(40)
        self.cfg.save()
        mon = last_week_monday()
        for i, (h, m_) in enumerate(((7, 20), (7, 50), (7, 25))):
            d = mon + D(i)
            StaffClock.objects.create(school=self.school, user=self.teacher, date=d, in_at=at(d, h, m_),
                                      out_at=at(d, 15, 40))
            StudentGateLog.objects.create(school=self.school, student=self.chinedu, date=d, arrived_at=at(d, 7, 30 + i * 10),
                                          in_method="card")

    def test_reports(self):
        for key in ("staff_punctuality", "staff_lates", "staff_arrival_weekday", "gate_arrivals",
                    "late_students_class"):
            d = rep.get(self.hm, key)
            self.assertTrue(d["rows"], key)
            for row in d["rows"]:
                self.assertGreaterEqual(len(row), len(d["columns"]), key)
            self.assertIn("<figure", charts.from_dataset(d), key)
        lates = {r[0]: r for r in rep.get(self.hm, "staff_lates")["rows"]}
        self.assertEqual(lates["Ada Eze"][3], 1)
        jss1 = {r[0]: r for r in rep.get(self.hm, "late_students_class")["rows"]}["JSS 1A"]
        self.assertEqual(jss1[1:3], [3, 1])  # 7:30, 7:40, 7:50 → one after 7:45
        self.assertIsNone(rep.get(self.gm, "staff_lates"))
        self.assertIsNone(rep.get(self.tm, "gate_arrivals"))
        self.assertTrue(any("on time" in line or "late arrivals" in line for line in rep.insights(self.hm)))
        self.client.force_login(self.head)
        r = self.client.get(reverse("reports:home") + "?r=staff_punctuality")
        self.assertContains(r, "report-chart")

    def propose(self, m, name, **args):
        out = tools.TOOLS[name]["fn"](m, **args)
        conv = ai.new_conversation(m)
        return AIAction.objects.create(school=self.school, conversation=conv, user=m.user, tool=name,
                                       args=out["args"], summary=out["summary"], steps=out["steps"])

    def test_omega_tools(self):
        S.record_student(self.gm, self.chinedu, gate=self.gate, method="card")
        S.record_student(self.gm, self.ben, gate=self.gate, method="card")
        Consent.objects.create(school=self.school, student=self.ben, kind="ai", granted=False)
        out = tools.TOOLS["clocking_status"]["fn"](self.hm)
        self.assertEqual(out["students"]["arrived"], 2)
        self.assertIn("Chinedu Okafor", out["students"]["still_in_school_names"])
        self.assertIn("(name hidden)", out["students"]["still_in_school_names"])
        self.assertNotIn("Ben Eze", str(out))
        self.assertEqual(out["staff"]["expected"], len(S.expected_staff(self.school)))
        out = tools.TOOLS["clocking_status"]["fn"](self.hm, date=(last_week_monday() + D(1)).isoformat(),
                                                  who="staff")
        self.assertEqual(out["staff"]["late"], [{"name": "Ada Eze", "minutes_late": 20}])
        self.assertNotIn("students", out)
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["clocking_status"]["fn"](self.hm, date=(TODAY + D(1)).isoformat())
        self.assertFalse(tools.allowed(self.tm, "clocking_status"))
        self.assertFalse(tools.allowed(self.gm, "clocking_status"))
        self.assertFalse(tools.allowed(self.tm, "decide_clock_correction"))
        self.assertTrue(tools.allowed(self.tm, "my_clocking"))
        self.assertEqual(tools.TOOLS["my_clocking"]["fn"](self.tm)["month"], timezone.localtime().strftime("%B %Y"))

        day = TODAY - D(1)
        StaffClock.objects.get_or_create(school=self.school, user=self.teacher, date=day,
                                         defaults={"in_at": at(day, 7, 10)})
        StaffClock.objects.filter(user=self.teacher, date=day).update(out_at=None, in_at=at(day, 7, 10))
        S.request_correction(self.tm, day=day, kind="out", time=datetime.time(15, 30), reason="Forgot")
        a = self.propose(self.hm, "decide_clock_correction", staff="Ada", decision="approve")
        self.assertIn("Approve Ada Eze", a.summary)
        self.assertIsNone(StaffClock.objects.get(user=self.teacher, date=day).out_at)  # nothing until confirmed
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertEqual(StaffClock.objects.get(user=self.teacher, date=day).out_at, at(day, 15, 30))

        a = self.propose(self.hm, "mark_staff_duty", staff="ada eze", reason="WAEC supervision")
        self.assertFalse(StaffDuty.objects.exists())
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertTrue(StaffDuty.objects.filter(user=self.teacher, date=TODAY, reason="WAEC supervision").exists())

        from apps.ai.navigate import resolve
        for key, name in (("clock_in", "clocking:me"), ("gate_kiosk", "clocking:kiosk"),
                          ("clocking_today", "clocking:today"), ("clocking_history", "clocking:history"),
                          ("id_cards", "clocking:cards")):
            self.assertEqual(resolve(self.hm, key)[0], reverse(name))
        from apps.ai import pages
        self.assertTrue(pages.blocked("clocking:kiosk_gate", reverse("clocking:kiosk_gate", args=[self.gate.pk])))
        self.assertTrue(pages.blocked("clocking:me", reverse("clocking:me")))
