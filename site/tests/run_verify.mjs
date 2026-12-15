// CLI twin used by tests/site/test_verifier_parity.py:
//   node site/tests/run_verify.mjs LEDGER SNAPSHOTS_DIR PROOFS_DIR DOC UNIVERSE
// Prints exactly what scripts/verify_ledger.py prints for the same files (rules labels are the
// base names, as in the Python CLI) and exits 0 on PASS, 1 on FAIL.
import { readFileSync, readdirSync, existsSync } from "node:fs";
import { basename, join } from "node:path";

import { runChecks } from "../static/verify.js";

const [ledgerPath, snapDir, proofDir, doc, universe] = process.argv.slice(2);
const files = (d) => {
  const out = new Map();
  if (!existsSync(d)) return out;
  for (const name of readdirSync(d)) out.set(name, new Uint8Array(readFileSync(join(d, name))));
  return out;
};
const rules = doc
  ? [
      [basename(doc), new Uint8Array(readFileSync(doc))],
      [basename(universe), new Uint8Array(readFileSync(universe))],
    ]
  : null;
const report = await runChecks(new Uint8Array(readFileSync(ledgerPath)), files(snapDir), files(proofDir), rules);
process.stdout.write(report.lines().join("\n") + "\n");
process.exit(report.failures.length ? 1 : 0);
