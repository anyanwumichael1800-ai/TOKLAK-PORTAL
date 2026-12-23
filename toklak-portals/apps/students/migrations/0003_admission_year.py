from django.db import migrations, models


def copy_year(apps, schema_editor):
    Student = apps.get_model("students", "Student")
    for s in Student.objects.exclude(admission_date__isnull=True).only("pk", "admission_date").iterator():
        Student.objects.filter(pk=s.pk).update(admission_year=s.admission_date.year)


def copy_back(apps, schema_editor):
    import datetime
    Student = apps.get_model("students", "Student")
    for s in Student.objects.exclude(admission_year__isnull=True).only("pk", "admission_year").iterator():
        Student.objects.filter(pk=s.pk).update(admission_date=datetime.date(s.admission_year, 9, 1))


class Migration(migrations.Migration):
    dependencies = [("students", "0002_photos")]

    operations = [
        migrations.AddField(model_name="student", name="admission_year",
                            field=models.PositiveSmallIntegerField(blank=True, null=True,
                                                                   help_text="Year the student was admitted, e.g. 2024.")),
        migrations.RunPython(copy_year, copy_back),
        migrations.RemoveField(model_name="student", name="admission_date"),
    ]
