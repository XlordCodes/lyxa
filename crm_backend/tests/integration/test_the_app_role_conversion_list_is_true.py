# tests/integration/test_the_app_role_conversion_list_is_true.py
"""
The conversion list has to be true, or the next run starts from a memory.

Most of the suite runs the app on the owner connection, where row level security
is bypassed. A file only tests the policy once it serves the API over the
product's role and reads its own workspace's data as a control. Which files have
done that is recorded in app_role_coverage.py, and these tests keep that record
equal to the code: a file that starts using the fixture without being listed
fails here, and a file listed that no longer uses it fails too.

Without this the list is a claim somebody wrote once - the same failure as a gap
list that says a route does not exist because nobody looked again.
"""

import re
from pathlib import Path

from tests.integration import app_role_coverage as coverage

HERE = Path(__file__).resolve().parent
FIXTURE = "app_role_client"

#: Either route into the product's role: the fixture, or the sessionmaker for a
#: file that reads a repository directly and has no request to serve. Both mean
#: the file runs under the policy. The pattern wants a call or a parameter, not
#: the word in a docstring - this file and the coverage module both mention the
#: fixture by name and neither of them uses it.
USES_IT = re.compile(r"[(,]\s*app_role_(?:client|sessionmaker)\b|app_role_sessionmaker\(\)")


def _files_using_the_fixture() -> set[str]:
    return {
        path.name
        for path in HERE.glob("test_*.py")
        if USES_IT.search(path.read_text(errors="ignore"))
    }


def test_every_file_that_uses_the_app_role_fixture_is_listed():
    used = _files_using_the_fixture()
    listed = set(coverage.CONVERTED)
    unlisted = sorted(used - listed)
    assert not unlisted, (
        "these files serve the API as the product's role but are not in "
        f"app_role_coverage.CONVERTED: {unlisted}. Add each with the control read "
        "that makes it count."
    )


def test_every_listed_file_still_uses_the_fixture():
    used = _files_using_the_fixture()
    listed = set(coverage.CONVERTED)
    stale = sorted(listed - used)
    assert not stale, (
        "these files are listed as converted but no longer use "
        f"{FIXTURE}: {stale}. Either they regressed to the owner connection or the "
        "list is out of date; both are worth seeing in a diff."
    )


def test_every_converted_file_names_its_control_read():
    missing = [
        name for name, control in coverage.CONVERTED.items() if len(control.split()) < 5
    ]
    assert not missing, (
        "a converted file with no described control is a file that looks "
        f"converted: {missing}"
    )


def test_the_not_converted_list_does_not_contain_a_converted_file():
    both = sorted(set(coverage.NOT_CONVERTED) & set(coverage.CONVERTED))
    assert not both, f"these files are listed as both converted and not: {both}"


def test_the_not_converted_list_names_files_that_exist():
    missing = [
        name for name in coverage.NOT_CONVERTED if not (HERE / name).exists()
    ]
    assert not missing, f"app_role_coverage.NOT_CONVERTED names files that do not exist: {missing}"


def test_a_file_is_in_at_most_one_bucket():
    """Converted, not converted, or service-level: never two of them."""
    buckets = {
        "CONVERTED": set(coverage.CONVERTED),
        "NOT_CONVERTED": set(coverage.NOT_CONVERTED),
        "SERVICE_LEVEL": set(coverage.SERVICE_LEVEL),
    }
    seen = {}
    for name, files in buckets.items():
        for file in files:
            seen.setdefault(file, []).append(name)
    doubled = {file: where for file, where in seen.items() if len(where) > 1}
    assert not doubled, f"these files are listed in more than one bucket: {doubled}"


def test_every_service_level_entry_says_why_it_cannot_be_converted():
    thin = [
        name
        for name, reason in coverage.SERVICE_LEVEL.items()
        if len(reason.split()) < 8
    ]
    assert not thin, (
        "a service-level entry with no real reason is a file quietly excused: "
        f"{thin}"
    )
