// CALLED IT. in-browser ledger verifier: a line-for-line JavaScript twin of
// scripts/verify_ledger.py (calledit-ledger-v1). Same checks, same order, same messages, so the
// transcript printed here is byte-identical to the Python CLI on the same files
// (tests/site/test_verifier_parity.py runs both on the real ledger and on tampered copies).
//
// Hashes are computed from the raw line bytes with Web Crypto, never from re-serialised data.
// Pure functions first (usable from Node for the tests), page glue at the bottom.

export const SCHEME = "calledit-ledger-v1";
export const GENESIS_PREV_HASH = "0".repeat(64);
const MAX_LEDGER_BYTES = 50 * 1024 * 1024;
const MAX_REPORTED_PER_CHECK = 20;
const OTS_MAGIC = [
  0x00, 0x4f, 0x70, 0x65, 0x6e, 0x54, 0x69, 0x6d, 0x65, 0x73, 0x74, 0x61, 0x6d, 0x70, 0x73, 0x00,
  0x00, 0x50, 0x72, 0x6f, 0x6f, 0x66, 0x00, 0xbf, 0x89, 0xe2, 0xe8, 0x84, 0xe8, 0x92, 0x94,
];
const OTS_VERSION = 1;
const OTS_SHA256_TAG = 0x08;
const OTS_HEADER_LEN = OTS_MAGIC.length + 2 + 32;

const KEY_RE = /^[a-z][a-z0-9_]*$/;
const HEX64_RE = /^[0-9a-f]{64}$/;
const SEQ_RE = /^(0|[1-9][0-9]{0,8})$/;
const SNAPSHOT_NAME_RE = /^(0|[1-9][0-9]{0,8})\.json$/;
const PROOF_NAME_RE = /^(0|[1-9][0-9]{0,8})\.ots$/;
const BOUND_KINDS = ["prediction", "gap"];

class FormatError extends Error {}

function hex2(code) {
  return code.toString(16).toUpperCase().padStart(2, "0");
}

function isPlainObject(value) {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

export function validateValue(value, path = "$") {
  if (typeof value === "string") {
    for (let i = 0; i < value.length; i++) {
      const code = value.charCodeAt(i);
      if (code < 0x20 || code > 0x7e || code === 0x22 || code === 0x5c) {
        throw new FormatError(`${path}: disallowed character 0x${hex2(code)}`);
      }
    }
  } else if (Array.isArray(value)) {
    value.forEach((item, index) => validateValue(item, `${path}[${index}]`));
  } else if (isPlainObject(value)) {
    for (const key of Object.keys(value)) {
      if (!KEY_RE.test(key)) throw new FormatError(`${path}: key must match ^[a-z][a-z0-9_]*$`);
      validateValue(value[key], `${path}.${key}`);
    }
  } else {
    throw new FormatError(`${path}: not allowed (strings only)`);
  }
}

function encode(value) {
  if (typeof value === "string") return JSON.stringify(value);
  if (Array.isArray(value)) return "[" + value.map(encode).join(",") + "]";
  const keys = Object.keys(value).sort();
  return "{" + keys.map((k) => JSON.stringify(k) + ":" + encode(value[k])).join(",") + "}";
}

export function canonicalJson(value) {
  validateValue(value);
  return encode(value);
}

export async function sha256Hex(bytes) {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function asciiText(bytes) {
  let out = "";
  for (let i = 0; i < bytes.length; i++) out += String.fromCharCode(bytes[i]);
  return out;
}

function isAscii(bytes) {
  for (let i = 0; i < bytes.length; i++) if (bytes[i] > 0x7f) return false;
  return true;
}

// Python's _safe(): a hostile file name made safe to print.
export function safeName(text, limit = 60) {
  let out = "";
  for (const c of text) {
    const code = c.codePointAt(0);
    const alnum = (code >= 48 && code <= 57) || (code >= 65 && code <= 90) || (code >= 97 && code <= 122);
    out += code < 128 && (alnum || "._-".includes(c)) ? c : "?";
  }
  return Array.from(out).slice(0, limit).join("");
}

class Check {
  constructor(name, okText) {
    this.name = name;
    this.okText = okText;
    this.failures = [];
  }
  fail(message) {
    this.failures.push(message);
  }
}

export class Report {
  constructor() {
    this.checks = [];
    this.notes = [];
    this.records = 0;
    this.headSeq = null;
    this.headHash = null;
    this.kinds = [];
  }
  check(name, okText) {
    const item = new Check(name, okText);
    this.checks.push(item);
    return item;
  }
  get failures() {
    return this.checks.flatMap((c) => c.failures.map((m) => `${c.name}: ${m}`));
  }
  lines() {
    const out = [];
    for (const item of this.checks) {
      if (item.failures.length === 0) {
        out.push(`PASS ${item.name}: ${item.okText}`);
        continue;
      }
      const shown = item.failures.slice(0, MAX_REPORTED_PER_CHECK);
      for (const m of shown) out.push(`FAIL ${item.name}: ${m}`);
      const hidden = item.failures.length - shown.length;
      if (hidden > 0) out.push(`FAIL ${item.name}: ... and ${hidden} more`);
    }
    for (const n of this.notes) out.push(`note: ${n}`);
    const problems = this.failures.length;
    if (problems) out.push(`result: FAIL (${problems} problem(s))`);
    else out.push(`result: PASS (${this.records} records, head seq=${this.headSeq} hash=${this.headHash})`);
    return out;
  }
  // Per-record verdicts for the page: a record fails if any failure message names its seq.
  perRecord() {
    const rows = [];
    for (let seq = 0; seq < this.records; seq++) {
      const prefix = `seq ${seq}:`;
      const problems = this.failures.filter((f) => f.split(": ").slice(1).join(": ").startsWith(prefix));
      rows.push({ seq, kind: this.kinds[seq] ?? "unreadable", hash: this.hashes[seq], ok: problems.length === 0, problems });
    }
    return rows;
  }
}

function splitLines(data, framing) {
  if (data.length === 0) {
    framing.fail("the ledger file is empty");
    return [];
  }
  if (!isAscii(data)) framing.fail("the file contains a non-ASCII byte");
  if (data.includes(0x0d)) framing.fail("the file contains a carriage return (CR) byte");
  const endsLf = data[data.length - 1] === 0x0a;
  if (!endsLf) framing.fail("the file does not end with a line feed");
  const lines = [];
  let start = 0;
  for (let i = 0; i < data.length; i++) {
    if (data[i] === 0x0a) {
      lines.push(data.subarray(start, i));
      start = i + 1;
    }
  }
  lines.push(data.subarray(start));
  if (endsLf) lines.pop();
  return lines;
}

async function walkChain(lines, report) {
  const canonical = report.check("canonical", "every line is calledit-ledger-v1 canonical");
  const seqCheck = report.check("seq", "seq equals the line index on every line");
  const chain = report.check("prev_hash", "every prev_hash equals the hash of the previous line");
  const payloads = [];
  const hashes = [];
  let prev = GENESIS_PREV_HASH;
  for (let index = 0; index < lines.length; index++) {
    const raw = lines[index];
    const lineHash = await sha256Hex(raw);
    hashes.push(lineHash);
    let payload = null;
    if (!isAscii(raw)) {
      canonical.fail(`seq ${index}: line is not ASCII`);
    } else {
      const text = asciiText(raw);
      try {
        payload = JSON.parse(text);
        if (text !== canonicalJson(payload)) canonical.fail(`seq ${index}: line is not in canonical form`);
      } catch {
        canonical.fail(`seq ${index}: line is not valid calledit-ledger-v1 JSON`);
      }
    }
    if (!isPlainObject(payload)) {
      if (payload !== null && payload !== undefined) canonical.fail(`seq ${index}: line is not a JSON object`);
      payloads.push(null);
    } else {
      payloads.push(payload);
      if (payload.seq !== String(index)) seqCheck.fail(`seq ${index}: the seq field does not equal the line index`);
      if (payload.prev_hash !== prev) {
        const where = index === 0 ? "the genesis value" : `the hash of seq ${index - 1}`;
        chain.fail(`seq ${index}: prev_hash does not equal ${where}`);
      }
    }
    prev = lineHash;
  }
  return { payloads, hashes };
}

function kindOf(payload) {
  return payload === null ? null : payload.record_kind;
}

function checkRulesBinding(report, payloads, hashes) {
  const check = report.check("rules_binding", "");
  const bound = new Map();
  payloads.forEach((payload, index) => {
    if (payload === null || !BOUND_KINDS.includes(payload.record_kind)) return;
    const rulesSeq = payload.rules_seq;
    if (typeof rulesSeq !== "string" || !SEQ_RE.test(rulesSeq)) {
      check.fail(`seq ${index}: rules_seq is not a seq number`);
      return;
    }
    const target = Number(rulesSeq);
    if (target >= index) check.fail(`seq ${index}: rules_seq ${target} is not an earlier record`);
    else if (kindOf(payloads[target]) !== "rules") check.fail(`seq ${index}: rules_seq ${target} does not name a rules record`);
    else if (payload.rules_hash !== hashes[target]) check.fail(`seq ${index}: rules_hash does not equal the hash of rules seq ${target}`);
    else bound.set(target, (bound.get(target) ?? 0) + 1);
  });
  const total = [...bound.values()].reduce((a, b) => a + b, 0);
  if (bound.size === 0) check.okText = "no prediction or gap records to bind yet";
  else if (bound.size === 1) {
    const [only] = bound.keys();
    check.okText = `all ${total} prediction/gap record(s) are bound to rules seq ${only}`;
  } else {
    const parts = [...bound.entries()].sort((a, b) => a[0] - b[0]).map(([s, c]) => `rules seq ${s} (${c})`).join(", ");
    check.okText = `${total} prediction/gap record(s) are bound as follows: ${parts}`;
  }
}

function sortedNames(map) {
  // Python sorts str by code point; names here are compared the same way for ASCII.
  return [...map.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
}

async function checkSnapshots(report, payloads, snapshots) {
  const check = report.check("snapshots", "");
  const predictions = [];
  payloads.forEach((p, i) => kindOf(p) === "prediction" && predictions.push(i));
  let verified = 0;
  for (const index of predictions) {
    const declared = (payloads[index] ?? {}).feature_snapshot_sha256;
    if (typeof declared !== "string" || !HEX64_RE.test(declared)) {
      check.fail(`seq ${index}: feature_snapshot_sha256 is not a SHA-256 hex digest`);
      continue;
    }
    const name = `${index}.json`;
    if (!snapshots.has(name)) {
      check.fail(`seq ${index}: snapshot file ${name} is missing`);
      continue;
    }
    const blob = snapshots.get(name);
    if (blob === null) check.fail(`seq ${index}: snapshot ${name} is not a regular file`);
    else if ((await sha256Hex(blob)) !== declared) check.fail(`seq ${index}: snapshot ${name} does not hash to feature_snapshot_sha256`);
    else verified += 1;
  }
  const predictionSet = new Set(predictions);
  for (const name of sortedNames(snapshots)) {
    const match = SNAPSHOT_NAME_RE.exec(name);
    if (match === null) check.fail(`unexpected file ${safeName(name)} in the snapshots directory`);
    else if (!predictionSet.has(Number(match[1]))) check.fail(`seq ${match[1]}: stray snapshot file, that seq is not a prediction`);
  }
  check.okText = `${verified} snapshot file(s) match their prediction records`;
}

export function proofDigest(blob) {
  if (blob.length < OTS_HEADER_LEN) return null;
  for (let i = 0; i < OTS_MAGIC.length; i++) if (blob[i] !== OTS_MAGIC[i]) return null;
  if (blob[OTS_MAGIC.length] !== OTS_VERSION || blob[OTS_MAGIC.length + 1] !== OTS_SHA256_TAG) return null;
  return Array.from(blob.subarray(OTS_MAGIC.length + 2, OTS_HEADER_LEN), (b) => b.toString(16).padStart(2, "0")).join("");
}

function checkProofs(report, hashes, proofs) {
  const check = report.check("proofs", "");
  const verified = [];
  for (const name of sortedNames(proofs)) {
    const match = PROOF_NAME_RE.exec(name);
    if (match === null) {
      check.fail(`unexpected file ${safeName(name)} in the proofs directory`);
      continue;
    }
    const seq = Number(match[1]);
    const blob = proofs.get(name);
    if (blob === null) check.fail(`seq ${seq}: proof ${name} is not a regular file`);
    else if (seq >= hashes.length) {
      check.fail(`seq ${seq}: proof for a seq beyond the ledger's ${hashes.length} records (was the ledger truncated?)`);
    } else {
      const digest = proofDigest(blob);
      if (digest === null) check.fail(`seq ${seq}: proof header is not an OpenTimestamps SHA-256 header`);
      else if (digest !== hashes[seq]) check.fail(`seq ${seq}: proof digest does not equal the hash of that ledger line`);
      else verified.push(seq);
    }
  }
  check.okText = `${verified.length} proof(s) carry the digest of their ledger line`;
  if (hashes.length && !verified.includes(hashes.length - 1)) {
    report.notes.push(`head seq ${hashes.length - 1} has no verified proof; it is pinned only by git history until it is stamped`);
  }
}

async function checkRulesFiles(report, payloads, rulesFiles) {
  const check = report.check("rules_files", "");
  let latest = null;
  payloads.forEach((p, i) => kindOf(p) === "rules" && (latest = i));
  if (latest === null) {
    check.fail("there is no rules record to compare the files with");
    return;
  }
  const head = payloads[latest] ?? {};
  const labels = [];
  const fields = ["document_sha256", "universe_sha256"];
  for (let i = 0; i < 2; i++) {
    const [label, blob] = rulesFiles[i];
    labels.push(safeName(label));
    if (head[fields[i]] !== (await sha256Hex(blob))) {
      check.fail(`${safeName(label)} no longer hashes to rules seq ${latest} (${fields[i]}); append a new rules record before any lock can run`);
    }
  }
  check.okText = `${labels[0]} and ${labels[1]} equal the latest rules record (seq ${latest})`;
}

// snapshots / proofs: Map of file name -> Uint8Array; rulesFiles: [[label, bytes], [label, bytes]] or null.
export async function runChecks(ledgerBytes, snapshots = new Map(), proofs = new Map(), rulesFiles = null) {
  const report = new Report();
  const framing = report.check("framing", "whole LF-terminated ASCII lines, no CR");
  if (ledgerBytes.length > MAX_LEDGER_BYTES) {
    framing.fail(`the ledger exceeds the ${MAX_LEDGER_BYTES} byte cap and is not read`);
    report.hashes = [];
    return report;
  }
  const lines = splitLines(ledgerBytes, framing);
  const { payloads, hashes } = await walkChain(lines, report);
  const genesis = report.check("genesis", "seq 0 is a rules record");
  if (kindOf(payloads.length ? payloads[0] : null) !== "rules") {
    genesis.fail("seq 0 is not a rules record (the first record must be a rules record)");
  }
  checkRulesBinding(report, payloads, hashes);
  await checkSnapshots(report, payloads, snapshots);
  checkProofs(report, hashes, proofs);
  if (rulesFiles !== null) await checkRulesFiles(report, payloads, rulesFiles);
  report.records = lines.length;
  report.hashes = hashes;
  report.kinds = payloads.map((p) => {
    if (p === null) return "unreadable";
    if (p.record_kind === "prediction") return typeof p.lock_kind === "string" ? p.lock_kind : "prediction";
    return typeof p.record_kind === "string" ? p.record_kind : "unknown";
  });
  if (lines.length) {
    report.headSeq = lines.length - 1;
    report.headHash = hashes[hashes.length - 1];
  }
  return report;
}

// The demo tamper: bump the first digit of the first point_inr_cr by one (mod 10). The line
// stays canonical, so the only thing that can catch it is the hash chain.
export function tamperOneDigit(bytes) {
  const copy = new Uint8Array(bytes);
  const needle = Array.from('"point_inr_cr":"', (c) => c.charCodeAt(0));
  for (let i = 0; i + needle.length < copy.length; i++) {
    if (needle.every((b, j) => copy[i + j] === b)) {
      const at = i + needle.length;
      if (copy[at] >= 0x30 && copy[at] <= 0x39) copy[at] = 0x30 + ((copy[at] - 0x30 + 1) % 10);
      return copy;
    }
  }
  return copy;
}

// ---- page glue (browser only) --------------------------------------------------------------

async function fetchBytes(url) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error(`could not fetch ${url} (HTTP ${response.status})`);
  return new Uint8Array(await response.arrayBuffer());
}

async function loadPublished(ledgerOverride) {
  const manifest = JSON.parse(asciiText(await fetchBytes("verify-manifest.json")));
  const ledger = ledgerOverride ?? (await fetchBytes("ledger/ledger.jsonl"));
  const snapshots = new Map();
  for (const name of manifest.snapshots) snapshots.set(name, await fetchBytes(`ledger/snapshots/${name}`));
  const proofs = new Map();
  for (const name of manifest.proofs) proofs.set(name, await fetchBytes(`ledger/proofs/${name}`));
  const rules = [
    ["PREREGISTRATION.md", await fetchBytes("rules/PREREGISTRATION.md")],
    ["universe.toml", await fetchBytes("rules/universe.toml")],
  ];
  return { ledger, snapshots, proofs, rules };
}

function render(report, source) {
  const doc = document;
  const status = doc.getElementById("verify-status");
  const failed = report.failures.length > 0;
  status.textContent = failed
    ? `FAIL: ${report.failures.length} problem(s) in ${source}. Read the transcript below.`
    : `PASS: ${report.records} records in ${source}. Every hash recomputed in your browser matches.`;
  status.className = failed ? "verdict verdict--fail" : "verdict verdict--pass";
  const tbody = doc.getElementById("verify-rows");
  tbody.replaceChildren();
  for (const row of report.perRecord().reverse()) {
    const tr = doc.createElement("tr");
    const cells = [String(row.seq), row.kind, row.hash ? row.hash.slice(0, 16) + "…" : "", row.ok ? "PASS" : "FAIL"];
    cells.forEach((text, i) => {
      const td = doc.createElement("td");
      td.textContent = text;
      if (i === 2) td.className = "hash";
      if (i === 3) td.className = row.ok ? "pass" : "fail";
      if (i === 3 && !row.ok) td.title = row.problems.join("\n");
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  }
  doc.getElementById("verify-transcript").textContent = report.lines().join("\n");
  doc.getElementById("verify-results").hidden = false;
}

export function attach() {
  const button = document.getElementById("verify-run");
  const upload = document.getElementById("verify-upload");
  const status = document.getElementById("verify-status");
  const run = async (override, source) => {
    button.disabled = true;
    status.className = "verdict";
    status.textContent = "Recomputing every hash…";
    try {
      const input = await loadPublished(override);
      const report = await runChecks(input.ledger, input.snapshots, input.proofs, input.rules);
      render(report, source);
    } catch (error) {
      status.className = "verdict verdict--fail";
      status.textContent = `Could not run the check: ${error.message}`;
    } finally {
      button.disabled = false;
    }
  };
  button.addEventListener("click", () => run(undefined, "the published ledger"));
  const tamper = document.getElementById("verify-tamper");
  tamper.addEventListener("click", async () => {
    const bytes = new Uint8Array(await (await fetch("ledger/ledger.jsonl", { cache: "no-store" })).arrayBuffer());
    run(tamperOneDigit(bytes), "a copy with one digit changed by your browser");
  });
  upload.addEventListener("change", async () => {
    const file = upload.files && upload.files[0];
    if (!file) return;
    run(new Uint8Array(await file.arrayBuffer()), `your file ${safeName(file.name)}`);
  });
}

if (typeof document !== "undefined" && document.getElementById("verify-run")) attach();
