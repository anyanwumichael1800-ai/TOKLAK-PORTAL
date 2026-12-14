"""{{ value|ampm }} → "7:42am" (school local time), the same style as the parents' messages."""
import datetime

from django import template

register = template.Library()


@register.filter
def ampm(value, empty="—"):
    if value in (None, ""):
        return empty
    if isinstance(value, (datetime.datetime, datetime.time)):
        from apps.clocking.services import clock
        return clock(value)
    return value
