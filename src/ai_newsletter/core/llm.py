import logging
import os

from langchain_groq import ChatGroq
from langfuse import Langfuse
from langfuse.langchain import CallbackHandler

from src.ai_newsletter.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

llm = ChatGroq(model=settings.groq_model, api_key=settings.groq_api_key)
classifier_llm = ChatGroq(
    model="openai/gpt-oss-20b",
    api_key=settings.groq_api_key,
    temperature=0,
    max_tokens=4096,
    reasoning_effort="low",
    model_kwargs={
        "include_reasoning": False,
    },
)

langfuse_enabled = False
if os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() == "true":
    langfuse_enabled = True
    try:
        langfuse = Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY,
            secret_key=settings.LANGFUSE_SECRET_KEY,
            host=settings.LANGFUSE_BASE_URL,
        )
        if not langfuse.auth_check():
            raise ValueError("Langfuse auth check failed")
        logger.info("Langfuse client authenticated.")
    except Exception as e:
        logger.warning(f"Langfuse unavailable, tracing disabled: {e}")
        langfuse_enabled = False


def langfuse_trace(
    trace_id: str, user_id: str, tags: list[str] | None = None
) -> CallbackHandler | None:
    if not langfuse_enabled:
        return None

    clean_trace_id = trace_id.replace("-", "").lower() if trace_id else None

    try:
        return CallbackHandler(
            trace_context={
                "trace_id": clean_trace_id,
                "user_id": user_id,
                "tags": tags or ["development"],
            }
        )
    except Exception as e:
        logger.warning(f"Failed to create Langfuse callback handler: {e}")
        return None
