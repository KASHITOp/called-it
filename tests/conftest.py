"""Shared fixtures. Every test runs in its own temp cwd with a scrubbed environment, so a
developer's ``.env`` (which may hold the live Supabase URL) is never read by tests.

``migrated_db`` is the backend-parametrised store fixture (OPS-03): a DB-backed test that asks for
it runs once on a temp SQLite file and once, marked ``postgres``, on a guarded
``calledit_test_<hex>`` scratch schema of the database named by TEST_DATABASE_URL (the CI
postgres:17 service container, or a developer's scratch database). ``migrated_sqlite`` stays for
tests that inspect SQLite internals (``sqlite_master``, PRAGMA, trigger SQL).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from calledit_data.db.engine import make_engine
from calledit_data.db.settings import get_settings
from calledit_data.pit.reader import PointInTimeReader
from hypothesis import settings as hypothesis_settings

from tests.leakage.leaky_readers import LEAKY_READERS
from tests.pg_support import (
    REQUIRE_PG_VAR,
    URL_VAR,
    ScratchFactory,
    check_guard_refuses_protected_names,
    get_test_database_url,
    require_pg,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

_SCRUBBED_ENV = (
    "DATABASE_URL",
    "CALLEDIT_ENV",
    "CALLEDIT_DB_SCHEMA",
    "CALLEDIT_LEDGER_DIR",
    "CALLEDIT_PREREG_PATH",
    "CALLEDIT_UNIVERSE_PATH",
    "GITHUB_ACTIONS",
    "GITHUB_REF",
    "GITHUB_RUN_ID",
    "GITHUB_SHA",
)


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _SCRUBBED_ENV:
        monkeypatch.delenv(name, raising=False)
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)


# Hypothesis profiles. `ci` is derandomised so the meta-test's subprocess runs are reproducible;
# `dev` keeps hypothesis random so local runs keep exploring. `--hypothesis-profile` overrides.
hypothesis_settings.register_profile("dev", deadline=None, max_examples=60)
hypothesis_settings.register_profile("ci", derandomize=True, deadline=None, max_examples=60)
hypothesis_settings.load_profile("dev")

READER_CHOICES = ("correct", *LEAKY_READERS)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--reader",
        action="store",
        default="correct",
        choices=READER_CHOICES,
        help=(
            "Which PointInTimeReader the leakage suite exercises. 'correct' is the production "
            "reader; the leaky-* variants are deliberately wrong and must turn the suite red "
            "(tests/meta proves it)."
        ),
    )


@pytest.fixture(scope="session")
def reader_cls(request: pytest.FixtureRequest) -> type[PointInTimeReader]:
    """The reader class under test: production by default, a leaky subclass via --reader."""
    name = request.config.getoption("--reader")
    if name == "correct":
        return PointInTimeReader
    return LEAKY_READERS[name]


def alembic_config() -> Config:
    return Config(str(ALEMBIC_INI))


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture
def migrated_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sa.Engine]:
    """A temp SQLite file migrated to head; DATABASE_URL and CALLEDIT_ENV=test point at it."""
    monkeypatch.setenv("DATABASE_URL", sqlite_url(tmp_path / "ledger-test.db"))
    monkeypatch.setenv("CALLEDIT_ENV", "test")
    command.upgrade(alembic_config(), "head")
    engine = make_engine(get_settings())
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _scratch_guard_selftest() -> None:
    """Prove the guard refuses every protected name before anything can reach a database.

    Session-scoped and autouse, so it runs once at the start of every session, whichever tests
    are selected; ``pg_scratch_factory`` also requests it explicitly so the ordering never
    depends on autouse alone. A broken guard stops the whole session via ``pytest.exit``.
    """
    check_guard_refuses_protected_names()


@pytest.fixture(scope="session")
def pg_scratch_factory(_scratch_guard_selftest: None) -> Iterator[ScratchFactory]:
    """Guarded scratch-schema factory on TEST_DATABASE_URL; every schema it made is dropped.

    Without a URL the requesting test is skipped, unless CALLEDIT_REQUIRE_PG=1 (CI), where a
    missing URL is an error so a skipped Postgres variant can never produce a false green.
    """
    url = get_test_database_url()
    if url is None:
        if require_pg():
            pytest.fail(
                f"{REQUIRE_PG_VAR}=1 but {URL_VAR} is not set: refusing to skip", pytrace=False
            )
        pytest.skip("TEST_DATABASE_URL not set")
    factory = ScratchFactory(url=url)
    try:
        yield factory
    finally:
        factory.drop_all()


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def migrated_db(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sa.Engine]:
    """A migrated store on SQLite and on Postgres; the same test body runs on both.

    sqlite: the ``migrated_sqlite`` behaviour (temp file, DATABASE_URL and CALLEDIT_ENV=test).
    postgres: a fresh guarded ``calledit_test_<hex>`` schema, migrated to head, dropped in a
    ``finally``. DATABASE_URL, CALLEDIT_ENV=test and CALLEDIT_DB_SCHEMA are set through
    monkeypatch so a CLI invocation inside the test reaches the same schema. The yielded engine
    translates the table schema; raw SQL (``exec_driver_sql``, ``text``) does not pass
    through it, so spell table names with ``tests.pg_support.qualified_table(engine, name)``.
    """
    if request.param == "sqlite":
        monkeypatch.setenv("DATABASE_URL", sqlite_url(tmp_path / "ledger-test.db"))
        monkeypatch.setenv("CALLEDIT_ENV", "test")
        command.upgrade(alembic_config(), "head")
        engine = make_engine(get_settings())
        try:
            yield engine
        finally:
            engine.dispose()
        return
    factory: ScratchFactory = request.getfixturevalue("pg_scratch_factory")
    scratch = factory.create()
    try:
        monkeypatch.setenv("DATABASE_URL", scratch.settings.database_url.get_secret_value())
        monkeypatch.setenv("CALLEDIT_ENV", "test")
        monkeypatch.setenv("CALLEDIT_DB_SCHEMA", scratch.schema)
        yield scratch.engine
    finally:
        factory.drop(scratch)


@pytest.fixture
def db_backend(migrated_db: sa.Engine) -> str:
    """Which backend ``migrated_db`` is on: ``"sqlite"`` or ``"postgresql"``."""
    return migrated_db.dialect.name
