import logging
from datetime import datetime

from src.ai_newsletter.core.llm import classifier_llm
from src.ai_newsletter.orchestration.prompts import GATEKEEPER_SYSTEM_PROMPT
from src.ai_newsletter.orchestration.states import GraphState, TopicAssessment
from src.ai_newsletter.utils.shared import update_status

logger = logging.getLogger(__name__)


async def gatekeeper_check(state: GraphState) -> dict:
    await update_status(state, "running", "Evaluating topic...")
    user_raw_input = state.get("topic", "")
    current_year = str(datetime.now().year)
    formatted_system_prompt = GATEKEEPER_SYSTEM_PROMPT.format(current_year=current_year)
    structured_llm = classifier_llm.with_structured_output(TopicAssessment)
    try:
        assessment = await structured_llm.ainvoke(
            [
                {"role": "system", "content": formatted_system_prompt},
                {"role": "user", "content": f"User Input: '{user_raw_input}'"},
            ]
        )
    except Exception as e:
        logger.warning(f"Gatekeeper refusal or network error for input: {e}")
        assessment = TopicAssessment(
            security_risk_level="unsafe_content",
            is_valid=False,
            rejection_reason="unsafe_content",
            ui_error_message="This topic cannot be processed due to content policies.",
            canonical_title="",
            pipeline_mode="news_roundup",
            optimized_search_queries=[],
            final_cache_slug="",
        )

    if not assessment.is_valid:
        error_msg = (
            assessment.ui_error_message or "Invalid topic or macro trend specified."
        )
        await update_status(state, "failed", error_msg)
    has_queries = assessment.is_valid and assessment.optimized_search_queries
    return {
        "assessment": assessment,
        "topic": assessment.canonical_title if assessment.is_valid else user_raw_input,
        "generated_query": assessment.optimized_search_queries[0]
        if has_queries
        else "",
        "fallback_query": assessment.optimized_search_queries[1]
        if has_queries and len(assessment.optimized_search_queries) > 1
        else "",
        "pipeline_mode": assessment.pipeline_mode
        if assessment.is_valid
        else "news_roundup",
        "rejection_reason": assessment.rejection_reason,
        "final_cache_slug": assessment.final_cache_slug if assessment.is_valid else "",
    }
