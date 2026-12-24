"""Lexical search and rank fusion. Pure functions with no model dependencies."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence

_STOPWORDS = frozenset(
    "a about an and any are as at be been but by can did do does for from had has have how i if in "
    "is it its me my of on or our say said she he so that the their them they this to was we were "
    "what when where which who why will with would you your".split()
)
_K1 = 1.2
_B = 0.75
_RRF_K = 60


def tokenize(text: str) -> list[str]:
    return [word for word in re.findall(r"\w+", text.lower()) if word not in _STOPWORDS]


def bm25_ranking(query: str, documents: Sequence[str]) -> list[int]:
    """Indexes of the documents that share a term with the query, best first."""
    counts = [Counter(tokenize(document)) for document in documents]
    lengths = [sum(count.values()) for count in counts]
    average = sum(lengths) / len(lengths) if lengths else 0.0
    if not average:
        return []

    scores: dict[int, float] = defaultdict(float)
    for term in set(tokenize(query)):
        matching = [index for index, count in enumerate(counts) if term in count]
        if not matching:
            continue
        idf = math.log(1 + (len(counts) - len(matching) + 0.5) / (len(matching) + 0.5))
        for index in matching:
            frequency = counts[index][term]
            norm = _K1 * (1 - _B + _B * lengths[index] / average)
            scores[index] += idf * frequency * (_K1 + 1) / (frequency + norm)
    return sorted(scores, key=lambda index: (-scores[index], index))


def reciprocal_rank_fusion(rankings: Sequence[Sequence[int]]) -> list[int]:
    """Merge rankings by position, so cosine and BM25 scores need no calibration."""
    scores: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, index in enumerate(ranking):
            scores[index] += 1 / (_RRF_K + rank + 1)
    return sorted(scores, key=lambda index: (-scores[index], index))
