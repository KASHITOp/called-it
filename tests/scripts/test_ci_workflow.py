"""Structural guards on the CI workflow (OPS-03, D-18; T-02-50, T-02-51, T-02-52), without YAML.

ci-postgres.yml has four jobs: ``sqlite`` (ruff, the unfiltered suite, the web tests),
``postgres`` (the same unfiltered suite against its own postgres:17 service container, with
CALLEDIT_REQUIRE_PG so a Postgres variant can never silently skip), ``ledger-verify`` (the
stdlib-only verifier, no install) and ``ots-smoke``. These checks pin the properties that make
the green meaningful; they read the file as text, like the other workflow tests.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci-postgres.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
JOB_NAMES = ("sqlite", "postgres", "ledger-verify", "ots-smoke")


def _jobs() -> dict[str, str]:
    body = TEXT.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([a-z][a-z-]*):\n", body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


JOBS = _jobs()


def _code(job: str) -> str:
    """The job text without comment lines, so a comment cannot satisfy or trip a check."""
    lines = JOBS[job].splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


def _commands(job: str) -> list[str]:
    """Every shell command of a job: single-line ``run:`` values and folded or literal blocks."""
    commands = []
    for match in re.finditer(
        r"(?m)^        run: (?:[>|][-+]?\n((?:          .*\n?)+)|(.+))$", JOBS[job]
    ):
        block, line = match.groups()
        text = block if block is not None else line
        commands.append(" ".join(text.split()))
    for match in re.finditer(r"(?m)^      - run: (.+)$", JOBS[job]):
        commands.append(" ".join(match.group(1).split()))
    return commands


def test_the_four_jobs_exist_and_only_those() -> None:
    assert tuple(JOBS) == JOB_NAMES


def test_triggers_and_permissions() -> None:
    assert re.search(r"(?m)^permissions:\n  contents: read\n(?=\S|\n)", TEXT)
    assert "contents: write" not in TEXT
    assert re.search(r"(?m)^on:\n  push:\n    branches: \[main\]\n  pull_request:\n", TEXT)
    assert re.search(r"(?m)^  workflow_dispatch:$", TEXT)


def test_no_repository_secret_is_referenced_anywhere() -> None:
    # T-02-50: the Postgres job talks only to its own service container, never to Supabase.
    assert "secrets." not in TEXT
    assert "DATABASE_URL: ${{" not in TEXT
    assert "${{ secrets" not in TEXT


def test_every_checkout_does_not_persist_credentials() -> None:
    for name, body in JOBS.items():
        checkouts = re.findall(
            r"(?m)^      - uses: actions/checkout@\S+.*\n((?:        .*\n)*)", body
        )
        assert checkouts, name
        for options in checkouts:
            assert re.search(r"(?m)^          persist-credentials: false$", options), name


def test_every_action_is_pinned_to_a_full_commit_sha() -> None:
    refs = re.findall(r"uses: (\S+)", TEXT)
    assert refs
    for ref in refs:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref), ref


def test_postgres_job_runs_the_unfiltered_suite_on_its_own_service() -> None:
    body = JOBS["postgres"]
    assert re.search(r"(?m)^      postgres:\n        image: postgres:17$", body)
    assert re.search(
        r"(?m)^      TEST_DATABASE_URL: postgresql\+psycopg://postgres@localhost:5432/postgres$",
        body,
    )
    assert re.search(r'(?m)^      CALLEDIT_REQUIRE_PG: "1"$', body)
    pytest_commands = [c for c in _commands("postgres") if "pytest" in c]
    assert pytest_commands == ["uv run pytest -q -rs"]
    command = pytest_commands[0]
    assert " -m" not in command and "-k" not in command.split() and "tests/" not in command
    assert "--deselect" not in command and "--ignore" not in command


def test_postgres_job_never_names_a_protected_schema_for_the_suite() -> None:
    # The suite creates calledit_test_<hex> itself. The only fixed schema in this job is the
    # FOUND-04 migrate-and-check step, which uses calledit_ci on the job's own container.
    schemas = set(re.findall(r"CALLEDIT_DB_SCHEMA: (\S+)", JOBS["postgres"]))
    assert schemas <= {"calledit_ci"}
    for protected in ("calledit_rehearsal", "CALLEDIT_ENV: live", "CALLEDIT_ENV: rehearsal"):
        assert protected not in TEXT


def test_sqlite_job_runs_ruff_the_unfiltered_suite_and_the_web_tests() -> None:
    commands = _commands("sqlite")
    assert "uv run ruff check ." in commands
    assert "uv run pytest -q" in commands
    assert "npm test --prefix web" in commands
    assert "TEST_DATABASE_URL" not in _code("sqlite")
    assert "CALLEDIT_REQUIRE_PG" not in _code("sqlite")


def test_ledger_verify_job_runs_the_verifier_and_installs_nothing() -> None:
    commands = _commands("ledger-verify")
    expected = (
        "python3 scripts/verify_ledger.py ledger/ledger.jsonl "
        "--check-rules-files PREREGISTRATION.md config/universe.toml"
    )
    assert commands == [expected]
    body = _code("ledger-verify")
    for forbidden in ("setup-uv", "setup-python", "setup-node", "uv ", "pip", "npm", "services:"):
        assert forbidden not in body, forbidden
    assert re.search(r"(?m)^    runs-on: ubuntu-24\.04$", body)


def test_ots_smoke_job_is_unchanged() -> None:
    body = JOBS["ots-smoke"]
    assert "uv sync --locked --group ots" in _commands("ots-smoke")
    assert "uv run ots --version" in _commands("ots-smoke")
    assert "pytest" not in body


@pytest.mark.parametrize("job", JOB_NAMES)
def test_every_job_has_a_timeout_and_a_pinned_runner(job: str) -> None:
    body = JOBS[job]
    assert re.search(r"(?m)^    runs-on: ubuntu-24\.04$", body), job
    assert re.search(r"(?m)^    timeout-minutes: \d+$", body), job
