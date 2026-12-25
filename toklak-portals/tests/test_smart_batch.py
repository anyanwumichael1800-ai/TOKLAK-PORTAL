"""Smart batch: ready check, grouped class choices, notes, age checks, families, duplicates, health, summary,
next steps; and the same thinking for one form in Omega chat."""
import json
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from apps.academics.access import current_year
from apps.academics.models import AcademicYear, SchoolClass, Term
from apps.ai import batch
from apps.ai.models import BatchJob
from apps.students.models import Student

from .test_omega_control import BatchTests, OmegaControlBase, chat_reply, jpeg

FORM = dict(BatchTests.FORM, uncertain=[])


def no_year(school):
    Term.objects.filter(school=school).update(is_current=False)
    AcademicYear.objects.filter(school=school).update(is_current=False)


@override_settings(FILE_STORAGE="local")
class SmartBase(OmegaControlBase):
    def read(self, forms):
        job = batch.start(membership=self.head, uploads=[SimpleUploadedFile(f"{i}.jpg", jpeg(), "image/jpeg")
                                                         for i in range(len(forms))])
        with mock.patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), \
                mock.patch("apps.ai.llm.chat", side_effect=[chat_reply(json.dumps(f)) for f in forms]):
            for i in range(len(forms)):
                batch.read_one(membership=self.head, job=job, n=i)
        job.refresh_from_db()
        return job

    def post_rows(self, job, extra):
        post = dict(extra)
        for i, row in enumerate(job.rows):
            post[f"r{i}_include"] = "1" if row.get("include", True) else ""
            for k, v in row.items():
                if isinstance(v, str) and k not in ("include",):
                    post[f"r{i}_{k}"] = v
            post[f"r{i}_class"] = str(row.get("class_id") or "")
        return self.client.post(reverse("ai:batch_review", args=[job.pk]), post)



class SmartBatchTests(SmartBase):
    def test_ready_check_sets_school_year_with_one_tap(self):
        no_year(self.school)
        job = self.read([FORM])
        self.login(self.head.user)
        page = self.client.get(reverse("ai:batch_review", args=[job.pk]))
        self.assertContains(page, "Yes, set the school year now")
        self.client.post(reverse("ai:batch_review", args=[job.pk]), {"do": "set_year"})
        y = current_year(self.school)
        self.assertIsNotNone(y)
        self.assertTrue(Term.objects.filter(school=self.school, academic_year=y, is_current=True).exists())

    def test_grouped_class_choice_sets_every_form_and_keep_as_written(self):
        forms = [dict(FORM, first_name="Ada", last_name="One", class_written="JSS TWO", guardian_phone="08011111111"),
                 dict(FORM, first_name="Bola", last_name="Two", class_written="Jss2", guardian_phone="08022222222"),
                 dict(FORM, first_name="Chi", last_name="Three", class_written="Primary Six",
                      guardian_phone="08033333333")]
        job = self.read(forms)
        groups = batch.class_groups(self.school, self.head, job.rows)
        jss = next(g for g in groups if g["key"].startswith("jss2"))
        self.assertEqual(sorted(jss["rows"]), [0, 1])  # "JSS TWO" and "Jss2" are one group
        self.login(self.head.user)
        page = self.client.get(reverse("ai:batch_review", args=[job.pk]))
        self.assertContains(page, "Classes on the forms")
        self.assertContains(page, "as written")
        self.post_rows(job, {"grp": f"asis:JSS TWO|{jss['rows_csv'] if 'rows_csv' in jss else '0,1'}"})
        job.refresh_from_db()
        self.assertEqual({job.rows[0]["class_id"], job.rows[1]["class_id"]}, {"asis:JSS TWO"})
        self.assertNotEqual(job.rows[2]["class_id"], "asis:JSS TWO")
        res = batch.register(membership=self.head, job=job, rows=job.rows)
        self.assertEqual(len(res["registered"]), 3, res)
        c = SchoolClass.objects.get(school=self.school, name="JSS TWO")
        self.assertEqual(c.enrollments.count(), 2)

    def test_siblings_share_parent_and_family(self):
        forms = [dict(FORM, first_name="Eniola", guardian_phone="08154832278"),
                 dict(FORM, first_name="Tolu", guardian_phone="08154832278", guardian_phone_2="")]
        job = self.read(forms)
        self.assertEqual(len(batch.family_notes(job.rows)), 2)
        res = batch.register(membership=self.head, job=job, rows=job.rows)
        self.assertEqual(len(res["registered"]), 2, res)
        a = Student.objects.get(school=self.school, first_name="Eniola", last_name="Owolabi")
        b = Student.objects.get(school=self.school, first_name="Tolu", last_name="Owolabi")
        self.assertEqual(a.guardian_links.get().guardian_id, b.guardian_links.get().guardian_id)
        self.assertIsNotNone(a.family_id)
        self.assertEqual(a.family_id, b.family_id)
        self.assertEqual(a.family.name, "Owolabi family")

    def test_duplicate_suggests_update_and_fills_gaps_only(self):
        s = Student.objects.filter(school=self.school, status="active").exclude(pk=self.student.pk).first()
        s.address = "Old address"
        s.save()
        job = self.read([dict(FORM, first_name=s.first_name, last_name=s.last_name, address="New address",
                                     date_of_birth="")])
        self.assertEqual(job.rows[0]["action"], "update")
        self.assertEqual(job.rows[0]["dup_id"], s.pk)
        before = Student.objects.filter(school=self.school).count()
        res = batch.register(membership=self.head, job=job, rows=job.rows)
        self.assertEqual(len(res["updated"]), 1, res)
        self.assertEqual(Student.objects.filter(school=self.school).count(), before)
        s.refresh_from_db()
        self.assertEqual(s.address, "Old address")  # never overwritten

    def test_duplicate_skip(self):
        s = Student.objects.filter(school=self.school, status="active").first()
        job = self.read([dict(FORM, first_name=s.first_name, last_name=s.last_name)])
        rows = [dict(job.rows[0], action="skip")]
        before = Student.objects.filter(school=self.school).count()
        res = batch.register(membership=self.head, job=job, rows=rows)
        self.assertEqual((res["skipped"], Student.objects.filter(school=self.school).count()), (1, before))

    def test_health_saved_only_when_chosen(self):
        from apps.ops.models import HealthProfile
        job = self.read([dict(FORM, blood_group="o +", genotype="as", conditions="No")])
        self.assertEqual(job.rows[0]["health"]["blood_group"], "O+")
        self.assertEqual(job.rows[0]["health"]["conditions"], "")
        res = batch.register(membership=self.head, job=job, rows=job.rows, save_health=True)
        s = Student.objects.get(pk=res["registered"][0]["id"])
        hp = HealthProfile.objects.get(student=s)
        self.assertEqual((hp.blood_group, hp.genotype), ("O+", "AS"))
        self.assertEqual(res["health_saved"], 1)

    def test_notes_age_check_summary_and_next_steps(self):
        jss = SchoolClass.objects.create(school=self.school, name="JSS 2", level="JSS 2")
        job = self.read([dict(FORM, date_of_birth="2022-01-01", class_written="JSS 2",
                              notes=["Date written 'AEC 10 2015' read as 10 December 2015"])])
        self.assertEqual(job.rows[0]["class_id"], str(jss.pk))
        self.assertTrue(any("unusual" in w for w in job.rows[0]["warnings"]), job.rows[0]["warnings"])
        self.assertIn("AEC", job.rows[0]["notes"][0])
        sm = batch.summary(self.school, job.rows)
        self.assertIn("Register 1 student(s): 1 in JSS 2", sm["text"])
        self.login(self.head.user)
        page = self.client.get(reverse("ai:batch_review", args=[job.pk]))
        self.assertContains(page, "When you press Register")
        self.assertContains(page, "AEC 10 2015")
        batch.register(membership=self.head, job=job, rows=job.rows)
        page = self.client.get(reverse("ai:batch_review", args=[job.pk]))
        self.assertContains(page, "Invite their parents to FamilyLink")
        self.assertContains(page, "Print ID cards: JSS 2")

    def test_age_note_values(self):
        import datetime
        ok = (datetime.date.today() - datetime.timedelta(days=int(365.25 * 12))).isoformat()
        self.assertEqual(batch.age_note(ok, "JSS 2"), "")
        self.assertIn("unusual", batch.age_note("2023-01-01", "SS 3"))
        self.assertEqual(batch.age_note("", "JSS 2"), "")
        self.assertEqual(batch.age_note(ok, "Blue House"), "")


@override_settings(FILE_STORAGE="local")
class SmartChatFormTests(OmegaControlBase):
    def test_one_confirm_sets_year_matches_class_links_family_saves_health(self):
        from apps.ops.models import HealthProfile
        no_year(self.school)
        SchoolClass.objects.create(school=self.school, name="JSS 2", level="JSS 2")
        out = self.run_tool(self.head, "register_student", {
            "first_name": "Eniola", "last_name": "Owolabi", "gender": "female", "class_name": "JSS TWO",
            "guardian_phone": "08154832278", "blood_group": "O+", "genotype": "AS"})
        a = self.conv.actions.latest("pk")
        self.assertTrue(a.args["set_year"])
        self.assertIn("First sets your school year", a.summary)
        self.assertIn("JSS TWO", a.summary + str(out))
        self.confirm(a)
        s = Student.objects.get(school=self.school, first_name="Eniola", last_name="Owolabi")
        self.assertIsNotNone(current_year(self.school))
        self.assertEqual(s.enrollments.get().school_class.name, "JSS 2")
        self.assertEqual(HealthProfile.objects.get(student=s).genotype, "AS")

    def test_keep_class_as_written(self):
        self.run_tool(self.head, "register_student", {
            "first_name": "Ada", "last_name": "Obi", "gender": "female", "class_name": "Jss Two Gold",
            "class_as_written": True})
        a = self.conv.actions.latest("pk")
        self.assertIn("as written", a.summary)
        self.confirm(a)
        s = Student.objects.get(school=self.school, first_name="Ada", last_name="Obi")
        self.assertEqual(s.enrollments.get().school_class.name, "Jss Two Gold")


@override_settings(FILE_STORAGE="local")
class DuplicateStopTests(SmartBase):
    def test_same_child_twice_in_one_pile_makes_one_record(self):
        job = self.read([dict(FORM, first_name="Samuel", last_name="Abolade", middle_name="Olimide"),
                         dict(FORM, first_name="Samuel", last_name="Abolade", middle_name="", address="Lagos")])
        self.assertIn(1, batch.same_child_notes(job.rows))
        res = batch.register(membership=self.head, job=job, rows=job.rows)
        self.assertEqual(Student.objects.filter(school=self.school, first_name="Samuel", last_name="Abolade").count(), 1)
        self.assertEqual((len(res["registered"]), len(res["updated"])), (1, 1), res)

    def test_two_batches_of_the_same_forms_do_not_duplicate(self):
        forms = [dict(FORM, first_name="Winner", last_name="Adamolekun")]
        job1, job2 = self.read(forms), self.read(forms)  # both read before either is registered
        batch.register(membership=self.head, job=job1, rows=job1.rows)
        res = batch.register(membership=self.head, job=job2, rows=job2.rows)
        self.assertEqual(Student.objects.filter(school=self.school, last_name="Adamolekun").count(), 1)
        self.assertEqual(len(res["updated"]), 1, res)

    def test_different_child_same_name_only_when_chosen(self):
        job = self.read([dict(FORM, first_name="Tolu", last_name="Ade"), dict(FORM, first_name="Tolu", last_name="Ade")])
        rows = [job.rows[0], dict(job.rows[1], action="new_anyway")]
        batch.register(membership=self.head, job=job, rows=rows)
        self.assertEqual(Student.objects.filter(school=self.school, first_name="Tolu", last_name="Ade").count(), 2)

    def test_chat_refuses_duplicate_and_offers_update(self):
        s = self.student
        out, a = self.run_tool(self.head, "register_student", {"first_name": s.first_name, "last_name": s.last_name,
                                                               "gender": "female"})
        self.assertIn("already registered", out["error"])
        self.assertIn("update_student", out["error"])
        out, a = self.run_tool(self.head, "update_student", {"student": s.admission_number,
                                                             "address": "12 New Road"})
        self.confirm(a)
        s.refresh_from_db()
        self.assertEqual(s.address, "12 New Road")

    def test_duplicates_page_keeps_first_and_moves_details(self):
        from apps.records.models import StudentDocument
        job = self.read([dict(FORM, first_name="Samuel", last_name="Abolade", date_of_birth="")])
        batch.register(membership=self.head, job=job, rows=job.rows)
        keep = Student.objects.get(school=self.school, first_name="Samuel", last_name="Abolade")
        job2 = self.read([dict(FORM, first_name="Samuel", last_name="Abolade", date_of_birth="2014-03-02")])
        batch.register(membership=self.head, job=job2, rows=[dict(job2.rows[0], action="new_anyway")])
        copy = Student.objects.filter(school=self.school, first_name="Samuel").exclude(pk=keep.pk).get()
        self.login(self.head.user)
        page = self.client.get(reverse("students:remove_duplicates"))
        self.assertContains(page, copy.admission_number)
        self.client.post(reverse("students:remove_duplicates"), {"ids": [copy.pk], "confirm": "1"})
        self.assertFalse(Student.objects.filter(pk=copy.pk).exists())
        keep.refresh_from_db()
        self.assertEqual(str(keep.date_of_birth), "2014-03-02")  # moved across from the copy
        self.assertEqual(StudentDocument.objects.filter(student=keep).count(), 2)
        self.assertContains(self.client.get(reverse("students:remove_duplicates")), "No duplicate students")

    def test_omega_removes_duplicates_with_one_confirm(self):
        job = self.read([dict(FORM, first_name="Samuel", last_name="Abolade")])
        batch.register(membership=self.head, job=job, rows=job.rows)
        job2 = self.read([dict(FORM, first_name="Samuel", last_name="Abolade")])
        batch.register(membership=self.head, job=job2, rows=[dict(job2.rows[0], action="new_anyway")])
        self.assertEqual(Student.objects.filter(school=self.school, first_name="Samuel").count(), 2)
        out, a = self.run_tool(self.head, "remove_duplicate_students", {})
        self.assertIsNotNone(a, out)
        self.assertIn("keep", a.summary)
        self.assertFalse(a.auto)
        self.confirm(a)
        self.assertEqual(Student.objects.filter(school=self.school, first_name="Samuel").count(), 1)
        out, a = self.run_tool(self.head, "remove_duplicate_students", {})
        self.assertIsNone(a)
        self.assertIn("No duplicates", str(out))

    def test_teacher_cannot_remove_duplicates(self):
        out, a = self.run_tool(self.tm, "remove_duplicate_students", {})
        self.assertIsNone(a)


@override_settings(FILE_STORAGE="local")
class BigBatchTests(SmartBase):
    def zip_of(self, n, extra=()):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for i in range(n):
                z.writestr(f"Images/form{i:03d}.jpg", jpeg())
            for name, data in extra:
                z.writestr(name, data)
        return buf.getvalue()

    def test_zip_upload_is_unzipped_on_the_server_too(self):
        self.login(self.head.user)
        z = self.zip_of(3, [("Images/notes.txt", b"hi"), ("__MACOSX/._form000.jpg", b"x")])
        r = self.client.post(reverse("ai:batch"), {"forms": [SimpleUploadedFile("Images.zip", z, "application/zip")]},
                             HTTP_X_REQUESTED_WITH="fetch").json()
        self.assertTrue(r["ok"], r)
        job = BatchJob.objects.get(school=self.school)
        self.assertEqual(len(job.files), 3)

    def test_bad_zip_explains(self):
        with self.assertRaises(batch.BatchError) as cm:
            batch.start(membership=self.head, uploads=[SimpleUploadedFile("Images.zip", b"PK\x05\x06broken",
                                                                          "application/zip")])
        self.assertIn("normal zip", str(cm.exception))

    def test_photos_sent_in_groups_up_to_the_limit(self):
        self.login(self.head.user)
        first = self.client.post(reverse("ai:batch"), {"more": "1", "forms": [
            SimpleUploadedFile(f"{i}.jpg", jpeg(), "image/jpeg") for i in range(10)]},
            HTTP_X_REQUESTED_WITH="fetch").json()
        self.assertTrue(first["ok"], first)
        for _ in range(2):
            r = self.client.post(first["add"], {"forms": [SimpleUploadedFile(f"{i}.jpg", jpeg(), "image/jpeg")
                                                          for i in range(10)]}).json()
            self.assertTrue(r["ok"], r)
        last = self.client.post(first["add"], {"forms": [SimpleUploadedFile(f"{i}.jpg", jpeg(), "image/jpeg")
                                                         for i in range(7)]}).json()
        self.assertEqual(last["count"], 37)
        job = BatchJob.objects.get(school=self.school)
        self.assertEqual(len(job.rows), 37)
        with mock.patch.object(batch, "MAX_FORMS", 40):
            r = self.client.post(first["add"], {"forms": [SimpleUploadedFile(f"{i}.jpg", jpeg(), "image/jpeg")
                                                          for i in range(5)]}).json()
        self.assertFalse(r["ok"])
        self.assertIn("40", r["error"])

    def test_register_in_parts_never_twice(self):
        forms = [dict(FORM, first_name=f"Kid{i}", last_name="Part", guardian_phone=f"0803000{i:04d}")
                 for i in range(20)]
        job = self.read(forms)
        self.login(self.head.user)
        post = {"do": "save"}
        for i, row in enumerate(job.rows):
            post[f"r{i}_include"] = "1"
            for k, v in row.items():
                if isinstance(v, str):
                    post[f"r{i}_{k}"] = v
            post[f"r{i}_class"] = str(row.get("class_id") or "")
        res = self.client.post(reverse("ai:batch_review", args=[job.pk]), post,
                               HTTP_X_REQUESTED_WITH="fetch").json()
        self.assertEqual(res["todo"], 20, res)
        p1 = self.client.post(res["part"]).json()
        self.assertEqual(p1["remaining"], 5, p1)
        job.refresh_from_db()
        self.assertNotEqual(job.status, BatchJob.DONE)
        p2 = self.client.post(res["part"]).json()
        self.assertEqual(p2["remaining"], 0, p2)
        p3 = self.client.post(res["part"]).json()  # sent again by a flaky connection
        self.assertEqual(p3["remaining"], 0)
        self.assertEqual(Student.objects.filter(school=self.school, last_name="Part").count(), 20)
        job.refresh_from_db()
        self.assertEqual(job.status, BatchJob.DONE)
        self.assertEqual(len(job.results["registered"]), 20)
        page = self.client.get(reverse("ai:batch_review", args=[job.pk]))
        self.assertContains(page, "Invite their parents")

    def test_not_a_form_is_left_out_and_filter_shows(self):
        forms = [dict(FORM, first_name=f"Kid{i}", last_name="Many") for i in range(16)] + \
                [dict(FORM, first_name="", last_name="", is_form=False)]
        job = self.read(forms)
        self.assertFalse(job.rows[-1]["include"])
        self.assertIn("doesn't look like an admission form", job.rows[-1]["warnings"][0])
        self.login(self.head.user)
        self.assertContains(self.client.get(reverse("ai:batch_review", args=[job.pk])), "Only forms that need a look")
