from django.core.management.base import BaseCommand

from apps.core.scheduled import run_all


class Command(BaseCommand):
    help = "Run scheduled jobs (event reminders, scheduled reports). Safe to run every hour."

    def handle(self, *args, **opts):
        self.stdout.write(str(run_all()))
