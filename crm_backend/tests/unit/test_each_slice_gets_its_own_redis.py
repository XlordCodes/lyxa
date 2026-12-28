# tests/unit/test_each_slice_gets_its_own_redis.py
"""
A slice's Redis keys cannot collide with another slice's.

The class: **shared state keyed by something that is only unique inside one
database.** Every counter and rate limit in this product is keyed by workspace
id, and a workspace id is unique inside a Postgres database, not across them. The
gate gives each slice its own database, so workspace 1 exists in every slice -
and while the slices shared Redis db 0, so did workspace 1's send-quota counter.

That is a test that fails in a chunk which did nothing wrong, which is worse than
a test that fails: the next person spends the afternoon on the wrong file.

The guard reads the gate itself, because the gate is the thing that decides where
a slice's Redis keys live. A comment cannot enforce that, and this assertion is
the enforcement.
"""
import re
from pathlib import Path

GATE = Path(__file__).resolve().parents[2] / "ops" / "gate.sh"


def _slice_env() -> str:
    """The environment block the gate hands to one slice's pytest run."""
    source = GATE.read_text()
    start = source.index("TEST_DB_PER_RUN=0")
    return source[start : source.index("pytest", start)]


def test_a_slice_runs_against_its_own_redis_database():
    block = _slice_env()
    match = re.search(r"^\s*REDIS_DB=(\S+)", block, re.MULTILINE)
    assert match, (
        "the gate runs a slice without setting REDIS_DB, so every slice shares "
        "Redis db 0 and workspace ids collide across slices: " + block
    )
    # The value has to be the slice index, not a constant: a fixed number is the
    # same sharing under a different name.
    assert match.group(1) == "$i", f"REDIS_DB is set to {match.group(1)!r}, not the slice index"
