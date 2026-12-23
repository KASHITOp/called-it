"""Proof state for the watchdog: the explorer-check exit code and commit time of every proof.

    python scripts/proof_status.py [--ledger-dir ledger] [--out build/proof-status.json]
                                   [--repo-dir .]

For every ``<seq>.ots`` in ``<ledger-dir>/proofs`` this runs ``scripts/ots_explorer_check.py``
(through the same interpreter, 120 second timeout) with

- ``--digest``: the SHA-256 of ledger line ``seq`` exactly as it is in the ledger bytes (no
  newline), which is what the proof must be over; and
- ``--before``: the earliest ``earliest_plausible_reveal`` among the prediction records this
  proof NEWLY covers: the records after the previous proof, up to and including its own ``seq``.
  A proof must predate the first possible reveal of every call it is the first to prove. Calls an
  earlier proof already covers are held to their limit by that proof. A proof that newly covers no
  prediction (the rules record's) gets the ledger-wide minimum.

It also reads the git commit time of the proof file (``git log -1 --format=%ct``), null when the
file is untracked. The result is one small JSON object with sorted keys:

    {"proofs": {"<seq>": {"committed_at": <epoch or null>, "exit": <0|1|2|null>}}}

``exit`` follows the explorer check: 0 verified, 1 failed, 2 pending. An exit code the explorer
check never returns, a timeout or a proof beyond the end of the ledger is recorded as 1 (failed),
never as pending. With no prediction record there is no bound to check against, so ``exit`` is
null (not checked); no bound is invented.

This script only reads: it never modifies a proof or the ledger, writes only ``--out`` and never
exits non-zero because a proof is pending (the watchdog decides what is an alert). It prints no
URL: the explorer check's own output is captured and discarded. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

LEDGER_FILE = "ledger.jsonl"
PROOF_NAME = re.compile(r"([0-9]+)\.ots")
DEFAULT_EXPLORER_CHECK = Path(__file__).resolve().parent / "ots_explorer_check.py"
TIMEOUT_SECONDS = 120
GIT_TIMEOUT_SECONDS = 30

EXIT_PASS, EXIT_FAIL, EXIT_PENDING = 0, 1, 2
EXIT_NO_LEDGER = 2  # this script's own exit code when there is no ledger to read


def read_lines(ledger: Path) -> list[bytes]:
    """The ledger lines exactly as stored (without the line feed)."""
    data = ledger.read_bytes()
    if not data.endswith(b"\n"):
        raise ValueError("the ledger does not end with a newline")
    return data.split(b"\n")[:-1]


def earliest_bound(lines: list[bytes]) -> str | None:
    """The smallest ``earliest_plausible_reveal`` among all prediction records, or None."""
    bounds: list[str] = []
    for line in lines:
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if not isinstance(payload, dict) or payload.get("record_kind") != "prediction":
            continue
        value = payload.get("earliest_plausible_reveal")
        if isinstance(value, str):
            bounds.append(value)
    return min(bounds) if bounds else None  # fixed-width UTC strings sort as instants


def proof_bound(lines: list[bytes], previous: int, seq: int) -> str | None:
    """The bound for the proof of ``seq`` when the proof before it is that of ``previous``.

    ``previous`` is -1 for the first proof. Falls back to the ledger-wide minimum when the records
    after ``previous`` up to ``seq`` hold no prediction, and to None when the ledger holds none.
    """
    return earliest_bound(lines[previous + 1 : seq + 1]) or earliest_bound(lines)


def explorer_exit(explorer: Path, proof: Path, digest: str, before: str) -> int:
    """Run the explorer check; anything but 0, 1 or 2, and any timeout, is 1 (failed)."""
    command = [sys.executable, str(explorer), str(proof), "--digest", digest, "--before", before]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return EXIT_FAIL
    code = completed.returncode
    return code if code in (EXIT_PASS, EXIT_FAIL, EXIT_PENDING) else EXIT_FAIL


def commit_time(repo_dir: Path, proof: Path) -> int | None:
    """The git commit time (epoch seconds) of the proof file, or None when it is untracked."""
    try:
        completed = subprocess.run(
            ["git", "-C", str(repo_dir), "log", "-1", "--format=%ct", "--", str(proof)],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    text = completed.stdout.strip()
    return int(text) if completed.returncode == 0 and text.isdigit() else None


def proof_status(
    ledger_dir: Path, repo_dir: Path, explorer: Path
) -> dict[str, dict[str, int | None]]:
    lines = read_lines(ledger_dir / LEDGER_FILE)
    status: dict[str, dict[str, int | None]] = {}
    proofs_dir = ledger_dir / "proofs"
    found = proofs_dir.glob("*.ots") if proofs_dir.is_dir() else []
    # By number, not by name ("10.ots" sorts before "9.ots"): each bound needs the proof before it.
    proofs = sorted((int(m.group(1)), p) for p in found if (m := PROOF_NAME.fullmatch(p.name)))
    previous = -1
    for seq, proof in proofs:
        bound = proof_bound(lines, previous, seq)
        previous = seq
        if seq >= len(lines):
            code: int | None = EXIT_FAIL  # a proof for a record that is not in the ledger
        elif bound is None:
            code = None  # nothing to check against: not checked, no bound is invented
        else:
            digest = hashlib.sha256(lines[seq]).hexdigest()
            code = explorer_exit(explorer, proof, digest, bound)
        status[str(seq)] = {"committed_at": commit_time(repo_dir, proof), "exit": code}
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger-dir", type=Path, default=Path("ledger"))
    parser.add_argument("--out", type=Path, default=Path("build/proof-status.json"))
    parser.add_argument("--repo-dir", type=Path, default=Path("."))
    parser.add_argument(
        "--explorer-check",
        type=Path,
        default=DEFAULT_EXPLORER_CHECK,
        help="the explorer check script (a stub in tests)",
    )
    args = parser.parse_args(argv)
    if not (args.ledger_dir / LEDGER_FILE).is_file():
        print("proof_status: no ledger file to read")
        return EXIT_NO_LEDGER
    try:
        status = proof_status(args.ledger_dir, args.repo_dir, args.explorer_check)
    except (OSError, ValueError):
        print("proof_status: the ledger could not be read")
        return EXIT_NO_LEDGER
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"proofs": status}, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    print(f"proof_status: wrote {len(status)} proof entr{'y' if len(status) == 1 else 'ies'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
