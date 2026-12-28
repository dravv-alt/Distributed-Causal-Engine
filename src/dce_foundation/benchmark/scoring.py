"""Evaluator-only paired scoring. Unsupported outputs remain null."""

import math
import random
from collections import Counter
from statistics import mean, median

METHODS = ("dce", "strongest", "graph")
BOOTSTRAP_DRAWS = 2000


def overlap(actual, predicted):
    """Case-level set scores. An absent prediction has no measurable overlap."""
    if predicted is None:
        return None
    expected = {tuple(x) if isinstance(x, list) else x for x in actual}
    proposed = {tuple(x) if isinstance(x, list) else x for x in predicted}
    if len(proposed) != len(predicted):
        raise ValueError("duplicate prediction")
    hits = len(expected & proposed)
    return {
        "precision": hits / len(proposed) if proposed else float(not expected),
        "recall": hits / len(expected) if expected else float(not proposed),
        "f1": 2 * hits / (len(expected) + len(proposed)) if expected or proposed else 1.0,
    }


def case_score(truth, prediction):
    status = prediction["status"]
    ranking = prediction["ranking"]
    if status not in {"CANDIDATE", "ABSTAIN", "UNSUPPORTED"}:
        raise ValueError("unknown ranking status")
    values = dict(ranking)
    if len(values) != len(ranking) or any(type(x) not in (int, float) or not math.isfinite(x)
                                          or x < 0 for x in values.values()):
        raise ValueError("duplicate candidate or invalid rank score")
    if list(values.values()) != sorted(values.values(), reverse=True):
        raise ValueError("ranking must be descending")
    answered = status == "CANDIDATE"
    if answered and (not ranking or ranking[0][1] == 0 or (
        len(ranking) > 1 and math.isclose(ranking[0][1], ranking[1][1], abs_tol=1e-12, rel_tol=0)
    )):
        raise ValueError("answer requires unique positive leader")
    if status == "UNSUPPORTED" and ranking:
        raise ValueError("unsupported method returned ranking")
    # Use the worst position in a tie. Unanswered rows stay in both denominators.
    rank = None
    if answered and truth["root"] in values:
        score = values[truth["root"]]
        rank = sum(v >= score - 1e-12 for v in values.values())
    onset = prediction.get("onset_ns")
    if onset is not None and (not answered or type(onset) is not int or onset < 0):
        raise ValueError("invalid onset")
    measured = truth["onset_ns"] is not None and onset is not None
    return {
        "status": status, "rank": rank, "top1": rank == 1,
        "top3": rank is not None and rank <= 3,
        "affected": overlap(truth["affected"], prediction.get("affected")),
        "edges": overlap(truth["edges"], prediction.get("edges")),
        "onset_error_ns": abs(onset - truth["onset_ns"]) if measured else None,
    }


def macro(rows, field):
    available = [r[field] for r in rows if r[field] is not None]
    return {"n": len(available), "unsupported": len(rows) - len(available),
            **{key: mean(r[key] for r in available) if available else None
               for key in ("precision", "recall", "f1")}}


def summary(rows):
    n = len(rows)
    answered = sum(r["status"] == "CANDIDATE" for r in rows)
    hits = sum(r["top1"] for r in rows)
    errors = sorted(r["onset_error_ns"] for r in rows if r["onset_error_ns"] is not None)
    return {
        "n": n, "top1": hits / n, "top3": sum(r["top3"] for r in rows) / n,
        "rank_counts": dict(sorted(Counter(str(r["rank"]) if r["rank"] else "unresolved"
                                           for r in rows).items())),
        "answered": answered, "coverage": answered / n, "wrong_answers": answered - hits,
        "abstentions": sum(r["status"] == "ABSTAIN" for r in rows),
        "unsupported": sum(r["status"] == "UNSUPPORTED" for r in rows),
        "answered_accuracy": hits / answered if answered else None,
        "affected": macro(rows, "affected"), "edges": macro(rows, "edges"),
        "onset_error_ns": {"n": len(errors), "unscored": n - len(errors),
                           "median": median(errors) if errors else None,
                           "p95": errors[math.ceil(0.95 * len(errors)) - 1] if errors else None},
    }


def paired(dce, other):
    diffs = [int(a["top1"]) - int(b["top1"]) for a, b in zip(dce, other, strict=True)]
    rng = random.Random(20261228)
    n = len(diffs)
    draws = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(BOOTSTRAP_DRAWS))
    return {"n": n, "wins": diffs.count(1), "losses": diffs.count(-1),
            "ties": diffs.count(0), "delta": mean(diffs),
            "bootstrap95": [draws[math.ceil(p * len(draws)) - 1] for p in (0.025, 0.975)]}


def evaluate(selected, predictions):
    keys = [r["input_sha256"] for r in selected]
    if not keys or len(set(keys)) != len(keys) or set(keys) != predictions.keys():
        raise ValueError("case/prediction mismatch")
    cases = {}
    for truth in selected:
        key = truth["input_sha256"]
        if set(predictions[key]) != set(METHODS):
            raise ValueError("missing or unexpected method")
        cases[key] = {m: case_score(truth, predictions[key][m]) for m in METHODS}

    def summarize(subset):
        methods = {m: [cases[k][m] for k in sorted(subset)] for m in METHODS}
        return {"methods": {m: summary(rows) for m, rows in methods.items()},
                "dce_vs": {m: paired(methods["dce"], methods[m]) for m in METHODS[1:]}}

    return {"overall": summarize(keys), "cases": cases,
            **{field: {name: summarize([r["input_sha256"] for r in selected if r[field] == name])
                       for name in sorted({r[field] for r in selected})}
               for field in ("stratum", "family")}}
