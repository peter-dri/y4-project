import math

import pytest

from research.evaluation import summarise, wilson
from research.training import choose_threshold
from research.usability import UsabilityError, analyse_usability, cronbach_alpha, sus_items
from screening.scoring import score

PART = {
    "weights": {
        "a": {"coefficient": 2.0, "mean": 10.0, "scale": 4.0},
        "b": {"coefficient": -1.0, "mean": 1.0, "scale": 0.5},
    },
    "intercept": 0.5,
    "threshold": 50.0,
}


def test_score_and_contributions_by_hand():
    value, parts = score(PART, {"a": 12.0, "b": 2.0})
    assert parts == {"a": 1.0, "b": -2.0}  # 2 * (12-10)/4 and -1 * (2-1)/0.5
    assert value == pytest.approx(100 / (1 + math.exp(0.5)))  # 0.5 + 1 - 2 = -0.5


def test_extreme_values_stay_between_0_and_100():
    assert score(PART, {"a": 1e9, "b": 0.0})[0] == 100
    assert 0 <= score(PART, {"a": -1e9, "b": 0.0})[0] < 1e-9


def test_wilson_matches_published_formula():
    none_of_20 = wilson(0, 20)
    assert none_of_20["low"] == 0 and none_of_20["high"] == pytest.approx(0.1611, abs=1e-4)
    one_of_33 = wilson(1, 33)
    assert one_of_33["low"] == pytest.approx(0.0054, abs=1e-4)
    assert one_of_33["high"] == pytest.approx(0.1532, abs=1e-4)
    assert wilson(0, 0) is None


def test_threshold_respects_the_false_positive_limit():
    scores = [float(n) for n in range(1, 101)]
    threshold = choose_threshold(scores, 0.05)
    assert sum(value >= threshold for value in scores) == 5
    assert sum(value >= choose_threshold(scores, 0) for value in scores) == 0
    assert sum(value >= choose_threshold([7.0] * 40, 0.05) for value in [7.0] * 40) == 0


def test_counts_and_rates_by_hand():
    part = {
        "weights": {"x": {"coefficient": 1.0, "mean": 0.0, "scale": 1.0}},
        "intercept": 0.0,
        "threshold": 50.0,
    }
    rows = [  # is AI, edited, feature: 0 and above is flagged
        (True, False, {"x": 2.0}),
        (True, False, {"x": 1.0}),
        (True, True, {"x": -1.0}),
        (False, False, {"x": -2.0}),
        (False, False, {"x": 0.5}),
    ]
    result = summarise(part, rows)
    assert (result["tp"], result["fn"], result["fp"], result["tn"]) == (2, 1, 1, 1)
    assert result["accuracy"]["rate"] == pytest.approx(3 / 5)
    assert result["false_positive_rate"]["rate"] == pytest.approx(1 / 2)
    assert result["false_negative_rate"]["rate"] == pytest.approx(1 / 3)
    assert result["false_negative_rate_unedited_ai"]["rate"] == 0
    assert result["false_negative_rate_edited_ai"]["rate"] == 1
    assert result["roc_auc"] == pytest.approx(5 / 6)  # 5 of the 6 AI-human pairs in order.
    assert summarise(part, rows[3:])["roc_auc"] is None  # Only human samples.


def test_sus_items():
    assert sum(sus_items([5, 1] * 5)) * 2.5 == 100
    assert sum(sus_items([1, 5] * 5)) * 2.5 == 0
    assert sum(sus_items([3] * 10)) * 2.5 == 50


def test_cronbach_alpha_by_hand():
    assert cronbach_alpha([[1, 1], [2, 2], [3, 3]]) == pytest.approx(1.0)
    # Item variances 1 and 1, totals 3, 3, 6 with variance 3: 2 * (1 - 2/3).
    assert cronbach_alpha([[1, 2], [2, 1], [3, 3]]) == pytest.approx(2 / 3)
    assert cronbach_alpha([[1, 2]]) is None and cronbach_alpha([[1, 2], [1, 2]]) is None


def test_usability_file(tmp_path):
    header = ",".join(["participant", *(f"sus_{n}" for n in range(1, 11)), "pu_1", "pu_2"])
    good = f"{header}\nP1,{','.join(['5', '1'] * 5)},4,5\nP2,{','.join(['3'] * 10)},2,3\n"
    path = tmp_path / "answers.csv"
    path.write_text(good)
    result = analyse_usability(path)
    assert result["participants"] == 2 and result["sus"]["mean"] == 75
    assert result["tam"]["Perceived usefulness"]["mean"] == 3.5
    path.write_text(good.replace(",4,5", ",6,"))
    with pytest.raises(UsabilityError, match="pu_1 must be .* from 1 to 5"):
        analyse_usability(path)
