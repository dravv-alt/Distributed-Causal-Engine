"""Bounded event-time view of a snapshot of the raw OTLP log."""

from collections import Counter
from decimal import Decimal

from ..representation_v2.temporal import TimedSample
from ..representation_v2.temporal_transactional import (
    TransactionalEventTimeWindowAccumulator,
)
from .counters import MAX_NS, counter_points
from .otlp import request_type

MAX_WINDOWS = 1024
MAX_CELLS = 50_000
MAX_POINTS = 100_000


class _Series(TransactionalEventTimeWindowAccumulator):
    def __init__(self, start_ns, end_ns, window_ns, lateness_ns):
        super().__init__(start_ns, end_ns, window_ns, lateness_ns)
        self.by_id: dict[str, TimedSample] = {}
        self.by_time: dict[int, Decimal] = {}

    def observe(self, sample):
        previous = self.by_id.get(sample.event_id)
        value = Decimal(sample.value)
        if previous is not None:
            if previous.event_ns != sample.event_ns or Decimal(previous.value) != value:
                return "conflicting_event_id"
            return "duplicate_event_id"
        if self.by_time.get(sample.event_ns, value) != value:
            return "conflicting_timestamp"
        self.ingest(sample)
        if len(self._accepted) == len(self.by_id):
            return self._rejected[-1]["reason"]
        self.by_id[sample.event_id] = sample
        self.by_time[sample.event_ns] = value
        return "accepted"

    def snapshot(self, key):
        maximum = max(self.by_time)
        return {"series_id": key, "max_event_ns": maximum,
                "watermark_ns": maximum - self.allowed_lateness_ns,
                **self.result()}


def project(batches, start_ns, end_ns, window_ns, allowed_lateness_ns):
    """Replay complete receipts. Never silently truncate or return a partial view."""
    if not (0 <= start_ns < end_ns <= MAX_NS + 1 and 0 <= allowed_lateness_ns <= MAX_NS
            and window_ns > 0 and (end_ns - start_ns) % window_ns == 0):
        raise ValueError("invalid counter window bounds or lateness")
    count = (end_ns - start_ns) // window_ns
    if count > MAX_WINDOWS:
        raise ValueError("too many windows")
    series = {}
    outcomes = Counter()
    last = 0
    points = 0
    for last, payload in batches:
        request = request_type("metrics").FromString(payload)
        for decision in counter_points(request):
            points += 1
            if points > MAX_POINTS:
                raise ValueError("counter projection point limit exceeded")
            sample = decision.sample
            if sample is None:
                outcomes[decision.reason] += 1
                continue
            if not start_ns <= sample.event_ns < end_ns:
                outcomes["out_of_window"] += 1
                continue
            if sample.series_id not in series:
                if (len(series) + 1) * count > MAX_CELLS:
                    raise ValueError("counter projection cell limit exceeded")
                series[sample.series_id] = _Series(start_ns, end_ns, window_ns, allowed_lateness_ns)
            outcomes[series[sample.series_id].observe(sample)] += 1
    return {
        "last_metric_sequence": last,
        "outcomes": dict(outcomes),
        "series": [series[key].snapshot(key) for key in sorted(series)],
    }
