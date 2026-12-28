"""Classify preservation discrepancies without rewriting evidence or hashes."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def matching_encoding(data, expected):
    lf = data.replace(b"\r\n", b"\n")
    for label, variant in [("exact", data), ("LF", lf), ("CRLF", lf.replace(b"\n", b"\r\n"))]:
        if sha256(variant).hexdigest() == expected:
            return label
    return None


def history(root, name):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args])

    for commit in git("log", "--all", "--diff-filter=AM", "--format=%H", "--", name).splitlines():
        revision = commit.decode("ascii")
        yield revision, git("show", f"{revision}:{name}")


def classify(root, name, expected):
    path = root / name
    if path.is_file():
        encoding = matching_encoding(path.read_bytes(), expected)
        if encoding == "exact":
            return None
        if encoding:
            return f"matches after {encoding} conversion"
    for revision, data in history(root, name):
        encoding = matching_encoding(data, expected)
        if encoding:
            return f"historical match {revision} ({encoding})"
    return "unexplained difference" if path.is_file() else "missing, no match in local history"


if __name__ == "__main__":
    manifest = json.loads((ROOT / "docs/governance/preservation-manifest.json").read_bytes())
    records = manifest["protected_existing_records"]
    archive = manifest["archived_program"]
    errors = {}
    for name, expected in {**records, archive["path"]: archive["sha256"]}.items():
        reason = classify(ROOT, name, expected)
        if reason:
            errors[name] = reason
    print(json.dumps(errors, indent=2, sort_keys=True))
    raise SystemExit(int(bool(errors)))
