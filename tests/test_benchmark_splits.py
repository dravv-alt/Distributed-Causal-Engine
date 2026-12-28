from pathlib import Path

import pytest

from dce_foundation.benchmark.e036 import EXPERIMENT, reconstruct, report
from dce_foundation.benchmark.splits import Message, audit, split

ROOT = Path(__file__).parents[1]


def test_historical_leakage_and_candidate_manifest():
    result = report(ROOT)
    assert result["sha256"] == {
        "test": "6c1604c196d26eb062bd2c92d79313f3e5103bf395521771b34585f4354f43fa",
        "train": "82dd55831267464bc1f4ea47322fae13ae5cb7afe282addd9618b67befdbfc07",
    }
    assert not result["original"]["clean"]
    pair = result["original"]["pairs"]["test/train"]
    assert pair["matching_rows"]["test"] == 114
    assert pair["exact_strings"] == 45
    assert pair["shared_families"] == pair["shared_clusters"] == 12
    assert result["grouped"]["clean"]
    assert result["grouped_counts"] == {"train": 224, "validation": 113, "test": 113}
    parts, _ = reconstruct(ROOT / EXPERIMENT / "generate.py")
    rows = parts["train"] + parts["test"]
    assert split(rows) == split(reversed(rows))
    assert {r.key for r in rows} == {k for part in result["grouped_manifest"].values() for k in part}
    assert result["manifest_sha256"] == "d3b4bcefdeb0cb49f0e4e95b600f5c8f079b94ab55672cee24686169cee2ed1e"


def test_clustering_transitive_across_family_and_text():
    a = Message("a", "worker=3 checkout connection expired", "one", "x")
    b = Message("b", "worker=4 checkout connection expires", "two", "x")
    c = Message("c", "database unavailable", "two", "x")
    assert not audit({"train": [a, b], "test": [c]})["clean"]
    assert audit({"train": [a], "test": [b, c]})["pairs"]["test/train"]["shared_clusters"] == 1
    with pytest.raises(ValueError, match="three independent"):
        split([a, b, c])


def test_fail_closed_for_inconsistent_corpus():
    a = Message("a", "timeout", "one", "x")
    b = Message("b", "timeout", "two", "y")
    with pytest.raises(ValueError, match="spans classes"):
        split([a, b])
    with pytest.raises(ValueError, match="unique"):
        audit({"train": [a], "test": [a]})
    with pytest.raises(ValueError, match="populated"):
        audit({"train": [a], "test": []})
    report = audit({"train": [a], "test": [Message("b", "fine", "two", "y")]})
    assert not report["clean"]
    assert report["missing_classes"] == {"train": ["y"], "test": ["x"]}
