# tests/unit/test_schema_normalise.py
"""
The schema check compares a dump taken on the machine that runs it against a
checked-in dump taken elsewhere. pg_dump changed what it wraps a dump in
between versions, which made the comparison fail on the client version instead
of the schema. These pin both halves of the fix: client noise is ignored, and a
real schema difference still fails.
"""

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND / "scripts"))

from schema_normalise import normalise_dump, server_major  # noqa: E402

BODY = """--
-- PostgreSQL database dump
--

-- Dumped from database version 17.5
-- Dumped by pg_dump version 17.5

SET statement_timeout = 0;

CREATE TABLE public.widgets (
    id integer NOT NULL,
    name character varying(50)
);

CREATE INDEX ix_widgets_name ON public.widgets USING btree (name);

"""


def test_dumps_from_different_pg_dump_versions_compare_equal():
    old = BODY
    new = (
        "\\restrict AbC123xyz\n"
        + BODY.replace("version 17.5", "version 17.6", 1).replace(
            "version 17.5", "version 17.6", 1
        )
        + "\\unrestrict AbC123xyz\n\n"
    )
    assert new != old
    assert normalise_dump(new) == normalise_dump(old)


def test_a_real_schema_difference_still_fails():
    without_index = BODY.replace(
        "CREATE INDEX ix_widgets_name ON public.widgets USING btree (name);\n\n", ""
    )
    assert normalise_dump(without_index) != normalise_dump(BODY)


def test_client_version_noise_is_ignored_but_the_body_is_not():
    older_client = (
        "--\n-- PostgreSQL database dump\n--\n\n"
        "-- Dumped from database version 16.4\n"
        "-- Dumped by pg_dump version 16.4\n\n"
        "SET statement_timeout = 0;\n"
        "SET client_encoding = 'UTF8';\n"
        "SELECT pg_catalog.set_config('search_path', '', false);\n\n"
        "CREATE TABLE public.widgets (\n    id integer NOT NULL\n);\n"
    )
    newer_client = (
        "--\n-- PostgreSQL database dump\n--\n\n"
        "-- Dumped from database version 16.4\n"
        "-- Dumped by pg_dump version 17.2\n\n"
        "SET statement_timeout = 0;\n"
        "SET transaction_timeout = 0;\n"
        "SET client_encoding = 'UTF8';\n"
        "SELECT pg_catalog.set_config('search_path', '', false);\n\n"
        "CREATE TABLE public.widgets (\n    id integer NOT NULL\n);\n"
    )
    assert older_client != newer_client
    assert normalise_dump(older_client) == normalise_dump(newer_client)


def test_a_changed_column_still_fails():
    changed = BODY.replace("name character varying(50)", "name character varying(80)")
    assert normalise_dump(changed) != normalise_dump(BODY)


def test_server_major_reads_the_header():
    assert server_major(BODY) == "17"
    assert server_major("no header here") is None
