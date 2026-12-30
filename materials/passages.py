"""Split text into short passages and find the closest ones. No Django dependency."""

import re

import numpy as np

from screening.features import split_sentences

# The model was trained on passages of up to 128 tokens, including two it adds itself.
MAX_TOKENS = 126
MIN_WORDS = 8  # Headings and fragments resemble almost anything on the same topic.
SHOWN = 5


def split_long(sentence, count_tokens, limit):
    """Cut a sentence that is too long for one passage. Unreadably long 'words' are dropped."""
    parts, size = [[]], 0
    for word in sentence.split():
        tokens = count_tokens(word)
        if tokens > limit:
            continue
        if size + tokens > limit:
            parts.append([])
            size = 0
        parts[-1].append(word)
        size += tokens
    return [" ".join(part) for part in parts if part]


def split_passages(text, count_tokens, limit=MAX_TOKENS):
    """Whole sentences, packed together up to the limit. Paragraphs end a passage early."""
    passages, current, size = [], [], 0

    def finish():
        nonlocal current, size
        passage = "".join(current).strip()
        if len(passage.split()) >= MIN_WORDS:
            passages.append(passage)
        current, size = [], 0

    for block in re.split(r"\n\s*\n", text):
        gap = "\n"  # Keeps headings and bullet points on lines of their own.
        for sentence in split_sentences(" ".join(block.split())):
            pieces = [sentence]
            if count_tokens(sentence) > limit:
                pieces = split_long(sentence, count_tokens, limit)
            for piece in pieces:
                tokens = count_tokens(piece)
                if size + tokens > limit:
                    finish()
                current.append(gap + piece)
                gap = " "
                size += tokens
        if size > limit / 2:  # Short blocks, such as bullet points, share a passage.
            finish()
    finish()
    return passages


def closest(own, others, shown=SHOWN):
    """The best match for each of our passages, then the strongest of those.

    Both are arrays with one row of length 1 per passage, so the product is the cosine.
    Returns (own index, other index, similarity), highest first.
    """
    if not len(own) or not len(others):
        return []
    similarity = np.clip(own @ others.T, -1, 1)
    best = similarity.argmax(axis=1)
    values = similarity[np.arange(len(own)), best]
    order = np.argsort(-values, kind="stable")[:shown]
    return [(int(i), int(best[i]), float(values[i])) for i in order]
