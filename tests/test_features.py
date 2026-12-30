import pytest

from screening import features
from screening.features import Analysis, count_syllables, extract_features, mtld_one_way

# Eleven words in two sentences of 3 and 8 words, with 12 syllables.
SAMPLE = "The cat sat. The dog ran away, but came back; why?"


def test_hand_calculated_example():
    analysis = Analysis(SAMPLE)
    assert len(analysis.words) == 11 and len(analysis.sentences) == 2
    result = extract_features(analysis)
    # Mean 5.5, standard deviation 2.5.
    assert result["sentence_length_variation"] == pytest.approx(2.5 / 5.5)
    # 0.39 * 11/2 + 11.8 * 12/11 - 15.59
    assert result["reading_level"] == pytest.approx(-0.572273, abs=1e-6)
    assert result["commas_per_100_words"] == pytest.approx(100 / 11)
    assert result["semicolons_per_100_words"] == pytest.approx(100 / 11)
    assert result["question_marks_per_100_words"] == pytest.approx(100 / 11)
    assert result["colons_per_100_words"] == result["dashes_per_100_words"] == 0


def test_mtld_by_hand():
    # "a a" drops to 0.5 and completes a factor each time: 4 words / 2 factors.
    assert mtld_one_way(list("aaaa")) == 2
    # Ends at 4 types / 5 words = 0.8, a partial factor of 0.2 / 0.28.
    assert mtld_one_way(list("abcda")) == pytest.approx(7.0)
    # The two directions differ: "aabc" gives 1 factor then none (4.0);
    # "cbaa" ends at 0.75, a partial factor of 0.25 / 0.28 (4.48).
    result = extract_features(Analysis("a a b c"))["vocabulary_variety"]
    assert result == pytest.approx((4.0 + 4.48) / 2)


@pytest.mark.parametrize("text", ["", "   ", "123 456", "... !!!"])
def test_no_words_gives_no_values(text):
    assert set(extract_features(Analysis(text)).values()) == {None}


def test_values_that_mean_nothing_are_left_out():
    result = extract_features(Analysis("Every word differs here."))
    assert result["sentence_length_variation"] is None  # One sentence cannot vary.
    assert result["vocabulary_variety"] is None  # Nothing repeats, so there is no factor.
    assert result["reading_level"] is not None


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("Dr. Mwangi spoke. We listened.", 2),
        ("Rain helps crops, e.g. Maize and beans.", 1),
        ("As Kamau et al. Found in 2019, it works. Yes.", 2),
        ("J. K. Mutua wrote it.", 1),
        ("It cost 3.50 shillings. Cheap!", 2),
        ("So do I. They agreed.", 2),
        ('"Why now?" She left.', 2),
        ("First block\n\nSecond block", 2),
        ("One line\nstill the same sentence.", 1),
    ],
)
def test_sentence_splitting(text, count):
    assert len(Analysis(text).sentences) == count


@pytest.mark.parametrize(
    ("word", "count"),
    [("cat", 1), ("table", 2), ("make", 1), ("free", 1), ("university", 5), ("the", 1), ("hmm", 1)],
)
def test_syllables(word, count):
    assert count_syllables(word) == count


@pytest.mark.parametrize(
    ("mark", "text", "count"),
    [
        ("commas", "One, two, and 1,000 more", 2),
        ("commas", "In 2019, it rained", 1),
        ("colons", "Note: at 10:30 see https://example.org", 1),
        ("dashes", "It works — mostly – or so - they say -- today", 4),
        ("dashes", "well-known pages 10–20", 0),
    ],
)
def test_punctuation_inside_numbers_is_ignored(mark, text, count):
    assert len(features.PUNCTUATION[mark].findall(text)) == count


def test_every_feature_is_described():
    keys = [feature.key for feature in features.FEATURES]
    assert len(keys) == len(set(keys)) == 8
    assert all(feature.label and feature.explanation for feature in features.FEATURES)


def test_english_share():
    swahili = "Wanafunzi wengi wanasoma vitabu vyao kila siku katika maktaba ya chuo kikuu"
    assert Analysis(SAMPLE).english_share > 0.2
    assert Analysis(swahili).english_share < 0.1
