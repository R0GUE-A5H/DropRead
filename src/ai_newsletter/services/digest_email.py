import asyncio
import logging
import os
from html import escape

import resend
from resend.exceptions import ResendError

from src.ai_newsletter.core.config import get_settings
from src.ai_newsletter.services.delivery import MailOutcome
from src.ai_newsletter.utils.markup import safe_markup

logger = logging.getLogger(__name__)
settings = get_settings()

resend.api_key = settings.resend_api_key


async def send_digest_email(
    to_email: str, topic: str, content: str, digest_id: str
) -> MailOutcome:
    if os.getenv("APP_ENV") == "desktop":
        raise RuntimeError("Real email is disabled in desktop mode")
    html_content = safe_markup(content)
    try:
        params = {
            "from": settings.resend_from_email,
            "to": [to_email],
            "subject": f"Your digest: {topic}",
            "html": f"""
                <html><body style="font-family:sans-serif;max-width:680px;margin:auto;padding:24px;color:#1a1a1a;">
                    <h1 style="font-size:24px;margin-bottom:24px;">{escape(topic)}</h1>
                    {html_content}
                    <hr style="margin-top:40px;border:none;border-top:1px solid #e2e8f0;">
                </body></html>
            """,
        }
        response = await asyncio.get_running_loop().run_in_executor(
            None,
            lambda: resend.Emails.send(
                params, options={"idempotency_key": f"digest/{digest_id}"}
            ),
        )
    except ResendError as exc:
        if (
            str(exc.code).isdigit()
            and 400 <= int(exc.code) < 500
            and int(exc.code) != 408
        ):
            return MailOutcome.REJECTED
        return MailOutcome.UNKNOWN
    except Exception:
        logger.warning("Unknown mail outcome for digest %s", digest_id)
        return MailOutcome.UNKNOWN

    if isinstance(response, dict):
        if response.get("error"):
            return MailOutcome.REJECTED
        if isinstance(response.get("id"), str) and response["id"].strip():
            return MailOutcome.ACCEPTED
    return MailOutcome.UNKNOWN
