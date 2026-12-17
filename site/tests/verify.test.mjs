// verify.js against the Python golden vectors, the real ledger and a tampered copy.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

import { canonicalJson, runChecks, tamperOneDigit, validateValue } from "../static/verify.js";

const root = new URL("../../", import.meta.url);
const read = (rel) => new Uint8Array(readFileSync(new URL(rel, root)));
const vectors = JSON.parse(readFileSync(new URL("tests/fixtures/hash_vectors.json", root), "ascii"));

function dir(rel) {
  const out = new Map();
  for (const name of readdirSync(new URL(rel, root))) out.set(name, read(`${rel}/${name}`));
  return out;
}

async function realInputs() {
  return [
    read("ledger/ledger.jsonl"),
    dir("ledger/snapshots"),
    dir("ledger/proofs"),
    [
      ["PREREGISTRATION.md", read("PREREGISTRATION.md")],
      ["universe.toml", read("config/universe.toml")],
    ],
  ];
}

for (const v of vectors.accept) {
  test(`accept vector: ${v.name}`, () => assert.equal(canonicalJson(v.value), v.canonical));
}
for (const v of vectors.reject) {
  test(`reject vector: ${v.name}`, () => assert.throws(() => validateValue(v.value)));
}

test("the real ledger passes every check", async () => {
  const [ledger, snaps, proofs, rules] = await realInputs();
  const report = await runChecks(ledger, snaps, proofs, rules);
  assert.deepEqual(report.failures, []);
  assert.match(report.lines().at(-1), /^result: PASS \(\d+ records, head seq=\d+ hash=[0-9a-f]{64}\)$/);
});

test("one changed digit fails the chain at the next line", async () => {
  const [ledger, snaps, proofs, rules] = await realInputs();
  const tampered = tamperOneDigit(ledger);
  assert.notDeepEqual(tampered, ledger);
  const report = await runChecks(tampered, snaps, proofs, rules);
  assert.ok(report.failures.length > 0);
  assert.ok(report.failures.some((f) => f.startsWith("prev_hash: seq ")));
  assert.equal(report.lines().at(-1).startsWith("result: FAIL"), true);
});
