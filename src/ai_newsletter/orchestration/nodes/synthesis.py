import asyncio
import json
import logging
import os
import uuid
from datetime import UTC, datetime

from groq import BadRequestError
from sqlalchemy import select

from src.ai_newsletter.core.llm import llm
from src.ai_newsletter.database.engine import async_session
from src.ai_newsletter.models.models import Digest
from src.ai_newsletter.orchestration.evidence import (
    SECTIONS,
    cited_links,
    evidence_sentences,
    paraphrases,
    source_text,
    weekly_summary,
)
from src.ai_newsletter.orchestration.prompts import summarization_prompt
from src.ai_newsletter.orchestration.states import GraphState
from src.ai_newsletter.orchestration.weekly import coverage
from src.ai_newsletter.utils.shared import update_status

logger = logging.getLogger(__name__)


def briefing_format(keys):
    paragraph = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "source": {"type": "string", "enum": list(keys)},
            "text": {"type": "string"},
        },
        "required": ["source", "text"],
    }
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            name: {"type": "array", "items": paragraph} for name in SECTIONS
        },
        "required": list(SECTIONS),
    }
    return {
        "type": "json_schema",
        "json_schema": {"name": "weekly_brief", "strict": True, "schema": schema},
    }


async def synthesis_node(state: GraphState):
    async with async_session() as db:
        digest_exists = await db.execute(
            select(Digest.id).where(Digest.id == uuid.UUID(state["digest_id"]))
        )
        if not digest_exists.scalar_one_or_none():
            logger.warning(
                f"Kill switch: Digest {state['digest_id']} deleted. Halting synthesis."
            )
            raise RuntimeError("Digest deleted by user. Halting to save LLM tokens.")

    crawled_data = state.get("state_result_page", {})

    links = state["final_search_links"]
    dates = state.get("publication_dates", {})
    topic = state.get("plain_topic") or state["topic"]
    desktop = os.getenv("APP_ENV") == "desktop"
    if desktop:
        from src.ai_newsletter.services.cache import _executor, _get_embedder

        def semantic_matches():
            try:
                return paraphrases(
                    topic,
                    crawled_data,
                    links,
                    lambda *a, **kw: _get_embedder().encode(*a, **kw),
                )
            except (OSError, RuntimeError, ValueError, ImportError):
                logger.warning("Semantic evidence unavailable, using literal matches")
                return set()

        semantic = await asyncio.get_running_loop().run_in_executor(
            _executor, semantic_matches
        )
        matches = evidence_sentences(
            crawled_data,
            links,
            topic,
            dates,
            semantic=semantic,
            weekly=state.get("pipeline_mode") != "deep_dive",
        )
        if not matches:
            return {
                "synthesis_summary": "LOW_SIGNAL_ERROR",
                "evidence_lines": list(matches.values()) if desktop else [],
            }
    budget = min(4200, 23000 // max(1, len(links)))
    sources = {
        f"S{i:02}": f"Published {dates.get(url, 'unknown')} | "
        + (matches[url] if desktop else crawled_data[url]["content"])[:budget]
        for i, url in enumerate(links, 1)
        if url in crawled_data and (not desktop or url in matches)
    }
    if not sources:
        return {
            "synthesis_summary": "LOW_SIGNAL_ERROR",
            "evidence_lines": list(matches.values()) if desktop else [],
        }

    payload = {
        "canonical_title": state["topic"],
        "pipeline_mode": state.get("pipeline_mode", "news_roundup"),
        "validated_contents": json.dumps(source_text(sources)),
    }
    synthesized_summary = await generate_response(payload)
    summary = weekly_summary(synthesized_summary.content, sources)
    if summary == "LOW_SIGNAL_ERROR":
        return {
            "synthesis_summary": "LOW_SIGNAL_ERROR",
            "evidence_lines": list(matches.values()) if desktop else [],
        }
    urls = [url for _, url in cited_links(summary, state["final_search_links"])]
    stats = coverage(urls, state.get("publication_dates", {}), datetime.now(UTC).date())
    usage = getattr(synthesized_summary, "usage_metadata", None) or {}
    logger.info(
        "weekly_coverage",
        extra={**stats, "synthesis_tokens": usage.get("total_tokens")},
    )
    await update_status(state, "running", "Synthesis complete.")
    return {
        "synthesis_summary": summary,
    }


async def generate_response(payload):
    sources = json.loads(payload["validated_contents"])
    strict = llm.model_name.startswith("openai/gpt-oss-")

    async def generate(use_schema):
        response_format = (
            briefing_format(sources) if use_schema else {"type": "json_object"}
        )
        chain = summarization_prompt | llm.bind(
            temperature=0.2, response_format=response_format
        )
        return await chain.ainvoke(payload)

    try:
        synthesized_summary = await generate(strict)
    except BadRequestError:
        if not strict:
            raise
        logger.warning("Structured response rejected, retrying once in JSON mode")
        synthesized_summary = await generate(False)
    return synthesized_summary
