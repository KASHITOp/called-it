"""Where tests get a ledger from. Tests never depend on the live ledger's current head.

Two kinds of test read a ledger:

* A test that needs SPECIFIC records (a seq count, a proof count, a known DMART line, the shape a
  weekly lock appends) reads a FROZEN copy under ``tests/fixtures/``. Those copies are byte
  snapshots taken from git history and never change, so a new live lock cannot move them:

  - ``FROZEN_SEQ3``: the chain as committed at c4c00e6 (rules seq 0, dispatch locks seq 1-3),
    the state the first scheduled weekly lock was rehearsed on.
  - ``FROZEN_SEQ6``: the chain as committed at 7092b6f (plus the first live weekly lock, seq
    4-6, and the proofs for seq 0, 3 and 6).

* A test that reads the LIVE ``ledger/`` may only assert what stays true forever (the chain
  verifies, the head is at least seq 6, seq 0-6 are byte-identical to ``FROZEN_SEQ6``, every
  proof names an existing seq, seq 0 is unchanged). It must get the directory from
  :func:`live_ledger_dir` and carry the ``live_ledger`` marker, so
  ``tests/ledger/test_future_lock_regression.py`` can rerun every such test against a copy of the
  live ledger with one more synthetic lock appended.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = REPO_ROOT / "tests" / "fixtures"
FROZEN_SEQ3 = FIXTURES / "ledger_seq0-3"
FROZEN_SEQ6 = FIXTURES / "ledger_seq0-6"
FROZEN_SEQ6_HEAD = 6
# sha256 of the seq 0 (rules) line: every later record is bound to it through rules_hash.
SEQ0_SHA256 = "c480a9aa620de46995ac4833e26d4f64f48fa10078558cafe5a47d8f82633643"

LIVE_LEDGER_ENV = "CALLEDIT_LIVE_LEDGER_DIR"


def live_ledger_dir() -> Path:
    """The live ledger directory, or the override the future-lock regression test sets."""
    override = os.environ.get(LIVE_LEDGER_ENV)
    return Path(override) if override else REPO_ROOT / "ledger"
