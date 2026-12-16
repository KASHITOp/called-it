"""The standalone ledger verifier (LEDG-11): a real ledger passes, any tampering fails.

The real ledger used here is the FROZEN seq 0-6 copy in tests/fixtures (tests/ledger_fixtures.py),
never the live ledger/, whose head moves with every lock. The live chain is checked, with
forever-true assertions only, in tests/ledger/test_live_ledger_invariants.py.

The script under test imports nothing but the standard library. These tests may import
``nowcaster`` to BUILD chains, so the verifier is checked against an independent builder.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from nowcaster.ledger.canonical import canonicalize, sha256_hex

from tests.conftest import REPO_ROOT
from tests.ledger_fixtures import FROZEN_SEQ6

SCRIPT = REPO_ROOT / "scripts" / "verify_ledger.py"
FROZEN_LEDGER = FROZEN_SEQ6 / "ledger.jsonl"

spec = importlib.util.spec_from_file_location("verify_ledger", SCRIPT)
assert spec is not None and spec.loader is not None
verifier = importlib.util.module_from_spec(spec)
sys.modules["verify_ledger"] = verifier
spec.loader.exec_module(verifier)

GENESIS = "0" * 64


def run_script(*args: str | Path) -> subprocess.CompletedProcess[str]:
    """Run the verifier as a stranger would: a fresh isolated interpreter."""
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        cwd=REPO_ROOT,
    )


def frozen_lines() -> list[bytes]:
    return FROZEN_LEDGER.read_bytes().split(b"\n")[:-1]


def line_hash(line: bytes) -> str:
    return hashlib.sha256(line).hexdigest()


def build_chain(records: list[dict[str, str]]) -> bytes:
    """Chain ``records`` (seq and prev_hash are filled in), canonical and LF-terminated."""
    lines: list[str] = []
    prev = GENESIS
    for index, record in enumerate(records):
        full = {**record, "seq": str(index), "prev_hash": prev, "scheme": "calledit-ledger-v1"}
        text = canonicalize(full)
        lines.append(text)
        prev = sha256_hex(text)
    return ("\n".join(lines) + "\n").encode("ascii")


def rules_record() -> dict[str, str]:
    return {
        "record_kind": "rules",
        "rules_id": "prereg-v1",
        "document_path": "PREREGISTRATION.md",
        "document_sha256": "1" * 64,
        "document_git_commit": "a" * 40,
        "universe_path": "config/universe.toml",
        "universe_sha256": "2" * 64,
        "recorded_at": "2026-11-28T06:00:00Z",
        "run_id": "local",
    }


def write(tmp_path: Path, data: bytes, name: str = "ledger.jsonl") -> Path:
    folder = tmp_path / "copy"
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    return path


# --- tracer: the frozen real ledger passes, one flipped byte fails -------------------------------


def test_frozen_ledger_passes_as_a_subprocess() -> None:
    done = run_script(FROZEN_LEDGER)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = frozen_lines()
    head_hash = line_hash(lines[-1])
    result = [ln for ln in done.stdout.splitlines() if ln.startswith("result: PASS")]
    assert len(result) == 1, done.stdout
    assert f"head seq={len(lines) - 1}" in result[0] and head_hash in result[0]
    assert "FAIL" not in done.stdout


def test_one_flipped_byte_fails_and_names_a_seq(tmp_path: Path) -> None:
    data = bytearray(FROZEN_LEDGER.read_bytes())
    first_line_end = data.index(b"\n")
    index = data.index(b"DMART", first_line_end)  # inside seq 1's line
    data[index + 4] ^= 0x01  # DMART -> DMARU: still canonical, so the chain must catch it
    done = run_script(write(tmp_path, bytes(data)))
    assert done.returncode == 1, done.stdout
    fail_lines = [ln for ln in done.stdout.splitlines() if ln.startswith("FAIL")]
    assert fail_lines and any("seq " in ln for ln in fail_lines), done.stdout
    assert "result: FAIL" in done.stdout


def _respace(line: bytes) -> bytes:
    return json.dumps(json.loads(line), sort_keys=True, separators=(", ", ": ")).encode()


def _reorder(line: bytes) -> bytes:
    payload = json.loads(line)
    return json.dumps(dict(reversed(list(payload.items()))), separators=(",", ":")).encode()


def _edit(line: bytes, **changes: str) -> bytes:
    payload = json.loads(line)
    payload.update(changes)
    return canonicalize(payload).encode("ascii")


def _swap(lines: list[bytes], a: int, b: int) -> list[bytes]:
    out = list(lines)
    out[a], out[b] = out[b], out[a]
    return out


def _join(lines: list[bytes]) -> bytes:
    return b"\n".join(lines) + b"\n"


def _mutations() -> dict[str, bytes]:
    lines = frozen_lines()
    whole = _join(lines)
    return {
        "no-trailing-newline": whole[:-1],
        "crlf-line-endings": whole.replace(b"\n", b"\r\n"),
        "blank-line-appended": whole + b"\n",
        "respaced-line": _join([lines[0], _respace(lines[1]), *lines[2:]]),
        "reordered-keys": _join([lines[0], _reorder(lines[1]), *lines[2:]]),
        "wrong-seq-field": _join([lines[0], _edit(lines[1], seq="7"), *lines[2:]]),
        "wrong-prev-hash": _join([lines[0], _edit(lines[1], prev_hash="f" * 64), *lines[2:]]),
        "missing-middle-line": _join([lines[0], lines[1], lines[3]]),
        "swapped-lines": _join(_swap(lines, 1, 2)),
        "non-ascii-byte": whole.replace(b"DMART", "DMÄRT".encode()),
        "empty-file": b"",
    }


@pytest.mark.parametrize("name", sorted(_mutations()))
def test_each_structural_break_exits_one(tmp_path: Path, name: str) -> None:
    done = run_script(write(tmp_path, _mutations()[name]))
    assert done.returncode == 1, f"{name}: {done.stdout}"
    assert any(ln.startswith("FAIL") for ln in done.stdout.splitlines()), name


def test_genesis_must_be_a_rules_record(tmp_path: Path) -> None:
    chain = build_chain([{"record_kind": "prediction"}, rules_record()])
    done = run_script(write(tmp_path, chain))
    assert done.returncode == 1
    assert "genesis" in done.stdout


def test_a_missing_file_is_exit_two_and_names_only_the_given_name(tmp_path: Path) -> None:
    missing = tmp_path / "deep" / "private-folder" / "nope.jsonl"
    done = run_script(missing)
    assert done.returncode == 2
    combined = done.stdout + done.stderr
    assert "nope.jsonl" in combined
    assert "private-folder" not in combined and str(tmp_path) not in combined


def test_a_directory_and_missing_arguments_are_exit_two(tmp_path: Path) -> None:
    assert run_script(tmp_path).returncode == 2
    assert run_script().returncode == 2


def test_verify_returns_a_list_of_failures() -> None:
    assert verifier.verify(FROZEN_LEDGER) == []
    problems = verifier.verify_bytes(_mutations()["wrong-prev-hash"])
    assert isinstance(problems, list) and problems and all(isinstance(p, str) for p in problems)


def test_an_oversized_ledger_is_a_failure_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(verifier, "MAX_LEDGER_BYTES", 100)
    problems = verifier.verify_bytes(FROZEN_LEDGER.read_bytes())
    assert problems and "cap" in problems[0]


def test_failure_messages_never_echo_record_contents() -> None:
    problems = verifier.verify_bytes(_mutations()["respaced-line"])
    joined = " ".join(problems)
    assert "DMART" not in joined and "INE192R01011" not in joined


# =============================================================================================
# Task 2: snapshots, proofs, rules binding, drift, vectors, stdlib-only, every byte
# =============================================================================================

FROZEN_SNAPSHOT_DIR = FROZEN_SEQ6 / "snapshots"
FROZEN_PROOF_DIR = FROZEN_SEQ6 / "proofs"
PREREG = REPO_ROOT / "PREREGISTRATION.md"
UNIVERSE = REPO_ROOT / "config" / "universe.toml"
VECTORS = json.loads((REPO_ROOT / "tests" / "fixtures" / "hash_vectors.json").read_text("utf-8"))


def frozen_snapshots() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(FROZEN_SNAPSHOT_DIR.iterdir())}


def frozen_proofs() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(FROZEN_PROOF_DIR.iterdir())}


def synthetic_proof(digest_hex: str) -> bytes:
    """A SYNTHETIC OpenTimestamps detached proof (pending only): header plus a calendar leaf."""
    from opentimestamps.core.notary import PendingAttestation
    from opentimestamps.core.op import OpSHA256
    from opentimestamps.core.serialize import BytesSerializationContext
    from opentimestamps.core.timestamp import DetachedTimestampFile, Timestamp

    root = Timestamp(bytes.fromhex(digest_hex))
    root.attestations.add(PendingAttestation("https://calendar.invalid"))
    ctx = BytesSerializationContext()
    DetachedTimestampFile(OpSHA256(), root).serialize(ctx)
    return ctx.getbytes()


def snapshot_bytes(n: int) -> bytes:
    return f'{{"synthetic":"snapshot-{n}"}}'.encode("ascii")


def prediction(n: int, rules_seq: str = "0", **extra: str) -> dict[str, str]:
    return {
        "record_kind": "prediction",
        "ticker": "SYNTH",
        "rules_seq": rules_seq,
        "feature_snapshot_sha256": hashlib.sha256(snapshot_bytes(n)).hexdigest(),
        **extra,
    }


def gap_record(rules_seq: str = "0") -> dict[str, str]:
    return {"record_kind": "gap", "ticker": "SYNTH", "rules_seq": rules_seq}


def build_chain_with_binding(records: list[dict[str, str]]) -> bytes:
    """Like ``build_chain`` but fills ``rules_hash`` from the line named by ``rules_seq``."""
    lines: list[str] = []
    prev = GENESIS
    for index, record in enumerate(records):
        full = {**record, "seq": str(index), "prev_hash": prev, "scheme": "calledit-ledger-v1"}
        if "rules_seq" in full and "rules_hash" not in full:
            target = full["rules_seq"]
            full["rules_hash"] = (
                sha256_hex(lines[int(target)])
                if target.isdigit() and int(target) < len(lines)
                else "0" * 64
            )
        text = canonicalize(full)
        lines.append(text)
        prev = sha256_hex(text)
    return ("\n".join(lines) + "\n").encode("ascii")


def good_world() -> tuple[bytes, dict[str, bytes], dict[str, bytes]]:
    """seq 0 rules, 1 prediction, 2 gap, 3 amended rules, 4 prediction bound to seq 3."""
    ledger = build_chain_with_binding(
        [
            rules_record(),
            prediction(1),
            gap_record(),
            {**rules_record(), "document_sha256": "3" * 64},
            prediction(4, rules_seq="3"),
        ]
    )
    lines = ledger.split(b"\n")[:-1]
    snapshots = {"1.json": snapshot_bytes(1), "4.json": snapshot_bytes(4)}
    proofs = {"4.ots": synthetic_proof(line_hash(lines[4]))}
    return ledger, snapshots, proofs


def lines_of(data: bytes) -> list[bytes]:
    return data.split(b"\n")[:-1]


def test_the_synthetic_world_is_clean() -> None:
    ledger, snapshots, proofs = good_world()
    assert verifier.verify_bytes(ledger, snapshots, proofs) == []


# --- 1. golden vectors ---------------------------------------------------------------------


@pytest.mark.parametrize("vector", VECTORS["accept"], ids=lambda v: v["name"])
def test_vectors_accept(vector: dict) -> None:
    assert verifier.canonical_json(vector["value"]) == vector["canonical"]
    assert hashlib.sha256(vector["canonical"].encode("ascii")).hexdigest() == vector["sha256"]


@pytest.mark.parametrize("vector", VECTORS["reject"], ids=lambda v: v["name"])
def test_vectors_reject(vector: dict) -> None:
    with pytest.raises(verifier.LedgerFormatError):
        verifier.validate_value(vector["value"])


# --- 2. snapshots --------------------------------------------------------------------------


def test_snapshots_missing_file_fails() -> None:
    ledger, snapshots, proofs = good_world()
    del snapshots["4.json"]
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("snapshots:") and "seq 4" in p for p in problems), problems


def test_snapshots_one_byte_differs_fails() -> None:
    ledger, snapshots, proofs = good_world()
    snapshots["1.json"] = snapshots["1.json"][:-1] + b"X"
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("snapshots:") and "seq 1" in p for p in problems), problems


def test_snapshots_stray_file_for_a_non_prediction_fails() -> None:
    ledger, snapshots, proofs = good_world()
    snapshots["2.json"] = b"{}"  # seq 2 is a gap record
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("snapshots:") and "seq 2" in p and "stray" in p for p in problems)


@pytest.mark.parametrize(
    "name", ["notes.txt", "01.json", "1.json.bak", "../1.json", "9" * 40 + ".json"]
)
def test_snapshots_oddly_named_file_fails(name: str) -> None:
    ledger, snapshots, proofs = good_world()
    snapshots[name] = b"{}"
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("snapshots:") and "unexpected file" in p for p in problems), problems


def test_snapshots_a_non_regular_entry_fails() -> None:
    ledger, snapshots, proofs = good_world()
    snapshots["1.json"] = None  # type: ignore[assignment]  # a symlink or directory
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any("not a regular file" in p for p in problems), problems


# --- 3. proofs -----------------------------------------------------------------------------


def test_proofs_digest_not_the_line_hash_fails() -> None:
    ledger, snapshots, _ = good_world()
    proofs = {"4.ots": synthetic_proof("ab" * 32)}
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("proofs:") and "seq 4" in p and "digest" in p for p in problems)


def test_proofs_for_the_wrong_seq_fails() -> None:
    ledger, snapshots, proofs = good_world()
    proofs = {"3.ots": proofs["4.ots"]}  # the digest of line 4 filed under seq 3
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("proofs:") and "seq 3" in p for p in problems)


def test_proofs_beyond_the_ledger_fails() -> None:
    ledger, snapshots, proofs = good_world()
    proofs["9.ots"] = synthetic_proof("cd" * 32)
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("proofs:") and "seq 9" in p and "beyond" in p for p in problems)


def _bad_proofs() -> dict[str, bytes]:
    good = synthetic_proof("00" * 32)
    return {
        "truncated": good[:40],
        "empty": b"",
        "wrong-magic": b"\x01" + good[1:],
        "wrong-version": good[:31] + b"\x02" + good[32:],
        "wrong-hash-op": good[:32] + b"\x02" + good[33:],
    }


@pytest.mark.parametrize("name", sorted(_bad_proofs()))
def test_proofs_malformed_header_fails(name: str) -> None:
    ledger, snapshots, proofs = good_world()
    proofs["4.ots"] = _bad_proofs()[name]
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("proofs:") and "seq 4" in p for p in problems), problems


@pytest.mark.parametrize("name", ["proof.ots", "04.ots", "4.ots.old", "4.OTS", "-1.ots", "x/4.ots"])
def test_proofs_oddly_named_file_fails(name: str) -> None:
    ledger, snapshots, proofs = good_world()
    proofs[name] = proofs["4.ots"]
    problems = verifier.verify_bytes(ledger, snapshots, proofs)
    assert any(p.startswith("proofs:") and "unexpected file" in p for p in problems), problems


def test_proofs_the_frozen_head_proofs_pass() -> None:
    report = verifier.run_checks(FROZEN_LEDGER.read_bytes(), frozen_snapshots(), frozen_proofs())
    assert report.failures == []
    proof_check = next(c for c in report.checks if c.name == "proofs")
    assert "3 proof" in proof_check.ok_text  # seq 0, 3 and 6 in the frozen copy


# --- 4. rules binding ----------------------------------------------------------------------


def test_rules_binding_wrong_rules_hash_fails() -> None:
    ledger, snapshots, _ = good_world()
    stripped = [
        {k: v for k, v in json.loads(line).items() if k not in ("seq", "prev_hash", "scheme")}
        for line in lines_of(ledger)
    ]
    stripped[1]["rules_hash"] = "e" * 64  # not the hash of seq 0
    problems = verifier.verify_bytes(build_chain_with_binding(stripped), snapshots, {})
    assert any(p.startswith("rules_binding:") and "seq 1" in p for p in problems), problems


@pytest.mark.parametrize("rules_seq", ["1", "2", "9", "x", "-1", "01"])
def test_rules_binding_rules_seq_not_an_earlier_rules_record_fails(rules_seq: str) -> None:
    # seq 1 is a prediction and seq 2 is the record under test: so "1" names a prediction,
    # "2" is itself, "9" a later record, the rest are not seq numbers.
    chain = build_chain_with_binding(
        [rules_record(), prediction(1), {**prediction(2), "rules_seq": rules_seq}]
    )
    snapshots = {"1.json": snapshot_bytes(1), "2.json": snapshot_bytes(2)}
    problems = verifier.verify_bytes(chain, snapshots, {})
    assert any(p.startswith("rules_binding:") and "seq 2" in p for p in problems), problems


def test_rules_binding_is_reported_per_rules_seq() -> None:
    ledger, snapshots, proofs = good_world()
    report = verifier.run_checks(ledger, snapshots, proofs)
    binding = next(c for c in report.checks if c.name == "rules_binding")
    assert "rules seq 0 (2)" in binding.ok_text and "rules seq 3 (1)" in binding.ok_text


def test_rules_binding_line_for_the_frozen_ledger_says_all_bound_to_seq_zero() -> None:
    done = run_script(FROZEN_LEDGER)
    assert done.returncode == 0, done.stdout
    assert "PASS rules_binding: all 6 prediction/gap record(s) are bound to rules seq 0" in (
        done.stdout
    )


# --- 5. drift of the two hashed files ------------------------------------------------------


def _drift(doc: bytes, universe: bytes) -> list[str]:
    return verifier.verify_bytes(
        FROZEN_LEDGER.read_bytes(),
        frozen_snapshots(),
        frozen_proofs(),
        rules_files=(("PREREGISTRATION.md", doc), ("universe.toml", universe)),
    )


def test_drift_real_files_pass() -> None:
    assert _drift(PREREG.read_bytes(), UNIVERSE.read_bytes()) == []


def test_drift_one_extra_byte_in_the_document_fails_naming_it() -> None:
    problems = _drift(PREREG.read_bytes() + b"\n", UNIVERSE.read_bytes())
    assert len(problems) == 1
    assert "PREREGISTRATION.md" in problems[0] and "rules seq 0" in problems[0]
    assert "universe.toml" not in problems[0]


def test_drift_one_extra_byte_in_the_universe_fails_naming_it() -> None:
    problems = _drift(PREREG.read_bytes(), UNIVERSE.read_bytes() + b"#")
    assert len(problems) == 1
    assert "universe.toml" in problems[0] and "rules seq 0" in problems[0]


def test_drift_compares_to_the_latest_rules_record() -> None:
    ledger, snapshots, proofs = good_world()
    # The latest rules record is seq 3, so both files are compared to it.
    problems = verifier.verify_bytes(
        ledger, snapshots, proofs, rules_files=(("doc", b"x"), ("uni", b"y"))
    )
    drift = [p for p in problems if p.startswith("rules_files:")]
    assert len(drift) == 2 and all("rules seq 3" in p for p in drift)


def test_drift_cli_passes_on_the_real_tree_and_prints_the_binding_line() -> None:
    done = run_script(FROZEN_LEDGER, "--check-rules-files", PREREG, UNIVERSE)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "result: PASS" in done.stdout and "FAIL" not in done.stdout
    assert "rules_binding" in done.stdout and "rules seq 0" in done.stdout
    assert "PASS rules_files:" in done.stdout


def test_drift_cli_fails_when_a_hashed_file_is_edited(tmp_path: Path) -> None:
    edited = tmp_path / "universe.toml"
    edited.write_bytes(UNIVERSE.read_bytes() + b"\n# edited\n")
    done = run_script(FROZEN_LEDGER, "--check-rules-files", PREREG, edited)
    assert done.returncode == 1
    assert "FAIL rules_files: universe.toml" in done.stdout


def test_cli_uses_sibling_directories_and_the_explicit_options(tmp_path: Path) -> None:
    folder = tmp_path / "ledger"
    folder.mkdir()
    (folder / "ledger.jsonl").write_bytes(FROZEN_LEDGER.read_bytes())
    for sub, source in (("snapshots", frozen_snapshots()), ("proofs", frozen_proofs())):
        (folder / sub).mkdir()
        for name, blob in source.items():
            (folder / sub / name).write_bytes(blob)
    assert run_script(folder / "ledger.jsonl").returncode == 0
    (folder / "snapshots" / "2.json").write_bytes(b"tampered")
    broken = run_script(folder / "ledger.jsonl")
    assert broken.returncode == 1 and "FAIL snapshots: seq 2" in broken.stdout
    # An explicit snapshots directory is used instead of the sibling one.
    fixed = run_script(folder / "ledger.jsonl", "--snapshots", FROZEN_SNAPSHOT_DIR)
    assert fixed.returncode == 0, fixed.stdout
    # An explicit directory that does not exist is unusable input.
    assert run_script(folder / "ledger.jsonl", "--proofs", tmp_path / "nope").returncode == 2


# --- 6. stdlib only ------------------------------------------------------------------------


def imported_roots(source: str) -> set[str]:
    import ast

    roots: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative imports are not allowed"
            roots.add((node.module or "").split(".")[0])
    return roots


def test_stdlib_only_scan_catches_a_planted_violation() -> None:
    planted = "import json\nfrom nowcaster.ledger import canonical\nimport requests\n"
    assert imported_roots(planted) == {"json", "nowcaster", "requests"}
    assert imported_roots(planted) - set(sys.stdlib_module_names) == {"nowcaster", "requests"}


def test_the_verifier_imports_only_the_standard_library() -> None:
    source = SCRIPT.read_text("utf-8")
    roots = imported_roots(source)
    assert roots, "the scan found no imports at all"
    assert roots <= set(sys.stdlib_module_names), roots - set(sys.stdlib_module_names)
    assert not roots & {"nowcaster", "calledit_data"}
    assert source.startswith('"""') and "calledit-ledger-v1" in source.split('"""')[1]


def test_the_verifier_runs_with_the_repo_packages_unavailable() -> None:
    code = (
        "import sys, runpy\n"
        "sys.modules['nowcaster'] = None\n"
        "sys.modules['calledit_data'] = None\n"
        f"sys.argv = ['verify_ledger.py', {str(FROZEN_LEDGER)!r}]\n"
        f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr


# --- 7. every byte -------------------------------------------------------------------------


def _flipped(data: bytes, index: int) -> bytes:
    out = bytearray(data)
    out[index] ^= 0x01
    return bytes(out)


def test_every_single_byte_flip_is_noticed() -> None:
    ledger = FROZEN_LEDGER.read_bytes()
    snapshots = frozen_snapshots()
    proofs = frozen_proofs()
    assert verifier.verify_bytes(ledger, snapshots, proofs) == []
    missed: list[str] = []
    for index in range(len(ledger)):
        if not verifier.verify_bytes(_flipped(ledger, index), snapshots, proofs):
            missed.append(f"ledger byte {index}")
    for name, blob in snapshots.items():
        for index in range(len(blob)):
            changed = {**snapshots, name: _flipped(blob, index)}
            if not verifier.verify_bytes(ledger, changed, proofs):
                missed.append(f"snapshot {name} byte {index}")
    for name, blob in proofs.items():
        for index in range(65):
            changed = {**proofs, name: _flipped(blob, index)}
            if not verifier.verify_bytes(ledger, snapshots, changed):
                missed.append(f"proof {name} byte {index}")
    assert missed == []


# --- 8. truncation, reordering, unchained append ------------------------------------------


def test_deleting_the_last_line_while_keeping_its_proof_fails() -> None:
    truncated = _join(frozen_lines()[:-1])
    problems = verifier.verify_bytes(truncated, frozen_snapshots(), frozen_proofs())
    assert any(p.startswith("proofs:") and "beyond" in p for p in problems), problems


def test_swapping_two_lines_fails() -> None:
    swapped = _join(_swap(frozen_lines(), 2, 3))
    assert verifier.verify_bytes(swapped, frozen_snapshots(), frozen_proofs())


def test_appending_an_unchained_line_fails() -> None:
    lines = frozen_lines()
    unchained = canonicalize(
        {**json.loads(lines[-1]), "seq": str(len(lines)), "prev_hash": "d" * 64}
    ).encode("ascii")
    problems = verifier.verify_bytes(
        _join([*lines, unchained]), frozen_snapshots(), frozen_proofs()
    )
    assert any(p.startswith("prev_hash:") and f"seq {len(lines)}" in p for p in problems)
