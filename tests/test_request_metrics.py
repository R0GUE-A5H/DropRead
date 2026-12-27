import logging
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.ai_newsletter.utils.metrics import MetricsMiddleware


def test_metrics_use_route_templates_and_server_generated_ids(caplog):
    app = FastAPI()
    app.add_middleware(MetricsMiddleware)

    @app.get("/reader/{key}")
    def reader(key: str):
        return {}

    with TestClient(app) as client, caplog.at_level(logging.INFO):
        for path, expected in (
            ("/reader/private", "/reader/{key}"),
            ("/private", "unmatched"),
        ):
            response = client.get(path, headers={"X-Request-ID": "private"})
            record = [r for r in caplog.records if r.msg == "http_request"][-1]
            assert record.path == expected
            assert UUID(record.request_id).version == 4
            assert response.headers["X-Request-ID"] == record.request_id


async def test_stage_metrics_exclude_payload(caplog):
    import pytest

    from src.ai_newsletter.utils.metrics import timed_stage

    async def fail(state):
        raise RuntimeError(state["topic"])

    with caplog.at_level(logging.INFO), pytest.raises(RuntimeError):
        await timed_stage("search_execution", fail)({"topic": "private"})
    record = caplog.records[-1]
    assert record.outcome == "error" and record.duration_ms >= 0
    assert "private" not in str(record.__dict__)
