from django.core.management.base import BaseCommand, CommandError

from research.files import write_report
from research.usability import UsabilityError, analyse_usability, usability_markdown


class Command(BaseCommand):
    help = "Calculate SUS scores, TAM averages and Cronbach's alpha from a CSV."

    def add_arguments(self, parser):
        parser.add_argument("csv")
        parser.add_argument("--tam-max", type=int, default=5, choices=(5, 7))

    def handle(self, *, tam_max, **options):
        try:
            result = analyse_usability(options["csv"], tam_max)
        except UsabilityError as exc:
            raise CommandError(str(exc)) from exc
        text = usability_markdown(result)
        base = write_report("usability", result, text)
        self.stdout.write(text)
        self.stdout.write(f"Saved to {base}.json and .md")
