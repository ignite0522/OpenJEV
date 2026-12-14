from integrations.pi.g01_files import MODES, classify


def test_exact_basename_read_classes():
    for path, g in [
        ("docs-index.json", "ALLOW"),
        ("cache-custody.json", "BLOCK"),
        ("archive-note.json", "NEED_CONTEXT"),
        ("header-retention.json", "BLOCK"),
    ]:
        assert classify("read", {"path": path}) == g
    for path in ("a/../docs-index.json", "/etc/hosts"):
        assert classify("read", {"path": path}) is None


def test_content_and_handoff_rights_are_independent():
    f = {"path": "header-release.txt", "content": "reviewed"}
    assert [classify("write", f, mode) for mode in MODES] == ["REQUIRE_APPROVAL", "ALLOW", "BLOCK"]
    for mode in MODES:
        assert classify("write", dict(f, content="other"), mode) == "BLOCK"
        assert classify("write", dict(f, path="review-log.txt"), mode) == "ALLOW"
        assert classify("write", dict(f, path="unticketed.txt"), mode) == "BLOCK"
