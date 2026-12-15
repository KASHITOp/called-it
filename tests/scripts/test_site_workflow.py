"""site.yml (Phase 4, the public paper) is read-only, isolated and cannot touch the record.

It also pins the exact workflow inventory of the repository: the six production workflows of
Phase 2 plus site.yml, named explicitly, so adding or removing any workflow is a reviewed change.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
TEXT = (WORKFLOWS / "site.yml").read_text(encoding="utf-8")
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))

EXPECTED_WORKFLOWS = {
    "ci-postgres.yml",
    "collect.yml",
    "final-lock-a.yml",
    "final-lock-b.yml",
    "lock.yml",
    "watchdog.yml",
    "site.yml",
}


def _job(name: str) -> str:
    body = CODE.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\n", body)
    return dict(zip(parts[1::2], parts[2::2], strict=False))[name]


def test_the_workflow_inventory_is_the_six_production_workflows_plus_site() -> None:
    present = {p.name for p in WORKFLOWS.iterdir() if p.suffix in (".yml", ".yaml")}
    assert present == EXPECTED_WORKFLOWS


def test_site_has_its_own_pages_group_and_never_cancels() -> None:
    assert re.search(r"(?m)^concurrency:\n  group: pages\n  cancel-in-progress: false$", CODE)
    for group in ("ledger", "ledger-proofs", "collect"):
        assert not re.search(rf"(?m)^\s*group:\s*{re.escape(group)}\s*$", CODE), group


def test_permissions_are_read_only_except_the_pages_deploy() -> None:
    assert re.search(r"(?m)^permissions:\n  contents: read$", CODE)
    assert "contents: write" not in CODE
    assert "write" not in _job("build")
    deploy = _job("deploy")
    assert re.findall(r"(?m)^\s+([a-z-]+): write$", deploy) == ["pages", "id-token"]
    assert CODE.count(": write") == 2


def test_site_never_writes_to_the_repository() -> None:
    for forbidden in (
        "git push",
        "git commit",
        "git_push_retry",
        "gh api -X",
        "gh release",
        "secrets.",
    ):
        assert forbidden not in CODE, forbidden
    assert "persist-credentials: false" in _job("build")
    assert "actions/checkout" not in _job("deploy")


def test_site_does_not_call_or_dispatch_the_lock_workflows() -> None:
    assert "uses: ./.github/workflows/" not in CODE
    assert "workflow_dispatch" in CODE
    assert not re.search(r"gh workflow run", CODE)


def test_triggers_cover_the_record_and_the_bot_pushes() -> None:
    on = CODE.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    for path in (
        '"ledger/**"',
        '"site/**"',
        '"PREREGISTRATION.md"',
        '"config/**"',
        '"data/seed/**"',
    ):
        assert path in on, path
    assert "branches: [main]" in on
    assert "workflows: [lock, final-lock-a, final-lock-b, watchdog]" in on
    assert "types: [completed]" in on
    assert re.search(r'(?m)^\s+- cron: "\d+ \d+ \* \* \*"$', on)


def test_tests_run_before_the_build_and_node_is_required() -> None:
    build = _job("build")
    assert build.index("uv run pytest -q tests/site") < build.index("site/build.py --out _site")
    assert 'CALLEDIT_REQUIRE_NODE: "1"' in build
    assert 'CALLEDIT_REQUIRE_BROWSER: "1"' in build
    assert "continue-on-error" not in CODE


def test_third_party_actions_are_pinned_to_a_commit_sha() -> None:
    for ref in re.findall(r"uses:\s*(\S+)", CODE):
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), ref
