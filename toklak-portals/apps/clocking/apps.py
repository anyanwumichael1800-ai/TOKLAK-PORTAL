from django.apps import AppConfig


class ClockingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.clocking"
    verbose_name = "Gate clocking"

    def ready(self):
        from . import signals  # noqa: F401  (register-mismatch alerts, read-only on attendance)
