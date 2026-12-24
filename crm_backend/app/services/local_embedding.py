# app/services/local_embedding.py
"""
Module: Local Embedder
Context: Pod C - AI Access.

A vector model that runs on the CPU, with no provider, no key and no download.

Why it exists: retrieval had one embedder, the hosted one. With no key every
search fell back to substring matching, so a deployment without a key had no
ranked search at all - the product looked broken in exactly the configuration
most self-hosted installs run in. A provider should be an upgrade, not a
requirement.

What it is: a hashed lexical vector. Each word becomes a feature, each word also
contributes its character trigrams, features are hashed into a fixed 1536
dimensions with a signed hash (so collisions cancel rather than add), weighted
by sublinear term frequency, and the vector is L2-normalised so cosine distance
means what it says.

What that buys: "invoices" finds "invoice", "pricing" finds "price", a typo
still lands near its word, and results are ranked across every channel in one
pass instead of substring-matched in three. What it does not buy: synonyms.
"Owed" does not find "unpaid" unless the words share a stem. That is the
provider's job, and it is why the provider stays the upgrade.

Determinism matters here: rows embedded today are compared with queries
embedded next year, so the hash is blake2b over the token, never Python's
``hash``, which changes between processes.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Dict, List

MODEL_NAME = "lyxa-local-hash-1536"
DIMS = 1536

WORD_WEIGHT = 1.0
TRIGRAM_WEIGHT = 0.35
MIN_TRIGRAM_WORD = 4

_WORD = re.compile(r"[a-z0-9]+")

# Words that carry no signal and would otherwise make every message look alike.
STOPWORDS = frozenset(
    """
    a an and are as at be been but by can could did do does for from had has have he her him his
    how i if in into is it its just me my no not of on or our she should so than that the their
    them then there these they this those to too us was we were what when where which who why
    will with would you your yours also about after before again very much more most some any
    """.split()
)


def _features(text: str) -> Dict[str, float]:
    """The weighted features of one text: words and the trigrams inside them."""
    counts: Dict[str, float] = {}
    for word in _WORD.findall((text or "").lower()):
        if len(word) < 2 or word in STOPWORDS:
            continue
        counts[f"w:{word}"] = counts.get(f"w:{word}", 0.0) + WORD_WEIGHT
        if len(word) >= MIN_TRIGRAM_WORD:
            for index in range(len(word) - 2):
                gram = f"g:{word[index:index + 3]}"
                counts[gram] = counts.get(gram, 0.0) + TRIGRAM_WEIGHT
    return counts


def _bucket(feature: str) -> tuple[int, float]:
    """A stable dimension and sign for a feature. Never Python's hash."""
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    return value % DIMS, (1.0 if (value >> 63) & 1 else -1.0)


def embed(text: str) -> List[float]:
    """
    One vector for one text, unit length.

    An empty or stopword-only text still gets a unit vector rather than zeros,
    because cosine distance against a zero vector is undefined and pgvector
    answers it with NaN, which sorts nowhere.
    """
    vector = [0.0] * DIMS
    counts = _features(text)

    if not counts:
        index, sign = _bucket("empty")
        vector[index] = sign
        return vector

    for feature, count in counts.items():
        index, sign = _bucket(feature)
        # Sublinear term frequency: the tenth mention says much less than the first.
        vector[index] += sign * (1.0 + math.log(count))

    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:  # pragma: no cover - only if every feature cancelled exactly
        index, sign = _bucket("empty")
        vector[index] = sign
        return vector
    return [value / norm for value in vector]


def embed_many(texts: List[str]) -> List[List[float]]:
    """One vector per text, in the order the texts were given."""
    return [embed(text) for text in texts]


def cosine(left: List[float], right: List[float]) -> float:
    """Cosine similarity, for tests and for anything comparing in memory."""
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)
