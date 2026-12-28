import pytest

from dce_foundation.diagnosis import EvidenceSignal, rank_candidates
from dce_foundation.representation_v2.model import Dependency, Relation, SourceRef


def call(caller="A", callee="B", **kwargs):
    return Dependency(f"{caller}>{callee}", caller, callee, Relation.CALLS,
                      ("span",), SourceRef("probe", "trace", 1, {}), **kwargs)


def anomaly(name, value, ns=None, kind="neural_anomaly"):
    return EvidenceSignal("score-" + name, name, kind, ns, value)


def rank(signals, edges=None, coverage=("A", "B")):
    return rank_candidates(("A", "B"), [call()] if edges is None else edges, signals, coverage)


@pytest.mark.parametrize("signals", [
    [EvidenceSignal("s", "A", "symptom")],
    [anomaly("A", 0)],
    [anomaly("A", 0, 1), anomaly("B", 0, 2)],
    [],
])
def test_no_qualifying_evidence_cannot_nominate_callee(signals):
    result = rank(signals)
    assert result["status"] == "ABSTAIN"
    assert result["diagnosis"] == "UNKNOWN"
    assert result["reason"] == "insufficient_qualifying_evidence"
    assert not result["ranked_candidates"]
    assert not result["causal_claim"]


def test_non_temporal_evidence_still_compares_without_timing_claims():
    result = rank([anomaly("A", 0.1), anomaly("B", 0.9)])
    assert result["status"] == "CANDIDATE"
    assert result["ranked_candidates"][0]["resource_id"] == "B"
    assert result["score_type"] == "within_case_ordinal_mean"
    assert "earliest_observed_signal" not in result["components_used"]
    assert not result["causal_claim"]


def test_zero_is_a_comparison_value_but_never_a_symptom():
    result = rank([anomaly("A", 0, 10), anomaly("B", 0.9, 20)])
    assert result["diagnosis"] == "B"
    assert "neural_anomaly" in result["components_used"]
    assert "earliest_observed_signal" not in result["components_used"]
    for row in result["ranked_candidates"]:
        assert "score-A" not in row["component_evidence_ids"].get("observed_caller_impact", [])


@pytest.mark.parametrize("score", [-1, 1.1, float("inf"), float("nan"), True, "1", None])
def test_bad_scores_are_rejected(score):
    with pytest.raises(ValueError, match="score"):
        rank([anomaly("A", score)])


def test_positive_metric_signal_is_identified_separately():
    result = rank([anomaly("A", 0.8, kind="metric_anomaly"),
                   anomaly("B", 0.1, kind="metric_anomaly")], edges=[])
    assert result["components_used"] == ["metric_anomaly"]
    assert result["diagnosis"] == "A"

@pytest.mark.parametrize("coverage", [None, (), ("A",)])
def test_topology_requires_declared_coverage(coverage):
    result = rank([EvidenceSignal("s", "A", "symptom", 0)], coverage=coverage)
    assert result["status"] == "ABSTAIN"
    assert result["reason"] == "no_complete_comparable_component"
    assert "observed_caller_impact" in result["components_excluded"]


def test_only_observed_callee_gets_credit_and_direction_matters():
    symptom = [EvidenceSignal("s", "A", "symptom", 1)]
    assert rank(symptom)["diagnosis"] == "B"
    assert rank(symptom, [call("B", "A")])["diagnosis"] == "UNKNOWN"
    assert rank(symptom, [call(epistemic_status="INFERRED")])["diagnosis"] == "UNKNOWN"


def test_cycles_cannot_count_self_or_cite_unrelated_edges():
    edges = [call(), call("B", "A"), call("A", "A")]
    result = rank([EvidenceSignal("s", "A", "symptom", 10)], edges)
    best, second = result["ranked_candidates"]
    assert best["resource_id"] == "B"
    assert best["component_evidence_ids"]["observed_caller_impact"] == ["A>B", "s"]
    assert second["component_evidence_ids"]["observed_caller_impact"] == []
    assert "observed_caller_impact" not in second["components_with_direct_evidence"]


def test_transitive_evidence_contains_only_paths_to_affected_callers():
    edges = [call(), call("B", "C"), call("D", "C")]
    result = rank_candidates("ABCD", edges, [EvidenceSignal("s", "A", "symptom", 10)], "ABCD")
    c = next(r for r in result["ranked_candidates"] if r["resource_id"] == "C")
    assert c["component_evidence_ids"]["observed_caller_impact"] == ["A>B", "B>C", "s"]
    assert result["status"] == "ABSTAIN"  # B and C each have one affected caller


def test_tie_and_missing_onset_cannot_manufacture_a_winner():
    signals = [anomaly("A", 0.8, 1), anomaly("B", 0.8)]
    out = rank(signals, edges=[])
    assert out["diagnosis"] == "UNKNOWN"
    assert out["reason"] == "top_score_tie"
    assert out["components_excluded"]["earliest_observed_signal"]["missing_resource_ids"] == ["B"]
    timed = rank([signals[0], anomaly("B", 0.8, 2)], edges=[])
    assert timed["diagnosis"] == "A"
    assert "earliest_observed_signal" in timed["components_used"]


@pytest.mark.parametrize("bad", [-1, True, 1.1, "123"])
def test_invalid_time_is_never_precedence(bad):
    with pytest.raises(ValueError, match="event_ns"):
        rank([EvidenceSignal("s", "A", "symptom", bad)])
