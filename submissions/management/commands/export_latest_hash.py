from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from submissions.verification import export_latest


class Command(BaseCommand):
    help = "Copy the latest record hash to CHAIN_EXPORT_FILE, outside the database."

    def handle(self, **options):
        try:
            last = export_latest()
        except (OSError, ValueError) as exc:
            raise CommandError(f"Nothing was exported. {exc}") from exc
        if last is None:
            self.stdout.write("There are no records to export yet.")
        else:
            self.stdout.write(f"Record {last.sequence} is saved in {settings.CHAIN_EXPORT_FILE}")
