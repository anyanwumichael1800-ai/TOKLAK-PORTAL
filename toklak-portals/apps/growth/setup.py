"""The setup checklist a new school's leaders see on their dashboard until
everything important is in place (or they hide it)."""
from django.urls import reverse


def _steps(school):
    from apps.academics.models import AcademicYear, SchoolClass
    from apps.accounts.models import Membership
    from apps.familylink.models import Guardian
    from apps.finance.models import FeeItem
    from apps.students.models import Student
    members = Membership.objects.filter(school=school, status=Membership.ACTIVE)
    return [
        ("logo", "Upload your school logo", bool(school.logo_id), reverse("accounts:school_profile")),
        ("year", "Set the school year and current term",
         AcademicYear.objects.filter(school=school, is_current=True).exists(), reverse("academics:home")),
        ("classes", "Create your classes", SchoolClass.objects.filter(school=school).exists(),
         reverse("academics:class_create")),
        ("students", "Add your students", Student.objects.filter(school=school).exists(), reverse("students:create")),
        ("teachers", "Bring in your teachers (share the teacher code)",
         members.filter(role__key="teacher").exists(), reverse("accounts:join_codes")),
        ("parents", "Invite parents to FamilyLink",
         members.filter(role__key="parent").exists() or Guardian.objects.filter(school=school, user__isnull=False).exists(),
         reverse("familylink:home")),
        ("fees", "Set your school fees", FeeItem.objects.filter(school=school).exists(), reverse("finance:fees")),
    ]


def checklist(request):
    """Returns None when the checklist shouldn't show, else a dict for the template."""
    school = getattr(request, "school", None)
    m = getattr(request, "membership", None)
    if school is None or m is None or school.is_demo or school.setup_dismissed_at:
        return None
    if not (m.is_head or m.has_perm("school.settings")):
        return None
    steps = [{"key": k, "label": label, "done": done, "url": url} for k, label, done, url in _steps(school)]
    done = sum(s["done"] for s in steps)
    if done == len(steps):
        return None
    return {"steps": steps, "done": done, "total": len(steps), "percent": round(100 * done / len(steps))}


def progress(school):
    steps = _steps(school)
    return {"done": sum(1 for s in steps if s[2]), "total": len(steps)}
