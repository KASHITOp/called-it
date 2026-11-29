"""Fixtures for the nowcaster tests: the lock environment is shared with ``tests/ledger``."""

from __future__ import annotations

from tests.ledger.conftest import lock_env

__all__ = ["lock_env"]
