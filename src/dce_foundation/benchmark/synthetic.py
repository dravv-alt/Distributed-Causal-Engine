"""Deterministic software controls only. Never pass these off as released incidents."""

from .selection import digest
from .telemetry import encode

CONTROLS = ("downstream", "ambiguous", "root", "incomplete")


def control(kind, index=0):
    if kind not in CONTROLS:
        raise ValueError("unknown control")
    base = 1_000_000_000 * (index + 1)
    shifts = {"db": 5, "checkout": 7, "gateway": 12}
    if kind == "root":
        shifts = {"db": 12, "checkout": 7, "gateway": 5}
    if kind == "ambiguous":
        shifts = {"db": 12, "checkout": 7, "gateway": 5, "cache": 12}
    onset = {"db": 4, "checkout": 6, "gateway": 8, "cache": 4}
    rows = []
    for name, shift in shifts.items():
        rows.extend({"service": name, "time_ns": None if kind == "incomplete" else base + t,
                     "measure": "latency_ms", "value": 10 + (shift if t >= onset[name] else 0)}
                    for t in range(12))
        if kind != "incomplete":
            rows.append({"service": name, "measure": "span", "time_ns": base})
    for caller, callee in [("gateway", "checkout"), ("checkout", "db"), ("checkout", "cache")]:
        if callee in shifts and (kind != "incomplete" or caller == "gateway"):
            rows.append({"service": caller, "measure": "span", "peer": callee, "time_ns": base})
    payload = encode(rows)
    row = {
        "id": f"control-{kind}-{index}", "system": "TrainTicket",
        "propagation_scored": True, "roots": ["db"], "family": "synthetic-shift",
        "affected": ["db", "checkout", "gateway"],
        "edges": [["db", "checkout"], ["checkout", "gateway"]],
        "onset_ns": base + 4, "clock_verified": kind != "incomplete", "sha256": digest(payload),
    }
    return row, payload


def catalog(copies=1):
    records, files = [], {}
    for index in range(copies):
        for kind in CONTROLS:
            row, payload = control(kind, index)
            records.append(row)
            files[row["sha256"]] = payload
    return {"source": "synthetic", "revision": "controls-v1", "incidents": records}, files
