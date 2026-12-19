"""0.14: classroom media library & reports, family history, events (reminders, RSVP, iCal), attendance analytics &
methods, notification rules/templates/delivery history, scheduled jobs."""
import datetime
import os
from unittest import mock

from django.urls import reverse
from django.utils import timezone

from apps.attendance.models import AttendanceRecord, AttendanceSettings
from apps.events.models import CalendarFeed, Event, EventRSVP
from apps.notifications.models import Delivery, MessageTemplate, Notification, SchoolChannelRule

from .test_learning import LearningBase


class Modules3Tests(LearningBase):
    def head(self):
        return self.school.memberships.get(is_head=True).user

    def test_activity_media_and_reports(self):
        self.login(self.head())
        self.assertEqual(self.client.get(reverse("activities:media")).status_code, 200)
        r = self.client.get(reverse("activities:reports"))
        self.assertContains(r, "By class")
        self.assertIn("text/csv", self.client.get(reverse("activities:reports") + "?export=csv")["Content-Type"])
        self.login(self.parent)
        self.assertEqual(self.client.get(reverse("activities:media")).status_code, 200)
        self.assertEqual(self.client.get(reverse("activities:reports")).status_code, 403)
        self.login(self.teacher)
        self.assertContains(self.client.get(reverse("activities:new")), 'capture="environment"')

    def test_family_history(self):
        from apps.familylink.models import GuardianRelationship
        link = GuardianRelationship.objects.filter(student=self.student).select_related("guardian").first()
        fam = link.guardian.family
        if fam is None:
            return
        self.login(self.head())
        page = self.client.get(reverse("familylink:family", args=[fam.pk]))
        self.assertContains(page, "Family history")

    def test_event_rsvp_capacity_reminder_and_ics(self):
        self.login(self.head())
        start = timezone.localdate() + datetime.timedelta(days=2)
        e = Event.objects.create(school=self.school, title="PTA meeting", category="pta", starts_on=start,
                                 start_time=datetime.time(10, 0), audience="everyone", registration=True, capacity=2,
                                 remind_days_before=2)
        self.login(self.parent)
        url = reverse("events:detail", args=[e.pk])
        self.client.post(url, {"action": "rsvp", "response": "going", "guests": "1"})
        self.assertEqual(EventRSVP.objects.get(event=e).guests, 1)
        self.login(self.teacher)
        self.client.post(url, {"action": "rsvp", "response": "going", "guests": "0"})
        self.assertEqual(EventRSVP.objects.filter(event=e).count(), 1)  # full: 2 places taken
        self.client.post(url, {"action": "rsvp", "response": "maybe"})
        self.assertEqual(EventRSVP.objects.filter(event=e).count(), 2)
        self.login(self.head())
        self.assertIn("PTA meeting", self.client.get(url).content.decode())
        self.assertIn("text/csv", self.client.get(url + "?export=csv")["Content-Type"])
        # reminders through the secured scheduled-jobs trigger
        trigger = reverse("run_scheduled")
        self.assertEqual(self.client.post(trigger).status_code, 403)
        with mock.patch.dict(os.environ, {"CRON_SECRET": "s3cret"}):
            self.assertEqual(self.client.post(trigger, HTTP_X_CRON_SECRET="wrong").status_code, 403)
            r = self.client.post(trigger, HTTP_X_CRON_SECRET="s3cret")
            self.assertEqual(r.json()["event_reminders"], 1)
            self.assertEqual(self.client.post(trigger, HTTP_X_CRON_SECRET="s3cret").json()["event_reminders"], 0)
        self.assertTrue(Notification.objects.filter(user=self.parent, title="Reminder: PTA meeting").exists())
        # private calendar link
        self.login(self.parent)
        self.client.post(reverse("events:feed_link"))
        feed = CalendarFeed.objects.get(user=self.parent)
        self.client.logout()
        ics = self.client.get(reverse("calendar_ics", args=[feed.token]))
        self.assertEqual(ics.status_code, 200)
        self.assertIn("BEGIN:VCALENDAR", ics.content.decode())
        self.assertIn("SUMMARY:PTA meeting", ics.content.decode())
        self.assertEqual(self.client.get(reverse("calendar_ics", args=["nope"])).status_code, 404)

    def test_attendance_analytics_and_gate_fills_register(self):
        self.login(self.head())
        page = self.client.get(reverse("attendance:analytics"))
        self.assertContains(page, "By class")
        self.client.post(reverse("attendance:settings"), {"method": "gate_fills", "reason_required": "1"})
        st = AttendanceSettings.objects.get(school=self.school)
        self.assertEqual(st.method, "gate_fills")
        # gate scan fills today's register for a student with no mark yet
        from apps.accounts.models import Membership
        from apps.clocking import services as clk
        from apps.clocking.models import StudentGateLog
        tomorrow_noon = timezone.make_aware(datetime.datetime.combine(
            timezone.localdate() + datetime.timedelta(days=1), datetime.time(7, 30)))
        AttendanceRecord.objects.filter(student=self.classmate, date=tomorrow_noon.date()).delete()
        StudentGateLog.objects.filter(student=self.classmate, date=tomorrow_noon.date()).delete()
        m = Membership.objects.get(school=self.school, is_head=True)
        clk.record_student(m, self.classmate, gate=clk.gates(self.school)[0], method="admission", now=tomorrow_noon)
        rec = AttendanceRecord.objects.get(student=self.classmate, date=tomorrow_noon.date())
        self.assertIn(rec.status, ("present", "late"))
        # absence reason now required
        from apps.attendance import services as att
        with self.assertRaises(att.AttendanceError):
            att.save_register(membership=m, school_class=self.cls, day=timezone.localdate(),
                              marks={self.student.pk: ("absent", "")})
        self.login(self.teacher)
        self.assertEqual(self.client.get(reverse("attendance:analytics")).status_code, 403)

    def test_notification_rules_templates_history(self):
        self.login(self.head())
        self.client.post(reverse("notifications:rules"), {"events_email": "1"})  # everything else off
        self.assertFalse(SchoolChannelRule.objects.get(school=self.school, category="activities").email)
        from apps.notifications.services import school_allows
        self.assertFalse(school_allows(self.school, "activities", "sms"))
        self.assertTrue(school_allows(self.school, "events", "email"))
        self.client.post(reverse("notifications:templates"), {"name": "Early closing", "title": "School closes at 12",
                                                              "body": "Please pick up your child at 12 noon."})
        self.assertTrue(MessageTemplate.objects.filter(school=self.school).exists())
        self.assertContains(self.client.get(reverse("connect:compose")), "Early closing")
        self.assertEqual(self.client.get(reverse("notifications:deliveries")).status_code, 200)
        self.login(self.parent)
        for name in ("deliveries", "rules", "templates"):
            self.assertEqual(self.client.get(reverse(f"notifications:{name}")).status_code, 403)
