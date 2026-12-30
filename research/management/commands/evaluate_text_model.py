import logging

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from research.dataset import DatasetError, fingerprint, read_manifest, take_side
from research.files import load_split, write_report
from screening.models import ModelVersion, TestSetUse

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Evaluate a trained model on the held-out, local and extra test sets separately."

    def add_arguments(self, parser):
        parser.add_argument("version")
        parser.add_argument("manifest")

    def handle(self, *, version, manifest, **options):
        from research.evaluation import evaluate, markdown

        model = ModelVersion.objects.filter(type="text", version=version).first()
        if model is None:
            raise CommandError("There is no text model with that version.")
        split = load_split()
        if model.configuration["split"] != fingerprint(split):
            raise CommandError("This model was trained with a different split.")
        try:
            artifact = model.load()
            samples = read_manifest(manifest)
            sets = {"public": take_side(samples, split, "held_out")}
        except (DatasetError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        for name in ("local", "extra"):
            chosen = [sample for sample in samples if sample.set == name]
            if chosen:
                sets[name] = chosen

        notes, results = [], {}
        with transaction.atomic():
            for name, chosen in sets.items():
                mark = fingerprint(sorted(sample.sha256 for sample in chosen))
                uses = TestSetUse.objects.filter(fingerprint=mark).count()
                if uses:
                    note = (
                        f"The {name} test set had already been used {uses} time(s). "
                        "Repeated use makes results look better than they are."
                    )
                    logger.warning(note)
                    self.stdout.write(f"Warning: {note}")
                    notes.append(note)
                TestSetUse.objects.create(model_version=model, test_set=name, fingerprint=mark)
                results[name] = {**evaluate(artifact, chosen), "earlier_uses": uses}
            model.metrics = results
            model.save(update_fields=["metrics"])
        data = {"version": version, "synthetic": model.is_synthetic, "results": results}
        text = markdown(model, results, notes)
        base = write_report(f"evaluation-{version}", data, text)
        self.stdout.write(text)
        self.stdout.write(f"Saved to {base}.json and .md")
