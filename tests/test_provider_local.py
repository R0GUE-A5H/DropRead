import json
from unittest.mock import MagicMock, patch

import httpx
import pytest

import provider_local as local


def test_desktop_database_isolation():
    local.check_target(local.TARGET)
    for name in [
        "APP_ENV",
        "POSTGRES_HOST",
        "POSTGRES_DB",
        "POSTGRES_PORT",
        "POSTGRES_USER",
        "PGHOSTADDR",
        "PGSERVICE",
        "PGOPTIONS",
        "DROPREAD_LOCAL",
        "DATABASE_URL",
    ]:
        with pytest.raises(RuntimeError):
            local.check_target({**local.TARGET, name: "other"})


def test_metadata_only(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(local, "ROOT", tmp_path)
    monkeypatch.setattr(
        local, "keys", lambda env: dict.fromkeys(local.FIELDS, "private-fixture")
    )
    calls = []

    def response(request):
        calls.append(request)
        return httpx.Response(
            403 if request.url.host == "api.resend.com" else 200,
            json={"detail": "excluded"},
        )

    client = httpx.Client(transport=httpx.MockTransport(response))
    with (
        patch.object(httpx, "Client", return_value=client) as init,
    ):
        assert not local.verify({})
        assert init.call_args.kwargs["follow_redirects"] is False
    assert all(r.method == "GET" and not r.url.query for r in calls)
    assert {r.url.host for r in calls} == {
        "api.groq.com",
        "api.resend.com",
        "newsapi.org",
        "jp.cloud.langfuse.com",
    }
    report = (tmp_path / "provider-status.json").read_text()
    assert json.loads(report)["Resend"] == 403
    assert "private-fixture" not in report + capsys.readouterr().out
    assert "excluded" not in report


@pytest.mark.asyncio
async def test_desktop_blocks_sending(monkeypatch):
    from src.ai_newsletter.services.digest_email import send_digest_email

    monkeypatch.setenv("APP_ENV", "desktop")
    with (
        patch("resend.Emails.send") as send,
        pytest.raises(RuntimeError, match="disabled"),
    ):
        await send_digest_email("reader@example.invalid", "topic", "content", "id")
    send.assert_not_called()
