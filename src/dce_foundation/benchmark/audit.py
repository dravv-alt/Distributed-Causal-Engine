"""Independent score checks, without importing the scoring implementation."""

from collections import Counter
from math import isclose
from statistics import mean, median


def _require(ok, detail):
    if not ok:
        raise ValueError(f"score audit failed: {detail}")


def _check_group(truths, predictions, report):
    hits = {}
    for method in ("graph", "strongest", "dce"):
        stats = report["methods"][method]
        n = len(truths)
        status = Counter()
        top1, top3 = [], []
        errors, service_f1, directed_f1 = [], [], []
        for truth in truths:
            p = predictions[truth["input_sha256"]][method]
            status[p["status"]] += 1
            answered = p["status"] == "CANDIDATE"
            ranks = p["ranking"]
            top1.append(int(answered and ranks[0][0] == truth["root"]))
            # If third and fourth tie, omit the entire boundary group.
            allowed = ranks[:3]
            if len(ranks) > 3:
                allowed = [r for r in allowed if r[1] > ranks[3][1] + 1e-12]
            top3.append(int(answered and truth["root"] in {r[0] for r in allowed}))
            for field, values in [("affected", service_f1), ("edges", directed_f1)]:
                if p.get(field) is None:
                    continue
                actual = truth[field]
                guess = p[field]
                tp = sum(x in actual for x in guess)
                fp = len(guess) - tp
                fn = len(actual) - tp
                values.append(2 * tp / (2 * tp + fp + fn) if fp + fn else 1.0)
            if truth["onset_ns"] is not None and p.get("onset_ns") is not None:
                errors.append(abs(truth["onset_ns"] - p["onset_ns"]))
        hits[method] = top1
        _require(stats["n"] == n and stats["top1"] == mean(top1)
                 and stats["top3"] == mean(top3), "root metrics")
        _require(stats["answered"] == status["CANDIDATE"] and
                 stats["abstentions"] == status["ABSTAIN"] and
                 stats["unsupported"] == status["UNSUPPORTED"], "coverage counts")
        for field, scores in [("affected", service_f1), ("edges", directed_f1)]:
            _require(stats[field]["n"] == len(scores), f"{field} denominator")
            reported = stats[field]["f1"]
            _require(isclose(reported, mean(scores)) if scores else reported is None, field)
        onset = stats["onset_error_ns"]
        _require(onset["n"] == len(errors) and
                 onset["median"] == (median(errors) if errors else None) and
                 onset["p95"] == (sorted(errors)[-1 - len(errors) // 20] if errors else None),
                 "onset error")
    for baseline in ("graph", "strongest"):
        paired = report["dce_vs"][baseline]
        wins = sum(a > b for a, b in zip(hits["dce"], hits[baseline], strict=True))
        losses = sum(hits[baseline]) - sum(hits["dce"]) + wins
        _require((wins, losses) == (paired["wins"], paired["losses"]), "paired counts")


def audit_scores(selected, predictions, report):
    _require({r["input_sha256"] for r in selected} == predictions.keys() == report["cases"].keys(),
             "case IDs")
    _check_group(selected, predictions, report["overall"])
    for field in ("stratum", "family"):
        _require({r[field] for r in selected} == report[field].keys(), field)
        for name, group in report[field].items():
            _check_group([r for r in selected if r[field] == name], predictions, group)
