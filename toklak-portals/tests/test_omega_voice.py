"""Omega's voice: talk to it (speech-to-text), it talks back (text-to-speech) in the
person's chosen voice, any language; owner-only copied voice with consent checks.
All outside services are simulated."""
import json
import os
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.accounts import services as acc
from apps.accounts.models import Membership, Role
from apps.ai import cloning, voice
from apps.ai.models import AIMessage, VoiceProfile, VoiceUsage

from .test_ai_agent import Base, user

ENV = {"OPENAI_API_KEY": "sk-test"}
REPLY = {"model": "gpt-4o-mini", "usage": {}, "message": {"role": "assistant", "content": "Bawo ni! Mo wa nibi lati ran ẹ lọwọ."}}


def resp(payload=None, status=200, content=b""):
    r = mock.Mock(status_code=status, content=content, text=json.dumps(payload or {}))
    r.json.return_value = payload or {}
    return r


def clip(name="voice.webm", size=4000):
    return SimpleUploadedFile(name, b"\x1aE\xdf\xa3" + b"0" * size, content_type="audio/webm")


@mock.patch.dict(os.environ, ENV)
class TalkTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.client.force_login(self.head)

    def test_speak_into_mic_and_omega_answers_in_same_language(self):
        with mock.patch("apps.ai.voice.requests.post", return_value=resp({"text": "Ẹ kú àárọ̀ Omega"})) as stt, \
                mock.patch("apps.ai.llm.chat", return_value=REPLY) as chat:
            r = self.client.post(reverse("ai:api_ask"), {"audio": clip(), "seconds": "4"})
        data = r.json()
        self.assertEqual(data["heard"], "Ẹ kú àárọ̀ Omega")
        self.assertIn("Bawo", data["reply"])
        self.assertTrue(stt.call_args.args[0].endswith("/audio/transcriptions"))
        self.assertEqual(stt.call_args.kwargs["data"]["model"], "gpt-4o-mini-transcribe")
        sent = chat.call_args.args[0]
        self.assertIn("every language in the world", sent[0]["content"])
        self.assertIn("You CAN hear and speak", sent[0]["content"])
        self.assertTrue(any(m["role"] == "system" and m["content"].startswith("[spoken]") for m in sent[1:]))
        self.assertEqual(AIMessage.objects.get(pk=data["message"]).role, "assistant")
        self.assertEqual(VoiceUsage.objects.get(kind="heard").seconds, 4)

    def test_omega_reads_its_reply_aloud_in_chosen_voice(self):
        VoiceProfile.objects.create(user=self.head, preset="cedar")
        with mock.patch("apps.ai.llm.chat", return_value=REPLY):
            msg_id = self.client.post(reverse("ai:api_ask"), json.dumps({"text": "hi"}),
                                      content_type="application/json").json()["message"]
        with mock.patch("apps.ai.voice.requests.post", return_value=resp(content=b"ID3mp3")) as tts:
            r = self.client.post(reverse("ai:api_speak", args=[msg_id]))
        self.assertEqual(r["Content-Type"], "audio/mpeg")
        self.assertEqual(r.content, b"ID3mp3")
        body = tts.call_args.kwargs["json"]
        self.assertEqual((body["voice"], body["model"]), ("cedar", "gpt-4o-mini-tts"))
        self.assertTrue(VoiceUsage.objects.filter(kind="spoken").exists())
        # Someone else can't make Omega read another person's conversation aloud.
        self.client.force_login(self.ada_t)
        with mock.patch("apps.ai.voice.requests.post") as tts:
            self.assertEqual(self.client.post(reverse("ai:api_speak", args=[msg_id])).status_code, 404)
        tts.assert_not_called()

    def test_bad_recording_and_text_for_speech(self):
        r = self.client.post(reverse("ai:api_ask"), {"audio": SimpleUploadedFile("x.exe", b"MZ", content_type="application/x-msdownload")})
        self.assertIn("isn't supported", r.json()["error"])
        said = voice.plain_for_speech("**Total:** ₦30,000 — see [receipt](https://x.y/r)\n- one\n- two")
        self.assertNotIn("*", said)
        self.assertNotIn("http", said)
        self.assertIn("naira", said)

    def test_mic_allowed_and_voice_page(self):
        r = self.client.get(reverse("ai:voice_settings"))
        self.assertIn("microphone=(self)", r["Permissions-Policy"])
        self.assertIn("media-src 'self' blob:", r["Content-Security-Policy"])
        self.assertContains(r, "Marin")
        self.client.post(reverse("ai:voice_settings"), {"voice": "nova"})
        self.assertEqual(VoiceProfile.objects.get(user=self.head).preset, "nova")
        self.client.post(reverse("ai:voice_settings"), {"voice": "not-a-voice"})
        self.assertEqual(VoiceProfile.objects.get(user=self.head).preset, "nova")
        self.assertContains(self.client.get("/app/"), 'id="ai-mic"')

    def test_preview_is_cached(self):
        with mock.patch("apps.ai.voice.requests.post", return_value=resp(content=b"ID3a")) as tts:
            self.client.post(reverse("ai:voice_preview", args=["coral"]))
            self.client.post(reverse("ai:voice_preview", args=["coral"]))
        self.assertEqual(tts.call_count, 1)


@mock.patch.dict(os.environ, {**ENV, "ELEVENLABS_API_KEY": "el-test"})
class OwnVoiceTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.client.force_login(self.head)  # "Michael Head"

    def post_recording(self, transcript, seconds="45", consent="yes"):
        clone = mock.Mock(return_value=resp({"voice_id": "vc_123"}))

        def fake(url, **kw):  # voice.py and cloning.py share the same `requests` module
            if url.endswith("/audio/transcriptions"):
                return resp({"text": transcript})
            return clone(url, **kw)
        with mock.patch("requests.post", side_effect=fake):
            r = self.client.post(reverse("ai:own_voice_create"),
                                 {"recording": clip(size=40000), "seconds": seconds, "consent": consent})
        return r.json(), clone

    def test_create_use_and_delete_own_voice(self):
        out, clone = self.post_recording("My name is Michael Head. I am creating a copy of my own voice for Omega "
                                         "in TOKLAK PORTALS. Only I will hear it, and I can delete it at any time.")
        self.assertTrue(out["ok"], out)
        self.assertTrue(clone.call_args.args[0].endswith("/voices/add"))
        self.assertEqual(clone.call_args.kwargs["headers"]["xi-api-key"], "el-test")
        prof = VoiceProfile.objects.get(user=self.head)
        self.assertEqual((prof.own_voice_id, prof.use_own), ("vc_123", True))
        # Omega now speaks to its owner in their voice.
        with mock.patch("apps.ai.cloning.requests.post", return_value=resp(content=b"ID3me")) as el:
            audio, _ = voice.speak("Hello there", user=self.head)
        self.assertEqual(audio, b"ID3me")
        self.assertIn("/text-to-speech/vc_123", el.call_args.args[0])
        # ...but never for anyone else.
        with mock.patch("requests.post", return_value=resp(content=b"ID3preset")) as post:
            voice.speak("Hello", user=self.ada_t)
        self.assertTrue(post.call_args.args[0].endswith("/audio/speech"))  # a preset voice, not the copy
        with mock.patch("apps.ai.cloning.requests.delete") as dele:
            self.client.post(reverse("ai:own_voice_delete"))
        self.assertIn("/voices/vc_123", dele.call_args.args[0])
        prof.refresh_from_db()
        self.assertEqual((prof.own_voice_id, prof.use_own), ("", False))

    def test_someone_elses_clip_is_refused(self):
        out, clone = self.post_recording("Welcome to the evening news. Tonight's top story is the weather.")
        self.assertFalse(out["ok"])
        self.assertIn("consent statement", out["error"])
        clone.assert_not_called()

    def test_needs_consent_tick_and_enough_speech(self):
        good = "My name is Michael. I am creating a copy of my own voice. I can delete it."
        self.assertIn("tick", self.post_recording(good, consent="")[0]["error"])
        self.assertIn("at least", self.post_recording(good, seconds="5")[0]["error"])

    def test_students_cannot_copy_their_voice(self):
        from apps.students import services as stu
        s = stu.register_student(school=self.school, data={"first_name": "Kid", "last_name": "T", "gender": "male"})
        inv = acc.create_invitation(actor_membership=self.hm, email="kid@a.ng",
                                    role=Role.objects.get(school=self.school, key="student"), student=s)
        kid = user("kid@a.ng", "Kid T")
        acc.accept_invitation(kid, inv)
        m = Membership.objects.get(user=kid)
        self.assertFalse(cloning.is_adult_member(m))
        with self.assertRaises(cloning.CloneError):
            cloning.create(membership=m, recording=clip(), seconds=60)
