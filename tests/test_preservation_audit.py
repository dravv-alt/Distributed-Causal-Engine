from hashlib import sha256

from scripts import audit_preservation as audit


def test_only_line_endings_are_normalized():
    expected = sha256(b"a\r\nb").hexdigest()
    assert audit.matching_encoding(b"a\r\nb", expected) == "exact"
    assert audit.matching_encoding(b"a\nb", expected) == "CRLF"
    assert audit.matching_encoding(b"a \nb", expected) is None


def test_historical_match_does_not_restore_or_approve(tmp_path, monkeypatch):
    expected = sha256(b"original").hexdigest()
    monkeypatch.setattr(audit, "history", lambda *_: [("prior", b"original")])
    assert audit.classify(tmp_path, "sample", expected) == "historical match prior (exact)"
    assert not (tmp_path / "sample").exists()
    monkeypatch.setattr(audit, "history", lambda *_: [])
    assert audit.classify(tmp_path, "sample", expected).startswith("missing")
    (tmp_path / "sample").write_bytes(b"new")
    assert audit.classify(tmp_path, "sample", expected) == "unexplained difference"
    assert (tmp_path / "sample").read_bytes() == b"new"

def test_no_new_protected_record_failures():
    """Separate regression guard. The full governance check still reports all exceptions."""
    import json

    manifest = json.loads((audit.ROOT / "docs/governance/preservation-manifest.json").read_bytes())
    records = manifest["protected_existing_records"]
    archive = manifest["archived_program"]
    baseline_changed = {
        ".gitignore", "README.md", "requirements.txt", "DCE_Final.ipynb",
        "distributed-causal-engine-ntbk1-fixed (1).ipynb", "distributed-causal-engine-ntbk1-fixed.ipynb",
    }
    baseline_missing = {
        f"experiments/E003_domain_model_adequacy/results/E003-R001/{stem}-sample.json"
        for stem in ("Bank@134", "Bank@135", "Market_cloudbed-1@30", "Market_cloudbed-1@68",
                     "Market_cloudbed-2@2", "Market_cloudbed-2@75", "Telecom@2", "Telecom@52")
    }
    discrepancies = []
    for name, expected in {**records, archive["path"]: archive["sha256"]}.items():
        path = audit.ROOT / name
        if not path.is_file():
            if name not in baseline_missing:
                discrepancies.append(name)
        elif name not in baseline_changed and sha256(path.read_bytes()).hexdigest() != expected:
            discrepancies.append(name)
    assert not discrepancies, f"new preservation discrepancies: {discrepancies}"
