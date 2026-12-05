from django.core.management.base import BaseCommand

from apps.accounts.services import sync_permissions, sync_system_roles


class Command(BaseCommand):
    help = "Create or refresh permission codes from the navigation registry (safe to run on every deploy)."

    def handle(self, *args, **options):
        codes = sync_permissions()
        added = sync_system_roles()
        self.stdout.write(self.style.SUCCESS(
            f"{len(codes)} permission codes in sync; {added} new grant(s) added to system roles."))
