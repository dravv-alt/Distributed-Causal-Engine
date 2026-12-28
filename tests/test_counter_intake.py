import asyncio

import httpx
import pytest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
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
