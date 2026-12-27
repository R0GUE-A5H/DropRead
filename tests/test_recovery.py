from pathlib import Path


def test_relative_windows_environment():
    launcher = Path("dev.cmd").read_text()
    assert r"%LOCALAPPDATA%\DropRead\venv" in launcher
    assert "work-5f00" not in Path("docs/REVIEW.md").read_text()


def test_container_tools_when_native_cluster_is_missing(monkeypatch):
    import local_db

    monkeypatch.setattr("shutil.which", lambda tool: None)
    assert local_db.use_container()


def test_checkpoint_driver_loads_libpq():
    from psycopg import pq

    assert pq.version() > 0


def test_db_checks_preserve_frozen_plans():
    source = Path("db_checks.py").read_text(encoding="utf8")
    assert 'Path("docs/rc-plans.json").write_text' not in source
    assert "docs/replay-plans.json" in source


def test_schema_initialization_locks_before_ddl(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock

    from briefing import jobs

    cursor = Mock()
    monkeypatch.setattr(jobs, "db", lambda: nullcontext(cursor))
    jobs.init()
    statements = [call.args[0] for call in cursor.execute.call_args_list]
    assert "pg_advisory_xact_lock" in statements[0]
    assert "CREATE SCHEMA" in statements[1]
