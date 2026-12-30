from django.core.management.base import BaseCommand, CommandError

from screening import activation
from screening.models import ModelVersion


class Command(BaseCommand):
    help = "Use a trained model for new submissions."

    def add_arguments(self, parser):
        parser.add_argument("version")
        parser.add_argument(
            "--rescore-undecided",
            action="store_true",
            help="also score earlier submissions that have no decision yet",
        )

    def handle(self, *, version, rescore_undecided, **options):
        model = ModelVersion.objects.filter(type="text", version=version).first()
        if model is None:
            raise CommandError("There is no text model with that version.")
        if model.is_synthetic:
            raise CommandError("This model was trained on synthetic test data and cannot be used.")
        if not model.metrics:
            self.stdout.write("Warning: this model has not been evaluated. Reports will say so.")
        try:
            activation.activate(model)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"{version} is now active for new submissions.")
        if rescore_undecided:
            self.stdout.write(f"{activation.rescore_undecided()} undecided submissions scored.")
