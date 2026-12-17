# CALLED IT.

CALLED IT. predicts the quarterly consolidated revenue of Indian listed consumer companies
(Avenue Supermarts, Eternal and Titan) before the numbers are disclosed, using only data that was
public at the time. Every call is timestamped, SHA-256 hash-chained into an append-only ledger,
committed to git, stamped on Bitcoin with OpenTimestamps, and graded in public against the
reported number, even when the naive baseline wins.

Research and educational use only. Not investment advice: no buy or sell calls, no price targets.

## Read the paper

**https://kashitop.github.io/called-it/**

The paper is a static site rebuilt from the record (`site/build.py`, deployed by
`.github/workflows/site.yml`). It shows every locked call, lets you recompute the whole hash chain
in your browser, prints the rules hashed into seq 0, and grades each call once the company reports.

## Check it without us

```sh
python3 scripts/verify_ledger.py ledger/ledger.jsonl --check-rules-files PREREGISTRATION.md config/universe.toml
```

Standard library only. See `PREREGISTRATION.md` for the rules and `docs/OPERATIONS.md` for how
the unattended locks run.

## Build the paper locally

```sh
uv sync
uv run python site/build.py --out _site
uv run pytest -q tests/site
```
