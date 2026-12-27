def test_fixture_reload_detects_python_edits_only(tmp_path):
    from briefing.reload import fingerprint

    path = tmp_path / "web.py"
    path.write_text("a = 1")
    before = fingerprint(tmp_path)
    (tmp_path / "api.log").write_text("traffic")
    assert fingerprint(tmp_path) == before
    path.write_text("a = 2")
    assert fingerprint(tmp_path) != before
    path.unlink()
    assert fingerprint(tmp_path) == ()
