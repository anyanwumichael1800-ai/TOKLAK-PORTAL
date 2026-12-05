"""Seed the plans from the master spec (§9) and give every existing school a
trial, so upgrading never locks a school out. Prices and contents are edited
later in the Super Admin Console; AI credit allowances are starting values."""
import datetime

from django.db import migrations

STARTER = ["students", "academics", "teachers_staff", "attendance", "familylink", "events", "ai_workspace"]
PROFESSIONAL = STARTER + ["school_connect", "finance", "campus_store", "classroom_activity", "reports"]

PLANS = [
    # code, name, scope, monthly ₦, modules, AI credits/month, sort, description
    ("starter", "Starter", "school", 35_000, STARTER, 200, 1,
     "Core school management, students, admissions, classes, attendance, parent portal, limited AI"),
    ("professional", "Professional", "school", 75_000, PROFESSIONAL, 1_000, 2,
     "Starter + School Connect, Finance, Campus Store, Classroom Activities, expanded AI"),
    ("enterprise", "Enterprise", "school", 150_000, ["*"], 5_000, 3,
     "Everything, higher capacity, advanced administration, priority support"),
    ("free", "Free", "individual", 0, [], 10, 1, "Basic account, limited AI"),
    ("plus", "Plus", "individual", 2_500, [], 100, 2, "Expanded AI usage"),
    ("premium", "Premium", "individual", 5_000, [], 300, 3, "Higher AI allowance"),
    ("ultimate", "Ultimate", "individual", 8_000, [], 1_000, 4, "Highest individual AI allowance"),
]


def seed(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    School = apps.get_model("tenants", "School")
    Sub = apps.get_model("billing", "SchoolSubscription")
    for code, name, scope, naira, modules, credits, sort, desc in PLANS:
        Plan.objects.get_or_create(code=code, defaults={
            "name": name, "scope": scope, "price_monthly_kobo": naira * 100, "modules": modules,
            "ai_credits_monthly": credits, "sort": sort, "description": desc})
    top = Plan.objects.get(code="enterprise")
    end = datetime.date.today() + datetime.timedelta(days=30)
    for school in School.objects.all():
        Sub.objects.get_or_create(school=school, defaults={"plan": top, "status": "trial", "period_end": end})


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial"), ("tenants", "0003_school_attendance_edit_days")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
