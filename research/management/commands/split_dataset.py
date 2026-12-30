import json

from django.core.management.base import BaseCommand, CommandError

from research.dataset import DatasetError, read_manifest, split_public
from research.files import SPLIT, folder


class Command(BaseCommand):
    help = "Split the public samples into development and held-out sets, once."

    def add_arguments(self, parser):
        parser.add_argument("manifest")
        parser.add_argument("--seed", type=int, default=2027)
        parser.add_argument("--replace", action="store_true", help="discard the saved split")

    def handle(self, *, manifest, seed, replace, **options):
        path = folder() / SPLIT
        if path.exists() and not replace:
            raise CommandError(
                "A split is already saved. Splitting again after seeing results would make them "
                "unreliable. Use --replace only if no model has been evaluated yet."
            )
        try:
            split = split_public(read_manifest(manifest), seed)
        except DatasetError as exc:
            raise CommandError(str(exc)) from exc
        path.write_text(json.dumps(split, indent=1), encoding="utf-8")
        total = len(split["samples"])
        for side, counts in split["counts"].items():
            share = sum(counts.values()) / total
            self.stdout.write(f"{side}: {counts['human']} human, {counts['ai']} AI ({share:.1%})")
        self.stdout.write(f"{split['groups']} separate groups. Saved to {path}")
