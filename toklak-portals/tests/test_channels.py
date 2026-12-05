"""SMS (Termii) + WhatsApp delivery and phone-number invitations (HTTP simulated)."""
import os
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts import services as acc
from apps.accounts.models import Invitation, Membership, Role, User
from apps.familylink import services as fam
from apps.notifications import channels
from apps.notifications.models import Delivery, Preference
from apps.notifications.services import notify

PW = "Str0ng-Passw0rd!"
SMS = {"TERMII_API_KEY": "tk", "TERMII_SENDER_ID": "TOKLAK"}
WA = {"WHATSAPP_ACCESS_TOKEN": "wa", "WHATSAPP_PHONE_NUMBER_ID": "123", "WHATSAPP_BUSINESS_ACCOUNT_ID": "9",
      "WHATSAPP_VERIFY_TOKEN": "v", "WHATSAPP_TEMPLATE_NAME": "school_notice"}


def ok_response(payload):
    r = mock.Mock(status_code=200, content=b"x")
    r.json.return_value = payload
    return r


class PhoneTests(TestCase):
    def test_to_international(self):
        self.assertEqual(channels.to_international("0803 123 4567"), "2348031234567")
        self.assertEqual(channels.to_international("+234-803-123-4567"), "2348031234567")
        self.assertEqual(channels.to_international("2348031234567"), "2348031234567")
        self.assertEqual(channels.to_international("+44 7700 900123"), "447700900123")
        self.assertEqual(channels.to_international("12345"), "")
        self.assertEqual(channels.to_international(""), "")

    def test_not_configured(self):
        self.assertEqual(channels.send_sms("08031234567", "x"), (False, "SMS not configured"))
        with mock.patch.dict(os.environ, {k: v for k, v in WA.items() if k != "WHATSAPP_TEMPLATE_NAME"}):
            self.assertFalse(channels.whatsapp_enabled())  # a template is required

    @mock.patch.dict(os.environ, SMS)
    def test_sms_request(self):
        with mock.patch("apps.notifications.channels.requests.post",
                        return_value=ok_response({"code": "ok", "message_id": "1"})) as post:
            self.assertEqual(channels.send_sms("0803 123 4567", "Hello"), (True, ""))
        body = post.call_args.kwargs["json"]
        self.assertEqual((body["to"], body["from"], body["sms"], body["channel"]), ("2348031234567", "TOKLAK", "Hello",
                                                                                    "generic"))
        self.assertTrue(post.call_args.args[0].startswith("https://api.ng.termii.com/"))

    @mock.patch.dict(os.environ, WA)
    def test_whatsapp_template_request(self):
        with mock.patch("apps.notifications.channels.requests.post",
                        return_value=ok_response({"messages": [{"id": "w1"}]})) as post:
            self.assertEqual(channels.send_whatsapp("08031234567", "Alpha: Absent", "Line one\nline two"), (True, ""))
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["template"]["name"], "school_notice")
        params = body["template"]["components"][0]["parameters"]
        self.assertEqual(params[1]["text"], "Line one line two")  # no new lines in template parameters
        self.assertIn("/123/messages", post.call_args.args[0])


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.head = User.objects.create_user(email="head@a.ng", password=PW, full_name="Head")
        self.school = acc.provision_school(name="Alpha", head_user=self.head)
        self.hm = Membership.objects.get(user=self.head)


@mock.patch.dict(os.environ, {**SMS, **WA})
class DeliveryTests(Base):
    def send(self, user, category="attendance"):
        with mock.patch("apps.notifications.channels.requests.post",
                        return_value=ok_response({"code": "ok", "message_id": "1", "messages": [{"id": "x"}]})) as post, \
                self.captureOnCommitCallbacks(execute=True):
            notify([user], school=self.school, category=category, title="Absent today", body="Chidi was absent.")
        return post

    def test_both_channels_by_default_for_attendance(self):
        self.head.phone = "08031234567"
        self.head.save()
        self.send(self.head)
        self.assertTrue(Delivery.objects.filter(channel="sms", status="sent").exists())
        self.assertTrue(Delivery.objects.filter(channel="whatsapp", status="sent").exists())

    def test_sms_off_by_default_for_events_and_prefs_respected(self):
        self.head.phone = "08031234567"
        self.head.save()
        self.send(self.head, "events")
        self.assertFalse(Delivery.objects.filter(channel="sms").exists())
        self.assertTrue(Delivery.objects.filter(channel="whatsapp").exists())
        Preference.objects.create(user=self.head, category="attendance", email=True, sms=False, whatsapp=False)
        Delivery.objects.all().delete()
        self.send(self.head)
        self.assertFalse(Delivery.objects.filter(channel__in=["sms", "whatsapp"]).exists())

    def test_no_phone_recorded_as_skipped(self):
        self.send(self.head)
        self.assertEqual(Delivery.objects.get(channel="sms").detail, "No phone number")

    def test_guardian_record_phone_used(self):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", phone="0805 000 1111")
        inv = acc.create_invitation(actor_membership=self.hm, phone=g.phone,
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        mum = User.objects.create_user(email="mum@a.ng", password=PW, full_name="Mum")
        acc.accept_invitation(mum, inv)
        mum.refresh_from_db()
        self.assertEqual(mum.phone, "0805 000 1111")
        mum.phone = ""
        mum.save()
        post = self.send(mum)
        self.assertTrue(any(c.kwargs["json"].get("to") == "2348050001111" for c in post.call_args_list))

    def test_preferences_page(self):
        self.client.force_login(self.head)
        r = self.client.get(reverse("notifications:preferences"))
        self.assertContains(r, 'name="sms_attendance"')
        self.client.post(reverse("notifications:preferences"), {"email_attendance": "on", "wa_attendance": "on"})
        p = Preference.objects.get(user=self.head, category="attendance")
        self.assertEqual((p.sms, p.whatsapp), (False, True))

    def test_owner_meter_counts(self):
        from apps.platform_admin.metering import measure
        self.head.phone = "08031234567"
        self.head.save()
        self.send(self.head)
        m = measure()
        self.assertEqual((int(m["sms_sent"]), int(m["whatsapp_sent"])), (1, 1))


class NotConfiguredPrefsTests(Base):
    def test_saving_without_channels_keeps_defaults(self):
        self.client.force_login(self.head)
        self.client.post(reverse("notifications:preferences"), {"email_attendance": "on"})
        p = Preference.objects.get(user=self.head, category="attendance")
        self.assertIsNone(p.sms)
        self.assertContains(self.client.get(reverse("notifications:preferences")), "Not set up")


class PhoneInvitationTests(Base):
    def test_invite_by_phone_and_accept_with_any_email(self):
        inv = acc.create_invitation(actor_membership=self.hm, phone="0803 222 3333",
                                    role=Role.objects.get(school=self.school, key="teacher"))
        self.assertEqual((inv.email, inv.contact), ("", "0803 222 3333"))
        r = self.client.post(reverse("accounts:accept_invite", args=[inv.token]), {
            "full_name": "New Teacher", "email": "newt@a.ng", "password": "Another-Str0ng-Pass",
            "password_confirm": "Another-Str0ng-Pass"})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(email="newt@a.ng")
        self.assertEqual(u.phone, "0803 222 3333")
        self.assertTrue(Membership.objects.filter(user=u, school=self.school, role__key="teacher").exists())

    def test_needs_email_or_valid_phone(self):
        with self.assertRaises(acc.MembershipError):
            acc.create_invitation(actor_membership=self.hm, phone="123",
                                  role=Role.objects.get(school=self.school, key="teacher"))

    def test_email_invites_still_bound_to_email(self):
        inv = acc.create_invitation(actor_membership=self.hm, email="x@a.ng",
                                    role=Role.objects.get(school=self.school, key="teacher"))
        other = User.objects.create_user(email="y@a.ng", password=PW)
        with self.assertRaises(acc.MembershipError):
            acc.accept_invitation(other, inv)

    def test_invitations_page_by_phone_falls_back_to_sms(self):
        self.client.force_login(self.head)
        teacher = Role.objects.get(school=self.school, key="teacher")
        calls = []

        def fake_post(url, **kw):
            calls.append(url)
            if "graph.facebook.com" in url:
                return ok_response({"error": {"message": "template not approved"}})
            return ok_response({"code": "ok", "message_id": "1"})
        with mock.patch.dict(os.environ, {**SMS, **WA}), \
                mock.patch("apps.notifications.channels.requests.post", side_effect=fake_post):
            r = self.client.post(reverse("accounts:invitations"), {"phone": "08031112222", "role": teacher.pk},
                                 follow=True)
        self.assertContains(r, "sent by SMS")
        self.assertEqual(len(calls), 2)
        self.assertEqual(Invitation.objects.get().phone, "08031112222")

    def test_form_requires_one(self):
        self.client.force_login(self.head)
        r = self.client.post(reverse("accounts:invitations"),
                             {"role": Role.objects.get(school=self.school, key="teacher").pk})
        self.assertContains(r, "email address or a phone number")

    def test_unsent_invite_shows_link(self):
        self.client.force_login(self.head)
        r = self.client.post(reverse("accounts:invitations"),
                             {"phone": "08031112222", "role": Role.objects.get(school=self.school, key="teacher").pk},
                             follow=True)
        self.assertContains(r, "Share this link")
