"""Resolves the active school for each request.

The active school id lives only in the server-side session, and membership is
re-checked against the database on every request. A client cannot pick a school
by sending an id in a URL, form or header.
"""
from apps.accounts.models import Membership

SESSION_KEY = "active_school_id"


def set_active_school(request, school):
    request.session[SESSION_KEY] = school.pk


def clear_active_school(request):
    request.session.pop(SESSION_KEY, None)


class TenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.school = None
        request.membership = None
        request.school_suspended = False
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            memberships = (
                Membership.objects.select_related("school", "role")
                .filter(user=user, status=Membership.ACTIVE)
            )
            school_id = request.session.get(SESSION_KEY)
            membership = None
            if school_id:
                membership = memberships.filter(school_id=school_id).first()
            if membership is None:
                membership = memberships.order_by("created_at").first()
                if membership is not None:
                    request.session[SESSION_KEY] = membership.school_id
                else:
                    request.session.pop(SESSION_KEY, None)
            if membership is not None:
                if membership.school.is_active:
                    request.school = membership.school
                    request.membership = membership
                else:
                    request.school_suspended = True
        return self.get_response(request)
