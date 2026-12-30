"""Train the text model on development samples only."""

import math
from statistics import fmean

import numpy as np
import sklearn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from screening import features as feature_module

from .dataset import DatasetError, group_samples, measure

ALPHAS = (0.1, 1.0, 10.0, 100.0)  # Higher means more regularisation.
FOLDS = 5


def pipeline(alpha):
    return make_pipeline(
        StandardScaler(),
        LogisticRegression(alpha=alpha, class_weight="balanced", max_iter=5000),
    )


def choose_threshold(human_scores, max_false_positive_rate):
    """The lowest threshold that flags no more than the allowed share of human samples."""
    ordered = sorted(human_scores, reverse=True)
    allowed = math.floor(max_false_positive_rate * len(ordered) + 1e-9)
    if allowed >= len(ordered):
        return 0.0
    return math.nextafter(ordered[allowed], math.inf)


def cross_validated_scores(alpha, x, y, groups, seed):
    folds = StratifiedGroupKFold(n_splits=FOLDS, shuffle=True, random_state=seed)
    predicted = cross_val_predict(
        pipeline(alpha), x, y, groups=groups, cv=folds, method="predict_proba"
    )
    return 100 * predicted[:, 1]


def fit_part(keys, alpha, x, y, scores, max_false_positive_rate):
    """Fit on all development samples. The threshold comes from the cross-validated scores."""
    model = pipeline(alpha).fit(x, y)
    scaler, regression = model[0], model[1]
    return {
        "weights": {
            key: {
                "coefficient": float(regression.coef_[0][i]),
                "mean": float(scaler.mean_[i]),
                "scale": float(scaler.scale_[i]),
            }
            for i, key in enumerate(keys)
        },
        "intercept": float(regression.intercept_[0]),
        "threshold": choose_threshold(scores[~y].tolist(), max_false_positive_rate),
    }


def dataset_warnings(usable):
    """Ways in which the two labels differ that a model could learn instead of style."""
    human = [item for item in usable if not item[0].is_ai]
    ai = [item for item in usable if item[0].is_ai]
    warnings = []
    for name, items in (("human", human), ("AI", ai)):
        if len(items) < 300:
            warnings.append(f"Only {len(items)} usable {name} development samples")
    lengths = [fmean(item[2] for item in items) for items in (human, ai)]
    if max(lengths) > 1.25 * min(lengths):
        warnings.append(
            f"Average length differs: {lengths[0]:.0f} words (human), {lengths[1]:.0f} (AI)"
        )
    topics = [{item[0].topic.lower() for item in items} for items in (human, ai)]
    shared = topics[0] & topics[1]
    outside = sum(item[0].topic.lower() not in shared for item in usable)
    if outside > 0.1 * len(usable):
        warnings.append(f"{outside} of {len(usable)} samples have a topic that only one label uses")
    return warnings


def train(samples, *, seed, max_false_positive_rate):
    """Returns (artifact, configuration). Refuses anything but public samples."""
    if any(sample.set != "public" for sample in samples):
        raise DatasetError("Training accepts public samples only")
    usable, left_out = measure(samples)
    y = np.array([sample.is_ai for sample, _, _ in usable], dtype=bool)
    groups = np.array(group_samples([sample for sample, _, _ in usable]))
    for label, name in ((False, "human"), (True, "AI")):
        if len(set(groups[y == label])) < FOLDS:
            raise DatasetError(f"Training needs at least {FOLDS} separate groups of {name} samples")

    keys = [feature.key for feature in feature_module.FEATURES]
    x = np.array([[values[key] for key in keys] for _, values, _ in usable])

    trials = {a: cross_validated_scores(a, x, y, groups, seed) for a in ALPHAS}
    aucs = {a: float(roc_auc_score(y, scores)) for a, scores in trials.items()}
    alpha = max(ALPHAS, key=lambda a: (round(aucs[a], 4), a))  # Ties: the simpler model.

    single = {i: cross_validated_scores(1.0, x[:, [i]], y, groups, seed) for i in range(len(keys))}
    best = max(single, key=lambda i: roc_auc_score(y, single[i]))

    human = x[~y]
    artifact = {
        "features_version": feature_module.VERSION,
        "model": fit_part(keys, alpha, x, y, trials[alpha], max_false_positive_rate),
        "baseline": fit_part(
            [keys[best]], 1.0, x[:, [best]], y, single[best], max_false_positive_rate
        ),
        "ranges": {
            key: [float(np.percentile(human[:, i], 5)), float(np.percentile(human[:, i], 95))]
            for i, key in enumerate(keys)
        },
    }
    datasets = sorted({sample.dataset for sample in samples})
    configuration = {
        "seed": seed,
        "max_false_positive_rate": max_false_positive_rate,
        "regularisation_alpha": alpha,
        "cross_validated_auc": aucs[alpha],
        "baseline_feature": keys[best],
        "development_human": int((~y).sum()),
        "development_ai": int(y.sum()),
        "development_left_out": len(left_out),
        "datasets": datasets,
        "synthetic": any(name.lower().startswith("synthetic") for name in datasets),
        "scikit_learn": sklearn.__version__,
        "warnings": dataset_warnings(usable),
    }
    return artifact, configuration
