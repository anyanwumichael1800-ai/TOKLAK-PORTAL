"""Who may see which child. Every parent/student-facing view must go through
these functions; never query students directly for a portal user.

A guardian sees a child only when ALL of these hold:
  * the guardian record belongs to this school and is linked to this login,
  * the school has VERIFIED the guardian,
  * the guardian↔child link is ACTIVE,
  * the link is NOT custody-restricted.
Per-aspect flags (results, fees, attendance) narrow it further.
"""
from apps.students.models import Student

from .models import Guardian, GuardianRelationship

ASPECTS = {"results": "can_view_results", "fees": "can_view_fees", "attendance": "can_view_attendance"}


def guardian_record(user, school):
    if school is None or not user.is_authenticated:
        return None
    return Guardian.objects.filter(school=school, user=user).first()


def visible_links(user, school):
    if school is None or not user.is_authenticated:
        return GuardianRelationship.objects.none()
    return (GuardianRelationship.objects
            .filter(school=school, guardian__user=user, guardian__school=school,
                    guardian__verification_status=Guardian.VERIFIED,
                    status=GuardianRelationship.ACTIVE, custody_restricted=False,
                    student__school=school)
            .select_related("student", "guardian"))


def visible_children(user, school):
    ids = visible_links(user, school).values_list("student_id", flat=True)
    return Student.objects.filter(school=school, pk__in=ids)


def link_for(user, school, student_id):
    """The guardian link that grants access to this child, or None."""
    return visible_links(user, school).filter(student_id=student_id).first()


def can_view(link, aspect):
    return link is not None and getattr(link, ASPECTS[aspect])


def own_student_record(user, school):
    if school is None or not user.is_authenticated:
        return None
    return Student.objects.filter(school=school, user=user).first()


# ------------------------------------------------------------ child switching

def _session_key(school):
    return f"active_child_{school.pk}"


def resolve_active_child(request):
    """Return (link, all_links) for the signed-in guardian. The chosen child id is
    stored in the session but re-validated against current access every time,
    so revoking a link or adding a custody restriction takes effect at once."""
    links = list(visible_links(request.user, request.school))
    if not links:
        request.session.pop(_session_key(request.school), None)
        return None, links
    wanted = request.session.get(_session_key(request.school))
    chosen = next((link for link in links if link.student_id == wanted), None) or links[0]
    request.session[_session_key(request.school)] = chosen.student_id
    return chosen, links


def set_active_child(request, student_id):
    link = link_for(request.user, request.school, student_id)
    if link is None:
        return None
    request.session[_session_key(request.school)] = link.student_id
    return link
