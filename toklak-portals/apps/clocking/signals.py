"""Read-only link to the class register: when a student who came through the gate
today is marked ABSENT, the class teacher is told. The register's own behaviour is
untouched, and a failure here never stops a register from saving."""
import logging

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

log = logging.getLogger(__name__)


@receiver(post_save, sender="attendance.AttendanceRecord", dispatch_uid="clocking_register_mismatch")
def register_mismatch(sender, instance, **kwargs):
    if instance.status != "absent":
        return
    try:
        with transaction.atomic():  # a savepoint: a failure here can't spoil the register's transaction
            from .models import StudentGateLog
            glog = StudentGateLog.objects.filter(student_id=instance.student_id, date=instance.date).first()
            if glog is None:
                return
            from .services import alert_mismatch
            alert_mismatch(instance.student, instance.date, glog, "is marked absent in the class register")
    except Exception:  # noqa: BLE001 - never break the register
        log.exception("gate/register mismatch check failed")
