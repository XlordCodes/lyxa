# tests/unit/test_a_segment_operator_is_offered_only_where_it_is_carried_out.py
"""
The class this covers: **an operator nothing offers, or an operator nothing carries out.**

``app/services/segments.py`` keeps one vocabulary of fields and operators in
``FIELDS``, and two functions that know operators by name: ``_rule_filter``,
which turns a rule into a clause, and ``describe_definition``, which turns it into
a sentence. Nothing links the three, so either function can name an operator the
vocabulary does not offer, or miss one it does.

The first is what was there: ``describe_definition`` had a branch for an ``is``
operator, and no field in ``FIELDS`` lists ``is``, and ``_rule_filter`` had no
clause for it. It was unreachable twice over, which is why no test ever touched
it - and why it was worth removing rather than leaving: a reader of the describer
concludes the operator is supported, adds it to a field's list, and ships a rule
that validates and then fails at resolve time.

The second direction is the one that bites later. A field added to ``FIELDS``
without its clause in ``_rule_filter`` validates happily and then raises when
somebody previews the segment. This test reads all three apart and requires them
to agree, so the missing clause fails here instead of on the screen.
"""

import ast
from pathlib import Path

from app.services import segments

SOURCE = ast.parse(Path(segments.__file__).read_text())


def operators_named_in(function_name: str, tree: ast.Module = SOURCE) -> set:
    """
    The string operators a function compares ``op`` against.

    Reads both spellings the two functions use: ``op == "contains"`` and
    ``op in ("before", "after")``.
    """
    found: set = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name != function_name:
            continue
        for inner in ast.walk(node):
            if not isinstance(inner, ast.Compare):
                continue
            if not (isinstance(inner.left, ast.Name) and inner.left.id == "op"):
                continue
            if len(inner.ops) != 1:
                continue
            right = inner.comparators[0]
            if isinstance(inner.ops[0], ast.Eq):
                if isinstance(right, ast.Constant) and isinstance(right.value, str):
                    found.add(right.value)
            elif isinstance(inner.ops[0], ast.In):
                if isinstance(right, (ast.Tuple, ast.List, ast.Set)):
                    for element in right.elts:
                        if isinstance(element, ast.Constant) and isinstance(element.value, str):
                            found.add(element.value)
    return found


def offered_operators() -> set:
    """Every operator some field in the vocabulary says a rule may use."""
    return {op for spec in segments.FIELDS.values() for op in spec["ops"]}


def test_the_describer_knows_only_the_operators_the_vocabulary_offers():
    """A wording for an operator nobody offers is a promise the screen cannot keep."""
    assert operators_named_in("describe_definition") == offered_operators()


def test_the_resolver_knows_only_the_operators_the_vocabulary_offers():
    """A clause for an operator nobody offers is code no rule can reach."""
    assert operators_named_in("_rule_filter") == offered_operators()


def test_every_offered_operator_can_be_checked_and_described():
    """
    Each operator a field lists has to survive the whole trip.

    Validated, turned into a clause, and turned into a sentence - in that order,
    which is the order the product does it in.
    """
    for name, spec in segments.FIELDS.items():
        for op in spec["ops"]:
            if op in ("is_empty", "exists"):
                value = None
            elif spec["type"] == "date":
                value = "2024-01-01"
            else:
                value = "x"
            rule = {"field": name, "op": op, "value": value}

            cleaned = segments.validate_definition({"match": "all", "rules": [rule]})

            assert segments._rule_filter(cleaned["rules"][0]) is not None, (name, op)
            assert segments.describe_definition(cleaned).strip(), (name, op)


def test_the_reader_sees_an_operator_outside_the_vocabulary():
    """The check is only worth having if it can see one."""
    invented = ast.parse(
        "def describe_definition(definition):\n"
        "    for rule in definition['rules']:\n"
        "        op = rule['op']\n"
        "        if op == 'is':\n"
        "            return 'yes or no'\n"
        "        if op in ('before', 'after'):\n"
        "            return 'when'\n"
    )
    assert operators_named_in("describe_definition", invented) == {"is", "before", "after"}
