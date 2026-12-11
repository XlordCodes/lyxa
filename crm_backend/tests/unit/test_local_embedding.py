# tests/unit/test_local_embedding.py
"""
The local embedder: no provider, no key, no download.

What matters here is that it behaves like an embedding model and not like a bag
of bytes: unit length, stable across processes, and closer for words that share
a stem than for words that do not.
"""

import math

from app.services import local_embedding as local


def test_the_vector_has_the_table_s_dimensions():
    assert len(local.embed("the invoice was corrected")) == local.DIMS


def test_the_vector_is_unit_length():
    norm = math.sqrt(sum(value * value for value in local.embed("a message about the price")))
    assert abs(norm - 1.0) < 1e-9


def test_the_same_text_embeds_the_same_way_twice():
    assert local.embed("Priya asked about the blue fabric") == local.embed("Priya asked about the blue fabric")


def test_case_and_punctuation_do_not_change_the_vector():
    assert local.embed("Invoice 42 overdue!") == local.embed("invoice 42 overdue")


def test_an_empty_text_still_gets_a_unit_vector():
    # A zero vector has no cosine distance, and pgvector answers that with NaN.
    vector = local.embed("")
    assert abs(math.sqrt(sum(value * value for value in vector)) - 1.0) < 1e-9


def test_a_word_is_closer_to_its_own_plural_than_to_another_word():
    query = local.embed("invoice")
    plural = local.cosine(query, local.embed("invoices overdue"))
    unrelated = local.cosine(query, local.embed("blue fabric in stock"))
    assert plural > unrelated


def test_a_typo_lands_near_the_word_it_misspells():
    query = local.embed("invoice")
    typo = local.cosine(query, local.embed("invoce"))
    unrelated = local.cosine(query, local.embed("calendar meeting"))
    assert typo > unrelated


def test_stopwords_alone_carry_no_signal():
    # Two texts made only of stopwords are both the empty-text vector.
    assert local.embed("the and of") == local.embed("")


def test_it_does_not_pretend_to_know_synonyms():
    """
    Documented limitation, pinned so nobody assumes otherwise: "owed" and
    "unpaid" share no characters, so only a provider model relates them.
    """
    owed = local.cosine(local.embed("owed"), local.embed("unpaid"))
    same = local.cosine(local.embed("owed"), local.embed("owed"))
    assert owed < same


def test_many_texts_keep_their_order():
    vectors = local.embed_many(["one", "two"])
    assert vectors[0] == local.embed("one")
    assert vectors[1] == local.embed("two")
