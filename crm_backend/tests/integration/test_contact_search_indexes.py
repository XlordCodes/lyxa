"""
Contact search reads an index instead of the whole workspace.

The search box matches a substring across name, email, phone and the company
inside custom_fields. A btree index cannot answer "contains", so before the
trigram indexes every keystroke read every contact in the workspace.

These tests are about the indexes being there and being the right kind. The
measurement lives in the migration: 50,000 contacts went from 89 ms to 0.13 ms
for a search that matches nothing, and the planner picks the index at that size.
"""

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.asyncio

EXPECTED = {
    "ix_contacts_name_trgm": "name",
    "ix_contacts_email_trgm": "email",
    "ix_contacts_phone_trgm": "phone",
    "ix_contacts_company_trgm": "(custom_fields ->> 'company'::text)",
}


async def test_the_trigram_extension_is_installed(db_session):
    installed = db_session.execute(
        text("SELECT count(*) FROM pg_extension WHERE extname = 'pg_trgm'")
    ).scalar()
    assert installed == 1, "pg_trgm is what makes the search indexes possible"


async def test_every_searchable_column_has_a_trigram_index(db_session):
    rows = db_session.execute(
        text(
            """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE tablename = 'contacts' AND indexname LIKE '%_trgm'
            """
        )
    ).all()
    found = {name: definition for name, definition in rows}

    for name in EXPECTED:
        assert name in found, f"{name} is missing; contact search will scan the table"
        definition = found[name]
        assert "USING gin" in definition, definition
        assert "gin_trgm_ops" in definition, definition


async def test_the_company_index_covers_the_json_expression(db_session):
    """
    The company index is an expression index. Without it the planner gives up on
    the whole OR and falls back to a sequential scan, so its shape matters more
    than the other three.
    """
    definition = db_session.execute(
        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_contacts_company_trgm'")
    ).scalar()
    assert definition is not None, "the company expression index is missing"
    assert "(custom_fields ->> 'company'::text)" in definition, definition
