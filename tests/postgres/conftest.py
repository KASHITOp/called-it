"""Postgres test fixtures for ``tests/postgres``: shared scratch-schema support, re-exported.

The guard, the guarded factory and the session self-test live in shared code now
(``tests/pg_support.py`` and ``tests/conftest.py``) so that the backend-parametrised
``migrated_db`` fixture in the root conftest uses exactly the same guard. This file keeps the
names importable from here (``from tests.postgres.conftest import ScratchDb, ScratchFactory``)
and the two scratch fixtures only this directory uses:

- ``pg_scratch``: one migrated scratch schema for the whole session.
- ``fresh_scratch``: a private migrated scratch schema per test, dropped afterwards.

``pg_scratch_factory`` and the session self-test come from the root conftest.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.pg_support import (
    REFUSED_NAMES,
    REQUIRE_PG_VAR,
    SCRATCH_RE,
    URL_VAR,
    ScratchDb,
    ScratchFactory,
    ScratchSchemaError,
    assert_scratch_schema,
    get_test_database_url,
    qualified_table,
    require_pg,
)

__all__ = [
    "REFUSED_NAMES",
    "REQUIRE_PG_VAR",
    "SCRATCH_RE",
    "URL_VAR",
    "ScratchDb",
    "ScratchFactory",
    "ScratchSchemaError",
    "assert_scratch_schema",
    "fresh_scratch",
    "get_test_database_url",
    "pg_scratch",
    "qualified_table",
    "require_pg",
]


@pytest.fixture(scope="session")
def pg_scratch(pg_scratch_factory: ScratchFactory) -> ScratchDb:
    """One migrated scratch schema shared by the whole session (dropped at the end)."""
    return pg_scratch_factory.create()


@pytest.fixture
def fresh_scratch(pg_scratch_factory: ScratchFactory) -> Iterator[ScratchDb]:
    """A private migrated scratch schema for one test (an empty chain), dropped afterwards."""
    scratch = pg_scratch_factory.create()
    try:
        yield scratch
    finally:
        pg_scratch_factory.drop(scratch)
