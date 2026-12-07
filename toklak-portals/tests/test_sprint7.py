"""Sprint 7: secure files, attachments, class groups, live polling, events, Classroom Activity Centre."""
import datetime
import io
import shutil
import tempfile

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.academics import services as ac
from apps.accounts import services as acc
from apps.accounts.models import Membership, Role, User
from apps.activities import services as act
from apps.activities.models import Activity
from apps.connect import services as cx
from apps.core.files import FileRejected, open_file, sniff, store_upload
from apps.core.models import StoredFile
from apps.events import services as ev
from apps.events.models import Event
from apps.familylink import services as fam
from apps.notifications.models import Notification
from apps.students import services as stu

PW = "Str0ng-Passw0rd!"
TODAY = timezone.localdate()
D = datetime.timedelta
MEDIA = tempfile.mkdtemp(prefix="toklak-test-media-")


def user(email, name="U"):
    return User.objects.create_user(email=email, password=PW, full_name=name)


def jpeg_with_gps(name="photo.jpg"):
    img = Image.new("RGB", (64, 48), (200, 30, 30))
    exif = Image.Exif()
    exif[0x8825] = {2: (6.0, 27.0, 0.0), 4: (3.0, 23.0, 0.0)}  # GPS IFD
    exif[0x010F] = "SecretCam"  # Make
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


def pdf_file():
    return SimpleUploadedFile("notes.pdf", b"%PDF-1.4\n%fake but valid header\n", content_type="application/pdf")


@override_settings(MEDIA_ROOT=MEDIA, FILE_STORAGE="local")
class T(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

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
        self.c1 = ac.save_class(school=self.school, data={"name": "JSS 1A", "class_teacher": self.t1})
        self.c2 = ac.save_class(school=self.school, data={"name": "JSS 1B", "class_teacher": self.t2})
        self.ada = self.kid("Ada", self.c1)
        self.zed = self.kid("Zed", self.c2)
        self.mum = self.parent("mum@a.ng", self.ada)
        self.dad = self.parent("dad@a.ng", self.zed)

    def kid(self, first, cls):
        s = stu.register_student(school=self.school, data={"first_name": first, "last_name": "T", "gender": "female"})
        ac.enroll(student=s, school_class=cls, year=self.year)
        return s

    def parent(self, email, child):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name=email[:3].title(), email=email)
        fam.link_guardian(student=child, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.head_m, email=email,
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        u = user(email, email[:3].title())
        acc.accept_invitation(u, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        return u


class FileSafetyTests(T):
    def test_sniff(self):
        self.assertEqual(sniff(b"\xff\xd8\xff\xe0")[0], "image/jpeg")
        self.assertEqual(sniff(b"%PDF-1.7")[0], "application/pdf")
        self.assertEqual(sniff(b"MZ\x90\x00"), (None, None))

    def test_spoofed_extension_rejected(self):
        evil = SimpleUploadedFile("cute.jpg", b"MZ\x90\x00 this is an exe", content_type="image/jpeg")
        with self.assertRaises(FileRejected):
            store_upload(evil, school=self.school, owner=self.t1, purpose="message")

    def test_exif_and_gps_stripped_and_name_not_used_as_key(self):
        f = store_upload(jpeg_with_gps("../../etc/passwd.jpg"), school=self.school, owner=self.t1, purpose="message")
        self.assertNotIn("passwd", f.storage_key)
        data = open_file(f).read()
        self.assertEqual(Image.open(io.BytesIO(data)).getexif().get(0x8825), None)
        self.assertNotIn(b"SecretCam", data)

    def test_size_limit(self):
        from apps.core import files
        big = SimpleUploadedFile("big.pdf", b"%PDF-" + b"0" * 2048)
        old = files.LIMITS["pdf"]
        files.LIMITS["pdf"] = 1024
        try:
            with self.assertRaises(FileRejected):
                store_upload(big, school=self.school, owner=self.t1, purpose="message")
        finally:
            files.LIMITS["pdf"] = old

    def test_unattached_file_never_served(self):
        f = store_upload(pdf_file(), school=self.school, owner=self.head, purpose="message")
        self.client.force_login(self.head)
        self.assertEqual(self.client.get(reverse("file", args=[f.pk])).status_code, 404)


class AttachmentTests(T):
    def test_participants_only(self):
        c = cx.start_conversation(sender=self.mum, school=self.school, recipient=self.t1, body="Report attached")
        cx.send_message(sender=self.mum, conversation=c, body="", files=[pdf_file(), jpeg_with_gps()])
        files = StoredFile.objects.filter(purpose="message")
        self.assertEqual(files.count(), 2)
        img = files.get(kind="image")
        self.client.force_login(self.t1)
        resp = self.client.get(reverse("file", args=[img.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "image/jpeg")
        self.assertIn("sandbox", resp["Content-Security-Policy"])
        self.client.force_login(self.t2)
        self.assertEqual(self.client.get(reverse("file", args=[img.pk])).status_code, 404)
        self.client.force_login(self.dad)
        self.assertEqual(self.client.get(reverse("file", args=[img.pk])).status_code, 404)

    def test_hidden_message_hides_attachment(self):
        c = cx.start_conversation(sender=self.t1, school=self.school, recipient=self.mum, body="x")
        msg = cx.send_message(sender=self.t1, conversation=c, body="", files=[jpeg_with_gps()])
        rep = cx.report_message(reporter=self.mum, message=msg, reason="bad")
        cx.resolve_report(moderator_membership=self.head_m, report=rep, hide=True)
        self.client.force_login(self.mum)
        f = StoredFile.objects.get(purpose="message")
        self.assertEqual(self.client.get(reverse("file", args=[f.pk])).status_code, 404)

    def test_video_not_allowed_in_messages_and_max_four(self):
        c = cx.start_conversation(sender=self.mum, school=self.school, recipient=self.t1, body="x")
        with self.assertRaises(cx.ConnectError):
            cx.send_message(sender=self.mum, conversation=c, body="x", files=[pdf_file() for _ in range(5)])
        mp4 = SimpleUploadedFile("v.mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 100)
        with self.assertRaises(cx.ConnectError):
            cx.send_message(sender=self.mum, conversation=c, body="x", files=[mp4])


class ClassGroupTests(T):
    def test_membership_is_live(self):
        g = cx.class_group(self.c1)
        self.assertEqual(set(cx.group_members(g)), {self.t1, self.mum})
        self.assertFalse(cx.is_group_member(self.dad, g))
        self.assertFalse(cx.is_group_member(self.t2, g))
        ac.enroll(student=self.zed, school_class=self.c1, year=self.year)  # Zed moves to JSS 1A
        self.assertTrue(cx.is_group_member(self.dad, g))

    def test_posting_rules(self):
        g = cx.class_group(self.c1)
        cx.send_message(sender=self.t1, conversation=g, body="Welcome, parents!")
        with self.assertRaises(cx.ConnectError):
            cx.send_message(sender=self.mum, conversation=g, body="Hi")
        g.parents_can_post = True
        g.save()
        cx.send_message(sender=self.mum, conversation=g, body="Thank you!")
        with self.assertRaises(cx.ConnectError):
            cx.send_message(sender=self.dad, conversation=g, body="I'm not in this class")

    def test_groups_listed_and_page_access(self):
        rows = cx.inbox(self.mum, self.school)
        self.assertTrue(any(r["group"] and r["c"].school_class == self.c1 for r in rows))
        g = cx.class_group(self.c1)
        self.client.force_login(self.dad)
        self.assertEqual(self.client.get(reverse("connect:conversation", args=[g.pk])).status_code, 404)
        self.client.force_login(self.mum)
        self.assertContains(self.client.get(reverse("connect:conversation", args=[g.pk])), "only teachers post")

    def test_poll_returns_new_messages_only(self):
        c = cx.start_conversation(sender=self.mum, school=self.school, recipient=self.t1, body="First")
        first = c.messages.get()
        cx.send_message(sender=self.t1, conversation=c, body="Second")
        self.client.force_login(self.mum)
        data = self.client.get(reverse("connect:poll", args=[c.pk]) + f"?after={first.pk}").json()
        self.assertIn("Second", data["html"])
        self.assertNotIn("First", data["html"])
        self.client.force_login(self.t2)
        self.assertEqual(self.client.get(reverse("connect:poll", args=[c.pk])).status_code, 404)


class EventTests(T):
    def make(self, audience, classes=(), **kw):
        data = {"title": f"{audience} event", "description": "", "category": "other", "starts_on": TODAY + D(3),
                "ends_on": None, "start_time": None, "end_time": None, "location": "", "audience": audience}
        data.update(kw)
        return ev.save_event(membership=self.head_m, data=data, classes=list(classes))

    def test_visibility(self):
        staff = self.make(Event.STAFF)
        cls = self.make(Event.CLASSES, [self.c1])
        everyone = self.make(Event.EVERYONE)
        mum_m = Membership.objects.get(user=self.mum)
        self.assertFalse(ev.visible(mum_m, staff))
        self.assertTrue(ev.visible(mum_m, cls))
        self.assertTrue(ev.visible(mum_m, everyone))
        dad_m = Membership.objects.get(user=self.dad)
        self.assertFalse(ev.visible(dad_m, cls))
        self.assertTrue(ev.visible(self.t1_m, cls))
        self.assertFalse(ev.visible(self.t2_m, cls))

    def test_rules_and_notify(self):
        with self.assertRaises(ev.EventError):
            self.make(Event.EVERYONE, ends_on=TODAY)  # ends before start
        with self.assertRaises(ev.EventError):
            self.make(Event.CLASSES)  # no classes
        with self.assertRaises(ev.EventError):
            ev.save_event(membership=self.t1_m, data={}, classes=[])
        e = ev.save_event(membership=self.head_m, notify_audience=True, classes=[self.c1], data={
            "title": "JSS1 trip", "description": "Zoo", "category": "sports", "starts_on": TODAY + D(5),
            "ends_on": None, "start_time": None, "end_time": None, "location": "", "audience": "classes"})
        self.assertTrue(Notification.objects.filter(user=self.mum, category="events").exists())
        self.assertFalse(Notification.objects.filter(user=self.dad, category="events").exists())
        ev.cancel_event(membership=self.head_m, event=e)
        self.assertEqual(ev.visible_events(self.head_m, TODAY, TODAY + D(30)), [])

    def test_calendar_pages(self):
        e = self.make(Event.CLASSES, [self.c1])
        self.client.force_login(self.mum)
        self.assertContains(self.client.get(reverse("events:calendar")), "classes event")
        self.client.force_login(self.dad)
        self.assertNotContains(self.client.get(reverse("events:calendar")), "classes event")
        self.assertEqual(self.client.get(reverse("events:detail", args=[e.pk])).status_code, 404)
        self.client.force_login(self.head)
        for url in (reverse("events:new"), reverse("events:edit", args=[e.pk]), reverse("dashboard:home")):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class ActivityTests(T):
    def draft(self):
        a = act.create(membership=self.t1_m, school_class=self.c1, title="Bean planting", description="Science",
                       activity_date=TODAY)
        act.add_media(membership=self.t1_m, activity=a, files=[jpeg_with_gps()])
        return a

    def test_only_teachers_of_class_can_post(self):
        with self.assertRaises(act.ActivityError):
            act.create(membership=self.t2_m, school_class=self.c1, title="x", description="", activity_date=TODAY)

    def test_full_workflow_and_visibility(self):
        a = self.draft()
        mum_m, dad_m = Membership.objects.get(user=self.mum), Membership.objects.get(user=self.dad)
        media = StoredFile.objects.get(purpose="activity")
        self.assertFalse(act.can_view(mum_m, a))
        act.submit(membership=self.t1_m, activity=a)
        self.assertTrue(Notification.objects.filter(user=self.head, category="activities").exists())
        with self.assertRaises(act.ActivityError):
            act.add_media(membership=self.t1_m, activity=a, files=[jpeg_with_gps()])  # locked while in review
        with self.assertRaises(act.ActivityError):
            act.review(membership=self.t1_m, activity=a, decision="approve")
        with self.assertRaises(act.ActivityError):
            act.review(membership=self.head_m, activity=a, decision="reject", note="")
        act.review(membership=self.head_m, activity=a, decision="approve")
        a.refresh_from_db()
        self.assertFalse(act.can_view(mum_m, a))  # approved isn't published
        act.publish(membership=self.head_m, activity=a)
        a.refresh_from_db()
        self.assertTrue(act.can_view(mum_m, a))
        self.assertFalse(act.can_view(dad_m, a))
        self.assertFalse(act.can_view(self.t2_m, a))
        self.assertTrue(Notification.objects.filter(user=self.mum, category="activities").exists())
        self.client.force_login(self.mum)
        self.assertEqual(self.client.get(reverse("file", args=[media.pk])).status_code, 200)
        self.client.force_login(self.dad)
        self.assertEqual(self.client.get(reverse("file", args=[media.pk])).status_code, 404)
        act.unpublish(membership=self.head_m, activity=a, note="Wrong class")
        self.client.force_login(self.mum)
        self.assertEqual(self.client.get(reverse("file", args=[media.pk])).status_code, 404)
        self.assertEqual(list(a.events.order_by("created_at").values_list("action", flat=True)),
                         ["created", "submitted", "approve", "published", "unpublished"])

    def test_changes_requested_reopens_editing(self):
        a = self.draft()
        act.submit(membership=self.t1_m, activity=a)
        act.review(membership=self.head_m, activity=a, decision="changes", note="Blur faces")
        a.refresh_from_db()
        act.add_media(membership=self.t1_m, activity=a, files=[jpeg_with_gps()])
        self.assertEqual(a.media.count(), 2)

    def test_remove_media_deletes_file(self):
        a = self.draft()
        m = a.media.get()
        with self.captureOnCommitCallbacks(execute=True):
            act.remove_media(membership=self.t1_m, media=m)
        self.assertFalse(StoredFile.objects.filter(purpose="activity").exists())

    def test_web_flow_and_pages(self):
        self.client.force_login(self.t1)
        resp = self.client.post(reverse("activities:new"), {"school_class": self.c1.pk, "title": "Art day",
                                                            "description": "Painting", "activity_date": TODAY.isoformat(),
                                                            "files": [jpeg_with_gps()]})
        a = Activity.objects.get(title="Art day")
        self.assertRedirects(resp, reverse("activities:detail", args=[a.pk]))
        self.assertEqual(a.media.count(), 1)
        self.client.post(reverse("activities:detail", args=[a.pk]), {"action": "submit"})
        a.refresh_from_db()
        self.assertEqual(a.status, Activity.SUBMITTED)
        self.client.force_login(self.mum)
        self.assertEqual(self.client.get(reverse("activities:detail", args=[a.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("activities:home")), "Art day")
        for u in (self.head, self.t1, self.mum):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse("activities:home")).status_code, 200)
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("activities:home") + "?status=submitted"), "Art day")

    def _img(self, fmt, name, mode="RGB"):
        buf = io.BytesIO()
        Image.new(mode, (40, 30), (10, 120, 200) if mode == "RGB" else (10, 120, 200, 128)).save(buf, format=fmt)
        return SimpleUploadedFile(name, buf.getvalue())

    def test_other_photo_formats_converted(self):
        import pillow_heif
        pillow_heif.register_heif_opener()
        cases = [("GIF", "a.gif", "RGB", "image/jpeg"), ("BMP", "b.bmp", "RGB", "image/jpeg"),
                 ("TIFF", "c.tif", "RGB", "image/jpeg"), ("HEIF", "d.heic", "RGB", "image/jpeg"),
                 ("PNG", "e.png", "RGBA", "image/png")]
        for fmt, name, mode, expected in cases:
            f = store_upload(self._img(fmt, name, mode), school=self.school, owner=self.t1, purpose="activity",
                             allowed_kinds=("image", "video"))
            self.assertEqual(f.content_type, expected, fmt)
            Image.open(io.BytesIO(open_file(f).read())).verify()
        mov = SimpleUploadedFile("clip.mov", b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00" + b"0" * 64)
        self.assertEqual(store_upload(mov, school=self.school, owner=self.t1, purpose="activity",
                                      allowed_kinds=("image", "video")).content_type, "video/quicktime")

    def test_rejected_photo_saves_nothing_and_keeps_typing(self):
        self.client.force_login(self.t1)
        bad = SimpleUploadedFile("virus.jpg", b"MZ\x90\x00 nope")
        resp = self.client.post(reverse("activities:new"), {"school_class": self.c1.pk, "title": "Drawing",
                                                            "description": "Crayons", "activity_date": TODAY.isoformat(),
                                                            "files": [bad]})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Activity.objects.filter(title="Drawing").exists())
        self.assertContains(resp, "Nothing was saved")
        self.assertContains(resp, 'value="Drawing"')
        self.assertContains(resp, 'name="files" multiple accept="image/*,video/*">')

    def test_storage_failure_is_friendly(self):
        with override_settings(FILE_STORAGE="supabase"):  # no Supabase keys in tests
            with self.assertRaisesMessage(FileRejected, "file storage isn't working"):
                store_upload(jpeg_with_gps(), school=self.school, owner=self.t1, purpose="activity")

    def test_approved_can_be_sent_back_to_add_photos(self):
        a = act.create(membership=self.t1_m, school_class=self.c1, title="Drawing", description="Crayons",
                       activity_date=TODAY)
        act.submit(membership=self.t1_m, activity=a)
        act.review(membership=self.head_m, activity=a, decision="approve")
        self.client.force_login(self.head)
        self.assertContains(self.client.get(reverse("activities:detail", args=[a.pk])), "Send back to draft")
        act.review(membership=self.head_m, activity=a, decision="changes", note="Please add the photos.")
        a.refresh_from_db()
        self.assertEqual(a.status, Activity.CHANGES)
        act.add_media(membership=self.t1_m, activity=a, files=[jpeg_with_gps()])
        self.assertEqual(a.media.count(), 1)

    def test_cross_school_isolation(self):
        a = self.draft()
        act.submit(membership=self.t1_m, activity=a)
        act.review(membership=self.head_m, activity=a, decision="approve")
        act.publish(membership=self.head_m, activity=a)
        other_head = user("hb@b.ng")
        acc.provision_school(name="Beta", head_user=other_head)
        self.client.force_login(other_head)
        self.assertEqual(self.client.get(reverse("activities:detail", args=[a.pk])).status_code, 404)
        media = StoredFile.objects.get(purpose="activity")
        self.assertEqual(self.client.get(reverse("file", args=[media.pk])).status_code, 404)
