"""Standalone verifier for the CALLED IT. prediction ledger (``calledit-ledger-v1``).

    python3 scripts/verify_ledger.py ledger/ledger.jsonl
    python3 scripts/verify_ledger.py ledger/ledger.jsonl \
        --check-rules-files PREREGISTRATION.md config/universe.toml

Standard library only, in one file, on purpose: it re-implements the canonical encoding itself
and imports nothing from ``nowcaster`` or ``calledit_data``, so a bug in the code that WRITES
the ledger cannot also hide in the code that CHECKS it. Anyone can run it on a fresh clone.

What it checks (offline, nothing is fetched):

* framing: whole LF-terminated lines, ASCII only, no CR, size under the cap;
* every line is calledit-ledger-v1 canonical (value domain, key shape, byte-exact encoding);
* ``seq`` equals the zero-based line index, ``prev_hash`` equals the SHA-256 of the previous
  raw line (64 zeros for the first), and the first record is a rules record;
* rules binding: every prediction and gap record's ``rules_seq`` names an EARLIER rules record
  whose line hash equals the record's ``rules_hash``;
* snapshots: each prediction's ``feature_snapshot_sha256`` equals the SHA-256 of
  ``snapshots/<seq>.json``, and no other file lives in that directory;
* proofs: each ``proofs/<seq>.ots`` starts with the 65-byte OpenTimestamps detached-file header
  (magic, version 1, SHA-256 operation, 32-byte digest) and its digest equals the SHA-256 of
  ledger line ``<seq>``;
* with ``--check-rules-files DOC UNIVERSE``: those two files still hash to the LATEST rules
  record (the drift gate, so an edit cannot silently disable every unattended lock).

Hashes are always computed from the raw line bytes, never from re-serialised data.

Scope and limits, stated plainly: the proof check reads only the header digest. Whether the
rest of a proof really reaches a Bitcoin block is for the OpenTimestamps client and
``scripts/ots_explorer_check.py`` to say. A head record without a proof is pinned only by git
history until it is stamped. This tool proves the file set is self-consistent; the proofs and
git history are what pin it in time.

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
MAX_AUX_BYTES = 5 * 1024 * 1024
MAX_DIRECTORY_ENTRIES = 100_000
MAX_REPORTED_PER_CHECK = 20

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_UNUSABLE = 2

# OpenTimestamps detached file: 31 magic bytes, version 1, SHA-256 op tag 0x08, 32-byte digest.
OTS_MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
OTS_VERSION = 1
OTS_SHA256_TAG = 0x08
OTS_HEADER_LEN = len(OTS_MAGIC) + 2 + 32

_KEY_RE = re.compile(r"[a-z][a-z0-9_]*")
_HEX64_RE = re.compile(r"[0-9a-f]{64}")
_SEQ_RE = re.compile(r"0|[1-9][0-9]{0,8}")
_SNAPSHOT_NAME_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.json")
_PROOF_NAME_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.ots")
_BOUND_KINDS = ("prediction", "gap")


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


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
        line_hash = _sha256(raw)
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


def _kind(payload: dict | None) -> object:
    return None if payload is None else payload.get("record_kind")


def _check_rules_binding(report: Report, payloads: list[dict | None], hashes: list[str]) -> None:
    check = report.check("rules_binding", "")
    bound: dict[int, int] = {}
    for index, payload in enumerate(payloads):
        if payload is None or payload.get("record_kind") not in _BOUND_KINDS:
            continue
        rules_seq = payload.get("rules_seq")
        if type(rules_seq) is not str or _SEQ_RE.fullmatch(rules_seq) is None:
            check.fail(f"seq {index}: rules_seq is not a seq number")
            continue
        target = int(rules_seq)
        if target >= index:
            check.fail(f"seq {index}: rules_seq {target} is not an earlier record")
        elif _kind(payloads[target]) != "rules":
            check.fail(f"seq {index}: rules_seq {target} does not name a rules record")
        elif payload.get("rules_hash") != hashes[target]:
            check.fail(f"seq {index}: rules_hash does not equal the hash of rules seq {target}")
        else:
            bound[target] = bound.get(target, 0) + 1
    total = sum(bound.values())
    if not bound:
        check.ok_text = "no prediction or gap records to bind yet"
    elif len(bound) == 1:
        (only,) = bound
        check.ok_text = f"all {total} prediction/gap record(s) are bound to rules seq {only}"
    else:
        parts = ", ".join(f"rules seq {seq} ({count})" for seq, count in sorted(bound.items()))
        check.ok_text = f"{total} prediction/gap record(s) are bound as follows: {parts}"


def _check_snapshots(
    report: Report, payloads: list[dict | None], snapshots: dict[str, bytes | None]
) -> None:
    check = report.check("snapshots", "")
    predictions = [i for i, p in enumerate(payloads) if _kind(p) == "prediction"]
    verified = 0
    for index in predictions:
        payload = payloads[index] or {}
        declared = payload.get("feature_snapshot_sha256")
        if type(declared) is not str or _HEX64_RE.fullmatch(declared) is None:
            check.fail(f"seq {index}: feature_snapshot_sha256 is not a SHA-256 hex digest")
            continue
        name = f"{index}.json"
        if name not in snapshots:
            check.fail(f"seq {index}: snapshot file {name} is missing")
            continue
        blob = snapshots[name]
        if blob is None:
            check.fail(f"seq {index}: snapshot {name} is not a regular file")
        elif _sha256(blob) != declared:
            check.fail(f"seq {index}: snapshot {name} does not hash to feature_snapshot_sha256")
        else:
            verified += 1
    prediction_set = set(predictions)
    for name in sorted(snapshots):
        match = _SNAPSHOT_NAME_RE.fullmatch(name)
        if match is None:
            check.fail(f"unexpected file {_safe(name)} in the snapshots directory")
        elif int(match.group(1)) not in prediction_set:
            check.fail(f"seq {match.group(1)}: stray snapshot file, that seq is not a prediction")
    check.ok_text = f"{verified} snapshot file(s) match their prediction records"


def proof_digest(blob: bytes) -> str | None:
    """The file digest in an OpenTimestamps detached-proof header, or None if malformed."""
    if (
        len(blob) < OTS_HEADER_LEN
        or blob[: len(OTS_MAGIC)] != OTS_MAGIC
        or blob[len(OTS_MAGIC)] != OTS_VERSION
        or blob[len(OTS_MAGIC) + 1] != OTS_SHA256_TAG
    ):
        return None
    return blob[len(OTS_MAGIC) + 2 : OTS_HEADER_LEN].hex()


def _check_proofs(report: Report, hashes: list[str], proofs: dict[str, bytes | None]) -> None:
    check = report.check("proofs", "")
    verified: list[int] = []
    for name in sorted(proofs):
        match = _PROOF_NAME_RE.fullmatch(name)
        if match is None:
            check.fail(f"unexpected file {_safe(name)} in the proofs directory")
            continue
        seq = int(match.group(1))
        blob = proofs[name]
        if blob is None:
            check.fail(f"seq {seq}: proof {name} is not a regular file")
        elif seq >= len(hashes):
            check.fail(
                f"seq {seq}: proof for a seq beyond the ledger's {len(hashes)} records "
                "(was the ledger truncated?)"
            )
        else:
            digest = proof_digest(blob)
            if digest is None:
                check.fail(f"seq {seq}: proof header is not an OpenTimestamps SHA-256 header")
            elif digest != hashes[seq]:
                check.fail(f"seq {seq}: proof digest does not equal the hash of that ledger line")
            else:
                verified.append(seq)
    check.ok_text = f"{len(verified)} proof(s) carry the digest of their ledger line"
    if hashes and (len(hashes) - 1) not in verified:
        report.notes.append(
            f"head seq {len(hashes) - 1} has no verified proof; it is pinned only by git history "
            "until it is stamped"
        )


def _check_rules_files(
    report: Report,
    payloads: list[dict | None],
    rules_files: tuple[tuple[str, bytes], tuple[str, bytes]],
) -> None:
    check = report.check("rules_files", "")
    latest = max((i for i, p in enumerate(payloads) if _kind(p) == "rules"), default=None)
    if latest is None:
        check.fail("there is no rules record to compare the files with")
        return
    head = payloads[latest] or {}
    labels = []
    for field, (label, blob) in zip(("document_sha256", "universe_sha256"), rules_files):
        labels.append(_safe(label))
        if head.get(field) != _sha256(blob):
            check.fail(
                f"{_safe(label)} no longer hashes to rules seq {latest} ({field}); "
                "append a new rules record before any lock can run"
            )
    check.ok_text = f"{labels[0]} and {labels[1]} equal the latest rules record (seq {latest})"


def run_checks(
    ledger_bytes: bytes,
    snapshots: dict[str, bytes | None] | None = None,
    proofs: dict[str, bytes | None] | None = None,
    rules_files: tuple[tuple[str, bytes], tuple[str, bytes]] | None = None,
) -> Report:
    """Run every check on in-memory inputs. ``snapshots`` and ``proofs`` map file name to bytes
    (None for an entry that is not a regular file); ``rules_files`` is two (label, bytes)."""
    report = Report()
    framing = report.check("framing", "whole LF-terminated ASCII lines, no CR")
    if len(ledger_bytes) > MAX_LEDGER_BYTES:
        framing.fail(f"the ledger exceeds the {MAX_LEDGER_BYTES} byte cap and is not read")
        return report
    lines = _split_lines(ledger_bytes, framing)
    payloads, hashes = _walk_chain(lines, report)
    genesis = report.check("genesis", "seq 0 is a rules record")
    if _kind(payloads[0] if payloads else None) != "rules":
        genesis.fail("seq 0 is not a rules record (the first record must be a rules record)")
    _check_rules_binding(report, payloads, hashes)
    _check_snapshots(report, payloads, snapshots or {})
    _check_proofs(report, hashes, proofs or {})
    if rules_files is not None:
        _check_rules_files(report, payloads, rules_files)
    report.records = len(lines)
    if lines:
        report.head_seq = len(lines) - 1
        report.head_hash = hashes[-1]
    return report


def verify_bytes(
    ledger_bytes: bytes,
    snapshots: dict[str, bytes | None] | None = None,
    proofs: dict[str, bytes | None] | None = None,
    rules_files: tuple[tuple[str, bytes], tuple[str, bytes]] | None = None,
) -> list[str]:
    """Failure strings for in-memory inputs; empty means PASS."""
    return run_checks(ledger_bytes, snapshots, proofs, rules_files).failures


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


def _read_directory(path: str, label: str, *, required: bool) -> dict[str, bytes | None]:
    """File name to bytes (None: not a regular file). Never follows symlinks or names."""
    if not os.path.isdir(path):
        if required:
            raise InputError(f"{label} is not a directory: {_display_name(path)}")
        return {}
    found: dict[str, bytes | None] = {}
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                if len(found) >= MAX_DIRECTORY_ENTRIES:
                    raise InputError(f"{label} has too many entries: {_display_name(path)}")
                if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                    found[entry.name] = None
                    continue
                with open(entry.path, "rb") as handle:
                    found[entry.name] = handle.read(MAX_AUX_BYTES + 1)
    except OSError:
        raise InputError(f"cannot read {label}: {_display_name(path)}") from None
    return found


def check_paths(
    ledger_path: str | os.PathLike[str],
    snapshots_dir: str | os.PathLike[str] | None = None,
    proofs_dir: str | os.PathLike[str] | None = None,
    rules_files: tuple[str | os.PathLike[str], str | os.PathLike[str]] | None = None,
) -> Report:
    """Read the files and run every check. Default directories are siblings of the ledger."""
    ledger = os.fspath(ledger_path)
    data = _read_capped(ledger, "ledger file", MAX_LEDGER_BYTES)
    sibling = os.path.dirname(os.path.abspath(ledger))
    snapshots = _read_directory(
        os.fspath(snapshots_dir)
        if snapshots_dir is not None
        else os.path.join(sibling, "snapshots"),
        "snapshots directory",
        required=snapshots_dir is not None,
    )
    proofs = _read_directory(
        os.fspath(proofs_dir) if proofs_dir is not None else os.path.join(sibling, "proofs"),
        "proofs directory",
        required=proofs_dir is not None,
    )
    loaded = None
    if rules_files is not None:
        pair = []
        for item in rules_files:
            text = os.fspath(item)
            pair.append((_display_name(text), _read_capped(text, "hashed file", MAX_AUX_BYTES)))
        loaded = (pair[0], pair[1])
    return run_checks(data, snapshots, proofs, loaded)


def verify(
    ledger_path: str | os.PathLike[str],
    snapshots_dir: str | os.PathLike[str] | None = None,
    proofs_dir: str | os.PathLike[str] | None = None,
    rules_files: tuple[str | os.PathLike[str], str | os.PathLike[str]] | None = None,
) -> list[str]:
    """Failure strings for the ledger at ``ledger_path``; empty means PASS."""
    return check_paths(ledger_path, snapshots_dir, proofs_dir, rules_files).failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_ledger.py",
        description="Verify a CALLED IT. ledger (calledit-ledger-v1) using only the stdlib.",
    )
    parser.add_argument("ledger", help="path to ledger.jsonl")
    parser.add_argument("--proofs", metavar="DIR", help="default: proofs/ next to the ledger")
    parser.add_argument("--snapshots", metavar="DIR", help="default: snapshots/ next to the ledger")
    parser.add_argument(
        "--check-rules-files",
        nargs=2,
        metavar=("DOC", "UNIVERSE"),
        help="also require these two files to hash to the latest rules record",
    )
    args = parser.parse_args(argv)  # a usage error exits with code 2
    try:
        report = check_paths(args.ledger, args.snapshots, args.proofs, args.check_rules_files)
    except InputError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_UNUSABLE
    print("\n".join(report.lines()))
    return EXIT_FAIL if report.failures else EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
