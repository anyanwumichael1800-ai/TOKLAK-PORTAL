"""Bus trips with parents' QR passes: passes, scans, trips, notifications, school view, reports, Omega."""
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.ai import services as ai
from apps.ai import tools
from apps.ai.models import AIAction
from apps.core.models import AuditLog
from apps.familylink import services as fam
from apps.familylink.models import GuardianRelationship
from apps.notifications.models import Notification
from apps.ops import buses
from apps.ops.models import FamilyTransportPass, Route, TransportAssignment, Trip, TripStop, Vehicle
from apps.reports import charts
from apps.reports import services as rep
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)

        def kid(first, adm):
            return stu.register_student(school=self.school, data={"first_name": first, "last_name": "Okafor",
                                                                  "gender": "male"}, admission_number=adm)
        self.chinedu, self.ada, self.zara = kid("Chinedu", "A1"), kid("Ada", "A2"), kid("Zara", "A3")
        self.ben = stu.register_student(school=self.school, data={"first_name": "Ben", "last_name": "Eze",
                                                                  "gender": "male"}, admission_number="B1")
        self.family = fam.create_family(school=self.school, name="Okafor family")
        self.mum = self.parent("mum@a.ng", "Mum Okafor", [self.chinedu, self.ada, self.zara], family=self.family)
        self.dad = self.parent("dad@a.ng", "Dad Okafor", [self.chinedu, self.ada, self.zara], family=self.family,
                               restricted=[self.zara])
        self.eze = self.parent("eze@a.ng", "Mrs Eze", [self.ben])  # no family record

        self.bus = Vehicle.objects.create(school=self.school, name="Bus 2", plate_number="ABC-123-XY", capacity=18)
        self.route_a = Route.objects.create(school=self.school, name="Route A", vehicle=self.bus,
                                            stops="Ogui Road\nOkpara Avenue")
        self.route_b = Route.objects.create(school=self.school, name="Route B")
        for s, r, point in ((self.chinedu, self.route_a, "Ogui Road"), (self.zara, self.route_a, "Ogui Road"),
                            (self.ben, self.route_a, "Okpara Avenue"), (self.ada, self.route_b, "Abakpa")):
            TransportAssignment.objects.create(school=self.school, student=s, route=r, pickup_point=point)
        self.driver = self.staff("driver@a.ng", "driver")
        self.dm = Membership.objects.get(user=self.driver)
        self.teacher = user("t@a.ng", "Teacher")
        self.tm = acc.join_with_teacher_code(self.teacher, self.school.teacher_join_code)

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

    def staff(self, email, key):
        u = user(email, key)
        acc.accept_invitation(u, acc.create_invitation(actor_membership=self.hm, email=email,
                                                       role=Role.objects.get(school=self.school, key=key)))
        return u

    def trip(self, kind="morning", route=None):
        t, _ = buses.start_trip(membership=self.dm, route=route or self.route_a, kind=kind)
        return t

    def stop(self, t, student):
        return TripStop.objects.get(trip=t, student=student)


class PassTests(Base):
    def test_family_pass_covers_all_children_but_not_custody_restricted(self):
        p = buses.pass_for(self.mum, self.school)
        self.assertEqual(p.family, self.family)
        self.assertEqual(set(buses.pass_children(p)), {self.chinedu, self.ada})  # Zara: Dad is restricted
        self.assertEqual(buses.pass_for(self.dad, self.school).pk, p.pk)  # one pass per family
        self.assertEqual(FamilyTransportPass.objects.filter(school=self.school, family=self.family).count(), 1)
        GuardianRelationship.objects.filter(student=self.zara, custody_restricted=True).update(custody_restricted=False)
        self.assertIn(self.zara, set(buses.pass_children(p)))  # worked out live
        self.assertEqual(len(p.short_code), 8)
        self.assertGreaterEqual(len(p.token), 30)

    def test_parent_without_family_gets_own_pass(self):
        from apps.familylink.models import Guardian
        Guardian.objects.filter(user=self.eze).update(family=None)
        p = buses.pass_for(self.eze, self.school)
        self.assertIsNone(p.family)
        self.assertEqual(list(buses.pass_children(p)), [self.ben])
        self.assertIsNone(buses.pass_for(self.teacher, self.school))

    def test_rotate_invalidates_old_codes(self):
        p = buses.pass_for(self.mum, self.school)
        old_qr, old_short = buses.qr_payload(p), p.short_code
        self.client.force_login(self.mum)
        self.assertRedirects(self.client.post(reverse("familylink:bus_pass")), reverse("familylink:bus_pass"))
        p.refresh_from_db()
        self.assertIsNotNone(p.rotated_at)
        self.assertNotEqual(p.short_code, old_short)
        for code in (old_qr, old_short):
            with self.assertRaises(buses.BusError):
                buses.find_pass(self.dm, code)
        self.assertEqual(buses.find_pass(self.dm, buses.qr_payload(p))[0], p)
        self.assertEqual(buses.find_pass(self.dm, p.display_code.lower())[0], p)
        self.assertTrue(AuditLog.objects.filter(action="transport.pass_rotated", school=self.school).exists())

    def test_other_school_pass_rejected_and_wrong_codes_limited(self):
        head2 = user("h2@b.ng", "H2")
        school2 = acc.provision_school(name="Beta", head_user=head2)
        s2 = stu.register_student(school=school2, data={"first_name": "X", "last_name": "Y", "gender": "male"},
                                  admission_number="X1")
        g, _ = fam.find_or_create_guardian(school=school2, full_name="P2", email="p2@b.ng")
        fam.link_guardian(student=s2, guardian=g, relationship="father")
        fam.verify_guardian(guardian=g, method="in_person_id")
        other = FamilyTransportPass.objects.create(school=school2, guardian=g)
        t = self.trip()
        with self.assertRaises(buses.BusError):
            buses.preview_scan(membership=self.dm, trip=t, code=buses.qr_payload(other))
        with self.assertRaises(buses.BusError):
            buses.find_pass(self.dm, other.short_code)
        for _ in range(10):
            with self.assertRaises(buses.BusError):
                buses.find_pass(self.dm, "ZZZZZZZZ")
        good = buses.pass_for(self.mum, self.school)
        with self.assertRaisesRegex(buses.BusError, "Too many wrong codes"):
            buses.find_pass(self.dm, good.short_code)


class TripTests(Base):
    def test_morning_scan_boards_only_children_on_this_route(self):
        t = self.trip("morning")
        self.assertEqual(t.stops.count(), 3)
        p = buses.pass_for(self.mum, self.school)
        self.client.force_login(self.driver)
        r = self.client.post(reverse("ops:trip_scan", args=[t.pk]), {"code": buses.qr_payload(p)})
        self.assertContains(r, "Chinedu Okafor")
        self.assertContains(r, "Not on this route, so not changed: Ada")
        self.assertNotContains(r, "Zara")
        self.assertNotContains(r, "Ben Eze")
        r = self.client.post(reverse("ops:trip_scan", args=[t.pk]),
                             {"code": buses.qr_payload(p), "confirm": "1",
                              "student": [self.chinedu.pk, self.ada.pk, self.ben.pk]})
        self.assertRedirects(r, reverse("ops:trip", args=[t.pk]))
        s = self.stop(t, self.chinedu)
        self.assertEqual((s.status, s.method, s.recorded_by), ("boarded", "scan", self.driver))
        self.assertIsNotNone(s.boarded_at)
        self.assertEqual(self.stop(t, self.zara).status, "waiting")
        self.assertEqual(self.stop(t, self.ben).status, "waiting")  # not this family, ignored
        self.assertFalse(TripStop.objects.filter(student=self.ada).exists())

    def test_afternoon_code_drops_off_and_untick_works(self):
        TransportAssignment.objects.filter(student=self.ada).update(route=self.route_a)
        t = self.trip("afternoon")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.chinedu), status="boarded")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.ada), status="boarded")
        p = buses.pass_for(self.dad, self.school)
        done, skipped, action = buses.confirm_scan(membership=self.dm, trip=t, code=p.display_code.lower(),
                                                   student_ids=[str(self.chinedu.pk)])  # Ada unticked
        self.assertEqual((done, action), (["Chinedu"], "dropped"))
        s = self.stop(t, self.chinedu)
        self.assertEqual((s.status, s.method), ("dropped", "code"))
        self.assertEqual(self.stop(t, self.ada).status, "boarded")

    def test_drop_without_boarding_is_noted_and_transitions_checked(self):
        t = self.trip("afternoon")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.chinedu), status="dropped")
        self.assertIn("without a boarding record", self.stop(t, self.chinedu).note)
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.ben), status="absent")
        with self.assertRaises(buses.BusError):
            buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.ben), status="dropped")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.zara), status="boarded")
        with self.assertRaises(buses.BusError):
            buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.zara), status="absent")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.zara), status="waiting")  # undo
        self.assertIsNone(self.stop(t, self.zara).boarded_at)
        again, created = buses.start_trip(membership=self.dm, route=self.route_a, kind="afternoon")
        self.assertEqual((again.pk, created), (t.pk, False))

    def test_non_driver_forbidden(self):
        t = self.trip()
        s = self.stop(t, self.chinedu)
        for u in (self.teacher, self.mum):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse("ops:bus_trips")).status_code, 403)
            self.assertEqual(self.client.post(reverse("ops:trip_mark", args=[t.pk, s.pk]),
                                              {"status": "boarded"}).status_code, 403)
            self.assertEqual(self.client.post(reverse("ops:trip_scan", args=[t.pk]), {"code": "x"}).status_code, 403)
        with self.assertRaises(buses.BusError):
            buses.start_trip(membership=self.tm, route=self.route_a, kind="afternoon")
        with self.assertRaises(buses.BusError):
            buses.mark(membership=self.tm, trip=t, stop=s, status="boarded")
        self.assertEqual(self.stop(t, self.chinedu).status, "waiting")

    def test_notifications_go_to_allowed_guardians(self):
        t = self.trip("morning")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.chinedu), status="boarded")
        for u in (self.mum, self.dad):
            n = Notification.objects.get(user=u, category="transport")
            self.assertTrue(n.title.startswith("Chinedu boarded Bus 2 (Route A) at "), n.title)
            self.assertEqual(n.url, reverse("familylink:bus_pass"))
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.zara), status="absent")
        self.assertTrue(Notification.objects.filter(user=self.mum, title="Zara was marked absent from the morning bus")
                        .exists())
        self.assertFalse(Notification.objects.filter(user=self.dad, title__startswith="Zara").exists())  # restricted
        self.assertFalse(Notification.objects.filter(user=self.eze, category="transport").exists())
        t2 = self.trip("afternoon")
        buses.mark(membership=self.dm, trip=t2, stop=self.stop(t2, self.chinedu), status="boarded")
        buses.mark(membership=self.dm, trip=t2, stop=self.stop(t2, self.chinedu), status="dropped")
        self.assertTrue(Notification.objects.filter(user=self.mum,
                                                    title__startswith="Chinedu was dropped off at Ogui Road at ")
                        .exists())

    def test_close_trip_flags_children_on_board(self):
        t = self.trip("afternoon")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.chinedu), status="boarded")
        self.client.force_login(self.driver)
        r = self.client.get(reverse("ops:trip_close", args=[t.pk]))
        self.assertContains(r, "still marked on the bus")
        self.assertContains(r, "Chinedu Okafor")
        self.client.post(reverse("ops:trip_close", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual((t.status, t.on_board_at_close), ("closed", 1))
        self.assertIn("Chinedu Okafor", t.close_note)
        self.assertTrue(Notification.objects.filter(user=self.head, title__startswith="Check the bus").exists())
        self.assertTrue(AuditLog.objects.filter(action="transport.trip_closed", summary__contains="WARNING").exists())
        with self.assertRaises(buses.BusError):
            buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.ben), status="boarded")
        with self.assertRaises(buses.BusError):
            buses.start_trip(membership=self.dm, route=self.route_a, kind="afternoon")
        self.client.force_login(self.head)
        r = self.client.get(reverse("ops:transport"))
        self.assertContains(r, "1 not dropped off")
        r = self.client.get(reverse("ops:trip_history") + "?flagged=1")
        self.assertContains(r, "1 left on board")


class PageTests(Base):
    def test_parent_sees_only_own_children(self):
        t = self.trip("morning")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.chinedu), status="boarded")
        self.client.force_login(self.mum)
        r = self.client.get(reverse("familylink:bus_pass"))
        self.assertContains(r, "<svg")
        p = buses.pass_for(self.mum, self.school)
        self.assertContains(r, p.display_code)
        self.assertContains(r, "Chinedu Okafor")
        self.assertContains(r, "Boarded Bus 2 (Route A) at")
        self.assertContains(r, "Abakpa")  # Ada's pickup point
        self.assertNotContains(r, "Ben Eze")
        self.client.force_login(self.eze)
        r = self.client.get(reverse("familylink:bus_pass"))
        self.assertContains(r, "Ben Eze")
        self.assertNotContains(r, "Chinedu")
        self.assertNotContains(r, p.display_code)
        self.assertContains(self.client.get(reverse("dashboard:home")), reverse("familylink:bus_pass"))
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("familylink:bus_pass")).status_code, 403)

    def test_pages_render_for_admin_driver_and_manager(self):
        t = self.trip("morning")
        buses.mark(membership=self.dm, trip=t, stop=self.stop(t, self.chinedu), status="boarded")
        for u in (self.head, self.driver, self.staff("tm@a.ng", "transport_manager")):
            self.client.force_login(u)
            for name, args in (("ops:bus_trips", []), ("ops:trip", [t.pk]), ("ops:trip_history", []),
                               ("ops:transport", []), ("ops:trip_close", [t.pk])):
                r = self.client.get(reverse(name, args=args))
                self.assertEqual(r.status_code, 200, f"{u.email} {name}")
        self.client.force_login(self.driver)
        r = self.client.get(reverse("ops:trip", args=[t.pk]))
        self.assertContains(r, "Scan parent's pass")
        self.assertContains(r, "BarcodeDetector")
        self.assertContains(r, "1 still on the bus")
        r = self.client.get(reverse("ops:transport"))
        self.assertContains(r, "Today's buses")
        self.assertContains(r, "Still on the bus:")
        self.assertContains(self.client.get(reverse("dashboard:home")), reverse("ops:bus_trips"))
        r = self.client.post(reverse("ops:bus_trips"), {"route": self.route_b.pk, "kind": "afternoon"})
        self.assertEqual(Trip.objects.filter(route=self.route_b).count(), 1)
        self.assertRedirects(r, reverse("ops:trip", args=[Trip.objects.get(route=self.route_b).pk]))

    def test_roles_and_permissions(self):
        driver_role = Role.objects.get(school=self.school, key="driver")
        codes = set(driver_role.permissions.values_list("code", flat=True))
        self.assertTrue({"transport.view", "transport.trips"} <= codes)
        self.assertNotIn("transport.manage", codes)
        for key in ("head_admin", "admin", "transport_manager"):
            self.assertTrue(Role.objects.get(school=self.school, key=key).permissions.filter(
                code="transport.trips").exists(), key)
        school2 = acc.provision_school(name="Beta", head_user=user("h2@b.ng", "H2"))
        Role.objects.filter(school=school2, key="driver").delete()  # a school created before this release
        tm = Role.objects.get(school=self.school, key="transport_manager")
        tm.permissions.remove(*tm.permissions.filter(code="transport.trips"))
        tm.offered_codes = [c for c in tm.offered_codes if c != "transport.trips"]
        tm.save()
        acc.sync_system_roles()
        self.assertTrue(Role.objects.get(school=school2, key="driver").permissions.filter(
            code="transport.trips").exists())
        self.assertTrue(tm.permissions.filter(code="transport.trips").exists())


class ReportAndOmegaTests(Base):
    def setUp(self):
        super().setUp()
        self.t = self.trip("morning")
        buses.mark(membership=self.dm, trip=self.t, stop=self.stop(self.t, self.chinedu), status="boarded")
        buses.mark(membership=self.dm, trip=self.t, stop=self.stop(self.t, self.ben), status="absent")

    def test_report_datasets_render(self):
        for key in ("bus_trips", "bus_routes", "bus_absence"):
            d = rep.get(self.hm, key)
            self.assertTrue(d["rows"], key)
            for row in d["rows"]:
                self.assertGreaterEqual(len(row), len(d["columns"]))
            self.assertIn("<figure", charts.from_dataset(d))
        self.assertEqual(rep.get(self.hm, "bus_trips")["rows"][-1][1:], [1, 1, 1, 0])
        self.assertEqual(rep.get(self.hm, "bus_absence")["rows"][0][3], 1)
        self.assertIsNone(rep.get(self.dm, "bus_trips"))
        self.assertTrue(any("bus trip" in line for line in rep.insights(self.hm)))
        self.client.force_login(self.head)
        r = self.client.get(reverse("reports:home") + "?r=bus_trips")
        self.assertContains(r, "report-chart")

    def propose(self, m, name, **args):
        out = tools.TOOLS[name]["fn"](m, **args)
        conv = ai.new_conversation(m)
        return AIAction.objects.create(school=self.school, conversation=conv, user=m.user, tool=name,
                                       args=out["args"], summary=out["summary"], steps=out["steps"])

    def test_omega_tools(self):
        out = tools.TOOLS["bus_status"]["fn"](self.hm)
        trip = out["trips_today"][0]
        self.assertEqual((trip["on_the_bus"], trip["absent"]), (1, 1))
        self.assertEqual(trip["on_the_bus_now"], ["Chinedu Okafor"])
        self.assertFalse(tools.allowed(Membership.objects.get(user=self.mum), "bus_status"))
        self.assertFalse(tools.allowed(self.tm, "start_trip"))
        self.assertTrue(tools.allowed(self.dm, "mark_bus_child"))

        a = self.propose(self.hm, "start_trip", route="route b", kind="afternoon")
        self.assertFalse(Trip.objects.filter(route=self.route_b).exists())  # nothing until confirmed
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertTrue(Trip.objects.filter(route=self.route_b, kind="afternoon", status="open").exists())

        a = self.propose(self.hm, "mark_bus_child", student="Chinedu", status="dropped", kind="morning")
        self.assertIn("dropped off", a.summary)
        ai.confirm_action(membership=self.hm, action_id=a.pk)
        self.assertEqual(self.stop(self.t, self.chinedu).status, "dropped")
        with self.assertRaises(tools.ToolError):
            tools.TOOLS["mark_bus_child"]["fn"](self.hm, student="Chinedu", status="dropped", kind="morning")
        from apps.ai.navigate import resolve
        self.assertEqual(resolve(self.hm, "bus_trips")[0], reverse("ops:bus_trips"))
        self.assertEqual(resolve(self.hm, "my_bus_pass")[0], reverse("familylink:bus_pass"))
