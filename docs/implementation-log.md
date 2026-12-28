# Implementation log

## Engineering workflow

Task `fa2d718` replaced the fixed E003 checkpoint in the agent instructions with a reusable engineering workflow. Research records remain unchanged. Future tasks must establish current scope and evidence from the checkout.

- `git diff --check` passed.
- `rg "^## " AGENTS.md` returned all five workflow sections in order.
- `git show -s --format="%h %an <%ae> | %cn <%ce>" HEAD` confirmed the requested author and committer.

No product code changed, so application tests were not run. No new failures required regression coverage. Publishing requires an authorized remote and branch.

## Phase 1 — Evidence contracts, external verification pending

Checklist 4876e8e. Split auditor 8240702, preservation triage 2a36d74 and pilot protocol d2178ab. The [inventory](evidence-inventory.md) details the existing discrepancies. The [protocol](blind-rca-protocol.md) fixes selection and scoring before exposure.

- `venv/bin/python -m pytest -q -rs` went from 129 to 134 passes with the same four original OpenRCA archive skips. Targeted `venv/bin/python -m pytest -q tests/test_benchmark_splits.py` passed 3 and `venv/bin/python -m pytest -q tests/test_preservation_audit.py` passed 2.
- `PYTHONPATH=src venv/bin/python -m dce_foundation.benchmark.e036` reproduced 114/150 overlapping evaluation rows. Grouped partitions had no shared families, exact strings or near-duplicate clusters. This small-corpus check has quadratic phrase comparisons and cannot identify all semantic paraphrases.
- `venv/bin/python scripts/check_project_governance.py` and `venv/bin/python scripts/audit_preservation.py` exited 1 for the pre-existing eight missing and six changed files. Four match after CRLF conversion. No protected bytes were edited.
- `git diff --check` passed. No repository-wide lint or typecheck command is configured.
- `curl -fsSL --max-filesize 2000000 -o /dev/null -w "%{http_code}" https://huggingface.co/api/datasets/anon-ops/ops-lite` failed with proxy 403. The network draft requests access to huggingface.co. Verify release and any required download hosts after access is applied. No external pilot or training. Diagnosis and intake work are independent of this dependency.

## Phase 2 — Diagnostic evidence correctness

Tasks 2c5576d and 9008d25. A zero is a comparison value only. A symptom requires an event time. A positive measured or neural anomaly may support non-temporal ranking. The ordinal scores are uncalibrated. Ties and insufficient support return ABSTAIN and UNKNOWN. Reverse traversal records deterministic shortest witness paths, excluding self and unrelated branches. These are ranking hypotheses, not proof of origin.

- `venv/bin/python -m pytest -q tests/test_diagnosis.py --tb=no` initially had 8 failures and 6 passes. Both reported A → B false nominations reproduced. Other cases covered the new result contract, missing metric kind and malformed scores. All 14 passed after 2c5576d.
- `venv/bin/python -m pytest -q tests/test_diagnosis.py --tb=short` then reproduced 2 failures among 25 tests. A cycle credited its origin and an unrelated D → C edge appeared in C's evidence. Both are now guarded. `venv/bin/python -m pytest -q tests/test_diagnosis.py` passed 25.
- `venv/bin/python -m pytest -q -rs` passed 159 with four unavailable original OpenRCA archive skips. `git diff --check` passed. No external quality measurement. The next independent component is transactional OTLP processing.

## Phase 3 — Transactional OTLP counters

98eb939 adds explicit eligibility and missing installation dependencies. 5bde68b connects the [bounded counter projection](counter-intake.md) to the receiver and replay. The raw log is the durable source of truth. Rebuilding from one snapshot avoids partial analytical commits but requires a complete scan. Deduplication is per series within a requested interval.

- `venv/bin/python -m pytest -q tests/test_counter_intake.py -k retry --tb=short` initially failed all four cases because the counter endpoint was absent. `venv/bin/python -m pytest -q tests/test_counter_intake.py tests/test_otlp_intake.py --tb=short` passed 37 after implementation. Tests include invalid inputs, conflicting IDs, duplicate delivery, restarts, bounded lateness, resource isolation and CLI parity.
- `uv pip check --python venv/bin/python` passed after a read-only cache lock failure in the sandbox. Use UV_CACHE_DIR in a writable workspace for repeat runs.
- Ran the Uvicorn command and HTTP query in the counter guide on a fresh database. An HTTPX client posted metric_request fixtures (seed 1 at 10, invalid -1 at 80, correction 3 at 20 twice). Observed watermarks 10, 10, 20, 20, delta 2, two accepted points, one invalid and one duplicate. Fresh SQLite replay agreed. The local server was stopped.
- `venv/bin/python -m pytest -q -rs` passed 188 with the same four skips. `git diff --check` passed. The pilot uses a separate Parquet interface so OTLP success cannot establish external ranking performance.
