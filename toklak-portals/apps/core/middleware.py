"""Security headers not covered by Django's SecurityMiddleware."""

# Inline handlers (onclick/onsubmit) and Alpine.js need 'unsafe-inline'/'unsafe-eval'
# for scripts; everything else is locked to this site. No third-party origins.
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'", "media-src 'self' blob: data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        return response


class LastSeenMiddleware:
    """Records when each signed-in user was last active, at most once a minute,
    for the owner's live-user counter."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            from django.core.cache import cache
            from django.utils import timezone
            key = f"seen:{user.pk}"
            if not cache.get(key):
                cache.set(key, 1, 60)
                from django.contrib.auth import get_user_model
                get_user_model().objects.filter(pk=user.pk).update(last_seen_at=timezone.now())
        return response


class UserLanguageMiddleware:
    """Shows the app in the language the signed-in person chose (Settings → Profile)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.utils import translation
        lang = getattr(request.user, "language", "") if getattr(request, "user", None) and \
            request.user.is_authenticated else ""
        if lang and lang != "en":
            translation.activate(lang)
            request.LANGUAGE_CODE = lang
        response = self.get_response(request)
        if lang and lang != "en":
            response.headers.setdefault("Content-Language", lang)
            translation.deactivate()
        return response
