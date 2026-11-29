"""scripts/git_push_retry.py against local bare repositories (no network, no global git config)."""

from __future__ import annotations

import ast
import os
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "git_push_retry.py"


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "author@example.invalid",
        "GIT_COMMITTER_NAME": "Test Committer",
        "GIT_COMMITTER_EMAIL": "committer@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
    }.items():
        monkeypatch.setenv(name, value)


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, timeout=60
    )
    return result.stdout


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("ascii"))


def commit_all(repo: Path, message: str) -> None:
    git(repo, "add", "--all")
    git(repo, "commit", "-q", "-m", message)


@dataclass
class Repos:
    origin: Path
    work: Path
    other: Path

    def run(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-I",
                str(SCRIPT),
                "--repo-dir",
                str(self.work),
                "--branch",
                "main",
                *extra,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def origin_files(self) -> set[str]:
        return set(git(self.origin, "ls-tree", "-r", "--name-only", "main").split())

    def origin_subjects(self) -> list[str]:
        return git(self.origin, "log", "--format=%s", "main").split("\n")[:-1]


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(origin), str(work))
    git(work, "checkout", "-q", "-B", "main")
    write(work / "ledger" / "ledger.jsonl", "line-0\n")
    write(work / "ledger" / "proofs" / "3.ots", "proof-base\n")
    commit_all(work, "base")
    git(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(origin), str(other))
    git(other, "checkout", "-q", "main")
    return Repos(origin, work, other)


def advance_origin(repos: Repos, relative: str, text: str, message: str) -> None:
    write(repos.other / relative, text)
    commit_all(repos.other, message)
    git(repos.other, "push", "-q", "origin", "HEAD:refs/heads/main")


def test_a_clean_push_succeeds_on_the_first_attempt(repos: Repos) -> None:
    write(repos.work / "ledger" / "ledger.jsonl", "line-0\nline-1\n")
    commit_all(repos.work, "lock")
    result = repos.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "attempt 1" in result.stdout
    assert repos.origin_subjects()[0] == "lock"


def test_a_raced_unrelated_commit_is_rebased_over(repos: Repos) -> None:
    advance_origin(repos, "docs/note.txt", "a developer commit\n", "developer")
    write(repos.work / "ledger" / "ledger.jsonl", "line-0\nline-1\n")
    commit_all(repos.work, "lock")
    result = repos.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert repos.origin_subjects()[:2] == ["lock", "developer"]
    assert {"docs/note.txt", "ledger/ledger.jsonl"} <= repos.origin_files()


def test_a_proof_conflict_is_resolved_to_the_upstream_copy(repos: Repos) -> None:
    advance_origin(repos, "ledger/proofs/3.ots", "proof-upgraded-upstream\n", "upgrade proofs")
    write(repos.work / "ledger" / "proofs" / "3.ots", "proof-local-edit\n")
    commit_all(repos.work, "stamp")
    result = repos.run()
    assert result.returncode == 0, result.stdout + result.stderr
    shown = git(repos.origin, "show", "main:ledger/proofs/3.ots")
    assert shown == "proof-upgraded-upstream\n"
    assert git(repos.work, "status", "--porcelain") == ""


def test_a_ledger_conflict_aborts_cleanly_and_pushes_nothing(repos: Repos) -> None:
    advance_origin(repos, "ledger/ledger.jsonl", "line-0\nupstream\n", "upstream ledger edit")
    before = git(repos.origin, "rev-parse", "main")
    write(repos.work / "ledger" / "ledger.jsonl", "line-0\nlocal\n")
    commit_all(repos.work, "lock")
    local_head = git(repos.work, "rev-parse", "HEAD")
    result = repos.run()
    assert result.returncode == 1, result.stdout + result.stderr
    assert git(repos.origin, "rev-parse", "main") == before
    assert git(repos.work, "status", "--porcelain") == ""
    assert not (repos.work / ".git" / "rebase-merge").exists()
    assert not (repos.work / ".git" / "rebase-apply").exists()
    assert git(repos.work, "rev-parse", "HEAD") == local_head  # the local commit is intact


def test_a_mixed_conflict_with_a_proof_and_the_ledger_also_aborts(repos: Repos) -> None:
    write(repos.other / "ledger" / "ledger.jsonl", "line-0\nupstream\n")
    write(repos.other / "ledger" / "proofs" / "3.ots", "proof-upstream\n")
    commit_all(repos.other, "upstream both")
    git(repos.other, "push", "-q", "origin", "HEAD:refs/heads/main")
    write(repos.work / "ledger" / "ledger.jsonl", "line-0\nlocal\n")
    write(repos.work / "ledger" / "proofs" / "3.ots", "proof-local\n")
    commit_all(repos.work, "both")
    result = repos.run()
    assert result.returncode == 1, result.stdout + result.stderr
    assert git(repos.work, "status", "--porcelain") == ""


def test_a_remote_that_rejects_every_push_ends_in_exit_1_after_the_attempts(
    repos: Repos,
) -> None:
    hook = repos.origin / "hooks" / "pre-receive"
    hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    write(repos.work / "ledger" / "ledger.jsonl", "line-0\nline-1\n")
    commit_all(repos.work, "lock")
    result = repos.run()
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.count("rejected") == 3
    assert "giving up after 3 attempts" in result.stdout
    custom = repos.run("--attempts", "2")
    assert custom.returncode == 1
    assert custom.stdout.count("rejected") == 2


def test_no_message_carries_the_remote_url_and_bad_arguments_exit_2(repos: Repos) -> None:
    hook = repos.origin / "hooks" / "pre-receive"
    hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    write(repos.work / "ledger" / "ledger.jsonl", "line-0\nline-1\n")
    commit_all(repos.work, "lock")
    result = repos.run()
    combined = result.stdout + result.stderr
    assert str(repos.origin) not in combined
    assert repos.origin.name not in combined
    bad = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--repo-dir", str(repos.work), "--branch", "a b"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert bad.returncode == 2
    assert repos.run("--attempts", "0").returncode == 2


def test_the_script_is_stdlib_only_and_reads_no_environment() -> None:
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "argparse", "re", "subprocess", "sys"}, imported
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not names & {"environ", "getenv", "putenv"}, names
