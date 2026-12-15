"""Read the attestations inside an OpenTimestamps detached proof, offline and stdlib-only.

The paper prints what a proof file itself claims ("Bitcoin attestation at block N", or only
pending calendar attestations). It does not verify the proof against Bitcoin: that is the job of
``ots verify`` and ``scripts/ots_explorer_check.py`` (PREREGISTRATION.md section 11), and the site
says so wherever it shows a badge.

Format (python-opentimestamps ``DetachedTimestampFile`` / ``Timestamp``):
header = magic(31) + varuint version(1) + op tag 0x08 (sha256) + 32-byte digest, then a
timestamp tree: a sequence of 0xff-prefixed branches ending in one final branch, where a branch
is either 0x00 + attestation, or an op tag (+ varbytes argument for binary ops) + a sub-tree.
An attestation is an 8-byte type tag + varbytes payload; the Bitcoin payload is a varuint height.
"""

from __future__ import annotations

from dataclasses import dataclass

MAGIC = b"\x00OpenTimestamps\x00\x00Proof\x00\xbf\x89\xe2\xe8\x84\xe8\x92\x94"
BITCOIN_TAG = bytes.fromhex("0588960d73d71901")
PENDING_TAG = bytes.fromhex("83dfe30d2ef90c8e")
UNARY_OPS = {0x02, 0x03, 0x08, 0x67, 0xF2, 0xF3}  # sha1, ripemd160, sha256, keccak256, rev, hexlify
BINARY_OPS = {0xF0, 0xF1}  # append, prepend
MAX_DEPTH = 256


class ProofFormatError(ValueError):
    """The bytes are not a readable OpenTimestamps detached proof."""


@dataclass(frozen=True)
class Attestations:
    digest: str
    bitcoin_heights: tuple[int, ...]
    pending_calendars: tuple[str, ...]


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def byte(self) -> int:
        if self.pos >= len(self.data):
            raise ProofFormatError("truncated proof")
        value = self.data[self.pos]
        self.pos += 1
        return value

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise ProofFormatError("truncated proof")
        chunk = self.data[self.pos : self.pos + n]
        self.pos += n
        return chunk

    def varuint(self) -> int:
        value, shift = 0, 0
        while True:
            b = self.byte()
            value |= (b & 0x7F) << shift
            if not b & 0x80:
                return value
            shift += 7
            if shift > 63:
                raise ProofFormatError("varuint too long")

    def varbytes(self, limit: int = 8192) -> bytes:
        n = self.varuint()
        if n > limit:
            raise ProofFormatError("varbytes too long")
        return self.take(n)


def read_attestations(blob: bytes) -> Attestations:
    r = _Reader(blob)
    if r.take(len(MAGIC)) != MAGIC:
        raise ProofFormatError("not an OpenTimestamps proof")
    if r.varuint() != 1:
        raise ProofFormatError("unsupported proof version")
    if r.byte() != 0x08:
        raise ProofFormatError("file hash is not SHA-256")
    digest = r.take(32).hex()
    heights: list[int] = []
    pending: list[str] = []

    def branch(tag: int, depth: int) -> None:
        if tag == 0x00:
            kind = r.take(8)
            payload = r.varbytes()
            if kind == BITCOIN_TAG:
                heights.append(_Reader(payload).varuint())
            elif kind == PENDING_TAG:
                pending.append(_Reader(payload).varbytes(1000).decode("ascii", "replace"))
            return
        if tag in BINARY_OPS:
            r.varbytes(4096)
        elif tag not in UNARY_OPS:
            raise ProofFormatError(f"unknown op tag 0x{tag:02x}")
        tree(depth + 1)

    def tree(depth: int) -> None:
        if depth > MAX_DEPTH:
            raise ProofFormatError("proof tree too deep")
        tag = r.byte()
        while tag == 0xFF:
            branch(r.byte(), depth)
            tag = r.byte()
        branch(tag, depth)

    tree(0)
    return Attestations(digest, tuple(sorted(set(heights))), tuple(sorted(set(pending))))
