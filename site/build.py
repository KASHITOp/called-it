#!/usr/bin/env python3
"""Build the CALLED IT. public paper: a static site baked from the repository's record.

    uv run python site/build.py --out _site [--root .]

It READS ledger/ledger.jsonl, ledger/snapshots, ledger/proofs, PREREGISTRATION.md,
config/universe.toml, data/seed/quarterly_revenue.csv, data/actuals/*.csv and site/facts.toml,
and WRITES only the --out directory. It never writes to the repository and predicts nothing.
Grades come from nowcaster.actuals and only from verified rows; with none, every grade reads
AWAITING RESULTS. A row marked verified that cannot be used stops the build, so the paper that is
already online stays up and no wrong grade is ever printed.

Rules the build keeps (tested in tests/site/):
- deterministic: no clock, no randomness, sorted inputs; the same inputs give the same bytes;
- provenance: every rendered digit sits inside an element carrying data-src and data-ts (a
  ledger line, a file + SHA-256, or a dated fact), or inside a literal code element;
- no lookahead: the paper shows only what the ledger holds, and the official call is only
  derived (at build time) once a verified actual with its reveal time exists.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

from nowcaster.actuals import (
    ACTUALS_FILE,
    CALLED_IT,
    FLAG_BEFORE_EPR,
    FLAG_LATE,
    MISSED,
    NO_OFFICIAL_CALL,
    RESTATEMENTS_FILE,
    REVEALS_FILE,
    Actual,
    ActualsError,
    GradedCall,
    grade_book,
    load_actuals,
)
from nowcaster.grading import BAND as CALLED_BAND
from nowcaster.official import load_ledger
from nowcaster.universe import load_universe

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ots_read import ProofFormatError, read_attestations

SITE_DIR = Path(__file__).resolve().parent
IST = timezone(timedelta(hours=5, minutes=30))
REPO_URL = "https://github.com/KASHITOp/called-it"
BLOB_URL = f"{REPO_URL}/blob/main"
NICK = {"DMART": "DMart", "TITAN": "Titan", "ETERNAL": "Eternal"}
BACKTEST_FILE = "data/backtest/phase3_summary.json"


def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- provenance ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Src:
    """Where a number comes from and when it was true."""

    src: str
    ts: str
    sha: str = ""
    href: str = ""

    def attrs(self) -> str:
        parts = [f'data-src="{esc(self.src)}"', f'data-ts="{esc(self.ts)}"']
        if self.sha:
            parts.append(f'data-sha256="{esc(self.sha)}"')
        tip = f"Source: {self.src}. As of {self.ts}."
        if self.sha:
            tip += f" SHA-256 {self.sha}."
        parts.append(f'title="{esc(tip)}"')
        return " ".join(parts)


def n(text: object, src: Src, cls: str = "n", tag: str = "span") -> str:
    """A number (or any text with digits) wrapped in its provenance."""
    klass = f' class="{cls}"' if cls else ""
    return f"<{tag}{klass} {src.attrs()}>{esc(text)}</{tag}>"


def lit(text: str, tag: str = "code") -> str:
    """Literal text (commands, file names) that is not a figure."""
    return f"<{tag} data-literal>{esc(text)}</{tag}>"


# --- formatting ----------------------------------------------------------------------------


def parse_ts(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def fmt_day(value: str) -> str:
    d = parse_ts(value)
    return f"{d.day} {d:%b %Y}"


def fmt_utc(value: str, seconds: bool = False) -> str:
    d = parse_ts(value)
    clock = d.strftime("%H:%M:%S" if seconds else "%H:%M")
    return f"{d.day} {d:%b %Y}, {clock} UTC"


def fmt_ist(value: str) -> str:
    d = parse_ts(value).astimezone(IST)
    return f"{d.day} {d:%b %Y}, {d:%H:%M} IST"


def fmt_date(value: str) -> str:
    d = datetime.strptime(value, "%Y-%m-%d")
    return f"{d.day} {d:%b %Y}"


def fmt_q(value: str) -> str:
    m = re.fullmatch(r"(Q[1-4])(FY\d\d)", value)
    return f"{m.group(1)} {m.group(2)}" if m else value


def inr(value: str | Decimal) -> str:
    """Indian digit grouping, two decimals: 123456.7 -> 1,23,456.70."""
    d = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    sign = "-" if d < 0 else ""
    whole, frac = f"{abs(d):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return f"{sign}{whole}.{frac}"


def pct(value: Decimal) -> str:
    return f"{(value * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_EVEN)}%"


# --- inputs --------------------------------------------------------------------------------


@dataclass
class Record:
    seq: int
    raw: bytes
    hash: str
    data: dict

    @property
    def kind(self) -> str:
        return self.data.get("record_kind", "unknown")

    @property
    def label(self) -> str:
        if self.kind == "prediction":
            return self.data.get("lock_kind", "prediction")
        return self.kind

    @property
    def ts(self) -> str:
        for key in ("locked_at", "recorded_at", "attempted_at"):
            if key in self.data:
                return self.data[key]
        return "unknown"

    @property
    def src(self) -> Src:
        return Src(
            f"ledger/ledger.jsonl, seq {self.seq}",
            self.ts,
            self.hash,
            "ledger/ledger.jsonl",
        )


@dataclass
class Proof:
    seq: int
    name: str
    blob: bytes
    heights: tuple[int, ...] = ()
    pending: tuple[str, ...] = ()
    readable: bool = True


@dataclass
class Inputs:
    root: Path
    ledger_bytes: bytes
    records: list[Record]
    snapshots: dict[str, bytes]
    proofs: dict[int, Proof]
    prereg: bytes
    universe_bytes: bytes
    universe: dict
    seed_bytes: bytes
    seed_rows: list[dict]
    graded: tuple[GradedCall, ...]
    facts: dict[str, dict]
    backtest: dict
    files: dict[str, bytes] = field(default_factory=dict)

    def file_src(self, rel: str, ts: str, anchor: str = "") -> Src:
        blob = self.files[rel]
        where = f"{rel}{anchor}"
        return Src(where, ts, sha256(blob), f"{BLOB_URL}/{rel}")

    def fact(self, key: str) -> Src:
        f = self.facts[key]
        return Src(f["src"], f["ts"], "", f.get("url", ""))


def load(root: Path) -> Inputs:
    ledger_bytes = (root / "ledger" / "ledger.jsonl").read_bytes()
    records = []
    for seq, raw in enumerate(ledger_bytes.split(b"\n")[:-1]):
        records.append(Record(seq, raw, sha256(raw), json.loads(raw.decode("ascii"))))
    snapshots = {
        p.name: p.read_bytes() for p in sorted((root / "ledger" / "snapshots").glob("*.json"))
    }
    proofs: dict[int, Proof] = {}
    for p in sorted((root / "ledger" / "proofs").glob("*.ots")):
        m = re.fullmatch(r"(0|[1-9][0-9]*)\.ots", p.name)
        if not m:
            continue
        proof = Proof(int(m.group(1)), p.name, p.read_bytes())
        try:
            att = read_attestations(proof.blob)
            proof.heights, proof.pending = att.bitcoin_heights, att.pending_calendars
        except ProofFormatError:
            proof.readable = False
        proofs[proof.seq] = proof
    files = {}
    for rel in (
        "PREREGISTRATION.md",
        "config/universe.toml",
        "data/seed/quarterly_revenue.csv",
        ACTUALS_FILE,
        RESTATEMENTS_FILE,
        REVEALS_FILE,
        BACKTEST_FILE,
        "ledger/ledger.jsonl",
    ):
        files[rel] = (root / rel).read_bytes()
    seed_rows = list(csv.DictReader(io.StringIO(files["data/seed/quarterly_revenue.csv"].decode())))
    offsets = {
        c.ticker: c.reveal_offset_days
        for c in load_universe(root / "config" / "universe.toml").enabled()
    }
    book = load_actuals(root, offsets)
    # The chain is re-verified before anything is graded from it.
    graded = (
        grade_book(load_ledger(root / "ledger" / "ledger.jsonl"), book, offsets)
        if book.actuals
        else ()
    )
    facts_doc = tomllib.loads((SITE_DIR / "facts.toml").read_text(encoding="utf-8"))
    return Inputs(
        root=root,
        ledger_bytes=ledger_bytes,
        records=records,
        snapshots=snapshots,
        proofs=proofs,
        prereg=files["PREREGISTRATION.md"],
        universe_bytes=files["config/universe.toml"],
        universe=tomllib.loads(files["config/universe.toml"].decode()),
        seed_bytes=files["data/seed/quarterly_revenue.csv"],
        seed_rows=seed_rows,
        graded=graded,
        facts={f["id"]: f for f in facts_doc["facts"]},
        backtest=json.loads(files[BACKTEST_FILE].decode("utf-8")),
        files=files,
    )


# --- derived state (all at build time, all from the files) ---------------------------------


def companies(inp: Inputs) -> list[dict]:
    return [c for c in inp.universe["companies"] if c.get("enabled")]


def locks_for(inp: Inputs, ticker: str) -> list[Record]:
    return [
        r for r in inp.records if r.kind in ("prediction", "gap") and r.data.get("ticker") == ticker
    ]


def latest(inp: Inputs, ticker: str) -> Record | None:
    found = locks_for(inp, ticker)
    return found[-1] if found else None


def rules_record(inp: Inputs) -> Record:
    return [r for r in inp.records if r.kind == "rules"][-1]


@dataclass(frozen=True)
class Coverage:
    state: str  # "block", "covered", "pending", "unstamped"
    height: int | None = None
    proof_seq: int | None = None


def coverage(inp: Inputs, seq: int) -> Coverage:
    own = inp.proofs.get(seq)
    if own and own.heights:
        return Coverage("block", own.heights[0], seq)
    later = [p for s, p in sorted(inp.proofs.items()) if s > seq and p.heights]
    if later:
        return Coverage("covered", later[0].heights[0], later[0].seq)
    if own:
        return Coverage("pending", None, seq)
    return Coverage("unstamped")


def grade_for(inp: Inputs, ticker: str, quarter: str | None) -> GradedCall | None:
    return next((g for g in inp.graded if g.key == (ticker, quarter)), None)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def actual_src(inp: Inputs, actual: Actual) -> Src:
    return Src(
        f"{actual.file}, row {actual.row} ({actual.source_url})",
        iso(actual.available_at),
        sha256(inp.files[actual.file]),
    )


def error_src(inp: Inputs, g: GradedCall, seq: int) -> Src:
    return Src(
        f"computed at build time from ledger seq {seq} and {g.actual.file} row {g.actual.row}",
        iso(g.actual.available_at),
        sha256(inp.files[g.actual.file]),
    )


def report_day(actual: Actual) -> str:
    d = actual.available_at.astimezone(IST)
    return f"{d.day} {d:%b %Y}"


VERDICT_CLS = {CALLED_IT: "called", MISSED: "missed", NO_OFFICIAL_CALL: "missed"}


def verdict_stamp(g: GradedCall) -> str:
    return (
        f'<p class="stamp stamp--{VERDICT_CLS[g.verdict]} stamp--inline">'
        f"{esc(g.verdict if g.verdict != NO_OFFICIAL_CALL else 'No official call')}</p>"
    )


def error_html(inp: Inputs, g: GradedCall) -> str:
    """|error| to 2 decimals plus the direction, e.g. 11.11% over."""
    src = error_src(inp, g, g.call.official.seq)
    if g.grade.direction == "exact":
        return f"{n(pct(g.grade.abs_error), src)}, exact"
    return f"{n(pct(g.grade.abs_error), src)} {g.grade.direction}"


# --- page frame ----------------------------------------------------------------------------

NAV = [
    ("index.html", "Front page"),
    ("what-is-this.html", "What is this?"),
    ("ledger.html", "The Ledger"),
    ("verify.html", "Verify it yourself"),
    ("rules.html", "The Rules"),
    ("desk-dmart.html", "DMart desk"),
    ("desk-titan.html", "Titan desk"),
    ("desk-eternal.html", "Eternal desk"),
    ("grading.html", "Grading"),
    ("backtest.html", "Backtest"),
    ("corrections.html", "Corrections"),
    ("about.html", "About"),
]

SITE_URL = "https://kashitop.github.io/called-it/"

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'"
)


def page(
    inp: Inputs, slug: str, title: str, desc: str, body: str, scripts: tuple[str, ...] = ()
) -> str:
    head = inp.records[-1]
    current = ' aria-current="page"'
    nav = "".join(
        f'<li><a href="{href}"{current if href == slug else ""}>{esc(label)}</a></li>'
        for href, label in NAV
    )
    script_tags = "".join(f'<script type="module" src="{s}"></script>' for s in scripts)
    return f"""<!doctype html>
<html lang="en-IN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="no-referrer">
<meta name="color-scheme" content="light">
<meta name="description" content="{esc(desc)}">
<title>{esc(title)} | CALLED IT.</title>
<link rel="stylesheet" href="static/paper.css">
<link rel="icon" href="static/favicon.svg" type="image/svg+xml">
{script_tags}
</head>
<body>
<a class="skip" href="#main">Skip to the news</a>
<header class="masthead">
<div class="ears">
<p class="ear">Edition of {n(fmt_day(head.ts), head.src)}</p>
<p class="ear ear--right">Ledger head: {n(f"seq {head.seq}", head.src)}</p>
</div>
<p class="nameplate"><a href="index.html">CALLED IT.</a></p>
<p class="motto">We print the revenue before the company does, then we grade ourselves in public.</p>
<nav aria-label="Sections"><ul class="nav">{nav}</ul></nav>
</header>
<p class="strap">New here? <a href="what-is-this.html">What is this &#8594;</a></p>
<main id="main">
{body}
</main>
<footer class="colophon">
<p><strong>Not investment advice.</strong> A research and education project: revenue nowcasts only. No buy or sell calls, no price targets, no recommendations, and nothing here should be read as one.</p>
<p>This paper reads the ledger and never writes it. Every figure links to the ledger line or file it came from; hover or long-press a figure for its source. Code, ledger and proofs: <a href="{REPO_URL}">the repository on GitHub</a>.</p>
</footer>
</body>
</html>
"""


# --- shared pieces -------------------------------------------------------------------------


def stamp(rec: Record, extra: str = "") -> str:
    return (
        f'<div class="stamp" role="img" aria-label="Locked, ledger seq {rec.seq}, hash {rec.hash[:12]}">'
        f'<span class="stamp__word">Locked</span>'
        f'<span class="stamp__line">{n(f"seq {rec.seq}", rec.src)}</span>'
        f'<span class="stamp__line stamp__hash">{n(rec.hash[:12], rec.src)}</span>{extra}</div>'
    )


def lead_verdict(inp: Inputs, g: GradedCall, rec: Record) -> str:
    """The lead stamp once the company has reported: same mark, same size, the verdict on it."""
    word = "Called it" if g.verdict == CALLED_IT else "Missed"
    cls = " stamp--called" if g.verdict == CALLED_IT else ""
    return (
        f'<div class="stamp{cls}" role="img" aria-label="{word}, ledger seq {rec.seq}">'
        f'<span class="stamp__word">{word}</span>'
        f'<span class="stamp__line">{error_html(inp, g)}</span>'
        f'<span class="stamp__line">{n(f"seq {rec.seq}", rec.src)}</span></div>'
    )


def seal(inp: Inputs, rec: Record) -> str:
    cov = coverage(inp, rec.seq)
    if cov.state in ("block", "covered"):
        proof = inp.proofs[cov.proof_seq]
        psrc = Src(
            f"ledger/proofs/{proof.name} (Bitcoin attestation read from the proof file)",
            inp.records[proof.seq].ts,
            sha256(proof.blob),
        )
        where = (
            "" if cov.state == "block" else f" via the proof of {n(f'seq {cov.proof_seq}', psrc)}"
        )
        return (
            f'<p class="seal"><span class="seal__mark" aria-hidden="true"></span>'
            f"Signed on Bitcoin: block {n(f'{cov.height:,}', psrc)}{where}. "
            f'<a href="ledger/proofs/{proof.name}">Proof file</a></p>'
        )
    if cov.state == "pending":
        return '<p class="seal seal--pending"><span class="seal__mark" aria-hidden="true"></span>Proof pending: submitted, waiting for a Bitcoin block.</p>'
    return '<p class="seal seal--pending"><span class="seal__mark" aria-hidden="true"></span>Proof pending: not stamped yet, pinned by git history until the next proof.</p>'


def time_pair(value: str, src: Src) -> str:
    return (
        f'<time datetime="{esc(value)}">{n(fmt_utc(value), src)}</time> '
        f'<span class="ist">({n(fmt_ist(value), src)})</span>'
    )


def countdown(value: str, src: Src) -> str:
    return (
        f'<span class="reveal"><time datetime="{esc(value)}">{n(fmt_ist(value), src)}</time>'
        f' <span class="countdown" data-target="{esc(value)}"></span></span>'
    )


def rule_box(inp: Inputs) -> str:
    rsrc = inp.file_src("PREREGISTRATION.md", rules_record(inp).ts, "#9-grading")
    return f"""<section class="box box--rule" aria-labelledby="rule-h">
<h2 id="rule-h">The rule we grade ourselves by</h2>
<p>A call is <strong>CALLED IT</strong> when its error is within {n("3%", rsrc)} of the first-reported consolidated revenue from operations, either way. Anything else is <strong>MISSED</strong>, with the size and direction printed next to it.</p>
<p class="small">An error of exactly {n("3%", rsrc)} counts as called. The band is never widened for anyone, including Titan and its gold bars. From the preregistration, hashed into the ledger before the first call.</p>
</section>"""


def scoreboard(inp: Inputs) -> str:
    gs = inp.graded
    if not gs:
        return """<section class="box box--score" aria-labelledby="score-h">
<h2 id="score-h">Scoreboard</h2>
<p class="stamp stamp--pending stamp--inline">Pending</p>
<p>No company has reported yet, so there is nothing to score. This box stays blank until the first real number arrives. We are not going to tell you how good we are before we know.</p>
<p><a href="grading.html">The grading page</a></p>
</section>"""
    asrc = inp.file_src(ACTUALS_FILE, iso(max(g.actual.available_at for g in gs)))
    called = sum(g.verdict == CALLED_IT for g in gs)
    missed = len(gs) - called
    return f"""<section class="box box--score" aria-labelledby="score-h">
<h2 id="score-h">Scoreboard</h2>
<p class="score">Called it: {n(called, asrc)}. Missed: {n(missed, asrc)}.</p>
<p class="small">Official calls only. A company we had no valid call for counts as missed.</p>
<p><a href="grading.html">Every grade, with its working</a></p>
</section>"""


def bt_src(inp: Inputs) -> Src:
    """Provenance of every backtest figure: the summary file, its hash and the day it was copied."""
    return inp.file_src(BACKTEST_FILE, inp.backtest["recorded_on"])


def hit_rate(hits: int, folds: int) -> str:
    return pct(Decimal(hits) / Decimal(folds))


def backtest_box(inp: Inputs, heading: str = "h2") -> str:
    bt, src = inp.backtest, bt_src(inp)
    t = bt["totals"]
    worst = min(
        bt["companies"], key=lambda c: (Decimal(c["baseline_hits"]) / c["folds"], c["ticker"])
    )
    return f"""<section class="box box--backtest" aria-labelledby="bt-h">
<{heading} id="bt-h">How good is the baseline? (backtest)</{heading}>
<p class="stamp stamp--pending stamp--inline">Backtest, not live</p>
<p>Replayed on {n(t["folds"], src)} past quarters, the baseline landed within {n(bt["within_band"], src)} on {n(t["baseline_hits"], src)} ({n(hit_rate(t["baseline_hits"], t["folds"]), src)}), with a mean error of {n(t["baseline_mape_pct"] + "%", src)}. {esc(NICK[worst["ticker"]])} managed {n(worst["baseline_hits"], src)} of {n(worst["folds"], src)}: bullion swings.</p>
<p>So expect roughly a coin flip per call this quarter. {esc(NICK[worst["ticker"]])} is the likeliest miss.</p>
<p><a href="backtest.html">The full backtest, with its working</a></p>
</section>"""


def corrections_items(inp: Inputs) -> list[str]:
    missed = inp.fact("missed_weekly_2026_12_08")
    enabled = inp.fact("locks_enabled")
    preds = [r for r in inp.records if r.kind == "prediction"]
    versions = sorted({r.data["model_version"] for r in preds})
    vsrc = preds[-1].src if preds else rules_record(inp).src
    bsrc, bt = bt_src(inp), inp.backtest
    quarters = sorted({r.data["fiscal_quarter"] for r in preds})
    qtext = ", ".join(n(fmt_q(q), vsrc) for q in quarters) or "this quarter"
    vtext = ", ".join(n(v, vsrc) for v in versions) or "none"
    return [
        f"""<li><strong>We missed a weekly lock.</strong> The weekly lock due on Tuesday {n(inp.facts["missed_weekly_2026_12_08"]["due"], missed)} never ran: go-live slipped by a week and the lock switch was still off, so the run was <a href="{esc(missed.href)}">skipped</a>. Locks have been on since {n(inp.facts["locks_enabled"]["when"], enabled)}. That week is gone. We do not backfill, because a lock made later is not a lock made then.</li>""",
        f"""<li><strong>Baseline only, for now.</strong> Every call for {qtext} in the ledger was made by the naive baseline ({vtext}): last year's quarter grown by the trailing trend. No model has made a live call, so there is no interval on any of them. The baseline is the yardstick a model must beat later, in public.</li>""",
        f"""<li><strong>Our model lost to our baseline. We&#8217;re publishing that.</strong> Replayed on {n(bt["totals"]["folds"], bsrc)} past quarters, {n("ridge v1", bsrc, "")} landed within {n(bt["within_band"], bsrc)} on {n(bt["totals"]["ridge_v1_hits"], bsrc)}, against {n(bt["totals"]["baseline_hits"], bsrc)} for the baseline, and its mean error was {n(bt["totals"]["ridge_v1_mape_pct"] + "%", bsrc)} against {n(bt["totals"]["baseline_mape_pct"] + "%", bsrc)}. It makes no live calls. This replaces our earlier line that ridge had never been tested: the revenue history has since grown enough to hold out folds. <a href="backtest.html">The backtest</a>.</li>""",
        """<li><strong>Not investment advice.</strong> These are revenue nowcasts for research and education. No buy or sell calls, no price targets, no recommendations.</li>""",
    ]


def corrections_box(inp: Inputs, heading: str = "h2") -> str:
    items = "".join(corrections_items(inp))
    return f"""<section class="box box--corrections" aria-labelledby="corr-h">
<{heading} id="corr-h">Corrections and disclosures</{heading}>
<ul class="corrections">{items}</ul>
</section>"""


# --- pages ---------------------------------------------------------------------------------


def company_name(inp: Inputs, ticker: str) -> str:
    for c in inp.universe["companies"]:
        if c["ticker"] == ticker:
            return c["name"]
    return ticker


def call_card(inp: Inputs, ticker: str, heading: str = "h2") -> str:
    rec = latest(inp, ticker)
    slug = f"desk-{ticker.lower()}.html"
    name = company_name(inp, ticker)
    g = grade_for(inp, ticker, rec.data["fiscal_quarter"]) if rec else None
    if g is not None and g.call.official is not None:
        rec = inp.records[g.call.official.seq]  # once graded, the card shows the official call
    if rec is None:
        return f"""<article class="desk-card"><{heading}><a href="{slug}">{esc(name)}</a></{heading}>
<p>No lock in the ledger yet. Nothing is printed until something is locked.</p></article>"""
    d, src = rec.data, rec.src
    outcome, when = "", ""
    if g is not None:
        asrc = actual_src(inp, g.actual)
        outcome = verdict_stamp(g)
        when = (
            f"<dt>They reported</dt><dd>&#8377;{n(inr(g.actual.revenue_cr), asrc)} crore, "
            f"{n(report_day(g.actual), asrc)}</dd>"
        )
        if g.grade is not None:
            when += f"<dt>Error</dt><dd>{error_html(inp, g)}</dd>"
    if rec.kind == "gap":
        return f"""<article class="desk-card desk-card--gap">
<p class="company"><a href="{slug}">{esc(name)}</a></p>
<{heading} class="card-h">No number. A gap, on the record.</{heading}>
{outcome}<p>The baseline refused to call {n(fmt_q(d["fiscal_quarter"]), src)}: <code>{esc(d["reason_code"])}</code>. A gap is not a lock, and we print it so you can see we did not quietly skip a week.</p>
<dl class="facts">{when}<dt>Recorded</dt><dd>{time_pair(d["attempted_at"], src)}</dd>
<dt>Ledger</dt><dd>{n(f"seq {rec.seq}", src)}, hash <span class="hash">{n(rec.hash[:16], src)}</span></dd></dl>
{seal(inp, rec)}</article>"""
    labels = d.get("labels", "none")
    label_html = (
        f'<p class="label-warn">Label on the record: <em>{esc(labels)}</em>.</p>'
        if labels != "none"
        else ""
    )
    method = {
        "ttm_yoy": "trailing-year growth",
        "break_single_pair": "single-pair growth across a reporting break",
    }.get(d["baseline_method"], d["baseline_method"])
    if g is None:
        when = (
            f"<dt>Reveal</dt><dd>not before {countdown(d['earliest_plausible_reveal'], src)}</dd>"
        )
    return f"""<article class="desk-card">
<p class="company"><a href="{slug}">{esc(name)}</a></p>
<{heading} class="card-h">&#8377;{n(inr(d["point_inr_cr"]), src)} <span class="unit">crore</span></{heading}>
{outcome}<p class="deck">Consolidated revenue from operations for {n(fmt_q(d["fiscal_quarter"]), src)}, called by the baseline using {esc(method)} of {n(pct(Decimal(d["growth"])), src)}.</p>
{label_html}
<dl class="facts">
<dt>Locked</dt><dd>{time_pair(d["locked_at"], src)}</dd>
<dt>Kind</dt><dd>{esc(rec.label)} lock</dd>
<dt>Ledger</dt><dd>{n(f"seq {rec.seq}", src)}, hash <span class="hash">{n(rec.hash[:16], src)}</span></dd>
{when}
<dt>Interval</dt><dd>{esc(d["interval_label"])}</dd>
</dl>
{seal(inp, rec)}
</article>"""


def build_index(inp: Inputs) -> str:
    tickers = sorted(
        (c["ticker"] for c in companies(inp)),
        key=lambda t: (
            latest(inp, t).data.get("earliest_plausible_reveal", "9") if latest(inp, t) else "9",
            t,
        ),
    )
    lead = next(
        (latest(inp, t) for t in tickers if latest(inp, t) and latest(inp, t).kind == "prediction"),
        None,
    )
    # Once companies report, the newest result leads. A company with no official call cannot.
    reported = [
        g
        for t in tickers
        if latest(inp, t)
        and (g := grade_for(inp, t, latest(inp, t).data["fiscal_quarter"]))
        and g.call.official
    ]
    if reported:
        g = max(reported, key=lambda x: (x.actual.available_at, x.actual.ticker))
        lead = inp.records[g.call.official.seq]
        d, asrc = lead.data, actual_src(inp, g.actual)
        lead_html = f"""<section class="lead" aria-labelledby="lead-h">
<div class="lead__text">
<h1 id="lead-h" class="lead-h">WE SAID &#8377;{n(inr(d["point_inr_cr"]), lead.src)} CRORE. THEY SAID &#8377;{n(inr(g.actual.revenue_cr), asrc)}. {esc(g.verdict)}.</h1>
<p class="lead-deck">{esc(company_name(inp, d["ticker"]))} reported its {n(fmt_q(d["fiscal_quarter"]), lead.src)} revenue on {n(report_day(g.actual), asrc)}. Our call was locked on {n(fmt_ist(d["locked_at"]), lead.src)}, before the number was public. We were off by {error_html(inp, g)}. <a href="grading.html">The working</a>.</p>
</div>
{lead_verdict(inp, g, lead)}
</section>"""
    elif lead is not None:
        cov = coverage(inp, lead.seq)
        tail = (
            "ON BITCOIN."
            if cov.state in ("block", "covered")
            else "BITCOIN IS STILL THINKING ABOUT IT."
        )
        d = lead.data
        lead_html = f"""<section class="lead" aria-labelledby="lead-h">
<div class="lead__text">
<h1 id="lead-h" class="lead-h">WE SAID &#8377;{n(inr(d["point_inr_cr"]), lead.src)} CRORE. WE SIGNED IT. {tail}</h1>
<p class="lead-deck">That is our call for {esc(company_name(inp, d["ticker"]))}&#8217;s {n(fmt_q(d["fiscal_quarter"]), lead.src)} revenue, locked on {n(fmt_ist(d["locked_at"]), lead.src)} and chained into a public, append-only ledger. The company has not reported yet. When it does, this paper will print whether we were right, on this page, in the same type size.</p>
</div>
{stamp(lead)}
</section>"""
    else:
        lead_html = """<section class="lead"><h1 class="lead-h">NOTHING LOCKED YET. WE ARE AS SURPRISED AS YOU.</h1></section>"""
    cards = "".join(call_card(inp, t) for t in tickers)
    body = f"""{lead_html}
<div class="front">
<section class="calls" aria-label="Latest locked calls">{cards}</section>
<aside class="rail">
{scoreboard(inp)}
{rule_box(inp)}
{backtest_box(inp)}
{corrections_box(inp)}
</aside>
</div>
<p class="small note">The figures above are the latest lock per company. The official call is the last valid lock before the company reports; it is settled only then. <a href="ledger.html">Every lock, in order</a>.</p>"""
    return page(
        inp,
        "index.html",
        "Front page",
        "Revenue calls printed before the companies report, locked in a hash chain and graded in public.",
        body,
        ("static/countdown.js",),
    )


def build_ledger(inp: Inputs) -> str:
    rows = []
    for rec in reversed(inp.records):
        d, src = rec.data, rec.src
        ticker = d.get("ticker", "")
        company = esc(company_name(inp, ticker)) if ticker else "the paper itself"
        quarter = n(fmt_q(d["fiscal_quarter"]), src) if "fiscal_quarter" in d else "all quarters"
        if rec.kind == "prediction":
            value = f"&#8377;{n(inr(d['point_inr_cr']), src)} crore"
        elif rec.kind == "gap":
            value = f"no number: <code>{esc(d['reason_code'])}</code>"
        elif rec.kind == "rules":
            value = f'the rules: <a href="rules.html">{n(d["rules_id"], src)}</a>'
        else:
            value = esc(rec.kind)
        snap = (
            f'<a href="ledger/snapshots/{rec.seq}.json">snapshot</a>'
            if f"{rec.seq}.json" in inp.snapshots
            else "no snapshot"
        )
        proof = inp.proofs.get(rec.seq)
        proof_html = f'<a href="ledger/proofs/{proof.name}">proof</a>' if proof else "no proof file"
        cov = coverage(inp, rec.seq)
        if cov.state == "covered":
            proof_html += f" (covered by the proof of {n(f'seq {cov.proof_seq}', inp.records[cov.proof_seq].src)})"
        rows.append(f"""<li class="entry entry--{esc(rec.label)}">
<p class="entry__seq">{n(f"seq {rec.seq}", src)}</p>
<p class="entry__kind">{esc(rec.label)}</p>
<p class="entry__what">{company}, {quarter}: {value}</p>
<p class="entry__time">{time_pair(rec.ts, src)}</p>
<p class="entry__chain"><span class="hash">{n(d.get("prev_hash", "")[:12], src)}</span> <span aria-label="then">&#8594;</span> <span class="hash">{n(rec.hash[:12], src)}</span></p>
<p class="entry__links">{snap} &#183; {proof_html}</p>
</li>""")
    head = inp.records[-1]
    gaps = sum(r.kind == "gap" for r in inp.records)
    body = f"""<section class="page-head">
<h1>The Ledger</h1>
<p class="lead-deck">Every record from the first to the latest, newest on top. Each line carries the hash of the line before it, so changing any old line breaks every line after it. There are {n(len(inp.records), head.src)} records; the head is {n(f"seq {head.seq}", head.src)}.</p>
<p>Kinds: <em>rules</em> (the preregistered rules, hashed), <em>dispatch</em>, <em>weekly</em> and <em>final</em> (locked calls, by how the lock was started), and <em>gap</em> (the baseline refused and said why). Gaps so far: {n(gaps, head.src)}. <strong>A gap is not a lock.</strong> A refused run (wrong time, stale rules, a reveal already known) appends nothing at all; its trace is the public Actions log, not this page.</p>
<p><a href="ledger/ledger.jsonl">Download ledger.jsonl</a> and <a href="verify.html">check it yourself</a>.</p>
</section>
<ol class="ledger" reversed>{"".join(rows)}</ol>"""
    return page(
        inp,
        "ledger.html",
        "The Ledger",
        "Every locked record of CALLED IT., newest first, with its hash chain, snapshot and proof.",
        body,
    )


def build_verify(inp: Inputs) -> str:
    head = inp.records[-1]
    proof_seq = max((s for s, p in inp.proofs.items()), default=None)
    proof_cmd = ""
    if proof_seq is not None:
        h = inp.records[proof_seq].hash
        proof_cmd = f"""<p>Then check a proof against Bitcoin (needs the OpenTimestamps client):</p>
<pre data-literal>pip install opentimestamps-client
ots --no-bitcoin verify -d {h} ledger/proofs/{proof_seq}.ots
python scripts/ots_explorer_check.py ledger/proofs/{proof_seq}.ots --digest {h}</pre>
<p class="small">The last command compares the block's merkle root on two public explorers. That trusts those two explorers; trusting nobody needs your own Bitcoin node. We say so in the rules too.</p>"""
    body = f"""<section class="page-head">
<h1>Verify it yourself</h1>
<p class="lead-deck">Do not trust us. Your browser downloads the ledger, recomputes every SHA-256 and walks the chain from the first record to the head, using the same canonical form as our Python verifier. Nothing is sent anywhere.</p>
</section>
<section class="verifier" aria-labelledby="v-h">
<h2 id="v-h">Run the check</h2>
<p><button type="button" id="verify-run" class="button">Verify the published ledger</button>
<button type="button" id="verify-tamper" class="button button--ghost">Change one digit and verify again</button></p>
<p><label for="verify-upload">Or check a ledger.jsonl of your own:</label> <input type="file" id="verify-upload" accept=".jsonl,application/json,text/plain"></p>
<p id="verify-status" class="verdict" role="status" aria-live="polite">Not run yet. The published head is {n(f"seq {head.seq}", head.src)} with hash <span class="hash">{n(head.hash, head.src)}</span>.</p>
<div id="verify-results" hidden>
<table class="ledger-table">
<caption>One row per record, newest first</caption>
<thead><tr><th scope="col">Seq</th><th scope="col">Kind</th><th scope="col">Hash</th><th scope="col">Result</th></tr></thead>
<tbody id="verify-rows"></tbody>
</table>
<h3>Transcript</h3>
<p class="small">A change to one line shows up where the chain breaks: the next line&#8217;s <code>prev_hash</code> no longer matches. Line for line, this is what <code data-literal>scripts/verify_ledger.py</code> prints for the same files.</p>
<pre id="verify-transcript" class="transcript"></pre>
</div>
<noscript><p>The in-browser check needs JavaScript. The commands below need only Python.</p></noscript>
</section>
<section aria-labelledby="cli-h">
<h2 id="cli-h">On your own machine</h2>
<p>The verifier is one file with no dependencies beyond Python. It imports nothing from the code that writes the ledger, so a bug in one cannot hide in the other.</p>
<pre data-literal>git clone {REPO_URL}
cd called-it
python3 scripts/verify_ledger.py ledger/ledger.jsonl --check-rules-files PREREGISTRATION.md config/universe.toml</pre>
{proof_cmd}
</section>"""
    return page(
        inp,
        "verify.html",
        "Verify it yourself",
        "Recompute the CALLED IT. hash chain in your browser, or on your own machine.",
        body,
        ("static/verify.js",),
    )


INLINE_CODE = re.compile(r"`([^`]+)`")


def md_inline(text: str) -> str:
    out, last = [], 0
    for m in INLINE_CODE.finditer(text):
        out.append(esc(text[last : m.start()]))
        out.append(f"<code>{esc(m.group(1))}</code>")
        last = m.end()
    out.append(esc(text[last:]))
    return "".join(out)


def render_markdown(text: str) -> str:
    """Just enough Markdown for PREREGISTRATION.md: headings, bullets, paragraphs, code spans."""
    blocks: list[str] = []
    para: list[str] = []
    items: list[str] = []

    def flush() -> None:
        if para:
            blocks.append(f"<p>{md_inline(' '.join(para))}</p>")
            para.clear()
        if items:
            blocks.append("<ul>" + "".join(f"<li>{md_inline(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for line in text.splitlines():
        if not line.strip():
            flush()
        elif line.startswith("#"):
            flush()
            level = len(line) - len(line.lstrip("#"))
            title = line[level:].strip()
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            tag = min(level + 1, 4)
            blocks.append(f'<h{tag} id="pr-{slug}">{md_inline(title)}</h{tag}>')
        elif line.startswith("- "):
            if para:
                flush()
            items.append(line[2:].strip())
        elif line.startswith("  ") and items:
            items[-1] += " " + line.strip()
        else:
            if items:
                flush()
            para.append(line.strip())
    flush()
    return "\n".join(blocks)


def build_rules(inp: Inputs) -> str:
    rr = rules_record(inp)
    d, src = rr.data, rr.src
    doc_hash, uni_hash = sha256(inp.prereg), sha256(inp.universe_bytes)
    doc_ok, uni_ok = doc_hash == d["document_sha256"], uni_hash == d["universe_sha256"]
    psrc = inp.file_src("PREREGISTRATION.md", rr.ts)
    usrc = inp.file_src("config/universe.toml", rr.ts)

    def match(ok: bool) -> str:
        return (
            '<strong class="pass">match</strong>'
            if ok
            else '<strong class="fail">MISMATCH: new rules record needed</strong>'
        )

    body = f"""<section class="page-head">
<h1>The Rules</h1>
<p class="lead-deck">We wrote the rules down, hashed them and put the hash at the very start of the ledger before making a single call. Every call since is bound to that record. To change a rule we would have to append a new rules record, in public.</p>
</section>
<section aria-labelledby="seq0-h">
<h2 id="seq0-h">The rules record, {n(f"seq {rr.seq}", src)}</h2>
<dl class="facts facts--wide">
<dt>Rules id</dt><dd>{n(d["rules_id"], src)}</dd>
<dt>Recorded</dt><dd>{time_pair(d["recorded_at"], src)}</dd>
<dt>Document</dt><dd>{lit(d["document_path"])} at commit <span class="hash">{n(d["document_git_commit"][:12], src)}</span></dd>
<dt>document_sha256 in the ledger</dt><dd class="hash">{n(d["document_sha256"], src)}</dd>
<dt>SHA-256 of the file published here</dt><dd class="hash">{n(doc_hash, psrc)} {match(doc_ok)}</dd>
<dt>universe_sha256 in the ledger</dt><dd class="hash">{n(d["universe_sha256"], src)}</dd>
<dt>SHA-256 of {lit("config/universe.toml")}</dt><dd class="hash">{n(uni_hash, usrc)} {match(uni_ok)}</dd>
</dl>
<p>Both files are published byte for byte: <a href="rules/PREREGISTRATION.md">PREREGISTRATION.md</a> and <a href="rules/universe.toml">universe.toml</a>. The verifier checks the match again in your browser.</p>
</section>
<section aria-labelledby="base-h">
<h2 id="base-h">The baseline, in plain English</h2>
<p>Model <code data-literal>baseline-sqly@1.0.0</code> is deliberately dumb. It takes the same quarter last year and grows it by how much the company grew over the last four quarters compared with the four before. If any of those eight quarters is missing or unverified, it refuses instead of guessing. For Eternal, whose reported revenue changed meaning when Blinkit started owning its inventory, it uses one pair of quarters across the break and labels the call low confidence. It has no error bars, because it has never been tested out of sample. Its whole job is to be beaten by something smarter, in public, or to embarrass that something.</p>
</section>
<section aria-labelledby="ref-h">
<h2 id="ref-h">When we refuse, and what that leaves behind</h2>
<p>A <em>gap</em> record is appended (visible in the ledger) when the baseline cannot call a company:</p>
<ul>
<li><code>tied_available_at</code>: two versions of one quarter became public at the same instant with different numbers. We will not pick one.</li>
<li><code>missing_seed_quarter</code>: a quarter the baseline needs is not in the verified history.</li>
<li><code>unverified_seed_quarter</code>: every quarter is there, but at least one is not verified against its filing.</li>
<li><code>invalid_base_sum</code>: the number we would divide by is zero or negative, so we divide by nothing.</li>
</ul>
<p>A guard refusal appends <em>nothing</em>; the run log says why:</p>
<ul>
<li><code>quarter_not_started</code>: the quarter has not begun.</li>
<li><code>past_earliest_plausible_reveal</code>: too late; the company may already have reported.</li>
<li><code>reveal_event_known</code>: we already know the reveal date has come.</li>
<li><code>invalid_reveal_event</code>: a stored reveal event makes no sense, so we stop.</li>
<li><code>lock_before_rules</code>: a lock may not predate the rules it is bound to.</li>
</ul>
</section>
<section aria-labelledby="cheat-h">
<h2 id="cheat-h">How we stop ourselves cheating</h2>
<ul>
<li><strong>No lookahead.</strong> Every input carries the instant it became public. A lock can only read inputs that were public strictly before the lock, through one reader that re-checks every row and aborts if one slipped through.</li>
<li><strong>Append-only.</strong> The ledger only grows. The database refuses updates and deletes with triggers, and the file is committed to git and timestamped on Bitcoin, which nobody here can rewrite.</li>
<li><strong>Timestamps we cannot set.</strong> The lock time is read from the clock once per run, on GitHub's machines. There is no option to lock in the past.</li>
<li><strong>The official call is the last valid lock</strong> before the company reports. We cannot pick our best lock afterwards; the rule picks it for us. A company with no valid lock gets NO OFFICIAL CALL, which counts as a miss.</li>
</ul>
</section>
<section class="prereg" aria-labelledby="doc-h" {psrc.attrs()}>
<h2 id="doc-h">The preregistration, as hashed</h2>
<p class="small">Rendered from the exact bytes whose SHA-256 is in {n(f"seq {rr.seq}", src)}. Every figure in it is part of that hashed document.</p>
<div class="doc">{render_markdown(inp.prereg.decode("utf-8"))}</div>
</section>"""
    return page(
        inp,
        "rules.html",
        "The Rules",
        "The preregistered rules of CALLED IT., hashed into the ledger before the first call.",
        body,
    )


def timeline_svg(inp: Inputs, ticker: str) -> str:
    locks = [r for r in locks_for(inp, ticker) if r.kind == "prediction"]
    if not locks:
        return "<p>No locks to chart yet.</p>"
    w, h, pad = 640, 220, 48
    times = [parse_ts(r.data["locked_at"]).timestamp() for r in locks]
    vals = [Decimal(r.data["point_inr_cr"]) for r in locks]
    t0, t1 = min(times), max(times)
    v0, v1 = min(vals), max(vals)
    if t1 == t0:
        t0, t1 = t0 - 86400 * 7, t1 + 86400 * 7
    if v1 == v0:
        v0, v1 = v0 * Decimal("0.9"), v1 * Decimal("1.1")

    def x(t: float) -> float:
        return round(pad + (t - t0) / (t1 - t0) * (w - 2 * pad), 1)

    def y(v: Decimal) -> float:
        return round(float(h - pad - (v - v0) / (v1 - v0) * (h - 2 * pad)), 1)

    pts = [(x(t), y(v), r) for t, v, r in zip(times, vals, locks, strict=True)]
    line = ""
    if len(pts) > 1:
        line = (
            '<polyline class="tl-line" points="' + " ".join(f"{a},{b}" for a, b, _ in pts) + '"/>'
        )
    dots = "".join(
        f'<g {r.src.attrs()}><circle class="tl-dot tl-dot--{esc(r.label)}" cx="{a}" cy="{b}" r="6"/>'
        f'<text class="tl-label" x="{a}" y="{b - 14}" text-anchor="middle">&#8377;{esc(inr(r.data["point_inr_cr"]))}</text>'
        f'<text class="tl-axis" x="{a}" y="{h - pad + 24}" text-anchor="middle">{esc(fmt_day(r.data["locked_at"]))}</text></g>'
        for a, b, r in pts
    )
    title = f"{NICK.get(ticker, ticker)} locks over time"
    chart_src = Src(
        "ledger/ledger.jsonl, seq " + ", ".join(str(r.seq) for r in locks),
        locks[-1].ts,
        sha256(inp.ledger_bytes),
    )
    desc = "; ".join(
        f"seq {r.seq}, {r.label} lock on {fmt_day(r.data['locked_at'])}: Rs {inr(r.data['point_inr_cr'])} crore"
        for r in locks
    )
    return f"""<figure class="chart">
<svg viewBox="0 0 {w} {h}" role="img" aria-labelledby="tl-t-{ticker} tl-d-{ticker}" class="timeline" {chart_src.attrs()}>
<title id="tl-t-{ticker}">{esc(title)}</title><desc id="tl-d-{ticker}">{esc(desc)}</desc>
<line class="tl-base" x1="{pad}" y1="{h - pad}" x2="{w - pad}" y2="{h - pad}"/>
{line}{dots}
</svg>
<figcaption>Each dot is one lock of this quarter&#8217;s call: weekly locks every Tuesday, then the final locks before the reveal. {"One lock so far, so the line is a dot. It grows on Tuesdays." if len(locks) == 1 else "The last valid lock before the company reports becomes the official call."}</figcaption>
</figure>"""


def build_desk(inp: Inputs, company: dict) -> str:
    ticker = company["ticker"]
    usrc = inp.file_src("config/universe.toml", rules_record(inp).ts)
    seed_src_base = inp.files["data/seed/quarterly_revenue.csv"]
    seed_sha = sha256(seed_src_base)
    rows = []
    for index, row in enumerate(inp.seed_rows, start=2):
        if row["ticker"] != ticker:
            continue
        ts = (
            f"{row['results_date']}T18:29:59Z"
            if row["results_at_basis"] == "rule:date_eod_ist"
            else row["results_date"]
        )
        rsrc = Src(
            f"data/seed/quarterly_revenue.csv, row {index} (from the company filing, page {row['page_ref']})",
            ts,
            seed_sha,
        )
        verified = "verified" if row["verified"].strip().upper() == "Y" else "unverified"
        rows.append(f"""<tr {rsrc.attrs()}>
<th scope="row">{esc(fmt_q(row["fiscal_quarter"]))}</th>
<td class="num">{esc(inr(row["revenue_cr"]))}</td>
<td>{esc(fmt_date(row["results_date"]))}</td>
<td><a href="{esc(row["source_url"])}" rel="noopener noreferrer">filing, {esc(row["page_ref"])}</a></td>
<td class="{verified}">{verified}</td>
</tr>""")
    notes = []
    for brk in inp.universe.get("breaks", []):
        if ticker in brk["applies_to"] or "*" in brk["applies_to"]:
            notes.append(
                f'<li><strong><code {usrc.attrs()}>{esc(brk["id"])}</code></strong>: <span {usrc.attrs()}>{esc(brk["source_note"])}</span> <a href="{esc(brk["source_url"])}" rel="noopener noreferrer">Source</a>.</li>'
            )
    label_notes = "".join(
        f"<li>Every call carries the label <em>{esc(lbl)}</em>.</li>"
        for lbl in company.get("labels", [])
    )
    history = [r for r in locks_for(inp, ticker)]
    hist_rows = "".join(
        f"<li>{n(f'seq {r.seq}', r.src)}: {esc(r.label)} lock, "
        + (
            f"&#8377;{n(inr(r.data['point_inr_cr']), r.src)} crore"
            if r.kind == "prediction"
            else f"gap <code>{esc(r.data['reason_code'])}</code>"
        )
        + f", {n(fmt_utc(r.ts), r.src)}</li>"
        for r in reversed(history)
    )
    titan_note = ""
    if ticker == "TITAN":
        titan_note = "<li>Titan&#8217;s reported revenue includes gold-ingot and bullion sales, which can swing a quarter by more than our band for reasons that have nothing to do with jewellery. We accept that rather than adjust it.</li>"
    body = f"""<section class="page-head">
<h1>{esc(company["name"])}</h1>
<p class="lead-deck">The {esc(NICK.get(ticker, ticker))} desk: the latest call, how it got there, and every number it was built from.</p>
<p class="small">Ticker {esc(ticker)}, ISIN {n(company["isin"], usrc)}. Target: consolidated revenue from operations as first reported, in rupees crore.</p>
</section>
<div class="desk">
<div class="desk__main">
{call_card(inp, ticker, "h2")}
<section aria-labelledby="tl-h"><h2 id="tl-h">From weekly lock to final call</h2>
{timeline_svg(inp, ticker)}
<ul class="history">{hist_rows}</ul></section>
<section aria-labelledby="seed-h"><h2 id="seed-h">The history it was built from</h2>
<p>Each quarter copied by hand from the company&#8217;s own results filing, with the page cited and a verified flag. Nothing estimated, nothing interpolated.</p>
<div class="table-wrap"><table class="seed">
<caption>Consolidated revenue from operations, rupees crore, first reported</caption>
<thead><tr><th scope="col">Quarter</th><th scope="col">Revenue</th><th scope="col">Results date</th><th scope="col">Source</th><th scope="col">Check</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div>
<p class="small"><a href="data/quarterly_revenue.csv">Download the seed file</a>.</p>
</section>
</div>
<aside class="rail">
<section class="box" aria-labelledby="notes-h"><h2 id="notes-h">Desk notes</h2>
<ul>{label_notes}{titan_note}{"".join(notes)}
<li {inp.file_src("PREREGISTRATION.md", rules_record(inp).ts, "#7-structural-break-flag").attrs()}>GST 2.0 is flagged, not adjusted: the baseline ignores it and only records that it falls inside the window.</li></ul>
</section>
</aside>
</div>"""
    return page(
        inp,
        f"desk-{ticker.lower()}.html",
        f"{NICK.get(ticker, ticker)} desk",
        f"The {company['name']} desk of CALLED IT.: latest call, lock timeline and verified revenue history.",
        body,
        ("static/countdown.js",),
    )


def build_corrections(inp: Inputs) -> str:
    body = f"""<section class="page-head">
<h1>Corrections</h1>
<p class="lead-deck">What went wrong, what we have not done yet, and what this paper is not. Printed in the same type as everything else.</p>
</section>
{corrections_box(inp)}"""
    return page(
        inp, "corrections.html", "Corrections", "Corrections and disclosures of CALLED IT.", body
    )


def build_backtest(inp: Inputs) -> str:
    bt, src = inp.backtest, bt_src(inp)
    t, v2 = bt["totals"], bt["ridge_v2"]
    commit, report = bt["source_commit"], bt["source_file"]
    worst = min(
        bt["companies"], key=lambda c: (Decimal(c["baseline_hits"]) / c["folds"], c["ticker"])
    )
    rows = "".join(
        f"""<tr><th scope="row">{esc(NICK[c["ticker"]])}</th>
<td class="num">{n(c["folds"], src)}</td>
<td class="num">{n(c["baseline_hits"], src)} of {n(c["folds"], src)} ({n(hit_rate(c["baseline_hits"], c["folds"]), src)})</td>
<td class="num">{n(c["baseline_mape_pct"] + "%", src)}</td>
<td class="num">{n(c["ridge_v1_hits"], src)} of {n(c["folds"], src)}</td>
<td class="num">{n(c["ridge_v1_mape_pct"] + "%", src)}</td></tr>"""
        for c in bt["companies"]
    )
    total_row = f"""<tr class="total"><th scope="row">All three</th>
<td class="num">{n(t["folds"], src)}</td>
<td class="num">{n(t["baseline_hits"], src)} of {n(t["folds"], src)} ({n(hit_rate(t["baseline_hits"], t["folds"]), src)})</td>
<td class="num">{n(t["baseline_mape_pct"] + "%", src)}</td>
<td class="num">{n(t["ridge_v1_hits"], src)} of {n(t["folds"], src)} ({n(hit_rate(t["ridge_v1_hits"], t["folds"]), src)})</td>
<td class="num">{n(t["ridge_v1_mape_pct"] + "%", src)}</td></tr>"""
    worst_name = esc(NICK[worst["ticker"]])
    body = f"""<section class="page-head">
<h1>How good is the baseline? (backtest)</h1>
<p class="lead-deck">We replayed the baseline on quarters that have already been reported, locking each call {n(bt["lock_offset"], src)} before the earliest plausible reveal, which is when our first final lock fires. <strong>This is a backtest, not live results.</strong> Nothing on this page is a locked call or a ledger record, and none of it counts towards our live grades.</p>
<p class="stamp stamp--pending stamp--inline">Backtest, not live</p>
</section>
<section aria-labelledby="bt-base-h">
<h2 id="bt-base-h">The baseline</h2>
<p>Of {n(t["folds"], src)} past quarters, the baseline landed within {n(bt["within_band"], src)} of the first-reported number on {n(t["baseline_hits"], src)} ({n(hit_rate(t["baseline_hits"], t["folds"]), src)}). Its mean absolute error was {n(t["baseline_mape_pct"] + "%", src)}. {worst_name} landed {n(worst["baseline_hits"], src)} of {n(worst["folds"], src)}: its revenue swings with bullion sales, and a naive rule cannot see them coming.</p>
<p><strong>So expect roughly a coin flip per call this quarter. {worst_name} is the likeliest miss.</strong> We are saying so before the calls are graded, not after.</p>
<div class="table-wrap"><table class="seed">
<caption>Backtest, per company: past quarters replayed, hits within {n(bt["within_band"], src)}, and mean absolute error (MAPE)</caption>
<thead><tr><th scope="col">Company</th><th scope="col">Folds</th><th scope="col">Baseline within {n(bt["within_band"], src)}</th><th scope="col">Baseline MAPE</th><th scope="col">{n("Ridge v1", src, "")} within {n(bt["within_band"], src)}</th><th scope="col">{n("Ridge v1", src, "")} MAPE</th></tr></thead>
<tbody>{rows}{total_row}</tbody></table></div>
<p class="small">A fold is one past quarter, predicted with only what was public at the lock time, then graded against the number the company first reported. Small samples: a handful of folds per company is not evidence of skill either way.</p>
</section>
<section aria-labelledby="bt-ridge-h">
<h2 id="bt-ridge-h">{n("Ridge v1", src, "")} lost</h2>
<p>Our first model lost to the baseline on {n(bt["ridge_v1_lost_folds"], src)} of {n(t["folds"], src)} folds: {n(t["ridge_v1_hits"], src)} within {n(bt["within_band"], src)}, and a mean error of {n(t["ridge_v1_mape_pct"] + "%", src)}. It was pooled across companies with no company term, so it predicted Eternal-sized growth for DMart. We published that instead of tuning it until it won.</p>
</section>
<section aria-labelledby="bt-next-h">
<h2 id="bt-next-h">What is next</h2>
<p>{n("Ridge v2", src, "")} is pre-registered in draft as a correction on the baseline, and it has run on nothing. It cannot be scored before about {n(v2["earliest_scoring_quarter"], src)}, because honest point-in-time data takes about two years to accumulate: a signal only counts once we have watched it arrive in real time, quarter after quarter. Until then the baseline is the only thing making live calls.</p>
</section>
<section aria-labelledby="bt-prov-h">
<h2 id="bt-prov-h">Where these figures come from</h2>
<dl class="facts facts--wide">
<dt>Copied from</dt><dd>{lit(report)}, section Real data, at commit <a href="{REPO_URL}/commit/{esc(commit)}">{lit(commit)}</a>. Copied, not recomputed.</dd>
<dt>SHA-256 of that report</dt><dd class="hash">{lit(bt["source_report_sha256"])}</dd>
<dt>This page reads</dt><dd><a href="data/backtest_phase3_summary.json">{lit(BACKTEST_FILE)}</a>, SHA-256 <span class="hash">{lit(src.sha)}</span></dd>
<dt>Lock offset</dt><dd>{n(bt["lock_offset"], src)} before the earliest plausible reveal. Locking {n("96h13m", src)} before gives the same table.</dd>
</dl>
<p class="small">Every figure above carries its source: hover or long-press it. Research and education only; nothing here is a buy or sell call.</p>
</section>"""
    return page(
        inp,
        "backtest.html",
        "Backtest",
        "How good is the CALLED IT. baseline? A labelled backtest on past quarters, with its provenance.",
        body,
    )


FLAG_TEXT = {
    FLAG_BEFORE_EPR: "The number was public before the earliest date we had planned for.",
    FLAG_LATE: "Recorded unusually long after the quarter ended.",
}
HISTORY_WORD = {
    "official": "official call",
    "earlier": "earlier lock",
    "VOID": "VOID, made after the number was public",
    "invalid": "not valid",
}


def history_html(inp: Inputs, g: GradedCall) -> str:
    """Every lock for the quarter, graded (section 9), with VOID ones greyed and never hidden."""
    items = []
    for h in g.history:
        rec = inp.records[h.record.seq]
        head = f"{n(f'seq {rec.seq}', rec.src)}, {n(fmt_utc(rec.ts), rec.src)}: "
        if h.status == "gap":
            items.append(
                f"<li>{head}gap <code>{esc(rec.data['reason_code'])}</code>. Not a lock.</li>"
            )
            continue
        esrc = error_src(inp, g, rec.seq)
        cls = ' class="void"' if h.status in ("VOID", "invalid") else ""
        items.append(
            f"<li{cls}>{head}&#8377;{n(inr(rec.data['point_inr_cr']), rec.src)} crore, "
            f"{n(pct(h.grade.abs_error), esrc)} {h.grade.direction} ({HISTORY_WORD[h.status]})</li>"
        )
    if not items:
        return ""
    return f"""<h3>Every lock, graded</h3>
<ul class="history">{"".join(items)}</ul>
<p class="small">Only the official call counts. The rest show how the call moved.</p>"""


def grade_card(inp: Inputs, g: GradedCall) -> str:
    a, asrc = g.actual, actual_src(inp, g.actual)
    name = esc(company_name(inp, a.ticker))
    actual = f"&#8377;{n(inr(a.revenue_cr), asrc)} crore"
    source = (
        f'<dt>Filing</dt><dd><a href="{esc(a.source_url)}" rel="noopener noreferrer">'
        f"{n(a.source_doc, asrc, '')}</a>, page {n(a.pdf_page, asrc)}</dd>"
        f"<dt>As printed</dt><dd>{n(a.printed_label, asrc, '')}</dd>"
    )
    notes = "".join(f'<p class="small">{FLAG_TEXT[flag]}</p>' for flag in g.flags)
    for r in g.restatements:
        rsrc = actual_src(inp, r)
        notes += (
            f'<p class="small">Restated on {n(report_day(r), rsrc)} to '
            f"&#8377;{n(inr(r.revenue_cr), rsrc)} crore. The grade stays on the first-reported "
            "number.</p>"
        )
    cls = VERDICT_CLS[g.verdict]
    head = f"""<article class="grade grade--{cls}"><h2>{name}, {n(fmt_q(a.quarter.label), asrc)}</h2>
{verdict_stamp(g)}"""
    if g.call.official is None:
        return f"""{head}
<p>The company reported {actual}. We had no valid lock before it did. That is a published miss.</p>
<dl class="facts">{source}</dl>{notes}
{history_html(inp, g)}</article>"""
    o = inp.records[g.call.official.seq]
    interval = {None: "N/A, baseline call", True: "yes", False: "no"}[g.inside_interval]
    beat = {None: "N/A, baseline call", True: "yes", False: "no"}[g.beat_baseline]
    return f"""{head}
<dl class="facts"><dt>We called</dt><dd>&#8377;{n(inr(o.data["point_inr_cr"]), o.src)} crore ({n(f"seq {o.seq}", o.src)}, {n(fmt_utc(o.data["locked_at"]), o.src)})</dd>
<dt>They reported</dt><dd>{actual}, {n(report_day(a), asrc)}</dd>
<dt>Error</dt><dd>{error_html(inp, g)}</dd>
<dt>Inside interval</dt><dd>{interval}</dd>
<dt>Beat baseline</dt><dd>{beat}</dd>
{source}</dl>{notes}
{history_html(inp, g)}</article>"""


def build_grading(inp: Inputs) -> str:
    cards, shown = [], set()
    for company in companies(inp):
        ticker = company["ticker"]
        rec = latest(inp, ticker)
        quarter = rec.data["fiscal_quarter"] if rec else None
        g = grade_for(inp, ticker, quarter)
        if g is not None:
            cards.append(grade_card(inp, g))
            shown.add(g.key)
            continue
        when = (
            f"Not before {countdown(rec.data['earliest_plausible_reveal'], rec.src)}."
            if rec and "earliest_plausible_reveal" in rec.data
            else ""
        )
        qtext = n(fmt_q(quarter), rec.src) if rec else "this quarter"
        cards.append(f"""<article class="grade grade--awaiting">
<h2>{esc(company["name"])}, {qtext}</h2>
<p class="stamp stamp--pending stamp--inline">Awaiting results</p>
<p>No first-reported number has been recorded for this quarter, so there is nothing to grade. {when}</p>
</article>""")
    # A grade never leaves the page when the company's next quarter starts.
    older = sorted(
        (g for g in inp.graded if g.key not in shown),
        key=lambda g: (g.actual.quarter, g.actual.ticker),
        reverse=True,
    )
    cards += [grade_card(inp, g) for g in older]
    body = f"""<section class="page-head">
<h1>Grading</h1>
<p class="lead-deck">Called versus reported, once the company reports. Graded by the rule in the box, against the first-reported number, using the last valid lock before the reveal.</p>
</section>
<div class="grades">{"".join(cards)}</div>
{rule_box(inp)}
<p class="small">Grades are computed when this page is built, from <a href="data/actuals.csv">the actuals file</a>, and only from rows verified against the company&#8217;s filing. Later changes are kept in <a href="data/restatements.csv">the restatements file</a> and never re-grade; numbers that were public early are in <a href="data/reveals.csv">the reveals file</a>. The browser grades nothing.</p>"""
    return page(
        inp,
        "grading.html",
        "Grading",
        "CALLED IT. grades: called versus reported, after each reveal.",
        body,
        ("static/countdown.js",),
    )


# --- explainer pages -----------------------------------------------------------------------

# The two outcomes in the worked example are made up on purpose. They are printed only inside the
# EXAMPLE card, marked data-illustrative="true", and the tests refuse them anywhere else.
EXAMPLE_ACTUALS = (Decimal(21500), Decimal(22000))
AUTHOR = "Kartavyaa Patel"
GITHUB_URL = "https://github.com/KASHITOp"
LINKEDIN_URL = "https://www.linkedin.com/in/kartavyaapatel"
DAILY_SMILE_URL = "https://kashitop.github.io/nifty-vol-surface/"
SPANS = {
    1: ("April", "June", -1),
    2: ("July", "September", -1),
    3: ("October", "December", -1),
    4: ("January", "March", 0),
}


def quarter_span(value: str) -> str:
    """Q3FY27 -> October-December 2026 (an Indian fiscal year runs April to March)."""
    m = re.fullmatch(r"Q([1-4])FY(\d\d)", value)
    if not m:
        return value
    first, last, shift = SPANS[int(m.group(1))]
    return f"{first}–{last} {2000 + int(m.group(2)) + shift}"


def pct1(value: Decimal) -> str:
    return f"{(value * 100).quantize(Decimal('0.1'), rounding=ROUND_HALF_EVEN)}%"


def example_card(inp: Inputs) -> str:
    calls = [r for r in locks_for(inp, "DMART") if r.kind == "prediction"]
    if not calls:
        return ""
    rec = calls[-1]
    d, src = rec.data, rec.src
    called = Decimal(d["point_inr_cr"])
    done = grade_for(inp, "DMART", d["fiscal_quarter"]) is not None
    verb = "only show" if done else "to show"
    known = (
        'The real result is in now, on <a href="grading.html">the grading page</a>. These two'
        if done
        else "What DMart reports is not known yet, so here are two"
    )
    cases = []
    for actual in EXAMPLE_ACTUALS:
        off = abs(called - actual) / actual
        word = "CALLED IT" if off <= CALLED_BAND else "MISSED"
        cls = "called" if word == "CALLED IT" else "missed"
        cases.append(
            f'<li data-illustrative="true">If DMart reports &#8377;{inr(actual).removesuffix(".00")} crore, '
            f'we were off by {pct1(off)}: <strong class="word word--{cls}">{word}.</strong></li>'
        )
    return f"""<section class="example" data-example-card aria-labelledby="example-h">
<p class="stamp stamp--pending stamp--inline">Example</p>
<h3 id="example-h">A real call, and two pretend results</h3>
<p>On {n(fmt_day(d["locked_at"]), src)} we said {esc(company_name(inp, "DMART"))} (DMart) would report &#8377;{n(inr(d["point_inr_cr"]), src)} crore for {n(quarter_span(d["fiscal_quarter"]), src)}. That is ledger {n(f"seq {rec.seq}", src)}, locked at {n(fmt_utc(d["locked_at"]), src)}.</p>
<p class="example__pretend">The call is real. {known} <em>made-up</em> outcomes {verb} how the grading works:</p>
<ul class="example__cases">{"".join(cases)}</ul>
</section>"""


def latest_bitcoin_proof(inp: Inputs) -> tuple[Proof, Src] | None:
    found = [p for _, p in sorted(inp.proofs.items()) if p.heights]
    if not found:
        return None
    proof = found[-1]
    src = Src(
        f"ledger/proofs/{proof.name} (Bitcoin attestation read from the proof file)",
        inp.records[proof.seq].ts,
        sha256(proof.blob),
    )
    return proof, src


def build_what_is_this(inp: Inputs) -> str:
    rules = rules_record(inp)
    rsrc = inp.file_src("PREREGISTRATION.md", rules.ts, "#9-grading")
    head, prev = inp.records[-1], inp.records[-2]
    bt, bsrc = inp.backtest, bt_src(inp)
    totals = bt["totals"]
    when = {k: f["when"] for k, f in inp.facts.items() if "when" in f}
    weekly, first_final = inp.fact("weekly_schedule"), inp.fact("first_final_lock")
    collect, watch = inp.fact("collect_daily"), inp.fact("watchdog_daily")
    proof = latest_bitcoin_proof(inp)
    if proof:
        p, psrc = proof
        stamp_line = f"""<p>The newest proof covers the ledger through {n(f"seq {p.seq}", psrc)} and is anchored in Bitcoin block {n(f"{p.heights[0]:,}", psrc)}. <a href="ledger/proofs/{p.name}">The proof file</a>, readable by anyone.</p>"""
    else:
        stamp_line = "<p>No proof has reached a Bitcoin block yet. The calendars are still waiting for one, and we say so rather than pretend.</p>"
    gs = inp.graded
    gsrc = inp.file_src(ACTUALS_FILE, head.ts)
    body = f"""<section class="page-head">
<h1 class="lead-h">We guess the number before the company tells us. Then we check.</h1>
</section>
<div class="prose">
<section aria-labelledby="idea-h">
<h2 id="idea-h">The idea, in one breath</h2>
<p>Every three months, big listed companies announce how much they sold: their revenue. Before they do, this paper writes down a guess, seals it so nobody (including us) can change it, and waits. When the real number comes out, we check. Within {n("3%", rsrc)} of the real number = <strong class="word word--called">CALLED IT.</strong> Anything else = <strong class="word word--missed">MISSED.</strong> Both are printed in the same type size.</p>
</section>
<section aria-labelledby="worked-h">
<h2 id="worked-h">A worked example</h2>
{example_card(inp)}
<p class="tagline">That&#8217;s the whole game. The hard part is proving we didn&#8217;t cheat.</p>
</section>
</div>
<section aria-labelledby="cheat-h">
<h2 id="cheat-h">How do you know we didn&#8217;t cheat?</h2>
<div class="proofcards">
<article class="proofcard">
<h3>Written in pen.</h3>
<p>Every guess goes into a ledger that can only grow. Each line carries a fingerprint (a SHA-256 hash) of the line before it, so changing any old guess, even one digit, breaks every fingerprint after it.</p>
<p class="proofcard__ex">Right now: record {n(f"seq {prev.seq}", prev.src)} ends in <span class="hash">{n(prev.hash[:12], prev.src)}</span>, and record {n(f"seq {head.seq}", head.src)} opens by quoting <span class="hash">{n(head.data["prev_hash"][:12], head.src)}</span>.</p>
</article>
<article class="proofcard">
<h3>Postmarked on Bitcoin.</h3>
<p>Each day&#8217;s ledger fingerprint is stamped into the Bitcoin blockchain via OpenTimestamps, a public notary nobody controls.</p>
<div class="proofcard__ex">{stamp_line}</div>
</article>
<article class="proofcard">
<h3>No peeking.</h3>
<p>The forecaster can only see data that was public at the moment of the guess. Every data point carries the time it became public, and tests fail the build if anything from the future leaks in.</p>
</article>
</div>
<p class="verify-link"><a href="verify.html">Don&#8217;t trust us: verify it yourself &#8594;</a></p>
</section>
<div class="prose">
<section aria-labelledby="clever-h">
<h2 id="clever-h">Is the forecaster clever?</h2>
<p>Not very, on purpose. It uses a simple rule: take last year&#8217;s same quarter and grow it by the company&#8217;s recent trend. We also built a fancier model. It lost to the simple rule, {n(totals["ridge_v1_hits"], bsrc)} to {n(totals["baseline_hits"], bsrc)}. We printed that too.</p>
<p class="small">That score counts past quarters called within {n(bt["within_band"], bsrc)}, across {n(totals["folds"], bsrc)} quarters replayed after the fact. It is a backtest, not live results. <a href="backtest.html">The whole backtest, with its working &#8594;</a></p>
</section>
<section aria-labelledby="not-h">
<h2 id="not-h">What this is not</h2>
<p>Not investment advice. No buy or sell calls, no price targets. It forecasts revenue, not share prices. If a page here ever tells you what to do with your money, it is not ours.</p>
</section>
</div>
<section class="how" aria-labelledby="how-h">
<h2 id="how-h">How the paper gets made</h2>
<p class="how__deck">Six stations, one direction. Nothing downstream can reach back and change what an earlier station wrote.</p>
<div class="press">
<ol class="line" role="list">
<li class="station"><span class="station__no" aria-hidden="true"></span><div class="station__body">
<h3>Collect</h3>
<p>Every day a collector gathers the signals that only exist on the day: app rankings and ratings, and hiring pages where their rules allow it. Company results, GST collections and search trends come from public files. Every row is stamped with the moment it became public.</p>
<p class="small">Daily run: {n(when["collect_daily"], collect)}.</p></div></li>
<li class="station"><span class="station__no" aria-hidden="true"></span><div class="station__body">
<h3>Rulebook</h3>
<p>The forecasting rules were written down and fingerprinted before the first guess ({n(fmt_day(rules.ts), rules.src)}, ledger {n(f"seq {rules.seq}", rules.src)}). Changing them needs a new, public rulebook entry. <a href="rules.html">The rules</a>.</p></div></li>
<li class="station"><span class="station__no" aria-hidden="true"></span><div class="station__body">
<h3>Forecast</h3>
<p>Every Tuesday, and again in the final days before results, the forecaster makes a call using only data public at that moment.</p>
<p class="small">Weekly: {n(when["weekly_schedule"], weekly)}. First final-window lock: {n(when["first_final_lock"], first_final)}.</p></div></li>
<li class="station"><span class="station__no" aria-hidden="true"></span><div class="station__body">
<h3>Seal</h3>
<p>The call is added to the ledger, chained to the one before, and postmarked on Bitcoin.</p>
<p class="small">The ledger holds {n(len(inp.records), head.src)} records so far. <a href="ledger.html">Every one, in order</a>.</p></div></li>
<li class="station"><span class="station__no" aria-hidden="true"></span><div class="station__body">
<h3>Print</h3>
<p>The paper rebuilds itself from the ledger. It reads, never writes.</p>
<p class="small">This edition was built from the ledger as of {n(f"seq {head.seq}", head.src)}.</p></div></li>
<li class="station"><span class="station__no" aria-hidden="true"></span><div class="station__body">
<h3>Grade</h3>
<p>When the company reports, actual versus called is printed: <strong class="word word--called">CALLED IT</strong> or <strong class="word word--missed">MISSED.</strong></p>
<p class="small">Graded so far: {n(len(gs), gsrc)}. <a href="grading.html">The grading page</a>.</p></div></li>
</ol>
<aside class="watchdogs" aria-labelledby="dogs-h">
<h3 id="dogs-h">Watchdogs</h3>
<p>A daily automated check ({n(when["watchdog_daily"], watch)}) raises an alarm if a guess is missed, a data feed breaks, or the ledger doesn&#8217;t verify. It watches every station, and it cannot edit any of them.</p>
</aside>
</div>
</section>"""
    return page(
        inp,
        "what-is-this.html",
        "What is this?",
        "CALLED IT. explained in plain words: we guess a company's revenue before it reports, seal the guess, then check.",
        body,
    )


def build_about(inp: Inputs) -> str:
    body = f"""<section class="page-head">
<h1>Who&#8217;s behind the paper</h1>
</section>
<div class="prose">
<p class="lead-deck">CALLED IT. is designed, built and run by {AUTHOR}, a twenty-year-old from Surat studying business in Bangalore and building toward a career in finance. He started it to answer one question honestly: can you forecast a company&#8217;s sales from public data, and prove you didn&#8217;t fudge it afterwards?</p>
<p>Also by {AUTHOR}: <a href="{DAILY_SMILE_URL}" rel="noopener noreferrer">The Daily Smile</a>, an evening paper on NIFTY options volatility.</p>
<section aria-labelledby="contact-h">
<h2 id="contact-h">Contact</h2>
<ul>
<li>GitHub: <a href="{GITHUB_URL}" rel="noopener noreferrer">{GITHUB_URL.removeprefix("https://")}</a></li>
<li>LinkedIn: <a href="{LINKEDIN_URL}" rel="noopener noreferrer">{LINKEDIN_URL.removeprefix("https://www.")}</a></li>
</ul>
</section>
<section class="box box--credits" aria-labelledby="credits-h">
<h2 id="credits-h">Credits</h2>
<ul class="credits">
<li><strong>Design, code, data and operations:</strong> {AUTHOR}.</li>
<li><strong>Data:</strong> company results filed on NSE and BSE; GST collection data; public search, app and hiring data. Exact sources per figure are linked on every page.</li>
<li><strong>Timestamping:</strong> OpenTimestamps, anchored in Bitcoin.</li>
<li><strong>Runs on:</strong> GitHub Actions and GitHub Pages; database on Supabase (Postgres).</li>
<li><strong>Built with open source:</strong> Python, pandas, NumPy, scikit-learn, pytest and others listed in <a href="{BLOB_URL}/pyproject.toml">the repository</a>. No fonts are downloaded: the paper asks your device for system serif faces such as Bodoni, Didot, Charter and Georgia, named with their stacks in <a href="{BLOB_URL}/DESIGN.md">DESIGN.md</a>, and falls back to whatever you have. Those faces are licensed to you and your device&#8217;s maker, not to us.</li>
<li><strong>No company named here endorses this paper.</strong> Not investment advice.</li>
</ul>
</section>
</div>"""
    return page(
        inp,
        "about.html",
        "About",
        "Who is behind CALLED IT., and the credits.",
        body,
    )


def build_sitemap(names: list[str]) -> str:
    urls = "".join(f"<url><loc>{esc(SITE_URL + name)}</loc></url>\n" for name in sorted(names))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n'
    )


# --- output --------------------------------------------------------------------------------


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def copy_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def build(root: Path, out: Path) -> list[str]:
    inp = load(root)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    pages = {
        "index.html": build_index(inp),
        "ledger.html": build_ledger(inp),
        "verify.html": build_verify(inp),
        "rules.html": build_rules(inp),
        "corrections.html": build_corrections(inp),
        "grading.html": build_grading(inp),
        "backtest.html": build_backtest(inp),
        "what-is-this.html": build_what_is_this(inp),
        "about.html": build_about(inp),
    }
    for company in companies(inp):
        pages[f"desk-{company['ticker'].lower()}.html"] = build_desk(inp, company)
    for name, text in sorted(pages.items()):
        write(out / name, text)
    for asset in sorted((SITE_DIR / "static").iterdir()):
        copy_bytes(out / "static" / asset.name, asset.read_bytes())
    copy_bytes(out / "ledger" / "ledger.jsonl", inp.ledger_bytes)
    for name, blob in sorted(inp.snapshots.items()):
        copy_bytes(out / "ledger" / "snapshots" / name, blob)
    for _, proof in sorted(inp.proofs.items()):
        copy_bytes(out / "ledger" / "proofs" / proof.name, proof.blob)
    copy_bytes(out / "rules" / "PREREGISTRATION.md", inp.prereg)
    copy_bytes(out / "rules" / "universe.toml", inp.universe_bytes)
    copy_bytes(out / "data" / "quarterly_revenue.csv", inp.seed_bytes)
    for rel in (ACTUALS_FILE, RESTATEMENTS_FILE, REVEALS_FILE):
        copy_bytes(out / "data" / Path(rel).name, inp.files[rel])
    copy_bytes(out / "data" / "backtest_phase3_summary.json", inp.files[BACKTEST_FILE])
    manifest = {
        "proofs": sorted(p.name for p in inp.proofs.values()),
        "snapshots": sorted(inp.snapshots),
    }
    write(out / "verify-manifest.json", json.dumps(manifest, sort_keys=True, indent=1) + "\n")
    write(out / "sitemap.xml", build_sitemap(sorted(pages)))
    write(out / ".nojekyll", "")
    return sorted(pages)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the CALLED IT. static paper.")
    parser.add_argument("--out", default="_site", help="output directory (replaced)")
    parser.add_argument("--root", default=str(SITE_DIR.parent), help="repository root to read")
    args = parser.parse_args(argv)
    try:
        pages = build(Path(args.root).resolve(), Path(args.out).resolve())
    except ActualsError as exc:
        print(f"nothing built: {exc}", file=sys.stderr)
        return 1
    print(f"built {len(pages)} pages into {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
