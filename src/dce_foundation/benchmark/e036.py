"""Reconstruct the E036 inputs in memory and audit the original and grouped splits."""

import argparse
import ast
import json
from hashlib import sha256
from pathlib import Path

from .splits import Message, audit, split

EXPERIMENT = Path("experiments/E036_neural_event_extraction")


def reconstruct(generator):
    # Importing generate.py would overwrite the experiment's fixtures.
    literals = {node.targets[0].id: ast.literal_eval(node.value)
                for node in ast.parse(generator.read_text(encoding="utf-8")).body
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in {"WORDS", "CLASSES"}}
    parts, digests = {}, {}
    for name, count, offset, workers, attempts, tag in [
        ("train", 100, 0, 7, 3, "TR"), ("test", 50, 1, 5, 4, "TE")
    ]:
        records, rows = [], []
        for c, label in enumerate(literals["CLASSES"]):
            for i in range(count):
                phrase = literals["WORDS"][label][(i + offset) % 4]
                text = f"{phrase}; worker={i % workers}; attempt={i % attempts}"
                key = f"SYN-{tag}-{c}-{i:03d}"
                records.append({"text": text, "service": f"service-{i % 4}",
                                "timestamp": 1700000000 + offset * 100000 + i, "source_id": key})
                rows.append(Message(key, text, phrase, label))
        data = (json.dumps(records, indent=2) + "\n").replace("\n", "\r\n")
        digests[name] = sha256(data.encode()).hexdigest()
        parts[name] = rows
    return parts, digests


def report(root):
    parts, hashes = reconstruct(root / EXPERIMENT / "generate.py")
    grouped = split(parts["train"] + parts["test"])
    manifest = {p: [r.key for r in rows] for p, rows in grouped.items()}
    return {"source": "E036 in-memory reconstruction, CRLF", "sha256": hashes,
            "original": audit(parts), "grouped": audit(grouped),
            "grouped_counts": {p: len(rows) for p, rows in grouped.items()},
            "grouped_manifest": manifest,
            "manifest_sha256": sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--manifest", action="store_true", help="include evaluator-only split IDs")
    args = parser.parse_args()
    result = report(args.root)
    if not args.manifest:
        result.pop("grouped_manifest")
    print(json.dumps(result, indent=2, sort_keys=True))
    if not result["grouped"]["clean"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
