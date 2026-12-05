"""Phase D: notifications, announcements, messaging, moderation, event notices."""
import datetime
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.attendance import services as att
from apps.connect import services as cx
from apps.connect.models import Announcement, Message
from apps.core.models import AuditLog
from apps.familylink import services as fam
from apps.notifications import services as ns
from apps.notifications.models import Delivery, Notification, Preference
from apps.results import services as rs
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


class P(TestCase):
    def setUp(self):
        cache.clear()
        self.head = user("head@a.ng", "Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.head_m = Membership.objects.get(user=self.head)
        self.t1 = user("t1@a.ng", "Class Teacher")
        self.t1_m = acc.join_with_teacher_code(self.t1, self.school.teacher_join_code)
        self.t2 = user("t2@a.ng", "Other Teacher")
        self.t2_m = acc.join_with_teacher_code(self.t2, self.school.teacher_join_code)
        self.year = ac.create_year(school=self.school, name="Y", start_date=TODAY - D(90), end_date=TODAY + D(200),
                                   make_current=True)
        self.term = ac.create_term(year=self.year, name="First Term", order=1, start_date=TODAY - D(60),
                                   end_date=TODAY + D(30), make_current=True)
        self.c1 = ac.save_class(school=self.school, data={"name": "JSS 1A", "class_teacher": self.t1})
        self.c2 = ac.save_class(school=self.school, data={"name": "JSS 1B", "class_teacher": self.t2})
        self.ada = self.kid("Ada", self.c1)
        self.zed = self.kid("Zed", self.c2)
        self.mum, self.mum_g, self.mum_link = self.parent("mum@a.ng", self.ada)
        self.dad, _, _ = self.parent("dad@a.ng", self.zed)

    def kid(self, first, cls):
        s = stu.register_student(school=self.school, data={"first_name": first, "last_name": "T", "gender": "female"})
        ac.enroll(student=s, school_class=cls, year=self.year)
        return s

    def parent(self, email, child, verify=True):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name=email.split("@")[0].title(), email=email)
        link = fam.link_guardian(student=child, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.head_m, email=email,
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        u = user(email, email.split("@")[0].title())
        acc.accept_invitation(u, inv)
        if verify:
            fam.verify_guardian(guardian=g, method="in_person_id")
        return u, g, link


class NotificationServiceTests(P):
    def test_dedupe_and_inactive(self):
        n = ns.notify([self.head, self.head], school=self.school, category="account", title="Hi", dedupe_key="k1")
        self.assertEqual(n, 1)
        self.assertEqual(ns.notify([self.head], school=self.school, category="account", title="Hi", dedupe_key="k1"), 0)

    def test_external_urls_dropped(self):
        ns.notify([self.head], school=self.school, category="account", title="x", url="https://evil.example")
        self.assertEqual(Notification.objects.get(title="x").url, "")

    def test_email_delivery_respects_preferences_and_is_recorded(self):
        Preference.objects.create(user=self.t1, category="announcements", email=False)
        with mock.patch("apps.notifications.services.send_email", return_value=True) as send, \
                self.captureOnCommitCallbacks(execute=True):
            ns.notify([self.t1, self.t2], school=self.school, category="announcements", title="Hello")
        self.assertEqual(send.call_count, 1)
        self.assertEqual(set(Delivery.objects.values_list("status", flat=True)), {"sent", "skipped"})

    def test_failed_email_recorded_honestly(self):
        with self.captureOnCommitCallbacks(execute=True):  # Resend not configured in tests
            ns.notify([self.t1], school=self.school, category="account", title="Hello")
        self.assertEqual(Delivery.objects.get().status, "failed")

    def test_inbox_is_per_school_and_mark_read(self):
        other = acc.provision_school(name="Beta", head_user=user("hb@b.ng"))
        ns.notify([self.head], school=other, category="account", title="Beta thing")
        ns.notify([self.head], school=self.school, category="account", title="Alpha thing")
        self.client.force_login(self.head)
        resp = self.client.get(reverse("notifications:inbox"))
        self.assertContains(resp, "Alpha thing")
        self.assertNotContains(resp, "Beta thing")
        n = Notification.objects.get(title="Alpha thing")
        self.client.get(reverse("notifications:open", args=[n.pk]))
        n.refresh_from_db()
        self.assertIsNotNone(n.read_at)
        other_n = Notification.objects.get(title="Beta thing")
        self.assertEqual(self.client.get(reverse("notifications:open", args=[other_n.pk])).status_code, 404)

    def test_preferences_page(self):
        self.client.force_login(self.mum)
        self.client.post(reverse("notifications:preferences"), {"email_results": "on"})
        self.assertFalse(ns.wants_email(self.mum, "attendance"))
        self.assertTrue(ns.wants_email(self.mum, "results"))


class EventNoticeTests(P):
    def test_absence_notifies_only_allowed_guardians_once(self):
        unverified, g, _ = self.parent("aunty@a.ng", self.ada, verify=False)
        marks = {self.ada.pk: ("absent", "Fever")}
        att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY, marks=marks)
        att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY, marks=marks)  # re-save
        self.assertEqual(Notification.objects.filter(user=self.mum, category="attendance").count(), 1)
        self.assertIn("Fever", Notification.objects.get(user=self.mum, category="attendance").body)
        self.assertFalse(Notification.objects.filter(user=unverified).exists())
        self.assertFalse(Notification.objects.filter(user=self.dad, category="attendance").exists())
        fam.update_link(link=self.mum_link, data={"can_view_attendance": False})
        att.save_register(membership=self.t1_m, school_class=self.c1, day=TODAY - D(1), marks=marks)
        self.assertEqual(Notification.objects.filter(user=self.mum, category="attendance").count(), 1)

    def test_results_workflow_notices(self):
        maths = ac.create_subject(school=self.school, name="Maths")
        ac.assign_subject(school_class=self.c1, subject=maths, teacher=self.t1)
        rs.create_scheme(school=self.school, name="S", bands=rs.SIMPLE_AF)
        comp = rs.add_component(term=self.term, name="Exam", max_score=Decimal(100))
        sheet = rs.get_sheet(school_class=self.c1, subject=maths, term=self.term)
        rs.save_scores(membership=self.t1_m, sheet=sheet, entries={(self.ada.pk, comp.pk): 70})
        rs.submit(membership=self.t1_m, sheet=sheet)
        self.assertTrue(Notification.objects.filter(user=self.head, title__contains="submitted").exists())
        rs.return_for_changes(membership=self.head_m, sheet=sheet, note="Check")
        self.assertTrue(Notification.objects.filter(user=self.t1, title__contains="returned").exists())
        rs.submit(membership=self.t1_m, sheet=sheet)
        rs.approve(membership=self.head_m, sheet=sheet)
        rs.publish_class(membership=self.head_m, school_class=self.c1, term=self.term)
        self.assertTrue(Notification.objects.filter(user=self.mum, category="results").exists())
        self.assertFalse(Notification.objects.filter(user=self.dad, category="results").exists())

    def test_verification_notifies_guardian(self):
        u, g, _ = self.parent("gran@a.ng", self.ada, verify=False)
        fam.verify_guardian(guardian=g, method="in_person_id")
        self.assertTrue(Notification.objects.filter(user=u, category="account").exists())


class MessagingRuleTests(P):
    def test_parent_contacts(self):
        ids = cx.allowed_contact_ids(self.mum, self.school)
        self.assertIn(self.t1.pk, ids)        # child's class teacher
        self.assertIn(self.head.pk, ids)      # school office
        self.assertNotIn(self.t2.pk, ids)     # teaches another class
        self.assertNotIn(self.dad.pk, ids)    # other parents: never

    def test_unverified_parent_has_no_contacts(self):
        u, _, _ = self.parent("new@a.ng", self.ada, verify=False)
        self.assertEqual(cx.allowed_contact_ids(u, self.school), set())

    def test_staff_can_message_anyone_in_school(self):
        ids = cx.allowed_contact_ids(self.t2, self.school)
        self.assertTrue({self.mum.pk, self.dad.pk, self.head.pk, self.t1.pk} <= ids)
        outsider = user("x@x.ng")
        self.assertNotIn(outsider.pk, ids)

    def test_student_contacts_only_their_teachers(self):
        inv = acc.create_invitation(actor_membership=self.head_m, email="ada@k.ng",
                                    role=Role.objects.get(school=self.school, key="student"), student=self.ada)
        s = user("ada@k.ng")
        acc.accept_invitation(s, inv)
        self.assertEqual(cx.allowed_contact_ids(s, self.school), {self.t1.pk})

    def test_blocked_message_rejected(self):
        with self.assertRaises(cx.ConnectError):
            cx.start_conversation(sender=self.mum, school=self.school, recipient=self.dad, body="hi")

    def test_conversation_flow_reuse_notify_read(self):
        c1 = cx.start_conversation(sender=self.mum, school=self.school, recipient=self.t1, body="Hello teacher")
        c2 = cx.start_conversation(sender=self.mum, school=self.school, recipient=self.t1, body="Again")
        self.assertEqual(c1.pk, c2.pk)
        self.assertEqual(Notification.objects.filter(user=self.t1, category="messages").count(), 1)  # throttled
        self.assertEqual(cx.unread_conversations(self.t1, self.school), 1)
        cx.mark_read(self.t1, c1)
        self.assertEqual(cx.unread_conversations(self.t1, self.school), 0)

    def test_outsider_cannot_read_or_post(self):
        c = cx.start_conversation(sender=self.mum, school=self.school, recipient=self.t1, body="Private")
        self.client.force_login(self.t2)
        self.assertEqual(self.client.get(reverse("connect:conversation", args=[c.pk])).status_code, 404)
        self.client.post(reverse("connect:conversation", args=[c.pk]), {"body": "intrude"})
        self.assertFalse(Message.objects.filter(body="intrude").exists())

    def test_removed_member_cannot_reply(self):
        c = cx.start_conversation(sender=self.t1, school=self.school, recipient=self.t2, body="Hi")
        acc.remove_member(actor_membership=self.head_m, target_membership=self.t2_m)
        with self.assertRaises(cx.ConnectError):
            cx.send_message(sender=self.t2, conversation=c, body="still here?")
        with self.assertRaises(cx.ConnectError):
            cx.send_message(sender=self.t1, conversation=c, body="hello?")

    def test_web_message_flow(self):
        self.client.force_login(self.mum)
        resp = self.client.post(reverse("connect:new"), {"to": self.t1.pk, "body": "Is Ada doing well?"})
        c = Message.objects.get(body="Is Ada doing well?").conversation
        self.assertRedirects(resp, reverse("connect:conversation", args=[c.pk]))
        self.client.post(reverse("connect:new"), {"to": self.dad.pk, "body": "hi dad"})
        self.assertFalse(Message.objects.filter(body="hi dad").exists())


class ModerationTests(P):
    def setUp(self):
        super().setUp()
        self.c = cx.start_conversation(sender=self.t1, school=self.school, recipient=self.mum, body="Rude words")
        self.msg = self.c.messages.get()

    def test_report_and_hide(self):
        rep = cx.report_message(reporter=self.mum, message=self.msg, reason="Insulting")
        self.assertTrue(Notification.objects.filter(user=self.head, title__contains="reported").exists())
        with self.assertRaises(cx.ConnectError):
            cx.report_message(reporter=self.mum, message=self.msg, reason="again")
        with self.assertRaises(cx.ConnectError):
            cx.resolve_report(moderator_membership=self.t2_m, report=rep, hide=True)
        cx.resolve_report(moderator_membership=self.head_m, report=rep, hide=True, note="Abusive")
        self.msg.refresh_from_db()
        self.assertIsNotNone(self.msg.hidden_at)
        self.client.force_login(self.mum)
        resp = self.client.get(reverse("connect:conversation", args=[self.c.pk]))
        self.assertNotContains(resp, "Rude words")
        self.assertContains(resp, "removed by the school")
        self.assertTrue(AuditLog.objects.filter(action="connect.message_hidden").exists())

    def test_cannot_report_own_or_others_conversation(self):
        with self.assertRaises(cx.ConnectError):
            cx.report_message(reporter=self.t1, message=self.msg, reason="x")
        with self.assertRaises(cx.ConnectError):
            cx.report_message(reporter=self.dad, message=self.msg, reason="x")

    def test_reports_page_permission(self):
        self.client.force_login(self.t1)
        self.assertEqual(self.client.get(reverse("connect:reports")).status_code, 403)
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("connect:reports")).status_code, 200)


class AnnouncementTests(P):
    def test_audiences(self):
        aud = cx.resolve_audience
        self.assertEqual(aud(self.school, Announcement.PARENTS), {self.mum, self.dad})
        self.assertEqual(aud(self.school, Announcement.STAFF), {self.head, self.t1, self.t2})
        self.assertEqual(aud(self.school, Announcement.CLASSES, [self.c1.pk]), {self.mum, self.t1})
        self.assertEqual(aud(self.school, Announcement.EVERYONE), {self.head, self.t1, self.t2, self.mum, self.dad})

    def test_send_requires_matching_confirmation(self):
        rec = cx.resolve_audience(self.school, Announcement.PARENTS)
        fp = cx.fingerprint("PTA", "Meeting on Friday", rec)
        with self.assertRaises(cx.ConnectError):
            cx.send_announcement(membership=self.head_m, title="PTA", body="Meeting on Saturday",
                                 audience=Announcement.PARENTS, class_ids=[], confirmed_fingerprint=fp)
        self.parent("new@a.ng", self.ada)  # audience grows after preview
        with self.assertRaises(cx.ConnectError):
            cx.send_announcement(membership=self.head_m, title="PTA", body="Meeting on Friday",
                                 audience=Announcement.PARENTS, class_ids=[], confirmed_fingerprint=fp)
        rec = cx.resolve_audience(self.school, Announcement.PARENTS)
        a = cx.send_announcement(membership=self.head_m, title="PTA", body="Meeting on Friday",
                                 audience=Announcement.PARENTS, class_ids=[],
                                 confirmed_fingerprint=cx.fingerprint("PTA", "Meeting on Friday", rec))
        self.assertEqual(a.recipients.count(), 3)
        self.assertEqual(Notification.objects.filter(category="announcements").count(), 3)

    def test_teacher_cannot_post(self):
        with self.assertRaises(cx.ConnectError):
            cx.send_announcement(membership=self.t1_m, title="x", body="y", audience="staff", class_ids=[],
                                 confirmed_fingerprint="")
        self.client.force_login(self.t1)
        self.assertEqual(self.client.get(reverse("connect:compose")).status_code, 403)

    def test_web_preview_then_send_with_crlf(self):
        self.client.force_login(self.head)
        body = "Line one\r\nLine two"
        resp = self.client.post(reverse("connect:compose"), {"title": "Hello", "body": body,
                                                             "audience": "classes", "classes": [self.c1.pk],
                                                             "step": "preview"})
        self.assertContains(resp, "Check before sending")
        fp = resp.context["fingerprint"]
        # The browser sends the hidden copy with LF only.
        resp = self.client.post(reverse("connect:compose"), {"title": "Hello", "body": "Line one\nLine two",
                                                             "audience": "classes", "classes": [self.c1.pk],
                                                             "fingerprint": fp, "step": "send"})
        a = Announcement.objects.get()
        self.assertRedirects(resp, reverse("connect:announcement", args=[a.pk]))
        self.assertEqual(set(a.recipients.all()), {self.mum, self.t1})

    def test_only_recipients_can_open(self):
        rec = cx.resolve_audience(self.school, Announcement.CLASSES, [self.c1.pk])
        a = cx.send_announcement(membership=self.head_m, title="JSS1A trip", body="Trip", audience="classes",
                                 class_ids=[self.c1.pk], confirmed_fingerprint=cx.fingerprint("JSS1A trip", "Trip", rec))
        self.client.force_login(self.dad)
        self.assertEqual(self.client.get(reverse("connect:announcement", args=[a.pk])).status_code, 404)
        self.client.force_login(self.mum)
        self.assertContains(self.client.get(reverse("connect:announcement", args=[a.pk])), "Trip")
        self.assertContains(self.client.get(reverse("dashboard:home")), "JSS1A trip")


class PagesTests(P):
    def test_pages_render(self):
        cx.start_conversation(sender=self.mum, school=self.school, recipient=self.t1, body="Hi")
        for u in (self.head, self.mum, self.t1):
            self.client.force_login(u)
            for url in (reverse("connect:home"), reverse("connect:new"), reverse("connect:announcements"),
                        reverse("notifications:inbox"), reverse("notifications:preferences"),
                        reverse("dashboard:home")):
                self.assertEqual(self.client.get(url).status_code, 200, (u.email, url))
