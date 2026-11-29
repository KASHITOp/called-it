"""Push the current HEAD to a branch, rebasing and retrying when the push is rejected.

    python3 scripts/git_push_retry.py --repo-dir . --branch main
    python3 scripts/git_push_retry.py --repo-dir rehearsal --branch rehearsal-ledger --attempts 3

Why this exists: a lock appends its record to the database first and publishes the git witness
second. Developers also push to main, so the witness push can be rejected because main moved.
The record is already appended; losing the witness would leave the database head ahead of git.
This script retries ONLY the delivery of that witness (decision D-04: a lock itself is never
retried).

On a rejected push it fetches the branch and rebases the local commits onto it. A rebase
conflict is resolved only when EVERY conflicted path is an OpenTimestamps proof under
``ledger/proofs/`` (``*.ots``): the proof upgrade commits can race the lock, and the upstream
copy of a proof is always the one to keep. Any other conflict (above all ``ledger.jsonl``) aborts
the rebase, leaves the working tree clean and fails: a human must look, nothing is guessed.

Standard library only. It reads no environment variable of its own and prints only fixed
messages and the branch name: git's own output is never relayed, because it carries the remote
URL. Exit codes: 0 pushed, 1 not pushed, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

PROOF_PATH = re.compile(r"ledger/proofs/[0-9]+\.ots")
BRANCH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}")
GIT_TIMEOUT_SECONDS = 120


def _git(repo_dir: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git quietly in ``repo_dir``; the captured output is never printed."""
    return subprocess.run(
        ["git", "-C", repo_dir, *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=GIT_TIMEOUT_SECONDS,
    )


def _conflicted_paths(repo_dir: str) -> list[str]:
    result = _git(repo_dir, "diff", "--name-only", "--diff-filter=U")
    return [line for line in result.stdout.splitlines() if line]


def _abort_rebase(repo_dir: str) -> None:
    _git(repo_dir, "rebase", "--abort")


def _rebase_onto_upstream(repo_dir: str, branch: str) -> bool:
    """Fetch ``branch`` and rebase onto it. True when the local commits now sit on top of it."""
    fetched = _git(repo_dir, "fetch", "origin", f"refs/heads/{branch}")
    if fetched.returncode != 0:
        print(f"fetch of branch {branch} failed")
        return False
    result = _git(repo_dir, "rebase", "FETCH_HEAD")
    while result.returncode != 0:
        conflicted = _conflicted_paths(repo_dir)
        if not conflicted or not all(PROOF_PATH.fullmatch(path) for path in conflicted):
            print("rebase conflict outside ledger/proofs: aborted, nothing pushed")
            _abort_rebase(repo_dir)
            return False
        for path in conflicted:
            # During a rebase "ours" is the upstream side: keep the proof that is already there.
            taken = _git(repo_dir, "checkout", "--ours", "--", path)
            added = _git(repo_dir, "add", "--", path) if taken.returncode == 0 else taken
            if added.returncode != 0:
                print("could not resolve a proof conflict: aborted, nothing pushed")
                _abort_rebase(repo_dir)
                return False
        result = _git(repo_dir, "-c", "core.editor=true", "rebase", "--continue")
    return True


def push_with_retry(repo_dir: str, branch: str, attempts: int) -> int:
    for attempt in range(1, attempts + 1):
        pushed = _git(repo_dir, "push", "origin", f"HEAD:refs/heads/{branch}")
        if pushed.returncode == 0:
            print(f"pushed to {branch} (attempt {attempt})")
            return EXIT_OK
        print(f"push to {branch} rejected (attempt {attempt} of {attempts})")
        if attempt == attempts:
            break
        if not _rebase_onto_upstream(repo_dir, branch):
            return EXIT_FAILED
    print(f"giving up after {attempts} attempts: the record is appended but not pushed")
    return EXIT_FAILED


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="git_push_retry.py",
        description="Push HEAD to a branch, rebasing and retrying on rejection.",
    )
    parser.add_argument("--repo-dir", required=True, help="the git working tree to push from")
    parser.add_argument("--branch", required=True, help="the remote branch name")
    parser.add_argument("--attempts", type=int, default=3, help="push attempts (default 3)")
    args = parser.parse_args(argv)
    if BRANCH_RE.fullmatch(args.branch) is None or ".." in args.branch:
        print("branch name is not acceptable")
        return EXIT_USAGE
    if not 1 <= args.attempts <= 10:
        print("attempts must be between 1 and 10")
        return EXIT_USAGE
    return push_with_retry(args.repo_dir, args.branch, args.attempts)


if __name__ == "__main__":
    sys.exit(main())
