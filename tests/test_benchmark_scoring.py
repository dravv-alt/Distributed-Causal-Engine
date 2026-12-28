import pytest

from dce_foundation.benchmark.scoring import case_score, evaluate, overlap, summary
from dce_foundation.benchmark.selection import select
from dce_foundation.benchmark.synthetic import catalog
from dce_foundation.benchmark.telemetry import sanitize
from dce_foundation.benchmark.worker import infer

TRUTH = {"root": "a", "affected": ["a", "b"], "edges": [["a", "b"]], "onset_ns": 100}


def test_top3_tie_group_must_fit_and_abstentions_are_unresolved():
    pred = {"status": "CANDIDATE", "ranking": [["b", 3], ["a", 2], ["c", 2]]}
    hit = case_score(TRUTH, pred)
    assert hit["top3"] and not hit["top1"] and hit["rank"] == 3
    pred["ranking"].append(["d", 2])
    assert not case_score(TRUTH, pred)["top3"]
    abstain = case_score(TRUTH, {"status": "ABSTAIN", "ranking": [["a", 1], ["b", 1]]})
    unsupported = case_score(TRUTH, {"status": "UNSUPPORTED", "ranking": []})
    report = summary([hit, abstain, unsupported])
    assert report["top3"] == report["coverage"] == 1 / 3
    assert report["wrong_answers"] == report["abstentions"] == report["unsupported"] == 1
    assert summary([abstain])["answered_accuracy"] is None
    assert report["edges"]["f1"] is None


@pytest.mark.parametrize("ranking", [
    [], [["a", 0]], [["a", 1], ["a", 0]], [["b", 1], ["a", 2]],
    [["a", 1], ["b", 1]], [["a", float("nan")]],
])
def test_invalid_leaders_do_not_score(ranking):
    with pytest.raises(ValueError):
        case_score(TRUTH, {"status": "CANDIDATE", "ranking": ranking})


def test_directed_edges_unsupported_empty_and_partial():
    assert overlap([["a", "b"]], [["b", "a"]])["f1"] == 0
    assert overlap([], [])["f1"] == 1
    assert overlap(["a"], [])["f1"] == 0
    assert overlap(["a"], None) is None
    assert overlap(["a", "b"], ["a"]) == {"precision": 1, "recall": 0.5, "f1": 2 / 3}
    with pytest.raises(ValueError, match="duplicate"):
        overlap(["a"], ["a", "a"])


def test_timing_denominator_and_tail():
    pred = {"status": "CANDIDATE", "ranking": [["a", 1]], "onset_ns": 80}
    rows = [case_score(TRUTH, pred | {"onset_ns": 100 + i}) for i in range(1, 21)]
    rows += [case_score(TRUTH | {"onset_ns": None}, pred), case_score(TRUTH, pred | {"onset_ns": None})]
    assert summary(rows)["onset_error_ns"] == {"n": 20, "unscored": 2, "median": 10.5, "p95": 19}
    assert case_score(TRUTH, pred)["onset_error_ns"] == 20


def test_paired_synthetic_scores_match_hand_calculation():
    data, files = catalog()
    cases = select(data, files.__getitem__)["selected"]
    predictions = {c["input_sha256"]: infer(sanitize(files[c["source_sha256"]])[0]) for c in cases}
    report = evaluate(cases, predictions)
    assert report == evaluate(cases[::-1], predictions)
    methods = report["overall"]["methods"]
    assert methods["dce"]["top1"] == methods["graph"]["top1"] == 2 / 3
    assert methods["strongest"]["top1"] == 1 / 3
    assert methods["strongest"]["top3"] == 2 / 3
    assert report["overall"]["dce_vs"]["strongest"]["wins"] == 1
    assert report["overall"]["dce_vs"]["graph"]["ties"] == 3
    assert report["stratum"]["ambiguous"]["methods"]["dce"]["abstentions"] == 1
    assert methods["dce"]["affected"]["f1"] == pytest.approx((2 + 6 / 7) / 3)
    assert methods["dce"]["edges"]["f1"] == pytest.approx((2 + 4 / 5) / 3)
    assert methods["graph"]["edges"]["unsupported"] == 3
    assert methods["dce"]["onset_error_ns"]["n"] == 2
    with pytest.raises(ValueError, match="mismatch"):
        evaluate(cases[:-1], predictions)
    predictions[cases[0]["input_sha256"]].pop("graph")
    with pytest.raises(ValueError, match="method"):
        evaluate(cases, predictions)
