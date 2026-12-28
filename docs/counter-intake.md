# Cumulative counter view

The raw [OTLP receiver](otlp-intake-slice.md) acknowledges durable batch delivery. A successful POST does not guarantee analytical acceptance. Raw payloads, including duplicates, remain available. New metric batches include a counter_eligibility histogram in their replay summary. Older batches need no migration.

## Running locally

Install `requirements-ingest.txt` and the foundation. Set DCE_INTAKE_DB to a new local SQLite file if the default log is unsuitable. Run:

```sh
PYTHONPATH=src python -m uvicorn dce_foundation.ingest.app:app --host 127.0.0.1 --port 18761
```

After posting binary OTLP to /v1/metrics, query the actual event range in Unix nanoseconds. These examples use the same tiny synthetic interval as the regression tests. Supply the server's database path to the replay command.

```sh
curl -fsS 'http://127.0.0.1:18761/v1/counters?start_ns=0&end_ns=100&window_ns=10&allowed_lateness_ns=0'
PYTHONPATH=src python -m dce_foundation.ingest.replay --database "$DCE_INTAKE_DB" --counters 0 100 10 0
```

## Interpretation

- Accept only cumulative monotonic sums with a service, metric name, declared unit, valid dimensions, unflagged finite nonnegative number and positive signed-64-bit event time. Reject ambiguous attribute keys. Unknown metric semantics, missing data and invalid values remain in the raw log with reason counts. Timestamps beyond SQLite's integer range stay in raw bytes and are excluded from indexed timestamp summaries.
- The series digest covers typed resource attributes, scope name/version/attributes, metric name and unit, point dimensions excluding dce.event_id, and counter start epoch. A changed epoch creates a distinct series. Nested attribute encodings must be stable. IDs are unique within the series. Use a nonblank string point attribute dce.event_id to survive timestamp corrections. Otherwise the timestamp is the ID.
- Read a single receipt-order SQLite snapshot and reconstruct the requested half-open interval with a fresh transactional accumulator per series. An invalid value cannot reserve an ID or move the watermark. The first accepted sample wins. Repeating it is a duplicate. Reusing its ID for different content or assigning contradictory values to one timestamp produces a conflict. Different logical IDs can carry the same numeric value.
- Watermark equals maximum accepted event time minus allowed lateness. Equality is allowed. A late valid sample is terminal in this projection. Counter deltas are calculated in event order, using the first in-range value as reference. Decreases count as resets. Outcomes include raw eligibility errors across the scanned log and out-of-window counts. Query bounds define the deduplication and aggregation scope. No global exactly-once transport or persistent streaming watermark is claimed.
- This bounded local view trades replay cost for deterministic recovery. It scans the complete metric log, including on restart. It rejects invalid bounds, over 1,024 windows, over 50,000 series-window cells or over 100,000 scanned points with HTTP 422, never a partial aggregate. The replay CLI disallows a receipt offset with counters. Use a new log for larger experiments. Do not expose the local inspection endpoints publicly.
