import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.mark.parametrize(
    "response,step",
    [
        (TimeoutError("private"), "Email outcome unknown"),
        ({"error": "rejected"}, "Email rejected"),
        ({"id": "accepted"}, "Email accepted"),
    ],
)
async def test_scheduled_delivery(response, step, caplog):
    from src.ai_newsletter.models.models import Digest, User
    from src.ai_newsletter.services import scheduler

    digest = Digest(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="Topic",
        status="ready",
        content="Evidence",
        next_delivery=datetime(2026, 1, 1),
        delivery_day="Monday",
        delivery_time="12:00",
    )
    db = MagicMock()
    db.refresh = AsyncMock(side_effect=lambda row: setattr(row, "id", digest.id))
    db.commit = AsyncMock()
    db.flush = AsyncMock()
    result = MagicMock()
    result.all.return_value = [(digest, User(email="reader@example.invalid"))]
    result.scalar_one_or_none.return_value = digest
    db.execute = AsyncMock(return_value=result)
    with (
        patch.object(scheduler, "async_session") as session,
        patch.object(scheduler, "generate_pending", new_callable=AsyncMock),
        patch("resend.Emails.send", side_effect=[response]) as send,
    ):
        session.return_value.__aenter__.return_value = db
        await scheduler.run_scheduled_digests()
    params = send.call_args.args[0]
    assert send.call_args.kwargs["options"]["idempotency_key"] == f"digest/{digest.id}"
    assert params["to"] == ["reader@example.invalid"]
    assert "Evidence" in params["html"]
    updates = [call.args[0].compile().params for call in db.execute.await_args_list]
    assert [u["current_step"] for u in updates if "current_step" in u] == [step]
    assert "private" not in caplog.text
