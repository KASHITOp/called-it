"""The shared Postgres test support: raw-SQL table qualification never leaves a scratch schema.

No database is contacted: ``create_engine`` is lazy and these tests only read the engine's
dialect and execution options.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from tests.pg_support import ScratchSchemaError, qualified_table

PG_URL = "postgresql+psycopg://nobody@localhost:1/none"
SCRATCH = "calledit_test_0123456789ab"


def _pg_engine(schema: str | None) -> sa.Engine:
    engine = sa.create_engine(PG_URL, poolclass=sa.pool.NullPool)
    if schema is None:
        return engine
    return engine.execution_options(schema_translate_map={None: schema})


def test_sqlite_table_names_are_left_alone() -> None:
    assert qualified_table(sa.create_engine("sqlite://"), "predictions") == "predictions"


def test_postgres_table_is_qualified_with_the_scratch_schema() -> None:
    assert qualified_table(_pg_engine(SCRATCH), "predictions") == f"{SCRATCH}.predictions"


@pytest.mark.parametrize("schema", ["calledit", "calledit_rehearsal", "public", "calledit_ci"])
def test_postgres_engine_on_a_protected_schema_is_refused(schema: str) -> None:
    with pytest.raises(ScratchSchemaError):
        qualified_table(_pg_engine(schema), "predictions")


def test_postgres_engine_without_a_translate_map_is_refused() -> None:
    with pytest.raises(ScratchSchemaError):
        qualified_table(_pg_engine(None), "predictions")


@pytest.mark.parametrize("table", ["", "Predictions", "predictions; DROP", "a.b", "x y"])
def test_bad_table_names_are_refused(table: str) -> None:
    with pytest.raises(ValueError):
        qualified_table(_pg_engine(SCRATCH), table)
