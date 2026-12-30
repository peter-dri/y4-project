from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from research.dataset import DatasetError, fingerprint, read_manifest, take_side
from research.files import load_split
from screening.models import ModelVersion
from screening.scoring import dump_artifact


class Command(BaseCommand):
    help = "Train a text model on the development samples. It is saved but not activated."

    def add_arguments(self, parser):
        parser.add_argument("manifest")
        parser.add_argument("--max-fpr", type=float, default=0.05)
        parser.add_argument("--seed", type=int, default=2027)

    def handle(self, *, manifest, max_fpr, seed, **options):
        from research.training import train

        if not 0 <= max_fpr < 1:
            raise CommandError("--max-fpr must be at least 0 and below 1")
        split = load_split()
        try:
            samples = take_side(read_manifest(manifest), split, "development")
            artifact, configuration = train(samples, seed=seed, max_false_positive_rate=max_fpr)
        except DatasetError as exc:
            raise CommandError(str(exc)) from exc
        now = timezone.now()
        text, digest = dump_artifact(artifact)
        model = ModelVersion.objects.create(
            type=ModelVersion.Type.TEXT,
            version=f"text-{now:%Y%m%d-%H%M%S-%f}",
            trained_at=now,
            configuration={**configuration, "split": fingerprint(split)},
            artifact=text,
            artifact_sha256=digest,
        )
        for warning in configuration["warnings"]:
            self.stdout.write(f"Warning: {warning}")
        self.stdout.write(
            f"Trained {model.version} on {configuration['development_human']} human and "
            f"{configuration['development_ai']} AI samples "
            f"({configuration['development_left_out']} left out). "
            f"Cross-validated AUC {configuration['cross_validated_auc']:.3f}, "
            f"threshold {artifact['model']['threshold']:.1f}."
        )
