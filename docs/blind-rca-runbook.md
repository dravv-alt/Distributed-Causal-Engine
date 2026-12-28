# Running the blind RCA pilot

Read the [frozen protocol](blind-rca-protocol.md) and [evidence inventory](evidence-inventory.md) first. Use Python 3.12. Keep all private files outside the repository. These commands use the installed foundation and require no running server.

```sh
python -m pip install . -r requirements-benchmark.txt
python -m dce_foundation.benchmark.pilot smoke /path/to/new-control-directory
```

The directory must be new. Smoke writes four synthetic incident files. Three pass the selection criteria. The missing-time control has insufficient reference data and is exercised separately by the worker tests. A successful smoke run reports three cases, reproduced true and external false. The synthetic generator uses the TrainTicket *selector name* to exercise the code path. It does not contain any TrainTicket observations.

## Release acquisition and conversion

Access to [ops-lite](https://huggingface.co/datasets/anon-ops/ops-lite) is pending. The following schema is a local interchange contract. It has not been validated against upstream field names. Do not rename fields by guesswork or promote a synthetic receipt.

1. Resolve v2.1 to a full 40-character revision and verify the release card, license, incident IDs and denominators. Record upstream file hashes. Do not use the paper's 500 as the catalog length.
2. On the evaluator side, reserve every non-TrainTicket testbed and record its original file digests. Leave its telemetry unopened. Inspect labels only for eligibility and evaluation. For each eligible TrainTicket file, document the mapping of service names, spans, time origins, units and metric directions. Reproduce the conversion independently. Preserve the complete provided observation interval. Never slice with injection times.
3. Store one canonical Parquet per qualifying incident as `<lowercase sha256>.parquet` in the source directory. Hash the exact file bytes. Keep source identifiers, the mapping and release provenance private. Do not use this projection for unknown units, sampled edges misrepresented as complete traces or clocks without a defensible time base.
4. Create the private catalog and conversion audit described below. The audit is an attestation by the evaluator. The software validates its binding and required fields, but cannot authenticate a dishonest source. Inspect the actual source independently before making any claim.

### Canonical Arrow columns

Exactly five nullable Arrow columns in order. Extra columns fail closed. Encode flat rows using these types.

- `service` string. A nonempty service identity. The evaluator replaces identities with neutral within-case aliases.
- `time_ns` int64. Nonnegative observation time in ns or null if unavailable. A missing time invalidates that metric for joint temporal comparison.
- `measure` string. Only latency_ms, error_ratio or span.
- `value` float64. Nonnegative finite latency in ms or an error fraction from zero to one. Null for spans.
- `peer` string. Null for metrics. For a span, an observed callee or null for local coverage only. Require a span for each candidate service to enable graph-only ranking. Never supply a ground-truth propagation edge here.

At most one reading per service, metric and timestamp. Only metrics available for every service with at least nine timed readings each contribute to the comparison. Use 2–512 services, at most one million rows and 128 MiB per file in both encoded and reported uncompressed size. The adapter re-encodes typed rows without arbitrary metadata, aliases names and sorts rows. Distinct logical service resolution is the converter's responsibility.

### Private source directory

`catalog.json` must contain source `anon-ops/ops-lite@v2.1`, revision, conversion_audit_sha256 and incidents. The incident list must contain 455 entries, 275 with system TrainTicket, 437 with propagation_scored true across systems. Every entry includes a unique id, system, propagation_scored boolean and a unique sha256. For reserved or ineligible cases the digest identifies the retained upstream artifact. For an eligible TrainTicket case it identifies the canonical file. Keep the original-to-canonical digest mapping with the conversion evidence.

For a propagation-scored TrainTicket record, roots is an array. Single-root entries require family, affected (including the root), edges (ordered source and target pairs in propagation direction), clock_verified and onset_ns. Set clock_verified only if the onset definition, epoch, synchronization and resolution have been verified independently. Set onset_ns to null when unsupported. Unknown time is never zero by implication.

`conversion-audit.json` records the same revision, the evidence for the conversion and boolean confirmations schema_verified, units_verified, label_isolation_verified, testbed_split_verified and release_counts_verified. Record its exact SHA-256 digest in the catalog. Do not set these fields while the upstream schema is unknown.

## Staged execution

Set SOURCE to the private source directory and RUN to a new private directory. The four commands below can be run separately.

```sh
python -m dce_foundation.benchmark.pilot prepare "$SOURCE" "$RUN"
python -m dce_foundation.benchmark.pilot predict "$RUN"
python -m dce_foundation.benchmark.pilot score "$RUN"
python -m dce_foundation.benchmark.pilot audit "$SOURCE" "$RUN"
```

- Prepare freezes the private selection and holdout, code, dependencies and normalized input hashes. Independently retain the returned freeze hash. Check exclusion counts and stratum shortfalls in private.json.
- Predict uses only freeze.json and inputs. Each trusted worker runs with an empty working directory and minimal environment, receives one sanitized Parquet on stdin and returns JSON. This is data-flow separation, not an OS sandbox for hostile model code. For a separately administered worker, transfer only these two inputs and return predictions.json and receipt.json. Keep the worker version identical.
- Score verifies the receipt and reruns predictions before joining them to private labels. Inspect scores.json for paired comparisons, per-family, per-stratum, per-case and overall metrics. The 95% paired intervals use 2,000 resamples with seed 20261228. Very small strata can give degenerate intervals. Onset compares the predicted leader's crossing to the labeled origin time when both exist.
- Audit reselects from the original source, replays inference and compares score bytes. A separate calculation checks core denominators, root rates, F1, onset statistics and paired wins/losses. These digests detect drift. Preserve an independently stored receipt for protection against coordinated file changes.
- Run everything again under a second new RUN directory and compare both scores.json and predictions.json byte for byte. Keep incomplete runs intact. Change of code, inputs, labels or runtime requires a new directory.
- `python -m dce_foundation.benchmark.pilot review "$SOURCE" "$RUN"` refuses synthetic data. It reports missing strata and paired outcomes after external replay. No command trains a model.

## Decision after external validation

First check clock, trace and metric coverage. Resolve missing instrumentation before interpreting unsupported components. Examine whether DCE wins on downstream-dominant origins against **both** baselines. Inspect ambiguity errors and coverage together. Evaluate edge and affected-service errors independently. If graph-only matches DCE, test the contribution of timing and magnitude separately on development data before adding model complexity. If no incremental benefit is supported, record a decision against retraining. Otherwise predeclare one hypothesis, an ablation, eligible metrics and a fresh testbed evaluation before opening the holdout. Keep the original pilot as development evidence after tuning.

## Developer verification

Install `python -m pip install . -r requirements-development.txt` in a fresh environment. From the repository root run:

```sh
python -m pytest -q -rs
python scripts/check_project_governance.py
python scripts/audit_preservation.py
PYTHONPATH=src python scripts/repeat_pilot_controls.py /path/to/new-stress-directory
```

The two preservation commands intentionally report unresolved historical discrepancies. The regression suite separately guards against new failures. The stress check creates 12 time-shifted copies of each control, selects 30 eligible records and requires two isolated runs with identical prediction and score bytes. These copies exercise capacity and determinism only. They do not add independent incidents or satisfy the external gate.
