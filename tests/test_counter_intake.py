import asyncio

import httpx
import pytest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)
from opentelemetry.proto.metrics.v1 import metrics_pb2

from dce_foundation.ingest.app import PROTOBUF_CONTENT_TYPE, create_app
from dce_foundation.ingest.counters import counter_points


def metric_request(value=1, event_id="x", ns=20, service="api", route="/"):
    request = ExportMetricsServiceRequest()
    rm = request.resource_metrics.add()
    rm.resource.attributes.add(key="service.name").value.string_value = service
    metric = rm.scope_metrics.add().metrics.add(name="counter", unit="{request}")
    metric.sum.aggregation_temporality = metrics_pb2.AGGREGATION_TEMPORALITY_CUMULATIVE
    metric.sum.is_monotonic = True
    point = metric.sum.data_points.add(time_unix_nano=ns)
    if value is not None:
        point.as_double = value
    if event_id is not None:
        point.attributes.add(key="dce.event_id").value.string_value = event_id
    point.attributes.add(key="route").value.string_value = route
    return request


def first(request):
    return next(counter_points(request))


def metric(request):
    return request.resource_metrics[0].scope_metrics[0].metrics[0]


def test_identity_is_independent_of_value_and_attribute_order():
    original = first(metric_request()).sample
    other = metric_request(2, ns=25)
    metric(other).sum.data_points[0].attributes.reverse()
    corrected = first(other).sample
    assert original.series_id == corrected.series_id
    assert original.event_id == corrected.event_id
    assert original.series_id != first(metric_request(route="/other")).sample.series_id
    assert original.series_id != first(metric_request(service="db")).sample.series_id
    assert original.series_id == first(metric_request(event_id="y")).sample.series_id
    assert first(metric_request(event_id=None)).sample.event_id == "time:20"


@pytest.mark.parametrize("kwargs,reason", [
    ({"value": None}, "missing_or_flagged_value"),
    ({"value": -1}, "invalid_counter_value"),
    ({"value": float("nan")}, "invalid_counter_value"),
    ({"value": float("inf")}, "invalid_counter_value"),
    ({"ns": 0}, "invalid_event_time"),
    ({"ns": 2**63}, "invalid_event_time"),
    ({"service": ""}, "missing_service"),
    ({"event_id": " "}, "invalid_event_id"),
])
def test_unsupported_input_never_produces_samples(kwargs, reason):
    decision = first(metric_request(**kwargs))
    assert decision.sample is None
    assert decision.reason == reason


@pytest.mark.parametrize("kind", ["gauge", "delta", "untyped", "nonmonotone"])
def test_counter_semantics_are_explicit(kind):
    req = metric_request()
    item = metric(req)
    if kind == "gauge":
        item.gauge.data_points.add(as_double=1, time_unix_nano=1)
    elif kind == "nonmonotone":
        item.sum.is_monotonic = False
    else:
        item.sum.aggregation_temporality = int(kind == "delta")
    assert first(req).reason == "unsupported_counter_semantics"


def test_flags_and_malformed_attributes():
    req = metric_request()
    point = metric(req).sum.data_points[0]
    point.flags = 1
    assert first(req).reason == "missing_or_flagged_value"
    point.flags = 0
    point.attributes.add(key="route").value.string_value = "oops"
    assert first(req).reason == "invalid_attributes"

async def send(app, req):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://dce.test") as client:
        return await client.post("/v1/metrics", content=req.SerializeToString(),
                                 headers={"content-type": PROTOBUF_CONTENT_TYPE})


def test_receipt_retains_bytes_when_analytics_quarantines(tmp_path):
    app = create_app(tmp_path / "raw.sqlite")
    req = metric_request()
    metric(req).sum.data_points.add(time_unix_nano=2**63, as_double=1)
    metric(req).sum.data_points.add(time_unix_nano=50, as_double=float("nan"))
    assert asyncio.run(send(app, req)).status_code == 200
    batch, = app.state.store.replay(include_payload=True)
    assert batch.payload == req.SerializeToString()
    assert batch.summary["counter_eligibility"] == {
        "eligible": 1, "invalid_event_time": 1, "invalid_counter_value": 1,
    }
    assert batch.event_time_max_unix_nano == 50

async def snapshot(app, **kwargs):
    params = {"start_ns": 0, "end_ns": 100, "window_ns": 10, "allowed_lateness_ns": 0}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://dce.test") as client:
        return await client.get("/v1/counters", params=params | kwargs)


@pytest.mark.parametrize("invalid", [float("inf"), float("nan"), -1, None])
def test_retry_duplicate_watermark_restart_and_replay(tmp_path, invalid):
    db = tmp_path / "raw.sqlite"
    app = create_app(db)
    assert asyncio.run(send(app, metric_request(1, "seed", 10))).status_code == 200
    before = asyncio.run(snapshot(app)).json()
    assert asyncio.run(send(app, metric_request(invalid, "retry", 80))).status_code == 200
    after = asyncio.run(snapshot(app)).json()
    assert before["series"] == after["series"]
    assert after["series"][0]["watermark_ns"] == 10
    for _ in range(2):
        assert asyncio.run(send(app, metric_request(3, "retry", 20))).status_code == 200
    final = asyncio.run(snapshot(app)).json()
    series, = final["series"]
    assert series["accepted_ids"] == ["id:retry", "id:seed"]
    assert series["watermark_ns"] == series["max_event_ns"] == 20
    assert series["windows"][2]["counter_delta_total"] == "2.0"
    assert series["windows"][2]["sample_count"] == 1
    assert final["outcomes"]["duplicate_event_id"] == 1
    assert len(app.state.store.replay()) == 4
    assert asyncio.run(snapshot(create_app(db))).json() == final
    assert app.state.store.counter_windows(0, 100, 10, 0) == final

def test_watermarks_are_per_series_and_lateness_boundary_is_inclusive(tmp_path):
    app = create_app(tmp_path / "multi.sqlite")
    for req in [metric_request(4, "high", 60), metric_request(3, "edge", 50),
                metric_request(2, "late", 49), metric_request(4, "high", 5, service="db"),
                metric_request(4, "same-value", 61), metric_request(9, "high", 62),
                metric_request(9, "collision", 61), metric_request(1, "end", 100)]:
        assert asyncio.run(send(app, req)).status_code == 200
    body = asyncio.run(snapshot(app, allowed_lateness_ns=10)).json()
    assert body["outcomes"] == {
        "accepted": 4, "beyond_allowed_lateness": 1, "out_of_window": 1,
        "conflicting_event_id": 1, "conflicting_timestamp": 1,
    }
    assert sorted(row["watermark_ns"] for row in body["series"]) == [-5, 51]
    api = next(row for row in body["series"] if row["max_event_ns"] == 61)
    assert api["windows"][6]["counter_delta_total"] == "1.0"
    assert api["windows"][6]["counter_delta_count"] == 2


def test_unsupported_and_valid_points_share_a_raw_batch(tmp_path):
    app = create_app(tmp_path / "mixed.sqlite")
    req = metric_request()
    metric(req).sum.data_points.add(time_unix_nano=50, as_double=-1)
    req.resource_metrics[0].scope_metrics[0].metrics.add(name="temp").gauge.data_points.add(as_int=3)
    assert asyncio.run(send(app, req)).status_code == 200
    assert asyncio.run(snapshot(app)).json()["outcomes"] == {
        "accepted": 1, "invalid_counter_value": 1, "unsupported_counter_semantics": 1,
    }


@pytest.mark.parametrize("bounds", [
    {"start_ns": -1}, {"end_ns": 0}, {"window_ns": 0}, {"window_ns": 13},
    {"allowed_lateness_ns": -1}, {"window_ns": 1, "end_ns": 1025},
])
def test_invalid_or_excessive_windows_return_no_partial_view(tmp_path, bounds):
    app = create_app(tmp_path / "bounds.sqlite")
    assert asyncio.run(snapshot(app, **bounds)).status_code == 422


def test_projection_limit_and_cli_restart(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from dce_foundation.ingest import projection, replay

    db = tmp_path / "cli.sqlite"
    app = create_app(db)
    assert asyncio.run(send(app, metric_request())).status_code == 200
    monkeypatch.setattr(sys, "argv", ["replay", "--database", str(db), "--counters", "0", "100", "10", "0"])
    replay.main()
    assert json.loads(capsys.readouterr().out) == asyncio.run(snapshot(app)).json()
    monkeypatch.setattr(projection, "MAX_CELLS", 1)
    assert asyncio.run(snapshot(app)).status_code == 422
    monkeypatch.setattr(projection, "MAX_POINTS", 0)
    assert asyncio.run(snapshot(app)).status_code == 422
    monkeypatch.setattr(sys, "argv", sys.argv + ["--after-sequence", "1"])
    with pytest.raises(SystemExit, match="2"):
        replay.main()


def test_cumulative_epoch_and_fallback_identity(tmp_path):
    app = create_app(tmp_path / "epochs.sqlite")
    for start in [1, 1, 2]:
        req = metric_request(1, None, 10)
        metric(req).sum.data_points[0].start_time_unix_nano = start
        asyncio.run(send(app, req))
    body = asyncio.run(snapshot(app)).json()
    assert body["outcomes"] == {"accepted": 2, "duplicate_event_id": 1}
    assert len(body["series"]) == 2
