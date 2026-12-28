"""Small-corpus split audit. No training, file writes or generator execution."""

import re
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from hashlib import sha256
from itertools import combinations

import networkx as nx

PARTITIONS = ("train", "validation", "test")
SIMILARITY = 0.92


@dataclass(frozen=True)
class Message:
    key: str
    text: str
    family: str
    label: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in vars(self).values()):
            raise ValueError("message fields must be nonempty strings")


def normalize(text):
    """Mask changing fields, keeping the diagnostic phrase and field names."""
    text = re.sub(r"\b(worker|attempt|timestamp|request_id)\s*=\s*[^;\s]+",
                  r"\1=<value>", text.casefold())
    return " ".join(re.sub(r"\b\d+\b", "<n>", text).split())


def _groups(rows):
    """Join transitively across family, exact and near matches before assignment."""
    if not rows or len({r.key for r in rows}) != len(rows):
        raise ValueError("expected nonempty corpus with unique source keys")
    graph = nx.Graph()
    by_text = {}
    for row in rows:
        text = normalize(row.text)
        graph.add_node(row.family)
        graph.add_edge(row.family, by_text.setdefault(text, row.family))
    # Unique normalized phrases only. Quadratic by design for small fixtures.
    for a, b in combinations(sorted(by_text), 2):
        if SequenceMatcher(None, a, b, autojunk=False).ratio() >= SIMILARITY:
            graph.add_edge(by_text[a], by_text[b])
    return {family: min(group) for group in nx.connected_components(graph)
            for family in group}


def audit(parts):
    """Summarize leakage without exporting source messages or labels."""
    if len(parts) < 2 or not all(parts.values()):
        raise ValueError("need at least two populated partitions")
    rows = [row for items in parts.values() for row in items]
    groups = _groups(rows)
    classes = {r.label for r in rows}
    missing = {p: sorted(classes - {r.label for r in items}) for p, items in parts.items()}
    pairs = {}
    for a, b in combinations(sorted(parts), 2):
        left, right = parts[a], parts[b]
        common = {r.text for r in left} & {r.text for r in right}
        pairs[f"{a}/{b}"] = {
            "exact_strings": len(common),
            "matching_rows": {p: sum(r.text in common for r in parts[p]) for p in (a, b)},
            "shared_families": len({r.family for r in left} & {r.family for r in right}),
            "shared_clusters": len({groups[r.family] for r in left} &
                                   {groups[r.family] for r in right}),
        }
    return {"pairs": pairs, "missing_classes": missing,
            "clean": not any(missing.values()) and
            not any(p["shared_clusters"] for p in pairs.values())}


def split(rows, seed="dce-family-v1"):
    """Assign whole groups, reserving at least one per class for each holdout."""
    rows = sorted(rows, key=lambda row: row.key)
    groups = _groups(rows)
    labels = {}
    by_label = defaultdict(set)
    for row in rows:
        group = groups[row.family]
        if labels.setdefault(group, row.label) != row.label:
            raise ValueError("cluster spans classes; review labels before splitting")
        by_label[row.label].add(group)
    destinations = {}
    for clusters in by_label.values():
        if len(clusters) < 3:
            raise ValueError("need three independent clusters per class")
        ordered = sorted(clusters, key=lambda g: sha256(f"{seed}:{g}".encode()).digest())
        size = max(1, len(ordered) // 5)
        for i, group in enumerate(ordered):
            destinations[group] = "test" if i < size else "validation" if i < 2 * size else "train"
    parts = {p: [] for p in PARTITIONS}
    for row in rows:
        parts[destinations[groups[row.family]]].append(row)
    return parts
