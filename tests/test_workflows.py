from pathlib import Path

import yaml


def workflow(name):
    return yaml.load(
        Path(f".github/workflows/{name}.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )


def test_deployment_requires_confirmed_manual_main_dispatch():
    deploy = workflow("deploy")
    assert set(deploy["on"]) == {"workflow_dispatch"}
    confirm = deploy["on"]["workflow_dispatch"]["inputs"]["confirm"]
    assert confirm["type"] == "boolean"
    assert confirm["default"] == "false"
    jobs = deploy["jobs"]
    assert (
        jobs["build-base"]["if"] == "github.ref == 'refs/heads/main' && inputs.confirm"
    )
    for job, dependency in (
        ("test", "build-base"),
        ("migrate", "test"),
        ("deploy", "migrate"),
    ):
        assert jobs[job]["needs"] == dependency
        assert "if" not in jobs[job]


def test_pull_requests_have_only_disposable_checks():
    checks = workflow("offline")
    assert checks["on"] == ["pull_request"]
    assert checks["permissions"] == {"contents": "read"}
    assert set(checks["jobs"]) == {"check"}
    job = checks["jobs"]["check"]
    assert job["services"]["postgres"]["env"]["POSTGRES_DB"] == "dropread_test"
    assert "secrets." not in str(job)
    assert "aws_" not in str(job).lower()
