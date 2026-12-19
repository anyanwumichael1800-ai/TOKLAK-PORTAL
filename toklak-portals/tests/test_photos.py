"""Profile pictures, school logos and student photos: upload, privacy, display, PDF."""
import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts import services as acc
from apps.accounts.models import Role, User
from apps.core.models import StoredFile
from apps.familylink import services as fam

from .test_ai_agent import PW, Base, user

TMP = tempfile.mkdtemp()


def img(color="red", size=(1600, 1200), fmt="JPEG", name="p.jpg", exif_gps=False):
    buf = io.BytesIO()
    im = Image.new("RGB", size, color)
    kwargs = {}
    if exif_gps:
        ex = Image.Exif()
        ex[0x8825] = {2: (6.0, 27.0, 0.0)}  # GPS latitude
        kwargs["exif"] = ex
    im.save(buf, format=fmt, **kwargs)
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


@override_settings(MEDIA_ROOT=TMP, FILE_STORAGE="local")
class PhotoTests(Base):
    def parent_of(self, child, email="mum@a.ng"):
        g, _ = fam.find_or_create_guardian(school=self.school, full_name="Mum", email=email)
        fam.link_guardian(student=child, guardian=g, relationship="mother")
        inv = acc.create_invitation(actor_membership=self.hm, email=email,
                                    role=Role.objects.get(school=self.school, key="parent"), guardian=g)
        u = user(email, "Mum")
        acc.accept_invitation(u, inv)
        fam.verify_guardian(guardian=g, method="in_person_id")
        return u

    def test_my_profile_picture_upload_shrinks_and_shows(self):
        self.client.force_login(self.head)
        r = self.client.post(reverse("accounts:profile_photo"), {"photo": img(exif_gps=True)})
        self.assertRedirects(r, reverse("accounts:profile"), fetch_redirect_response=False)
        self.head.refresh_from_db()
        self.assertIsNotNone(self.head.photo_id)
        url = reverse("user_photo", args=[self.head.pk, str(self.head.photo_id)[:8]])
        self.assertContains(self.client.get("/app/"), url)  # top bar avatar
        pic = self.client.get(url)
        self.assertEqual(pic.status_code, 200)
        data = b"".join(pic.streaming_content)
        im = Image.open(io.BytesIO(data))
        self.assertLessEqual(max(im.size), 512)
        self.assertNotIn(0x8825, im.getexif())  # location removed
        # Replacing deletes the old file.
        old = self.head.photo_id
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("accounts:profile_photo"), {"photo": img("blue")})
        self.assertFalse(StoredFile.objects.filter(pk=old).exists())
        self.client.post(reverse("accounts:profile_photo"), {"remove": "1"})
        self.head.refresh_from_db()
        self.assertIsNone(self.head.photo_id)

    def test_not_an_image_is_rejected(self):
        self.client.force_login(self.head)
        r = self.client.post(reverse("accounts:profile_photo"),
                             {"photo": SimpleUploadedFile("x.jpg", b"<script>alert(1)</script>")}, follow=True)
        self.assertContains(r, "couldn&#x27;t get a picture out of that file")
        self.head.refresh_from_db()
        self.assertIsNone(self.head.photo_id)

    def test_user_photo_only_visible_within_shared_schools(self):
        self.client.force_login(self.ada_t)
        self.client.post(reverse("accounts:profile_photo"), {"photo": img()})
        self.ada_t.refresh_from_db()
        url = reverse("user_photo", args=[self.ada_t.pk, "x"])
        self.client.force_login(self.head)  # same school
        self.assertEqual(self.client.get(url).status_code, 200)
        stranger = User.objects.create_user(email="z@z.ng", password=PW)
        acc.provision_school(name="Other", head_user=stranger)
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_school_logo_needs_settings_permission_and_shows_in_menu_and_pdf(self):
        self.client.force_login(self.ada_t)
        r = self.client.post(reverse("accounts:school_logo"), {"logo": img(fmt="PNG", name="l.png")})
        self.assertIn(r.status_code, (302, 403))
        self.school.refresh_from_db()
        self.assertIsNone(self.school.logo_id)
        self.client.force_login(self.head)
        self.client.post(reverse("accounts:school_logo"), {"logo": img(fmt="PNG", name="l.png")})
        self.school.refresh_from_db()
        self.assertIsNotNone(self.school.logo_id)
        self.assertContains(self.client.get("/app/"), reverse("school_logo", args=[self.school.pk, str(self.school.logo_id)[:8]]))
        self.client.force_login(self.ada_t)  # members can see it
        self.assertEqual(self.client.get(reverse("school_logo", args=[self.school.pk, "v"])).status_code, 200)

    def test_student_photo_on_register_edit_and_access(self):
        self.client.force_login(self.head)
        r = self.client.post(reverse("students:create"), {"first_name": "Zainab", "last_name": "Musa", "gender": "female",
                                                          "picture": img("green")})
        self.assertEqual(r.status_code, 302, r.content[:2000])
        from apps.students.models import Student
        z = Student.objects.get(first_name="Zainab")
        self.assertIsNotNone(z.photo_id)
        url = reverse("student_photo", args=[z.pk, "v"])
        self.assertContains(self.client.get(reverse("students:list")), reverse("student_photo", args=[z.pk, str(z.photo_id)[:8]]))
        self.assertEqual(self.client.get(url).status_code, 200)
        # Teacher of a different class can't see Zainab (not in their class); a parent sees only their own child.
        self.client.force_login(self.ada_t)
        self.assertEqual(self.client.get(url).status_code, 404)
        mum = self.parent_of(self.chidi)
        self.client.force_login(self.head)
        self.client.post(reverse("students:photo", args=[self.chidi.pk]), {"photo": img("yellow")})
        self.client.force_login(mum)
        self.assertEqual(self.client.get(reverse("student_photo", args=[self.chidi.pk, "v"])).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 404)
        # Teacher of Chidi's class can see Chidi's photo.
        self.client.force_login(self.ada_t)
        self.assertEqual(self.client.get(reverse("student_photo", args=[self.chidi.pk, "v"])).status_code, 200)
        # Teachers can't upload student photos (needs students.manage).
        r = self.client.post(reverse("students:photo", args=[self.tobi.pk]), {"photo": img()})
        self.assertIn(r.status_code, (302, 403))
        self.tobi.refresh_from_db()
        self.assertIsNone(self.tobi.photo_id)

    def test_edit_form_changes_photo(self):
        self.client.force_login(self.head)
        r = self.client.post(reverse("students:edit", args=[self.tobi.pk]), {
            "first_name": "Tobi", "last_name": "Bello", "gender": "male", "picture": img()})
        self.assertEqual(r.status_code, 302)
        self.tobi.refresh_from_db()
        self.assertIsNotNone(self.tobi.photo_id)

    def test_hr_sets_staff_picture(self):
        self.client.force_login(self.head)
        self.client.post(reverse("staff:photo", args=[self.ada_t.pk]), {"photo": img()})
        self.ada_t.refresh_from_db()
        self.assertIsNotNone(self.ada_t.photo_id)
        self.assertContains(self.client.get(reverse("staff:home")), reverse("user_photo", args=[self.ada_t.pk, str(self.ada_t.photo_id)[:8]]))

    def test_raw_file_route_never_serves_photos(self):
        self.client.force_login(self.head)
        self.client.post(reverse("accounts:profile_photo"), {"photo": img()})
        self.head.refresh_from_db()
        self.assertEqual(self.client.get(reverse("file", args=[self.head.photo_id])).status_code, 404)

    def test_pdf_has_logo_and_photo(self):
        from apps.core import photos
        from apps.results.pdf import _picture
        photos.set_photo(self.chidi, img(), purpose="student_photo", school=self.school, by=self.head)
        photos.set_photo(self.school, img(fmt="PNG", name="l.png"), purpose="logo", school=self.school, by=self.head)
        self.chidi.refresh_from_db()
        self.assertIsNotNone(_picture(self.chidi.photo))
        self.assertIsNotNone(_picture(self.school.logo))
        self.assertIsNone(_picture(None))
