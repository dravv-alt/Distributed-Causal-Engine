"""Frozen pilot inference. The executable accepts one sanitized Parquet stream."""

import json
import sys
from math import isclose

import networkx as nx

from ..diagnosis import EvidenceSignal, rank_candidates
from ..representation_v2.model import Dependency, Relation, SourceRef
from .telemetry import MAX_BYTES, features


def _baseline(values):
    if not values:
        return {"status": "UNSUPPORTED", "ranking": []}
    ranking = sorted(values.items(), key=lambda pair: (-pair[1], pair[0]))
    top = ranking[0][1]
    unique = not isclose(top, ranking[1][1], abs_tol=1e-12, rel_tol=0)
    return {"status": "CANDIDATE" if top > 0 and unique else "ABSTAIN",
            "ranking": [[name, score] for name, score in ranking]}


def infer(payload):
    facts = features(payload)
    graph = nx.DiGraph()
    graph.add_nodes_from(facts.services)
    graph.add_edges_from(facts.calls)
    topology = facts.covered == set(facts.services) and bool(facts.calls)
    reach = {s: len(nx.ancestors(graph, s)) for s in facts.services} if topology else {}
    deps = [Dependency(f"call-{i}", caller, callee, Relation.CALLS, (f"span-{i}",),
                       SourceRef("telemetry", "observed-call", i, {}))
            for i, (caller, callee) in enumerate(facts.calls)]
    scores = [EvidenceSignal(f"metric-{s}", s, "metric_anomaly", facts.onsets.get(s),
                             strength / (1 + strength) if strength >= 3 else 0.0)
              for s, strength in facts.strengths.items()]
    result = rank_candidates(facts.services, deps, scores, facts.covered)
    ranking = [[c["resource_id"], c["score"]] for c in result["ranked_candidates"]]
    dce = {
        "status": result["status"], "ranking": ranking, "reason": result["reason"],
        "evidence": result["ranked_candidates"], "score_type": result["score_type"],
        "causal_claim": False,
        "affected": sorted(facts.onsets) if facts.strengths else None,
        "edges": None, "onset_ns": None,
    }
    if topology and facts.strengths:
        dce["edges"] = sorted([callee, caller] for caller, callee in facts.calls
                              if caller in facts.onsets and callee in facts.onsets
                              and facts.onsets[callee] < facts.onsets[caller])
    if result["status"] == "CANDIDATE":
        dce["onset_ns"] = facts.onsets.get(result["diagnosis"])
    return {"dce": dce, "strongest": _baseline(facts.strengths), "graph": _baseline(reach)}


def main():
    payload = sys.stdin.buffer.read(MAX_BYTES + 1)
    print(json.dumps(infer(payload), allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
