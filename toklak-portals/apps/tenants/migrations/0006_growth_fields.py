import django.db.models.deletion
from django.db import migrations, models

from apps.tenants import models as tenant_models


def fill_codes(apps, schema_editor):
    School = apps.get_model("tenants", "School")
    used = set()
    for s in School.objects.all():
        code = apps_tenants_new_code()
        while code in used:
            code = apps_tenants_new_code()
        used.add(code)
        School.objects.filter(pk=s.pk).update(referral_code=code)


def apps_tenants_new_code():
    return tenant_models.new_referral_code()


class Migration(migrations.Migration):
    dependencies = [("tenants", "0005_photos")]

    operations = [
        migrations.AddField("school", "is_demo", models.BooleanField(db_index=True, default=False)),
        migrations.AddField("school", "referral_code", models.CharField(max_length=12, null=True)),
        migrations.RunPython(fill_codes, migrations.RunPython.noop),
        migrations.AlterField("school", "referral_code", models.CharField(
            default=tenant_models.new_referral_code, max_length=12, unique=True)),
        migrations.AddField("school", "referred_by", models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
            related_name="referred_schools", to="tenants.school")),
        migrations.AddField("school", "setup_dismissed_at", models.DateTimeField(blank=True, null=True)),
    ]
