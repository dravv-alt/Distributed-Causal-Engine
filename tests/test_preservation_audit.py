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
