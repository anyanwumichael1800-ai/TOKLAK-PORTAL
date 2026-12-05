"""{% avatar user %}, {% student_avatar student %}, {% school_logo school %}:
the picture if there is one, otherwise initials in a circle."""
from django import template
from django.urls import reverse
from django.utils.html import format_html

register = template.Library()


def _initials(*names):
    parts = [p for n in names for p in (n or "").split() if p[:1].isalpha()]
    return ((parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")) if parts else "?").upper()


def _render(url, alt, initials, size, cls):
    if url:
        return format_html('<img class="avatar {}" src="{}" alt="{}" width="{}" height="{}" loading="lazy" '
                           'style="width:{}px;height:{}px">', cls, url, alt, size, size, size, size)
    return format_html('<span class="avatar {}" role="img" aria-label="{}" style="width:{}px;height:{}px;'
                       'font-size:{}px">{}</span>', cls, alt, size, size, max(11, size // 3), initials)


@register.simple_tag
def avatar(user, size=36):
    if user is None:
        return ""
    url = reverse("user_photo", args=[user.pk, str(user.photo_id)[:8]]) if user.photo_id else ""
    return _render(url, user.full_name or user.email, _initials(user.full_name or user.email), size, "")


@register.simple_tag
def student_avatar(student, size=36):
    url = reverse("student_photo", args=[student.pk, str(student.photo_id)[:8]]) if student.photo_id else ""
    return _render(url, student.full_name, _initials(student.first_name, student.last_name), size, "")


@register.simple_tag
def school_logo(school, size=38):
    url = reverse("school_logo", args=[school.pk, str(school.logo_id)[:8]]) if school.logo_id else ""
    return _render(url, school.name, _initials(school.name), size, "avatar-square")
