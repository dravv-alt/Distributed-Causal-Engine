import copy

import pytest

from dce_foundation.benchmark.isolation import predict
from dce_foundation.benchmark.synthetic import control
from dce_foundation.benchmark.telemetry import decode, encode, sanitize
from dce_foundation.benchmark.worker import infer


@pytest.mark.parametrize("kind", ["downstream", "root"])
def test_controls_separate_graph_from_amplitude(kind):
    row, raw = control(kind)
    payload, ids = sanitize(raw)
    result = infer(payload)
    assert result["strongest"]["ranking"][0][0] == ids["gateway" if kind == "downstream" else "db"]
    assert result["graph"]["ranking"][0][0] == ids["db"]
    dce = result["dce"]
    assert dce["ranking"][0][0] == ids["db"]
    assert dce["edges"] == sorted([ids[a], ids[b]] for a, b in row["edges"])
    assert dce["affected"] == sorted(ids.values())
    assert dce["onset_ns"] == row["onset_ns"]
    assert dce["causal_claim"] is False
    assert "neural_anomaly" not in dce["evidence"][0]["components"]


def test_indistinguishable_causes_and_missing_time():
    result = infer(sanitize(control("ambiguous")[1])[0])
    assert all(m["status"] == "ABSTAIN" for m in result.values())
    assert result["dce"]["onset_ns"] is None
    incomplete = infer(sanitize(control("incomplete")[1])[0])
    assert incomplete["dce"]["status"] == "ABSTAIN"
    assert incomplete["graph"]["status"] == incomplete["strongest"]["status"] == "UNSUPPORTED"
    assert all(incomplete["dce"][k] is None for k in ("affected", "edges", "onset_ns"))


def test_worker_sees_only_canonical_bytes_even_when_private_context_changes(tmp_path, monkeypatch):
    row, raw = control("root")
    clean, _ = sanitize(raw)
    original = predict(clean)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GROUND_TRUTH", "other-service")
    changed = copy.deepcopy(row)
    changed.update(roots=["gateway"], onset_ns=99, edges=[["gateway", "checkout"]])
    (tmp_path / "labels.txt").write_text(str(changed))
    assert predict(clean) == original == infer(clean)


def test_no_trace_coverage_and_reversed_direction():
    points = decode(control("root")[1])
    no_calls = [r for r in points if r["measure"] != "span"]
    metrics = infer(sanitize(encode(no_calls))[0])
    assert metrics["dce"]["edges"] is None
    assert metrics["graph"]["status"] == "UNSUPPORTED"
    assert metrics["dce"]["status"] == "CANDIDATE"
    for point in points:
        if point["peer"]:
            point["peer"], point["service"] = point["service"], point["peer"]
    result = infer(sanitize(encode(points))[0])
    assert result["dce"]["edges"] == []
