"""Strict local interchange for the pilot, independent of any upstream layout."""

import math
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from statistics import median

import pyarrow as pa
import pyarrow.parquet as pq

SCHEMA = pa.schema([
    ("service", pa.string()), ("time_ns", pa.int64()), ("measure", pa.string()),
    ("value", pa.float64()), ("peer", pa.string()),
])
FLOORS = {"latency_ms": 1.0, "error_ratio": 0.01}
MAX_ROWS = 1_000_000
MAX_BYTES = 128 * 1024 * 1024
MAX_SERVICES = 512


@dataclass(frozen=True)
class Features:
    services: tuple[str, ...]
    strengths: dict[str, float]
    onsets: dict[str, int]
    calls: tuple[tuple[str, str], ...]
    covered: frozenset[str]


def encode(rows):
    """Always rebuild typed columns, discarding source metadata and filenames."""
    sink = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), sink, compression="NONE",
                   use_dictionary=False, write_statistics=False, store_schema=False)
    return sink.getvalue().to_pybytes()


def decode(payload):
    if len(payload) > MAX_BYTES:
        raise ValueError("Parquet exceeds pilot limit")
    file = pq.ParquetFile(pa.BufferReader(payload))
    if not file.schema_arrow.equals(SCHEMA):
        raise ValueError("unexpected telemetry schema")
    if not 0 < file.metadata.num_rows <= MAX_ROWS or sum(
        file.metadata.row_group(i).total_byte_size for i in range(file.num_row_groups)
    ) > MAX_BYTES:
        raise ValueError("empty or excessive telemetry")
    rows = file.read(use_threads=False).to_pylist()
    seen = set()
    for row in rows:
        service, ns, measure, value, peer = (row[k] for k in SCHEMA.names)
        for name in (service, peer) if peer is not None else (service,):
            if not name or name.strip() != name or len(name) > 512:
                raise ValueError("invalid service identity")
        if ns is not None and ns < 0:
            raise ValueError("negative timestamp")
        if measure == "span":
            if value is not None:
                raise ValueError("span cannot carry a metric value")
            continue
        if measure not in FLOORS or peer is not None:
            raise ValueError("unknown measure or unexpected metric peer")
        if value is None or not math.isfinite(value) or value < 0 or (
            measure == "error_ratio" and value > 1
        ):
            raise ValueError("invalid telemetry value")
        key = service, ns, measure
        if ns is not None and key in seen:
            raise ValueError("duplicate metric timestamp")
        seen.add(key)
    return rows


def services(rows):
    names = {r[k] for r in rows for k in ("service", "peer") if r[k] is not None}
    if not 2 <= len(names) <= MAX_SERVICES:
        raise ValueError("invalid service count")
    return names


def sanitize(payload):
    """Evaluator-only. No case name, truth, original IDs or metadata cross the boundary."""
    rows = decode(payload)
    ordered = sorted(services(rows), key=lambda s: sha256(s.encode()).hexdigest())
    aliases = {name: f"s{i:04d}" for i, name in enumerate(ordered)}
    for row in rows:
        row["service"] = aliases[row["service"]]
        row["peer"] = aliases.get(row["peer"])
    # Do not let file or row order encode a candidate preference.
    rows.sort(key=lambda r: (r["service"], r["measure"], r["time_ns"] or 0,
                             r["time_ns"] is None, r["peer"] or "", r["value"] or 0))
    return encode(rows), aliases


def features(payload):
    """Consume only canonical anonymous bytes, without any evaluator context."""
    rows = decode(payload)
    names = tuple(sorted(services(rows)))
    if names != tuple(f"s{i:04d}" for i in range(len(names))) or encode(rows) != payload:
        raise ValueError("worker requires sanitized canonical Parquet")
    series = defaultdict(list)
    covered, calls = set(), set()
    for row in rows:
        service, ns, measure, value, peer = (row[k] for k in SCHEMA.names)
        if measure == "span":
            covered.add(service)
            if peer and peer != service:
                calls.add((service, peer))
        else:
            series[measure, service].append((ns, value))
    strengths, onsets = {}, {}
    for measure, floor in FLOORS.items():
        if not all(len(series[measure, name]) >= 9 and
                   all(t is not None for t, _ in series[measure, name]) for name in names):
            continue
        for name in names:
            samples = sorted(series[measure, name])
            n = len(samples) // 3
            reference = [v for _, v in samples[:n]]
            center = median(reference)
            scale = max(floor, 1.4826 * median(abs(v - center) for v in reference))
            if not math.isfinite(scale) or not math.isfinite(center):
                raise ValueError("invalid reference scale")
            for t, value in samples[n:]:
                strength = max(0.0, (value - center) / scale)
                strengths[name] = max(strengths.get(name, 0), strength)
                if strength >= 3:
                    onsets[name] = min(t, onsets.get(name, t))
    return Features(names, strengths, onsets, tuple(sorted(calls)), frozenset(covered))
