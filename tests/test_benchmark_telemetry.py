import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from dce_foundation.benchmark.telemetry import (
    SCHEMA,
    decode,
    encode,
    features,
    sanitize,
)


def rows():
    return [{"service": name, "time_ns": t, "measure": "latency_ms", "value": 10 + (t if t > 3 else 0)}
            for name in ("root=database", "frontend") for t in range(9)]


def test_no_metadata_or_service_identifiers_cross_boundary():
    sink = pa.BufferOutputStream()
    table = pa.Table.from_pylist(rows(), schema=SCHEMA)
    pq.write_table(table.replace_schema_metadata({"root": "secret-case"}), sink)
    raw = sink.getvalue().to_pybytes()
    clean, aliases = sanitize(raw)
    assert b"secret-case" not in clean and b"database" not in clean
    assert sanitize(encode(rows()[::-1])) == (clean, aliases)
    assert set(features(clean).strengths.values()) == {8}
    assert set(features(clean).onsets.values()) == {4}
    with pytest.raises(ValueError, match="sanitized"):
        features(raw)


@pytest.mark.parametrize("key", ["root", "case", "injection", "window", "causal_graph", "label"])
def test_reject_extra_columns(key):
    sink = pa.BufferOutputStream()
    pq.write_table(pa.table({**pa.Table.from_pylist(rows(), schema=SCHEMA).to_pydict(),
                             key: ["x"] * len(rows())}), sink)
    with pytest.raises(ValueError, match="schema"):
        sanitize(sink.getvalue().to_pybytes())


@pytest.mark.parametrize("change", [{"measure": "root"}, {"value": float("nan")},
                                    {"time_ns": -1}, {"peer": "other"}, {"service": " "}])
def test_bad_rows_fail_closed(change):
    data = rows()
    data[0].update(change)
    with pytest.raises(ValueError):
        decode(encode(data))


def test_incomplete_comparisons_are_not_zeros():
    r = rows()
    assert not features(sanitize(encode(r[:-1]))[0]).strengths
    r[0]["time_ns"] = None
    assert not features(sanitize(encode(r))[0]).onsets
    with pytest.raises(ValueError, match="duplicate"):
        sanitize(encode(r + [r[-1]]))
