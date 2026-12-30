"""Writing-style features. Pure functions with no Django dependency.

Text is a list of blocks (paragraphs) separated by blank lines. To add a feature,
write a function that takes an Analysis and add it to FEATURES, then raise VERSION.
A feature returns None when the text is too short for it to mean anything.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from statistics import fmean, pstdev

# Raise this whenever a definition changes. Models only accept features of their own version.
VERSION = 1
MTLD_THRESHOLD = 0.72

WORD = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*")
SENTENCE_END = re.compile(r"[.!?…]+[\"”’)\]]*\s+(?=[\"“‘(\[]*[A-Z0-9])")
ABBREVIATIONS = {
    *("al", "cf", "dr", "e.g", "eq", "etc", "fig", "figs", "i.e", "mr", "mrs", "ms", "no"),
    *("nos", "p", "pp", "prof", "st", "vol", "vs"),
}
PUNCTUATION = {
    # Marks inside numbers, times and web addresses are not writing style.
    "commas": re.compile(r"(?<!\d),|,(?!\d)"),
    "semicolons": re.compile(r";"),
    "colons": re.compile(r":(?![\d/])"),
    "dashes": re.compile(r"—|(?<!\d)–|–(?!\d)|--+|(?<=\s)-(?=\s)"),
    "question_marks": re.compile(r"\?"),
}

# Common function words. They make up roughly half of ordinary English prose.
ENGLISH_WORDS = frozenset(
    "a about after all also an and any are as at be because been before being between both but by "
    "can could did do does each for from had has have he her his how i if in into is it its may "
    "more most must my no not of on one only or other our out over she should so some such than "
    "that the their them then there these they this those through to under up was we were what "
    "when where which while who will with would you your".split()
)


def split_sentences(block):
    sentences, start = [], 0
    for match in SENTENCE_END.finditer(block):
        before = block[start : match.start()].rsplit(None, 1)
        last = before[-1].lstrip('"“‘([').lower() if before else ""
        ended_with_dot = block[match.start()] == "."
        is_initial = len(last) == 1 and last.isalpha() and last != "i"
        if ended_with_dot and (last in ABBREVIATIONS or is_initial):
            continue
        sentences.append(block[start : match.end()].strip())
        start = match.end()
    sentences.append(block[start:].strip())
    return [sentence for sentence in sentences if WORD.search(sentence)]


def count_syllables(word):
    """Estimate syllables from vowel groups. Exact counts would need a dictionary."""
    word = re.sub(r"[^a-z]", "", word.lower())
    groups = len(re.findall(r"[aeiouy]+", word))
    silent_e = word.endswith("e") and not re.search(r"([^aeiouy]le|[aeiouy]e)$", word)
    if silent_e and groups > 1:
        groups -= 1
    return max(groups, 1)


class Analysis:
    """A text and the counts that several features share."""

    def __init__(self, text):
        self.text = text

    @cached_property
    def words(self):
        return WORD.findall(self.text)

    @cached_property
    def sentences(self):
        blocks = re.split(r"\n\s*\n", self.text)
        return [s for block in blocks for s in split_sentences(" ".join(block.split()))]

    @cached_property
    def english_share(self):
        if not self.words:
            return 0.0
        return sum(word.lower() in ENGLISH_WORDS for word in self.words) / len(self.words)


def sentence_length_variation(analysis):
    lengths = [len(WORD.findall(sentence)) for sentence in analysis.sentences]
    if len(lengths) < 2:
        return None
    return pstdev(lengths) / fmean(lengths)


def mtld_one_way(words, threshold=MTLD_THRESHOLD):
    factors, seen, count = 0.0, set(), 0
    for word in words:
        seen.add(word)
        count += 1
        if len(seen) / count < threshold:
            factors, seen, count = factors + 1, set(), 0
    if count:
        factors += (1 - len(seen) / count) / (1 - threshold)
    return len(words) / factors if factors else None


def vocabulary_variety(analysis):
    words = [word.lower() for word in analysis.words]
    scores = [mtld_one_way(words), mtld_one_way(words[::-1])]
    return None if None in scores else fmean(scores)


def reading_level(analysis):
    words, sentences = analysis.words, analysis.sentences
    if not words or not sentences:
        return None
    syllables = sum(count_syllables(word) for word in words)
    return 0.39 * len(words) / len(sentences) + 11.8 * syllables / len(words) - 15.59


def punctuation_rate(mark):
    def rate(analysis):
        if not analysis.words:
            return None
        return 100 * len(PUNCTUATION[mark].findall(analysis.text)) / len(analysis.words)

    return rate


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    explanation: str
    compute: Callable


FEATURES = [
    Feature(
        "sentence_length_variation",
        "Sentence-length variation",
        "How much sentence lengths differ, relative to the average sentence length.",
        sentence_length_variation,
    ),
    Feature(
        "vocabulary_variety",
        "Vocabulary variety (MTLD)",
        "How many words the text runs on average before its vocabulary starts to repeat.",
        vocabulary_variety,
    ),
    Feature(
        "reading_level",
        "Reading level (Flesch-Kincaid grade)",
        "Estimated school grade needed to read the text, from sentence and word length.",
        reading_level,
    ),
    *(
        Feature(
            f"{mark}_per_100_words",
            f"{mark.replace('_', ' ').capitalize()} per 100 words",
            f"How often {mark.replace('_', ' ')} appear.",
            punctuation_rate(mark),
        )
        for mark in PUNCTUATION
    ),
]


def extract_features(analysis):
    return {feature.key: feature.compute(analysis) for feature in FEATURES}
