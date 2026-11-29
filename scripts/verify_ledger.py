"""Standalone verifier for the CALLED IT. prediction ledger (``calledit-ledger-v1``).

    python3 scripts/verify_ledger.py ledger/ledger.jsonl

Standard library only, in one file, on purpose: it re-implements the canonical encoding itself
and imports nothing from ``nowcaster`` or ``calledit_data``, so a bug in the code that WRITES
the ledger cannot also hide in the code that CHECKS it. Anyone can run it on a fresh clone.

What it checks (offline):

* framing: whole LF-terminated lines, ASCII only, no CR, size under the cap;
* every line is calledit-ledger-v1 canonical (value domain, key shape, byte-exact encoding);
* ``seq`` equals the zero-based line index, ``prev_hash`` equals the SHA-256 of the previous
  raw line (64 zeros for the first), and the first record is a rules record.

Hashes are always computed from the raw line bytes, never from re-serialised data.

Exit codes: 0 PASS, 1 FAIL, 2 unusable input (missing file, not a file, bad arguments).
Failure messages name a seq and a check and never repeat record contents.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys

SCHEME = "calledit-ledger-v1"
GENESIS_PREV_HASH = "0" * 64
MAX_LEDGER_BYTES = 50 * 1024 * 1024
MAX_REPORTED_PER_CHECK = 20

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_UNUSABLE = 2

_KEY_RE = re.compile(r"[a-z][a-z0-9_]*")


class LedgerFormatError(ValueError):
    """A value is outside the calledit-ledger-v1 domain."""


class InputError(RuntimeError):
    """The input cannot be used at all (exit code 2)."""


def validate_value(value: object, path: str = "$") -> None:
    """Raise ``LedgerFormatError`` unless ``value`` is inside the calledit-ledger-v1 domain.

    A value is a string, a list of values, or a dict with keys matching ``[a-z][a-z0-9_]*``.
    String characters are printable ASCII 0x20-0x7E without double quote or backslash.
    Numbers, booleans and null never occur.
    """
    if type(value) is str:
        for char in value:
            code = ord(char)
            if not 0x20 <= code <= 0x7E or char in ('"', "\\"):
                raise LedgerFormatError(f"{path}: disallowed character 0x{code:02X}")
    elif type(value) is list:
        for index, item in enumerate(value):
            validate_value(item, f"{path}[{index}]")
    elif type(value) is dict:
        for key, item in value.items():
            if type(key) is not str or _KEY_RE.fullmatch(key) is None:
                raise LedgerFormatError(f"{path}: key must match ^[a-z][a-z0-9_]*$")
            validate_value(item, f"{path}.{key}")
    else:
        raise LedgerFormatError(f"{path}: {type(value).__name__} not allowed (strings only)")


def canonical_json(value: object) -> str:
    """The calledit-ledger-v1 encoding of ``value`` (sorted keys, compact, ASCII)."""
    validate_value(value)
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def _safe(text: str, limit: int = 60) -> str:
    """A hostile file name made safe to print: plain characters only, bounded length."""
    cleaned = "".join(c if (c.isascii() and (c.isalnum() or c in "._-")) else "?" for c in text)
    return cleaned[:limit]


class _Check:
    def __init__(self, name: str, ok_text: str) -> None:
        self.name = name
        self.ok_text = ok_text
        self.failures: list[str] = []

    def fail(self, message: str) -> None:
        self.failures.append(message)


class Report:
    """Ordered checks, each with a PASS description or its failures, plus the chain facts."""

    def __init__(self) -> None:
        self.checks: list[_Check] = []
        self.notes: list[str] = []
        self.records = 0
        self.head_seq: int | None = None
        self.head_hash: str | None = None

    def check(self, name: str, ok_text: str) -> _Check:
        item = _Check(name, ok_text)
        self.checks.append(item)
        return item

    @property
    def failures(self) -> list[str]:
        return [f"{c.name}: {m}" for c in self.checks for m in c.failures]

    def lines(self) -> list[str]:
        out: list[str] = []
        for item in self.checks:
            if not item.failures:
                out.append(f"PASS {item.name}: {item.ok_text}")
                continue
            shown = item.failures[:MAX_REPORTED_PER_CHECK]
            out.extend(f"FAIL {item.name}: {message}" for message in shown)
            hidden = len(item.failures) - len(shown)
            if hidden > 0:
                out.append(f"FAIL {item.name}: ... and {hidden} more")
        out.extend(f"note: {text}" for text in self.notes)
        problems = len(self.failures)
        if problems:
            out.append(f"result: FAIL ({problems} problem(s))")
        else:
            out.append(
                f"result: PASS ({self.records} records, "
                f"head seq={self.head_seq} hash={self.head_hash})"
            )
        return out


def _split_lines(data: bytes, framing: _Check) -> list[bytes]:
    if not data:
        framing.fail("the ledger file is empty")
        return []
    if not data.isascii():
        framing.fail("the file contains a non-ASCII byte")
    if b"\r" in data:
        framing.fail("the file contains a carriage return (CR) byte")
    if not data.endswith(b"\n"):
        framing.fail("the file does not end with a line feed")
    lines = data.split(b"\n")
    if data.endswith(b"\n"):
        lines.pop()
    return lines


def _walk_chain(lines: list[bytes], report: Report) -> tuple[list[dict | None], list[str]]:
    canonical = report.check("canonical", "every line is calledit-ledger-v1 canonical")
    seq_check = report.check("seq", "seq equals the line index on every line")
    chain = report.check("prev_hash", "every prev_hash equals the hash of the previous line")
    payloads: list[dict | None] = []
    hashes: list[str] = []
    prev = GENESIS_PREV_HASH
    for index, raw in enumerate(lines):
        line_hash = hashlib.sha256(raw).hexdigest()
        hashes.append(line_hash)
        payload: object = None
        try:
            payload = json.loads(raw.decode("ascii"))
            if raw != canonical_json(payload).encode("ascii"):
                canonical.fail(f"seq {index}: line is not in canonical form")
        except UnicodeDecodeError:
            canonical.fail(f"seq {index}: line is not ASCII")
            payload = None
        except (ValueError, RecursionError):
            # Covers invalid JSON and LedgerFormatError (a ValueError); never repeat contents.
            canonical.fail(f"seq {index}: line is not valid calledit-ledger-v1 JSON")
        if type(payload) is not dict:
            if payload is not None:
                canonical.fail(f"seq {index}: line is not a JSON object")
            payloads.append(None)
        else:
            payloads.append(payload)
            if payload.get("seq") != str(index):
                seq_check.fail(f"seq {index}: the seq field does not equal the line index")
            if payload.get("prev_hash") != prev:
                where = "the genesis value" if index == 0 else f"the hash of seq {index - 1}"
                chain.fail(f"seq {index}: prev_hash does not equal {where}")
        prev = line_hash
    return payloads, hashes


def run_checks(ledger_bytes: bytes) -> Report:
    report = Report()
    framing = report.check("framing", "whole LF-terminated ASCII lines, no CR")
    if len(ledger_bytes) > MAX_LEDGER_BYTES:
        framing.fail(f"the ledger exceeds the {MAX_LEDGER_BYTES} byte cap and is not read")
        return report
    lines = _split_lines(ledger_bytes, framing)
    payloads, hashes = _walk_chain(lines, report)
    genesis = report.check("genesis", "seq 0 is a rules record")
    if not payloads or payloads[0] is None or payloads[0].get("record_kind") != "rules":
        genesis.fail("seq 0 is not a rules record (the first record must be a rules record)")
    report.records = len(lines)
    if lines:
        report.head_seq = len(lines) - 1
        report.head_hash = hashes[-1]
    return report


def verify_bytes(ledger_bytes: bytes) -> list[str]:
    """Failure strings for in-memory ledger bytes; empty means PASS."""
    return run_checks(ledger_bytes).failures


def _display_name(path: str) -> str:
    return _safe(os.path.basename(os.path.normpath(path)) or "?")


def _read_capped(path: str, label: str, cap: int) -> bytes:
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise InputError(f"{label} is not a regular file: {_display_name(path)}")
        with open(path, "rb") as handle:
            return handle.read(cap + 1)
    except OSError:
        raise InputError(f"cannot read {label}: {_display_name(path)}") from None


def verify(ledger_path: str | os.PathLike[str]) -> list[str]:
    """Failure strings for the ledger file at ``ledger_path``; empty means PASS."""
    path = os.fspath(ledger_path)
    return run_checks(_read_capped(path, "ledger file", MAX_LEDGER_BYTES)).failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_ledger.py",
        description="Verify a CALLED IT. ledger (calledit-ledger-v1) using only the stdlib.",
    )
    parser.add_argument("ledger", help="path to ledger.jsonl")
    args = parser.parse_args(argv)  # a usage error exits with code 2
    try:
        data = _read_capped(args.ledger, "ledger file", MAX_LEDGER_BYTES)
    except InputError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_UNUSABLE
    report = run_checks(data)
    print("\n".join(report.lines()))
    return EXIT_FAIL if report.failures else EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
