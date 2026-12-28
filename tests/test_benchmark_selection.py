from hashlib import sha256

import pytest

from dce_foundation.benchmark.selection import RELEASE, screen, select
from dce_foundation.benchmark.synthetic import catalog, control


def test_stratified_cap_and_order_independence_without_holdout_reads():
    data, files = catalog(12)
    reserve = {"id": "reserved", "sha256": "a" * 64, "system": "Other", "propagation_scored": True}
    data["incidents"].append(reserve)
    plan = select(data, files.__getitem__)
    assert len(plan["selected"]) == 30
    assert plan["eligible"] == {"root": 12, "downstream": 12, "ambiguous": 12}
    assert plan["exclusions"] == {"insufficient_reference": 12}
    assert plan["reserved"] == [("reserved", "a" * 64)]
    data["incidents"].reverse()
    assert select(data, files.__getitem__) == plan
    for group in plan["eligible"]:
        assert sum(r["stratum"] == group for r in plan["selected"]) == 10


def test_deterministic_backfill_keeps_shortfalls():
    data, files = catalog(16)
    data["incidents"] = [r for r in data["incidents"] if "ambiguous" not in r["id"]]
    result = select(data, files.__getitem__)
    assert result["eligible"]["ambiguous"] == 0
    assert len(result["selected"]) == 30


def test_eligibility_and_cyclic_two_node_walk():
    row, _ = control("root")
    assert screen(row) is None
    assert screen(row | {"roots": ["db", "checkout"]}) == "root_count"
    assert screen(row | {"propagation_scored": False}) == "unscored"
    assert screen(row | {"edges": [["db", "checkout"], ["checkout", "db"]]}) == "no_multihop_path"
    with pytest.raises(ValueError, match="propagation edge"):
        screen(row | {"edges": [["db", "foreign"]]})


def test_duplicate_and_corrupt_inputs_are_blockers():
    data, files = catalog()
    with pytest.raises(ValueError, match="digest"):
        select(data, lambda _: b"wrong bytes")
    row = data["incidents"][0]
    data["incidents"].append(row | {"system": "Other", "id": "reserved"})
    with pytest.raises(ValueError, match="duplicate telemetry"):
        select(data, files.__getitem__)


def test_external_gate_requires_verified_counts_and_minimum_sample():
    data, files = catalog()
    data.update(source=RELEASE, revision="a" * 40, conversion_audit_sha256="c" * 64)
    with pytest.raises(ValueError, match="release counts"):
        select(data, files.__getitem__)
    # Simulate a full index with only three usable incidents. Unselected records
    # lack files and must never be opened. This is not a release verification.
    for n in range(4, 455):
        data["incidents"].append({
            "id": str(n), "system": "TrainTicket" if n < 275 else "Other",
            "roots": [], "propagation_scored": n < 437,
            "sha256": sha256(str(n).encode()).hexdigest(),
        })
    with pytest.raises(ValueError, match="at least 20 eligible incidents, found 3"):
        select(data, files.__getitem__)
