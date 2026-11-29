"""Collector run log: insert-only ``collector_runs`` (DATA-04, D-12, D-13).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29

Hand-written, never batch mode (a SQLite batch rebuild silently drops triggers). Column types
are frozen here, not imported from the app.

One row per collector run: ``source``, ``subject``, ``status`` (``ok`` / ``failed`` /
``unavailable``), ``rows_written``, a fixed-vocabulary ``error`` code, the two instants, the
IST ``period_date`` of ``finished_at``, and the GitHub run id and code SHA when known. The
rules (a failed run writes no rows, an error is a code and never free text) are enforced by
``calledit_data.store.runs``; the DB makes the log tamper-proof.

SQLite triggers, each raising ``calledit: collector_runs is append-only (<op>)``:
``collector_runs_no_update``, ``collector_runs_no_delete`` and ``collector_runs_no_replace``
(BEFORE INSERT when a row with the same ``run_id`` exists, so ``INSERT OR REPLACE`` is refused
even with ``recursive_triggers=OFF``).

Postgres: the ``forbid_mutation()`` function from 0001 is reused. The table gets
``collector_runs_no_update_delete`` (row) and ``collector_runs_no_truncate`` (statement), both
``ENABLE ALWAYS``, then RLS with no policies and the guarded anon/authenticated ``REVOKE``
(D-16). The table lives in the private schema, never ``public``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from calledit_data.db.settings import validate_schema_identifier

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "collector_runs"


def _schema() -> str | None:
    if op.get_bind().dialect.name != "postgresql":
        return None
    schema = context.config.attributes.get("calledit_schema")
    if schema is None:
        raise RuntimeError("0003_collector_runs: no postgresql schema resolved")
    return validate_schema_identifier(schema)


def _create_table(is_pg: bool, schema: str | None) -> None:
    instant = sa.DateTime(timezone=True) if is_pg else sa.String(27)
    op.create_table(
        TABLE,
        sa.Column("run_id", sa.Integer, primary_key=True),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("subject", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("rows_written", sa.Integer, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("started_at", instant, nullable=False),
        sa.Column("finished_at", instant, nullable=False),
        sa.Column("period_date", sa.Date, nullable=False),
        sa.Column("github_run_id", sa.Text, nullable=True),
        sa.Column("code_git_sha", sa.Text, nullable=True),
        schema=schema,
    )
    op.create_index(
        "ix_collector_runs_source_subject_finished",
        TABLE,
        ["source", "subject", "finished_at"],
        schema=schema,
    )


def _sqlite_triggers() -> None:
    op.execute(
        "CREATE TRIGGER collector_runs_no_update BEFORE UPDATE ON collector_runs "
        "BEGIN SELECT RAISE(ABORT, 'calledit: collector_runs is append-only (update)'); END"
    )
    op.execute(
        "CREATE TRIGGER collector_runs_no_delete BEFORE DELETE ON collector_runs "
        "BEGIN SELECT RAISE(ABORT, 'calledit: collector_runs is append-only (delete)'); END"
    )
    op.execute(
        "CREATE TRIGGER collector_runs_no_replace BEFORE INSERT ON collector_runs "
        "WHEN EXISTS (SELECT 1 FROM collector_runs WHERE run_id = NEW.run_id) "
        "BEGIN SELECT RAISE(ABORT, 'calledit: collector_runs is append-only (replace)'); END"
    )


def _postgres_triggers(s: str) -> None:
    op.execute(
        f"CREATE TRIGGER collector_runs_no_update_delete BEFORE UPDATE OR DELETE "
        f"ON {s}.collector_runs FOR EACH ROW EXECUTE FUNCTION {s}.forbid_mutation()"
    )
    op.execute(
        f"CREATE TRIGGER collector_runs_no_truncate BEFORE TRUNCATE "
        f"ON {s}.collector_runs FOR EACH STATEMENT EXECUTE FUNCTION {s}.forbid_mutation()"
    )
    op.execute(
        f"ALTER TABLE {s}.collector_runs ENABLE ALWAYS TRIGGER collector_runs_no_update_delete"
    )
    op.execute(f"ALTER TABLE {s}.collector_runs ENABLE ALWAYS TRIGGER collector_runs_no_truncate")
    op.execute(f"ALTER TABLE {s}.collector_runs ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $do$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        f"REVOKE ALL ON TABLE {s}.collector_runs FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        f"REVOKE ALL ON TABLE {s}.collector_runs FROM authenticated; "
        "END IF; "
        "END $do$"
    )


def upgrade() -> None:
    is_pg = op.get_bind().dialect.name == "postgresql"
    schema = _schema()
    _create_table(is_pg, schema)
    if is_pg:
        assert schema is not None
        _postgres_triggers(schema)
    else:
        _sqlite_triggers()


def downgrade() -> None:
    raise RuntimeError("0003_collector_runs cannot be downgraded: the run log is append-only")
