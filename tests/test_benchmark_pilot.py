import json

import pytest

from dce_foundation.benchmark import pilot
from dce_foundation.benchmark.audit import audit_scores
from dce_foundation.benchmark.selection import RELEASE, digest
from dce_foundation.benchmark.synthetic import catalog
from dce_foundation.benchmark.worker import infer


def test_two_complete_runs_and_independent_replay(tmp_path):
    first = pilot.smoke(tmp_path / "first")
    assert first["reproduced"] and first["cases"] == 3 and not first["external"]
    source = tmp_path / "first" / "source"
    run = tmp_path / "first" / "run"
    with pytest.raises(FileExistsError):
        pilot.predict_all(run)
    with pytest.raises(FileExistsError):
        pilot.prepare(source, run)
    second = tmp_path / "second"
    pilot.prepare(source, second)
    pilot.predict_all(second)
    pilot.score(second)
    assert first == pilot.audit(source, second)
    assert (run / "scores.json").read_bytes() == (second / "scores.json").read_bytes()


@pytest.fixture
def run(tmp_path, monkeypatch):
    # Fast negative cases. The full two-run test exercises real worker subprocesses.
    monkeypatch.setattr(pilot, "predict", infer)
    pilot.smoke(tmp_path / "check")
    return tmp_path / "check" / "run"


@pytest.mark.parametrize("file", ["predictions.json", "private.json", "freeze.json", "scores.json"])
def test_tampering_fails_audit(run, file):
    path = run / file
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="mismatch|drift|differ"):
        pilot.audit(run.parent / "source", run)


def test_source_and_worker_drift(run, monkeypatch):
    monkeypatch.setattr(pilot, "fingerprint", dict)
    with pytest.raises(ValueError, match="dependency drift"):
        pilot.verify(run)
    path = run.parent / "source" / "catalog.json"
    data = json.loads(path.read_bytes())
    data["incidents"][0]["onset_ns"] += 5
    path.write_bytes(pilot.canonical(data))
    with pytest.raises(ValueError, match="catalog or selection drift"):
        pilot.audit(path.parent, run)


def test_sanitized_inputs_are_bound_to_content(run):
    path = next((run / "inputs").glob("*.parquet"))
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Parquet digest"):
        pilot.verify(run)
    with pytest.raises(ValueError, match="content key"):
        pilot.read_case(run, "../other")


def test_auditor_rejects_incorrect_metrics_and_worker_drift(run, monkeypatch):
    result = json.loads((run / "scores.json").read_bytes())["report"]
    result["overall"]["methods"]["dce"]["edges"]["f1"] = 1
    predictions = json.loads((run / "predictions.json").read_bytes())
    private = json.loads((run / "private.json").read_bytes())
    with pytest.raises(ValueError, match="edges"):
        audit_scores(private["selected"], predictions, result)
    monkeypatch.setattr(pilot, "predict", lambda _: {})
    with pytest.raises(ValueError, match="prediction replay"):
        pilot.verify(run)


def test_release_requires_verified_conversion(tmp_path):
    data, _ = catalog()
    receipt = pilot.canonical({"revision": "a" * 40, "schema_verified": False})
    data.update(source=RELEASE, revision="a" * 40, conversion_audit_sha256=digest(receipt))
    (tmp_path / "catalog.json").write_bytes(pilot.canonical(data))
    (tmp_path / "conversion-audit.json").write_bytes(receipt)
    with pytest.raises(ValueError, match="conversion"):
        pilot.plan(tmp_path)

def test_synthetic_results_cannot_open_model_review(run):
    with pytest.raises(ValueError, match="synthetic"):
        pilot.review(run.parent / "source", run)


def test_missing_clock_keeps_incident_but_suppresses_timing(run):
    source = run.parent / "source"
    data = json.loads((source / "catalog.json").read_bytes())
    for row in data["incidents"]:
        row["clock_verified"] = False
    (source / "catalog.json").write_bytes(pilot.canonical(data))
    new = run.parent / "unverified-time"
    pilot.prepare(source, new)
    pilot.predict_all(new)
    assert (new / "predictions.json").read_bytes() == (run / "predictions.json").read_bytes()
    sl = pilot.score(new)["overall"]["methods"]["dce"]
    assert sl["onset_error_ns"]["n"] == 0 and sl["n"] == 3


def test_changing_root_labels_does_not_change_predictions(run):
    source = run.parent / "source"
    data = json.loads((source / "catalog.json").read_bytes())
    for row in data["incidents"]:
        row["roots"] = ["gateway"]
        row["edges"] = [["gateway", "checkout"], ["checkout", "db"]]
    (source / "catalog.json").write_bytes(pilot.canonical(data))
    new = run.parent / "relabelled"
    pilot.prepare(source, new)
    pilot.predict_all(new)
    assert (new / "private.json").read_bytes() != (run / "private.json").read_bytes()
    assert (new / "predictions.json").read_bytes() == (run / "predictions.json").read_bytes()
    assert pilot.score(new)["overall"]["methods"]["dce"]["top1"] == 0
