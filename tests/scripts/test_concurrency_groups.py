"""The concurrency group inventory of the whole repository (T-02-45, user condition b).

Four queues exist, each declared exactly once: three for the workflows that write or watch the record,
and one for the public paper, which only reads it:

- ``ledger``: lock.yml's ``lock`` job (every lock, weekly or final, in order, ``queue: max``);
- ``ledger-proofs``: watchdog.yml's ``upgrade`` job (the proof upgrade, never the lock queue);
- ``collect``: collect.yml (the daily forward collection);
- ``pages``: site.yml (the public paper's Pages deploy; it reads the record and writes nothing).

A caller (final-lock-a.yml, final-lock-b.yml) declares none, because a caller and a callee that
share a group deadlock. No group may cancel a run in progress: a cancelled lock or collection is
a lost record. The only exception is the pull-request CI workflow (a file named ``ci*.yml``
whose group starts with ``ci-``): it writes nothing and a newer push should replace an older run.

A proof upgrade that shared the ``ledger`` queue could occupy a slot ahead of a pending final
lock, which is the one thing that queue must never do; this module is what keeps the three
queues apart.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"

EXPECTED_GROUPS = {
    "ledger": ("lock.yml", "lock"),
    "ledger-proofs": ("watchdog.yml", "upgrade"),
    "collect": ("collect.yml", None),  # workflow level
    "pages": ("site.yml", None),  # workflow level, Phase 4 (the public paper)
}
CALLERS = ("final-lock-a.yml", "final-lock-b.yml")


def _code(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _files() -> dict[str, str]:
    paths = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
    return {p.name: _code(p.read_text(encoding="utf-8")) for p in paths}


def _is_ci(name: str, group: str) -> bool:
    return re.fullmatch(r"ci[a-z0-9-]*\.ya?ml", name) is not None and group.startswith("ci-")


def _declarations() -> list[tuple[str, str, str | None, str]]:
    """``(file, group, job or None, concurrency block text)`` for every declaration."""
    found: list[tuple[str, str, str | None, str]] = []
    for name, code in _files().items():
        assert not re.search(r"(?m)^[ ]*concurrency:[ ]*\S", code), (
            f"{name}: use the block form (group, cancel-in-progress) so the inventory can read it"
        )
        for match in re.finditer(r"(?m)^( *)concurrency:\n((?:\1  .*\n?)+)", code):
            block = match.group(2)
            group = re.search(r"(?m)^\s+group:\s*(.+?)\s*$", block)
            assert group, f"{name}: a concurrency block without a group"
            job = None
            if len(match.group(1)) == 4:
                before = code[: match.start()]
                job = re.findall(r"(?m)^  ([A-Za-z0-9_-]+):\n", before.split("\njobs:\n", 1)[1])[-1]
            found.append((name, group.group(1), job, block))
    return found


def test_the_inventory_is_exactly_ledger_ledger_proofs_collect_and_pages() -> None:
    declarations = [d for d in _declarations() if not _is_ci(d[0], d[1])]
    inventory = {group: (name, job) for name, group, job, _ in declarations}
    assert len(declarations) == len(inventory), "a group is declared twice"
    assert inventory == EXPECTED_GROUPS


def test_each_group_is_declared_once_in_the_whole_repository() -> None:
    names = [group for _, group, _, _ in _declarations()]
    for group in EXPECTED_GROUPS:
        assert names.count(group) == 1, group


def test_no_caller_and_no_other_job_declares_a_group() -> None:
    files = _files()
    for name in CALLERS:
        assert name in files, name
        assert "concurrency" not in files[name], name
        assert not re.search(r"(?m)^\s*group:", files[name]), name
    owners = {name for name, group, _, _ in _declarations() if not _is_ci(name, group)}
    assert owners == {"lock.yml", "watchdog.yml", "collect.yml", "site.yml"}
    assert "concurrency" not in _jobs_text("watchdog.yml", "check")
    assert "concurrency" not in _jobs_text("final-lock-a.yml", "plan")
    assert "concurrency" not in _jobs_text("final-lock-b.yml", "plan")
    assert _jobs_text("watchdog.yml", "upgrade").count("concurrency:") == 1


def _jobs_text(name: str, job: str) -> str:
    code = _files()[name]
    body = code.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([A-Za-z0-9_-]+):\n", body)
    return dict(zip(parts[1::2], parts[2::2], strict=False)).get(job, "")


def test_every_group_outside_ci_has_cancel_in_progress_false() -> None:
    for name, group, _, block in _declarations():
        if _is_ci(name, group):
            continue
        assert re.search(r"(?m)^\s+cancel-in-progress:\s*false\s*$", block), (name, group)
        assert "cancel-in-progress: true" not in block, (name, group)
    for name, code in _files().items():
        if not name.startswith("ci"):
            assert "cancel-in-progress: true" not in code, name


def test_the_ledger_group_keeps_every_pending_run_in_order() -> None:
    blocks = {group: block for _, group, _, block in _declarations()}
    assert re.search(r"(?m)^\s+queue:\s*max\s*$", blocks["ledger"])


def test_the_watchdog_workflow_never_names_the_ledger_group() -> None:
    code = _files()["watchdog.yml"]
    assert not re.search(r"(?m)^\s*group:\s*ledger\s*$", code)
    assert len(re.findall(r"(?m)^\s*group:\s*ledger-proofs\s*$", code)) == 1


def test_the_ci_exception_is_narrow_and_writes_nothing() -> None:
    for name, group, _, block in _declarations():
        if not _is_ci(name, group):
            continue
        code = _files()[name]
        assert "contents: write" not in code, name
        assert not re.search(r"(?m)^\s*- cron:", code), f"{name} must not be scheduled"
        assert "cancel-in-progress" in block
