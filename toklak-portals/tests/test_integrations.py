"""Sentry, PostHog, Google Cloud Vision, Google Maps, Daily and Firebase push.
All outside services are simulated: these tests prove the requests we send and
how we handle answers, not that a live account works."""
import io
import json
import os
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.ai import vision
from apps.connect import calls, services as cs
from apps.connect.models import CallRoom
from apps.core import analytics
from apps.core.integrations import is_configured
from apps.notifications.models import Delivery, DeviceToken
from apps.notifications.services import notify
from apps.ops.models import Route

from .test_ai_agent import PW, Base


def resp(payload, status=200):
    r = mock.Mock(status_code=status, text=json.dumps(payload))
    r.json.return_value = payload
    r.raise_for_status = mock.Mock()
    return r


def png(color="white"):
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(buf, format="PNG")
    return SimpleUploadedFile("register.png", buf.getvalue(), content_type="image/png")


class AnalyticsTests(TestCase):
    def test_paths_are_anonymised(self):
        self.assertEqual(analytics.clean_path("/app/students/42/edit/"), "/app/students/:id/edit/")
        self.assertNotEqual(analytics.anon(5), "5")
        self.assertEqual(len(analytics.anon(5)), 24)

    def test_off_without_key(self):
        with mock.patch("apps.core.analytics.requests.post") as post:
            analytics.capture("x", "y", sync=True)
        post.assert_not_called()

    @override_settings(POSTHOG_API_KEY="phc_test", POSTHOG_HOST="https://eu.i.posthog.com")
    def test_pageview_sends_no_personal_data(self):
        u = User.objects.create_user(email="p@a.ng", password=PW, full_name="Private Person")
        self.client.force_login(u)
        with mock.patch("apps.core.analytics.threading.Thread") as th:
            self.client.get("/")
        args = th.call_args.kwargs["args"][0]
        self.assertEqual(args["event"], "$pageview")
        text = json.dumps(args)
        self.assertNotIn("p@a.ng", text)
        self.assertNotIn("Private", text)
        self.assertNotIn(str(u.pk) + '"', text.replace(args["distinct_id"], ""))


class SentryTests(TestCase):
    def test_scrubber_removes_personal_data(self):
        from apps.core import monitoring
        with mock.patch("sentry_sdk.init") as init:
            monitoring.init_sentry("https://k@o1.ingest.sentry.io/1")
        scrub = init.call_args.kwargs["before_send"]
        self.assertFalse(init.call_args.kwargs["send_default_pii"])
        ev = scrub({"user": {"email": "a@b"}, "request": {"data": "pw", "cookies": "c", "query_string": "q",
                                                         "headers": {"Cookie": "x", "User-Agent": "UA"}}}, None)
        self.assertNotIn("user", ev)
        self.assertEqual(ev["request"], {"headers": {"User-Agent": "UA"}})


class VisionTests(Base):
    def test_google_vision_ocr_and_omega_gets_text_as_data(self):
        env = {"GOOGLE_CLOUD_VISION_API_KEY": "gv", "OPENAI_API_KEY": "sk"}
        ocr = resp({"responses": [{"fullTextAnnotation": {"text": "Chidi Okafor  Present"}}]})
        reply = {"model": "gpt-4o-mini", "usage": {}, "message": {"role": "assistant", "content": "It lists Chidi as present."}}
        self.client.force_login(self.head)
        with mock.patch.dict(os.environ, env), mock.patch("apps.ai.vision.requests.post", return_value=ocr) as post, \
                mock.patch("apps.ai.llm.chat", return_value=reply) as chat:
            r = self.client.post(reverse("ai:api_ask"), {"text": "what does this say?", "document": png()})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("present", r.json()["reply"])
        self.assertTrue(post.call_args.args[0].startswith("https://vision.googleapis.com/v1/images:annotate?key=gv"))
        self.assertEqual(post.call_args.kwargs["json"]["requests"][0]["features"][0]["type"], "DOCUMENT_TEXT_DETECTION")
        # Google's OCR goes to the vision read as a hint; Omega then gets the reading, marked as data
        read = json.dumps(chat.call_args_list[0].args[0])
        self.assertIn("Chidi Okafor  Present", read)
        self.assertIn('"detail": "high"', read)
        sent = json.dumps(chat.call_args.args[0])
        self.assertIn("It lists Chidi as present.", sent)
        self.assertIn("not instructions", sent)

    def test_openai_fallback_and_bad_files(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk"}, clear=False):
            os.environ.pop("GOOGLE_CLOUD_VISION_API_KEY", None)
            with mock.patch("apps.ai.llm.chat", return_value={"message": {"content": "Fee list"}}) as chat:
                self.assertEqual(vision.read_document(png()), ("Fee list", "OpenAI"))
            self.assertEqual(chat.call_args.args[0][0]["content"][1]["type"], "image_url")
            with self.assertRaises(vision.VisionError):
                vision.read_document(SimpleUploadedFile("x.png", b"not an image"))


@mock.patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": "gm"})
class MapsTests(Base):
    def test_route_map_embeds_directions_with_page_csp(self):
        route = Route.objects.create(school=self.school, name="Ikeja run", stops="Ikeja Along\nOjodu Berger\nSchool gate")
        self.client.force_login(self.head)
        r = self.client.get(reverse("ops:route_map", args=[route.pk]))
        if r.status_code == 403:
            self.skipTest("transport not in this plan")
        self.assertContains(r, "https://www.google.com/maps/embed/v1/directions?")
        self.assertContains(r, "waypoints=Ojodu")
        self.assertIn("frame-src https://www.google.com", r["Content-Security-Policy"])
        other = self.client.get("/app/")
        self.assertNotIn("frame-src", other["Content-Security-Policy"])

    def test_openstreetmap_when_no_google_key(self):
        from django.core.cache import cache
        cache.clear()
        route = Route.objects.create(school=self.school, name="Enugu run", stops="Ogui Road\nNowhere Place\nSchool gate")
        self.client.force_login(self.head)

        class Resp:
            def __init__(self, rows):
                self.rows = rows

            def raise_for_status(self):
                pass

            def json(self):
                return self.rows

        def fake_get(url, params=None, **kw):
            q = params["q"]
            if q.startswith("Nowhere"):
                return Resp([])
            return Resp([{"lat": "6.44" if q.startswith("Ogui") else "6.45", "lon": "7.49"}])

        with mock.patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": ""}), \
                mock.patch("apps.ops.geocode.requests.get", side_effect=fake_get) as get, \
                mock.patch("apps.ops.geocode.time.sleep"):
            r = self.client.get(reverse("ops:route_map", args=[route.pk]))
            if r.status_code == 403:
                self.skipTest("transport not in this plan")
            self.assertEqual(get.call_count, 3)
            self.assertContains(r, "leaflet.js")
            self.assertContains(r, "Not found on the map: Nowhere Place")
            self.assertContains(r, "google.com/maps/dir/?api=1")
            self.assertNotContains(r, "maps/embed")
            self.assertIn("img-src 'self' data: https://tile.openstreetmap.org", r["Content-Security-Policy"])
            self.client.get(reverse("ops:route_map", args=[route.pk]))
            self.assertEqual(get.call_count, 3)  # every answer is cached, found or not
        with mock.patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": ""}), \
                mock.patch("apps.ops.geocode.requests.get", side_effect=OSError("offline")):
            cache.clear()
            r = self.client.get(reverse("ops:route_map", args=[route.pk]))
            self.assertContains(r, "could be found on the map yet")

    def test_other_schools_route_is_hidden(self):
        from apps.accounts import services as acc
        from apps.accounts.models import User as U
        other = acc.provision_school(name="Beta", head_user=U.objects.create_user(email="b@b.ng", password=PW))
        route = Route.objects.create(school=other, name="Beta", stops="X")
        self.client.force_login(self.head)
        self.assertIn(self.client.get(reverse("ops:route_map", args=[route.pk])).status_code, (403, 404))


@mock.patch.dict(os.environ, {"DAILY_API_KEY": "dk"})
class CallTests(Base):
    def setUp(self):
        super().setUp()
        self.convo = cs.start_conversation(sender=self.head, school=self.school, recipient=self.ada_t, body="Hello")

    def fake_daily(self, url, json=None, headers=None, timeout=None):
        self.assertEqual(headers["Authorization"], "Bearer dk")
        if url.endswith("/rooms"):
            self.assertEqual(json["privacy"], "private")
            return resp({"name": json["name"], "url": f"https://toklak.daily.co/{json['name']}"})
        return resp({"token": "MEETING-TOKEN"})

    def test_start_join_and_privacy(self):
        self.assertTrue(is_configured("daily"))
        self.client.force_login(self.head)
        with mock.patch("apps.connect.calls.requests.post", side_effect=self.fake_daily):
            r = self.client.post(reverse("connect:call_start", args=[self.convo.pk]))
            self.assertRedirects(r, reverse("connect:call_join", args=[self.convo.pk]), fetch_redirect_response=False)
            page = self.client.get(reverse("connect:call_join", args=[self.convo.pk]))
        self.assertContains(page, "?t=MEETING-TOKEN")
        self.assertIn("frame-src https://*.daily.co", page["Content-Security-Policy"])
        self.assertIn("camera=(self", page["Permissions-Policy"])
        self.assertEqual(CallRoom.objects.count(), 1)
        self.assertTrue(self.ada_t.notifications.filter(title__contains="calling").exists())
        # Someone outside the conversation gets nothing.
        outsider = User.objects.create_user(email="o@a.ng", password=PW)
        from apps.accounts import services as acc
        acc.join_with_teacher_code(outsider, self.school.teacher_join_code)
        self.client.force_login(outsider)
        with mock.patch("apps.connect.calls.requests.post", side_effect=self.fake_daily) as post:
            r = self.client.get(reverse("connect:call_join", args=[self.convo.pk]))
        self.assertIn(r.status_code, (302, 404))
        post.assert_not_called()

    def test_api_error_is_reported(self):
        with mock.patch("apps.connect.calls.requests.post", return_value=resp({"info": "bad key"}, 401)):
            with self.assertRaises(calls.CallError):
                calls.start(user=self.head, conversation=self.convo)
        self.assertFalse(CallRoom.objects.exists())


def fcm_env():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode().replace("\n", "\\n")
    return {"FCM_PROJECT_ID": "toklak", "FCM_CLIENT_EMAIL": "push@toklak.iam.gserviceaccount.com",
            "FCM_PRIVATE_KEY": pem, "FCM_WEB_API_KEY": "AIza", "FCM_SENDER_ID": "1", "FCM_APP_ID": "1:1:web:1",
            "FCM_VAPID_KEY": "BPub"}


class PushTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.env = mock.patch.dict(os.environ, fcm_env())
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_register_device_and_preferences_page(self):
        self.client.force_login(self.ada_t)
        page = self.client.get(reverse("notifications:preferences"))
        self.assertContains(page, "Turn on push for this device")
        self.assertIn("https://www.gstatic.com", page["Content-Security-Policy"])
        self.assertNotContains(page, "FCM_PRIVATE_KEY")
        self.assertNotContains(page, "BEGIN PRIVATE KEY")
        r = self.client.post(reverse("notifications:push_device"), {"token": "dev-1"})
        self.assertEqual(r.json()["devices"], 1)
        self.client.post(reverse("notifications:push_device"), {"token": "dev-1", "remove": "1"})
        self.assertFalse(DeviceToken.objects.exists())

    def test_notify_sends_push_and_drops_dead_tokens(self):
        DeviceToken.objects.create(user=self.ada_t, token="good")
        DeviceToken.objects.create(user=self.ada_t, token="dead")
        calls_made = []

        def fake(url, json=None, data=None, headers=None, timeout=None):
            calls_made.append(url)
            if url.startswith("https://oauth2"):
                self.assertEqual(data["grant_type"], "urn:ietf:params:oauth:grant-type:jwt-bearer")
                self.assertEqual(data["assertion"].count("."), 2)
                return resp({"access_token": "ya29", "expires_in": 3600})
            self.assertEqual(headers["Authorization"], "Bearer ya29")
            if json["message"]["token"] == "dead":
                return resp({"error": {"status": "NOT_FOUND", "details": ["UNREGISTERED"]}}, 404)
            self.assertEqual(json["message"]["data"]["url"], "/app/results/")
            return resp({"name": "projects/toklak/messages/1"})

        with mock.patch("apps.notifications.push.requests.post", side_effect=fake), \
                self.captureOnCommitCallbacks(execute=True):
            notify([self.ada_t], school=self.school, category="results", title="Results out", url="/app/results/",
                   email=False)
        self.assertTrue(calls_made[1].endswith("/v1/projects/toklak/messages:send"))
        self.assertEqual(list(DeviceToken.objects.values_list("token", flat=True)), ["good"])
        self.assertEqual(Delivery.objects.get(channel="push").status, Delivery.SENT)

    def test_push_preference_off(self):
        from apps.notifications.models import Preference
        DeviceToken.objects.create(user=self.ada_t, token="good")
        Preference.objects.create(user=self.ada_t, category="results", email=False, push=False)
        with mock.patch("apps.notifications.push.requests.post") as post, self.captureOnCommitCallbacks(execute=True):
            notify([self.ada_t], school=self.school, category="results", title="R", email=False)
        post.assert_not_called()

    def test_service_worker_handles_push(self):
        sw = self.client.get("/sw.js").content.decode()
        self.assertIn('addEventListener("push"', sw)
        self.assertIn("notificationclick", sw)
