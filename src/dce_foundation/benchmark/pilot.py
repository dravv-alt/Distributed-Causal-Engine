"""Prepare, predict, score and audit a write-once local RCA pilot."""

import argparse
import json
import platform
import re
from pathlib import Path

import networkx as nx
import pyarrow as pa

from .audit import audit_scores
from .isolation import predict
from .scoring import evaluate
from .selection import RELEASE, SEED, STRATA, digest, select
from .synthetic import catalog
from .telemetry import MAX_BYTES, sanitize


def canonical(obj):
    return (json.dumps(obj, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def write_once(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def fingerprint():
    root = Path(__file__).resolve().parents[1]
    files = [*root.glob("benchmark/*.py"), root / "diagnosis.py", root / "domain.py",
             root / "representation_v2/model.py"]
    return {"python": platform.python_version(), "pyarrow": pa.__version__, "networkx": nx.__version__,
            "code": {p.relative_to(root).as_posix(): digest(p.read_bytes()) for p in files}}


def read_case(folder, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("invalid content key")
    path = folder / f"{key}.parquet"
    if path.is_symlink() or path.stat().st_size > MAX_BYTES:
        raise ValueError("invalid Parquet path or size")
    data = path.read_bytes()
    if digest(data) != key:
        raise ValueError("Parquet digest mismatch")
    return data


def plan(source):
    raw = (source / "catalog.json").read_bytes()
    catalog_data = json.loads(raw)
    if catalog_data["source"] == RELEASE:
        audit = (source / "conversion-audit.json").read_bytes()
        receipt = json.loads(audit)
        if (digest(audit) != catalog_data["conversion_audit_sha256"]
                or receipt["revision"] != catalog_data["revision"]
                or not all(receipt[field] is True for field in (
                    "schema_verified", "units_verified", "label_isolation_verified",
                    "testbed_split_verified", "release_counts_verified"
                ))):
            raise ValueError("unverified release conversion")
    selection = select(catalog_data, lambda key: read_case(source, key))
    selection["catalog_sha256"] = digest(raw)
    selection["seed"] = SEED
    return selection


def prepare(source, run):
    selection = plan(source)
    run.mkdir(mode=0o700)
    folder = run / "inputs"
    folder.mkdir()
    keys = []
    for case in selection["selected"]:
        data, _ = sanitize(read_case(source, case["source_sha256"]))
        key = case["input_sha256"]
        if digest(data) != key:
            raise ValueError("normalization drift")
        write_once(folder / f"{key}.parquet", data)
        keys.append(key)
    private = canonical(selection)
    write_once(run / "private.json", private)
    freeze = {"runtime": fingerprint(), "selection_sha256": digest(private), "inputs": sorted(keys)}
    write_once(run / "freeze.json", canonical(freeze))
    return {"source": selection["source"], "selected": len(keys),
            "reserved": len(selection["reserved"]), "freeze": digest(canonical(freeze))}


def _batch(run):
    freeze = json.loads((run / "freeze.json").read_bytes())
    if freeze["runtime"] != fingerprint():
        raise ValueError("worker or dependency drift")
    return {key: predict(read_case(run / "inputs", key)) for key in freeze["inputs"]}


def predict_all(run):
    if (run / "predictions.json").exists():
        raise FileExistsError("predictions already frozen")
    predictions = canonical(_batch(run))
    write_once(run / "predictions.json", predictions)
    receipt = {"predictions": digest(predictions), "freeze": digest((run / "freeze.json").read_bytes())}
    write_once(run / "receipt.json", canonical(receipt))
    return receipt

def verify(run):
    """Re-run predictions before loading labels, even for score-only use."""
    receipt = json.loads((run / "receipt.json").read_bytes())
    raw = (run / "predictions.json").read_bytes()
    frozen = (run / "freeze.json").read_bytes()
    if digest(raw) != receipt["predictions"] or digest(frozen) != receipt["freeze"]:
        raise ValueError("prediction or freeze receipt mismatch")
    private = (run / "private.json").read_bytes()
    if digest(private) != json.loads(frozen)["selection_sha256"]:
        raise ValueError("private selection drift")
    if raw != canonical(_batch(run)):
        raise ValueError("prediction replay mismatch")
    selection = json.loads(private)
    predictions = json.loads(raw)
    result = evaluate(selection["selected"], predictions)
    audit_scores(selection["selected"], predictions, result)
    return {"source": selection["source"], "receipt": receipt, "report": result}


def score(run):
    result = verify(run)
    write_once(run / "scores.json", canonical(result))
    return {"source": result["source"], "overall": result["report"]["overall"]}


def audit(source, run):
    """Read-only. Reconstruct selection from the original catalog and all eligible files."""
    if canonical(plan(source)) != (run / "private.json").read_bytes():
        raise ValueError("catalog or selection drift")
    result = verify(run)
    if canonical(result) != (run / "scores.json").read_bytes():
        raise ValueError("saved scores differ from recomputation")
    return {"source": result["source"], "external": result["source"] == RELEASE,
            "scores_sha256": digest(canonical(result)), "cases": len(result["report"]["cases"]),
            "reproduced": True}


def review(source, run):
    """Report paired errors only after verifying the external run and holdout."""
    receipt = audit(source, run)
    if not receipt["external"]:
        raise ValueError("synthetic controls cannot establish external model evidence")
    selection = json.loads((run / "private.json").read_bytes())
    if not selection["reserved"] or receipt["cases"] < 20:
        raise ValueError("a sealed holdout and at least 20 external incidents are required")
    raw = (run / "scores.json").read_bytes()
    if digest(raw) != receipt["scores_sha256"]:
        raise ValueError("scores changed during review")
    report = json.loads(raw)["report"]
    comparisons = {}
    for group, result in report["stratum"].items():
        model = result["methods"]["dce"]
        comparisons[group] = {
            "n": model["n"], "wrong": model["wrong_answers"],
            "abstained": model["abstentions"], "edge_f1": model["edges"]["f1"],
            "edge_support": model["edges"]["n"], "paired_top1": result["dce_vs"],
        }
    return {"audit": receipt, "holdout_size": len(selection["reserved"]),
            "missing_strata": sorted(set(STRATA) - comparisons.keys()),
            "comparisons": comparisons, "status": "external evidence ready for interpretation"}


def smoke(root):
    root.mkdir(mode=0o700)
    source, run = root / "source", root / "run"
    source.mkdir()
    data, files = catalog()
    for key, payload in files.items():
        write_once(source / f"{key}.parquet", payload)
    write_once(source / "catalog.json", canonical(data))
    prepare(source, run)
    predict_all(run)
    score(run)
    return audit(source, run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    with_source = {"prepare": prepare, "audit": audit, "review": review}
    for name in (*with_source, "predict", "score", "smoke"):
        action = actions.add_parser(name)
        if name in with_source:
            action.add_argument("source", type=Path)
        action.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        if args.action in with_source:
            output = with_source[args.action](args.source, args.run)
        else:
            output = {"predict": predict_all, "score": score, "smoke": smoke}[args.action](args.run)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
