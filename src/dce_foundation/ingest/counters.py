"""Map declared OTLP cumulative counters without altering the delivery log."""

from dataclasses import dataclass
from hashlib import sha256
import json
import math

from opentelemetry.proto.metrics.v1 import metrics_pb2

from ..representation_v2.temporal import TimedSample

EVENT_KEY = "dce.event_id"
MAX_NS = (1 << 63) - 1


@dataclass(frozen=True)
class CounterPoint:
    sample: TimedSample | None
    reason: str | None = None


def _dimensions(attributes, omit=None):
    # Keep type tags. The strings "1" and "true" must not alias int/bool.
    pairs = {}
    for item in attributes:
        if not item.key or item.key in pairs or not item.value.WhichOneof("value"):
            raise ValueError("invalid_attributes")
        pairs[item.key] = item.value.SerializeToString(deterministic=True).hex()
    pairs.pop(omit, None)
    return pairs


def _point(resource, scope, metric, data_type, point):
    if data_type != "sum" or not metric.sum.is_monotonic or (
        metric.sum.aggregation_temporality != metrics_pb2.AGGREGATION_TEMPORALITY_CUMULATIVE
    ):
        return CounterPoint(None, "unsupported_counter_semantics")
    if not metric.name.strip() or not metric.unit.strip():
        return CounterPoint(None, "missing_metric_identity")
    if not any(a.key == "service.name" and a.value.string_value.strip()
               for a in resource.attributes):
        return CounterPoint(None, "missing_service")
    if point.flags or not point.WhichOneof("value"):
        return CounterPoint(None, "missing_or_flagged_value")
    if not 0 < point.time_unix_nano <= MAX_NS or point.start_time_unix_nano > point.time_unix_nano:
        return CounterPoint(None, "invalid_event_time")
    value = getattr(point, point.WhichOneof("value"))
    if not math.isfinite(value) or value < 0:
        return CounterPoint(None, "invalid_counter_value")
    try:
        identity = [_dimensions(resource.attributes), scope.name, scope.version,
                    _dimensions(scope.attributes), metric.name, metric.unit,
                    _dimensions(point.attributes, EVENT_KEY), point.start_time_unix_nano]
    except ValueError as exc:
        return CounterPoint(None, str(exc))
    series = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    explicit = next((a.value.string_value for a in point.attributes if a.key == EVENT_KEY), None)
    if explicit is not None and not explicit.strip():
        return CounterPoint(None, "invalid_event_id")
    event = f"id:{explicit}" if explicit is not None else f"time:{point.time_unix_nano}"
    return CounterPoint(TimedSample(event, series, point.time_unix_nano, str(value)))


def counter_points(request):
    """Yield one analytical eligibility decision per point, in delivery order."""
    for resource in request.resource_metrics:
        for scoped in resource.scope_metrics:
            for metric in scoped.metrics:
                data_type = metric.WhichOneof("data")
                if data_type:
                    for point in getattr(metric, data_type).data_points:
                        yield _point(resource.resource, scoped.scope, metric, data_type, point)
