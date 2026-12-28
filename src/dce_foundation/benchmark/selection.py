"""Evaluator-only catalog, selection and holdout checks for the blind pilot."""

import re
from collections import Counter, defaultdict
from hashlib import sha256

import networkx as nx

from .telemetry import features, sanitize

SEED = "dce-pilot-v1"
STRATA = ("ambiguous", "downstream", "root")
RELEASE = "anon-ops/ops-lite@v2.1"


def digest(data):
    return sha256(data).hexdigest()


def identifier(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def validate_catalog(catalog):
    """Validate the private catalog before reading a single telemetry file."""
    source = catalog["source"]
    if source not in (RELEASE, "synthetic"):
        raise ValueError("unknown release")
    rows = catalog["incidents"]
    if not rows or any(not identifier(r["id"]) or not identifier(r["system"]) or
                       type(r["propagation_scored"]) is not bool or
                       not re.fullmatch("[a-f0-9]{64}", r["sha256"]) for r in rows):
        raise ValueError("invalid catalog entry")
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("duplicate case ID")
    if len({r["sha256"] for r in rows}) != len(rows):
        raise ValueError("duplicate telemetry including across testbeds")
    if source == RELEASE:
        if not re.fullmatch("[a-f0-9]{40}", catalog["revision"]):
            raise ValueError("pin the upstream revision")
        counts = (len(rows), sum(r["system"] == "TrainTicket" for r in rows),
                  sum(r["propagation_scored"] for r in rows))
        if counts != (455, 275, 437):
            raise ValueError(f"release counts need reconciliation: {counts}")
        if not re.fullmatch("[a-f0-9]{64}", catalog["conversion_audit_sha256"]):
            raise ValueError("missing release conversion audit digest")


def graph_for(row):
    affected = row["affected"]
    if not affected or not all(map(identifier, affected)) or len(set(affected)) != len(affected):
        raise ValueError("invalid affected set")
    graph = nx.DiGraph()
    graph.add_nodes_from(affected)
    for pair in row["edges"]:
        if (not isinstance(pair, list) or len(pair) != 2 or pair[0] == pair[1]
                or not all(node in graph for node in pair) or graph.has_edge(*pair)):
            raise ValueError("invalid propagation edge")
        graph.add_edge(*pair)
    return graph


def screen(row):
    if not row["propagation_scored"]:
        return "unscored"
    if not isinstance(row["roots"], list) or len(row["roots"]) != 1:
        return "root_count"
    if not identifier(row["family"]):
        return "missing_family"
    root, = row["roots"]
    graph = graph_for(row)
    if root not in graph:
        raise ValueError("affected set must include root")
    if not any(c != root for b in graph[root] for c in graph[b]):
        return "no_multihop_path"
    if type(row["clock_verified"]) is not bool:
        raise ValueError("clock verification must be explicit")
    if row["clock_verified"] and (type(row["onset_ns"]) is not int or row["onset_ns"] < 0):
        raise ValueError("verified clock requires valid onset")
    return None


def stratum(row, strengths):
    if not strengths:
        return "insufficient_reference"
    root, = row["roots"]
    first, second = sorted(strengths.values(), reverse=True)[:2]
    if first - second <= first * 0.05:
        return "ambiguous"
    if any(strengths[d] > strengths[root] for d in nx.descendants(graph_for(row), root)):
        return "downstream"
    return "root" if strengths[root] == first else "outside_strata"


def select(catalog, read_payload):
    """Return private assignments. The caller passes only sanitized bytes to inference."""
    validate_catalog(catalog)
    reserved = sorted((r["id"], r["sha256"]) for r in catalog["incidents"]
                      if r["system"] != "TrainTicket")
    excluded = Counter()
    eligible = defaultdict(list)
    seen = set()
    for row in catalog["incidents"]:
        if row["system"] != "TrainTicket":
            continue
        reason = screen(row)
        if reason:
            excluded[reason] += 1
            continue
        raw = read_payload(row["sha256"])
        if digest(raw) != row["sha256"]:
            raise ValueError("source digest mismatch")
        payload, aliases = sanitize(raw)
        if digest(payload) in seen:
            raise ValueError("duplicate normalized pilot telemetry")
        seen.add(digest(payload))
        if not set(row["affected"]) <= aliases.keys():
            excluded["unmapped_service"] += 1
            continue
        stats = features(payload)
        strengths = {k: stats.strengths[v] for k, v in aliases.items()} if stats.strengths else {}
        group = stratum(row, strengths)
        if group not in STRATA:
            excluded[group] += 1
            continue
        eligible[group].append({
            "id": row["id"], "stratum": group, "family": row["family"],
            "source_sha256": row["sha256"], "input_sha256": digest(payload),
            "root": aliases[row["roots"][0]],
            "affected": sorted(aliases[n] for n in row["affected"]),
            "edges": sorted([aliases[a], aliases[b]] for a, b in row["edges"]),
            "onset_ns": row["onset_ns"] if row["clock_verified"] else None,
        })

    def order(item):
        return digest(f"{SEED}:{item['id']}".encode())

    selected, remaining = [], []
    for group in STRATA:
        cases = sorted(eligible[group], key=order)
        selected.extend(cases[:10])
        remaining.extend(cases[10:])
    selected.extend(sorted(remaining, key=order)[:30 - len(selected)])
    if catalog["source"] == RELEASE and len(selected) < 20:
        raise ValueError(f"external pilot requires at least 20 eligible incidents, found {len(selected)}")
    if not selected:
        raise ValueError("no eligible incidents")
    return {"source": catalog["source"], "revision": catalog["revision"], "reserved": reserved,
            "exclusions": dict(excluded), "eligible": {g: len(eligible[g]) for g in STRATA},
            "selected": sorted(selected, key=order)}
