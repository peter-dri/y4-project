"""Turn features into a risk score with a trained model. Pure functions, no Django.

The model is stored as plain numbers, so scoring needs no machine-learning library
and loading a model can never run code.
"""

import hashlib
import json
from math import exp


def linear_score(contributions, intercept):
    """Map the sum of contributions to 0-100. This is not a probability of AI use."""
    total = max(-700.0, min(700.0, intercept + sum(contributions.values())))
    return 100 / (1 + exp(-total))


def contributions(part, features):
    """Coefficient times standardised value, for each feature in this model part."""
    return {
        key: weight["coefficient"] * (features[key] - weight["mean"]) / weight["scale"]
        for key, weight in part["weights"].items()
    }


def score(part, features):
    parts = contributions(part, features)
    return linear_score(parts, part["intercept"]), parts


def is_flagged(part, value):
    return value >= part["threshold"]


def dump_artifact(artifact):
    text = json.dumps(artifact, sort_keys=True, indent=1)
    return text, hashlib.sha256(text.encode()).hexdigest()


TITLES = {
    "public": "Public held-out samples",
    "local": "Local samples (preliminary)",
    "extra": "Extra non-native English samples",
}


def show_rate(value):
    if value is None:
        return "no samples"
    return (
        f"{value['rate']:.1%} ({value['count']}/{value['total']}, "
        f"95% CI {value['low']:.1%} to {value['high']:.1%})"
    )
