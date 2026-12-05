"""Shared audit-logging service. Every module records important actions here."""
from .models import AuditLog

# Keys that must never be written into audit metadata.
_SECRET_HINTS = ("password", "secret", "token", "key", "code")


def _client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def _clean(metadata):
    return {
        k: ("[redacted]" if any(h in k.lower() for h in _SECRET_HINTS) else v)
        for k, v in (metadata or {}).items()
    }


def record(action, *, request=None, actor=None, school=None, target=None, summary="", metadata=None):
    """Write one audit entry.

    actor/school default to the request's user and verified school.
    """
    if request is not None:
        if actor is None and getattr(request, "user", None) is not None and request.user.is_authenticated:
            actor = request.user
        if school is None:
            school = getattr(request, "school", None)
    return AuditLog.objects.create(
        school=school,
        actor=actor,
        actor_email=getattr(actor, "email", "") or "",
        action=action,
        target_type=target.__class__.__name__ if target is not None else "",
        target_id=str(getattr(target, "pk", "") or ""),
        summary=summary[:255],
        metadata=_clean(metadata),
        ip_address=_client_ip(request),
    )
