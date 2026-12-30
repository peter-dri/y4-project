from django.core.management.base import BaseCommand, CommandError

from submissions.verification import verify_chain


class Command(BaseCommand):
    help = "Recalculate every file and record hash and report any problem."

    def handle(self, **options):
        report = verify_chain()
        for warning in report.warnings:
            self.stdout.write(f"Warning: {warning}")
        for problem in report.problems:
            self.stdout.write(f"PROBLEM: {problem}")
        summary = f"{report.records} records checked, {report.purged} purged"
        if not report.ok:
            raise CommandError(f"{summary}, {len(report.problems)} problems found.")
        self.stdout.write(f"{summary}, no problems found.")
